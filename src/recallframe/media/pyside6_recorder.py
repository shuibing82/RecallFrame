"""PySide6 adapter for original microphone WAV capture."""

from __future__ import annotations

import array
import math
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtMultimedia import (
    QAudio,
    QAudioDevice,
    QAudioFormat,
    QAudioSource,
    QMediaDevices,
)


@dataclass(frozen=True, slots=True)
class AudioInputChoice:
    """One selectable microphone exposed by Qt Multimedia."""

    device_id: bytes
    description: str
    is_default: bool


def pcm16_rms_dbfs(content: bytes) -> float:
    """Return an RMS level for little-endian signed 16-bit PCM."""

    usable_length = len(content) - (len(content) % 2)
    if usable_length < 2:
        return -100.0
    samples = array.array("h")
    samples.frombytes(content[:usable_length])
    if sys.byteorder != "little":
        samples.byteswap()
    mean_square = sum(sample * sample for sample in samples) / len(samples)
    if mean_square <= 0:
        return -100.0
    rms = math.sqrt(mean_square)
    return max(-100.0, 20.0 * math.log10(rms / 32_768.0))


class PySide6AudioRecorder(QObject):
    """Record one microphone draft to a caller-owned PCM WAV path."""

    state_changed = Signal(str)
    duration_changed = Signal(int)
    level_changed = Signal(float)
    input_devices_changed = Signal()
    error_occurred = Signal(str)

    _SAMPLE_RATE = 48_000
    _CHANNEL_COUNT = 1
    _SAMPLE_WIDTH = 2

    def __init__(self) -> None:
        super().__init__()
        self._media_devices = QMediaDevices(self)
        self._media_devices.audioInputsChanged.connect(
            self._handle_input_devices_changed
        )
        default_device = QMediaDevices.defaultAudioInput()
        self._selected_input_id = (
            None if default_device.isNull() else bytes(default_device.id())
        )
        self._input_explicitly_selected = False
        self._source: QAudioSource | None = None
        self._device = None
        self._wave_stream: wave.Wave_write | None = None
        self._pcm_remainder = bytearray()
        self._written_bytes = 0
        self._is_recording = False
        self._stopping = False

    @property
    def is_recording(self) -> bool:
        return self._is_recording

    @property
    def selected_input_id(self) -> bytes | None:
        if not self.is_recording:
            self._selected_device()
        return self._selected_input_id

    def input_devices(self) -> tuple[AudioInputChoice, ...]:
        default_id = bytes(QMediaDevices.defaultAudioInput().id())
        return tuple(
            AudioInputChoice(
                device_id=bytes(device.id()),
                description=device.description(),
                is_default=bytes(device.id()) == default_id,
            )
            for device in QMediaDevices.audioInputs()
        )

    def select_input(self, device_id: bytes) -> None:
        if self.is_recording:
            raise RuntimeError("cannot change microphone while recording")
        requested = bytes(device_id)
        if not any(choice.device_id == requested for choice in self.input_devices()):
            raise ValueError("selected microphone is no longer available")
        self._selected_input_id = requested
        self._input_explicitly_selected = True

    def availability_error(self) -> str | None:
        device = self._selected_device()
        if device is None:
            return "所选麦克风不可用，请连接设备或在麦克风列表中重新选择。"
        if not device.isFormatSupported(self._capture_format()):
            return "当前麦克风不支持 48 kHz 单声道录音，请切换其他设备。"
        return None

    def start(self, output_path: Path) -> None:
        if self.is_recording:
            raise RuntimeError("microphone recording is already active")
        availability_error = self.availability_error()
        if availability_error is not None:
            raise RuntimeError(availability_error)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if output_path.exists():
            raise FileExistsError(output_path)

        device = self._selected_device()
        if device is None:
            raise RuntimeError("selected microphone is no longer available")
        source = QAudioSource(device, self._capture_format(), self)
        source.setBufferSize(self._SAMPLE_RATE * self._SAMPLE_WIDTH // 10)

        stream: wave.Wave_write | None = None
        try:
            stream = wave.open(str(output_path), "wb")
            stream.setnchannels(self._CHANNEL_COUNT)
            stream.setsampwidth(self._SAMPLE_WIDTH)
            stream.setframerate(self._SAMPLE_RATE)
            self._source = source
            self._wave_stream = stream
            self._pcm_remainder.clear()
            self._written_bytes = 0
            self._is_recording = True
            device_io = source.start()
            if device_io is None:
                raise RuntimeError("麦克风未能开始提供音频数据。")
            self._device = device_io
            device_io.readyRead.connect(self._handle_ready_read)
            source.stateChanged.connect(self._source_state_changed)
            if (
                source.state() == QAudio.State.StoppedState
                and source.error() != QAudio.Error.NoError
            ):
                raise RuntimeError(f"麦克风启动失败：{source.error().name}")
        except Exception:
            self._is_recording = False
            self._source = None
            self._device = None
            self._wave_stream = None
            if stream is not None:
                stream.close()
            output_path.unlink(missing_ok=True)
            source.stop()
            source.deleteLater()
            raise
        self.duration_changed.emit(0)
        self.state_changed.emit("recording")

    def stop(self) -> None:
        if not self.is_recording:
            return
        self._stopping = True
        failure: Exception | None = None
        try:
            self._drain_audio()
            if self._source is not None:
                self._source.stop()
            self._drain_audio()
            self._finalize_recording()
        except Exception as error:
            failure = error
            if self._source is not None:
                self._source.stop()
            self._finalize_recording()
        finally:
            self._stopping = False
        if failure is not None:
            self.error_occurred.emit(
                f"录音文件写入失败：{str(failure) or failure.__class__.__name__}"
            )
        self.state_changed.emit("stopped")

    def _capture_format(self) -> QAudioFormat:
        audio_format = QAudioFormat()
        audio_format.setSampleRate(self._SAMPLE_RATE)
        audio_format.setChannelCount(self._CHANNEL_COUNT)
        audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        return audio_format

    def _selected_device(self) -> QAudioDevice | None:
        devices = QMediaDevices.audioInputs()
        if not devices:
            return None
        if not self._input_explicitly_selected:
            default_device = QMediaDevices.defaultAudioInput()
            if default_device.isNull():
                return None
            self._selected_input_id = bytes(default_device.id())
            return default_device
        selected = next(
            (
                device
                for device in devices
                if bytes(device.id()) == self._selected_input_id
            ),
            None,
        )
        if selected is not None:
            return selected
        # Never silently record a different device after an explicit selection.
        return None

    def _drain_audio(self) -> None:
        if self._device is None or self._wave_stream is None:
            return
        content = bytes(self._device.readAll())
        if not content:
            return
        content = bytes(self._pcm_remainder) + content
        frame_bytes = self._SAMPLE_WIDTH * self._CHANNEL_COUNT
        usable_length = len(content) - (len(content) % frame_bytes)
        if usable_length <= 0:
            self._pcm_remainder[:] = content
            return
        pcm = content[:usable_length]
        self._pcm_remainder[:] = content[usable_length:]
        self._wave_stream.writeframesraw(pcm)
        self._written_bytes += len(pcm)
        self.level_changed.emit(pcm16_rms_dbfs(pcm))
        frame_count = self._written_bytes // frame_bytes
        self.duration_changed.emit(round(frame_count * 1_000 / self._SAMPLE_RATE))

    def _handle_ready_read(self) -> None:
        try:
            self._drain_audio()
        except Exception as error:
            self._stopping = True
            try:
                if self._source is not None:
                    self._source.stop()
                self._finalize_recording()
            finally:
                self._stopping = False
            self.error_occurred.emit(
                f"录音文件写入失败：{str(error) or error.__class__.__name__}"
            )
            self.state_changed.emit("stopped")

    def _source_state_changed(self, state: QAudio.State) -> None:
        if (
            state != QAudio.State.StoppedState
            or not self.is_recording
            or self._stopping
        ):
            return
        source = self._source
        error_name = "AudioError"
        if source is not None:
            error_name = source.error().name
        self._drain_audio()
        self._finalize_recording()
        self.error_occurred.emit(f"麦克风录音中断：{error_name}")
        self.state_changed.emit("stopped")

    def _finalize_recording(self) -> None:
        stream = self._wave_stream
        source = self._source
        self._wave_stream = None
        self._source = None
        self._device = None
        self._pcm_remainder.clear()
        self._is_recording = False
        if stream is not None:
            stream.close()
        if source is not None:
            source.deleteLater()

    def _handle_input_devices_changed(self) -> None:
        if not self.is_recording:
            self._selected_device()
        self.input_devices_changed.emit()


__all__ = ["AudioInputChoice", "PySide6AudioRecorder", "pcm16_rms_dbfs"]
