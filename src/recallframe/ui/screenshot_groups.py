"""Fixed memo tabs and compact, course-local screenshot topics."""
from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QIcon, QPixmap, QPainter, QPen, QColor
from PySide6.QtWidgets import (QWidget, QFrame, QLabel, QPushButton, QCheckBox,
    QVBoxLayout, QHBoxLayout, QDialog, QLineEdit, QTextEdit, QDialogButtonBox,
    QMessageBox, QScrollArea, QSizePolicy, QComboBox)


def pen_icon():
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QPolygon
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor('#334155'), 1.5))
    painter.setBrush(QColor('#dbeafe'))
    painter.drawPolygon(QPolygon([QPoint(6, 15), QPoint(16, 5), QPoint(20, 9), QPoint(10, 19)]))
    painter.setBrush(QColor('#334155'))
    painter.drawPolygon(QPolygon([QPoint(6, 15), QPoint(10, 19), QPoint(4, 21)]))
    painter.drawLine(14, 7, 18, 11)
    painter.end()
    return QIcon(pixmap)


def screenshot_icon():
    pixmap = QPixmap(44, 44)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor('#a54b0b'), 3))
    painter.drawRoundedRect(4, 12, 36, 26, 4, 4)
    painter.drawEllipse(15, 17, 14, 14)
    painter.drawLine(11, 8, 23, 8)
    painter.end()
    return QIcon(pixmap)


