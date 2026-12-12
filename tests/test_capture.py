from __future__ import annotations

import sqlite3
import struct
import tempfile
import unittest
import wave
import zlib
from pathlib import Path
from unittest.mock import patch

from recallframe.application import CaptureComposerService
from recallframe.storage import RecallFrameStore


def _write_synthetic_wav(path: Path) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(16_000)
        stream.writeframes(b"\x01\x00" * 320)
    return path.read_bytes()


def _synthetic_png(rgb: tuple[int, int, int] = (220, 30, 30)) -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"\x00" + bytes(rgb))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", pixels)
        + chunk(b"IEND", b"")
    )


class CaptureComposerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.store = RecallFrameStore(Path(self.temporary.name) / "synthetic-store")
        self.store.initialize()
        self.course_id = self.store.create_course("Synthetic course")
        self.capture = CaptureComposerService(self.store)
        self.frame_png = _synthetic_png()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_locked_temporary_file_does_not_turn_committed_save_into_failure(self):
        draft = self.capture.new_audio_draft_path()
        expected = _write_synthetic_wav(draft)
        with patch.object(self.capture, "discard_audio_draft", side_effect=PermissionError(32, "locked")), \
             self.assertLogs("recallframe.application.capture", level="WARNING"):
            record_id = self.capture.commit_voice(
                course_id=self.course_id, position_ms=1234, audio_path=draft,
                supplement_text="preserved", frame_png=self.frame_png)
        record = self.capture.record(self.course_id, record_id)
        self.assertEqual(record.audio_path.read_bytes(), expected)
        self.assertEqual(len(self.capture.list_records(self.course_id)), 1)
        self.assertTrue(draft.exists())

    def test_voice_capture_commits_wav_and_supplement_then_removes_draft(self) -> None:
        draft = self.capture.new_audio_draft_path()
        expected_content = _write_synthetic_wav(draft)

        reflection_id = self.capture.commit_voice(
            course_id=self.course_id,
            position_ms=12_345,
            audio_path=draft,
            supplement_text="  Synthetic supplement  ",
            frame_png=self.frame_png,
        )

        self.assertFalse(draft.exists())
        with self.store.connect() as connection:
            reflection = connection.execute(
                "SELECT course_id, position_ms FROM reflections WHERE id = ?",
                (reflection_id,),
            ).fetchone()
            original = connection.execute(
                "SELECT audio_asset_id FROM original_reflections WHERE reflection_id = ?",
                (reflection_id,),
            ).fetchone()
            text = connection.execute(
                "SELECT role, body FROM original_text_entries WHERE reflection_id = ?",
                (reflection_id,),
            ).fetchone()
            asset = connection.execute(
                "SELECT relative_path, byte_length FROM assets WHERE id = ?",
                (original["audio_asset_id"],),
            ).fetchone()
            evidence = connection.execute(
                """SELECT captured_at_ms, frame_asset_id FROM course_evidence
                   WHERE reflection_id = ?""",
                (reflection_id,),
            ).fetchone()
            frame_asset = connection.execute(
                """SELECT relative_path, kind, media_type, byte_length, sha256
                   FROM assets WHERE id = ?""",
                (evidence["frame_asset_id"],),
            ).fetchone()
        self.assertEqual(reflection["course_id"], self.course_id)
        self.assertEqual(reflection["position_ms"], 12_345)
        self.assertEqual(text["role"], "supplement")
        self.assertEqual(text["body"], "Synthetic supplement")
        self.assertEqual(asset["byte_length"], len(expected_content))
        self.assertEqual(evidence["captured_at_ms"], 12_345)
        self.assertEqual(frame_asset["kind"], "frame")
        self.assertEqual(frame_asset["media_type"], "image/png")
        self.assertEqual(frame_asset["byte_length"], len(self.frame_png))
        self.assertEqual(len(frame_asset["sha256"]), 64)
        self.assertEqual(
            (self.store.layout.root / frame_asset["relative_path"]).read_bytes(),
            self.frame_png,
        )
        self.assertEqual(
            (self.store.layout.root / asset["relative_path"]).read_bytes(),
            expected_content,
        )

    def test_text_capture_commits_one_primary_entry_without_audio(self) -> None:
        reflection_id = self.capture.commit_text(
            course_id=self.course_id,
            position_ms=4_321,
            primary_text="  Synthetic primary thought  ",
            frame_png=self.frame_png,
        )

        with self.store.connect() as connection:
            entry = connection.execute(
                "SELECT role, body FROM original_text_entries WHERE reflection_id = ?",
                (reflection_id,),
            ).fetchone()
            audio_count = connection.execute(
                "SELECT count(*) FROM original_reflections"
            ).fetchone()[0]
            evidence = connection.execute(
                """SELECT captured_at_ms, frame_asset_id FROM course_evidence
                   WHERE reflection_id = ?""",
                (reflection_id,),
            ).fetchone()
        self.assertEqual(entry["role"], "primary")
        self.assertEqual(entry["body"], "Synthetic primary thought")
        self.assertEqual(audio_count, 0)
        self.assertEqual(evidence["captured_at_ms"], 4_321)
        self.assertIsNotNone(evidence["frame_asset_id"])
        self.assertEqual(len(list(self.store.layout.frames.glob("*.png"))), 1)

    def test_invalid_and_unmanaged_wav_files_are_rejected_without_writes(self) -> None:
        invalid = self.capture.new_audio_draft_path()
        invalid.write_bytes(b"not-a-wave-file")
        unmanaged = Path(self.temporary.name) / "outside.wav"
        _write_synthetic_wav(unmanaged)

        with self.assertRaisesRegex(ValueError, "valid PCM WAV"):
            self.capture.validate_audio_draft(invalid)
        with self.assertRaisesRegex(ValueError, "outside the managed"):
            self.capture.commit_voice(
                course_id=self.course_id,
                position_ms=1,
                audio_path=unmanaged,
                supplement_text="",
                frame_png=self.frame_png,
            )

        with self.store.connect() as connection:
            reflection_count = connection.execute(
                "SELECT count(*) FROM reflections"
            ).fetchone()[0]
            asset_count = connection.execute("SELECT count(*) FROM assets").fetchone()[0]
        self.assertEqual(reflection_count, 0)
        self.assertEqual(asset_count, 0)

    def test_invalid_frame_png_is_rejected_without_writes(self) -> None:
        with self.assertRaisesRegex(ValueError, "valid non-empty PNG"):
            self.capture.commit_text(
                course_id=self.course_id,
                position_ms=1_000,
                primary_text="Synthetic thought",
                frame_png=b"not-a-png",
            )

        with self.store.connect() as connection:
            reflection_count = connection.execute(
                "SELECT count(*) FROM reflections"
            ).fetchone()[0]
            asset_count = connection.execute("SELECT count(*) FROM assets").fetchone()[0]
        self.assertEqual(reflection_count, 0)
        self.assertEqual(asset_count, 0)
        self.assertEqual(list(self.store.layout.frames.iterdir()), [])

    def test_frame_file_write_failure_leaves_no_metadata_or_file(self) -> None:
        with patch(
            "recallframe.storage.store.os.replace",
            side_effect=OSError("synthetic frame write failure"),
        ):
            with self.assertRaisesRegex(OSError, "synthetic frame write failure"):
                self.capture.commit_text(
                    course_id=self.course_id,
                    position_ms=1_000,
                    primary_text="Synthetic thought",
                    frame_png=self.frame_png,
                )

        with self.store.connect() as connection:
            counts = {
                table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in ("reflections", "assets", "course_evidence")
            }
        self.assertEqual(counts, {table: 0 for table in counts})
        self.assertEqual(list(self.store.layout.frames.iterdir()), [])

    def test_commit_failure_rolls_back_metadata_and_managed_audio_asset(self) -> None:
        wav_path = Path(self.temporary.name) / "synthetic.wav"
        audio_content = _write_synthetic_wav(wav_path)

        with self.assertRaises(sqlite3.IntegrityError):
            self.store.commit_capture(
                "missing-course",
                500,
                mode="voice",
                frame_content=self.frame_png,
                audio_content=audio_content,
                text="retryable supplement",
            )

        with self.store.connect() as connection:
            counts = {
                table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in (
                    "reflections",
                    "assets",
                    "course_evidence",
                    "original_reflections",
                    "original_text_entries",
                )
            }
        self.assertEqual(counts, {table: 0 for table in counts})
        self.assertEqual(list(self.store.layout.audio.glob("*.wav")), [])
        self.assertEqual(list(self.store.layout.frames.glob("*.png")), [])

    def test_failed_voice_commit_preserves_valid_draft_for_retry(self) -> None:
        draft = self.capture.new_audio_draft_path()
        _write_synthetic_wav(draft)

        with self.assertRaises(sqlite3.IntegrityError):
            self.capture.commit_voice(
                course_id="missing-course",
                position_ms=500,
                audio_path=draft,
                supplement_text="Synthetic supplement",
                frame_png=self.frame_png,
            )

        self.assertTrue(draft.is_file())
        self.capture.validate_audio_draft(draft)
        self.capture.discard_audio_draft(draft)

    def test_records_preserve_original_roles_and_append_later_follow_up(self) -> None:
        draft = self.capture.new_audio_draft_path()
        _write_synthetic_wav(draft)
        voice_id = self.capture.commit_voice(
            course_id=self.course_id,
            position_ms=12_345,
            audio_path=draft,
            supplement_text="Original session supplement",
            frame_png=self.frame_png,
        )
        text_id = self.capture.commit_text(
            course_id=self.course_id,
            position_ms=23_456,
            primary_text="Original typed thought",
            frame_png=self.frame_png,
        )

        self.capture.append_transcript_revision(voice_id, "  First correction  ")
        self.capture.append_transcript_revision(voice_id, "Second correction")
        with self.assertRaises(KeyError):
            self.capture.append_transcript_revision(
                text_id, "Text-only records have no spoken transcript"
            )
        self.capture.append_follow_up(voice_id, "  A later idea  ")
        self.capture.append_understanding_snapshot(
            voice_id,
            explanation="First explanation",
            application_idea="First application",
            question="First question",
        )
        self.capture.append_understanding_snapshot(
            voice_id,
            explanation="Latest explanation",
            application_idea="Latest application",
            question="Latest question",
        )
        records = {
            record.reflection_id: record
            for record in self.capture.list_records(self.course_id)
        }

        voice = records[voice_id]
        self.assertEqual(voice.mode, "voice")
        self.assertTrue(voice.audio_path.is_file())
        self.assertTrue(voice.frame_path.is_file())
        self.assertEqual(voice.supplement_texts, ("Original session supplement",))
        self.assertEqual(
            voice.learner_revisions,
            ("First correction", "Second correction"),
        )
        self.assertEqual(voice.follow_up_notes, ("A later idea",))
        self.assertEqual(len(voice.understanding_snapshots), 2)
        self.assertEqual(
            voice.understanding_snapshots[-1].explanation,
            "Latest explanation",
        )
        self.assertEqual(
            voice.understanding_snapshots[0].application_idea,
            "First application",
        )
        text = records[text_id]
        self.assertEqual(text.mode, "text")
        self.assertIsNone(text.audio_path)
        self.assertTrue(text.frame_path.is_file())
        self.assertEqual(text.primary_text, "Original typed thought")
        self.assertEqual(text.learner_revisions, ())
        self.assertEqual(text.understanding_snapshots, ())

        with self.store.connect() as connection:
            original_text = connection.execute(
                "SELECT body FROM original_text_entries WHERE reflection_id = ?",
                (voice_id,),
            ).fetchone()[0]
            follow_up = connection.execute(
                """SELECT follow_up_note FROM provisional_understandings
                   WHERE reflection_id = ?""",
                (voice_id,),
            ).fetchone()[0]
        self.assertEqual(original_text, "Original session supplement")
        self.assertEqual(follow_up, "A later idea")


if __name__ == "__main__":
    unittest.main()
