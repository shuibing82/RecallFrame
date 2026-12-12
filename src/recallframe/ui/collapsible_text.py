"""Selectable thought text with a five-line collapsed preview."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy


class CollapsibleThoughtText(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.expanded = False
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self.toggle_button = QPushButton("展开", parent)
        self.toggle_button.setObjectName("inlineAction")
        self.toggle_button.setAccessibleName("展开或收起想法文字")
        self.toggle_button.hide()
        self.toggle_button.clicked.connect(self._toggle)
        self._sync_height()

    def setText(self, text):
        super().setText(text)
        self._sync_height()

    def _toggle(self):
        self.expanded = not self.expanded
        self._sync_height()

    def _sync_height(self):
        collapsed_height = self.fontMetrics().lineSpacing() * 5
        overflow = self.heightForWidth(max(1, self.contentsRect().width())) > collapsed_height
        self.setMaximumHeight(16_777_215 if self.expanded else collapsed_height)
        self.setMinimumHeight(self.heightForWidth(max(1, self.contentsRect().width()))
                              if self.expanded else 0)
        self.toggle_button.setText("收起" if self.expanded else "展开")
        self.toggle_button.setVisible(overflow or self.expanded)
        self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_height()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "toggle_button"):
            self._sync_height()
