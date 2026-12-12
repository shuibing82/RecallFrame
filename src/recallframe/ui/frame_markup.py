"""Freehand annotation on a separate copy of the original frame."""

from copy import deepcopy

from PySide6.QtCore import Qt, QPointF, QBuffer, QIODevice
from PySide6.QtGui import QImage, QPainter, QPen, QColor
from PySide6.QtWidgets import (QWidget, QDialog, QVBoxLayout, QHBoxLayout,
                              QPushButton, QScrollArea, QSlider, QLabel, QMessageBox)


class MarkupCanvas(QWidget):
    def __init__(self, image, strokes, parent=None):
        super().__init__(parent)
        self.image = image
        self.strokes = deepcopy(strokes)
        self.color = "#ff3030"
        self.drawing = False
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _point(self, position):
        return [max(0., min(1., position.x() / self.width())),
                max(0., min(1., position.y() / self.height()))]

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drawing = True
            self.strokes.append({"color": self.color, "width": .003,
                                 "points": [self._point(event.position())]})
            self.update()

    def mouseMoveEvent(self, event):
        if self.drawing:
            self.strokes[-1]["points"].append(self._point(event.position()))
            self.update()

    def mouseReleaseEvent(self, event):
        if self.drawing and event.button() == Qt.MouseButton.LeftButton:
            self.strokes[-1]["points"].append(self._point(event.position()))
            self.drawing = False
            self.update()

    def _paint(self, painter, width, height):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Never resample the saved full-resolution image. Smooth only previews.
        preview = self.image if (width, height) == (self.image.width(), self.image.height()) else self.image.scaled(
            width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        painter.drawImage(0, 0, preview)
        for stroke in self.strokes:
            painter.setPen(QPen(QColor(stroke["color"]), max(1., stroke["width"] * width),
                                Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            points = [QPointF(x * width, y * height) for x, y in stroke["points"]]
            if len(points) == 1:
                painter.drawPoint(points[0])
            for start, end in zip(points, points[1:]):
                painter.drawLine(start, end)

    def paintEvent(self, event):
        painter = QPainter(self)
        self._paint(painter, self.width(), self.height())
        painter.end()

    def png(self):
        result = QImage(self.image.size(), QImage.Format.Format_ARGB32)
        painter = QPainter(result)
        self._paint(painter, result.width(), result.height())
        painter.end()
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not result.save(buffer, "PNG"):
            raise RuntimeError("无法生成标注图片")
        return bytes(buffer.data())


class FrameMarkupDialog(QDialog):
    def __init__(self, path, strokes, save, parent=None):
        super().__init__(parent)
        self.setWindowTitle("截图标注 · 按住鼠标左键画圈或画线")
        self.resize(1100, 800)
        image = QImage(str(path))
        if image.isNull():
            raise ValueError("无法读取截图")
        self.original_strokes = deepcopy(strokes)
        self.save_callback = save
        self.canvas = MarkupCanvas(image, strokes, self)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        for label, color in (("红色", "#ff3030"), ("黄色", "#ffdd00")):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, c=color: setattr(self.canvas, "color", c))
            row.addWidget(button)
        self.undo_button = QPushButton("撤销一笔")
        self.undo_button.clicked.connect(self.undo)
        row.addWidget(self.undo_button)
        clear = QPushButton("清空标注")
        clear.clicked.connect(self.clear)
        row.addWidget(clear)
        self.save_button = QPushButton("保存标注")
        self.save_button.clicked.connect(self.save)
        row.addWidget(self.save_button)
        layout.addLayout(row)
        zoom_row = QHBoxLayout()
        self.actual_size_button = QPushButton("原尺寸 100%")
        self.fit_button = QPushButton("适应窗口")
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setRange(10, 400)
        self.zoom_label = QLabel()
        self.zoom_label.setMinimumWidth(45)
        self.zoom.valueChanged.connect(self._set_zoom)
        self.actual_size_button.clicked.connect(lambda: self.zoom.setValue(100))
        self.fit_button.clicked.connect(self._fit_image)
        zoom_row.addWidget(self.actual_size_button)
        zoom_row.addWidget(self.fit_button)
        zoom_row.addWidget(self.zoom, 1)
        zoom_row.addWidget(self.zoom_label)
        layout.addLayout(zoom_row)
        layout.addWidget(QLabel(f"原图 {image.width()} × {image.height()} 像素 · 按住左键画圈；放大后可滚动查看。保存不降低分辨率。"))
        scroll = QScrollArea(self)
        self.scroll = scroll
        scroll.setWidget(self.canvas)
        scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(scroll)
        self.zoom.setValue(100)

    def _set_zoom(self, value):
        image = self.canvas.image
        self.canvas.setFixedSize(max(1, image.width() * value // 100),
                                 max(1, image.height() * value // 100))
        self.zoom_label.setText(f"{value}%")

    def _fit_image(self):
        viewport = self.scroll.viewport()
        image = self.canvas.image
        scale = min((viewport.width() - 4) / image.width(),
                    (viewport.height() - 4) / image.height())
        self.zoom.setValue(max(10, min(400, int(scale * 100))))

    def undo(self):
        if self.canvas.strokes:
            self.canvas.strokes.pop()
            self.canvas.update()

    def clear(self):
        self.canvas.strokes.clear()
        self.canvas.update()

    def save(self):
        try:
            self.save_callback(self.canvas.png(), self.canvas.strokes)
        except Exception as error:
            QMessageBox.warning(self, "保存失败", str(error))
            return
        self.original_strokes = deepcopy(self.canvas.strokes)
        self.accept()

    def reject(self):
        if self.canvas.strokes != self.original_strokes:
            answer = QMessageBox.question(self, "标注尚未保存", "放弃这次未保存的标注？",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Discard:
                return
        super().reject()
