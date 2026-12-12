"""Regression scenarios from the final-validation audit; synthetic data only."""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog, QPushButton
    from recallframe.ui.file_job import run_file_job
    from recallframe.ui.instance_lock import acquire_instance_lock
except ImportError:
    QApplication = None

from recallframe.application.playback import PlaybackService, VideoLibraryService, VideoVerificationRequired
from recallframe.media.inspection import inspect_video_file, InspectionCancelled
from recallframe.storage import RecallFrameStore
from test_playback_foundation import FakePlaybackBackend
import test_manual_player_ui as fixtures


class IdentityTests(unittest.TestCase):
    def test_replaced_video_is_blocked_but_metadata_only_change_is_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = RecallFrameStore(root / "store"); store.initialize()
            path = root / "lesson.mp4"; path.write_bytes(b"original")
            library = VideoLibraryService(store)
            registered = library.register_local_video("Synthetic", path)
            backend = FakePlaybackBackend(); player = PlaybackService(library, backend)
            player.open(registered.video_source_id)
            stat = path.stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000000))
            with self.assertRaises(VideoVerificationRequired):
                player.open(registered.video_source_id)
            library.accept_verified_source(registered.video_source_id, inspect_video_file(path))
            player.open(registered.video_source_id)
            path.write_bytes(b"different course")
            with self.assertRaises(VideoVerificationRequired):
                player.open(registered.video_source_id)
            with self.assertRaises(ValueError):
                library.accept_verified_source(registered.video_source_id, inspect_video_file(path))
            self.assertIsNone(player.video_source_id)

    def test_relink_preserves_record_and_position_and_rejects_changed_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); store = RecallFrameStore(root / "store"); store.initialize()
            path = root / "lesson.mp4"; path.write_bytes(b"original")
            library = VideoLibraryService(store); item = library.register_local_video("Synthetic", path)
            reflection = store.create_reflection(item.course_id, 1234)
            store.save_playback_position(item.video_source_id, 4567)
            moved = path.rename(root / "moved.mp4")
            check = library.inspect_relink_candidate(item.video_source_id, moved)
            library.confirm_relink(check, confirmed=True)
            self.assertEqual(store.list_capture_records(item.course_id)[0]["id"], reflection)
            self.assertEqual(store.get_playback_position(item.video_source_id), 4567)
            check = library.inspect_relink_candidate(item.video_source_id, moved)
            moved.write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                library.confirm_relink(check, confirmed=True)

    def test_inspection_cancellation_and_change_do_not_register(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.mp4"; path.write_bytes(b"synthetic")
            with self.assertRaises(InspectionCancelled):
                inspect_video_file(path, cancelled=lambda: True)
            with self.assertRaises(ValueError):
                inspect_video_file(path, progress=lambda _: path.write_bytes(b"changed-size"))

    @unittest.skipIf(QApplication is None, "optional PySide6 dependency is absent")
    def test_second_process_cannot_acquire_live_lock_and_release_allows_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = acquire_instance_lock(Path(directory))
            command = [sys.executable, "-c",
                "from pathlib import Path; from recallframe.ui.instance_lock import acquire_instance_lock; "
                "import sys; lock=acquire_instance_lock(Path(sys.argv[1]))", directory]
            try:
                result = subprocess.run(command, capture_output=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
            finally:
                lock.unlock()
            result = subprocess.run(command, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipIf(QApplication is None, "optional PySide6 dependency is absent")
class InteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.ManualPlayerQueueTests.setUpClass()
        cls.app = QApplication.instance()

    def setUp(self):
        self.fixture = fixtures.ManualPlayerQueueTests()
        self.fixture.setUp()
        self.window = self.fixture.window

    def tearDown(self):
        self.fixture.tearDown()

    def test_history_drafts_survive_switch_hide_and_save_independently(self):
        f = self.fixture; w = self.window
        f._add_saved_voice_record(1000); f._add_saved_voice_record(2000); f._open_history()
        w.history_supplement_text.setPlainText("unsaved supplement")
        w.history_understanding_explanation_text.setPlainText("unsaved understanding")
        w.history_list.setCurrentRow(1); w.history_list.setCurrentRow(0)
        self.assertEqual(w.history_supplement_text.toPlainText(), "unsaved supplement")
        self.assertEqual(w.history_understanding_explanation_text.toPlainText(), "unsaved understanding")
        w.history_button.click(); w.history_button.click()
        self.assertEqual(w.history_supplement_text.toPlainText(), "unsaved supplement")
        w._save_history_entry()
        self.assertEqual(w.history_supplement_text.toPlainText(), "")
        self.assertEqual(w.history_understanding_explanation_text.toPlainText(), "unsaved understanding")
        w._save_history_understanding_snapshot()
        self.assertEqual(w.history_understanding_explanation_text.toPlainText(), "")
        with patch("recallframe.ui.manual_player.QMessageBox.question") as question:
            w.close()
            question.assert_not_called()

    def test_cancel_close_keeps_unsaved_history_draft(self):
        f = self.fixture; w = self.window
        f._add_saved_voice_record(); f._open_history()
        w.history_supplement_text.setPlainText("keep me")
        with patch("recallframe.ui.manual_player.QMessageBox.question", return_value=QMessageBox.StandardButton.Cancel):
            w.close()
        self.assertTrue(w.isVisible())
        self.assertEqual(w.history_supplement_text.toPlainText(), "keep me")

    def test_transcript_revision_draft_keeps_mode_and_text_across_selection(self):
        f = self.fixture; w = self.window
        first = f._add_saved_voice_record(1000)
        f.store.add_learner_revision(first, "synthetic transcript")
        f._add_saved_voice_record(2000)
        f._open_history()
        w._refresh_history(selected_id=first)
        row = w.history_list.currentRow()
        w._toggle_history_revision_mode()
        w.history_supplement_text.setPlainText("unfinished correction")
        w.history_list.setCurrentRow(1 - row)
        w.history_list.setCurrentRow(row)
        self.assertEqual(w._history_entry_mode, "revision")
        self.assertEqual(w.history_supplement_text.toPlainText(), "unfinished correction")
        w._save_history_entry()
        record = f.capture.record(f.course_id, first)
        self.assertEqual(record.learner_revisions[-1], "unfinished correction")
        self.assertEqual(w.history_supplement_text.toPlainText(), "")

    def test_file_job_keeps_event_loop_responsive_and_can_cancel(self):
        ticks = []
        timer = QTimer(); timer.setInterval(5); timer.timeout.connect(lambda: ticks.append(1)); timer.start()
        def slow(progress, cancelled):
            for index in range(15):
                if cancelled():
                    raise InspectionCancelled("cancelled")
                time.sleep(.01); progress(index)
            return "done"
        try:
            self.assertEqual(run_file_job(self.window, "Synthetic", slow), "done")
            self.assertGreater(len(ticks), 2)
            def cancel():
                for widget in self.app.topLevelWidgets():
                    if isinstance(widget, QProgressDialog):
                        widget.findChild(QPushButton).click()
            QTimer.singleShot(30, cancel)
            with self.assertRaises(InspectionCancelled):
                run_file_job(self.window, "Synthetic", slow)
        finally:
            timer.stop()

    def test_fast_file_verification_never_shows_delayed_dialog(self):
        shown = []
        class ObservedDialog(QProgressDialog):
            def showEvent(self, event):
                shown.append(True)
                super().showEvent(event)
        def quick(progress, cancelled):
            progress(1)
            time.sleep(.02)
            progress(100)
            return "verified"
        with patch("recallframe.ui.file_job.QProgressDialog", ObservedDialog):
            self.assertEqual(run_file_job(self.window, "Synthetic", quick,
                                         show_delay_ms=150), "verified")
            # Keep processing beyond the deadline to detect an orphaned timer.
            from PySide6.QtTest import QTest
            QTest.qWait(200)
        self.assertEqual(shown, [])
        self.assertTrue(self.window.isEnabled())
        self.assertFalse(self.window._file_job_running)

    def test_slow_delayed_verification_shows_and_can_cancel(self):
        shown = []
        class ObservedDialog(QProgressDialog):
            def showEvent(self, event):
                shown.append(True)
                super().showEvent(event)
                QTimer.singleShot(10, self.findChild(QPushButton).click)
        def slow(progress, cancelled):
            for index in range(200):
                if cancelled():
                    raise InspectionCancelled("cancelled")
                time.sleep(.005)
                progress(index // 2)
        with patch("recallframe.ui.file_job.QProgressDialog", ObservedDialog):
            with self.assertRaises(InspectionCancelled):
                run_file_job(self.window, "Synthetic", slow, show_delay_ms=40)
        self.assertEqual(shown, [True])
        self.assertTrue(self.window.isEnabled())
        self.assertFalse(self.window._file_job_running)

    def test_cancelled_import_creates_no_course(self):
        with patch("recallframe.ui.manual_player.QFileDialog.getOpenFileNames", return_value=(["synthetic.mp4"], "")), \
             patch("recallframe.ui.manual_player.run_file_job", side_effect=InspectionCancelled("cancelled")):
            self.window._register_video()
        self.assertEqual(self.fixture.store.list_video_sources(), [])

    def test_multi_select_import_adds_all_videos_without_autoplay(self):
        root = Path(self.fixture.temporary.name)
        paths = [root / name for name in ("lesson-1.mp4", "lesson-2.mp4", "lesson-3.mp4")]
        for path in paths:
            path.write_bytes(b"synthetic-video")
        self.window.library = VideoLibraryService(self.fixture.store)
        with patch("recallframe.ui.manual_player.QFileDialog.getOpenFileNames",
                   return_value=([str(path) for path in paths], "")), \
             patch("recallframe.storage.store._now", return_value="2026-09-16T00:00:00.000Z"):
            self.window.register_button.click()
        entries = self.window.library.list_registered_videos()
        self.assertEqual([entry.path for entry in entries], paths)
        self.assertEqual(self.window.registered.count(), 3)
        self.assertEqual(self.fixture.playback.play_calls, 0)

    def test_batch_import_continues_after_unreadable_file(self):
        root = Path(self.fixture.temporary.name)
        first = root / "first.mp4"; first.write_bytes(b"first")
        last = root / "last.mp4"; last.write_bytes(b"last")
        self.window.library = VideoLibraryService(self.fixture.store)
        with patch("recallframe.ui.manual_player.QFileDialog.getOpenFileNames",
                   return_value=([str(first), str(root / "missing.mp4"), str(last)], "")), \
             patch("recallframe.ui.manual_player.QMessageBox.exec", return_value=0):
            self.window.register_button.click()
        self.assertEqual([entry.path for entry in self.window.library.list_registered_videos()], [first, last])
        self.assertIn("失败 1 个", self.window.status_label.text())

    def test_cancel_mid_batch_does_not_register_inspected_prefix(self):
        root = Path(self.fixture.temporary.name)
        first = root / "first.mp4"; first.write_bytes(b"first")
        second = root / "second.mp4"; second.write_bytes(b"second")
        self.window.library = VideoLibraryService(self.fixture.store)
        def run_cancelled(parent, title, operation):
            stopped = False
            def progress(_):
                nonlocal stopped
                stopped = True
            return operation(progress, lambda: stopped)
        with patch("recallframe.ui.manual_player.QFileDialog.getOpenFileNames",
                   return_value=([str(first), str(second)], "")), \
             patch("recallframe.ui.manual_player.run_file_job", side_effect=run_cancelled):
            self.window.register_button.click()
        self.assertEqual(self.fixture.store.list_video_sources(), [])

    def test_relink_button_uses_confirmation_and_preserves_course(self):
        f = self.fixture; w = self.window
        root = Path(f.temporary.name)
        path = root / "original.mp4"; path.write_bytes(b"synthetic")
        library = VideoLibraryService(f.store); item = library.register_local_video("Synthetic", path)
        f.store.create_reflection(item.course_id, 1234)
        moved = path.rename(root / "moved.mp4")
        w.library = library; w._refresh_registered(item.video_source_id)
        with patch("recallframe.ui.manual_player.QFileDialog.getOpenFileName", return_value=(str(moved), "")), \
             patch("recallframe.ui.manual_player.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            w.relink_button.click()
        self.assertEqual(f.store.get_video_source(item.video_source_id)["local_path"], str(moved))
        self.assertEqual(len(f.store.list_capture_records(item.course_id)), 1)
