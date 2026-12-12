"""Visible Windows acceptance for locked-time video-frame evidence.

The trial creates an isolated red/green/blue H.264 video, locks while green is
displayed, moves the real Qt backend to blue before saving, and verifies that
the saved history thumbnail and evidence file remain green.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from recallframe.application import (
    CaptureComposerService,
    PlaybackService,
    VideoLibraryService,
)
from recallframe.media.pyside6_backend import PySide6PlaybackBackend
from recallframe.storage import RecallFrameStore
from recallframe.ui.manual_player import ManualTrialWindow


class SyntheticRecorder(QObject):
    state_changed = Signal(str)
    duration_changed = Signal(int)
    level_changed = Signal(float)
    input_devices_changed = Signal()
    error_occurred = Signal(str)

    selected_input_id = None
    is_recording = False

    @staticmethod
    def input_devices() -> tuple[object, ...]:
        return ()

    @staticmethod
    def availability_error() -> str:
        return "合成验收不访问麦克风"

    @staticmethod
    def select_input(_device_id: bytes) -> None:
        raise RuntimeError("synthetic acceptance has no microphone")

    @staticmethod
    def start(_output_path: Path) -> None:
        raise RuntimeError("synthetic acceptance has no microphone")

    @staticmethod
    def stop() -> None:
        return None


class SyntheticAudioPreview(QObject):
    position_changed = Signal(int)
    duration_changed = Signal(int)
    state_changed = Signal(str)
    error_occurred = Signal(str)

    @staticmethod
    def load(_path: Path) -> None:
        return None

    @staticmethod
    def play() -> None:
        return None

    @staticmethod
    def pause() -> None:
        return None

    @staticmethod
    def stop() -> None:
        return None

    @staticmethod
    def seek(_position_ms: int) -> None:
        return None

    @staticmethod
    def close() -> None:
        return None


def make_video(path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg is unavailable for the synthetic acceptance clip")
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=red:s=640x360:r=30:d=3",
        "-f",
        "lavfi",
        "-i",
        "color=c=green:s=640x360:r=30:d=3",
        "-f",
        "lavfi",
        "-i",
        "color=c=blue:s=640x360:r=30:d=3",
        "-filter_complex",
        "[0:v][1:v][2:v]concat=n=3:v=1:a=0,format=yuv420p[v]",
        "-map",
        "[v]",
        "-c:v",
        "libx264",
        "-movflags",
        "+faststart",
        str(path),
    ]
    subprocess.run(command, check=True)


def center_rgb(image: QImage) -> tuple[int, int, int]:
    color = image.pixelColor(image.width() // 2, image.height() // 2)
    return color.red(), color.green(), color.blue()


def is_green(rgb: tuple[int, int, int]) -> bool:
    red, green, blue = rgb
    return green > red * 2 and green > blue * 2


def is_blue(rgb: tuple[int, int, int]) -> bool:
    red, green, blue = rgb
    return blue > red * 2 and blue > green * 2


class Acceptance(QObject):
    def __init__(self, window: ManualTrialWindow, store: RecallFrameStore, hold_ms: int):
        super().__init__(window)
        self.window = window
        self.store = store
        self.hold_ms = hold_ms
        self.phase = "loading"
        self.locked_position_ms = 0
        self.later_position_ms = 0
        self.window.backend.media_status_changed.connect(self._media_status_changed)
        self.window.backend.position_changed.connect(self._position_changed)
        self.window.video.videoSink().videoFrameChanged.connect(self._frame_changed)

    def start(self) -> None:
        if not self.window._open_selected():
            self.fail("synthetic video could not be opened")

    def _media_status_changed(self, status: str) -> None:
        if self.phase == "loading" and status in {"LoadedMedia", "BufferedMedia"}:
            self.phase = "seeking-green"
            self.window.backend.seek(4_200)
            self.window.backend.play()

    def _position_changed(self, position_ms: int) -> None:
        if self.phase == "seeking-green":
            self.locked_position_ms = max(self.locked_position_ms, position_ms)
        elif self.phase == "seeking-blue":
            self.later_position_ms = max(self.later_position_ms, position_ms)

    def _frame_changed(self, frame) -> None:
        if not frame.isValid():
            return
        image = frame.toImage()
        if image.isNull():
            return
        rgb = center_rgb(image)
        if self.phase == "seeking-green" and is_green(rgb):
            self.phase = "locking"
            self.window.backend.pause()
            QTimer.singleShot(300, self._lock_green_frame)
        elif self.phase == "seeking-blue" and is_blue(rgb):
            self.phase = "saving"
            self.window.backend.pause()
            QTimer.singleShot(300, self._save_after_blue_move)

    def _lock_green_frame(self) -> None:
        self.window._lock_current_point()
        locked = self.window.playback.locked_point
        if locked is None or self.window._locked_frame_png is None:
            self.fail("green frame did not lock")
            return
        self.locked_position_ms = locked.position_ms
        self.phase = "seeking-blue"
        self.window.backend.seek(7_200)
        self.window.backend.play()

    def _save_after_blue_move(self) -> None:
        self.window.primary_text.setPlainText("合成视频帧证据验收")
        self.window._save_capture()
        if self.window._composer_saved_record_id is None:
            self.fail("reflection save failed")
            return
        reflection_id = self.window._composer_saved_record_id
        record = self.window.capture.record(
            self.window._current_course_id(), reflection_id
        )
        if record.frame_path is None or not record.frame_path.is_file():
            self.fail("saved frame asset is missing")
            return
        saved_image = QImage(str(record.frame_path))
        current_image = self.window.video.videoSink().videoFrame().toImage()
        saved_rgb = center_rgb(saved_image)
        current_rgb = center_rgb(current_image)

        self.window._hide_composer_panel(reset=True)
        self.window.history_button.setChecked(True)
        self.window.history_detail_status.setText(
            "可见验收：历史缩略图为锁定时的绿色；播放器已移到蓝色。"
        )
        self.window.setWindowTitle("PASS · RecallFrame 合成视频帧验收")
        with self.store.connect() as connection:
            counts = {
                table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in (
                    "reflections",
                    "assets",
                    "course_evidence",
                    "original_text_entries",
                )
            }
        result = {
            "ok": (
                is_green(saved_rgb)
                and is_blue(current_rgb)
                and self.window.history_frame_label.isVisible()
                and counts
                == {
                    "reflections": 1,
                    "assets": 1,
                    "course_evidence": 1,
                    "original_text_entries": 1,
                }
            ),
            "locked_position_ms": self.locked_position_ms,
            "later_position_ms": self.later_position_ms,
            "saved_frame_rgb": saved_rgb,
            "current_video_rgb": current_rgb,
            "history_thumbnail_visible": self.window.history_frame_label.isVisible(),
            "counts": counts,
        }
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if not result["ok"]:
            self.window.setWindowTitle("FAIL · RecallFrame 合成视频帧验收")
        QTimer.singleShot(self.hold_ms, QApplication.instance().quit)

    def fail(self, message: str) -> None:
        self.phase = "failed"
        self.window.setWindowTitle("FAIL · RecallFrame 合成视频帧验收")
        self.window._set_error(message)
        print(json.dumps({"ok": False, "error": message}, ensure_ascii=False), flush=True)
        QTimer.singleShot(self.hold_ms, QApplication.instance().quit)


def run(hold_seconds: int) -> int:
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory(prefix="recallframe-frame-acceptance-") as temporary:
        root = Path(temporary)
        video_path = root / "rgb-timeline.mp4"
        make_video(video_path)
        store = RecallFrameStore(root / "store")
        store.initialize()
        library = VideoLibraryService(store)
        library.register_local_video("RGB synthetic timeline", video_path)
        capture = CaptureComposerService(store)
        capture.set_default_mode("text")
        backend = PySide6PlaybackBackend()
        playback = PlaybackService(library, backend)
        window = ManualTrialWindow(
            library,
            playback,
            backend,
            capture,
            SyntheticRecorder(),
            SyntheticAudioPreview(),
        )
        window.setWindowTitle("RUNNING · RecallFrame 合成视频帧验收")
        window.show()
        acceptance = Acceptance(window, store, max(1, hold_seconds) * 1_000)
        QTimer.singleShot(0, acceptance.start)
        app.exec()
        window.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hold-seconds", type=int, default=8)
    arguments = parser.parse_args()
    return run(arguments.hold_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
