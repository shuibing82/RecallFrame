from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtMultimedia import QVideoFrame, QVideoSink
    from PySide6.QtWidgets import QApplication

    from recallframe.media.pyside6_backend import PySide6PlaybackBackend
except ImportError:
    QApplication = None
    PySide6PlaybackBackend = None


@unittest.skipIf(QApplication is None, "optional PySide6 playback dependency is absent")
class PySide6PlaybackBackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_adapter_translates_source_volume_rate_and_close(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            media = Path(temporary) / "synthetic.mp4"
            media.write_bytes(b"synthetic-test-only")
            backend = PySide6PlaybackBackend()

            backend.load(media)
            backend.set_volume(0.35)
            backend.set_rate(1.5)

            self.assertEqual(
                Path(backend.player.source().toLocalFile()), media.resolve()
            )
            self.assertAlmostEqual(backend.audio_output.volume(), 0.35, places=5)
            self.assertAlmostEqual(backend.player.playbackRate(), 1.5, places=5)

            backend.close()
            self.assertTrue(backend.player.source().isEmpty())

    def test_adapter_copies_current_single_sink_frame_as_png(self) -> None:
        backend = PySide6PlaybackBackend()
        sink = QVideoSink()
        backend.set_video_output(sink)
        readiness: list[bool] = []
        backend.frame_ready_changed.connect(readiness.append)
        self.assertFalse(backend.has_decoded_frame())
        source = QImage(4, 3, QImage.Format.Format_RGB32)
        source.fill(QColor(220, 30, 30))
        sink.setVideoFrame(QVideoFrame(source))

        self.assertTrue(backend.has_decoded_frame())
        self.assertEqual(readiness, [True])
        frame_png = backend.capture_current_frame_png()
        decoded = QImage.fromData(frame_png, "PNG")

        self.assertFalse(decoded.isNull())
        self.assertEqual(decoded.size(), source.size())
        self.assertEqual(decoded.pixelColor(0, 0), QColor(220, 30, 30))
        self.assertIs(backend.player.videoSink(), sink)

        sink.setVideoFrame(QVideoFrame())
        self.assertFalse(backend.has_decoded_frame())
        self.assertEqual(readiness, [True, False])

    def test_loading_a_source_clears_previous_frame_readiness(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            media = Path(temporary) / "next-synthetic.mp4"
            media.write_bytes(b"synthetic-test-only")
            backend = PySide6PlaybackBackend()
            sink = QVideoSink()
            backend.set_video_output(sink)
            readiness: list[bool] = []
            backend.frame_ready_changed.connect(readiness.append)
            source = QImage(2, 2, QImage.Format.Format_RGB32)
            source.fill(QColor(30, 220, 30))
            sink.setVideoFrame(QVideoFrame(source))

            backend.load(media)

            self.assertFalse(backend.has_decoded_frame())
            self.assertEqual(readiness, [True, False])
            backend.close()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
