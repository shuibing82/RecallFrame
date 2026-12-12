from __future__ import annotations

import io
import os
import struct
import tempfile
import time
import unittest
import wave
import zlib
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from recallframe.application import (
    CaptureComposerService,
    AgentAnalysisService,
    TranscriptionService,
)
from recallframe.storage import RecallFrameStore
from recallframe.transcription import (
    AdapterDescriptor,
    CancellationToken,
    TranscriptionOutput,
)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _synthetic_png(rgb: tuple[int, int, int]) -> bytes:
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


def _synthetic_wav_bytes() -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(16_000)
        stream.writeframes(b"\x01\x00" * 320)
    return output.getvalue()


class _SyntheticTranscriptionAdapter:
    descriptor = AdapterDescriptor("fake.ui", "1")

    def __init__(self) -> None:
        self.outcomes: list[TranscriptionOutput | Exception] = [
            TranscriptionOutput("合成机器转写", "zh")
        ]

    def transcribe(
        self, audio_path: Path, cancellation: CancellationToken
    ) -> TranscriptionOutput:
        cancellation.raise_if_cancelled()
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _SyntheticBlockingTranscriptionAdapter:
    descriptor = AdapterDescriptor("fake.ui-blocking", "1")

    def __init__(self) -> None:
        self.started = Event()

    def transcribe(
        self, audio_path: Path, cancellation: CancellationToken
    ) -> TranscriptionOutput:
        self.started.set()
        while not cancellation.is_cancelled:
            time.sleep(0.005)
        cancellation.raise_if_cancelled()
        raise AssertionError("unreachable")


def _valid_agent_result() -> str:
    return """# 一句话结论
合成理解仍需课程证据验证。

# 带来源的证据对照
- [DATA_GAP] 课程证据缺少教师文字；用户理解只能检查内部一致性。

# 可能的误解、遗漏条件和反例
AI 推断：应用条件可能遗漏。

# 应用成立条件及最小验证
用一个合成案例验证用户理解。

# 开放问题（按优先级）
1. 课程证据是否提供适用边界？

# 下一轮学习动作
1. 回看课程绑定时间点。

# 来源与推断边界
- 课程证据：DATA_GAP。
- 用户理解：来自原始输入与理解卡片。
- AI 推断：只作为核对建议。
"""

try:
    from PySide6.QtCore import QAbstractAnimation, QObject, QPoint, Qt, Signal
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox, QTextEdit, QPushButton

    from recallframe.ui.manual_player import ManualTrialWindow
except ImportError:
    QApplication = None
    ManualTrialWindow = None


class _SyntheticLibrary:
    def __init__(self, entries: list[object] | None = None) -> None:
        self.entries = entries or []

    def list_registered_videos(self) -> list[object]:
        return self.entries


class _SyntheticCapture:
    def __init__(self, mode: str = "voice") -> None:
        self.mode = mode
        self.changes: list[str] = []

    def default_mode(self) -> str:
        return self.mode

    def set_default_mode(self, mode: str) -> None:
        self.mode = mode
        self.changes.append(mode)


class _SyntheticPlayback:
    video_source_id = None

    def __init__(self, course_id: str = "synthetic-course") -> None:
        self.course_id = course_id
        self.closed = False
        self.locked_point = None
        self.play_calls = 0
        self.pause_calls = 0
        self.open_calls: list[str] = []
        self.observed_positions: list[int] = []
        self.relative_seek_calls: list[tuple[int, int, int]] = []
        self.seek_calls: list[int] = []
        self.volume = 0.0
        self.rate = 0.0

    def open(self, video_source_id: str) -> None:
        self.video_source_id = video_source_id
        self.open_calls.append(video_source_id)
        return None

    def play(self) -> None:
        self.play_calls += 1

    def pause(self) -> None:
        self.pause_calls += 1

    def observe_position(self, position_ms: int) -> None:
        self.observed_positions.append(position_ms)

    def pause_and_lock(self, position_ms: int, duration_ms: int) -> object:
        self.pause_calls += 1
        self.locked_point = SimpleNamespace(
            course_id=self.course_id,
            video_source_id=self.video_source_id,
            position_ms=min(position_ms, duration_ms),
        )
        return self.locked_point

    def clear_locked_point(self) -> object | None:
        locked_point = self.locked_point
        self.locked_point = None
        return locked_point

    def seek_relative(
        self, position_ms: int, delta_ms: int, duration_ms: int
    ) -> int:
        self.relative_seek_calls.append((position_ms, delta_ms, duration_ms))
        return min(max(position_ms + delta_ms, 0), duration_ms)

    def seek(self, position_ms: int) -> None:
        self.seek_calls.append(position_ms)

    def set_volume(self, volume: float) -> None:
        self.volume = volume

    def set_rate(self, rate: float) -> None:
        self.rate = rate

    def close(self) -> None:
        self.closed = True
        self.locked_point = None


if QApplication is not None:
    class _SyntheticQtBackend(QObject):
        position_changed = Signal(int)
        duration_changed = Signal(int)
        playback_state_changed = Signal(str)
        media_status_changed = Signal(str)
        error_occurred = Signal(str)
        frame_ready_changed = Signal(bool)

        def __init__(self) -> None:
            super().__init__()
            self.video_output = None
            self.frame_png = _synthetic_png((220, 30, 30))
            self.frame_ready = True
            self.frame_capture_calls = 0
            self.frame_capture_error: str | None = None

        def set_video_output(self, output: object) -> None:
            self.video_output = output

        def has_decoded_frame(self) -> bool:
            return self.frame_ready

        def set_frame_ready(self, ready: bool) -> None:
            self.frame_ready = ready
            self.frame_ready_changed.emit(ready)

        def capture_current_frame_png(self) -> bytes:
            self.frame_capture_calls += 1
            if self.frame_capture_error is not None:
                raise RuntimeError(self.frame_capture_error)
            return self.frame_png


    class _SyntheticRecorder(QObject):
        state_changed = Signal(str)
        duration_changed = Signal(int)
        level_changed = Signal(float)
        input_devices_changed = Signal()
        error_occurred = Signal(str)

        def __init__(self, availability_error: str | None = None) -> None:
            super().__init__()
            self._availability_error = availability_error
            self._is_recording = False
            self.output_path: Path | None = None
            self.start_error: str | None = None
            self.devices = (
                SimpleNamespace(
                    device_id=b"wireless",
                    description="Synthetic wireless microphone",
                    is_default=True,
                ),
                SimpleNamespace(
                    device_id=b"realtek",
                    description="Synthetic microphone array",
                    is_default=False,
                ),
            )
            self._selected_input_id = b"wireless"
            self.selected_inputs: list[bytes] = []

        @property
        def is_recording(self) -> bool:
            return self._is_recording

        def availability_error(self) -> str | None:
            return self._availability_error

        @property
        def selected_input_id(self) -> bytes | None:
            return self._selected_input_id

        def input_devices(self) -> tuple[object, ...]:
            return self.devices

        def select_input(self, device_id: bytes) -> None:
            if self.is_recording:
                raise RuntimeError("cannot change microphone while recording")
            if not any(choice.device_id == device_id for choice in self.devices):
                raise ValueError("synthetic microphone is unavailable")
            self._selected_input_id = device_id
            self.selected_inputs.append(device_id)

        def start(self, output_path: Path) -> None:
            if self.start_error is not None:
                raise RuntimeError(self.start_error)
            self.output_path = output_path
            self._is_recording = True
            self.state_changed.emit("recording")

        def stop(self) -> None:
            if not self._is_recording:
                return
            if self.output_path is None:
                raise AssertionError("synthetic recorder has no output path")
            self.output_path.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(self.output_path), "wb") as stream:
                stream.setnchannels(1)
                stream.setsampwidth(2)
                stream.setframerate(16_000)
                stream.writeframes(b"\x00\x00" * 160)
            self._is_recording = False
            self.state_changed.emit("stopped")


    class _SyntheticAudioPreview(QObject):
        position_changed = Signal(int)
        duration_changed = Signal(int)
        state_changed = Signal(str)
        error_occurred = Signal(str)

        def __init__(self) -> None:
            super().__init__()
            self.path: Path | None = None
            self.play_calls = 0
            self.pause_calls = 0
            self.stop_calls = 0
            self.seek_calls: list[int] = []

        def load(self, path: Path) -> None:
            self.path = path
            self.duration_changed.emit(1_000)

        def play(self) -> None:
            self.play_calls += 1
            self.state_changed.emit("PlayingState")

        def pause(self) -> None:
            self.pause_calls += 1
            self.state_changed.emit("PausedState")

        def stop(self) -> None:
            self.stop_calls += 1
            self.position_changed.emit(0)
            self.state_changed.emit("StoppedState")

        def seek(self, position_ms: int) -> None:
            self.seek_calls.append(position_ms)
            self.position_changed.emit(position_ms)

        def close(self) -> None:
            self.path = None
            self.stop()
else:
    _SyntheticQtBackend = None
    _SyntheticRecorder = None
    _SyntheticAudioPreview = None


