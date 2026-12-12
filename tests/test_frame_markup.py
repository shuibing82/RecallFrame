import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt, QBuffer, QIODevice
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from recallframe.ui.frame_markup import FrameMarkupDialog
from recallframe.application.capture import CaptureComposerService
from recallframe.storage import RecallFrameStore
from recallframe.storage.migrations import MIGRATIONS


class FrameMarkupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = RecallFrameStore(self.root / "store")
        self.store.initialize()
        self.capture = CaptureComposerService(self.store)
        self.course = self.store.create_course("Synthetic course")
        image = QImage(640, 360, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.white)
        buffer = QBuffer(); buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        self.original = bytes(buffer.data())
        self.rid = self.capture.commit_screenshot(course_id=self.course,
            position_ms=1000, frame_png=self.original)
        self.path = self.capture.record(self.course, self.rid).frame_path

    def tearDown(self):
        self.temp.cleanup()

    def test_draw_reopen_undo_clear_versions_and_export_preserve_original(self):
        dialog = FrameMarkupDialog(self.path, [], lambda png, strokes:
            self.capture.save_frame_markup(self.rid, png, strokes))
        dialog.show(); QTest.qWait(30)
        canvas = dialog.canvas
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
        QTest.mouseMove(canvas, QPoint(150, 100))
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(200, 100))
        self.assertEqual(len(canvas.strokes), 1)
        self.assertGreaterEqual(len(canvas.strokes[0]["points"]), 2)
        dialog.save()
        annotated, strokes = self.capture.frame_markup(self.rid)
        rendered = QImage(str(annotated))
        self.assertEqual((rendered.width(), rendered.height()), (640, 360))
        self.assertNotEqual(annotated.read_bytes(), self.original)
        self.assertEqual(self.path.read_bytes(), self.original)
        reopened = CaptureComposerService(RecallFrameStore(self.store.layout.root))
        self.assertEqual(reopened.frame_markup(self.rid)[1], strokes)
        second = FrameMarkupDialog(self.path, strokes, lambda png, s:
            self.capture.save_frame_markup(self.rid, png, s))
        second.undo(); self.assertEqual(second.canvas.strokes, [])
        second.canvas.strokes = strokes.copy(); second.clear()
        second.save()
        self.assertEqual(len(self.store.list_frame_markups(self.rid)), 2)
        self.assertEqual(self.path.read_bytes(), self.original)
        output = self.root / "export.zip"
        self.capture.export_course(self.course, output)
        with zipfile.ZipFile(output) as archive:
            data = json.loads(archive.read("记录数据.json"))
            self.assertEqual(len(data["records"][0]["frame_markups"]), 2)
            self.assertEqual(len([n for n in archive.namelist() if n.endswith('.png')]), 3)
        dialog.deleteLater(); second.deleteLater()

    def test_failed_save_keeps_editor_and_no_assets_for_deleted_record(self):
        self.capture.delete_record(self.course, self.rid)
        before = set(self.store.layout.frames.iterdir())
        with self.assertRaises(ValueError):
            self.capture.save_frame_markup(self.rid, self.original, [])
        self.assertEqual(set(self.store.layout.frames.iterdir()), before)
        dialog = FrameMarkupDialog(self.path, [], lambda *args: (_ for _ in ()).throw(OSError('synthetic full')))
        dialog.show()
        with patch.object(QMessageBox, "warning") as warning:
            dialog.save()
        warning.assert_called_once()
        self.assertTrue(dialog.isVisible())
        dialog.reject(); dialog.deleteLater()

    def test_zoom_is_display_only_and_unmarked_pixels_are_preserved(self):
        from PySide6.QtGui import QPainter
        original = QImage(str(self.path))
        painter = QPainter(original)
        painter.setPen(Qt.GlobalColor.black)
        painter.drawText(20, 30, "Small screenshot text 123456789")
        for x in range(0, 640, 7):
            painter.drawLine(x, 50, x, 150)
        painter.end()
        sample = self.root / "detail.png"
        original.save(str(sample))
        dialog = FrameMarkupDialog(sample, [], lambda *args: None)
        self.assertEqual(dialog.zoom.value(), 100)
        for scale in (35, 100, 200, 400):
            dialog.zoom.setValue(scale)
            result = QImage.fromData(dialog.canvas.png())
            self.assertEqual(result.size(), original.size())
            self.assertEqual(result.pixelColor(200, 100), original.pixelColor(200, 100))
            self.assertEqual(result.convertToFormat(original.format()), original)
            self.assertEqual(dialog.canvas.width(), 640 * scale // 100)
        dialog.actual_size_button.click()
        self.assertEqual(dialog.zoom_label.text(), "100%")
        dialog.show(); QTest.qWait(30)
        dialog.fit_button.click()
        self.assertLessEqual(dialog.canvas.width(), dialog.scroll.viewport().width())
        self.assertLessEqual(dialog.canvas.height(), dialog.scroll.viewport().height())
        dialog.reject(); dialog.deleteLater()

    def test_v6_group_upgrade_preserves_existing_screenshots(self):
        old = RecallFrameStore(self.root / 'v6-synthetic')
        with patch('recallframe.storage.migrations.MIGRATIONS', MIGRATIONS[:6]):
            old.initialize()
        course = old.create_course('Synthetic v6')
        capture = CaptureComposerService(old)
        rid = capture.commit_screenshot(course_id=course, position_ms=2000, frame_png=self.original)
        old.initialize()
        self.assertEqual(old.schema_version(), 10)
        self.assertEqual(capture.record(course, rid).frame_path.read_bytes(), self.original)
        self.assertEqual(capture.screenshot_groups(course), ([], {}))
        self.assertEqual(len(list(old.layout.backups.glob('pre-schema-v6-to-v10-*.sqlite3'))), 1)

    def test_v7_topics_survive_upgrade(self):
        old = RecallFrameStore(self.root / 'v7-synthetic')
        with patch('recallframe.storage.migrations.MIGRATIONS', MIGRATIONS[:7]):
            old.initialize()
        course = old.create_course('Synthetic v7')
        capture = CaptureComposerService(old)
        rid = capture.commit_screenshot(course_id=course, position_ms=2000, frame_png=self.original)
        gid = capture.create_screenshot_group(course, 'Existing topic')
        capture.assign_screenshot_group(course, [rid], gid)
        old.initialize()
        groups, members = capture.screenshot_groups(course)
        self.assertEqual(groups[0]['description'], '')
        self.assertEqual(members, {rid: gid})
        self.assertEqual(capture.record(course, rid).frame_path.read_bytes(), self.original)
        self.assertEqual(len(list(old.layout.backups.glob('pre-schema-v7-to-v10-*.sqlite3'))), 1)

    def test_v5_upgrade_backed_up(self):
        old = RecallFrameStore(self.root / 'legacy-synthetic')
        with patch('recallframe.storage.migrations.MIGRATIONS', MIGRATIONS[:5]):
            old.initialize()
        self.assertEqual(old.schema_version(), 5)
        old.initialize()
        self.assertEqual(old.schema_version(), 10)
        self.assertEqual(len(list(old.layout.backups.glob('pre-schema-v5-to-v10-*.sqlite3'))), 1)
