"""Small application-facing storage service."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import uuid
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Iterator

from .layout import StorageLayout
from .migrations import LATEST_SCHEMA_VERSION, apply_migrations


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _id() -> str:
    return str(uuid.uuid4())


def _safe_relative_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise ValueError("asset path must be a safe relative path")
    return path


class RecallFrameStore:
    """Own SQLite metadata and ordinary evidence files below one data root."""

    def __init__(self, root: Path | str) -> None:
        self.layout = StorageLayout(Path(root).resolve())

    def initialize(self) -> None:
        self.layout.ensure()
        if self.layout.database.is_file():
            with closing(sqlite3.connect(self.layout.database)) as connection:
                current_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if 0 < current_version < LATEST_SCHEMA_VERSION:
                timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
                backup_path = self.layout.backups / (
                    f"pre-schema-v{current_version}-to-v{LATEST_SCHEMA_VERSION}-"
                    f"{timestamp}.sqlite3"
                )
                self.backup_database(backup_path)
                with closing(sqlite3.connect(backup_path)) as backup:
                    if backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ValueError("pre-migration backup failed integrity check")
        with self.connect() as connection:
            apply_migrations(connection)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.layout.database)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Commit all metadata changes together, or roll them all back."""

        with self.connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def schema_version(self) -> int:
        with self.connect() as connection:
            return connection.execute("PRAGMA user_version").fetchone()[0]

    def list_frame_markups(self, reflection_id: str) -> list[dict]:
        with self.connect() as connection:
            rows = connection.execute("""SELECT m.*, a.relative_path, a.sha256, a.byte_length
                FROM frame_markups m JOIN assets a ON a.id=m.asset_id
                WHERE m.reflection_id=? ORDER BY m.rowid""", (reflection_id,)).fetchall()
        return [dict(row) for row in rows]

    def screenshot_groups(self, course_id):
        with self.connect() as connection:
            groups = [dict(r) for r in connection.execute(
                "SELECT * FROM screenshot_groups WHERE course_id=? ORDER BY rowid", (course_id,))]
            members = {r[0]: r[1] for r in connection.execute("""SELECT m.reflection_id,m.group_id
                FROM screenshot_group_members m JOIN screenshot_groups g ON g.id=m.group_id
                WHERE g.course_id=?""", (course_id,))}
        return groups, members

    def create_screenshot_group(self, course_id, title):
        title = title.strip()
        if not title or len(title) > 100:
            raise ValueError("栏目名称需要 1 至 100 个字")
        group_id = _id()
        with self.transaction() as connection:
            connection.execute("INSERT INTO screenshot_groups (id,course_id,title,created_at) VALUES (?,?,?,?)",
                               (group_id, course_id, title, _now()))
        return group_id

    def assign_screenshot_group(self, course_id, ids, group_id):
        with self.transaction() as connection:
            self._assign_screenshot_group(connection, course_id, ids, group_id)

    def combine_screenshots(self, course_id, ids, title, description=""):
        title, description = title.strip(), description.strip()
        ids = list(dict.fromkeys(ids))
        if len(ids) < 2:
            raise ValueError("请至少选择两张截图")
        if not title or len(title) > 100 or len(description) > 1000:
            raise ValueError("课题名称需 1 至 100 字，简要说明不超过 1000 字")
        gid = _id()
        with self.transaction() as connection:
            connection.execute("INSERT INTO screenshot_groups (id,course_id,title,created_at,description) VALUES (?,?,?,?,?)",
                               (gid, course_id, title, _now(), description))
            self._assign_screenshot_group(connection, course_id, ids, gid)
        return gid

    @staticmethod
    def _assign_screenshot_group(connection, course_id, ids, group_id):
        if group_id is not None and connection.execute(
                "SELECT id FROM screenshot_groups WHERE id=? AND course_id=?",
                (group_id, course_id)).fetchone() is None:
            raise ValueError("栏目不属于当前课程")
        for rid in ids:
            valid = connection.execute("""SELECT r.id FROM reflections r
                WHERE r.id=? AND r.course_id=? AND r.deleted_at IS NULL
                AND EXISTS (SELECT 1 FROM course_evidence e WHERE e.reflection_id=r.id AND e.frame_asset_id IS NOT NULL)
                AND NOT EXISTS (SELECT 1 FROM original_reflections o WHERE o.reflection_id=r.id)
                AND NOT EXISTS (SELECT 1 FROM original_text_entries t WHERE t.reflection_id=r.id AND t.role='primary')""",
                (rid, course_id)).fetchone()
            if valid is None:
                raise ValueError("只能整理当前课程中未删除的操作截图")
            connection.execute("DELETE FROM screenshot_group_members WHERE reflection_id=?", (rid,))
            if group_id is not None:
                connection.execute("INSERT INTO screenshot_group_members VALUES (?,?)", (rid, group_id))

    def save_frame_markup(self, reflection_id: str, png: bytes, strokes_json: str) -> str:
        asset_id, markup_id = _id(), _id()
        relative = f"assets/frames/{asset_id}.png"
        destination = self.layout.root / relative
        self._atomic_write_new(destination, png)
        try:
            with self.transaction() as connection:
                valid = connection.execute("""SELECT r.id FROM reflections r
                    JOIN course_evidence e ON e.reflection_id=r.id
                    WHERE r.id=? AND r.deleted_at IS NULL AND e.frame_asset_id IS NOT NULL""",
                    (reflection_id,)).fetchone()
                if valid is None:
                    raise ValueError("截图不存在或已删除")
                connection.execute("""INSERT INTO assets(id,relative_path,kind,media_type,
                    byte_length,sha256,created_at) VALUES (?,?,'frame','image/png',?,?,?)""",
                    (asset_id, relative, len(png), hashlib.sha256(png).hexdigest(), _now()))
                connection.execute("INSERT INTO frame_markups VALUES (?,?,?,?,?)",
                                   (markup_id, reflection_id, asset_id, strokes_json, _now()))
        except Exception:
            destination.unlink(missing_ok=True)
            raise
        return markup_id

    def create_course(self, title: str, video_path: Path | str | None = None) -> str:
        course_id = _id()
        now = _now()
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO courses(id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (course_id, title, now, now),
            )
            if video_path is not None:
                connection.execute(
                    """INSERT INTO video_sources(
                        id, course_id, local_path, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?)""",
                    (_id(), course_id, str(Path(video_path)), now, now),
                )
        return course_id

    def register_course_video(
        self,
        title: str,
        video_path: Path | str,
        *,
        file_size: int,
        mtime_ns: int,
        fingerprint_sha256: str,
    ) -> tuple[str, str]:
        """Create a course and its already-inspected local video atomically."""

        if file_size < 0 or mtime_ns < 0:
            raise ValueError("video metadata cannot be negative")
        if len(fingerprint_sha256) != 64 or any(
            character not in "0123456789abcdef" for character in fingerprint_sha256
        ):
            raise ValueError("video fingerprint must be a SHA-256 hex digest")
        course_id = _id()
        source_id = _id()
        now = _now()
        with self.transaction() as connection:
            # Re-importing a removed, unchanged file restores its original course.
            removed = connection.execute(
                """SELECT video_sources.id, course_id FROM video_sources
                   JOIN courses ON courses.id = video_sources.course_id
                   WHERE local_path = ? AND fingerprint_sha256 = ?
                     AND playlist_removed_at IS NOT NULL AND courses.deleted_at IS NULL
                   ORDER BY playlist_removed_at DESC LIMIT 1""",
                (str(Path(video_path)), fingerprint_sha256),
            ).fetchone()
            if removed is not None:
                connection.execute(
                    """UPDATE video_sources SET playlist_removed_at = NULL,
                       file_size = ?, mtime_ns = ?, availability = 'present', updated_at = ?
                       WHERE id = ?""",
                    (file_size, mtime_ns, now, removed["id"]),
                )
                return str(removed["course_id"]), str(removed["id"])
            connection.execute(
                "INSERT INTO courses(id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (course_id, title, now, now),
            )
            connection.execute(
                """INSERT INTO video_sources(
                    id, course_id, local_path, file_size, mtime_ns,
                    fingerprint_sha256, availability, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'present', ?, ?)""",
                (
                    source_id,
                    course_id,
                    str(Path(video_path)),
                    file_size,
                    mtime_ns,
                    fingerprint_sha256,
                    now,
                    now,
                ),
            )
        return course_id, source_id

    def get_video_source(self, video_source_id: str) -> dict[str, object]:
        with self.connect() as connection:
            source = connection.execute(
                "SELECT * FROM video_sources WHERE id = ?", (video_source_id,)
            ).fetchone()
        if source is None:
            raise KeyError(video_source_id)
        return dict(source)

    def list_video_sources(self) -> list[dict[str, object]]:
        """Return active courses and their registered local video sources."""

        with self.connect() as connection:
            sources = connection.execute(
                """SELECT video_sources.*, courses.title AS course_title
                   FROM video_sources
                   JOIN courses ON courses.id = video_sources.course_id
                   WHERE courses.deleted_at IS NULL
                   ORDER BY video_sources.created_at, video_sources.rowid"""
            ).fetchall()
        return [dict(source) for source in sources]

    def remove_playlist_sources(self, source_ids: list[str]) -> None:
        """Hide playlist entries atomically without deleting courses or evidence."""
        with self.transaction() as connection:
            for source_id in source_ids:
                cursor = connection.execute(
                    "UPDATE video_sources SET playlist_removed_at = ? WHERE id = ?",
                    (_now(), source_id),
                )
                if cursor.rowcount != 1:
                    raise KeyError(source_id)

    def set_video_availability(self, video_source_id: str, availability: str) -> None:
        if availability not in {"present", "missing"}:
            raise ValueError("availability must be present or missing")
        with self.transaction() as connection:
            cursor = connection.execute(
                """UPDATE video_sources SET availability = ?, updated_at = ?
                   WHERE id = ?""",
                (availability, _now(), video_source_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(video_source_id)

    def get_playback_position(self, video_source_id: str) -> int | None:
        """Return one video's saved position without exposing SQLite to the UI."""

        with self.connect() as connection:
            row = connection.execute(
                "SELECT position_ms FROM playback_positions WHERE video_source_id = ?",
                (video_source_id,),
            ).fetchone()
        return None if row is None else int(row["position_ms"])

    def save_playback_position(self, video_source_id: str, position_ms: int) -> None:
        """Atomically insert or replace the latest resumable position."""

        if position_ms < 0:
            raise ValueError("position_ms cannot be negative")
        with self.transaction() as connection:
            cursor = connection.execute(
                "SELECT 1 FROM video_sources WHERE id = ?", (video_source_id,)
            ).fetchone()
            if cursor is None:
                raise KeyError(video_source_id)
            connection.execute(
                """INSERT INTO playback_positions(
                       video_source_id, position_ms, updated_at
                   ) VALUES (?, ?, ?)
                   ON CONFLICT(video_source_id) DO UPDATE SET
                       position_ms = excluded.position_ms,
                       updated_at = excluded.updated_at""",
                (video_source_id, position_ms, _now()),
            )

    def create_reflection(self, course_id: str, position_ms: int) -> str:
        reflection_id = _id()
        now = _now()
        with self.transaction() as connection:
            connection.execute(
                """INSERT INTO reflections(
                    id, course_id, position_ms, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?)""",
                (reflection_id, course_id, position_ms, now, now),
            )
        return reflection_id

    def commit_capture(
        self,
        course_id: str,
        position_ms: int,
        *,
        mode: str,
        frame_content: bytes,
        audio_content: bytes | None = None,
        text: str | None = None,
        screenshot_group_id: str | None = None,
    ) -> dict[str, str | None]:
        """Commit one reflection, its frame, and original input as one unit."""

        if position_ms < 0:
            raise ValueError("position_ms cannot be negative")
        if mode not in {"voice", "text", "screenshot"}:
            raise ValueError("capture mode must be voice, text or screenshot")
        if mode == "screenshot" and (audio_content is not None or text is not None):
            raise ValueError("screenshot capture stores only the original frame")
        if screenshot_group_id is not None and mode != "screenshot":
            raise ValueError("only screenshots can join a screenshot group")
        normalized_text = None if text is None else text.strip()
        if mode == "voice" and not audio_content:
            raise ValueError("voice capture requires original audio")
        if mode == "text" and not normalized_text:
            raise ValueError("text capture requires primary text")
        if mode == "text" and audio_content is not None:
            raise ValueError("text capture cannot include voice audio")
        if not frame_content:
            raise ValueError("capture requires one video frame")

        reflection_id = _id()
        frame_asset_id = _id()
        evidence_id = _id()
        audio_asset_id = _id() if audio_content is not None else None
        original_id = _id() if audio_asset_id is not None else None
        text_entry_id = _id() if normalized_text else None
        now = _now()
        written_destinations: list[Path] = []
        frame_relative_path = f"assets/frames/{frame_asset_id}.png"
        audio_relative_path: str | None = None

        try:
            frame_destination = self.layout.root / Path(frame_relative_path)
            self._atomic_write_new(frame_destination, frame_content)
            written_destinations.append(frame_destination)
            if audio_asset_id is not None and audio_content is not None:
                audio_relative_path = f"assets/audio/{audio_asset_id}.wav"
                audio_destination = self.layout.root / Path(audio_relative_path)
                self._atomic_write_new(audio_destination, audio_content)
                written_destinations.append(audio_destination)
        except Exception:
            for destination in written_destinations:
                destination.unlink(missing_ok=True)
            raise

        try:
            with self.transaction() as connection:
                connection.execute(
                    """INSERT INTO reflections(
                        id, course_id, position_ms, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?)""",
                    (reflection_id, course_id, position_ms, now, now),
                )
                connection.execute(
                    """INSERT INTO assets(
                        id, relative_path, kind, media_type,
                        byte_length, sha256, created_at
                    ) VALUES (?, ?, 'frame', 'image/png', ?, ?, ?)""",
                    (
                        frame_asset_id,
                        frame_relative_path,
                        len(frame_content),
                        hashlib.sha256(frame_content).hexdigest(),
                        now,
                    ),
                )
                connection.execute(
                    """INSERT INTO course_evidence(
                        id, reflection_id, captured_at_ms, frame_asset_id,
                        teacher_transcript, source_locator_json, created_at
                    ) VALUES (?, ?, ?, ?, NULL, NULL, ?)""",
                    (evidence_id, reflection_id, position_ms, frame_asset_id, now),
                )
                if audio_asset_id is not None and audio_content is not None:
                    connection.execute(
                        """INSERT INTO assets(
                            id, relative_path, kind, media_type,
                            byte_length, sha256, created_at
                        ) VALUES (?, ?, 'audio', 'audio/wav', ?, ?, ?)""",
                        (
                            audio_asset_id,
                            audio_relative_path,
                            len(audio_content),
                            hashlib.sha256(audio_content).hexdigest(),
                            now,
                        ),
                    )
                    connection.execute(
                        """INSERT INTO original_reflections(
                            id, reflection_id, audio_asset_id, raw_transcript,
                            transcript_engine, created_at
                        ) VALUES (?, ?, ?, NULL, NULL, ?)""",
                        (original_id, reflection_id, audio_asset_id, now),
                    )
                if text_entry_id is not None and normalized_text is not None:
                    role = "supplement" if mode == "voice" else "primary"
                    connection.execute(
                        """INSERT INTO original_text_entries(
                            id, reflection_id, role, sequence_index, body, created_at
                        ) VALUES (?, ?, ?, 0, ?, ?)""",
                        (text_entry_id, reflection_id, role, normalized_text, now),
                    )
                if screenshot_group_id is not None:
                    if connection.execute("SELECT id FROM screenshot_groups WHERE id=? AND course_id=?",
                                          (screenshot_group_id, course_id)).fetchone() is None:
                        raise ValueError("栏目不属于当前课程")
                    connection.execute("INSERT INTO screenshot_group_members VALUES (?,?)",
                                       (reflection_id, screenshot_group_id))
        except Exception:
            for destination in written_destinations:
                destination.unlink(missing_ok=True)
            raise

        return {
            "reflection_id": reflection_id,
            "frame_asset_id": frame_asset_id,
            "course_evidence_id": evidence_id,
            "audio_asset_id": audio_asset_id,
            "original_reflection_id": original_id,
            "text_entry_id": text_entry_id,
        }

    @staticmethod
    def _atomic_write_new(destination: Path, content: bytes) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise FileExistsError(destination)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.", dir=destination.parent
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, destination)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise

    def write_asset(
        self, relative_path: str, content: bytes, *, kind: str, media_type: str
    ) -> str:
        """Atomically create an asset and then register its verified metadata."""

        relative = _safe_relative_path(relative_path)
        expected_prefixes = {
            "audio": ("assets", "audio"),
            "frame": ("assets", "frames"),
            "screenshot": ("assets", "screenshots"),
        }
        expected = expected_prefixes.get(kind)
        if expected is None or relative.parts[:2] != expected:
            raise ValueError("asset kind does not match its managed directory")
        destination = self.layout.root.joinpath(*relative.parts)
        try:
            destination.relative_to(self.layout.root)
        except ValueError as error:
            raise ValueError("asset path escapes the data root") from error
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise FileExistsError(destination)

        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.", dir=destination.parent
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, destination)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise

        asset_id = _id()
        try:
            with self.transaction() as connection:
                connection.execute(
                    """INSERT INTO assets(
                        id, relative_path, kind, media_type,
                        byte_length, sha256, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        asset_id,
                        relative.as_posix(),
                        kind,
                        media_type,
                        len(content),
                        hashlib.sha256(content).hexdigest(),
                        _now(),
                    ),
                )
        except Exception:
            destination.unlink(missing_ok=True)
            raise
        return asset_id

    def add_original_reflection(
        self,
        reflection_id: str,
        audio_asset_id: str,
        raw_transcript: str | None,
        transcript_engine: str | None = None,
    ) -> str:
        original_id = _id()
        with self.transaction() as connection:
            connection.execute(
                """INSERT INTO original_reflections(
                    id, reflection_id, audio_asset_id, raw_transcript,
                    transcript_engine, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    original_id,
                    reflection_id,
                    audio_asset_id,
                    raw_transcript,
                    transcript_engine,
                    _now(),
                ),
            )
        return original_id

    def add_original_text_entry(
        self,
        reflection_id: str,
        body: str,
        *,
        role: str,
        sequence_index: int,
    ) -> str:
        """Append immutable text captured in the original reflection session."""

        if role not in {"primary", "supplement"}:
            raise ValueError("role must be primary or supplement")
        if sequence_index < 0:
            raise ValueError("sequence_index cannot be negative")
        if not body.strip():
            raise ValueError("original text cannot be empty")
        entry_id = _id()
        with self.transaction() as connection:
            connection.execute(
                """INSERT INTO original_text_entries(
                    id, reflection_id, role, sequence_index, body, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (entry_id, reflection_id, role, sequence_index, body, _now()),
            )
        return entry_id

    def list_original_text_entries(
        self, reflection_id: str
    ) -> list[dict[str, object]]:
        with self.connect() as connection:
            entries = connection.execute(
                """SELECT * FROM original_text_entries
                   WHERE reflection_id = ?
                   ORDER BY sequence_index, id""",
                (reflection_id,),
            ).fetchall()
        return [dict(entry) for entry in entries]

    def list_capture_records(self, course_id: str) -> list[dict[str, object]]:
        """Return durable capture components without collapsing their roles."""

        with self.connect() as connection:
            reflections = connection.execute(
                """SELECT r.id, r.course_id, r.position_ms,
                          r.created_at, r.updated_at,
                          o.id AS original_reflection_id,
                          o.raw_transcript,
                          a.relative_path AS audio_relative_path,
                          frame.relative_path AS frame_relative_path
                   FROM reflections AS r
                   LEFT JOIN original_reflections AS o
                     ON o.id = (
                        SELECT candidate.id
                        FROM original_reflections AS candidate
                        WHERE candidate.reflection_id = r.id
                        ORDER BY candidate.created_at, candidate.id
                        LIMIT 1
                     )
                   LEFT JOIN assets AS a ON a.id = o.audio_asset_id
                   LEFT JOIN course_evidence AS evidence
                     ON evidence.id = (
                        SELECT candidate.id
                        FROM course_evidence AS candidate
                        WHERE candidate.reflection_id = r.id
                        ORDER BY candidate.created_at, candidate.id
                        LIMIT 1
                     )
                   LEFT JOIN assets AS frame ON frame.id = evidence.frame_asset_id
                   WHERE r.course_id = ? AND r.deleted_at IS NULL
                   ORDER BY r.created_at DESC, r.rowid DESC""",
                (course_id,),
            ).fetchall()
            records: list[dict[str, object]] = []
            for reflection in reflections:
                reflection_id = str(reflection["id"])
                text_entries = connection.execute(
                    """SELECT role, sequence_index, body, created_at
                       FROM original_text_entries
                       WHERE reflection_id = ?
                       ORDER BY sequence_index, created_at, id""",
                    (reflection_id,),
                ).fetchall()
                follow_ups = connection.execute(
                    """SELECT follow_up_note, created_at
                       FROM provisional_understandings
                       WHERE reflection_id = ?
                         AND follow_up_note IS NOT NULL
                         AND trim(follow_up_note) <> ''
                       ORDER BY created_at, rowid""",
                    (reflection_id,),
                ).fetchall()
                understanding_snapshots = connection.execute(
                    """SELECT id, explanation, application_idea, question,
                              created_at
                       FROM provisional_understandings
                       WHERE reflection_id = ?
                         AND (
                              explanation IS NOT NULL
                           OR application_idea IS NOT NULL
                           OR question IS NOT NULL
                         )
                       ORDER BY created_at, rowid""",
                    (reflection_id,),
                ).fetchall()
                learner_revisions = []
                if reflection["original_reflection_id"] is not None:
                    learner_revisions = connection.execute(
                        """SELECT corrected_transcript, created_at
                           FROM learner_revisions
                           WHERE original_reflection_id = ?
                           ORDER BY created_at, rowid""",
                        (reflection["original_reflection_id"],),
                    ).fetchall()
                screenshot_notes = connection.execute(
                    "SELECT body, created_at FROM screenshot_note_versions WHERE reflection_id = ? ORDER BY created_at, rowid",
                    (reflection_id,),
                ).fetchall()
                record = dict(reflection)
                record["screenshot_notes"] = [dict(note) for note in screenshot_notes]
                record["text_entries"] = [dict(entry) for entry in text_entries]
                record["follow_up_notes"] = [dict(note) for note in follow_ups]
                record["understanding_snapshots"] = [
                    dict(snapshot) for snapshot in understanding_snapshots
                ]
                record["learner_revisions"] = [
                    dict(revision) for revision in learner_revisions
                ]
                records.append(record)
        return records

    def get_agent_analysis_context(self, reflection_id: str) -> dict[str, object]:
        """Return filtered folder-workflow inputs without collapsing their roles."""

        with self.connect() as connection:
            reflection = connection.execute(
                """SELECT id, course_id, position_ms, created_at
                   FROM reflections WHERE id = ? AND deleted_at IS NULL""",
                (reflection_id,),
            ).fetchone()
            if reflection is None:
                raise KeyError(reflection_id)
            evidence = connection.execute(
                """SELECT evidence.id, evidence.captured_at_ms,
                          evidence.teacher_transcript, evidence.frame_asset_id,
                          frame.relative_path AS frame_relative_path,
                          frame.sha256 AS frame_sha256
                   FROM course_evidence AS evidence
                   LEFT JOIN assets AS frame ON frame.id = evidence.frame_asset_id
                   WHERE evidence.reflection_id = ?
                   ORDER BY evidence.created_at, evidence.rowid
                   LIMIT 1""",
                (reflection_id,),
            ).fetchone()
            human_revision = connection.execute(
                """SELECT revision.id, revision.corrected_transcript AS body
                   FROM learner_revisions AS revision
                   JOIN original_reflections AS original
                     ON original.id = revision.original_reflection_id
                   WHERE original.reflection_id = ?
                   ORDER BY revision.created_at DESC, revision.rowid DESC
                   LIMIT 1""",
                (reflection_id,),
            ).fetchone()
            machine_transcript = connection.execute(
                """SELECT result.id, result.raw_transcript AS body
                   FROM transcription_results AS result
                   JOIN transcription_attempts AS attempt
                     ON attempt.id = result.attempt_id
                   JOIN original_reflections AS original
                     ON original.id = attempt.original_reflection_id
                   WHERE original.reflection_id = ?
                     AND attempt.status = 'succeeded'
                   ORDER BY attempt.attempt_number DESC
                   LIMIT 1""",
                (reflection_id,),
            ).fetchone()
            legacy_transcript = connection.execute(
                """SELECT id, raw_transcript AS body
                   FROM original_reflections
                   WHERE reflection_id = ?
                     AND raw_transcript IS NOT NULL
                     AND trim(raw_transcript) <> ''
                   ORDER BY created_at DESC, rowid DESC
                   LIMIT 1""",
                (reflection_id,),
            ).fetchone()
            original_text = connection.execute(
                """SELECT id, role, body
                   FROM original_text_entries
                   WHERE reflection_id = ?
                   ORDER BY sequence_index, created_at, rowid""",
                (reflection_id,),
            ).fetchall()
            understandings = connection.execute(
                """SELECT id, explanation, application_idea, question,
                          created_at
                   FROM provisional_understandings
                   WHERE reflection_id = ?
                     AND (
                          explanation IS NOT NULL
                       OR application_idea IS NOT NULL
                       OR question IS NOT NULL
                     )
                   ORDER BY created_at, rowid""",
                (reflection_id,),
            ).fetchall()
        return {
            "reflection": dict(reflection),
            "course_evidence": None if evidence is None else dict(evidence),
            "human_revision": (
                None if human_revision is None else dict(human_revision)
            ),
            "machine_transcript": (
                None if machine_transcript is None else dict(machine_transcript)
            ),
            "legacy_transcript": (
                None if legacy_transcript is None else dict(legacy_transcript)
            ),
            "original_text_entries": [dict(entry) for entry in original_text],
            "understanding_snapshots": [dict(row) for row in understandings],
        }

    def add_ai_annotation(
        self,
        reflection_id: str,
        *,
        body: str,
        evidence_refs: dict[str, object],
        provider: str,
        model: str,
    ) -> str:
        """Append one attributed final AI note with validated v1 references."""

        normalized_body = body.strip()
        normalized_provider = provider.strip()
        normalized_model = model.strip()
        if not normalized_body:
            raise ValueError("AI annotation body cannot be empty")
        if not normalized_provider or not normalized_model:
            raise ValueError("AI annotation requires provider and model attribution")
        self._validate_ai_evidence_refs(reflection_id, evidence_refs)
        annotation_id = _id()
        refs_json = json.dumps(
            evidence_refs, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        with self.transaction() as connection:
            self._validate_ai_evidence_membership(
                connection, reflection_id, evidence_refs
            )
            connection.execute(
                """INSERT INTO ai_annotations(
                       id, reflection_id, body, evidence_refs_json,
                       provider, model, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    annotation_id,
                    reflection_id,
                    normalized_body,
                    refs_json,
                    normalized_provider,
                    normalized_model,
                    _now(),
                ),
            )
        return annotation_id

    def list_ai_annotations(
        self, reflection_id: str
    ) -> list[dict[str, object]]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT id, reflection_id, body, evidence_refs_json,
                          provider, model, created_at
                   FROM ai_annotations
                   WHERE reflection_id = ?
                   ORDER BY created_at, rowid""",
                (reflection_id,),
            ).fetchall()
        results: list[dict[str, object]] = []
        for row in rows:
            result = dict(row)
            result["evidence_refs"] = json.loads(
                str(result.pop("evidence_refs_json"))
            )
            results.append(result)
        return results

    @staticmethod
    def _validate_ai_evidence_refs(
        reflection_id: str, evidence_refs: dict[str, object]
    ) -> None:
        required = {
            "schema",
            "reflection_id",
            "course_evidence",
            "learner_input",
            "typed_supplements",
            "understanding_snapshot",
            "prompt_contract",
            "course_grounding",
        }
        if set(evidence_refs) != required:
            raise ValueError("AI evidence references do not match the v1 contract")
        if evidence_refs["schema"] != "recallframe.ai-evidence-refs.v1":
            raise ValueError("unsupported AI evidence reference schema")
        if evidence_refs["reflection_id"] != reflection_id:
            raise ValueError("AI evidence reflection does not match the annotation")
        if evidence_refs["prompt_contract"] not in {
            "recallframe.comparison.v1",
            "recallframe.agent-folder-analysis.v1",
            "recallframe.gpt-folder-analysis.v1",  # Previously exported packages
        }:
            raise ValueError("unsupported analysis prompt contract")
        if evidence_refs["course_grounding"] not in {"grounded", "DATA_GAP"}:
            raise ValueError("invalid AI comparison grounding state")
        course = evidence_refs["course_evidence"]
        learner = evidence_refs["learner_input"]
        understanding = evidence_refs["understanding_snapshot"]
        supplements = evidence_refs["typed_supplements"]
        if not all(isinstance(value, dict) for value in (course, learner, understanding)):
            raise ValueError("AI evidence reference components must be objects")
        if not isinstance(supplements, list) or any(
            not isinstance(value, dict)
            or set(value) != {"id", "content_sha256"}
            for value in supplements
        ):
            raise ValueError("AI typed supplement references are invalid")
        if set(course) != {
            "id",
            "frame_asset_id",
            "frame_sha256",
            "teacher_transcript_present",
        }:
            raise ValueError("AI course evidence references are invalid")
        if set(learner) != {"kind", "id", "content_sha256"}:
            raise ValueError("AI learner input references are invalid")
        if learner["kind"] not in {
            "human_revision",
            "machine_transcript",
            "original_text",
        }:
            raise ValueError("AI learner input kind is invalid")
        if set(understanding) != {"id", "content_sha256"}:
            raise ValueError("AI understanding references are invalid")
        for digest in (
            course.get("frame_sha256"),
            learner.get("content_sha256"),
            understanding.get("content_sha256"),
            *(supplement.get("content_sha256") for supplement in supplements),
        ):
            if digest is None:
                continue
            if not isinstance(digest, str) or len(digest) != 64 or any(
                character not in "0123456789abcdef" for character in digest
            ):
                raise ValueError("AI evidence hashes must be SHA-256 hex digests")

    @staticmethod
    def _validate_ai_evidence_membership(
        connection: sqlite3.Connection,
        reflection_id: str,
        evidence_refs: dict[str, object],
    ) -> None:
        course = evidence_refs["course_evidence"]
        learner = evidence_refs["learner_input"]
        understanding_ref = evidence_refs["understanding_snapshot"]
        supplement_refs = evidence_refs["typed_supplements"]

        course_id = course["id"]
        if course_id is None:
            if any(
                course[key] is not None
                for key in ("frame_asset_id", "frame_sha256")
            ) or course["teacher_transcript_present"] is not False:
                raise ValueError("empty AI course evidence must not claim content")
            teacher_present = False
        else:
            course_row = connection.execute(
                """SELECT evidence.frame_asset_id, evidence.teacher_transcript,
                          frame.sha256 AS frame_sha256
                   FROM course_evidence AS evidence
                   LEFT JOIN assets AS frame ON frame.id = evidence.frame_asset_id
                   WHERE evidence.id = ? AND evidence.reflection_id = ?""",
                (course_id, reflection_id),
            ).fetchone()
            if course_row is None:
                raise ValueError("AI course evidence does not belong to reflection")
            teacher_present = bool(
                course_row["teacher_transcript"]
                and str(course_row["teacher_transcript"]).strip()
            )
            if (
                course["frame_asset_id"] != course_row["frame_asset_id"]
                or course["frame_sha256"] != course_row["frame_sha256"]
                or course["teacher_transcript_present"] is not teacher_present
            ):
                raise ValueError("AI course evidence metadata does not match storage")
        expected_grounding = "grounded" if teacher_present else "DATA_GAP"
        if evidence_refs["course_grounding"] != expected_grounding:
            raise ValueError("AI grounding does not match stored course evidence")

        learner_kind = str(learner["kind"])
        learner_id = learner["id"]
        learner_text: str | None = None
        if learner_kind == "human_revision":
            row = connection.execute(
                """SELECT revision.corrected_transcript AS body
                   FROM learner_revisions AS revision
                   JOIN original_reflections AS original
                     ON original.id = revision.original_reflection_id
                   WHERE revision.id = ? AND original.reflection_id = ?""",
                (learner_id, reflection_id),
            ).fetchone()
            learner_text = None if row is None else str(row["body"]).strip()
        elif learner_kind == "machine_transcript":
            row = connection.execute(
                """SELECT result.raw_transcript AS body
                   FROM transcription_results AS result
                   JOIN transcription_attempts AS attempt
                     ON attempt.id = result.attempt_id
                   JOIN original_reflections AS original
                     ON original.id = attempt.original_reflection_id
                   WHERE result.id = ? AND original.reflection_id = ?""",
                (learner_id, reflection_id),
            ).fetchone()
            if row is None:
                row = connection.execute(
                    """SELECT raw_transcript AS body
                       FROM original_reflections
                       WHERE id = ? AND reflection_id = ?""",
                    (learner_id, reflection_id),
                ).fetchone()
            learner_text = None if row is None else str(row["body"]).strip()
        else:
            row = connection.execute(
                """SELECT body FROM original_text_entries
                   WHERE id = ? AND reflection_id = ?""",
                (learner_id, reflection_id),
            ).fetchone()
            learner_text = None if row is None else str(row["body"]).strip()
        if not learner_text:
            raise ValueError("AI learner input does not belong to reflection")
        if hashlib.sha256(learner_text.encode("utf-8")).hexdigest() != learner[
            "content_sha256"
        ]:
            raise ValueError("AI learner input hash does not match storage")

        for supplement_ref in supplement_refs:
            supplement = connection.execute(
                """SELECT body FROM original_text_entries
                   WHERE id = ? AND reflection_id = ? AND role = 'supplement'""",
                (supplement_ref["id"], reflection_id),
            ).fetchone()
            if supplement is None:
                raise ValueError("AI typed supplement does not belong to reflection")
            supplement_text = str(supplement["body"]).strip()
            if hashlib.sha256(supplement_text.encode("utf-8")).hexdigest() != (
                supplement_ref["content_sha256"]
            ):
                raise ValueError("AI typed supplement hash does not match storage")

        understanding = connection.execute(
            """SELECT explanation, application_idea, question
               FROM provisional_understandings
               WHERE id = ? AND reflection_id = ?""",
            (understanding_ref["id"], reflection_id),
        ).fetchone()
        if understanding is None:
            raise ValueError("AI understanding snapshot does not belong to reflection")
        def normalized_optional_text(value: object) -> str | None:
            text = "" if value is None else str(value).strip()
            return text or None

        understanding_payload = json.dumps(
            {
                "explanation": normalized_optional_text(
                    understanding["explanation"]
                ),
                "application_idea": normalized_optional_text(
                    understanding["application_idea"]
                ),
                "question": normalized_optional_text(understanding["question"]),
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        if hashlib.sha256(understanding_payload.encode("utf-8")).hexdigest() != (
            understanding_ref["content_sha256"]
        ):
            raise ValueError("AI understanding snapshot hash does not match storage")

    def get_original_audio_for_reflection(
        self, reflection_id: str
    ) -> dict[str, object]:
        """Return the immutable original-audio identity for one voice record."""

        with self.connect() as connection:
            row = connection.execute(
                """SELECT o.id AS original_reflection_id,
                          o.reflection_id,
                          a.id AS audio_asset_id,
                          a.relative_path AS audio_relative_path,
                          a.byte_length AS audio_byte_length,
                          a.sha256 AS audio_sha256
                   FROM original_reflections AS o
                   JOIN assets AS a ON a.id = o.audio_asset_id
                   WHERE o.reflection_id = ? AND a.deleted_at IS NULL
                   ORDER BY o.created_at, o.id
                   LIMIT 1""",
                (reflection_id,),
            ).fetchone()
        if row is None:
            raise KeyError(reflection_id)
        return dict(row)

    def create_transcription_attempt(
        self,
        reflection_id: str,
        *,
        adapter_id: str,
        adapter_version: str | None = None,
        model_id: str | None = None,
        configuration: dict[str, object] | None = None,
        retry_of_attempt_id: str | None = None,
    ) -> dict[str, object]:
        """Create one queued attempt without rewriting original evidence."""

        normalized_adapter = adapter_id.strip()
        if not normalized_adapter:
            raise ValueError("adapter_id cannot be empty")
        configuration_json = json.dumps(
            configuration or {}, ensure_ascii=False, sort_keys=True
        )
        attempt_id = _id()
        now = _now()
        with self.transaction() as connection:
            audio = connection.execute(
                """SELECT o.id AS original_reflection_id,
                          a.relative_path AS audio_relative_path,
                          a.byte_length AS audio_byte_length,
                          a.sha256 AS audio_sha256
                   FROM original_reflections AS o
                   JOIN assets AS a ON a.id = o.audio_asset_id
                   WHERE o.reflection_id = ? AND a.deleted_at IS NULL
                   ORDER BY o.created_at, o.id
                   LIMIT 1""",
                (reflection_id,),
            ).fetchone()
            if audio is None:
                raise KeyError(reflection_id)
            previous = connection.execute(
                """SELECT id, attempt_number, status
                   FROM transcription_attempts
                   WHERE original_reflection_id = ?
                   ORDER BY attempt_number DESC
                   LIMIT 1""",
                (audio["original_reflection_id"],),
            ).fetchone()
            if previous is None:
                if retry_of_attempt_id is not None:
                    raise ValueError("first transcription attempt cannot be a retry")
                attempt_number = 1
            else:
                if retry_of_attempt_id != previous["id"]:
                    raise ValueError("retry must reference the latest transcription attempt")
                if previous["status"] not in {
                    "succeeded",
                    "failed",
                    "cancelled",
                    "interrupted",
                }:
                    raise RuntimeError("a transcription attempt is already active")
                attempt_number = int(previous["attempt_number"]) + 1
            connection.execute(
                """INSERT INTO transcription_attempts(
                       id, original_reflection_id, attempt_number,
                       retry_of_attempt_id, adapter_id, adapter_version,
                       model_id, configuration_json, input_audio_sha256,
                       input_audio_byte_length, status, created_at, updated_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)""",
                (
                    attempt_id,
                    audio["original_reflection_id"],
                    attempt_number,
                    retry_of_attempt_id,
                    normalized_adapter,
                    adapter_version,
                    model_id,
                    configuration_json,
                    audio["audio_sha256"],
                    audio["audio_byte_length"],
                    now,
                    now,
                ),
            )
        result = self.get_transcription_attempt(attempt_id)
        result["audio_relative_path"] = audio["audio_relative_path"]
        return result

    def get_transcription_attempt(self, attempt_id: str) -> dict[str, object]:
        with self.connect() as connection:
            row = connection.execute(
                """SELECT attempt.*, original.reflection_id,
                          result.id AS result_id,
                          result.raw_transcript, result.detected_language,
                          result.result_format, result.details_json,
                          result.created_at AS result_created_at
                   FROM transcription_attempts AS attempt
                   JOIN original_reflections AS original
                     ON original.id = attempt.original_reflection_id
                   LEFT JOIN transcription_results AS result
                     ON result.attempt_id = attempt.id
                   WHERE attempt.id = ?""",
                (attempt_id,),
            ).fetchone()
        if row is None:
            raise KeyError(attempt_id)
        return dict(row)

    def list_transcription_attempts(
        self, reflection_id: str
    ) -> list[dict[str, object]]:
        """Return every attempt so retry history is never collapsed."""

        with self.connect() as connection:
            rows = connection.execute(
                """SELECT attempt.*, original.reflection_id,
                          result.id AS result_id,
                          result.raw_transcript, result.detected_language,
                          result.result_format, result.details_json,
                          result.created_at AS result_created_at
                   FROM transcription_attempts AS attempt
                   JOIN original_reflections AS original
                     ON original.id = attempt.original_reflection_id
                   LEFT JOIN transcription_results AS result
                     ON result.attempt_id = attempt.id
                   WHERE original.reflection_id = ?
                   ORDER BY attempt.attempt_number""",
                (reflection_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def start_transcription_attempt(self, attempt_id: str) -> dict[str, object]:
        now = _now()
        with self.transaction() as connection:
            cursor = connection.execute(
                """UPDATE transcription_attempts
                   SET status = 'running', started_at = ?, updated_at = ?
                   WHERE id = ? AND status = 'queued'""",
                (now, now, attempt_id),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("transcription attempt is not queued")
        return self.get_transcription_attempt(attempt_id)

    def request_transcription_cancel(self, attempt_id: str) -> dict[str, object]:
        """Request cooperative cancellation, or cancel a queued attempt directly."""

        now = _now()
        with self.transaction() as connection:
            row = connection.execute(
                "SELECT status FROM transcription_attempts WHERE id = ?",
                (attempt_id,),
            ).fetchone()
            if row is None:
                raise KeyError(attempt_id)
            if row["status"] == "queued":
                connection.execute(
                    """UPDATE transcription_attempts
                       SET status = 'cancelled', finished_at = ?, updated_at = ?
                       WHERE id = ?""",
                    (now, now, attempt_id),
                )
            elif row["status"] == "running":
                connection.execute(
                    """UPDATE transcription_attempts
                       SET status = 'cancel_requested', cancel_requested_at = ?,
                           updated_at = ?
                       WHERE id = ?""",
                    (now, now, attempt_id),
                )
        return self.get_transcription_attempt(attempt_id)

    def finish_transcription_cancelled(self, attempt_id: str) -> dict[str, object]:
        now = _now()
        with self.transaction() as connection:
            cursor = connection.execute(
                """UPDATE transcription_attempts
                   SET status = 'cancelled', finished_at = ?, updated_at = ?
                   WHERE id = ? AND status = 'cancel_requested'""",
                (now, now, attempt_id),
            )
            if cursor.rowcount != 1:
                row = connection.execute(
                    "SELECT status FROM transcription_attempts WHERE id = ?",
                    (attempt_id,),
                ).fetchone()
                if row is None:
                    raise KeyError(attempt_id)
                if row["status"] != "cancelled":
                    raise RuntimeError("transcription cancellation was not requested")
        return self.get_transcription_attempt(attempt_id)

    def complete_transcription_attempt(
        self,
        attempt_id: str,
        raw_transcript: str,
        *,
        detected_language: str | None = None,
        result_format: str = "plain_text_v1",
        details: dict[str, object] | None = None,
    ) -> dict[str, object]:
        """Insert an immutable result and success state in one transaction."""

        result_id = _id()
        now = _now()
        details_json = json.dumps(details or {}, ensure_ascii=False, sort_keys=True)
        with self.transaction() as connection:
            connection.execute(
                """INSERT INTO transcription_results(
                       id, attempt_id, raw_transcript, detected_language,
                       result_format, details_json, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    result_id,
                    attempt_id,
                    raw_transcript,
                    detected_language,
                    result_format,
                    details_json,
                    now,
                ),
            )
            cursor = connection.execute(
                """UPDATE transcription_attempts
                   SET status = 'succeeded', finished_at = ?, updated_at = ?
                   WHERE id = ? AND status = 'running'""",
                (now, now, attempt_id),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("transcription attempt is no longer running")
        return self.get_transcription_attempt(attempt_id)

    def fail_transcription_attempt(
        self, attempt_id: str, *, code: str, message: str
    ) -> dict[str, object]:
        normalized_code = code.strip()[:128]
        normalized_message = message.strip()[:2000]
        if not normalized_code or not normalized_message:
            raise ValueError("transcription failure requires a code and message")
        now = _now()
        with self.transaction() as connection:
            cursor = connection.execute(
                """UPDATE transcription_attempts
                   SET status = 'failed', failure_code = ?, failure_message = ?,
                       finished_at = ?, updated_at = ?
                   WHERE id = ? AND status IN ('queued', 'running')""",
                (normalized_code, normalized_message, now, now, attempt_id),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("transcription attempt cannot fail from its current state")
        return self.get_transcription_attempt(attempt_id)

    def interrupt_active_transcriptions(self) -> int:
        """Mark jobs left active by a prior process as safely retryable."""

        now = _now()
        with self.transaction() as connection:
            rows = connection.execute(
                """SELECT id FROM transcription_attempts
                   WHERE status IN ('queued', 'running', 'cancel_requested')"""
            ).fetchall()
            for row in rows:
                connection.execute(
                    """UPDATE transcription_attempts
                       SET status = 'interrupted',
                           failure_code = 'process_interrupted',
                           failure_message = 'The previous process ended before transcription completed.',
                           finished_at = ?, updated_at = ?
                       WHERE id = ?""",
                    (now, now, row["id"]),
                )
        return len(rows)

    def add_follow_up_note(self, reflection_id: str, body: str) -> str:
        """Append a later learner thought without changing original evidence."""

        normalized = body.strip()
        if not normalized:
            raise ValueError("follow-up note cannot be empty")
        note_id = _id()
        with self.transaction() as connection:
            connection.execute(
                """INSERT INTO provisional_understandings(
                       id, reflection_id, follow_up_note, created_at
                   ) VALUES (?, ?, ?, ?)""",
                (note_id, reflection_id, normalized, _now()),
            )
        return note_id

    def add_understanding_snapshot(
        self,
        reflection_id: str,
        *,
        explanation: str,
        application_idea: str,
        question: str,
    ) -> str:
        """Append one provisional three-part understanding snapshot."""

        normalized = tuple(
            value.strip() for value in (explanation, application_idea, question)
        )
        if not any(normalized):
            raise ValueError("understanding snapshot cannot be empty")
        snapshot_id = _id()
        with self.transaction() as connection:
            connection.execute(
                """INSERT INTO provisional_understandings(
                       id, reflection_id, explanation, application_idea,
                       question, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    snapshot_id,
                    reflection_id,
                    normalized[0] or None,
                    normalized[1] or None,
                    normalized[2] or None,
                    _now(),
                ),
            )
        return snapshot_id

    def add_screenshot_note(self, reflection_id: str, body: str) -> str:
        normalized = body.strip()
        if not normalized:
            raise ValueError("screenshot note cannot be empty")
        note_id = _id()
        with self.transaction() as connection:
            record = connection.execute(
                "SELECT id FROM reflections WHERE id = ? AND deleted_at IS NULL", (reflection_id,)
            ).fetchone()
            if record is None:
                raise KeyError(reflection_id)
            connection.execute(
                "INSERT INTO screenshot_note_versions(id, reflection_id, body, created_at) VALUES (?, ?, ?, ?)",
                (note_id, reflection_id, normalized, _now()),
            )
        return note_id

    def add_learner_revision(
        self, reflection_id: str, corrected_transcript: str
    ) -> str:
        """Append a human transcript revision for the immutable original audio."""

        normalized = corrected_transcript.strip()
        if not normalized:
            raise ValueError("corrected transcript cannot be empty")
        revision_id = _id()
        with self.transaction() as connection:
            original = connection.execute(
                """SELECT id FROM original_reflections
                   WHERE reflection_id = ?
                   ORDER BY created_at, id
                   LIMIT 1""",
                (reflection_id,),
            ).fetchone()
            if original is None:
                raise KeyError(reflection_id)
            connection.execute(
                """INSERT INTO learner_revisions(
                       id, original_reflection_id, corrected_transcript, created_at
                   ) VALUES (?, ?, ?, ?)""",
                (revision_id, original["id"], normalized, _now()),
            )
        return revision_id

    def add_text_entry_revision(
        self, original_text_entry_id: str, revised_text: str
    ) -> str:
        """Append a correction without overwriting the original typed text."""

        if not revised_text.strip():
            raise ValueError("revised text cannot be empty")
        revision_id = _id()
        with self.transaction() as connection:
            connection.execute(
                """INSERT INTO text_entry_revisions(
                    id, original_text_entry_id, revised_text, created_at
                ) VALUES (?, ?, ?, ?)""",
                (revision_id, original_text_entry_id, revised_text, _now()),
            )
        return revision_id

    def get_default_capture_mode(self) -> str:
        with self.connect() as connection:
            row = connection.execute(
                """SELECT default_mode FROM capture_preferences
                   WHERE singleton_id = 1"""
            ).fetchone()
        if row is None:
            raise RuntimeError("capture preference is missing")
        return str(row["default_mode"])

    def set_default_capture_mode(self, mode: str) -> None:
        """Persist an explicit user choice; callers must not infer a preference."""

        if mode not in {"voice", "text"}:
            raise ValueError("capture mode must be voice or text")
        with self.transaction() as connection:
            cursor = connection.execute(
                """UPDATE capture_preferences
                   SET default_mode = ?, updated_at = ?
                   WHERE singleton_id = 1""",
                (mode, _now()),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("capture preference is missing")

    def relink_video(
        self,
        video_source_id: str,
        replacement_path: Path | str,
        *,
        observed_fingerprint_sha256: str | None,
        confirmed: bool,
        file_size: int | None = None,
        mtime_ns: int | None = None,
    ) -> str:
        """Rebind a moved video only after the caller records user confirmation."""

        if not confirmed:
            raise PermissionError("video relink requires explicit user confirmation")
        replacement = str(Path(replacement_path))
        event_id = _id()
        with self.transaction() as connection:
            source = connection.execute(
                "SELECT local_path, fingerprint_sha256 FROM video_sources WHERE id = ?",
                (video_source_id,),
            ).fetchone()
            if source is None:
                raise KeyError(video_source_id)
            expected = source["fingerprint_sha256"]
            if expected and observed_fingerprint_sha256 != expected:
                raise ValueError("replacement video fingerprint does not match")
            now = _now()
            connection.execute(
                """INSERT INTO video_relink_events(
                    id, video_source_id, previous_path, replacement_path,
                    expected_fingerprint_sha256, observed_fingerprint_sha256,
                    confirmed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    event_id,
                    video_source_id,
                    source["local_path"],
                    replacement,
                    expected,
                    observed_fingerprint_sha256,
                    now,
                ),
            )
            connection.execute(
                """UPDATE video_sources
                   SET local_path = ?, file_size = COALESCE(?, file_size),
                       mtime_ns = COALESCE(?, mtime_ns),
                       fingerprint_sha256 = COALESCE(?, fingerprint_sha256),
                       availability = 'present', updated_at = ?
                   WHERE id = ?""",
                (
                    replacement,
                    file_size,
                    mtime_ns,
                    observed_fingerprint_sha256,
                    now,
                    video_source_id,
                ),
            )
        return event_id

    def delete_reflection(self, course_id: str, reflection_id: str) -> None:
        """Remove a thought from active views without destroying original evidence."""
        with self.transaction() as connection:
            cursor = connection.execute(
                """UPDATE reflections SET deleted_at = ?, updated_at = ?
                   WHERE id = ? AND course_id = ? AND deleted_at IS NULL""",
                (_now(), _now(), reflection_id, course_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(reflection_id)

    def move_asset_to_trash(self, asset_id: str) -> str:
        """Move a non-original asset to recoverable trash and record its metadata."""

        trash_id = _id()
        moved = False
        source: Path | None = None
        destination: Path | None = None
        try:
            with self.transaction() as connection:
                asset = connection.execute(
                    "SELECT * FROM assets WHERE id = ? AND deleted_at IS NULL", (asset_id,)
                ).fetchone()
                if asset is None:
                    raise KeyError(asset_id)
                relative = _safe_relative_path(asset["relative_path"])
                source = self.layout.root.joinpath(*relative.parts)
                trash_relative = PurePosixPath("trash") / trash_id / relative.name
                destination = self.layout.root.joinpath(*trash_relative.parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                if source.exists():
                    os.replace(source, destination)
                    moved = True
                now = _now()
                connection.execute(
                    "UPDATE assets SET deleted_at = ? WHERE id = ?", (now, asset_id)
                )
                connection.execute(
                    """INSERT INTO trash_entries(
                        id, entity_type, entity_id, original_relative_path,
                        trash_relative_path, snapshot_json, trashed_at
                    ) VALUES (?, 'asset', ?, ?, ?, ?, ?)""",
                    (
                        trash_id,
                        asset_id,
                        relative.as_posix(),
                        trash_relative.as_posix(),
                        json.dumps(dict(asset), ensure_ascii=False, sort_keys=True),
                        now,
                    ),
                )
        except Exception:
            if moved and source is not None and destination is not None and destination.exists():
                source.parent.mkdir(parents=True, exist_ok=True)
                os.replace(destination, source)
            raise
        return trash_id

    def restore_asset_from_trash(self, trash_id: str) -> None:
        """Restore one recoverable asset unless its original path is occupied."""

        moved = False
        source: Path | None = None
        destination: Path | None = None
        try:
            with self.transaction() as connection:
                entry = connection.execute(
                    """SELECT * FROM trash_entries
                       WHERE id = ? AND entity_type = 'asset'
                         AND restored_at IS NULL AND purged_at IS NULL""",
                    (trash_id,),
                ).fetchone()
                if entry is None:
                    raise KeyError(trash_id)
                trash_relative = _safe_relative_path(entry["trash_relative_path"])
                original_relative = _safe_relative_path(entry["original_relative_path"])
                source = self.layout.root.joinpath(*trash_relative.parts)
                destination = self.layout.root.joinpath(*original_relative.parts)
                if not source.is_file():
                    raise FileNotFoundError(source)
                if destination.exists():
                    raise FileExistsError(destination)
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.replace(source, destination)
                moved = True
                now = _now()
                connection.execute(
                    "UPDATE assets SET deleted_at = NULL WHERE id = ?",
                    (entry["entity_id"],),
                )
                connection.execute(
                    "UPDATE trash_entries SET restored_at = ? WHERE id = ?",
                    (now, trash_id),
                )
        except Exception:
            if moved and source is not None and destination is not None and destination.exists():
                source.parent.mkdir(parents=True, exist_ok=True)
                os.replace(destination, source)
            raise

    def backup_database(self, destination: Path | str) -> Path:
        """Create a consistent SQLite backup that can be integrity-checked."""

        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise FileExistsError(target)
        with self.connect() as source:
            with closing(sqlite3.connect(target)) as backup:
                source.backup(backup)
        return target

    @classmethod
    def restore_from_backup(
        cls, backup_path: Path | str, new_root: Path | str
    ) -> RecallFrameStore:
        """Restore a verified backup into a new, empty data root only."""

        source_path = Path(backup_path).resolve()
        if not source_path.is_file():
            raise FileNotFoundError(source_path)

        restored = cls(new_root)
        restored.layout.ensure()
        if restored.layout.database.exists():
            raise FileExistsError(restored.layout.database)

        source_uri = f"{source_path.as_uri()}?mode=ro"
        try:
            with closing(sqlite3.connect(source_uri, uri=True)) as source:
                if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("backup database failed integrity check")
                version = source.execute("PRAGMA user_version").fetchone()[0]
                if version > LATEST_SCHEMA_VERSION:
                    raise RuntimeError(
                        f"backup schema {version} is newer than supported "
                        f"{LATEST_SCHEMA_VERSION}"
                    )
                with closing(sqlite3.connect(restored.layout.database)) as destination:
                    source.backup(destination)

            restored.initialize()
            if not restored.integrity_check():
                raise ValueError("restored database failed integrity check")
        except Exception:
            restored.layout.database.unlink(missing_ok=True)
            raise
        return restored

    def integrity_check(self) -> bool:
        with self.connect() as connection:
            return connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


__all__ = ["LATEST_SCHEMA_VERSION", "RecallFrameStore"]
