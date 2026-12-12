from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from recallframe.application.capture import CaptureComposerService
from recallframe.application.export import ReflectionExportService
from recallframe.storage import RecallFrameStore
from recallframe.media.inspection import InspectionCancelled
from test_manual_player_ui import _synthetic_png, _synthetic_wav_bytes


class ReflectionExportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.store = RecallFrameStore(self.root / "data"); self.store.initialize()
        self.capture = CaptureComposerService(self.store)
        self.course = self.store.create_course("Synthetic <script>alert(1)</script>")
        self.frame = _synthetic_png((10, 20, 30))
        draft = self.capture.new_audio_draft_path(); draft.write_bytes(_synthetic_wav_bytes())
        self.voice = self.capture.commit_voice(course_id=self.course, position_ms=1234,
            audio_path=draft, supplement_text="原始补充 <script>bad()</script>", frame_png=self.frame)
        self.text = self.capture.commit_text(course_id=self.course, position_ms=5678,
            primary_text="文字想法", frame_png=self.frame)
        self.capture.append_follow_up(self.voice, "后续补充")
        self.capture.append_understanding_snapshot(self.voice, explanation="我的理解", application_idea="应用", question="问题")
        self.capture.append_transcript_revision(self.voice, "人工修正")
        self.exporter = ReflectionExportService(self.store)
        self.destination = self.root / "想法.zip"

    def tearDown(self):
        self.temporary.cleanup()

    def test_zip_has_readable_html_all_layers_and_valid_asset_hashes(self):
        attempt = self.store.create_transcription_attempt(self.voice, adapter_id="synthetic")
        self.store.start_transcription_attempt(attempt["id"])
        self.store.complete_transcription_attempt(attempt["id"], "原始机器转录")
        result = self.exporter.export_course(self.course, self.destination)
        self.assertEqual(result.record_count, 2)
        self.assertEqual(result.warnings, ())
        with ZipFile(self.destination) as archive:
            self.assertIsNone(archive.testzip())
            manifest = json.loads(archive.read("manifest.json"))
            for item in manifest["files"]:
                content = archive.read(item["path"])
                self.assertEqual(len(content), item["byte_length"])
                self.assertEqual(sha256(content).hexdigest(), item["sha256"])
            page = archive.read("想法记录.html").decode("utf-8")
            for expected in ("人工修正", "原始机器转录", "后续补充", "我的理解", "文字想法", "00:00:01.234", "<audio", "<img"):
                self.assertIn(expected, page)
            self.assertNotIn("<script>", page)
            data = json.loads(archive.read("记录数据.json"))
            voice = next(item for item in data["records"] if item["id"] == self.voice)
            self.assertEqual(voice["transcriptions"][0]["raw_transcript"], "原始机器转录")
            self.assertEqual(voice["learner_revisions"][0]["corrected_transcript"], "人工修正")
            self.assertNotIn(str(self.root), json.dumps(data))
            self.assertFalse(any(name.endswith(".mp4") for name in archive.namelist()))

    def test_missing_asset_and_running_transcription_are_explicit_in_zip(self):
        self.capture.record(self.course, self.voice).audio_path.unlink()
        # A queued attempt is represented without running any real engine.
        self.store.create_transcription_attempt(self.voice, adapter_id="synthetic")
        result = self.exporter.export_course(self.course, self.destination)
        self.assertEqual(len(result.warnings), 2)
        with ZipFile(self.destination) as archive:
            page = archive.read("想法记录.html").decode("utf-8")
            self.assertIn("素材缺失", page)
            self.assertIn("转写尚未完成", page)
            self.assertNotIn("<audio", page)

    def test_cancel_or_corrupt_asset_preserves_existing_destination(self):
        self.destination.write_bytes(b"previous export")
        with self.assertRaises(InspectionCancelled):
            self.exporter.export_course(self.course, self.destination, overwrite=True, cancelled=lambda: True)
        self.assertEqual(self.destination.read_bytes(), b"previous export")
        self.capture.record(self.course, self.voice).audio_path.write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            self.exporter.export_course(self.course, self.destination, overwrite=True)
        self.assertEqual(self.destination.read_bytes(), b"previous export")
        self.assertEqual(list(self.root.glob(".recallframe-*.tmp")), [])

    def test_empty_course_or_unapproved_overwrite_is_rejected(self):
        empty = self.store.create_course("empty")
        with self.assertRaises(ValueError):
            self.exporter.export_course(empty, self.destination)
        self.assertFalse(self.destination.exists())
        self.destination.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            self.exporter.export_course(self.course, self.destination)