class PreviewLabel(QLabel):
    """Fit previews to narrow cards without forcing horizontal overflow."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.original = QPixmap()
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def setPixmap(self, pixmap):
        self.original = pixmap
        self._fit()

    def _fit(self):
        if not self.original.isNull():
            fitted = self.original.scaled(QSize(max(1, self.width()), 160),
                Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            super().setPixmap(fitted)
            self.setFixedHeight(fitted.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


class ScreenshotGroups:
    def __init__(self, window):
        self.window = window
        self.sections = {}
        self.checks = {}
        self.selected = set()
        self.records = []
        self.members = {}
        self.groups = []
        self.signature = None
        self.screenshots = False
        self.toolbar = QWidget(window.composer_panel)
        layout = QVBoxLayout(self.toolbar)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.thought_tab = QPushButton('想法备忘')
        self.shot_tab = QPushButton('截图备忘')
        for button in (self.thought_tab, self.shot_tab):
            button.setCheckable(True)
            button.setStyleSheet("QPushButton:checked {background: #dbeafe; color: #1746a2; border: 1px solid #76a5eb; font-weight: bold;}")
            row.addWidget(button)
        self.thought_tab.clicked.connect(lambda: self.set_tab(False))
        self.shot_tab.clicked.connect(lambda: self.set_tab(True))
        layout.addLayout(row)
        self.combine_button = QPushButton('组合')
        self.combine_button.clicked.connect(self.combine)
        self.combine_button.setToolTip('勾选至少两张截图，组合成一个课题')
        self.join_button = QPushButton('加入已有组合')
        self.join_button.clicked.connect(self.join_existing)
        group_actions = QHBoxLayout()
        group_actions.setSpacing(6)
        for button in (self.combine_button, self.join_button):
            button.setStyleSheet('QPushButton {padding: 8px 4px;}')
            group_actions.addWidget(button, 1)
        layout.addLayout(group_actions)
        self.set_tab(False)
        self.toolbar.hide()

    def reset(self):
        for box, _, _ in self.sections.values():
            self.window.thought_feed_layout.removeWidget(box)
            box.hide(); box.deleteLater()
        self.sections.clear()
        self.checks.clear()
        self.selected.clear()
        self.records = []
        self.members = {}
        self.groups = []
        self.signature = None
        self.set_tab(False)

    def set_tab(self, screenshots):
        self.screenshots = screenshots
        self.thought_tab.setChecked(not screenshots)
        self.shot_tab.setChecked(screenshots)
        self.combine_button.setVisible(screenshots)
        self.join_button.setVisible(screenshots)
        self._filter()
        if hasattr(self.window, 'composer_scroll'):
            self.window.composer_scroll.verticalScrollBar().setValue(0)

    def _filter(self):
        w = self.window
        for r in self.records:
            if r.reflection_id in w._feed_cards:
                w._feed_cards[r.reflection_id][0].setVisible((r.mode == 'screenshot') == self.screenshots)
        active_groups = set(self.members.get(r.reflection_id) for r in self.records)
        for gid, (box, _, _) in self.sections.items():
            box.setVisible(self.screenshots and gid in active_groups)
        w.feed_empty_label.setText('还没有截图备忘，点击“保存当前截图”开始记录。' if self.screenshots else '还没有想法备忘，点击“记录想法”开始记录。')
        w.feed_empty_label.setVisible(not any((r.mode == 'screenshot') == self.screenshots for r in self.records))
        self.combine_button.setText(f'组合（{len(self.selected)} 张）' if self.selected else '组合')
        self.combine_button.setEnabled(len(self.selected) >= 2 and w.playback.locked_point is None)
        self.join_button.setEnabled(bool(self.selected) and bool(self.groups) and w.playback.locked_point is None)
        self.join_button.setToolTip('勾选截图后，加入本课程的已有组合' if self.groups else '还没有组合，请先勾选至少两张截图并点击“组合”')

    def _select(self, rid, checked):
        if checked:
            self.selected.add(rid)
        else:
            self.selected.discard(rid)
        self._filter()

    def combine(self):
        w = self.window
        if len(self.selected) < 2 or w.playback.locked_point is not None:
            return
        dialog = QDialog(w)
        dialog.setWindowTitle('组合为课题')
        dialog.resize(400, 280)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f'将选中的 {len(self.selected)} 张截图组合为一个课题'))
        title = QLineEdit(dialog); title.setObjectName('topicName'); title.setMaxLength(100)
        title.setPlaceholderText('课题名称（必填）')
        description = QTextEdit(dialog); description.setObjectName('topicDescription')
        description.setPlaceholderText('简要说明（可选，最多 1000 字）')
        layout.addWidget(title); layout.addWidget(description)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('组合')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(False)
        title.textChanged.connect(lambda text: buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(bool(text.strip())))
        layout.addWidget(buttons)
        buttons.rejected.connect(dialog.reject)
        def save():
            try:
                ids = [r.reflection_id for r in self.records if r.reflection_id in self.selected]
                w.capture.combine_screenshots(w._current_course_id(), ids, title.text(), description.toPlainText())
            except Exception as error:
                QMessageBox.warning(dialog, '组合失败', str(error)); return
            for check in self.checks.values():
                check.setChecked(False)
            self.selected.clear()
            w._refresh_thought_feed()
            dialog.accept()
        buttons.accepted.connect(save)
        dialog.exec(); dialog.deleteLater()

    def join_existing(self):
        w = self.window
        if not self.selected or w.playback.locked_point is not None:
            return
        groups, members = w.capture.screenshot_groups(w._current_course_id())
        if not groups:
            return
        dialog = QDialog(w)
        dialog.setWindowTitle('加入已有组合')
        dialog.resize(360, 180)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f'将选中的 {len(self.selected)} 张截图加入：'))
        choices = QComboBox(dialog)
        choices.setObjectName('existingScreenshotGroup')
        for group in groups:
            count = sum(gid == group['id'] for gid in members.values())
            choices.addItem(f"{group['title']}（{count} 张）", group['id'])
        layout.addWidget(choices)
        hint = QLabel('已在其他组合中的截图会移到所选组合。', dialog)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('加入')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        layout.addWidget(buttons)
        buttons.rejected.connect(dialog.reject)
        def save():
            gid = choices.currentData()
            ids = [r.reflection_id for r in self.records if r.reflection_id in self.selected]
            try:
                w.capture.assign_screenshot_group(w._current_course_id(), ids, gid)
            except Exception as error:
                QMessageBox.warning(dialog, '加入失败', str(error))
                return
            for check in self.checks.values():
                check.setChecked(False)
            self.selected.clear()
            w._refresh_thought_feed()
            dialog.accept()
            def reveal():
                if gid in self.sections:
                    w.composer_scroll.ensureWidgetVisible(self.sections[gid][0], 0, 8)
            QTimer.singleShot(0, reveal)
        buttons.accepted.connect(save)
        dialog.exec()
        dialog.deleteLater()

    def _preview(self, label, record, size):
        markup = self.window.capture.frame_markup(record.reflection_id)
        path = markup[0] if markup else record.frame_path
        pixmap = QPixmap(str(path))
        label.setPixmap(pixmap.scaled(size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def _section(self, group, records):
        w = self.window
        box = QFrame(w.thought_feed); box.setObjectName('screenshotTopic')
        box.setStyleSheet('QFrame#screenshotTopic {border: 2px solid #d9a066; border-radius: 10px; background: #fff8ef;}')
        layout = QVBoxLayout(box); layout.setContentsMargins(10, 10, 10, 10)
        cover = PreviewLabel(box); cover.setObjectName('topicCover')
        cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview(cover, records[0], QSize(250, 160)); layout.addWidget(cover)
        strip = QScrollArea(box); strip.setWidgetResizable(True); strip.setFixedHeight(68)
        strip.setFrameShape(QFrame.Shape.NoFrame)
        strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        thumbs = QWidget(strip); row = QHBoxLayout(thumbs); row.setContentsMargins(0, 0, 0, 0)
        for index, record in enumerate(records):
            label = QLabel(thumbs); label.setFixedSize(54, 42)
            label.setToolTip(f'第 {index+1} 张截图')
            self._preview(label, record, QSize(54, 42)); row.addWidget(label)
        row.addStretch(); strip.setWidget(thumbs); layout.addWidget(strip)
        title = QLabel(group['title'], box); title.setObjectName('topicTitle')
        title.setTextFormat(Qt.TextFormat.PlainText); title.setWordWrap(True)
        title.setStyleSheet('color: #8c430e; font-weight: 700;'); layout.addWidget(title)
        description = QLabel(group.get('description') or '暂无简要说明', box)
        description.setTextFormat(Qt.TextFormat.PlainText); description.setWordWrap(True); layout.addWidget(description)
        toggle = QPushButton(box); toggle.setCheckable(True)
        content = QWidget(box); QVBoxLayout(content).setContentsMargins(0, 0, 0, 0)
        toggle.toggled.connect(content.setVisible)
        toggle.toggled.connect(lambda checked: toggle.setText(f'{len(records)} 张截图 · {"收起" if checked else "展开"}'))
        toggle.setText(f'{len(records)} 张截图 · 展开')
        layout.addWidget(toggle); layout.addWidget(content); content.hide()
        return box, content, toggle

    def sync(self, records):
        w = self.window
        self.records = list(reversed(records))
        groups, self.members = w.capture.screenshot_groups(w._current_course_id())
        self.groups = groups
        active = {r.reflection_id for r in records}
        self.selected.intersection_update(active)
        self.checks = {rid: check for rid, check in self.checks.items() if rid in active}
        for r in records:
            if r.mode == 'screenshot' and r.reflection_id not in self.checks:
                card = w._feed_cards[r.reflection_id][0]
                check = QCheckBox('选择截图', card)
                check.toggled.connect(lambda checked, rid=r.reflection_id: self._select(rid, checked))
                card.layout().insertWidget(0, check)
                self.checks[r.reflection_id] = check
        signature = (tuple((g['id'], g['title'], g.get('description')) for g in groups),
                     tuple((r.reflection_id, self.members.get(r.reflection_id), str(w.capture.frame_markup(r.reflection_id))) for r in self.records if r.mode == 'screenshot'))
        if signature != self.signature:
            self.signature = signature
            expanded = {gid for gid, (_, _, toggle) in self.sections.items() if toggle.isChecked()}
            # Reparent cards before deleting their former group containers.
            for card, *_ in w._feed_cards.values():
                card.parentWidget().layout().removeWidget(card)
                card.setParent(w.thought_feed)
            for box, _, _ in self.sections.values():
                w.thought_feed_layout.removeWidget(box); box.hide(); box.deleteLater()
            self.sections.clear()
            for group in groups:
                shots = [r for r in self.records if self.members.get(r.reflection_id) == group['id']]
                if shots:
                    self.sections[group['id']] = self._section(group, shots)
                    self.sections[group['id']][2].setChecked(group['id'] in expanded)
            inserted = set()
            for r in self.records:
                card = w._feed_cards[r.reflection_id][0]
                gid = self.members.get(r.reflection_id)
                if gid in self.sections:
                    box, content, _ = self.sections[gid]
                    if gid not in inserted:
                        w.thought_feed_layout.addWidget(box); inserted.add(gid)
                    content.layout().addWidget(card)
                else:
                    w.thought_feed_layout.addWidget(card)
        self._filter()
