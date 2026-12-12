"""Play one explicit test file through Qt Multimedia and report observed events."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtMultimedia import QVideoSink
from PySide6.QtWidgets import QApplication

from recallframe.media.pyside6_backend import PySide6PlaybackBackend


def run(media_path: Path, timeout_ms: int) -> dict[str, object]:
    app = QApplication.instance() or QApplication([])
    backend = PySide6PlaybackBackend()
    sink = QVideoSink()
    backend.set_video_output(sink)
    result: dict[str, object] = {
        "frames": 0,
        "duration_ms": 0,
        "max_position_ms": 0,
        "statuses": [],
        "errors": [],
        "timed_out": False,
    }

    def count_frame(frame) -> None:
        if frame.isValid():
            result["frames"] = int(result["frames"]) + 1

    def update_duration(value: int) -> None:
        result["duration_ms"] = value

    def update_position(value: int) -> None:
        result["max_position_ms"] = max(int(result["max_position_ms"]), value)

    def update_status(value: str) -> None:
        statuses = result["statuses"]
        assert isinstance(statuses, list)
        statuses.append(value)
        if value == "EndOfMedia":
            app.quit()

    def add_error(value: str) -> None:
        errors = result["errors"]
        assert isinstance(errors, list)
        errors.append(value)

    def timeout() -> None:
        result["timed_out"] = True
        app.quit()

    sink.videoFrameChanged.connect(count_frame)
    backend.duration_changed.connect(update_duration)
    backend.position_changed.connect(update_position)
    backend.media_status_changed.connect(update_status)
    backend.error_occurred.connect(add_error)
    QTimer.singleShot(timeout_ms, timeout)

    backend.set_volume(0.05)
    backend.load(media_path)
    backend.play()
    app.exec()
    backend.close()
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("media", type=Path)
    parser.add_argument("--timeout-ms", type=int, default=10_000)
    arguments = parser.parse_args()
    print(json.dumps(run(arguments.media.resolve(), arguments.timeout_ms)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
