"""Compact inline screenshot notes; edits append versions, never alter evidence."""
from PySide6.QtCore import Qt, QSize, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTextEdit
from recallframe.ui.screenshot_groups import PreviewLabel


class ScreenshotNote(QTextEdit):
    def __init__(self, window, record, card):
        super().__init__(card)
        self.window = window
        self.rid = record.reflection_id
        self.saved = None
        self.setObjectName('screenshotNote')
        self.setAcceptRichText(False)
        self.setPlaceholderText('输入这张截图的操作说明或想法…')
        self.setAccessibleName('截图说明')
        self.set_lines(False)
        self.sync(record)

    def set_lines(self, expanded):
        self.setFixedHeight(self.fontMetrics().lineSpacing() * (10 if expanded else 3) + 24)

    def text(self):
        return self.toPlainText()

    def sync(self, record):
        value = (record.screenshot_notes[-1] if record.screenshot_notes else
                 '\n'.join((*record.supplement_texts, *record.follow_up_notes)))
        if self.saved is None or (not self.document().isModified() and value != self.saved):
            self.setPlainText(value)
            self.document().setModified(False)
            self.saved = value

    def save(self, status):
        value = self.toPlainText().strip()
        if not value:
            status.setText('请输入说明后再保存')
            return
        if value == self.saved:
            status.setText('已保存')
            return
        try:
            self.window.capture.save_screenshot_note(self.rid, value)
        except Exception as error:
            status.setText(f'保存失败：{error}')
            return
        self.saved = value
        self.document().setModified(False)
        status.setText('已保存')


def build_screenshot_card(window, record, timestamp):
    card = QFrame(window.thought_feed)
    card.setObjectName('thoughtCard')
    card.setStyleSheet('QFrame#thoughtCard {border: 1px solid #d7dee8; border-radius: 8px; background: white;}')
    layout = QVBoxLayout(card)
    layout.setContentsMargins(10, 8, 10, 8)
    layout.setSpacing(6)
    header = QHBoxLayout()
    title = QLabel(f'截图 · 视频时间 {timestamp}', card)
    title.setWordWrap(True)
    title.setStyleSheet('color: #a54b0b; font-weight: 600;')
    header.addWidget(title, 1)
    delete = QPushButton('删除', card)
    delete.setObjectName('inlineAction')
    delete.clicked.connect(lambda: window._delete_feed_record(record.reflection_id))
    header.addWidget(delete)
    layout.addLayout(header)
    frame = PreviewLabel(card)
    frame.setObjectName('frameThumbnail')
    markup = window.capture.frame_markup(record.reflection_id)
    window._set_frame_thumbnail(frame, markup[0] if markup else record.frame_path, QSize(300,160))
    layout.addWidget(frame)
    actions = QHBoxLayout()
    actions.setSpacing(4)
    annotate = QPushButton('画笔标注', card)
    annotate.clicked.connect(lambda: window._annotate_frame(record.reflection_id))
    view = QPushButton('查看原图', card)
    view.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(record.frame_path))))
    save = QPushButton('保存说明', card)
    save.setObjectName('saveScreenshotNote')
    for button in (annotate, view, save):
        button.setStyleSheet('QPushButton {font-size: 12px; padding: 5px 3px; min-height: 22px; border-radius: 6px;}')
        actions.addWidget(button, 1)
    layout.addLayout(actions)
    editor = ScreenshotNote(window, record, card)
    layout.addWidget(editor)
    footer = QHBoxLayout()
    toggle = QPushButton('展开', card)
    toggle.setObjectName('inlineAction')
    toggle.setCheckable(True)
    toggle.toggled.connect(editor.set_lines)
    toggle.toggled.connect(lambda expanded: toggle.setText('收起' if expanded else '展开'))
    status = QLabel('已保存' if editor.text() else '', card)
    status.setWordWrap(True)
    status.setObjectName('secondaryLabel')
    save.clicked.connect(lambda: editor.save(status))
    editor.textChanged.connect(lambda: status.setText('未保存'))
    footer.addWidget(toggle)
    footer.addWidget(status, 1)
    layout.addLayout(footer)
    return card, editor, status
