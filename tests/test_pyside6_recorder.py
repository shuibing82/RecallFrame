from __future__ import annotations

import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

try:
    from PySide6.QtCore import QCoreApplication

    from recallframe.media.pyside6_recorder import (
        PySide6AudioRecorder,
        pcm16_rms_dbfs,
    )
except ImportError:
    QCoreApplication = None
    PySide6AudioRecorder = None
    pcm16_rms_dbfs = None


class _SyntheticInputDevice:
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    def readAll(self) -> bytes:
        return self._chunks.pop(0) if self._chunks else b""


@unittest.skipIf(pcm16_rms_dbfs is None, "optional PySide6 dependency is absent")
class PcmLevelTests(unittest.TestCase):
    def test_default_input_follows_system_until_explicitly_selected(self):
        app = QCoreApplication.instance() or QCoreApplication([])
        internal = Mock(); internal.id.return_value = b"internal"
        internal.isNull.return_value = False
        external = Mock(); external.id.return_value = b"external"
        external.isNull.return_value = False
        api = "recallframe.media.pyside6_recorder.QMediaDevices"
        with patch(api + ".audioInputs", return_value=[internal, external]), \
             patch(api + ".defaultAudioInput", return_value=internal) as default:
            recorder = PySide6AudioRecorder()
            self.assertEqual(recorder.selected_input_id, b"internal")
            default.return_value = external
            self.assertEqual(recorder.selected_input_id, b"external")
            recorder.select_input(b"internal")
            self.assertEqual(recorder.selected_input_id, b"internal")
            with patch(api + ".audioInputs", return_value=[external]):
                self.assertIsNone(recorder._selected_device())
                self.assertIn("所选麦克风不可用", recorder.availability_error())

    def test_silence_uses_meter_floor(self) -> None:
        self.assertEqual(pcm16_rms_dbfs(b"\x00\x00" * 100), -100.0)

    def test_half_scale_pcm_is_about_minus_six_dbfs(self) -> None:
        content = struct.pack("<100h", *([16_384] * 100))
        self.assertAlmostEqual(pcm16_rms_dbfs(content), -6.02, places=2)

    def test_partial_sample_is_ignored(self) -> None:
        content = struct.pack("<2h", 8_192, -8_192) + b"\xff"
        self.assertAlmostEqual(pcm16_rms_dbfs(content), -12.04, places=2)

    def test_captured_pcm_writes_a_valid_wav_and_emits_level_and_duration(self) -> None:
        app = QCoreApplication.instance() or QCoreApplication([])
        self.assertIsNotNone(app)
        content = struct.pack("<4800h", *([16_384] * 4_800))
        levels: list[float] = []
        durations: list[int] = []
        recorder = PySide6AudioRecorder()
        recorder.level_changed.connect(levels.append)
        recorder.duration_changed.connect(durations.append)

        with tempfile.TemporaryDirectory() as temporary:
            output_path = Path(temporary) / "synthetic.wav"
            stream = wave.open(str(output_path), "wb")
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(48_000)
            recorder._device = _SyntheticInputDevice([content])
            recorder._wave_stream = stream
            recorder._is_recording = True

            recorder._drain_audio()
            recorder._finalize_recording()

            with wave.open(str(output_path), "rb") as recorded:
                self.assertEqual(recorded.getnchannels(), 1)
                self.assertEqual(recorded.getsampwidth(), 2)
                self.assertEqual(recorded.getframerate(), 48_000)
                self.assertEqual(recorded.getnframes(), 4_800)
                self.assertEqual(recorded.readframes(4_800), content)
        self.assertAlmostEqual(levels[-1], -6.02, places=2)
        self.assertEqual(durations[-1], 100)


if __name__ == "__main__":
    unittest.main()
