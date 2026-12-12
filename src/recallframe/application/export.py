"""Portable, human-readable course reflection ZIPs; no lesson video copying."""

from dataclasses import dataclass
from datetime import datetime, UTC
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from recallframe.media.inspection import InspectionCancelled
from recallframe.storage import RecallFrameStore


@dataclass(frozen=True)
class ExportResult:
    path: Path
    record_count: int
    warnings: tuple[str, ...]


class ReflectionExportService:
    def __init__(self, store: RecallFrameStore):
        self.store = store

    def export_course(self, course_id, destination, *, progress=None, cancelled=None,
                      overwrite=False):
        target = Path(destination).resolve()
        if target.suffix.lower() != ".zip":
            raise ValueError("请选择 ZIP 文件")
        if target.is_relative_to(self.store.layout.root):
            raise ValueError("请选择资料目录之外的位置保存导出文件")
        if target.exists() and not overwrite:
            raise FileExistsError(target)
        if not target.parent.is_dir():
            raise FileNotFoundError("导出文件夹不存在")

        def check_cancel():
            if cancelled is not None and cancelled():
                raise InspectionCancelled("已取消导出")

        warnings = []
        manifest = []
        descriptor, temporary_name = tempfile.mkstemp(prefix=".recallframe-", suffix=".tmp", dir=target.parent)
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            # Snapshot all metadata before a background transcription can finish.
            with tempfile.TemporaryDirectory(prefix="recallframe-export-") as directory:
                snapshot = RecallFrameStore(directory)
                self.store.backup_database(snapshot.layout.database)
                rows = snapshot.list_capture_records(course_id)
                if not rows:
                    raise ValueError("本课程还没有已保存的想法")
                with snapshot.connect() as connection:
                    course = connection.execute("SELECT title FROM courses WHERE id = ?", (course_id,)).fetchone()
                    assets = {row["relative_path"]: dict(row) for row in connection.execute("SELECT * FROM assets")}
                title = str(course["title"])
                groups, group_members = snapshot.screenshot_groups(course_id)
                group_by_id = {g['id']: g for g in groups}
                sources = [{key: row[key] for key in ("id", "file_size", "fingerprint_sha256")}
                           for row in snapshot.list_video_sources() if row["course_id"] == course_id]
                documents = []
                cards = []
                with ZipFile(temporary, "w", ZIP_DEFLATED) as archive:
                    def write(name, content):
                        if isinstance(content, str):
                            content = content.encode("utf-8")
                        archive.writestr(name, content)
                        manifest.append({"path": name, "byte_length": len(content), "sha256": sha256(content).hexdigest()})

                    for index, row in enumerate(reversed(rows), 1):
                        check_cancel()
                        record_id = row["id"]
                        attempts = snapshot.list_transcription_attempts(record_id)
                        # Keep original machine text and all human revisions distinct.
                        transcripts = [{key: attempt[key] for key in (
                            "id", "attempt_number", "status", "raw_transcript", "detected_language",
                            "adapter_id", "model_id", "failure_code")}
                            for attempt in attempts]
                        notes = snapshot.list_ai_annotations(record_id)
                        evidence = snapshot.get_agent_analysis_context(record_id)["course_evidence"]
                        item = dict(row)
                        item["screenshot_group"] = group_by_id.get(group_members.get(record_id))
                        item["transcriptions"] = transcripts
                        item["ai_annotations"] = notes
                        item["course_evidence"] = evidence
                        item["exported_assets"] = {}
                        item["warnings"] = []
                        item["frame_markups"] = snapshot.list_frame_markups(record_id)
                        for version, markup in enumerate(item["frame_markups"], 1):
                            source = (self.store.layout.root / markup["relative_path"]).resolve()
                            if not source.is_relative_to(self.store.layout.root):
                                raise ValueError("标注图片路径无效")
                            content = source.read_bytes()
                            if len(content) != markup["byte_length"] or sha256(content).hexdigest() != markup["sha256"]:
                                raise ValueError("标注图片校验失败")
                            name = f"素材/{index:04d}-标注-{version}.png"
                            write(name, content)
                            markup["exported_path"] = name
                            item["exported_assets"]["annotated_frame"] = name
                        for kind, key in (("audio", "audio_relative_path"), ("frame", "frame_relative_path")):
                            relative = row[key]
                            if relative is None:
                                continue
                            source = (self.store.layout.root / relative).resolve()
                            asset = assets.get(relative)
                            if not source.is_relative_to(self.store.layout.root) or not source.is_file() or asset is None:
                                message = f"第 {index} 条想法：{kind} 素材缺失或路径无效"
                                warnings.append(message); item["warnings"].append(message)
                                continue
                            name = f"素材/{index:04d}{'.wav' if kind == 'audio' else '.png'}"
                            digest = sha256(); size = 0
                            with source.open("rb") as stream, archive.open(name, "w") as output:
                                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                                    check_cancel(); output.write(chunk); digest.update(chunk); size += len(chunk)
                            if size != asset["byte_length"] or digest.hexdigest() != asset["sha256"]:
                                raise ValueError(f"第 {index} 条想法素材校验失败，导出未完成")
                            manifest.append({"path": name, "byte_length": size, "sha256": digest.hexdigest()})
                            item["exported_assets"][kind] = name
                        if any(attempt["status"] in {"queued", "running", "cancel_requested"} for attempt in attempts):
                            message = f"第 {index} 条想法：转写尚未完成，可完成后重新导出"
                            warnings.append(message); item["warnings"].append(message)
                        documents.append(item)
                        cards.append(self._card(index, item))
                        if progress is not None:
                            progress(index * 95 // len(rows))
                    payload = {"schema": "recallframe.reflections.v1", "exported_at": datetime.now(UTC).isoformat(),
                               "course_id": course_id, "course_title": title, "video_references": sources,
                               "records": documents, "warnings": warnings}
                    write("记录数据.json", json.dumps(payload, ensure_ascii=False, indent=2))
                    warning_html = "".join(f"<li>{escape(message)}</li>" for message in warnings)
                    write("想法记录.html", self._page(title, len(rows), warning_html, self._grouped_cards(documents)))
                    write("使用说明.txt", "解压整个 ZIP 后，双击 想法记录.html 阅读、查看截图和播放录音。\n"
                          "记录数据.json 保留分层文字和记录信息；manifest.json 提供文件校验值。\n"
                          "仅包含导出时已保存的本课程想法，不包含未保存草稿、课程视频或自动重新导入功能。\n"
                          + "\n".join(warnings))
                    archive.writestr("manifest.json", json.dumps({"schema": "recallframe.manifest.v1", "files": manifest}, ensure_ascii=False, indent=2))
            check_cancel()
            with ZipFile(temporary) as archive:
                if archive.testzip() is not None:
                    raise ValueError("导出文件完整性检查失败")
            check_cancel()
            if target.exists() and not overwrite:
                raise FileExistsError(target)
            os.replace(temporary, target)
            return ExportResult(target, len(rows), tuple(warnings))
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _grouped_cards(documents):
        sections = {}
        for index, item in enumerate(documents, 1):
            group = item.get("screenshot_group")
            key = ("group", group['id']) if group else ("record", item['id'])
            if key not in sections:
                sections[key] = (group, [])
            sections[key][1].append(ReflectionExportService._card(index, item))
        result = []
        for group, cards in sections.values():
            if group:
                result.append(f'<section style="border:2px solid #d9a066;padding:16px;border-radius:12px"><h2>{escape(group["title"])} · {len(cards)} 张截图</h2><p>{escape(group.get("description", ""))}</p>{"".join(cards)}</section>')
            else:
                result.extend(cards)
        return "".join(result)

    @staticmethod
    def _card(index, item):
        def section(label, body):
            return f"<h3>{escape(label)}</h3><pre>{escape(str(body))}</pre>" if body else ""
        milliseconds = item["position_ms"]
        seconds, ms = divmod(milliseconds, 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        timestamp = f"{hours:02d}:{minutes:02d}:{seconds:02d}.{ms:03d}"
        result = f'<article><h2>{index:02d} · {timestamp}</h2><p class="muted">{escape(item["created_at"])}</p>'
        media = item["exported_assets"]
        if "frame" in media:
            result += f'<img alt="记录时的视频截图" src="{escape(media["frame"], quote=True)}">'
        if "annotated_frame" in media:
            result += f'<p>画笔标注（原图保留在上方）</p><img alt="标注后的截图" src="{escape(media["annotated_frame"], quote=True)}">'
        if "audio" in media:
            result += f'<p>原始录音</p><audio controls preload="none" src="{escape(media["audio"], quote=True)}"></audio>'
        for text in item["text_entries"]:
            result += section("原始文字" if text["role"] == "primary" else "录音时的补充", text["body"])
        result += section("原始转录（早期记录）", item["raw_transcript"])
        for attempt in item["transcriptions"]:
            result += section(f'机器转录 · 第 {attempt["attempt_number"]} 次 · {attempt["status"]}', attempt["raw_transcript"] or "暂无转录文字")
        for index, revision in enumerate(item["learner_revisions"], 1):
            result += section(f"人工修正 · 第 {index} 版", revision["corrected_transcript"])
        for index, note in enumerate(item["screenshot_notes"], 1):
            result += section(f"截图说明 · 第 {index} 版", note["body"])
        for note in item["follow_up_notes"]:
            result += section("后续补充", note["follow_up_note"])
        for snapshot in item["understanding_snapshots"]:
            result += section("理解卡片", "\n".join(f"{label}：{snapshot[key] or ''}" for key, label in (
                ("explanation", "我的理解"), ("application_idea", "应用"), ("question", "疑问"))))
        evidence = item["course_evidence"]
        if evidence:
            result += section("课程文字证据", evidence["teacher_transcript"])
        for note in item["ai_annotations"]:
            result += section("AI 分析（独立批注）", note["body"])
        result += section("导出提示", "\n".join(item["warnings"]))
        return result + "</article>"

    @staticmethod
    def _page(title, count, warnings, cards):
        return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; media-src 'self' file:; style-src 'unsafe-inline'">
<title>{escape(title)} · 忆帧想法记录</title><style>
body{{font-family:system-ui,"Microsoft YaHei",sans-serif;background:#f4f6f9;color:#172033;margin:0}}
main{{max-width:900px;margin:auto;padding:32px 20px}}h1{{font-size:30px}}h2{{color:#244f95}}
article{{background:white;border:1px solid #dce2ea;border-radius:12px;padding:24px;margin:20px 0}}
pre{{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.7}}
img{{max-width:100%;max-height:420px;border-radius:6px}}audio{{width:100%}}
.muted{{color:#657080}}h3{{font-size:16px;margin-bottom:8px}}.warning{{color:#925109}}
</style><main><p class="muted">忆帧 RecallFrame · 离线记录</p><h1>{escape(title)}</h1>
<p>{count} 条已保存想法 · 解压后可阅读、查看截图和播放原始录音</p>
<ul class="warning">{warnings}</ul>{cards}</main></html>'''
