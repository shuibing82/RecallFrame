"""Thin PySide6 Qt Multimedia adapter for the playback service boundary."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QUrl, Signal
from PySide6.QtGui import QTransform
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer, QVideoFrame


class PySide6PlaybackBackend(QObject):
    """Translate PlaybackBackend commands into one QMediaPlayer instance."""

    position_changed = Signal(int)
    duration_changed = Signal(int)
    playback_state_changed = Signal(str)
    media_status_changed = Signal(str)
    error_occurred = Signal(str)
    frame_ready_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.audio_output = QAudioOutput(self)
        self._media_devices = QMediaDevices(self)
        self._media_devices.audioOutputsChanged.connect(self._sync_audio_output)
        self._sync_audio_output()
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_output)
        self._video_sink = None
        self._frame_ready = False

        self.player.positionChanged.connect(self.position_changed.emit)
        self.player.durationChanged.connect(self.duration_changed.emit)
        self.player.playbackStateChanged.connect(
            lambda state: self.playback_state_changed.emit(state.name)
        )
        self.player.mediaStatusChanged.connect(
            lambda status: self.media_status_changed.emit(status.name)
        )
        self.player.errorOccurred.connect(self._emit_error)

    def set_video_output(self, output: QObject) -> None:
        """Attach a presentation-owned QVideoWidget or QVideoSink."""

        if self._video_sink is not None:
            self._video_sink.videoFrameChanged.disconnect(
                self._video_frame_changed
            )
        self.player.setVideoOutput(output)
        self._video_sink = self.player.videoSink()
        if self._video_sink is not None:
            self._video_sink.videoFrameChanged.connect(
                self._video_frame_changed
            )
        self._set_frame_ready(False)

    def has_decoded_frame(self) -> bool:
        """Return whether the current source has presented a valid frame."""

        return self._frame_ready

    def capture_current_frame_png(self) -> bytes:
        """Copy the frame already presented by the player's single video sink."""

        sink = self.player.videoSink()
        if sink is None:
            raise RuntimeError("video output does not expose a video sink")
        frame = sink.videoFrame()
        if not frame.isValid():
            raise RuntimeError("no decoded video frame is available")
        image = frame.toImage()
        if image.isNull():
            raise RuntimeError("the decoded video frame could not be converted")

        rotation = frame.rotation().value
        if rotation:
            image = image.transformed(QTransform().rotate(rotation))
        if frame.mirrored():
            image = image.mirrored(True, False)

        encoded = QByteArray()
        buffer = QBuffer(encoded)
        if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(
            buffer, "PNG"
        ):
            raise RuntimeError("the decoded video frame could not be encoded as PNG")
        return bytes(encoded)

    def load(self, path: Path) -> None:
        self._set_frame_ready(False)
        self.player.setSource(QUrl.fromLocalFile(str(path.resolve())))

    def play(self) -> None:
        self._sync_audio_output()
        self.player.play()

    def _sync_audio_output(self) -> None:
        """Follow the system output when headphones/default devices change."""
        device = QMediaDevices.defaultAudioOutput()
        if self.audio_output.device().id() != device.id():
            self.audio_output.setDevice(device)

    def pause(self) -> None:
        self.player.pause()

    def seek(self, position_ms: int) -> None:
        self.player.setPosition(position_ms)

    def set_volume(self, volume: float) -> None:
        self.audio_output.setVolume(volume)

    def set_rate(self, rate: float) -> None:
        self.player.setPlaybackRate(rate)

    def close(self) -> None:
        self._set_frame_ready(False)
        self.player.stop()
        self.player.setSource(QUrl())

    def _video_frame_changed(self, frame: QVideoFrame) -> None:
        self._set_frame_ready(frame.isValid())

    def _set_frame_ready(self, ready: bool) -> None:
        ready = bool(ready)
        if ready == self._frame_ready:
            return
        self._frame_ready = ready
        self.frame_ready_changed.emit(ready)

    def _emit_error(self, _error: QMediaPlayer.Error, error_string: str) -> None:
        message = error_string.strip() or self.player.errorString().strip()
        self.error_occurred.emit(message or "Unknown Qt Multimedia error")


__all__ = ["PySide6PlaybackBackend"]
