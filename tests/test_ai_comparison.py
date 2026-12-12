from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from recallframe.application import AgentAnalysisService
from recallframe.storage import RecallFrameStore


VALID_RESULT = """# 一句话结论
当前理解有可验证的方向，但课程依据仍不完整。

# 带来源的证据对照
- [DATA_GAP] 课程证据没有教师文字，用户理解只能做内部一致性检查。

# 可能的误解、遗漏条件和反例
AI 推断：应用条件还没有限定。

# 应用成立条件及最小验证
用户理解需要用一个合成案例做最小验证。

# 开放问题（按优先级）
1. 课程证据是否说明了适用边界？

# 下一轮学习动作
1. 回看绑定时间点前后内容。

# 来源与推断边界
- 课程证据：教师文字为 DATA_GAP。
- 用户理解：来自学习者输入和理解卡片。
- AI 推断：仅提出核对方向，不作为课程事实。
"""


class AgentAnalysisServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.store = RecallFrameStore(self.base / "synthetic-store")
        self.store.initialize()
        self.course_id = self.store.create_course("Synthetic course")
        self.service = AgentAnalysisService(self.store)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _record(
        self, *, with_teacher_text: bool = False, with_frame: bool = True
    ) -> str:
        reflection_id = self.store.create_reflection(self.course_id, 12_345)
        self.store.add_original_text_entry(
            reflection_id,
            "Immutable learner input",
            role="primary",
            sequence_index=0,
        )
        self.store.add_original_text_entry(
            reflection_id,
            "Separate typed supplement",
            role="supplement",
            sequence_index=1,
        )
        self.store.add_understanding_snapshot(
            reflection_id,
            explanation="Earlier explanation",
            application_idea="Earlier application",
            question="Earlier question",
        )
        self.store.add_understanding_snapshot(
            reflection_id,
            explanation="Current explanation",
            application_idea="Current application",
            question="Current question",
        )
        frame_id = None
        if with_frame:
            frame_id = self.store.write_asset(
                f"assets/frames/{reflection_id}.png",
                b"synthetic-selected-frame",
                kind="frame",
                media_type="image/png",
            )
        if with_teacher_text or with_frame:
            with self.store.transaction() as connection:
                connection.execute(
                    """INSERT INTO course_evidence(
                           id, reflection_id, captured_at_ms, frame_asset_id,
                           teacher_transcript, created_at
                       ) VALUES (
                           'synthetic-evidence', ?, 12345, ?, ?, 'now'
                       )""",
                    (
                        reflection_id,
                        frame_id,
                        "Synthetic teacher explanation"
                        if with_teacher_text
                        else None,
                    ),
                )
        return reflection_id

    def _export(self, reflection_id: str, *, include_frame: bool = True):
        chosen = self.base / "explicitly-selected-output"
        chosen.mkdir(exist_ok=True)
        return self.service.export_package(
            reflection_id, chosen, include_frame=include_frame
        )

    def test_exports_filtered_data_gap_package_with_manifest_and_frame(self) -> None:
        reflection_id = self._record()

        package = self._export(reflection_id)

        expected = {
            "分析任务.md",
            "课程证据.md",
            "学习者输入.md",
            "理解卡片历史.md",
            "manifest.json",
            "输出/结果说明.md",
            "课程帧/课程帧.png",
        }
        actual = {
            path.relative_to(package.path).as_posix()
            for path in package.path.rglob("*")
            if path.is_file()
        }
        self.assertEqual(actual, expected)
        self.assertTrue(package.frame_included)
        manifest = json.loads(
            (package.path / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["schema"], "recallframe.agent-analysis-package.v1")
        self.assertEqual(manifest["course_grounding"], "DATA_GAP")
        self.assertEqual(
            manifest["evidence_refs"]["prompt_contract"],
            "recallframe.agent-folder-analysis.v1",
        )
        self.assertNotIn(str(self.store.layout.root), str(manifest))
        self.assertNotIn("Immutable learner input", str(manifest))
        for entry in manifest["files"]:
            content = (package.path / Path(entry["path"])).read_bytes()
            self.assertEqual(len(content), entry["byte_length"])
            self.assertEqual(hashlib.sha256(content).hexdigest(), entry["sha256"])
        self.assertIn(
            "Earlier explanation",
            (package.path / "理解卡片历史.md").read_text(encoding="utf-8"),
        )
        self.assertIn(
            "Current explanation",
            (package.path / "理解卡片历史.md").read_text(encoding="utf-8"),
        )
        evidence = (package.path / "课程证据.md").read_text(encoding="utf-8")
        self.assertIn("DATA_GAP", evidence)
        self.assertNotIn("original audio", evidence)
        self.assertEqual(self.store.list_ai_annotations(reflection_id), [])

    def test_legacy_package_and_new_contract_are_distinct(self):
        rid = self._record()
        root = self._export(rid).path
        task = (root / "分析任务.md").read_text("utf-8")
        self.assertNotIn("GPT", task)
        self.assertIn("输出/分析结果.md", task)
        path = root / "输出/GPT分析结果.md"
        path.write_text(VALID_RESULT.replace("AI 推断", "GPT 推断"), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.service.import_result(rid, path)
        manifest = root / "manifest.json"
        data = json.loads(manifest.read_text("utf-8"))
        data["schema"] = "recallframe.gpt-analysis-package.v1"
        data["evidence_refs"]["prompt_contract"] = "recallframe.gpt-folder-analysis.v1"
        data["result_contract"]["path"] = "输出/GPT分析结果.md"
        manifest.write_text(json.dumps(data), encoding="utf-8")
        self.service.import_result(rid, path)
        self.assertEqual(len(self.service.results(rid)), 1)

    def test_manual_import_appends_result_without_rewriting_learner_layers(self) -> None:
        reflection_id = self._record()
        package = self._export(reflection_id)
        result_path = package.path / "输出" / "分析结果.md"
        result_path.write_text(VALID_RESULT, encoding="utf-8")

        first = self.service.import_result(reflection_id, result_path)
        second = self.service.import_result(reflection_id, result_path)

        self.assertEqual(first.source, "manual-folder-workflow")
        self.assertEqual(first.model, "unrecorded")
        self.assertEqual(len(self.service.results(reflection_id)), 2)
        self.assertNotEqual(first.id, second.id)
        with self.store.connect() as connection:
            original = connection.execute(
                "SELECT body FROM original_text_entries WHERE reflection_id = ? "
                "AND role = 'primary'",
                (reflection_id,),
            ).fetchone()[0]
            understandings = connection.execute(
                """SELECT explanation FROM provisional_understandings
                   WHERE reflection_id = ? ORDER BY created_at, rowid""",
                (reflection_id,),
            ).fetchall()
        self.assertEqual(original, "Immutable learner input")
        self.assertEqual(
            [row["explanation"] for row in understandings],
            ["Earlier explanation", "Current explanation"],
        )

    def test_import_rejects_changed_inputs_or_incomplete_result(self) -> None:
        reflection_id = self._record()
        package = self._export(reflection_id, include_frame=False)
        result_path = package.path / "输出" / "分析结果.md"
        result_path.write_text(VALID_RESULT, encoding="utf-8")
        (package.path / "学习者输入.md").write_text("changed", encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "missing or changed|hash"):
            self.service.import_result(reflection_id, result_path)

        self.assertEqual(self.store.list_ai_annotations(reflection_id), [])
        fresh = self._export(reflection_id, include_frame=False)
        incomplete = fresh.path / "输出" / "分析结果.md"
        incomplete.write_text("# 一句话结论\n不完整", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "required sections"):
            self.service.import_result(reflection_id, incomplete)
        self.assertEqual(self.store.list_ai_annotations(reflection_id), [])

    def test_grounding_and_destination_guards_need_no_schema_change(self) -> None:
        grounded_id = self._record(with_teacher_text=True, with_frame=False)
        preview = self.service.prepare(grounded_id)
        self.assertEqual(preview.course_grounding, "grounded")
        self.assertEqual(preview.teacher_transcript, "Synthetic teacher explanation")
        self.assertEqual(len(preview.understanding_snapshots), 2)
        self.assertEqual(self.store.schema_version(), 10)

        checkout = self.base / "synthetic-checkout"
        (checkout / ".git").mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "Git worktree"):
            self.service.export_package(grounded_id, checkout)
        self.assertEqual(list(checkout.glob("RecallFrame-*")), [])

        missing_id = self.store.create_reflection(self.course_id, 500)
        self.store.add_original_text_entry(
            missing_id,
            "Synthetic learner input",
            role="primary",
            sequence_index=0,
        )
        with self.assertRaisesRegex(RuntimeError, "understanding snapshot"):
            self.service.prepare(missing_id)


if __name__ == "__main__":
    unittest.main()
