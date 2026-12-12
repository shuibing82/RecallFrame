"""Thin local WAV preview adapter for capture review controls."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer


class PySide6AudioPreview(QObject):
    """Play one local recording without sharing the video player's state."""

    position_changed = Signal(int)
    duration_changed = Signal(int)
    state_changed = Signal(str)
    error_occurred = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.audio_output = QAudioOutput(self)
        self._media_devices = QMediaDevices(self)
        self._media_devices.audioOutputsChanged.connect(self._sync_audio_output)
        self._sync_audio_output()
        self.audio_output.setVolume(0.8)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.positionChanged.connect(self.position_changed.emit)
        self.player.durationChanged.connect(self.duration_changed.emit)
        self.player.playbackStateChanged.connect(
            lambda state: self.state_changed.emit(state.name)
        )
        self.player.errorOccurred.connect(self._emit_error)

    def load(self, path: Path) -> None:
        if not path.is_file():
            raise FileNotFoundError(path)
        self.player.setSource(QUrl.fromLocalFile(str(path.resolve())))

    def play(self) -> None:
        self._sync_audio_output()
        self.player.play()

    def _sync_audio_output(self) -> None:
        """Keep recording previews on the same system output as video."""
        device = QMediaDevices.defaultAudioOutput()
        if self.audio_output.device().id() != device.id():
            self.audio_output.setDevice(device)

    def pause(self) -> None:
        self.player.pause()

    def stop(self) -> None:
        self.player.stop()

    def seek(self, position_ms: int) -> None:
        self.player.setPosition(max(0, position_ms))

    def close(self) -> None:
        self.player.stop()
        self.player.setSource(QUrl())

    def _emit_error(self, _error: QMediaPlayer.Error, error_string: str) -> None:
        message = error_string.strip() or self.player.errorString().strip()
        self.error_occurred.emit(message or "Unknown audio preview error")


__all__ = ["PySide6AudioPreview"]
