from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from recallframe.storage import RecallFrameStore
from recallframe.storage.migrations import LATEST_SCHEMA_VERSION, MIGRATIONS


class StorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "synthetic-store"
        self.store = RecallFrameStore(self.root)
        self.store.initialize()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_follow_ups_keep_insertion_order_when_timestamps_tie(self) -> None:
        from unittest.mock import patch

        course = self.store.create_course("Synthetic lesson")
        record = self.store.create_reflection(course, 1000)
        asset = self.store.write_asset("assets/audio/test.wav", b"synthetic", kind="audio", media_type="audio/wav")
        self.store.add_original_reflection(record, asset, None)
        with patch("recallframe.storage.store._now", return_value="2026-01-01T00:00:00Z"), \
             patch("recallframe.storage.store._id", side_effect=["z", "a"]):
            self.store.add_follow_up_note(record, "first")
            self.store.add_follow_up_note(record, "second")
        notes = self.store.list_capture_records(course)[0]["follow_up_notes"]
        self.assertEqual([note["follow_up_note"] for note in notes], ["first", "second"])

    def test_initialize_creates_layout_and_is_idempotent(self) -> None:
        self.store.initialize()

        self.assertEqual(self.store.schema_version(), LATEST_SCHEMA_VERSION)
        self.assertTrue(self.store.layout.database.is_file())
        for directory in (
            self.store.layout.audio,
            self.store.layout.frames,
            self.store.layout.screenshots,
            self.store.layout.exports,
            self.store.layout.trash,
            self.store.layout.backups,
            self.store.layout.temporary,
        ):
            self.assertTrue(directory.is_dir())

        with self.store.connect() as connection:
            applied = connection.execute(
                "SELECT version, name FROM schema_migrations ORDER BY version"
            ).fetchall()
        self.assertEqual(
            [(row["version"], row["name"]) for row in applied],
            [
                (1, "initial_storage_foundation"),
                (2, "playback_position_recovery"),
                (3, "multimodal_original_input"),
                (4, "append_only_transcription_jobs"),
                (5, "playlist_removal_preserves_evidence"),
                (6, "frame_markup_versions"),
                (7, "screenshot_topic_groups"),
                (8, "screenshot_topic_description"),
                (9, "reserved"),
                (10, "screenshot_note_versions"),
            ],
        )

    def test_v9_screenshot_notes_upgrade_preserves_existing_supplements(self):
        legacy = RecallFrameStore(Path(self.temporary.name) / "v9-notes")
        legacy.layout.ensure()
        with closing(sqlite3.connect(legacy.layout.database)) as connection:
            for migration in MIGRATIONS[:9]:
                connection.executescript(migration.sql)
            connection.execute("PRAGMA user_version = 9")
            connection.commit()
        course = legacy.create_course("Synthetic")
        shot = legacy.commit_capture(course, 1000, mode="screenshot", frame_content=b"synthetic")
        rid = shot['reflection_id']
        legacy.add_follow_up_note(rid, "Old explanation")
        legacy.initialize()
        legacy.add_screenshot_note(rid, "Updated explanation")
        legacy.add_screenshot_note(rid, "Latest explanation")
        record = legacy.list_capture_records(course)[0]
        self.assertEqual(record['follow_up_notes'][0]['follow_up_note'], 'Old explanation')
        self.assertEqual([n['body'] for n in record['screenshot_notes']], ['Updated explanation', 'Latest explanation'])
        self.assertTrue(list(legacy.layout.backups.glob('pre-schema-v9-to-v10-*.sqlite3')))
        self.assertTrue(legacy.integrity_check())

    def test_playback_position_is_independent_and_upserted(self) -> None:
        course_id = self.store.create_course("Synthetic course", self.root / "video.mp4")
        with self.store.connect() as connection:
            source_id = connection.execute(
                "SELECT id FROM video_sources WHERE course_id = ?", (course_id,)
            ).fetchone()[0]

        self.assertIsNone(self.store.get_playback_position(source_id))
        self.store.save_playback_position(source_id, 1_234)
        self.store.save_playback_position(source_id, 5_678)

        self.assertEqual(self.store.get_playback_position(source_id), 5_678)
        with self.store.connect() as connection:
            count = connection.execute(
                "SELECT count(*) FROM playback_positions WHERE video_source_id = ?",
                (source_id,),
            ).fetchone()[0]
        self.assertEqual(count, 1)

        with self.assertRaises(ValueError):
            self.store.save_playback_position(source_id, -1)
        with self.assertRaises(KeyError):
            self.store.save_playback_position("missing-source", 10)

    def test_existing_v1_database_migrates_forward_without_data_loss(self) -> None:
        legacy_root = Path(self.temporary.name) / "synthetic-v1-store"
        legacy_store = RecallFrameStore(legacy_root)
        legacy_store.layout.ensure()
        with closing(sqlite3.connect(legacy_store.layout.database)) as connection:
            connection.executescript(MIGRATIONS[0].sql)
            connection.execute(
                """INSERT INTO schema_migrations(version, name, applied_at)
                   VALUES (1, 'initial_storage_foundation', 'synthetic-time')"""
            )
            connection.execute("PRAGMA user_version = 1")
            connection.execute(
                """INSERT INTO courses(id, title, created_at, updated_at)
                   VALUES ('preserved-course', 'Preserved', 'now', 'now')"""
            )
            connection.commit()

        legacy_store.initialize()

        self.assertEqual(legacy_store.schema_version(), LATEST_SCHEMA_VERSION)
        with legacy_store.connect() as connection:
            title = connection.execute(
                "SELECT title FROM courses WHERE id = 'preserved-course'"
            ).fetchone()[0]
            playback_table = connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'table' AND name = 'playback_positions'"""
            ).fetchone()[0]
            text_table = connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'table' AND name = 'original_text_entries'"""
            ).fetchone()[0]
        self.assertEqual(title, "Preserved")
        self.assertEqual(playback_table, "playback_positions")
        self.assertEqual(text_table, "original_text_entries")

    def test_existing_v2_voice_evidence_survives_additive_v3_migration(self) -> None:
        legacy_root = Path(self.temporary.name) / "synthetic-v2-store"
        legacy_store = RecallFrameStore(legacy_root)
        legacy_store.layout.ensure()
        with closing(sqlite3.connect(legacy_store.layout.database)) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.executescript(MIGRATIONS[0].sql)
            connection.executescript(MIGRATIONS[1].sql)
            connection.executemany(
                """INSERT INTO schema_migrations(version, name, applied_at)
                   VALUES (?, ?, 'synthetic-time')""",
                [
                    (1, "initial_storage_foundation"),
                    (2, "playback_position_recovery"),
                ],
            )
            connection.execute("PRAGMA user_version = 2")
            connection.execute(
                """INSERT INTO courses(id, title, created_at, updated_at)
                   VALUES ('course-v2', 'Preserved voice', 'now', 'now')"""
            )
            connection.execute(
                """INSERT INTO reflections(
                       id, course_id, position_ms, created_at, updated_at
                   ) VALUES ('reflection-v2', 'course-v2', 12345, 'now', 'now')"""
            )
            connection.execute(
                """INSERT INTO assets(
                       id, relative_path, kind, media_type,
                       byte_length, sha256, created_at
                   ) VALUES (
                       'audio-v2', 'assets/audio/v2.wav', 'audio', 'audio/wav',
                       1, ?, 'now'
                   )""",
                ("a" * 64,),
            )
            connection.execute(
                """INSERT INTO original_reflections(
                       id, reflection_id, audio_asset_id, raw_transcript,
                       transcript_engine, created_at
                   ) VALUES (
                       'original-v2', 'reflection-v2', 'audio-v2',
                       'preserved raw text', 'synthetic-engine', 'now'
                   )"""
            )
            connection.commit()

        legacy_store.initialize()

        self.assertEqual(legacy_store.schema_version(), LATEST_SCHEMA_VERSION)
        self.assertEqual(legacy_store.get_default_capture_mode(), "voice")
        backups = list(legacy_store.layout.backups.glob(f"pre-schema-v2-to-v{LATEST_SCHEMA_VERSION}-*.sqlite3"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as backup:
            self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(backup.execute("PRAGMA user_version").fetchone()[0], 2)
            backup_original = backup.execute(
                """SELECT audio_asset_id, raw_transcript
                   FROM original_reflections WHERE id = 'original-v2'"""
            ).fetchone()
        self.assertEqual(tuple(backup_original), ("audio-v2", "preserved raw text"))
        with legacy_store.connect() as connection:
            preserved = connection.execute(
                """SELECT audio_asset_id, raw_transcript
                   FROM original_reflections WHERE id = 'original-v2'"""
            ).fetchone()
            migration = connection.execute(
                """SELECT name FROM schema_migrations WHERE version = 3"""
            ).fetchone()[0]
        self.assertEqual(tuple(preserved), ("audio-v2", "preserved raw text"))
        self.assertEqual(migration, "multimodal_original_input")

    def test_existing_v3_store_is_backed_up_then_migrated_to_v4(self) -> None:
        legacy_root = Path(self.temporary.name) / "synthetic-v3-store"
        legacy_store = RecallFrameStore(legacy_root)
        legacy_store.layout.ensure()
        with closing(sqlite3.connect(legacy_store.layout.database)) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            for migration in MIGRATIONS[:3]:
                connection.executescript(migration.sql)
                connection.execute(
                    """INSERT INTO schema_migrations(version, name, applied_at)
                       VALUES (?, ?, 'synthetic-time')""",
                    (migration.version, migration.name),
                )
            connection.execute("PRAGMA user_version = 3")
            connection.execute(
                """INSERT INTO courses(id, title, created_at, updated_at)
                   VALUES ('course-v3', 'Preserved v3', 'now', 'now')"""
            )
            connection.commit()

        legacy_store.initialize()

        self.assertEqual(legacy_store.schema_version(), LATEST_SCHEMA_VERSION)
        backups = list(
            legacy_store.layout.backups.glob(f"pre-schema-v3-to-v{LATEST_SCHEMA_VERSION}-*.sqlite3")
        )
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as backup:
            self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(backup.execute("PRAGMA user_version").fetchone()[0], 3)
            tables = {
                row[0]
                for row in backup.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        self.assertNotIn("transcription_attempts", tables)
        with legacy_store.connect() as connection:
            migration = connection.execute(
                "SELECT name FROM schema_migrations WHERE version = 4"
            ).fetchone()[0]
        self.assertEqual(migration, "append_only_transcription_jobs")

    def test_transcription_attempts_preserve_success_cancel_failure_and_retry(self) -> None:
        course_id = self.store.create_course("Synthetic course")
        reflection_id = self.store.create_reflection(course_id, 12_345)
        asset_id = self.store.write_asset(
            "assets/audio/transcription.wav",
            b"synthetic-original-audio",
            kind="audio",
            media_type="audio/wav",
        )
        original_id = self.store.add_original_reflection(
            reflection_id, asset_id, None
        )

        first = self.store.create_transcription_attempt(
            reflection_id,
            adapter_id="fake.local",
            adapter_version="1",
            configuration={"fixture": "deterministic"},
        )
        self.assertEqual(first["original_reflection_id"], original_id)
        self.assertEqual(first["attempt_number"], 1)
        self.store.start_transcription_attempt(str(first["id"]))
        succeeded = self.store.complete_transcription_attempt(
            str(first["id"]),
            "raw synthetic transcript",
            detected_language="en",
        )
        self.assertEqual(succeeded["status"], "succeeded")
        self.assertEqual(succeeded["raw_transcript"], "raw synthetic transcript")

        with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            with self.store.transaction() as connection:
                connection.execute(
                    """UPDATE transcription_results
                       SET raw_transcript = 'changed' WHERE attempt_id = ?""",
                    (first["id"],),
                )

        second = self.store.create_transcription_attempt(
            reflection_id,
            adapter_id="fake.local",
            retry_of_attempt_id=str(first["id"]),
        )
        self.store.start_transcription_attempt(str(second["id"]))
        requested = self.store.request_transcription_cancel(str(second["id"]))
        self.assertEqual(requested["status"], "cancel_requested")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "running attempt"):
            self.store.complete_transcription_attempt(
                str(second["id"]), "late synthetic result"
            )
        cancelled = self.store.finish_transcription_cancelled(str(second["id"]))
        self.assertEqual(cancelled["status"], "cancelled")

        third = self.store.create_transcription_attempt(
            reflection_id,
            adapter_id="fake.local",
            retry_of_attempt_id=str(second["id"]),
        )
        self.store.start_transcription_attempt(str(third["id"]))
        failed = self.store.fail_transcription_attempt(
            str(third["id"]), code="synthetic_failure", message="Synthetic failure"
        )
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["failure_message"], "Synthetic failure")

        attempts = self.store.list_transcription_attempts(reflection_id)
        self.assertEqual(
            [(row["attempt_number"], row["status"]) for row in attempts],
            [(1, "succeeded"), (2, "cancelled"), (3, "failed")],
        )
        self.assertEqual(attempts[0]["raw_transcript"], "raw synthetic transcript")
        self.assertIsNone(attempts[1]["raw_transcript"])
        self.assertIsNone(attempts[2]["raw_transcript"])

        with self.store.transaction() as connection:
            connection.execute(
                """INSERT INTO learner_revisions(
                       id, original_reflection_id, corrected_transcript, created_at
                   ) VALUES ('human-revision', ?, 'Human correction', 'now')""",
                (original_id,),
            )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
            with self.store.transaction() as connection:
                connection.execute(
                    """UPDATE learner_revisions
                       SET corrected_transcript = 'Changed'
                       WHERE id = 'human-revision'"""
                )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
            with self.store.transaction() as connection:
                connection.execute(
                    "DELETE FROM learner_revisions WHERE id = 'human-revision'"
                )

    def test_human_transcript_revisions_append_without_rewriting_machine_text(self) -> None:
        course_id = self.store.create_course("Synthetic course")
        reflection_id = self.store.create_reflection(course_id, 12_345)
        asset_id = self.store.write_asset(
            "assets/audio/human-revision.wav",
            b"synthetic-original-audio",
            kind="audio",
            media_type="audio/wav",
        )
        self.store.add_original_reflection(reflection_id, asset_id, None)
        attempt = self.store.create_transcription_attempt(
            reflection_id, adapter_id="fake.local"
        )
        self.store.start_transcription_attempt(str(attempt["id"]))
        self.store.complete_transcription_attempt(
            str(attempt["id"]), "machine draft"
        )

        first_id = self.store.add_learner_revision(
            reflection_id, "  first human correction  "
        )
        second_id = self.store.add_learner_revision(
            reflection_id, "second human correction"
        )

        record = self.store.list_capture_records(course_id)[0]
        self.assertEqual(
            [row["corrected_transcript"] for row in record["learner_revisions"]],
            ["first human correction", "second human correction"],
        )
        with self.store.connect() as connection:
            revisions = connection.execute(
                """SELECT id, original_reflection_id, corrected_transcript
                   FROM learner_revisions ORDER BY created_at, rowid"""
            ).fetchall()
            machine = connection.execute(
                """SELECT raw_transcript FROM transcription_results
                   WHERE attempt_id = ?""",
                (attempt["id"],),
            ).fetchone()[0]
            original = connection.execute(
                """SELECT raw_transcript FROM original_reflections
                   WHERE reflection_id = ?""",
                (reflection_id,),
            ).fetchone()[0]
        self.assertEqual([row["id"] for row in revisions], [first_id, second_id])
        self.assertEqual(machine, "machine draft")
        self.assertIsNone(original)

    def test_four_layers_are_separate_tables(self) -> None:
        expected = {
            "course_evidence",
            "original_reflections",
            "provisional_understandings",
            "ai_annotations",
        }
        with self.store.connect() as connection:
            actual = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        self.assertTrue(expected <= actual)

    def test_understanding_card_snapshots_append_in_existing_schema(self) -> None:
        course_id = self.store.create_course("Synthetic course")
        reflection_id = self.store.create_reflection(course_id, 12_345)
        self.store.add_original_text_entry(
            reflection_id,
            "Immutable original thought",
            role="primary",
            sequence_index=0,
        )
        follow_up_id = self.store.add_follow_up_note(
            reflection_id, "Independent later note"
        )

        first_id = self.store.add_understanding_snapshot(
            reflection_id,
            explanation="  First explanation  ",
            application_idea="First use",
            question="First question",
        )
        second_id = self.store.add_understanding_snapshot(
            reflection_id,
            explanation="Second explanation",
            application_idea="",
            question="Second question",
        )

        record = self.store.list_capture_records(course_id)[0]
        self.assertEqual(
            [row["id"] for row in record["understanding_snapshots"]],
            [first_id, second_id],
        )
        self.assertEqual(
            [row["explanation"] for row in record["understanding_snapshots"]],
            ["First explanation", "Second explanation"],
        )
        self.assertIsNone(
            record["understanding_snapshots"][1]["application_idea"]
        )
        with self.store.connect() as connection:
            original = connection.execute(
                "SELECT body FROM original_text_entries WHERE reflection_id = ?",
                (reflection_id,),
            ).fetchone()[0]
            rows = connection.execute(
                """SELECT id, follow_up_note, explanation, application_idea,
                          question
                   FROM provisional_understandings
                   WHERE reflection_id = ? ORDER BY created_at, rowid""",
                (reflection_id,),
            ).fetchall()
        self.assertEqual(original, "Immutable original thought")
        self.assertEqual(
            [row["id"] for row in rows],
            [follow_up_id, first_id, second_id],
        )
        self.assertEqual(rows[0]["follow_up_note"], "Independent later note")
        self.assertIsNone(rows[0]["explanation"])
        with self.assertRaisesRegex(ValueError, "cannot be empty"):
            self.store.add_understanding_snapshot(
                reflection_id,
                explanation=" ",
                application_idea="",
                question="\n",
            )

    def test_ai_annotations_append_with_validated_versioned_references(self) -> None:
        course_id = self.store.create_course("Synthetic course")
        reflection_id = self.store.create_reflection(course_id, 12_345)
        text_id = self.store.add_original_text_entry(
            reflection_id,
            "Synthetic original input",
            role="primary",
            sequence_index=0,
        )
        understanding_id = self.store.add_understanding_snapshot(
            reflection_id,
            explanation="Synthetic explanation",
            application_idea="Synthetic application",
            question="Synthetic question",
        )
        understanding_payload = json.dumps(
            {
                "explanation": "Synthetic explanation",
                "application_idea": "Synthetic application",
                "question": "Synthetic question",
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        refs = {
            "schema": "recallframe.ai-evidence-refs.v1",
            "reflection_id": reflection_id,
            "course_evidence": {
                "id": None,
                "frame_asset_id": None,
                "frame_sha256": None,
                "teacher_transcript_present": False,
            },
            "learner_input": {
                "kind": "original_text",
                "id": text_id,
                "content_sha256": hashlib.sha256(
                    b"Synthetic original input"
                ).hexdigest(),
            },
            "typed_supplements": [],
            "understanding_snapshot": {
                "id": understanding_id,
                "content_sha256": hashlib.sha256(
                    understanding_payload.encode("utf-8")
                ).hexdigest(),
            },
            "prompt_contract": "recallframe.agent-folder-analysis.v1",
            "course_grounding": "DATA_GAP",
        }

        context = self.store.get_agent_analysis_context(reflection_id)
        self.assertEqual(
            [row["id"] for row in context["understanding_snapshots"]],
            [understanding_id],
        )
        self.assertIsNone(context["course_evidence"])

        first_id = self.store.add_ai_annotation(
            reflection_id,
            body="  First final comparison  ",
            evidence_refs=refs,
            provider="fake.local",
            model="fixture-v1",
        )
        second_id = self.store.add_ai_annotation(
            reflection_id,
            body="Second final comparison",
            evidence_refs=refs,
            provider="fake.local",
            model="fixture-v2",
        )

        notes = self.store.list_ai_annotations(reflection_id)
        self.assertEqual([note["id"] for note in notes], [first_id, second_id])
        self.assertEqual(notes[0]["body"], "First final comparison")
        self.assertEqual(notes[1]["model"], "fixture-v2")
        self.assertEqual(notes[0]["evidence_refs"], refs)
        mismatched = dict(refs)
        mismatched["reflection_id"] = "another-reflection"
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.store.add_ai_annotation(
                reflection_id,
                body="Rejected",
                evidence_refs=mismatched,
                provider="fake.local",
                model="fixture-v3",
            )
        forged = json.loads(json.dumps(refs))
        forged["learner_input"]["id"] = "forged-text"
        with self.assertRaisesRegex(ValueError, "does not belong"):
            self.store.add_ai_annotation(
                reflection_id,
                body="Rejected forged reference",
                evidence_refs=forged,
                provider="fake.local",
                model="fixture-v3",
            )
        wrong_grounding = json.loads(json.dumps(refs))
        wrong_grounding["course_grounding"] = "grounded"
        with self.assertRaisesRegex(ValueError, "grounding does not match"):
            self.store.add_ai_annotation(
                reflection_id,
                body="Rejected false grounding",
                evidence_refs=wrong_grounding,
                provider="fake.local",
                model="fixture-v3",
            )

    def test_transaction_rolls_back_as_one_unit(self) -> None:
        with self.assertRaises(RuntimeError):
            with self.store.transaction() as connection:
                connection.execute(
                    """INSERT INTO courses(id, title, created_at, updated_at)
                       VALUES ('synthetic-course', 'Synthetic', 'now', 'now')"""
                )
                raise RuntimeError("synthetic failure")

        with self.store.connect() as connection:
            count = connection.execute(
                "SELECT count(*) FROM courses WHERE id = 'synthetic-course'"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_asset_write_is_atomic_and_rejects_path_traversal(self) -> None:
        asset_id = self.store.write_asset(
            "assets/audio/synthetic.wav",
            b"RIFF-synthetic-audio",
            kind="audio",
            media_type="audio/wav",
        )
        self.assertTrue((self.root / "assets" / "audio" / "synthetic.wav").is_file())

        with self.store.connect() as connection:
            row = connection.execute(
                "SELECT byte_length, length(sha256) FROM assets WHERE id = ?",
                (asset_id,),
            ).fetchone()
        self.assertEqual(tuple(row), (20, 64))

        with self.assertRaises(ValueError):
            self.store.write_asset(
                "../outside.wav", b"unsafe", kind="audio", media_type="audio/wav"
            )
        with self.assertRaises(ValueError):
            self.store.write_asset(
                "assets/frames/wrong.wav",
                b"wrong-kind",
                kind="audio",
                media_type="audio/wav",
            )
        self.assertFalse((self.root.parent / "outside.wav").exists())

    def test_original_audio_and_raw_transcript_cannot_be_overwritten(self) -> None:
        course_id = self.store.create_course("Synthetic course")
        reflection_id = self.store.create_reflection(course_id, 12_345)
        asset_id = self.store.write_asset(
            "assets/audio/original.wav",
            b"synthetic-original-audio",
            kind="audio",
            media_type="audio/wav",
        )
        original_id = self.store.add_original_reflection(
            reflection_id, asset_id, "raw synthetic transcript", "synthetic-engine"
        )

        with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            with self.store.transaction() as connection:
                connection.execute(
                    "UPDATE original_reflections SET raw_transcript = 'changed' WHERE id = ?",
                    (original_id,),
                )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            with self.store.transaction() as connection:
                connection.execute("DELETE FROM assets WHERE id = ?", (asset_id,))

        trash_id = self.store.move_asset_to_trash(asset_id)
        self.store.restore_asset_from_trash(trash_id)
        with self.store.connect() as connection:
            original = connection.execute(
                "SELECT raw_transcript FROM original_reflections WHERE id = ?",
                (original_id,),
            ).fetchone()[0]
            asset = connection.execute(
                "SELECT relative_path, sha256, deleted_at FROM assets WHERE id = ?",
                (asset_id,),
            ).fetchone()
        self.assertEqual(original, "raw synthetic transcript")
        self.assertEqual(asset["relative_path"], "assets/audio/original.wav")
        self.assertEqual(len(asset["sha256"]), 64)
        self.assertIsNone(asset["deleted_at"])

    def test_voice_and_original_text_coexist_without_merging_their_meaning(self) -> None:
        course_id = self.store.create_course("Synthetic course")
        voice_reflection_id = self.store.create_reflection(course_id, 12_345)
        audio_id = self.store.write_asset(
            "assets/audio/voice-with-supplement.wav",
            b"synthetic-original-audio",
            kind="audio",
            media_type="audio/wav",
        )
        self.store.add_original_reflection(
            voice_reflection_id,
            audio_id,
            "raw machine transcript",
            "synthetic-engine",
        )
        supplement_id = self.store.add_original_text_entry(
            voice_reflection_id,
            "A typed idea that was not spoken.",
            role="supplement",
            sequence_index=0,
        )

        text_reflection_id = self.store.create_reflection(course_id, 23_456)
        primary_id = self.store.add_original_text_entry(
            text_reflection_id,
            "The primary typed reflection.",
            role="primary",
            sequence_index=0,
        )

        voice_entries = self.store.list_original_text_entries(voice_reflection_id)
        self.assertEqual(len(voice_entries), 1)
        self.assertEqual(voice_entries[0]["id"], supplement_id)
        self.assertEqual(voice_entries[0]["role"], "supplement")
        self.assertEqual(
            self.store.list_original_text_entries(text_reflection_id)[0]["id"],
            primary_id,
        )

        with self.assertRaises(sqlite3.IntegrityError):
            self.store.add_original_text_entry(
                text_reflection_id,
                "A second primary is not allowed.",
                role="primary",
                sequence_index=1,
            )
        with self.assertRaises(ValueError):
            self.store.add_original_text_entry(
                text_reflection_id, "   ", role="supplement", sequence_index=1
            )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            with self.store.transaction() as connection:
                connection.execute(
                    "UPDATE original_text_entries SET body = 'changed' WHERE id = ?",
                    (primary_id,),
                )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            with self.store.transaction() as connection:
                connection.execute(
                    "DELETE FROM original_text_entries WHERE id = ?", (primary_id,)
                )

    def test_text_revisions_append_and_capture_preference_changes_explicitly(self) -> None:
        course_id = self.store.create_course("Synthetic course")
        reflection_id = self.store.create_reflection(course_id, 12_345)
        entry_id = self.store.add_original_text_entry(
            reflection_id,
            "Original typed text.",
            role="primary",
            sequence_index=0,
        )

        revision_id = self.store.add_text_entry_revision(
            entry_id, "Corrected without replacing the original."
        )
        with self.store.connect() as connection:
            original = connection.execute(
                "SELECT body FROM original_text_entries WHERE id = ?", (entry_id,)
            ).fetchone()[0]
            revised = connection.execute(
                "SELECT revised_text FROM text_entry_revisions WHERE id = ?",
                (revision_id,),
            ).fetchone()[0]
        self.assertEqual(original, "Original typed text.")
        self.assertEqual(revised, "Corrected without replacing the original.")

        with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
            with self.store.transaction() as connection:
                connection.execute(
                    "UPDATE text_entry_revisions SET revised_text = 'changed' WHERE id = ?",
                    (revision_id,),
                )

        self.assertEqual(self.store.get_default_capture_mode(), "voice")
        self.store.set_default_capture_mode("text")
        self.assertEqual(self.store.get_default_capture_mode(), "text")
        with self.assertRaises(ValueError):
            self.store.set_default_capture_mode("last-used")

    def test_non_original_asset_moves_to_recoverable_trash(self) -> None:
        asset_id = self.store.write_asset(
            "assets/frames/synthetic.png",
            b"synthetic-png",
            kind="frame",
            media_type="image/png",
        )
        trash_id = self.store.move_asset_to_trash(asset_id)

        self.assertFalse((self.root / "assets" / "frames" / "synthetic.png").exists())
        with self.store.connect() as connection:
            entry = connection.execute(
                "SELECT * FROM trash_entries WHERE id = ?", (trash_id,)
            ).fetchone()
        self.assertEqual(entry["original_relative_path"], "assets/frames/synthetic.png")
        self.assertTrue((self.root / entry["trash_relative_path"]).is_file())

        self.store.restore_asset_from_trash(trash_id)
        self.assertTrue((self.root / "assets" / "frames" / "synthetic.png").is_file())
        with self.store.connect() as connection:
            restored_at = connection.execute(
                "SELECT restored_at FROM trash_entries WHERE id = ?", (trash_id,)
            ).fetchone()[0]
            deleted_at = connection.execute(
                "SELECT deleted_at FROM assets WHERE id = ?", (asset_id,)
            ).fetchone()[0]
        self.assertIsNotNone(restored_at)
        self.assertIsNone(deleted_at)

    def test_video_relink_requires_confirmation_and_preserves_audit_event(self) -> None:
        original_video = self.root / "external" / "original.mp4"
        moved_video = self.root / "moved" / "moved.mp4"
        course_id = self.store.create_course("Synthetic course", original_video)
        with self.store.connect() as connection:
            source_id = connection.execute(
                "SELECT id FROM video_sources WHERE course_id = ?", (course_id,)
            ).fetchone()[0]

        with self.assertRaises(PermissionError):
            self.store.relink_video(
                source_id,
                moved_video,
                observed_fingerprint_sha256=None,
                confirmed=False,
            )

        event_id = self.store.relink_video(
            source_id,
            moved_video,
            observed_fingerprint_sha256=None,
            confirmed=True,
        )
        with self.store.connect() as connection:
            source = connection.execute(
                "SELECT local_path FROM video_sources WHERE id = ?", (source_id,)
            ).fetchone()[0]
            event_count = connection.execute(
                "SELECT count(*) FROM video_relink_events WHERE id = ?", (event_id,)
            ).fetchone()[0]
        self.assertIn("moved.mp4", source)
        self.assertEqual(event_count, 1)

    def test_database_backup_is_consistent_and_recoverable(self) -> None:
        course_id = self.store.create_course("Synthetic backup course")
        backup_path = Path(self.temporary.name) / "backup.sqlite3"
        self.store.backup_database(backup_path)

        with closing(sqlite3.connect(backup_path)) as backup:
            self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            title = backup.execute(
                "SELECT title FROM courses WHERE id = ?", (course_id,)
            ).fetchone()[0]
            version = backup.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(title, "Synthetic backup course")
        self.assertEqual(version, LATEST_SCHEMA_VERSION)
        self.assertTrue(self.store.integrity_check())

        restored = RecallFrameStore.restore_from_backup(
            backup_path, Path(self.temporary.name) / "restored-store"
        )
        with restored.connect() as connection:
            restored_title = connection.execute(
                "SELECT title FROM courses WHERE id = ?", (course_id,)
            ).fetchone()[0]
        self.assertEqual(restored_title, "Synthetic backup course")
        self.assertTrue(restored.integrity_check())

        with self.assertRaises(FileExistsError):
            RecallFrameStore.restore_from_backup(backup_path, restored.layout.root)


if __name__ == "__main__":
    unittest.main()
