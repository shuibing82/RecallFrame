from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from recallframe.application import (
    CaptureComposerService,
    PlaybackService,
    VideoLibraryService,
)
from recallframe.media import inspect_video_file
from recallframe.storage import RecallFrameStore


class FakePlaybackBackend:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object | None]] = []

    def load(self, path: Path) -> None:
        self.calls.append(("load", path))

    def play(self) -> None:
        self.calls.append(("play", None))

    def pause(self) -> None:
        self.calls.append(("pause", None))

    def seek(self, position_ms: int) -> None:
        self.calls.append(("seek", position_ms))

    def set_volume(self, volume: float) -> None:
        self.calls.append(("volume", volume))

    def set_rate(self, rate: float) -> None:
        self.calls.append(("rate", rate))

    def close(self) -> None:
        self.calls.append(("close", None))


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class PlaybackFoundationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.store = RecallFrameStore(self.base / "synthetic-store")
        self.store.initialize()
        self.library = VideoLibraryService(self.store)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def synthetic_video(self, name: str, content: bytes = b"synthetic-video") -> Path:
        path = self.base / name
        path.write_bytes(content)
        return path

    def test_capture_composer_preference_stays_behind_application_boundary(self) -> None:
        capture = CaptureComposerService(self.store)

        self.assertEqual(capture.default_mode(), "voice")
        capture.set_default_mode("text")
        self.assertEqual(capture.default_mode(), "text")
        with self.assertRaises(ValueError):
            capture.set_default_mode("last-used")

    def test_inspection_returns_size_mtime_and_reproducible_sha256(self) -> None:
        path = self.synthetic_video("lesson.mp4")
        info = inspect_video_file(path)

        self.assertEqual(info.file_size, len(b"synthetic-video"))
        self.assertGreater(info.mtime_ns, 0)
        self.assertEqual(
            info.fingerprint_sha256,
            hashlib.sha256(b"synthetic-video").hexdigest(),
        )

    def test_local_video_registration_persists_inspected_metadata(self) -> None:
        registered = self.library.register_local_video(
            "Synthetic lesson", self.synthetic_video("lesson.mp4")
        )
        source = self.store.get_video_source(registered.video_source_id)

        self.assertEqual(source["local_path"], str(registered.file.path))
        self.assertEqual(source["file_size"], registered.file.file_size)
        self.assertEqual(
            source["fingerprint_sha256"], registered.file.fingerprint_sha256
        )
        self.assertEqual(source["availability"], "present")

    def test_registered_video_listing_is_exposed_by_application_service(self) -> None:
        first = self.library.register_local_video(
            "First lesson", self.synthetic_video("first.mp4", b"first")
        )
        second = self.library.register_local_video(
            "Second lesson", self.synthetic_video("second.mp4", b"second")
        )

        entries = self.library.list_registered_videos()

        self.assertEqual(
            [entry.video_source_id for entry in entries],
            [first.video_source_id, second.video_source_id],
        )
        self.assertEqual(
            [entry.title for entry in entries], ["First lesson", "Second lesson"]
        )
        self.assertTrue(all(entry.availability == "present" for entry in entries))

    def test_missing_file_detection_updates_availability(self) -> None:
        path = self.synthetic_video("lesson.mp4")
        registered = self.library.register_local_video("Synthetic lesson", path)
        path.unlink()

        self.assertFalse(self.library.check_availability(registered.video_source_id))
        source = self.store.get_video_source(registered.video_source_id)
        self.assertEqual(source["availability"], "missing")

    def test_relink_preview_never_mutates_and_confirmation_is_required(self) -> None:
        original = self.synthetic_video("original.mp4")
        registered = self.library.register_local_video("Synthetic lesson", original)
        candidate = self.synthetic_video("candidate.mp4")
        original.unlink()
        self.library.check_availability(registered.video_source_id)

        check = self.library.inspect_relink_candidate(
            registered.video_source_id, candidate
        )
        self.assertTrue(check.can_confirm)
        self.assertEqual(
            self.store.get_video_source(registered.video_source_id)["local_path"],
            str(original.resolve()),
        )
        with self.assertRaises(PermissionError):
            self.library.confirm_relink(check, confirmed=False)

        event_id = self.library.confirm_relink(check, confirmed=True)
        source = self.store.get_video_source(registered.video_source_id)
        self.assertEqual(source["local_path"], str(candidate.resolve()))
        self.assertEqual(source["availability"], "present")
        with self.store.connect() as connection:
            count = connection.execute(
                "SELECT count(*) FROM video_relink_events WHERE id = ?", (event_id,)
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_wrong_or_changed_relink_candidate_is_rejected(self) -> None:
        registered = self.library.register_local_video(
            "Synthetic lesson", self.synthetic_video("original.mp4", b"expected")
        )
        wrong = self.synthetic_video("wrong.mp4", b"different")
        wrong_check = self.library.inspect_relink_candidate(
            registered.video_source_id, wrong
        )
        self.assertFalse(wrong_check.can_confirm)
        with self.assertRaises(ValueError):
            self.library.confirm_relink(wrong_check, confirmed=True)

        matching = self.synthetic_video("matching.mp4", b"expected")
        changed_check = self.library.inspect_relink_candidate(
            registered.video_source_id, matching
        )
        matching.write_bytes(b"changed-after-preview")
        with self.assertRaisesRegex(ValueError, "changed after"):
            self.library.confirm_relink(changed_check, confirmed=True)

    def test_playback_service_delegates_without_pyside_dependency(self) -> None:
        registered = self.library.register_local_video(
            "Synthetic lesson", self.synthetic_video("lesson.mp4")
        )
        backend = FakePlaybackBackend()
        playback = PlaybackService(self.library, backend)

        playback.open(registered.video_source_id)
        playback.play()
        playback.pause()
        playback.seek(1_234)
        playback.set_volume(0.5)
        playback.set_rate(1.5)
        playback.close()

        self.assertEqual(
            [name for name, _ in backend.calls],
            ["load", "play", "pause", "seek", "volume", "rate", "close"],
        )

    def test_playback_service_refuses_missing_source_and_invalid_controls(self) -> None:
        path = self.synthetic_video("lesson.mp4")
        registered = self.library.register_local_video("Synthetic lesson", path)
        backend = FakePlaybackBackend()
        playback = PlaybackService(self.library, backend)
        path.unlink()

        with self.assertRaises(FileNotFoundError):
            playback.open(registered.video_source_id)
        with self.assertRaises(RuntimeError):
            playback.play()
        with self.assertRaises(ValueError):
            playback.set_volume(1.1)
        with self.assertRaises(ValueError):
            playback.set_rate(0)

    def test_failed_open_clears_previously_open_video(self) -> None:
        first = self.library.register_local_video(
            "First lesson", self.synthetic_video("first.mp4", b"first")
        )
        missing_path = self.synthetic_video("missing.mp4", b"missing")
        missing = self.library.register_local_video("Missing lesson", missing_path)
        backend = FakePlaybackBackend()
        playback = PlaybackService(self.library, backend)
        playback.open(first.video_source_id)
        missing_path.unlink()

        with self.assertRaises(FileNotFoundError):
            playback.open(missing.video_source_id)

        self.assertIsNone(playback.video_source_id)
        self.assertEqual(backend.calls[-1], ("close", None))
        with self.assertRaises(RuntimeError):
            playback.play()

    def test_position_is_throttled_and_forced_on_pause(self) -> None:
        registered = self.library.register_local_video(
            "Synthetic lesson", self.synthetic_video("lesson.mp4")
        )
        clock = FakeClock()
        backend = FakePlaybackBackend()
        playback = PlaybackService(
            self.library,
            backend,
            save_interval_seconds=5.0,
            clock=clock,
        )
        playback.open(registered.video_source_id)

        playback.observe_position(1_000)
        clock.now = 4.9
        playback.observe_position(4_900)
        self.assertIsNone(
            self.store.get_playback_position(registered.video_source_id)
        )

        clock.now = 5.0
        playback.observe_position(5_000)
        self.assertEqual(
            self.store.get_playback_position(registered.video_source_id), 5_000
        )

        clock.now = 6.0
        playback.observe_position(6_000)
        playback.pause()
        self.assertEqual(
            self.store.get_playback_position(registered.video_source_id), 6_000
        )

    def test_switching_queue_item_forces_previous_position_save(self) -> None:
        first = self.library.register_local_video(
            "First lesson", self.synthetic_video("first.mp4", b"first")
        )
        second = self.library.register_local_video(
            "Second lesson", self.synthetic_video("second.mp4", b"second")
        )
        backend = FakePlaybackBackend()
        playback = PlaybackService(self.library, backend)
        playback.open(first.video_source_id)
        playback.observe_position(4_321)

        playback.open(second.video_source_id)

        self.assertEqual(
            self.store.get_playback_position(first.video_source_id), 4_321
        )
        self.assertEqual(playback.video_source_id, second.video_source_id)
        self.assertEqual(backend.calls[-1], ("load", second.file.path))

    def test_relative_seek_clamps_to_media_bounds_and_forces_save(self) -> None:
        registered = self.library.register_local_video(
            "Synthetic lesson", self.synthetic_video("lesson.mp4")
        )
        backend = FakePlaybackBackend()
        playback = PlaybackService(self.library, backend)
        playback.open(registered.video_source_id)

        self.assertEqual(playback.seek_relative(5_000, -10_000, 30_000), 0)
        self.assertEqual(backend.calls[-1], ("seek", 0))
        self.assertEqual(
            self.store.get_playback_position(registered.video_source_id), 0
        )

        self.assertEqual(playback.seek_relative(25_000, 10_000, 30_000), 30_000)
        self.assertEqual(backend.calls[-1], ("seek", 30_000))
        self.assertEqual(
            self.store.get_playback_position(registered.video_source_id), 30_000
        )
        self.assertNotIn(("play", None), backend.calls)
        self.assertNotIn(("pause", None), backend.calls)

        with self.assertRaises(ValueError):
            playback.seek_relative(0, 10_000, 0)

    def test_pause_and_lock_is_in_memory_and_blocks_conflicting_actions(self) -> None:
        first = self.library.register_local_video(
            "First lesson", self.synthetic_video("first.mp4", b"first")
        )
        second = self.library.register_local_video(
            "Second lesson", self.synthetic_video("second.mp4", b"second")
        )
        backend = FakePlaybackBackend()
        playback = PlaybackService(self.library, backend)
        playback.open(first.video_source_id)

        locked_point = playback.pause_and_lock(12_345, 30_000)

        self.assertEqual(locked_point.course_id, first.course_id)
        self.assertEqual(locked_point.video_source_id, first.video_source_id)
        self.assertEqual(locked_point.position_ms, 12_345)
        self.assertEqual(backend.calls[-1], ("pause", None))
        self.assertEqual(
            self.store.get_playback_position(first.video_source_id), 12_345
        )
        with self.store.connect() as connection:
            reflection_count = connection.execute(
                "SELECT count(*) FROM reflections"
            ).fetchone()[0]
        self.assertEqual(reflection_count, 0)

        playback.observe_position(20_000)
        self.assertEqual(
            self.store.get_playback_position(first.video_source_id), 12_345
        )
        with self.assertRaisesRegex(RuntimeError, "locked"):
            playback.play()
        with self.assertRaisesRegex(RuntimeError, "locked"):
            playback.seek(5_000)
        with self.assertRaisesRegex(RuntimeError, "locked"):
            playback.open(second.video_source_id)

        self.assertEqual(playback.clear_locked_point(), locked_point)
        self.assertIsNone(playback.locked_point)
        self.assertEqual(
            self.store.get_playback_position(first.video_source_id), 12_345
        )
        playback.play()
        self.assertEqual(backend.calls[-1], ("play", None))

    def test_saved_position_restores_only_after_duration_is_known(self) -> None:
        registered = self.library.register_local_video(
            "Synthetic lesson", self.synthetic_video("lesson.mp4")
        )
        self.store.save_playback_position(registered.video_source_id, 7_500)
        backend = FakePlaybackBackend()
        playback = PlaybackService(self.library, backend)

        pending = playback.open(registered.video_source_id)

        self.assertEqual(pending, 7_500)
        self.assertNotIn(("seek", 7_500), backend.calls)
        self.assertIsNone(playback.restore_open_position(0))
        self.assertEqual(playback.restore_open_position(20_000), 7_500)
        self.assertEqual(backend.calls[-1], ("seek", 7_500))
        self.assertIsNone(playback.restore_open_position(20_000))

    def test_saved_position_is_clamped_to_current_duration(self) -> None:
        registered = self.library.register_local_video(
            "Synthetic lesson", self.synthetic_video("lesson.mp4")
        )
        self.store.save_playback_position(registered.video_source_id, 30_000)
        backend = FakePlaybackBackend()
        playback = PlaybackService(self.library, backend)
        playback.open(registered.video_source_id)

        self.assertEqual(playback.restore_open_position(12_000), 12_000)
        self.assertEqual(backend.calls[-1], ("seek", 12_000))

    def test_normal_completion_resets_next_start_to_zero(self) -> None:
        registered = self.library.register_local_video(
            "Synthetic lesson", self.synthetic_video("lesson.mp4")
        )
        backend = FakePlaybackBackend()
        playback = PlaybackService(self.library, backend)
        playback.open(registered.video_source_id)
        playback.observe_position(29_900)

        playback.mark_completed()

        self.assertEqual(
            self.store.get_playback_position(registered.video_source_id), 0
        )


if __name__ == "__main__":
    unittest.main()
