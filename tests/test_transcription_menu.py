import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication, QMainWindow
    from recallframe.ui.transcription_menu import add_transcription_menu
except ImportError:
    QApplication = None

from recallframe.application.transcription import selected_transcription_engine


@unittest.skipIf(QApplication is None, 'optional PySide6 is absent')
class TranscriptionMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.window = QMainWindow()
        self.current = Mock()
        self.current.is_idle.return_value = True
        self.window.transcription = self.current
        self.menu = add_transcription_menu(self.window, None, self.root)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.temp.cleanup()

    def test_switch_persists_then_can_return_to_whisper(self):
        replacement = Mock()
        replacement.is_idle.return_value = True
        with patch('recallframe.ui.transcription_menu.discover_local_transcription_service', return_value=replacement):
            self.menu.actions()[0].trigger()
        self.assertIs(self.window.transcription, replacement)
        self.current.shutdown.assert_called_once()
        self.assertEqual(selected_transcription_engine(self.root), 'sensevoice')
        self.assertIn('SenseVoice', self.menu.title())
        with patch('recallframe.ui.transcription_menu.discover_local_transcription_service', return_value=self.current):
            self.menu.actions()[1].trigger()
        self.assertEqual(selected_transcription_engine(self.root), 'whisper')
        replacement.shutdown.assert_called_once()

    def test_active_jobs_block_switch_and_keep_selected_action(self):
        self.current.is_idle.return_value = False
        with patch('recallframe.ui.transcription_menu.QMessageBox.information'), patch('recallframe.ui.transcription_menu.discover_local_transcription_service') as discover:
            self.menu.actions()[0].trigger()
        discover.assert_not_called()
        self.current.shutdown.assert_not_called()
        self.assertEqual(selected_transcription_engine(self.root), 'whisper')
        self.assertTrue(self.menu.actions()[1].isChecked())

    def test_missing_engine_preserves_current_service(self):
        with patch('recallframe.ui.transcription_menu.QMessageBox.information'), patch('recallframe.ui.transcription_menu.discover_local_transcription_service', return_value=None):
            self.menu.actions()[0].trigger()
        self.assertIs(self.window.transcription, self.current)
        self.current.shutdown.assert_not_called()
        self.assertEqual(selected_transcription_engine(self.root), 'whisper')


if __name__ == '__main__':
    unittest.main()
