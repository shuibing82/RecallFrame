"""Playlist removal must preserve evidence and survive restart."""
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from contextlib import closing

import test_final_validation as validation
from recallframe.application.playback import PlaybackService, VideoLibraryService
from recallframe.storage import RecallFrameStore
from recallframe.storage.migrations import MIGRATIONS
from PySide6.QtWidgets import QMessageBox


class PlaylistRemovalTests(unittest.TestCase):
    setUpClass = classmethod(validation.InteractionTests.setUpClass.__func__)
    setUp = validation.InteractionTests.setUp
    tearDown = validation.InteractionTests.tearDown

    def prepare(self):
        w = self.window
        library = VideoLibraryService(self.fixture.store)
        items = []
        for index in range(3):
            path = Path(self.fixture.temporary.name) / f"video-{index}.mp4"
            path.write_bytes(f"synthetic-{index}".encode())
            items.append(library.register_local_video(str(index), path))
        w.library = library
        w.playback = PlaybackService(library, Mock())
        w._refresh_registered(items[0].video_source_id)
        return items

    def test_remove_current_preserves_evidence_and_reimport_restores_identity(self):
        item = self.prepare()[0]; w = self.window; store = self.fixture.store
        reflection = store.create_reflection(item.course_id, 1000)
        store.save_playback_position(item.video_source_id, 2000)
        w.playback.open(item.video_source_id)
        w.remove_video_button.click()
        self.assertIsNone(w.playback.video_source_id)
        self.assertEqual(w.registered.count(), 2)
        self.assertFalse(w.lock_point_button.isEnabled())
        self.assertTrue(item.file.path.is_file())
        self.assertEqual(len(store.list_capture_records(item.course_id)), 1)
        restarted = VideoLibraryService(RecallFrameStore(store.layout.root))
        self.assertEqual(len(restarted.list_registered_videos()), 2)
        restored = restarted.register_local_video("restored", item.file.path)
        self.assertEqual(restored.video_source_id, item.video_source_id)
        self.assertEqual(restored.course_id, item.course_id)
        self.assertEqual(store.get_playback_position(restored.video_source_id), 2000)
        self.assertEqual(store.list_capture_records(item.course_id)[0]["id"], reflection)

    def test_remove_other_keeps_current_playback(self):
        items = self.prepare(); w = self.window
        w.playback.open(items[0].video_source_id)
        w.registered.setCurrentRow(1)
        with patch.object(w.playback, "close", wraps=w.playback.close) as close:
            w.remove_video_button.click()
            close.assert_not_called()
        self.assertEqual(w.playback.video_source_id, items[0].video_source_id)
        self.assertEqual(w.registered.count(), 2)

    def test_clear_cancel_then_confirm_and_empty_controls(self):
        items = self.prepare(); w = self.window
        w.playback.open(items[0].video_source_id)
        with patch("recallframe.ui.manual_player.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            w.clear_playlist_button.click()
        self.assertEqual(w.registered.count(), 3)
        with patch("recallframe.ui.manual_player.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            w.clear_playlist_button.click()
        self.assertEqual(w.registered.count(), 0)
        self.assertFalse(w.clear_playlist_button.isEnabled())
        self.assertFalse(w.remove_video_button.isEnabled())
        self.assertFalse(w.play_pause_button.isEnabled())
        self.assertIsNone(w.playback.video_source_id)
        self.assertTrue(all(item.file.path.exists() for item in items))

    def test_locked_capture_blocks_removal(self):
        items = self.prepare(); w = self.window
        w.playback.open(items[0].video_source_id)
        w.playback.pause_and_lock(1000, 3000)
        w._update_queue_navigation()
        self.assertFalse(w.remove_video_button.isEnabled())
        self.assertFalse(w.clear_playlist_button.isEnabled())
        w._remove_playlist_entries(True)
        self.assertEqual(w.registered.count(), 3)
        w.playback.clear_locked_point()

    def test_invalid_batch_rolls_back_removal(self):
        items = self.prepare()
        with self.assertRaises(KeyError):
            self.window.library.remove_from_playlist([items[0].video_source_id, "missing"])
        self.assertEqual(len(self.window.library.list_registered_videos()), 3)

    def test_v4_migration_backs_up_and_keeps_existing_entries_visible(self):
        store = RecallFrameStore(Path(self.fixture.temporary.name) / "old-v4")
        store.layout.ensure()
        with closing(sqlite3.connect(store.layout.database)) as db:
            for migration in MIGRATIONS[:4]:
                db.executescript(migration.sql)
            db.execute("PRAGMA user_version = 4")
        store.create_course("old", "synthetic.mp4")
        store.initialize()
        self.assertEqual(store.schema_version(), 10)
        self.assertEqual(len(VideoLibraryService(store).list_registered_videos()), 1)
        backups = list(store.layout.backups.glob("pre-schema-v4-to-v10-*.sqlite3"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 4)
            self.assertEqual(db.execute("SELECT count(*) FROM video_sources").fetchone()[0], 1)
