"""Device changes must update both playback paths without changing media state."""

import importlib
import unittest
import os
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

try:
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


if QApplication is not None:
    class DeviceNotifications(QObject):
        audioOutputsChanged = Signal()


@unittest.skipIf(QApplication is None, "optional PySide6 dependency is absent")
class AudioOutputRoutingTests(unittest.TestCase):
    def test_default_changes_and_play_refresh_both_output_paths(self):
        app = QApplication.instance() or QApplication([])
        for module_name, class_name in (
            ("pyside6_backend", "PySide6PlaybackBackend"),
            ("pyside6_audio_preview", "PySide6AudioPreview"),
        ):
            with self.subTest(adapter=class_name):
                module = importlib.import_module("recallframe.media." + module_name)
                speakers, headphones = Mock(), Mock()
                speakers.id.return_value = b"speakers"
                headphones.id.return_value = b"headphones"
                output, player = Mock(), Mock()
                current = [speakers]
                output.device.side_effect = lambda: current[0]
                output.setDevice.side_effect = lambda device: current.__setitem__(0, device)
                notifications = DeviceNotifications()
                with patch.object(module, "QAudioOutput", return_value=output), \
                     patch.object(module, "QMediaPlayer", return_value=player), \
                     patch.object(module, "QMediaDevices") as devices:
                    devices.return_value = notifications
                    devices.defaultAudioOutput.return_value = speakers
                    adapter = getattr(module, class_name)()
                    output.setDevice.assert_not_called()

                    devices.defaultAudioOutput.return_value = headphones
                    notifications.audioOutputsChanged.emit()
                    output.setDevice.assert_called_once_with(headphones)
                    player.setSource.assert_not_called()
                    player.setPosition.assert_not_called()
                    player.play.assert_not_called()
                    output.setVolume.reset_mock()
                    notifications.audioOutputsChanged.emit()
                    self.assertEqual(output.setDevice.call_count, 1)

                    devices.defaultAudioOutput.return_value = speakers
                    adapter.play()
                    self.assertIs(current[0], speakers)
                    player.play.assert_called_once()
                    output.setVolume.assert_not_called()
        self.assertIsNotNone(app)