@unittest.skipIf(QApplication is None, "optional PySide6 playback dependency is absent")
class ManualPlayerFullscreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.playback = _SyntheticPlayback()
        self.backend = _SyntheticQtBackend()
        self.temporary = tempfile.TemporaryDirectory()
        store = RecallFrameStore(Path(self.temporary.name) / "fullscreen")
        store.initialize()
        self.capture = CaptureComposerService(store)
        self.recorder = _SyntheticRecorder()
        self.audio_preview = _SyntheticAudioPreview()
        self.window = ManualTrialWindow(
            _SyntheticLibrary(),
            self.playback,
            self.backend,
            self.capture,
            self.recorder,
            self.audio_preview,
        )
        self.window.show()
        self.app.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.app.processEvents()
        self.temporary.cleanup()

    def test_button_enters_and_exits_fullscreen_without_replacing_controls(self) -> None:
        video = self.window.video
        self.window.volume.setValue(42)
        self.window.rate.setCurrentIndex(4)
        self.window.status_label.setText("合成状态")
        self.window.play_pause_button.setEnabled(True)
        self.playback.video_source_id = "synthetic-open"
        self.window.playlist_toggle_button.click()
        self.window.showMaximized()
        self.app.processEvents()
        self.assertTrue(self.window.isMaximized())
        normal_video_size = self.window.video.size()

        self.window.fullscreen_button.click()
        self.app.processEvents()

        self.assertTrue(self.window.isFullScreen())
        self.assertEqual(self.window.fullscreen_button.text(), "退出全屏")
        self.assertFalse(self.window.controls_panel.isVisible())
        self.assertFalse(self.window.playlist_panel.isVisible())
        margins = self.window.root_layout.contentsMargins()
        self.assertEqual(
            (margins.left(), margins.top(), margins.right(), margins.bottom()),
            (0, 0, 0, 0),
        )
        self.assertIs(self.window.video, video)
        self.assertIs(self.backend.video_output, video)
        self.assertEqual(self.window.volume.value(), 42)
        self.assertEqual(self.window.rate.currentData(), 1.5)
        self.assertEqual(self.window.status_label.text(), "合成状态")

        self.window.play_pause_button.click()
        self.backend.error_occurred.emit("合成媒体错误")
        self.app.processEvents()

        self.assertEqual(self.playback.play_calls, 1)
        self.assertEqual(self.playback.volume, 0.42)
        self.assertEqual(self.playback.rate, 1.5)
        self.assertEqual(self.window.error_label.text(), "媒体错误：合成媒体错误")

        # Restore the same normal-layout content that was measured before
        # fullscreen; the synthetic error banner would otherwise consume room.
        self.window.status_label.clear()
        self.window.error_label.clear()
        self.window._update_feedback_visibility()
        self.window._leave_fullscreen_if_active()
        self.app.processEvents()

        self.assertFalse(self.window.isFullScreen())
        self.assertTrue(self.window.isMaximized())
        self.assertEqual(self.window.fullscreen_button.text(), "进入全屏")
        self.assertTrue(self.window.controls_panel.isVisible())
        self.assertTrue(self.window.playlist_panel.isVisible())
        self.assertEqual(self.window.video.size(), normal_video_size)
        self.assertEqual(
            self.window.video.aspectRatioMode(),
            Qt.AspectRatioMode.KeepAspectRatio,
        )

    def test_escape_exits_fullscreen(self) -> None:
        self.window.fullscreen_button.click()
        self.app.processEvents()
        self.assertTrue(self.window.isFullScreen())

        self.window._show_fullscreen_controls(auto_hide=False)
        self.window.fullscreen_controls.activateWindow()
        self.app.processEvents()
        QTest.keyClick(self.window.fullscreen_controls, Qt.Key.Key_Escape)
        self.app.processEvents()

        self.assertFalse(self.window.isFullScreen())
        self.assertEqual(self.window.fullscreen_button.text(), "进入全屏")

    def test_fullscreen_overlays_are_discoverable_and_auto_hide(self) -> None:
        self.playback.video_source_id = "synthetic-open"
        self.window._duration_changed(30_000)
        self.window.play_pause_button.setEnabled(True)
        self.window.rewind_button.setEnabled(True)
        self.window.forward_button.setEnabled(True)

        self.window.fullscreen_button.click()
        self.app.processEvents()

        self.assertTrue(self.window.fullscreen_hint.isVisible())
        self.assertTrue(self.window.fullscreen_hint.isWindow())
        self.assertTrue(
            bool(
                self.window.fullscreen_hint.windowFlags()
                & Qt.WindowType.WindowStaysOnTopHint
            )
        )
        self.assertEqual(self.window.fullscreen_hint_timer.interval(), 3_000)
        self.assertFalse(self.window.fullscreen_controls.isVisible())
        self.assertTrue(self.window.fullscreen_controls.isWindow())
        self.assertIs(self.window.fullscreen_controls.parentWidget(), self.window)
        self.assertTrue(
            bool(
                self.window.fullscreen_controls.windowFlags()
                & Qt.WindowType.WindowStaysOnTopHint
            )
        )
        self.assertTrue(self.window.fullscreen_pointer_timer.isActive())
        self.assertEqual(self.window.fullscreen_pointer_timer.interval(), 16)
        self.assertEqual(self.window.fullscreen_lock_point_button.text(), "记录想法")
        self.assertEqual(self.window.fullscreen_controls_hide_timer.interval(), 900)
        self.assertEqual(self.window.fullscreen_controls_animation.duration(), 220)
        self.assertEqual(
            self.window.fullscreen_controls_animation.propertyName(),
            b"maximumHeight",
        )
        self.assertIn("#090b0f", self.window.fullscreen_controls.styleSheet())
        self.assertEqual(self.window.fullscreen_position.maximum(), 30_000)

        self.window.fullscreen_hint.hide()
        self.window._pointer_in_top_trigger = False
        with patch.object(
            self.window,
            "_show_fullscreen_hint",
            wraps=self.window._show_fullscreen_hint,
        ) as show_hint:
            top_edge = QPoint(self.window.video.width() // 2, 1)
            self.window._handle_fullscreen_pointer(top_edge)
            self.window._handle_fullscreen_pointer(top_edge)
            self.assertEqual(show_hint.call_count, 1)
        self.assertTrue(self.window.fullscreen_hint.isVisible())
        self.assertTrue(self.window.fullscreen_hint_timer.isActive())

        fullscreen_video_size = self.window.video.size()
        self.window._pointer_in_bottom_trigger = False
        with patch.object(
            self.window,
            "_show_fullscreen_controls",
            wraps=self.window._show_fullscreen_controls,
        ) as show_controls:
            # The whole bottom 48 px is a trigger, not just the last few pixels.
            bottom_edge = QPoint(
                self.window.width() // 2, self.window.height() - 40
            )
            self.window._handle_fullscreen_pointer(bottom_edge)
            self.window._handle_fullscreen_pointer(bottom_edge)
            self.assertEqual(show_controls.call_count, 1)
        self.assertTrue(self.window.fullscreen_controls.isVisible())
        self.assertEqual(
            self.window.fullscreen_controls.maximumHeight(),
            self.window.fullscreen_controls.sizeHint().height(),
        )
        self.assertEqual(
            self.window.fullscreen_controls_animation.state(),
            QAbstractAnimation.State.Stopped,
        )
        self.assertEqual(self.window.video.size(), fullscreen_video_size)
        controls_geometry = self.window.fullscreen_controls.geometry()
        content_top_left = self.window.content_widget.mapToGlobal(QPoint(0, 0))
        self.assertEqual(controls_geometry.x(), content_top_left.x())
        self.assertEqual(controls_geometry.width(), self.window.content_widget.width())
        self.assertEqual(
            controls_geometry.bottom() + 1,
            content_top_left.y() + self.window.content_widget.height(),
        )
        self.assertFalse(self.window.fullscreen_controls_hide_timer.isActive())
        self.window.fullscreen_position.setValue(11_000)
        self.window._finish_fullscreen_seek()
        self.assertEqual(self.playback.seek_calls, [11_000])
        self.assertEqual(self.window.position.value(), 11_000)

        self.window._handle_fullscreen_pointer(
            QPoint(self.window.video.width() // 2, self.window.video.height() // 2)
        )
        self.assertTrue(self.window.fullscreen_controls_hide_timer.isActive())
        self.window._fade_out_fullscreen_controls()
        QTest.qWait(260)
        self.assertFalse(self.window.fullscreen_controls.isVisible())
        self.assertEqual(self.window.video.size(), fullscreen_video_size)

        self.window._pointer_in_bottom_trigger = False
        self.window._handle_fullscreen_pointer(
            QPoint(self.window.width() // 2, self.window.height() - 1)
        )
        self.window.fullscreen_volume.setValue(33)
        self.assertEqual(self.window.volume.value(), 33)
        self.window.volume.setValue(58)
        self.assertEqual(self.window.fullscreen_volume.value(), 58)

        self.window._application_state_changed(
            Qt.ApplicationState.ApplicationInactive
        )
        self.assertFalse(self.window.fullscreen_hint.isVisible())
        self.assertFalse(self.window.fullscreen_controls.isVisible())
        self.assertFalse(self.window.fullscreen_pointer_timer.isActive())
        self.window._application_state_changed(Qt.ApplicationState.ApplicationActive)
        self.assertTrue(self.window.fullscreen_pointer_timer.isActive())

        self.window.fullscreen_exit_button.click()
        self.app.processEvents()
        self.assertFalse(self.window.isFullScreen())
        self.assertFalse(self.window.fullscreen_hint.isVisible())
        self.assertFalse(self.window.fullscreen_controls.isVisible())

    def test_rate_control_always_displays_default_value(self) -> None:
        self.assertFalse(self.window.rate.isEditable())
        self.assertEqual(self.window.rate_label.text(), "倍速")
        self.assertEqual(self.window.rate.currentText(), "1×")
        self.assertEqual(
            self.window.rate_control.layout().indexOf(self.window.rate_label), 0
        )
        self.assertEqual(
            self.window.rate_control.layout().indexOf(self.window.rate), 1
        )
        self.assertGreaterEqual(self.window.rate.width(), 72)

        QTest.mouseClick(
            self.window.rate,
            Qt.MouseButton.LeftButton,
            pos=QPoint(12, self.window.rate.height() // 2),
        )
        self.app.processEvents()
        self.assertTrue(self.window.rate.view().isVisible())
        self.window.rate.hidePopup()

    def test_fullscreen_record_button_opens_overlay_without_exiting(self) -> None:
        self.playback.video_source_id = "synthetic-open"
        self.window._duration_changed(30_000)
        self.window.position.setValue(8_000)
        self.window.fullscreen_button.click()
        self.app.processEvents()

        self.assertTrue(self.window.fullscreen_lock_point_button.isEnabled())
        self.window.fullscreen_lock_point_button.click()
        self.app.processEvents()

        self.assertTrue(self.window.isFullScreen())
        self.assertIsNotNone(self.playback.locked_point)
        self.assertFalse(self.window.composer_panel.isWindow())
        self.assertIs(self.window.composer_panel.parent(), self.window.centralWidget())
        self.assertGreaterEqual(
            self.window.body_layout.indexOf(self.window.composer_panel), 0
        )
        self.assertTrue(self.window.composer_panel.isVisible())
        self.assertTrue(self.window.fullscreen_composer_gap.isVisible())
        self.assertEqual(self.window.fullscreen_composer_gap.width(), 10)
        self.assertTrue(self.window.composer_panel.property("fullscreenCard"))
        self.assertEqual(
            self.window.body_layout.indexOf(self.window.fullscreen_composer_gap),
            self.window.body_layout.indexOf(self.window.composer_panel) - 1,
        )
        content_right = self.window.content_widget.mapToGlobal(
            QPoint(self.window.content_widget.width(), 0)
        ).x()
        composer_left = self.window.composer_panel.mapToGlobal(QPoint(0, 0)).x()
        self.assertGreaterEqual(composer_left - content_right, 10)
        self.assertGreaterEqual(
            self.window.composer_panel.mapToGlobal(QPoint(0, 0)).x(),
            self.window.video.mapToGlobal(QPoint(0, 0)).x()
            + self.window.video.width(),
        )
        self.assertEqual(self.playback.locked_point.position_ms, 8_000)

        self.window._leave_fullscreen()
        self.app.processEvents()
        self.assertFalse(self.window.fullscreen_composer_gap.isVisible())
        self.assertFalse(self.window.composer_panel.property("fullscreenCard"))


@unittest.skipIf(QApplication is None, "optional PySide6 playback dependency is absent")
class ManualPlayerQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        base = Path(self.temporary.name)
        self.store = RecallFrameStore(base / "synthetic-store")
        self.store.initialize()
        self.course_id = self.store.create_course("合成课程")
        entries = [
            SimpleNamespace(
                course_id=self.course_id,
                title=f"合成课程 {index}",
                video_source_id=f"source-{index}",
                availability="present",
                path=base / f"synthetic-{index}.mp4",
            )
            for index in range(1, 4)
        ]
        self.backend = _SyntheticQtBackend()
        self.playback = _SyntheticPlayback(self.course_id)
        self.capture = CaptureComposerService(self.store)
        self.recorder = _SyntheticRecorder()
        self.audio_preview = _SyntheticAudioPreview()
        self.transcription_adapter = _SyntheticTranscriptionAdapter()
        self.transcription = TranscriptionService(
            self.store, self.transcription_adapter
        )
        self.agent_analysis = AgentAnalysisService(self.store)
        self.transcription_services = [self.transcription]
        self.window = ManualTrialWindow(
            _SyntheticLibrary(entries),
            self.playback,
            self.backend,
            self.capture,
            self.recorder,
            self.audio_preview,
            self.transcription,
            self.agent_analysis,
        )
        self.window.show()
        self.app.processEvents()

    def tearDown(self) -> None:
        with patch("recallframe.ui.manual_player.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Discard):
            self.window.close()
        deadline = time.monotonic() + 2
        while self.window.isVisible() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        for service in self.transcription_services:
            service.shutdown()
        self.temporary.cleanup()

    def _add_saved_voice_record(self, position_ms: int = 4_321) -> str:
        reflection_id = self.store.create_reflection(self.course_id, position_ms)
        asset_id = self.store.write_asset(
            f"assets/audio/{reflection_id}.wav",
            _synthetic_wav_bytes(),
            kind="audio",
            media_type="audio/wav",
        )
        self.store.add_original_reflection(reflection_id, asset_id, None)
        return reflection_id

    def test_open_course_with_frames_never_shows_standalone_thumbnail_windows(self):
        from PySide6.QtCore import QObject, QEvent
        from PySide6.QtWidgets import QLabel

        shown = []
        class WindowObserver(QObject):
            def eventFilter(self, obj, event):
                if (event.type() == QEvent.Type.Show and isinstance(obj, QLabel)
                        and obj.isWindow() and not obj.pixmap().isNull()):
                    shown.append(obj.size())
                return False

        for position in (1000, 2000, 3000):
            self.capture.commit_text(course_id=self.course_id, position_ms=position,
                                     primary_text="Synthetic thought",
                                     frame_png=_synthetic_png((30, 90, 160)))
        observer = WindowObserver()
        self.app.installEventFilter(observer)
        try:
            self.window.play_pause_button.click()
            self.app.processEvents()
            self.assertEqual(len(self.window._feed_cards), 3)
            self.assertEqual(shown, [])
            self.window._show_thought_feed()
            self.app.processEvents()
            for card, *_ in self.window._feed_cards.values():
                frames = [label for label in card.findChildren(QLabel)
                          if label.objectName() == 'frameThumbnail' and not label.pixmap().isNull()]
                self.assertEqual(len(frames), 1)
                self.assertTrue(frames[0].isVisible())
                self.assertFalse(frames[0].isWindow())
        finally:
            self.app.removeEventFilter(observer)

    def test_feed_audio_progress_seek_switch_and_stop(self):
        first = self._add_saved_voice_record(1000)
        second = self._add_saved_voice_record(2000)
        self.window.play_pause_button.click()
        self.window._show_thought_feed()
        path1, slider1, time1 = self.window._feed_audio_controls[first]
        path2, slider2, time2 = self.window._feed_audio_controls[second]
        self.assertTrue(slider1.isVisible())
        self.assertGreater(slider1.maximum(), 0)
        self.window._play_feed_audio(path1)
        self.audio_preview.duration_changed.emit(11000)
        self.audio_preview.position_changed.emit(3000)
        self.assertEqual(slider1.value(), 3000)
        self.assertEqual(time1.text(), "00:03 / 00:11")
        self.assertEqual(slider2.value(), 0)
        self.assertFalse(slider2.isEnabled())
        slider1.sliderMoved.emit(7000)
        self.assertEqual(self.audio_preview.seek_calls[-1], 7000)
        self.assertEqual(time1.text(), "00:07 / 00:11")
        self.window._play_feed_audio(path2)
        self.audio_preview.duration_changed.emit(9000)
        self.audio_preview.position_changed.emit(2000)
        self.assertEqual(slider1.value(), 0)
        self.assertEqual(time1.text(), "00:00 / 00:11")
        self.assertEqual(time2.text(), "00:02 / 00:09")
        self.window._stop_audio_preview()
        self.assertEqual(slider2.value(), 0)
        self.assertEqual(time2.text(), "00:00 / 00:09")
        self.window._stop_audio_preview(clear=True)
        self.assertFalse(slider2.isEnabled())

    def test_transcribe_click_survives_poll_between_press_and_release(self):
        from PySide6.QtTest import QTest
        rid = self._add_saved_voice_record()
        self._open_history()
        button = self.window.history_transcription_action_button
        self.window.composer_scroll.ensureWidgetVisible(button)
        self.app.processEvents()
        self.assertTrue(button.isVisible())
        with patch.object(self.transcription, "start", wraps=self.transcription.start) as start:
            QTest.mousePress(button, Qt.MouseButton.LeftButton)
            self.window._poll_transcription()
            QTest.mouseRelease(button, Qt.MouseButton.LeftButton)
            start.assert_called_once_with(rid)

    def test_transcribe_start_error_stays_visible_after_poll_and_retry(self):
        rid = self._add_saved_voice_record()
        self._open_history()
        with patch.object(self.transcription, "start", side_effect=RuntimeError("synthetic unavailable")):
            self.window.history_transcription_action_button.click()
        for _ in range(3):
            self.window._poll_transcription()
            self.window._refresh_thought_feed()
        self.assertFalse(self.window.history_transcription_panel.isVisible())
        self.assertIn("synthetic unavailable", self.window.history_transcript_note.text())
        self.assertIn("synthetic unavailable", self.window._feed_cards[rid][2].text())
        self.window.history_transcription_action_button.click()
        self.assertNotIn(rid, self.window._transcription_action_errors)
        self.assertTrue(self.transcription.attempts(rid))

    def test_thought_text_collapses_to_five_lines_and_preserves_expansion_on_poll(self):
        self.window.transcription_poll_timer.stop()
        text = "\n".join(f"Synthetic transcript line {i}" for i in range(12))
        rid = self.capture.commit_text(course_id=self.course_id, position_ms=1000,
                                       primary_text=text, frame_png=_synthetic_png((0, 90, 160)))
        self.window.play_pause_button.click()
        self.window._show_thought_feed()
        self.app.processEvents()
        body = self.window._feed_cards[rid][1]
        self.assertFalse(body.expanded)
        self.assertTrue(body.toggle_button.isVisible())
        self.assertLessEqual(body.height(), body.fontMetrics().lineSpacing() * 5)
        body.toggle_button.click()
        self.app.processEvents()
        self.assertTrue(body.expanded)
        self.assertEqual(body.toggle_button.text(), "收起")
        self.assertGreater(body.height(), body.fontMetrics().lineSpacing() * 5)
        self.window._refresh_thought_feed()
        self.assertTrue(body.expanded)
        self.assertEqual(body.text(), text)
        body.toggle_button.click()
        self.app.processEvents()
        self.assertLessEqual(body.height(), body.fontMetrics().lineSpacing() * 5)
        body.setText("Short note")
        self.app.processEvents()
        self.assertFalse(body.toggle_button.isVisible())
        body.setText("Wrapped text without manual line breaks. " * 30)
        self.app.processEvents()
        self.assertTrue(body.toggle_button.isVisible())

    def test_capture_multiple_screenshots_then_annotate_and_export(self):
        import zipfile
        w = self.window
        w.play_pause_button.click()
        self.backend.duration_changed.emit(30000)
        with patch.object(self.transcription, "start") as start:
            for position in (1000, 2000, 3000):
                self.backend.position_changed.emit(position)
                w.screenshot_button.click()
            start.assert_not_called()
        records = list(reversed(self.capture.list_records(self.course_id)))
        self.assertEqual([r.position_ms for r in records], [1000, 2000, 3000])
        self.assertEqual(len({r.frame_path for r in records}), 3)
        self.assertTrue(all(r.mode == "screenshot" and r.frame_path.is_file()
                            and r.audio_path is None and r.primary_text is None for r in records))
        self.assertFalse(self.recorder.is_recording)
        self.assertIsNone(self.playback.locked_point)
        self.assertTrue(w.composer_panel.isVisible())
        self.assertTrue(w.screenshot_groups.screenshots)
        for index, record in enumerate(records):
            card, editor, status = w._feed_cards[record.reflection_id]
            editor.setPlainText(f"Synthetic action {index}")
            card.findChild(QPushButton, "saveScreenshotNote").click()
            self.assertEqual(status.text(), "已保存")
        reopened = CaptureComposerService(self.store)
        for index, record in enumerate(records):
            saved = reopened.record(self.course_id, record.reflection_id)
            self.assertEqual(saved.screenshot_notes, (f"Synthetic action {index}",))
            self.assertEqual(saved.mode, "screenshot")
        output = Path(self.temporary.name) / "screenshots.zip"
        reopened.export_course(self.course_id, output)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(len([p for p in archive.namelist() if p.endswith('.png')]), 3)

    def test_inline_screenshot_note_keeps_draft_scroll_and_versions(self):
        from PySide6.QtTest import QTest
        w = self.window
        w.resize(1200, 700)
        w.play_pause_button.click()
        self.backend.duration_changed.emit(30000)
        for i in range(8):
            self.backend.position_changed.emit(i * 1000)
            w.screenshot_button.click()
        QTest.qWait(100)
        rid = self.capture.list_records(self.course_id)[0].reflection_id
        card, editor, status = w._feed_cards[rid]
        self.assertTrue(editor.hasFocus())
        bar = w.composer_scroll.verticalScrollBar()
        self.assertGreater(bar.value(), 0)
        editor.setPlainText('first note')
        editor.document().setModified(True)
        w._refresh_thought_feed()
        self.assertEqual(editor.toPlainText(), 'first note')
        before = bar.value()
        card.findChild(QPushButton, 'saveScreenshotNote').click()
        QTest.qWait(30)
        self.assertEqual(bar.value(), before)
        editor.setPlainText('revised note')
        card.findChild(QPushButton, 'saveScreenshotNote').click()
        record = self.capture.record(self.course_id, rid)
        self.assertEqual(record.screenshot_notes, ('first note', 'revised note'))
        small = editor.height()
        editor.set_lines(True)
        self.assertGreater(editor.height(), small * 2)
        editor.set_lines(False)
        self.assertEqual(editor.height(), small)
        w._refresh_thought_feed()
        self.assertEqual(editor.toPlainText(), 'revised note')

    def test_screenshot_failure_and_capture_lock_do_not_create_records(self):
        w = self.window
        w.play_pause_button.click()
        self.backend.duration_changed.emit(30000)
        self.backend.set_frame_ready(False)
        self.assertFalse(w.screenshot_button.isEnabled())
        w._save_current_screenshot()
        self.assertEqual(self.capture.list_records(self.course_id), ())
        self.backend.set_frame_ready(True)
        with patch.object(self.capture, "commit_screenshot", side_effect=OSError("synthetic disk full")), \
             patch("recallframe.ui.manual_player.QMessageBox.critical"):
            w.fullscreen_screenshot_button.click()
        self.assertIsNone(self.playback.locked_point)
        self.assertEqual(self.capture.list_records(self.course_id), ())
        self.assertIn("截图保存失败", w.error_label.text())
        w.lock_point_button.click()
        self.assertFalse(w.screenshot_button.isEnabled())
        self.assertFalse(w.fullscreen_screenshot_button.isEnabled())
        w._save_current_screenshot()
        self.assertEqual(self.capture.list_records(self.course_id), ())

    def test_memo_tabs_and_compact_topics(self):
        import json, zipfile
        from PySide6.QtWidgets import QLabel
        w = self.window
        w.play_pause_button.click()
        shots = [self.capture.commit_screenshot(course_id=self.course_id, position_ms=i*1000,
                 frame_png=_synthetic_png((10, 20, 30))) for i in (1, 2)]
        voice = self._add_saved_voice_record(3000)
        w._show_thought_feed()
        ui = w.screenshot_groups
        self.assertFalse(w._feed_cards[voice][0].isHidden())
        self.assertTrue(w._feed_cards[shots[0]][0].isHidden())
        ui.shot_tab.click()
        self.assertTrue(w._feed_cards[voice][0].isHidden())
        for rid in shots:
            ui.checks[rid].setChecked(True)
        w._refresh_thought_feed()
        self.assertEqual(ui.selected, set(shots))
        self.assertTrue(ui.combine_button.isEnabled())
        self.assertEqual(ui.toolbar.parentWidget(), w.composer_panel)
        gid = self.capture.combine_screenshots(self.course_id, shots, '操作演示', '依次检查数据')
        w._refresh_thought_feed()
        box, content, toggle = ui.sections[gid]
        self.assertTrue(content.isHidden())
        self.assertFalse(box.findChild(QLabel, 'topicCover').pixmap().isNull())
        toggle.click(); w._refresh_thought_feed()
        self.assertFalse(content.isHidden())
        new = self.capture.commit_screenshot(course_id=self.course_id, position_ms=4000,
                 frame_png=_synthetic_png((30, 20, 10)))
        w._refresh_thought_feed()
        self.assertNotIn(new, self.capture.screenshot_groups(self.course_id)[1])
        self.assertFalse(ui.sections[gid][1].isHidden())
        output = Path(self.temporary.name) / 'groups.zip'
        self.capture.export_course(self.course_id, output)
        with zipfile.ZipFile(output) as archive:
            payload = json.loads(archive.read('记录数据.json'))
            grouped = [r for r in payload['records'] if r['screenshot_group']]
            self.assertEqual(len(grouped), 2)
            self.assertEqual(grouped[0]['screenshot_group']['description'], '依次检查数据')
            self.assertIn('依次检查数据', archive.read('想法记录.html').decode())
        w._toggle_history(False); w._toggle_history(True)
        self.assertFalse(ui.screenshots)

    def test_combine_checked_screenshots_dialog_and_atomic_failure(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QDialog, QLineEdit, QTextEdit, QDialogButtonBox
        w = self.window
        w.play_pause_button.click()
        shots = [self.capture.commit_screenshot(course_id=self.course_id, position_ms=i*1000,
                 frame_png=_synthetic_png((10, 20, 30))) for i in (1, 2, 3)]
        with self.assertRaises(ValueError):
            self.capture.combine_screenshots(self.course_id, [shots[0], 'missing'], 'Bad')
        self.assertEqual(self.capture.screenshot_groups(self.course_id), ([], {}))
        w._show_thought_feed(); ui = w.screenshot_groups; ui.shot_tab.click()
        for rid in shots[:2]:
            ui.checks[rid].setChecked(True)
        def choose():
            for dialog in self.app.topLevelWidgets():
                if isinstance(dialog, QDialog) and dialog.windowTitle() == '组合为课题':
                    dialog.findChild(QLineEdit).setText('组合测试')
                    dialog.findChild(QTextEdit).setPlainText('简要说明')
                    dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        QTimer.singleShot(30, choose)
        ui.combine_button.click()
        groups, members = self.capture.screenshot_groups(self.course_id)
        self.assertEqual(len(groups), 1)
        self.assertEqual(set(members), set(shots[:2]))
        self.assertEqual(ui.selected, set())
        self.assertFalse(ui.combine_button.isEnabled())

    def test_thought_inline_supplement_row_and_save(self):
        from PySide6.QtWidgets import QLabel
        from PySide6.QtTest import QTest
        w = self.window
        draft = self.capture.new_audio_draft_path()
        draft.write_bytes(_synthetic_wav_bytes())
        rid = self.capture.commit_voice(course_id=self.course_id, position_ms=4321,
            audio_path=draft, supplement_text='', frame_png=_synthetic_png((30, 90, 160)))
        w.play_pause_button.click()
        w._show_thought_feed()
        QTest.qWait(40)
        card, body, state = w._feed_cards[rid]
        field = card.findChild(QTextEdit, 'thoughtSupplement')
        save = card.findChild(QPushButton, 'saveThoughtSupplement')
        buttons = [b for b in card.findChildren(QPushButton) if b.text() in ('画笔标注', '试听', '停止', '保存')]
        self.assertEqual(len(buttons), 4)
        self.assertEqual(len({b.y() for b in buttons}), 1)
        self.assertTrue(field.isVisible())
        field.setPlainText('First supplement')
        w._refresh_thought_feed()
        self.assertEqual(field.toPlainText(), 'First supplement')
        with patch.object(self.capture, 'append_follow_up', side_effect=OSError('synthetic failure')):
            save.click()
        self.assertEqual(field.toPlainText(), 'First supplement')
        self.assertIn('保存失败', card.findChild(QLabel, 'supplementSaveStatus').text())
        save.click()
        self.assertEqual(field.toPlainText(), '')
        self.assertIn('First supplement', body.text())
        save.click()
        field.setPlainText('Second supplement')
        save.click()
        record = self.capture.record(self.course_id, rid)
        self.assertEqual(record.follow_up_notes, ('First supplement', 'Second supplement'))
        self.assertTrue(record.audio_path.is_file())
        self.assertFalse(w.history_inline_editor.isVisible())

    def test_join_existing_screenshot_group_single_cancel_and_failure(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QDialog, QComboBox, QDialogButtonBox
        w = self.window
        w.play_pause_button.click()
        shots = [self.capture.commit_screenshot(course_id=self.course_id, position_ms=i*1000,
                 frame_png=_synthetic_png((10, 20, 30))) for i in (1, 2, 3)]
        w._show_thought_feed()
        ui = w.screenshot_groups
        ui.set_tab(True)
        ui.checks[shots[2]].setChecked(True)
        self.assertFalse(ui.join_button.isEnabled())
        gid = self.capture.combine_screenshots(self.course_id, shots[:2], 'Existing topic', 'Keep description')
        self.capture.save_screenshot_note(shots[2], 'Keep note')
        w._refresh_thought_feed()
        self.assertTrue(ui.join_button.isEnabled())
        self.assertFalse(ui.combine_button.isEnabled())
        def choose(cancel=False):
            dialog = next(d for d in self.app.topLevelWidgets()
                          if isinstance(d, QDialog) and d.isVisible() and d.windowTitle() == '加入已有组合')
            combo = dialog.findChild(QComboBox)
            self.assertEqual(combo.count(), 1)
            self.assertEqual(combo.currentData(), gid)
            if cancel:
                dialog.reject()
            else:
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
                if dialog.isVisible():
                    dialog.reject()
        QTimer.singleShot(30, lambda: choose(True))
        ui.join_button.click()
        self.assertEqual(ui.selected, {shots[2]})
        with patch.object(self.capture, 'assign_screenshot_group', side_effect=OSError('synthetic failure')), patch.object(QMessageBox, 'warning'):
            QTimer.singleShot(30, choose)
            ui.join_button.click()
        self.assertEqual(ui.selected, {shots[2]})
        self.assertNotIn(shots[2], self.capture.screenshot_groups(self.course_id)[1])
        QTimer.singleShot(30, choose)
        ui.join_button.click()
        groups, members = self.capture.screenshot_groups(self.course_id)
        self.assertEqual(len(groups), 1)
        self.assertEqual(members, {rid: gid for rid in shots})
        self.assertEqual(groups[0]['description'], 'Keep description')
        self.assertEqual(self.capture.record(self.course_id, shots[2]).screenshot_notes, ('Keep note',))
        self.assertEqual(ui.selected, set())
        self.assertFalse(ui.join_button.isEnabled())
        self.assertEqual(len(ui.sections), 1)

    def test_screenshot_group_assignment_is_atomic_and_course_scoped(self):
        rid = self.capture.commit_screenshot(course_id=self.course_id, position_ms=1000,
                                             frame_png=_synthetic_png((10, 20, 30)))
        gid = self.capture.create_screenshot_group(self.course_id, 'Group')
        with self.assertRaises(ValueError):
            self.capture.assign_screenshot_group(self.course_id, [rid, 'missing'], gid)
        self.assertEqual(self.capture.screenshot_groups(self.course_id)[1], {})
        other = self.store.create_course('Other')
        wrong = self.capture.create_screenshot_group(other, 'Other group')
        before = set(self.store.layout.frames.iterdir())
        with self.assertRaises(ValueError):
            self.capture.commit_screenshot(course_id=self.course_id, position_ms=2000,
                                          frame_png=_synthetic_png((10, 20, 30)), group_id=wrong)
        self.assertEqual(set(self.store.layout.frames.iterdir()), before)
        self.assertEqual(len(self.capture.list_records(self.course_id)), 1)

    def test_record_then_stop_saves_once_and_transcribes_without_save_click(self):
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(4_321)
        self.window.lock_point_button.click()
        self.assertTrue(self.recorder.is_recording)
        self.assertFalse(self.window.save_record_button.isVisible())
        self.window.record_title.click()
        reflection_id = self.window._composer_saved_record_id
        self.assertIsNotNone(reflection_id)
        self._wait_for(lambda: self.store.list_transcription_attempts(reflection_id)[0]["status"] == "succeeded")
        self.recorder.state_changed.emit("stopped")
        self.window._save_capture()
        self.assertEqual(len(self.capture.list_records(self.course_id)), 1)
        self.assertEqual(len(self.store.list_transcription_attempts(reflection_id)), 1)
        self.assertEqual(self.capture.record(self.course_id, reflection_id).position_ms, 4_321)

    def test_auto_save_failure_preserves_audio_and_retry_does_not_duplicate(self):
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        draft = self.window._audio_draft_path
        with patch.object(self.capture, "commit_voice", side_effect=OSError("synthetic disk full")):
            self.window.record_button.click()
        self.assertTrue(draft.is_file())
        self.assertIsNone(self.window._composer_saved_record_id)
        self.assertEqual(self.window.save_record_button.text(), "重试保存")
        self.assertTrue(self.window.save_record_button.isEnabled())
        self.window.save_record_button.click()
        self.assertEqual(len(self.capture.list_records(self.course_id)), 1)
        self.assertFalse(draft.exists())

    def test_consecutive_recordings_show_transcripts_in_one_feed_without_navigation(self):
        self.transcription_adapter.outcomes *= 2
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        ids = []
        for position in (1000, 2000):
            self.backend.position_changed.emit(position)
            self.window.lock_point_button.click()
            self.assertTrue(self.window.composer_stack.isVisible())
            self.assertTrue(self.recorder.is_recording)
            self.window.record_button.click()
            rid = self.window._composer_saved_record_id
            ids.append(rid)
            self._wait_for(lambda: "合成机器转写" in self.window._feed_cards[rid][1].text())
            self.assertTrue(self.window.composer_panel.isVisible())
            self.assertFalse(self.window.history_panel.isVisible())
            self.assertFalse(self.window.saved_transcription_button.isVisible())
            self.assertFalse(self.window.composer_stack.isVisible())
        self.assertEqual(list(self.window._feed_cards), ids)
        self.assertEqual(len(self.capture.list_records(self.course_id)), 2)
        first_card = self.window._feed_cards[ids[0]][0]
        second_card = self.window._feed_cards[ids[1]][0]
        self.assertLess(self.window.thought_feed_layout.indexOf(first_card),
                        self.window.thought_feed_layout.indexOf(second_card))
        self.window._edit_feed_record(ids[0])
        self.assertIs(self.window.history_inline_editor.parentWidget(), first_card)
        self.window.history_supplement_text.setPlainText("未完成的补充")
        self.window._refresh_thought_feed()
        self.assertEqual(self.window.history_supplement_text.toPlainText(), "未完成的补充")
        self.window._edit_feed_record(ids[1])
        self.window._edit_feed_record(ids[0])
        self.assertEqual(self.window.history_supplement_text.toPlainText(), "未完成的补充")

    def test_feed_reopening_keeps_creation_order_and_course_changes_clear_cards(self):
        first = self._add_saved_voice_record(1000)
        second = self._add_saved_voice_record(2000)
        self._open_history()
        self.assertEqual(list(self.window._feed_cards), [first, second])
        self.window._course_by_source_id[self.playback.video_source_id] = self.store.create_course("另一门合成课程")
        self.window._refresh_history()
        self.assertEqual(self.window._feed_cards, {})
        self.assertTrue(self.window.feed_empty_label.isVisible())
        self.assertFalse(self.window.history_inline_editor.isVisible())

    def test_fullscreen_save_keeps_transcript_on_current_card(self):
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.fullscreen_button.click()
        self.app.processEvents()
        self.window.fullscreen_lock_point_button.click()
        self.window.record_button.click()
        rid = self.window._composer_saved_record_id
        self._wait_for(lambda: "合成机器转写" in self.window._feed_cards[rid][1].text())
        self.assertTrue(self.window.isFullScreen())
        self.assertTrue(self.window.thought_feed.isVisible())
        self.assertFalse(self.window.history_panel.isVisible())
        self.window._leave_fullscreen()

    def test_delete_thought_confirmation_preserves_other_cards_and_original_audio(self):
        first = self._add_saved_voice_record(1000)
        second = self._add_saved_voice_record(2000)
        audio = self.capture.record(self.course_id, first).audio_path
        self._open_history()
        self.window._edit_feed_record(first)
        self.window.history_supplement_text.setPlainText("discard this draft")
        with patch("recallframe.ui.manual_player.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            self.window._delete_feed_record(first)
        self.assertIn(first, self.window._feed_cards)
        with patch("recallframe.ui.manual_player.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.window._delete_feed_record(first)
        self.assertEqual(list(self.window._feed_cards), [second])
        self.assertNotIn(first, self.window._history_drafts)
        self.assertFalse(self.window.history_inline_editor.isVisible())
        self.assertTrue(audio.is_file())
        reopened = CaptureComposerService(RecallFrameStore(self.store.layout.root))
        self.assertEqual([r.reflection_id for r in reopened.list_records(self.course_id)], [second])
        from zipfile import ZipFile
        output = Path(self.temporary.name) / "after-delete.zip"
        reopened.export_course(self.course_id, output)
        with ZipFile(output) as archive:
            data = archive.read("记录数据.json").decode("utf-8")
            self.assertNotIn(first, data)
            self.assertIn(second, data)
        with patch("recallframe.ui.manual_player.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.window._delete_feed_record(second)
        self.assertEqual(self.window._feed_cards, {})
        self.assertTrue(self.window.feed_empty_label.isVisible())

    def test_history_export_button_writes_current_course_zip(self):
        self._add_saved_voice_record()
        self._open_history()
        target = Path(self.temporary.name) / "reflections.zip"
        with patch("recallframe.ui.manual_player.QFileDialog.getSaveFileName", return_value=(str(target), "")), \
             patch("recallframe.ui.manual_player.QMessageBox.exec", return_value=0):
            self.window.history_export_button.click()
        self.assertTrue(target.is_file())
        from zipfile import ZipFile
        with ZipFile(target) as archive:
            self.assertIn("想法记录.html", archive.namelist())

    def _open_history(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.history_button.click()
        self.app.processEvents()
        if self.window.history_list.currentItem() is not None:
            self.window._edit_feed_record(str(self.window.history_list.currentItem().data(Qt.ItemDataRole.UserRole)))
        self.app.processEvents()

    def _wait_for(self, predicate, timeout: float = 3) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("synthetic UI condition timed out")

    def test_playlist_selection_then_bottom_play_opens_and_starts_video(self) -> None:
        self.assertEqual(self.window.registered.count(), 3)
        self.assertFalse(self.window.previous_button.isEnabled())
        self.assertTrue(self.window.next_button.isEnabled())
        self.assertTrue(self.window.play_pause_button.isEnabled())
        self.assertFalse(hasattr(self.window, "open_button"))

        self.window.registered.setCurrentRow(1)
        self.app.processEvents()
        self.assertEqual(self.playback.open_calls, [])
        self.assertTrue(self.window.previous_button.isEnabled())
        self.assertTrue(self.window.next_button.isEnabled())

        self.window.play_pause_button.click()
        self.window.previous_button.click()
        self.window.next_button.click()
        self.app.processEvents()

        self.assertEqual(
            self.playback.open_calls,
            ["source-2", "source-1", "source-2"],
        )
        self.assertEqual(self.playback.play_calls, 1)
        self.assertEqual(
            self.window.registered.currentItem().data(Qt.ItemDataRole.UserRole),
            "source-2",
        )

        self.window.registered.setCurrentRow(2)
        self.app.processEvents()
        self.assertTrue(self.window.previous_button.isEnabled())
        self.assertFalse(self.window.next_button.isEnabled())
        self.assertEqual(self.playback.open_calls[-1], "source-2")

    def test_empty_state_and_feedback_do_not_reserve_blank_rows(self) -> None:
        self.assertTrue(self.window.empty_state_panel.isVisible())
        self.assertFalse(self.window.feedback_panel.isVisible())

        self.window.registered.setCurrentRow(0)
        self.window.play_pause_button.click()
        self.app.processEvents()
        self.assertFalse(self.window.empty_state_panel.isVisible())

        self.window._set_status("合成状态")
        self.assertTrue(self.window.feedback_panel.isVisible())
        self.window._set_status("")
        self.assertFalse(self.window.feedback_panel.isVisible())
        self.window._set_error("合成错误")
        self.assertTrue(self.window.feedback_panel.isVisible())
        self.window._clear_error()
        self.assertFalse(self.window.feedback_panel.isVisible())

    def test_voice_composer_keeps_supplement_visible_and_recording_state_truthful(self) -> None:
        self.window.registered.setCurrentRow(0)
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(8_000)
        self.window.lock_point_button.click()
        self.app.processEvents()

        self.assertEqual(self.window.voice_mode_button.text(), "语音")
        self.assertEqual(self.window.text_mode_button.text(), "文字")
        self.assertTrue(self.window.supplement_panel.isVisible())
        self.assertIn("在此输入", self.window.supplement_text.placeholderText())
        self.assertTrue(bool(self.window.record_button.property("recording")))

        self.assertTrue(bool(self.window.record_button.property("recording")))
        self.window.record_button.click()
        self.app.processEvents()
        self.assertFalse(bool(self.window.record_button.property("recording")))
        self.window.cancel_lock_button.click()

    def test_relative_seek_buttons_and_shortcuts_clamp_without_autoplay(self) -> None:
        self.assertFalse(self.window.rewind_button.isEnabled())
        self.assertFalse(self.window.forward_button.isEnabled())

        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(12_000)
        self.app.processEvents()

        self.assertTrue(self.window.rewind_button.isEnabled())
        self.assertTrue(self.window.forward_button.isEnabled())
        self.assertFalse(self.window.rewind_shortcut.autoRepeat())
        self.assertFalse(self.window.forward_shortcut.autoRepeat())

        self.window.rewind_button.click()
        self.window.forward_button.click()
        self.backend.playback_state_changed.emit("PlayingState")
        self.backend.position_changed.emit(25_000)
        QTest.keyClick(
            self.window.registered,
            Qt.Key.Key_Right,
            Qt.KeyboardModifier.AltModifier,
        )
        self.backend.playback_state_changed.emit("PausedState")
        self.backend.position_changed.emit(5_000)
        QTest.keyClick(
            self.window.volume,
            Qt.Key.Key_Left,
            Qt.KeyboardModifier.AltModifier,
        )
        self.app.processEvents()

        self.assertEqual(
            self.playback.relative_seek_calls,
            [
                (12_000, -10_000, 30_000),
                (2_000, 10_000, 30_000),
                (25_000, 10_000, 30_000),
                (5_000, -10_000, 30_000),
            ],
        )
        self.assertEqual(self.window.position.value(), 0)
        self.assertEqual(self.window.time_label.text(), "00:00 / 00:30")
        self.assertEqual(self.playback.play_calls, 1)
        self.assertEqual(self.playback.pause_calls, 3)
        self.assertEqual(self.window.play_pause_button.text(), "播放")

    def test_lock_point_is_session_only_and_blocks_playback_until_cancel(self) -> None:
        self.assertFalse(self.window.lock_point_button.isEnabled())
        self.assertFalse(self.window.composer_panel.isVisible())
        self.window.registered.setCurrentRow(1)
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(12_345)
        self.app.processEvents()
        original_window_size = self.window.size()
        self.window.playlist_toggle_button.click()
        self.app.processEvents()
        self.assertTrue(self.window.playlist_panel.isVisible())

        self.window.lock_point_button.click()
        self.app.processEvents()

        locked_text = self.window.locked_point_label.text()
        self.assertEqual(self.playback.pause_calls, 1)
        self.assertEqual(self.playback.locked_point.position_ms, 12_345)
        self.assertIn("00:12.345", locked_text)
        self.assertTrue(self.window.composer_panel.isVisible())
        self.assertFalse(self.window.playlist_panel.isVisible())
        self.assertFalse(self.window.playlist_toggle_button.isEnabled())
        self.assertFalse(self.window.fullscreen_button.isEnabled())
        self.assertEqual(self.window.size(), original_window_size)
        self.assertEqual(
            self.window.video.aspectRatioMode(),
            Qt.AspectRatioMode.KeepAspectRatio,
        )
        self.assertTrue(self.window.voice_mode_button.isChecked())
        self.assertEqual(self.window.composer_stack.currentIndex(), 0)
        self.assertFalse(self.window.register_button.isEnabled())
        self.assertFalse(self.window.registered.isEnabled())
        self.assertFalse(self.window.previous_button.isEnabled())
        self.assertFalse(self.window.next_button.isEnabled())
        self.assertFalse(self.window.play_pause_button.isEnabled())
        self.assertFalse(self.window.position.isEnabled())
        self.assertFalse(self.window.rewind_button.isEnabled())
        self.assertFalse(self.window.forward_button.isEnabled())
        self.assertFalse(self.window.rewind_shortcut.isEnabled())
        self.assertFalse(self.window.forward_shortcut.isEnabled())
        self.assertTrue(self.window.cancel_lock_button.isEnabled())
        self.assertTrue(self.window.record_button.isEnabled())
        self.assertFalse(self.window.save_record_button.isEnabled())

        self.backend.position_changed.emit(20_000)
        self.app.processEvents()
        self.assertEqual(self.window.locked_point_label.text(), locked_text)
        self.assertEqual(self.playback.open_calls, ["source-2"])
        self.assertEqual(self.playback.play_calls, 1)

        self.window.cancel_lock_button.click()
        self.app.processEvents()

        self.assertIsNone(self.playback.locked_point)
        self.assertEqual(self.window.locked_point_label.text(), "未锁定时间点。")
        self.assertFalse(self.window.composer_panel.isVisible())
        self.assertFalse(self.window.playlist_panel.isVisible())
        self.assertTrue(self.window.playlist_toggle_button.isEnabled())
        self.assertTrue(self.window.fullscreen_button.isEnabled())
        self.assertEqual(self.window.size(), original_window_size)
        self.assertTrue(self.window.registered.isEnabled())
        self.assertTrue(self.window.previous_button.isEnabled())
        self.assertTrue(self.window.next_button.isEnabled())
        self.assertTrue(self.window.play_pause_button.isEnabled())
        self.assertTrue(self.window.position.isEnabled())
        self.assertTrue(self.window.rewind_shortcut.isEnabled())
        self.assertTrue(self.window.forward_shortcut.isEnabled())
        self.assertEqual(self.playback.play_calls, 1)

    def test_frame_capture_failure_does_not_leave_a_locked_or_durable_draft(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(3_000)
        self.backend.frame_capture_error = "synthetic frame unavailable"

        self.window.lock_point_button.click()
        self.app.processEvents()

        self.assertIsNone(self.playback.locked_point)
        self.assertFalse(self.window.composer_panel.isVisible())
        self.assertIn("synthetic frame unavailable", self.window.error_label.text())
        self.assertEqual(list(self.store.layout.frames.iterdir()), [])
        with self.store.connect() as connection:
            counts = {
                table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in ("reflections", "assets", "course_evidence")
            }
        self.assertEqual(counts, {table: 0 for table in counts})

    def test_record_thought_waits_for_first_decoded_frame(self) -> None:
        self.backend.set_frame_ready(False)
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(3_000)
        self.app.processEvents()

        self.assertFalse(self.window.lock_point_button.isEnabled())
        self.assertFalse(self.window.fullscreen_lock_point_button.isEnabled())
        self.assertIn("请先播放视频", self.window.lock_point_button.toolTip())
        self.window._lock_current_point()
        self.assertEqual(self.playback.pause_calls, 0)
        self.assertEqual(self.backend.frame_capture_calls, 0)

        self.backend.set_frame_ready(True)
        self.app.processEvents()

        self.assertTrue(self.window.lock_point_button.isEnabled())
        self.assertTrue(self.window.fullscreen_lock_point_button.isEnabled())
        self.window.lock_point_button.click()
        self.app.processEvents()
        self.assertEqual(self.playback.pause_calls, 1)
        self.assertEqual(self.backend.frame_capture_calls, 1)
        self.assertTrue(self.window.composer_panel.isVisible())

    def test_pause_does_not_open_composer_but_record_thought_does(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(8_500)
        self.app.processEvents()

        self.assertEqual(self.playback.play_calls, 1)
        self.assertFalse(self.window.composer_panel.isVisible())

        self.backend.playback_state_changed.emit("PlayingState")
        self.window.pause_button.click()
        self.app.processEvents()
        self.assertEqual(self.playback.pause_calls, 1)
        self.assertFalse(self.window.composer_panel.isVisible())

        self.window.lock_point_button.click()
        self.app.processEvents()
        self.assertEqual(self.playback.pause_calls, 2)
        self.assertTrue(self.window.composer_panel.isVisible())
        self.assertFalse(self.window.lock_point_button.isVisible())

    def test_play_selected_episode_switches_directly_while_current_is_playing(self):
        self.window.play_pause_button.click()
        self.backend.playback_state_changed.emit("PlayingState")
        self.window.registered.setCurrentRow(1)
        self.assertEqual(self.playback.open_calls, ["source-1"])
        self.assertEqual(self.window.play_pause_button.text(), "播放")
        self.assertEqual(self.window.pause_button.text(), "暂停")
        self.window.play_pause_button.click()
        self.assertEqual(self.playback.open_calls, ["source-1", "source-2"])
        self.assertEqual(self.playback.play_calls, 2)
        self.assertEqual(self.playback.pause_calls, 0)
        self.backend.playback_state_changed.emit("PlayingState")
        self.window.registered.setCurrentRow(2)
        self.window.pause_button.click()
        self.assertEqual(self.playback.pause_calls, 1)
        self.assertEqual(self.playback.video_source_id, "source-2")
        self.window.fullscreen_play_pause_button.click()
        self.assertEqual(self.playback.video_source_id, "source-3")
        self.assertEqual(self.playback.play_calls, 3)
        self.backend.playback_state_changed.emit("PlayingState")
        self.window.fullscreen_pause_button.click()
        self.assertEqual(self.playback.pause_calls, 2)

    def test_playlist_double_click_plays_selected_item_and_respects_capture_lock(self):
        self.window.play_pause_button.click()
        self.backend.playback_state_changed.emit("PlayingState")
        self.window.registered.itemDoubleClicked.emit(self.window.registered.item(1))
        self.assertEqual(self.playback.video_source_id, "source-2")
        self.assertEqual(self.playback.play_calls, 2)
        self.assertEqual(self.playback.pause_calls, 0)
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        self.assertFalse(self.window.pause_button.isEnabled())
        self.assertFalse(self.window.fullscreen_pause_button.isEnabled())
        self.window.registered.itemDoubleClicked.emit(self.window.registered.item(2))
        self.assertEqual(self.playback.video_source_id, "source-2")
        self.assertEqual(self.playback.play_calls, 2)

    def test_text_switch_discards_audio_and_new_record_action_starts_voice(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(5_000)
        self.window.lock_point_button.click()
        self.app.processEvents()

        self.window.text_mode_button.click()
        self.window.primary_text.setPlainText("合成文字想法")
        self.app.processEvents()

        self.assertEqual(self.capture.default_mode(), "text")
        self.assertEqual(self.window.composer_stack.currentIndex(), 1)
        self.assertEqual(self.window.primary_text.toPlainText(), "合成文字想法")

        self.window.cancel_lock_button.click()
        self.app.processEvents()
        self.assertEqual(self.window.primary_text.toPlainText(), "")
        self.assertFalse(self.window.composer_panel.isVisible())

        self.window.lock_point_button.click()
        self.app.processEvents()
        self.assertTrue(self.window.voice_mode_button.isChecked())
        self.assertEqual(self.window.composer_stack.currentIndex(), 0)
        self.assertTrue(self.recorder.is_recording)

    def test_text_primary_input_is_saved_at_the_locked_timestamp(self) -> None:
        locked_frame = _synthetic_png((220, 30, 30))
        later_frame = _synthetic_png((30, 60, 220))
        self.backend.frame_png = locked_frame
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(6_543)
        self.window.lock_point_button.click()
        self.backend.frame_png = later_frame
        self.backend.position_changed.emit(18_000)
        self.window.text_mode_button.click()
        self.window.primary_text.setPlainText("  合成文字主输入  ")
        self.app.processEvents()

        self.assertTrue(self.window.save_record_button.isEnabled())
        self.window.save_record_button.click()
        self.app.processEvents()

        self.assertIsNone(self.playback.locked_point)
        self.assertTrue(self.window.composer_panel.isVisible())
        self.assertTrue(self.window.thought_feed.isVisible())
        self.assertFalse(self.window.saved_transcription_button.isVisible())
        self.assertEqual(self.window.cancel_lock_button.text(), "关闭")
        self.assertTrue(self.window.thought_feed.isVisible())
        self.assertFalse(self.window.feedback_panel.isVisible())
        with self.store.connect() as connection:
            reflection = connection.execute(
                "SELECT id, position_ms FROM reflections"
            ).fetchone()
            entry = connection.execute(
                "SELECT reflection_id, role, body FROM original_text_entries"
            ).fetchone()
            audio_count = connection.execute(
                "SELECT count(*) FROM original_reflections"
            ).fetchone()[0]
            evidence = connection.execute(
                """SELECT captured_at_ms, frame_asset_id FROM course_evidence
                   WHERE reflection_id = ?""",
                (reflection["id"],),
            ).fetchone()
            frame = connection.execute(
                "SELECT relative_path FROM assets WHERE id = ?",
                (evidence["frame_asset_id"],),
            ).fetchone()
        self.assertEqual(reflection["position_ms"], 6_543)
        self.assertEqual(entry["reflection_id"], reflection["id"])
        self.assertEqual(entry["role"], "primary")
        self.assertEqual(entry["body"], "合成文字主输入")
        self.assertEqual(audio_count, 0)
        self.assertEqual(
            self.store.list_transcription_attempts(reflection["id"]), []
        )
        self.assertEqual(evidence["captured_at_ms"], 6_543)
        self.assertEqual(self.backend.frame_capture_calls, 1)
        self.assertEqual(
            (self.store.layout.root / frame["relative_path"]).read_bytes(),
            locked_frame,
        )
        self.assertNotEqual(locked_frame, later_frame)
        self.assertTrue(self.window.thought_feed.isVisible())

    def test_saved_state_can_append_and_reopen_from_history(self) -> None:
        original_window_size = self.window.size()
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(7_500)
        self.window.lock_point_button.click()
        self.window.text_mode_button.click()
        self.window.primary_text.setPlainText("合成原始想法")
        self.window.save_record_button.click()
        self.app.processEvents()

        self.window.follow_up_text.setPlainText("保存后的新想法")
        self.window.save_follow_up_button.click()
        self.app.processEvents()
        self.assertIn("补充已保存", self.window.composer_status_label.text())

        self.window.cancel_lock_button.click()
        self.assertFalse(self.window.composer_panel.isVisible())
        self.window.history_button.click()
        self.app.processEvents()

        self.window._edit_feed_record(self.window._composer_saved_record_id or str(self.window.history_list.currentItem().data(Qt.ItemDataRole.UserRole)))
        self.assertTrue(self.window.composer_panel.isVisible())
        self.assertFalse(self.window.history_frame_label.isVisible())
        self.assertEqual(self.window.history_list.count(), 1)
        self.assertIn("00:07.500", self.window.history_detail_point.text())
        visible_record = self.window.history_record_text.toPlainText()
        self.assertIn("合成原始想法", visible_record)
        self.assertIn("保存后的新想法", visible_record)
        self.assertFalse(self.window.playlist_panel.isVisible())
        self.assertEqual(self.window.size(), original_window_size)
        self.assertEqual(
            self.window.video.aspectRatioMode(),
            Qt.AspectRatioMode.KeepAspectRatio,
        )

        with self.store.connect() as connection:
            original_count = connection.execute(
                "SELECT count(*) FROM original_text_entries"
            ).fetchone()[0]
            follow_up = connection.execute(
                "SELECT follow_up_note FROM provisional_understandings"
            ).fetchone()[0]
        self.assertEqual(original_count, 1)
        self.assertEqual(follow_up, "保存后的新想法")

    def test_saved_ideas_list_reserves_five_complete_rows(self) -> None:
        for index in range(6):
            self._add_saved_voice_record((index + 1) * 1_000)
        self._open_history()

        self.assertEqual(self.window.history_button.text(), "想法和截图 · 6")
        self.assertEqual(self.window.history_title.text(), "已保存的想法")
        self.assertEqual(self.window.history_list.count(), 6)
        fifth_item_rect = self.window.history_list.visualItemRect(
            self.window.history_list.item(4)
        )
        self.assertGreaterEqual(fifth_item_rect.top(), 0)
        self.assertLess(
            fifth_item_rect.bottom(),
            self.window.history_list.viewport().height(),
        )
        self.assertGreater(
            self.window.history_list.verticalScrollBar().maximum(), 0
        )
        self.assertGreaterEqual(self.window.history_scroll.height(), 240)

    def test_voice_editor_only_shows_transcription_action_and_supplement(self) -> None:
        draft_path = self.capture.new_audio_draft_path()
        draft_path.write_bytes(_synthetic_wav_bytes())
        self.capture.commit_voice(
            course_id=self.course_id,
            position_ms=4_321,
            audio_path=draft_path,
            supplement_text="",
            frame_png=_synthetic_png((30, 90, 160)),
        )
        self._open_history()

        visible_editors = [
            editor
            for editor in self.window.composer_panel.findChildren(QTextEdit)
            if editor.isVisible()
        ]
        self.assertEqual(
            set(visible_editors),
            {
                self.window.history_supplement_text,
                self.window.composer_panel.findChild(QTextEdit, "thoughtSupplement"),
            },
        )
        self.assertFalse(self.window.history_frame_section_label.isVisible())
        self.assertFalse(self.window.history_audio_section_label.isVisible())
        self.assertEqual(
            self.window.history_record_text_label.text(),
            "音频转录的文字记录",
        )
        self.assertEqual(self.window.history_supplement_label.text(), "需要补充")
        self.assertEqual(self.window.history_save_button.text(), "保存")
        self.assertEqual(
            self.window.history_transcription_action_button.text(), "转成文字"
        )
        self.assertFalse(self.window.history_revision_button.isVisible())
        self.assertGreater(
            self.window.composer_scroll.verticalScrollBar().maximum(), 0
        )

    def test_history_single_input_appends_supplement(self) -> None:
        reflection_id = self._add_saved_voice_record()
        self._open_history()

        self.window.history_supplement_text.setPlainText("合成的新补充")
        self.assertTrue(self.window.history_save_button.isEnabled())
        self.window.history_save_button.click()
        self.app.processEvents()

        self.assertEqual(self.window.history_supplement_text.toPlainText(), "")
        self.assertIn("合成的新补充", self.window._feed_cards[reflection_id][1].text())
        self.assertIn("补充已保存", self.window.history_detail_status.text())
        record = self.capture.record(self.course_id, reflection_id)
        self.assertEqual(record.follow_up_notes, ("合成的新补充",))
        self.assertEqual(record.learner_revisions, ())

    def test_history_appends_compact_understanding_card_snapshots(self) -> None:
        reflection_id = self.store.create_reflection(self.course_id, 7_500)
        self.store.add_original_text_entry(
            reflection_id,
            "不可变的合成原始想法",
            role="primary",
            sequence_index=0,
        )
        original_window_size = self.window.size()
        self._open_history()

        self.assertFalse(self.window.history_understanding_panel.isVisible())
        self.window.history_understanding_toggle.click()
        self.app.processEvents()
        self.assertFalse(self.window.history_understanding_panel.isHidden())
        self.assertEqual(self.window.history_understanding_stack.currentIndex(), 0)
        self.assertFalse(
            self.window.history_understanding_explanation_text.isHidden()
        )
        self.assertFalse(
            self.window.history_understanding_application_text.isVisible()
        )

        self.window.history_understanding_explanation_text.setPlainText(
            "第一版理解"
        )
        self.window.history_understanding_application_button.click()
        self.window.history_understanding_application_text.setPlainText(
            "第一版用法"
        )
        self.window.history_understanding_question_button.click()
        self.window.history_understanding_question_text.setPlainText(
            "第一版疑问"
        )
        self.assertTrue(self.window.history_save_understanding_button.isEnabled())
        self.window.history_save_understanding_button.click()
        self.app.processEvents()

        self.assertIn(
            "第一版理解",
            self.window.history_understanding_latest.toPlainText(),
        )
        self.window.history_understanding_explanation_button.click()
        self.window.history_understanding_explanation_text.setPlainText(
            "第二版理解"
        )
        self.window.history_understanding_application_button.click()
        self.window.history_understanding_application_text.setPlainText(
            "第二版用法"
        )
        self.window.history_understanding_question_button.click()
        self.window.history_understanding_question_text.setPlainText(
            "第二版疑问"
        )
        self.window.history_save_understanding_button.click()
        self.app.processEvents()

        self.assertEqual(self.window.history_understanding_toggle.text(), "理解卡片 · 2")
        latest = self.window.history_understanding_latest.toPlainText()
        self.assertIn("第二版理解", latest)
        self.assertNotIn("第一版理解", latest)
        self.assertFalse(
            self.window.history_understanding_history_toggle.isHidden()
        )
        self.window.history_understanding_history_toggle.click()
        self.app.processEvents()
        self.assertIn(
            "第一版理解",
            self.window.history_understanding_history.toPlainText(),
        )
        self.assertIn("追加保存", self.window.history_detail_status.text())
        self.assertEqual(self.window.size(), original_window_size)
        self.assertFalse(self.window.playlist_panel.isVisible())
        self.assertTrue(self.window.composer_panel.isVisible())

        with self.store.connect() as connection:
            original = connection.execute(
                "SELECT body FROM original_text_entries WHERE reflection_id = ?",
                (reflection_id,),
            ).fetchone()[0]
            snapshots = connection.execute(
                """SELECT explanation, application_idea, question
                   FROM provisional_understandings
                   WHERE reflection_id = ?
                   ORDER BY created_at, rowid""",
                (reflection_id,),
            ).fetchall()
        self.assertEqual(self.store.schema_version(), 10)
        self.assertEqual(original, "不可变的合成原始想法")
        self.assertEqual(
            [tuple(snapshot) for snapshot in snapshots],
            [
                ("第一版理解", "第一版用法", "第一版疑问"),
                ("第二版理解", "第二版用法", "第二版疑问"),
            ],
        )

    def test_open_agent_analysis_from_visible_thought(self):
        rid = self.store.create_reflection(self.course_id, 42000)
        self.store.add_original_text_entry(rid, "Example", role="primary", sequence_index=0)
        w = self.window
        w.play_pause_button.click()
        w.history_button.click()
        self.app.processEvents()
        button = w._feed_cards[rid][0].findChild(QPushButton, "openAgentAnalysis")
        self.assertTrue(button.isVisible())
        button.click()
        self.app.processEvents()
        self.assertTrue(w.history_understanding_panel.isVisible())
        w.history_understanding_explanation_text.setPlainText("My explanation")
        w.history_save_understanding_button.click()
        self.app.processEvents()
        self.assertTrue(w.history_ai_run_button.isVisible())
        self.assertTrue(w.history_ai_run_button.isEnabled())
        self.assertEqual(w._selected_history_record().reflection_id, rid)
        w.analysis_dialog.close()

    def test_history_exports_and_imports_agent_analysis_folder_result(self) -> None:
        reflection_id = self.store.create_reflection(self.course_id, 8_500)
        self.store.add_original_text_entry(
            reflection_id,
            "不可变的合成学习者输入",
            role="primary",
            sequence_index=0,
        )
        self.store.add_understanding_snapshot(
            reflection_id,
            explanation="合成理解",
            application_idea="合成用法",
            question="合成疑问",
        )
        original_window_size = self.window.size()
        self._open_history()

        self.assertFalse(self.window.history_ai_panel.isVisible())
        self.window.history_ai_toggle.click()
        self.app.processEvents()
        self.assertFalse(self.window.history_ai_panel.isHidden())
        self.assertIn("DATA_GAP", self.window.history_ai_grounding.text())
        self.assertIn(
            "排除原始录音",
            self.window.history_ai_preview.toPlainText(),
        )
        self.assertEqual(self.window.history_ai_toggle.text(), "AI 分析 · 0")
        self.assertTrue(self.window.history_ai_run_button.isEnabled())
        self.assertTrue(self.window.history_ai_import_button.isEnabled())

        selected_parent = Path(self.temporary.name) / "explicit-agent-output"
        selected_parent.mkdir()
        with patch(
            "recallframe.ui.manual_player.QFileDialog.getExistingDirectory",
            return_value=str(selected_parent),
        ):
            self.window.history_ai_run_button.click()
        self.app.processEvents()

        package_path = next(selected_parent.iterdir())
        self.assertTrue((package_path / "分析任务.md").is_file())
        self.assertTrue((package_path / "manifest.json").is_file())
        self.assertTrue((package_path / "输出" / "结果说明.md").is_file())
        self.assertIn("分析包已创建", self.window.history_detail_status.text())
        with self.store.connect() as connection:
            before_import = connection.execute(
                "SELECT count(*) FROM ai_annotations WHERE reflection_id = ?",
                (reflection_id,),
            ).fetchone()[0]
        self.assertEqual(before_import, 0)

        result_path = package_path / "输出" / "分析结果.md"
        result_path.write_text(_valid_agent_result(), encoding="utf-8")
        with patch(
            "recallframe.ui.manual_player.QFileDialog.getOpenFileName",
            return_value=(str(result_path), ""),
        ):
            self.window.history_ai_import_button.click()
        self.app.processEvents()

        self.assertEqual(self.window.history_ai_toggle.text(), "AI 分析 · 1")
        latest = self.window.history_ai_latest.toPlainText()
        self.assertIn("手动文件夹工作流 / 模型未记录", latest)
        self.assertIn("课程证据：DATA_GAP", latest)
        self.assertIn("追加导入", self.window.history_detail_status.text())
        self.assertEqual(self.window.size(), original_window_size)
        self.assertFalse(self.window.playlist_panel.isVisible())
        self.assertTrue(self.window.composer_panel.isVisible())

        with self.store.connect() as connection:
            original = connection.execute(
                "SELECT body FROM original_text_entries WHERE reflection_id = ?",
                (reflection_id,),
            ).fetchone()[0]
            understanding = connection.execute(
                """SELECT explanation, application_idea, question
                   FROM provisional_understandings WHERE reflection_id = ?""",
                (reflection_id,),
            ).fetchone()
            annotation_count = connection.execute(
                "SELECT count(*) FROM ai_annotations WHERE reflection_id = ?",
                (reflection_id,),
            ).fetchone()[0]
        self.assertEqual(original, "不可变的合成学习者输入")
        self.assertEqual(
            tuple(understanding),
            ("合成理解", "合成用法", "合成疑问"),
        )
        self.assertEqual(annotation_count, 1)

    def test_history_displays_older_record_without_a_frame(self) -> None:
        reflection_id = self.store.create_reflection(self.course_id, 4_000)
        self.store.add_original_text_entry(
            reflection_id,
            "合成旧记录",
            role="primary",
            sequence_index=0,
        )
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.history_button.click()
        self.app.processEvents()

        self.assertEqual(self.window.history_list.count(), 1)
        self.assertEqual(
            self.window.history_original_text.toPlainText(), "合成旧记录"
        )
        self.assertFalse(self.window.history_frame_label.isVisible())

    def test_saved_voice_record_starts_transcription_and_opens_result_without_retry(
        self,
    ) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(4_321)
        self.window.lock_point_button.click()
        self.recorder.duration_changed.emit(1_250)
        self.window.record_button.click()
        self.window.save_record_button.click()
        self.app.processEvents()

        reflection_id = self.window._composer_saved_record_id
        self.assertIsNotNone(reflection_id)
        self._wait_for(
            lambda: self.window.saved_transcription_button.text()
            == "查看转写文字"
        )
        self.assertFalse(self.window.saved_transcription_button.isVisible())
        self.assertTrue(self.window.saved_transcription_button.isEnabled())
        self.assertIn("转写已完成", self.window.saved_detail_label.text())
        self.assertTrue(self.window.composer_panel.isVisible())
        self.assertFalse(self.window.history_panel.isVisible())
        attempts = self.store.list_transcription_attempts(reflection_id)
        self.assertEqual(
            [(attempt["attempt_number"], attempt["status"]) for attempt in attempts],
            [(1, "succeeded")],
        )

        self.window._edit_feed_record(reflection_id)
        self.app.processEvents()

        self.assertFalse(self.window.history_panel.isVisible())
        self.assertTrue(self.window.composer_panel.isVisible())
        self.assertEqual(
            self.window.history_list.currentItem().data(Qt.ItemDataRole.UserRole),
            reflection_id,
        )
        self.assertEqual(
            self.window.history_transcript_text.toPlainText(), "合成机器转写"
        )
        with self.store.connect() as connection:
            original = connection.execute(
                """SELECT raw_transcript, transcript_engine
                   FROM original_reflections WHERE reflection_id = ?""",
                (reflection_id,),
            ).fetchone()
        self.assertEqual(tuple(original), (None, None))

    def test_saved_voice_record_shows_unavailable_local_transcription(self) -> None:
        self.transcription.shutdown()
        self.window.transcription = None
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        self.recorder.duration_changed.emit(1_250)
        self.window.record_button.click()
        self.window.save_record_button.click()
        self.app.processEvents()

        reflection_id = self.window._composer_saved_record_id
        self.assertIsNotNone(reflection_id)
        self.assertFalse(self.window.saved_transcription_button.isVisible())
        self.assertFalse(self.window.saved_transcription_button.isEnabled())
        self.assertEqual(
            self.window.saved_transcription_button.text(), "本地转写未配置"
        )
        self.assertIn("尚未配置", self.window.saved_detail_label.text())
        self.assertEqual(self.store.list_transcription_attempts(reflection_id), [])

    def test_saved_voice_record_reports_automatic_transcription_failure(self) -> None:
        self.transcription_adapter.outcomes = [RuntimeError("合成转写失败")]
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        self.recorder.duration_changed.emit(1_250)
        self.window.record_button.click()
        self.window.save_record_button.click()

        self._wait_for(
            lambda: self.window.saved_transcription_button.text()
            == "查看原因并重试"
        )

        reflection_id = self.window._composer_saved_record_id
        self.assertIsNotNone(reflection_id)
        self.assertIn("自动转写失败", self.window.saved_detail_label.text())
        self.assertTrue(self.window.saved_transcription_button.isEnabled())
        attempts = self.store.list_transcription_attempts(reflection_id)
        self.assertEqual(
            [(attempt["attempt_number"], attempt["status"]) for attempt in attempts],
            [(1, "failed")],
        )
        self.assertTrue(
            self.capture.record(self.course_id, reflection_id).audio_path.is_file()
        )

        self.window._edit_feed_record(reflection_id)
        self.app.processEvents()

        self.assertTrue(self.window.composer_panel.isVisible())
        self.assertEqual(
            self.window.history_transcription_action_button.text(), "重新转写"
        )

    def test_history_runs_background_transcription_without_rewriting_original(self) -> None:
        self.transcription_adapter.outcomes *= 2
        reflection_id = self._add_saved_voice_record()
        self._open_history()

        self.assertTrue(self.window.history_transcription_action_button.isEnabled())
        self.window.history_transcription_action_button.click()
        self._wait_for(
            lambda: "成功" in self.window.history_transcript_note.text()
        )

        self.assertEqual(
            self.window.history_transcript_text.toPlainText(), "合成机器转写"
        )
        self._wait_for(lambda: "合成机器转写" in self.window._feed_cards[reflection_id][1].text())
        self.window.history_transcription_action_button.click()
        self._wait_for(lambda: len(self.transcription.attempts(reflection_id)) == 2
                       and self.transcription.attempts(reflection_id)[-1].status == "succeeded")
        self.window._refresh_thought_feed()
        self.assertIn("合成机器转写", self.window._feed_cards[reflection_id][1].text())
        self.assertFalse(self.window.history_record_text.isVisible())
        with self.store.connect() as connection:
            original = connection.execute(
                """SELECT raw_transcript, transcript_engine
                   FROM original_reflections WHERE reflection_id = ?""",
                (reflection_id,),
            ).fetchone()
        self.assertEqual(tuple(original), (None, None))

    def test_history_appends_human_transcript_revisions_and_keeps_machine_text(
        self,
    ) -> None:
        reflection_id = self._add_saved_voice_record()
        self._open_history()
        self.window.history_transcription_action_button.click()
        self._wait_for(
            lambda: "成功" in self.window.history_transcript_note.text()
        )

        self.assertFalse(self.window.history_revision_button.isVisible())
        self.window.history_revision_button.click()
        self.assertEqual(
            self.window.history_supplement_text.toPlainText(), "合成机器转写"
        )
        self.assertFalse(self.window.history_save_button.isEnabled())
        self.window.history_supplement_text.setPlainText("第一版人工修订")
        self.window.history_save_button.click()
        self.app.processEvents()
        self.window.history_revision_button.click()
        self.window.history_supplement_text.setPlainText("第二版人工修订")
        self.window.history_save_button.click()
        self.app.processEvents()

        self.assertEqual(
            self.window.history_record_text.toPlainText(), "第二版人工修订"
        )
        self.assertIn("已人工修正", self.window.history_record_text_label.text())
        self.assertIn("新版本", self.window.history_detail_status.text())
        with self.store.connect() as connection:
            revisions = connection.execute(
                """SELECT corrected_transcript FROM learner_revisions
                   ORDER BY created_at, rowid"""
            ).fetchall()
            machine = connection.execute(
                """SELECT result.raw_transcript
                   FROM transcription_results AS result
                   JOIN transcription_attempts AS attempt
                     ON attempt.id = result.attempt_id
                   WHERE attempt.original_reflection_id = (
                       SELECT id FROM original_reflections
                       WHERE reflection_id = ?
                   )""",
                (reflection_id,),
            ).fetchone()[0]
            original = connection.execute(
                """SELECT raw_transcript FROM original_reflections
                   WHERE reflection_id = ?""",
                (reflection_id,),
            ).fetchone()[0]
        self.assertEqual(
            [row["corrected_transcript"] for row in revisions],
            ["第一版人工修订", "第二版人工修订"],
        )
        self.assertEqual(machine, "合成机器转写")
        self.assertIsNone(original)

    def test_history_without_configured_adapter_does_not_start_or_download(self) -> None:
        self._add_saved_voice_record()
        self.transcription.shutdown()
        self.window.transcription = None
        self._open_history()

        self.assertFalse(self.window.history_transcription_panel.isVisible())
        self.assertIn("未配置", self.window.history_transcript_note.text())
        self.assertFalse(self.window.history_transcription_action_button.isVisible())
        self.assertFalse(self.window.history_transcription_action_button.isEnabled())

    def test_history_failure_and_retry_keep_both_attempts_visible(self) -> None:
        reflection_id = self._add_saved_voice_record()
        self.transcription_adapter.outcomes = [
            RuntimeError("合成转写失败"),
            TranscriptionOutput("重试后的合成转写", "zh"),
        ]
        self._open_history()

        self.window.history_transcription_action_button.click()
        self._wait_for(
            lambda: "失败" in self.window.history_transcript_note.text()
        )
        self.assertTrue(self.window.history_transcription_action_button.isEnabled())
        self.assertEqual(
            self.window.history_transcription_action_button.text(), "重新转写"
        )
        self.window.history_transcription_action_button.click()
        self._wait_for(
            lambda: "第2次：成功" in self.window.history_transcript_note.text()
        )

        self.assertIn("第1次：失败", self.window.history_transcript_note.text())
        self.assertEqual(
            self.window.history_transcript_text.toPlainText(),
            "重试后的合成转写",
        )
        attempts = self.store.list_transcription_attempts(reflection_id)
        self.assertEqual(
            [(row["attempt_number"], row["status"]) for row in attempts],
            [(1, "failed"), (2, "succeeded")],
        )

    def test_close_waits_for_background_transcription_cancellation(self) -> None:
        reflection_id = self._add_saved_voice_record()
        self.transcription.shutdown()
        blocking_adapter = _SyntheticBlockingTranscriptionAdapter()
        blocking_service = TranscriptionService(self.store, blocking_adapter)
        self.transcription_services.append(blocking_service)
        self.window.transcription = blocking_service
        self._open_history()
        self.window.history_transcription_action_button.click()
        self.assertTrue(blocking_adapter.started.wait(1))

        self.window.close()
        self.assertTrue(self.window.isVisible())
        self._wait_for(lambda: not self.window.isVisible())

        attempts = self.store.list_transcription_attempts(reflection_id)
        self.assertEqual(attempts[-1]["status"], "cancelled")
        self.assertTrue(self.playback.closed)
        self.assertEqual(
            self.window.history_transcript_text.toPlainText(), ""
        )

    def test_voice_and_text_supplement_are_saved_after_recording_stops(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(9_876)
        self.window.lock_point_button.click()

        self.recorder.duration_changed.emit(1_250)
        self.app.processEvents()
        self.assertTrue(self.recorder.is_recording)
        self.assertFalse(self.window.voice_mode_button.isEnabled())
        self.assertTrue(self.window.text_mode_button.isEnabled())
        self.assertFalse(self.window.save_record_button.isEnabled())

        self.window.supplement_text.setPlainText("语音之外的合成补充")
        self.window.record_button.click()
        self.app.processEvents()
        self.assertFalse(self.recorder.is_recording)
        self.assertIsNotNone(self.window._composer_saved_record_id)
        self.assertIn("录音已就绪", self.window.record_note.text())
        self.assertTrue(self.window.thought_feed.isVisible())
        record = self.capture.record(self.course_id, self.window._composer_saved_record_id)
        self.window._play_feed_audio(record.audio_path)
        self.assertEqual(self.audio_preview.play_calls, 1)
        self.window.audio_play_pause_button.click()
        self.assertEqual(self.audio_preview.pause_calls, 1)
        self.window.audio_stop_button.click()
        self.assertGreaterEqual(self.audio_preview.stop_calls, 1)

        self.window.save_record_button.click()
        self.app.processEvents()

        self.assertTrue(self.window.composer_panel.isVisible())
        self.assertTrue(self.window.thought_feed.isVisible())
        self.assertFalse(self.window.saved_banner.isVisible())
        self.assertFalse(self.window.saved_frame_label.isVisible())
        self.assertFalse(self.window.voice_mode_button.isVisible())
        self.assertFalse(self.window.text_mode_button.isVisible())
        self.assertFalse(self.window.input_check_panel.isVisible())
        self.assertFalse(self.window.record_button.isVisible())
        self.assertFalse(self.window.record_title.isVisible())
        self.assertFalse(self.window.supplement_panel.isVisible())
        self.assertIn("assets", str(self.audio_preview.path))
        self.assertFalse(self.window.feedback_panel.isVisible())

        with self.store.connect() as connection:
            reflection = connection.execute(
                "SELECT id, position_ms FROM reflections"
            ).fetchone()
            original = connection.execute(
                "SELECT reflection_id, audio_asset_id FROM original_reflections"
            ).fetchone()
            entry = connection.execute(
                "SELECT reflection_id, role, body FROM original_text_entries"
            ).fetchone()
            asset = connection.execute(
                """SELECT relative_path, media_type, byte_length FROM assets
                   WHERE kind = 'audio'"""
            ).fetchone()
            evidence = connection.execute(
                """SELECT captured_at_ms, frame_asset_id FROM course_evidence
                   WHERE reflection_id = ?""",
                (reflection["id"],),
            ).fetchone()
            frame_asset = connection.execute(
                """SELECT relative_path, media_type, byte_length FROM assets
                   WHERE id = ?""",
                (evidence["frame_asset_id"],),
            ).fetchone()
        self.assertEqual(reflection["position_ms"], 9_876)
        self.assertEqual(original["reflection_id"], reflection["id"])
        self.assertEqual(entry["reflection_id"], reflection["id"])
        self.assertEqual(entry["role"], "supplement")
        self.assertEqual(entry["body"], "语音之外的合成补充")
        self.assertEqual(asset["media_type"], "audio/wav")
        self.assertGreater(asset["byte_length"], 44)
        self.assertTrue((self.store.layout.root / asset["relative_path"]).is_file())
        self.assertEqual(evidence["captured_at_ms"], 9_876)
        self.assertEqual(frame_asset["media_type"], "image/png")
        self.assertGreater(frame_asset["byte_length"], 24)
        self.assertTrue(
            (self.store.layout.root / frame_asset["relative_path"]).is_file()
        )
        self.assertEqual(list(self.store.layout.temporary.glob("capture-*.wav")), [])

    def test_ready_recording_can_be_replaced_from_clickable_text_action(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.backend.position_changed.emit(8_000)
        self.window.lock_point_button.click()

        self.recorder.duration_changed.emit(1_250)
        with patch.object(self.capture, "commit_voice", side_effect=OSError("synthetic disk full")):
            self.window.record_button.click()
        self.app.processEvents()

        first_draft = self.window._audio_draft_path
        self.assertIsNotNone(first_draft)
        self.assertTrue(first_draft.is_file())
        self.assertEqual(self.window.record_title.text(), "重录这段")
        self.assertTrue(self.window.record_title.isEnabled())
        self.assertIn("替换当前未保存录音", self.window.record_note.text())

        self.window.record_title.click()
        self.app.processEvents()

        self.assertTrue(self.recorder.is_recording)
        self.assertEqual(self.window.record_title.text(), "停止录音")
        self.assertFalse(self.window._audio_ready)
        self.assertNotEqual(self.window._audio_draft_path, first_draft)
        self.assertFalse(first_draft.exists())

    def test_side_panel_wheel_moves_past_controls_and_nested_text_edges(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        self.app.processEvents()

        outer = self.window.composer_scroll.verticalScrollBar()
        outer.setRange(0, 500)
        outer.setValue(100)

        handled = self.window._route_side_panel_wheel(
            self.window.audio_preview_position, -120
        )

        self.assertTrue(handled)
        self.assertGreater(outer.value(), 100)
        self.assertGreaterEqual(outer.sizeHint().width(), 16)

        editor = self.window.supplement_text
        editor.setPlainText("\n".join(f"合成文字 {index}" for index in range(80)))
        self.app.processEvents()
        inner = editor.verticalScrollBar()
        self.assertGreater(inner.maximum(), inner.minimum())
        inner.setValue((inner.minimum() + inner.maximum()) // 2)
        outer.setRange(0, 500)
        outer.setValue(outer.minimum())
        outer_before = outer.value()

        handled_inside = self.window._route_side_panel_wheel(
            editor.viewport(), -120
        )

        self.assertFalse(handled_inside)
        self.assertEqual(outer.value(), outer_before)

        inner.setValue(inner.maximum())
        handled_at_edge = self.window._route_side_panel_wheel(
            editor.viewport(), -120
        )

        self.assertTrue(handled_at_edge)
        self.assertGreater(outer.value(), outer_before)

    def test_microphone_choice_is_visible_and_changes_the_recorder_input(self) -> None:
        self.assertEqual(self.window.microphone_combo.count(), 2)
        self.assertIn("系统默认", self.window.microphone_combo.currentText())

        self.window.microphone_combo.setCurrentIndex(1)
        self.app.processEvents()

        self.assertEqual(self.recorder.selected_input_id, b"realtek")
        self.assertEqual(self.recorder.selected_inputs, [b"realtek"])
        self.assertIn("microphone array", self.window.microphone_combo.currentText())

    def test_recording_level_gives_live_feedback_and_locks_device_choice(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        self.app.processEvents()

        self.assertFalse(self.window.microphone_combo.isEnabled())
        self.recorder.level_changed.emit(-58.0)
        self.app.processEvents()
        self.assertIn("正在等待说话", self.window.input_level_status.text())
        low_value = self.window.input_level.value()

        self.recorder.level_changed.emit(-22.0)
        self.recorder.duration_changed.emit(1_500)
        self.app.processEvents()
        self.assertGreater(self.window.input_level.value(), low_value)
        self.assertIn("正在收到声音", self.window.input_level_status.text())

        self.window.record_button.click()
        self.app.processEvents()

        self.assertTrue(self.window.microphone_combo.isEnabled())
        self.assertIn("已检测到声音", self.window.input_level_status.text())
        self.assertIsNotNone(self.window._composer_saved_record_id)

    def test_low_recording_level_warns_without_blocking_local_save(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        self.recorder.level_changed.emit(-52.0)
        self.recorder.duration_changed.emit(1_500)
        self.window.record_button.click()
        self.app.processEvents()

        self.assertIn("本次声音偏小", self.window.input_level_status.text())
        self.assertIn("声音偏小", self.window.composer_status_label.text())
        self.assertIsNotNone(self.window._composer_saved_record_id)

    def test_normal_pauses_do_not_turn_recording_into_low_volume_warning(self):
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        self.recorder.level_changed.emit(-42.0)
        self.recorder.duration_changed.emit(10_000)
        for _ in range(100):
            self.recorder.level_changed.emit(-90.0)
        self.assertIn("已收到声音", self.window.input_level_status.text())
        self.window.record_button.click()
        self.assertIn("已检测到声音", self.window.input_level_status.text())
        self.assertNotIn("声音偏小", self.window.composer_status_label.text())
        self.assertIsNotNone(self.window._composer_saved_record_id)

    def test_sustained_silence_warns_after_startup_grace_period(self):
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        self.recorder.level_changed.emit(-100.0)
        self.assertIn("正在等待说话", self.window.input_level_status.text())
        self.recorder.duration_changed.emit(3_100)
        self.recorder.level_changed.emit(-100.0)
        self.assertIn("核对上方所选麦克风", self.window.input_level_status.text())
        self.window.record_button.click()
        self.assertIn("声音偏小", self.window.input_level_status.text())
        self.assertIsNotNone(self.window._composer_saved_record_id)

    def test_auto_save_previews_only_saved_audio_even_if_draft_cleanup_is_locked(self):
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        draft = self.window._audio_draft_path
        with patch.object(self.capture, "discard_audio_draft", side_effect=PermissionError(32, "locked")), \
             patch.object(self.audio_preview, "load", wraps=self.audio_preview.load) as load, \
             self.assertLogs("recallframe.application.capture", level="WARNING"):
            self.window.record_button.click()
        record_id = self.window._composer_saved_record_id
        self.assertIsNotNone(record_id)
        self.assertIsNone(self.window._audio_draft_path)
        self.assertTrue(draft.exists())
        self.assertTrue(load.called)
        self.assertTrue(all(call.args[0] != draft for call in load.call_args_list))
        self.window._save_capture()
        self.assertEqual(len(self.capture.list_records(self.course_id)), 1)
        self.assertNotIn("保存失败", self.window.composer_status_label.text())

    def test_missing_meter_data_is_unknown_not_low_volume(self):
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        self.recorder.duration_changed.emit(2_000)
        self.window.record_button.click()
        self.assertIn("未取得音量检测数据", self.window.input_level_status.text())
        self.assertNotIn("声音偏小", self.window.composer_status_label.text())

    def test_cancel_during_recording_stops_and_removes_the_draft(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        self.app.processEvents()
        self.assertTrue(self.recorder.is_recording)

        self.window.cancel_lock_button.click()
        self.app.processEvents()

        self.assertFalse(self.recorder.is_recording)
        self.assertIsNone(self.playback.locked_point)
        self.assertEqual(list(self.store.layout.temporary.glob("capture-*.wav")), [])
        with self.store.connect() as connection:
            counts = {
                table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in ("reflections", "assets", "course_evidence")
            }
        self.assertEqual(counts, {table: 0 for table in counts})
        self.assertEqual(list(self.store.layout.frames.iterdir()), [])

    def test_recording_start_failure_keeps_the_locked_draft_retryable(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.recorder.start_error = "合成麦克风启动失败"
        self.window.lock_point_button.click()

        self.app.processEvents()

        self.assertIsNotNone(self.playback.locked_point)
        self.assertIn("合成麦克风启动失败", self.window.composer_status_label.text())
        self.assertTrue(self.window.voice_mode_button.isEnabled())
        self.assertTrue(self.window.text_mode_button.isEnabled())
        self.assertEqual(list(self.store.layout.temporary.glob("capture-*.wav")), [])
        with self.store.connect() as connection:
            counts = {
                table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in ("reflections", "assets", "course_evidence")
            }
        self.assertEqual(counts, {table: 0 for table in counts})
        self.assertEqual(list(self.store.layout.frames.iterdir()), [])

    def test_close_during_recording_finalizes_then_discards_the_draft(self) -> None:
        self.window.play_pause_button.click()
        self.backend.duration_changed.emit(30_000)
        self.window.lock_point_button.click()
        self.assertTrue(self.recorder.is_recording)

        self.window.close()
        self.app.processEvents()
        self.app.processEvents()

        self.assertFalse(self.window.isVisible())
        self.assertFalse(self.recorder.is_recording)
        self.assertTrue(self.playback.closed)
        self.assertEqual(list(self.store.layout.temporary.glob("capture-*.wav")), [])
        with self.store.connect() as connection:
            counts = {
                table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in ("reflections", "assets", "course_evidence")
            }
        self.assertEqual(counts, {table: 0 for table in counts})
        self.assertEqual(list(self.store.layout.frames.iterdir()), [])

    def test_primary_controls_have_visible_labels_and_icons(self) -> None:
        controls = (
            self.window.register_button,
            self.window.play_pause_button,
            self.window.rewind_button,
            self.window.forward_button,
            self.window.lock_point_button,
            self.window.playlist_toggle_button,
            self.window.save_record_button,
        )
        for control in controls:
            self.assertTrue(control.text())
            self.assertFalse(control.icon().isNull())
            self.assertGreaterEqual(control.sizeHint().height(), 40)

        self.assertEqual(self.window.font().pointSize(), 11)
        self.assertEqual(self.window.lock_point_button.objectName(), "primaryAction")
        self.assertEqual(self.window.record_button.objectName(), "recordAction")
        self.assertTrue(self.window.fullscreen_button.icon().isNull())

    def test_playlist_expands_as_layout_sidebar_without_import_actions(self) -> None:
        original_window_size = self.window.size()
        original_video_size = self.window.video.size()
        self.assertEqual(self.window.playlist_label.text(), "播放列表")
        self.assertEqual(self.window.registered.accessibleName(), "播放列表")
        self.assertFalse(self.window.playlist_panel.isVisible())
        self.assertGreaterEqual(self.window.playlist_panel.minimumWidth(), 250)
        self.assertIn("双击视频直接播放", self.window.playlist_hint.text())
        self.assertGreaterEqual(
            self.window.control_layout.indexOf(self.window.register_button), 0
        )
        self.assertEqual(
            self.window.playlist_panel.layout().indexOf(self.window.register_button), -1
        )
        self.assertEqual(self.window.relink_button.text(), "定位原视频文件")

        self.window.playlist_toggle_button.click()
        self.app.processEvents()
        self.assertTrue(self.window.playlist_panel.isVisible())
        self.assertFalse(self.window.playlist_panel.isWindow())
        self.assertIs(
            self.window.playlist_panel.parent(),
            self.window.centralWidget(),
        )
        self.assertGreaterEqual(
            self.window.body_layout.indexOf(self.window.playlist_panel),
            0,
        )
        self.assertTrue(self.window.playlist_close_button.isVisible())
        self.assertLessEqual(
            self.window.playlist_panel.mapToGlobal(
                QPoint(self.window.playlist_panel.width(), 0)
            ).x(),
            self.window.video.mapToGlobal(QPoint(0, 0)).x(),
        )
        self.assertEqual(
            self.window.playlist_panel.height(),
            self.window.content_widget.height(),
        )
        expanded_video_size = self.window.video.size()
        self.assertLess(expanded_video_size.width(), original_video_size.width())
        self.assertEqual(expanded_video_size.height(), original_video_size.height())
        self.assertEqual(self.window.playlist_toggle_button.text(), "收起列表")
        self.assertEqual(self.window.size(), original_window_size)
        self.window.playlist_close_button.click()
        self.app.processEvents()
        self.app.processEvents()
        self.assertFalse(self.window.playlist_panel.isVisible())
        self.assertEqual(self.window.playlist_toggle_button.text(), "播放列表")
        self.assertEqual(self.window.video.size(), original_video_size)
        self.assertEqual(
            self.window.video.aspectRatioMode(),
            Qt.AspectRatioMode.KeepAspectRatio,
        )

    def test_playlist_close_repeatedly_restores_exact_video_geometry(self) -> None:
        original_video_size = self.window.video.size()
        for _ in range(3):
            self.window.playlist_toggle_button.click()
            self.app.processEvents()
            self.assertTrue(self.window.playlist_panel.isVisible())
            self.assertLess(
                self.window.video.width(),
                original_video_size.width(),
            )
            self.window.playlist_close_button.click()
            self.app.processEvents()
            self.app.processEvents()
            self.assertFalse(self.window.playlist_panel.isVisible())
            self.assertEqual(self.window.video.size(), original_video_size)
            self.assertEqual(
                self.window.video.aspectRatioMode(),
                Qt.AspectRatioMode.KeepAspectRatio,
            )

    def test_layout_sidebars_are_mutually_exclusive(self) -> None:
        self.window.playlist_toggle_button.click()
        self.app.processEvents()
        self.assertTrue(self.window.playlist_panel.isVisible())

        self.window._show_composer_as_fullscreen_overlay()
        self.app.processEvents()
        self.assertFalse(self.window.playlist_panel.isVisible())
        self.assertFalse(self.window.playlist_toggle_button.isChecked())
        self.assertTrue(self.window.composer_panel.isVisible())

        self.window._hide_composer_panel(reset=True)
        self.window.playlist_toggle_button.click()
        self.window.history_button.setEnabled(True)
        self.window.history_button.click()
        self.app.processEvents()
        self.assertFalse(self.window.playlist_panel.isVisible())
        self.assertFalse(self.window.playlist_toggle_button.isChecked())
        self.assertTrue(self.window.composer_panel.isVisible())

    def test_rate_value_is_the_dropdown_target(self) -> None:
        self.assertEqual(self.window.rate_label.text(), "倍速")
        self.assertEqual(self.window.rate.currentText(), "1×")

        QTest.mouseClick(
            self.window.rate,
            Qt.MouseButton.LeftButton,
            pos=self.window.rate.rect().center(),
        )
        self.app.processEvents()

        self.assertTrue(self.window.rate.view().isVisible())
        self.window.rate.hidePopup()


if __name__ == "__main__":
    unittest.main()
