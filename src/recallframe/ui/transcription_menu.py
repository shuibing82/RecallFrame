"""Small local-engine chooser; changes apply only to subsequent jobs."""

from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMessageBox

from recallframe.application.transcription import (
    discover_local_transcription_service, selected_transcription_engine,
    save_transcription_engine,
)


def add_transcription_menu(window, store, local_root):
    names = {'sensevoice': 'SenseVoice · 中文快速', 'whisper': 'Whisper · 原有方案'}
    menu = window.menuBar().addMenu('语音转写')
    group = QActionGroup(window)
    group.setExclusive(True)
    actions = {}

    def refresh():
        selected = selected_transcription_engine(local_root)
        for key, action in actions.items():
            action.setChecked(key == selected)
        suffix = '（未配置）' if window.transcription is None else ''
        menu.setTitle('语音转写 · ' + ('SenseVoice' if selected == 'sensevoice' else 'Whisper') + suffix)

    def select(engine):
        current = window.transcription
        if current is not None and not current.is_idle():
            QMessageBox.information(window, '请稍候', '当前还有转写任务，请完成或取消后再切换。')
            refresh()
            return
        if current is not None and engine == selected_transcription_engine(local_root):
            refresh()
            return
        replacement = discover_local_transcription_service(store, local_root, engine=engine)
        if replacement is None:
            QMessageBox.information(window, '转写组件未配置', '这个引擎尚未安装完整，继续使用当前方案。')
            refresh()
            return
        try:
            save_transcription_engine(local_root, engine)
        except OSError:
            replacement.shutdown()
            QMessageBox.warning(window, '无法保存设置', '转写方案未切换，请检查本地目录是否可写。')
            refresh()
            return
        if current is not None:
            current.shutdown()
        window.transcription = replacement
        refresh()

    for engine, name in names.items():
        action = menu.addAction(name)
        action.setCheckable(True)
        group.addAction(action)
        actions[engine] = action
        action.triggered.connect(lambda checked=False, value=engine: select(value))
    refresh()
    return menu
