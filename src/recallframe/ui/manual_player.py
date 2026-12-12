"""Minimal PySide6 playback shell with a non-persistent registered-video queue."""

from __future__ import annotations

import sys
import wave
from time import monotonic
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QColor,
    QCursor,
    QDesktopServices,
    QFont,
    QIcon,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtMultimediaWidgets import QVideoWidget
from recallframe.ui.branding import application_icon, configure_windows_identity
from recallframe.ui.collapsible_text import CollapsibleThoughtText
from recallframe.ui.screenshot_note import build_screenshot_card
from recallframe.ui.screenshot_groups import ScreenshotGroups, screenshot_icon, PreviewLabel, pen_icon

from recallframe.application import (
    CaptureComposerService,
    CaptureRecord,
    AgentAnalysisService,
    PlaybackService,
    TranscriptionAttempt,
    TranscriptionService,
    VideoLibraryService,
    discover_local_transcription_service,
)
from recallframe.media.pyside6_backend import PySide6PlaybackBackend
from recallframe.media.pyside6_audio_preview import PySide6AudioPreview
from recallframe.media.pyside6_recorder import PySide6AudioRecorder
from recallframe.storage import RecallFrameStore
from recallframe.application.playback import VideoVerificationRequired
from recallframe.media.inspection import inspect_video_file, inspect_video_files, InspectionCancelled
from recallframe.ui.file_job import run_file_job
from recallframe.ui.instance_lock import acquire_instance_lock


MEDIA_FILTER = (
    "Video files (*.mp4 *.mkv *.webm *.mov *.avi *.m4v);;All files (*)"
)
FULLSCREEN_BOTTOM_TRIGGER_HEIGHT = 48
FULLSCREEN_POINTER_POLL_INTERVAL_MS = 16
HISTORY_VISIBLE_ITEM_TARGET = 5

PLAY_BUTTON_STYLE = """
QPushButton { background: #38bdf8; color: #0c2940; border: 1px solid #0ea5e9; }
QPushButton:hover { background: #0ea5e9; }
QPushButton:pressed { background: #0284c7; color: #ffffff; }
QPushButton:disabled { background: #e0f2fe; color: #7b91a1; border-color: #bae6fd; }
"""
PAUSE_BUTTON_STYLE = """
QPushButton { background: #e2e5e9; color: #374151; border: 1px solid #adb5c0; }
QPushButton:hover { background: #d1d6dd; }
QPushButton:pressed { background: #bcc4ce; }
QPushButton:disabled { background: #eef0f3; color: #929baa; border-color: #d5dbe3; }
"""

WINDOW_STYLE = """
QMainWindow, QWidget#rootWidget {
    background: #f4f6f9;
    color: #172033;
}
QPushButton, QComboBox {
    min-height: 38px;
    padding: 0 10px;
    border: 1px solid #c9d0da;
    border-radius: 8px;
    background: #ffffff;
    color: #172033;
}
QComboBox {
    padding: 0;
}
QComboBox QLineEdit {
    min-height: 0;
    padding: 0;
    border: 0;
    background: transparent;
    color: #172033;
}
QComboBox::drop-down {
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 42px;
    border-left: 1px solid #c9d0da;
    border-top-right-radius: 7px;
    border-bottom-right-radius: 7px;
    background: #f7f9fc;
}
QComboBox::drop-down:hover { background: #e8eef6; }
QPushButton:hover { background: #eef3f9; border-color: #9aa8ba; }
QPushButton:pressed { background: #e3eaf3; }
QPushButton:disabled, QComboBox:disabled {
    background: #edf0f4;
    color: #7c8796;
    border-color: #d7dce3;
}
QPushButton#primaryAction {
    background: #2563eb;
    color: #ffffff;
    border-color: #2563eb;
    font-weight: 600;
}
QPushButton#primaryAction:hover { background: #0f5bc8; }
QPushButton#primaryAction:disabled {
    background: #a9bfdc;
    color: #f5f7fa;
    border-color: #a9bfdc;
}
QPushButton#savedTranscriptionAction {
    background: #ffffff;
    color: #1769e0;
    border-color: #a9c3e8;
    font-weight: 600;
}
QPushButton#savedTranscriptionAction:hover {
    background: #f2f6fc;
    border-color: #6f9ddd;
}
QPushButton#savedTranscriptionAction:disabled {
    background: #edf0f4;
    color: #7c8796;
    border-color: #d7dce3;
}
QFrame#rateControl {
    min-height: 38px;
    max-height: 38px;
    background: #ffffff;
    border: 1px solid #c9d0da;
    border-radius: 8px;
}
QLabel#rateControlLabel {
    background: transparent;
    border: 0;
    color: #172033;
    font-weight: 600;
}
QComboBox#rateSelector {
    min-height: 36px;
    max-height: 36px;
    padding: 0 24px 0 8px;
    background: #f7f9fc;
    border: 0;
    border-left: 1px solid #c9d0da;
    border-top-left-radius: 0;
    border-bottom-left-radius: 0;
    border-top-right-radius: 7px;
    border-bottom-right-radius: 7px;
}
QComboBox#rateSelector:hover { background: #e8eef6; }
QComboBox#rateSelector::drop-down {
    width: 24px;
    border: 0;
    background: transparent;
}
QPushButton#recordAction {
    min-width: 72px;
    min-height: 72px;
    max-width: 72px;
    max-height: 72px;
    border-radius: 36px;
    background: #ffffff;
    color: #2563eb;
    border: 2px solid #8fb2ee;
}
QPushButton#recordAction:hover {
    background: #eef4ff;
    border-color: #2563eb;
}
QPushButton#recordAction[recording="true"] {
    background: #d92d20;
    color: #ffffff;
    border: 5px solid #f6b8b2;
}
QPushButton#recordAction:disabled {
    background: #bdc4ce;
    color: #ffffff;
    border-color: #e2e5e9;
}
QPushButton#recordTitleAction {
    min-height: 30px;
    padding: 0;
    border-color: transparent;
    background: transparent;
    font-size: 14pt;
    font-weight: 600;
}
QPushButton#recordTitleAction:hover {
    color: #174ea6;
    background: #eef4ff;
}
QPushButton#recordTitleAction:disabled {
    color: #7c8796;
    background: transparent;
    border-color: transparent;
}
QPushButton#modeAction { background: #eef2f7; border-color: transparent; }
QPushButton#modeAction:checked {
    background: #2563eb;
    color: #ffffff;
    border-color: #2563eb;
    font-weight: 600;
}
QPushButton#disclosureAction {
    background: transparent;
    border-color: transparent;
    color: #345274;
    text-align: left;
    padding-left: 0;
}
QPushButton#disclosureAction:hover { color: #174ea6; background: transparent; }
QPushButton#inlineAction {
    min-height: 26px;
    max-height: 26px;
    padding: 0 4px;
    background: transparent;
    border-color: transparent;
    color: #1769e0;
}
QPushButton#inlineAction:hover { color: #0f5bc8; background: #eef4ff; }
QFrame#composerPanel {
    background: #ffffff;
    border-left: 1px solid #d8dee7;
}
QFrame#composerPanel[fullscreenCard="true"] {
    border: 1px solid #c7d0dc;
    border-radius: 12px;
}
QFrame#fullscreenComposerGap { background: #090b0f; border: 0; }
QFrame#playlistPanel {
    background: #ffffff;
    border: 1px solid #d8dee7;
    border-radius: 8px;
}
QFrame#playbackControls {
    background: #ffffff;
    border: 1px solid #d8dee7;
    border-radius: 10px;
}
QFrame#feedbackPanel {
    background: #eef4ff;
    border: 1px solid #c8daf7;
    border-radius: 7px;
}
QFrame#savedBanner {
    background: #edf8f1;
    border: 1px solid #b9dec5;
    border-radius: 8px;
}
QLabel#savedTitle { color: #176b3a; font-weight: 700; }
QFrame#audioPreviewPanel {
    background: #f4f7fb;
    border: 1px solid #d7dee8;
    border-radius: 8px;
}
QFrame#inputCheckPanel {
    background: #f4f7fb;
    border: 1px solid #d7dee8;
    border-radius: 8px;
}
QFrame#understandingCard {
    background: #f7f9fc;
    border: 1px solid #d7dee8;
    border-radius: 8px;
}
QProgressBar#inputLevel {
    min-height: 8px;
    max-height: 8px;
    border: 0;
    border-radius: 4px;
    background: #d7dee8;
    text-align: center;
}
QProgressBar#inputLevel::chunk {
    border-radius: 4px;
    background: #2563eb;
}
QFrame#emptyStatePanel {
    background: rgba(14, 17, 22, 210);
    border: 1px solid rgba(255, 255, 255, 45);
    border-radius: 12px;
}
QLabel#emptyStateTitle { color: #ffffff; font-size: 15pt; font-weight: 600; }
QLabel#emptyStateText { color: #cbd5e1; }
QLabel#recordTitle { font-size: 14pt; font-weight: 600; }
QLabel#sectionLabel { font-weight: 600; color: #27364b; }
QLabel#fullscreenHint {
    background: rgba(14, 17, 22, 220);
    color: #ffffff;
    border: 1px solid rgba(255, 255, 255, 55);
    border-radius: 17px;
    padding: 8px 16px;
    font-weight: 600;
}
QFrame#fullscreenControls {
    background: rgba(14, 17, 22, 218);
    border: 1px solid rgba(255, 255, 255, 48);
    border-radius: 12px;
}
QFrame#fullscreenControls QPushButton {
    min-height: 36px;
    background: transparent;
    color: #ffffff;
    border: 1px solid transparent;
}
QFrame#fullscreenControls QPushButton:hover {
    background: rgba(255, 255, 255, 28);
    border-color: rgba(255, 255, 255, 44);
}
QFrame#fullscreenControls QPushButton:disabled { color: #7d8794; }
QFrame#fullscreenControls QSlider::groove:horizontal {
    background: rgba(255, 255, 255, 80);
}
QFrame#fullscreenControls QSlider::sub-page:horizontal,
QFrame#fullscreenControls QSlider::handle:horizontal {
    background: #ffffff;
}
QListWidget {
    background: #ffffff;
    border: 1px solid #d8dee7;
    border-radius: 6px;
    outline: none;
}
QListWidget::item {
    min-height: 44px;
    padding: 7px 9px;
    border-radius: 5px;
}
QListWidget::item:hover { background: #eef3f9; }
QListWidget::item:selected {
    background: #dceaff;
    color: #123b73;
}
QLabel#composerTitle { font-size: 17pt; font-weight: 600; }
QLabel#playlistTitle { font-size: 15pt; font-weight: 600; }
QLabel#secondaryLabel { color: #5b6675; }
QTextEdit {
    background: #ffffff;
    border: 1px solid #c9d0da;
    border-radius: 7px;
    padding: 9px;
    selection-background-color: #1769e0;
}
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical {
    width: 16px;
    margin: 0;
    border: 0;
    border-radius: 8px;
    background: #edf1f6;
}
QScrollBar::handle:vertical {
    min-height: 48px;
    margin: 2px;
    border-radius: 6px;
    background: #9aa8ba;
}
QScrollBar::handle:vertical:hover { background: #68778a; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
QSlider::groove:horizontal { height: 6px; background: #cbd2dc; border-radius: 3px; }
QSlider::sub-page:horizontal { background: #2563eb; border-radius: 3px; }
QSlider::handle:horizontal {
    width: 18px;
    margin: -6px 0;
    border-radius: 9px;
    background: #2563eb;
}
"""

FULLSCREEN_CONTROLS_STYLE = """
QFrame#fullscreenControls {
    background: #090b0f;
    border: 1px solid #242a33;
    border-radius: 12px;
}
QFrame#fullscreenControls QPushButton {
    min-height: 36px;
    padding: 0 10px;
    background: #171b22;
    color: #ffffff;
    border: 1px solid #303742;
    border-radius: 7px;
}
QFrame#fullscreenControls QPushButton:hover {
    background: #252b35;
    border-color: #505968;
}
QFrame#fullscreenControls QPushButton:disabled { color: #707987; }
QFrame#fullscreenControls QLabel { color: #ffffff; }
QFrame#fullscreenControls QSlider::groove:horizontal {
    height: 6px;
    background: #404753;
    border-radius: 3px;
}
QFrame#fullscreenControls QSlider::sub-page:horizontal {
    background: #ffffff;
    border-radius: 3px;
}
QFrame#fullscreenControls QSlider::handle:horizontal {
    width: 16px;
    margin: -5px 0;
    background: #ffffff;
    border-radius: 8px;
}
"""


class _RateSelector(QComboBox):
    """Open the rate list after a complete click anywhere on the value."""

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._left_press_active = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and getattr(
            self, "_left_press_active", False
        ):
            self._left_press_active = False
            self.showPopup()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class ManualTrialWindow(QMainWindow):
    """Small trial shell; deliberately not a full player or course library."""

    def __init__(
        self,
        library: VideoLibraryService,
        playback: PlaybackService,
        backend: PySide6PlaybackBackend,
        capture: CaptureComposerService,
        recorder: PySide6AudioRecorder,
        audio_preview: PySide6AudioPreview,
        transcription: TranscriptionService | None = None,
        agent_analysis: AgentAnalysisService | None = None,
    ) -> None:
        super().__init__()
        self.library = library
        self.playback = playback
        self.backend = backend
        self.capture = capture
        self.recorder = recorder
        self.audio_preview = audio_preview
        self.transcription = transcription
        self.agent_analysis = agent_analysis
        self._duration_ms = 0
        self._seeking = False
        self._resume_pending = False
        self._window_state_before_fullscreen = Qt.WindowState.WindowNoState
        self._playlist_visible_before_fullscreen = False
        self._history_visible_before_fullscreen = False
        self._audio_draft_path: Path | None = None
        self._locked_frame_png: bytes | None = None
        self._decoded_frame_ready = False
        self._audio_ready = False
        self._recording_duration_ms = 0
        self._recording_peak_dbfs = -100.0
        self._recording_level_seen = False
        self._recording_level_samples = 0
        self._recording_audible_samples = 0
        self._discard_recording_when_stopped = False
        self._close_pending = False
        self._playback_closed = False
        self._fullscreen_controls_fading = False
        self._pointer_in_top_trigger = False
        self._pointer_in_bottom_trigger = False
        self._composer_saved_record_id: str | None = None
        self._saved_transcription_polling = False
        self._preview_path: Path | None = None
        self._preview_context: str | None = None
        self._preview_duration_ms = 0
        self._feed_audio_controls: dict[str, tuple[Path, QSlider, QLabel]] = {}
        self._history_records: dict[str, CaptureRecord] = {}
        self._history_transcription_attempts: tuple[TranscriptionAttempt, ...] = ()
        self._history_transcription_action: str | None = None
        self._transcription_action_errors: dict[str, str] = {}
        self._history_machine_transcript: str | None = None
        self._history_entry_mode = "follow_up"
        self._history_drafts = {}
        self._history_editor_id = None
        self._side_panel_wheel_targets: dict[QWidget, QScrollArea] = {}
        self._course_by_source_id: dict[str, str] = {}

        self.setWindowTitle("忆帧 RecallFrame")
        self.setWindowIcon(application_icon())
        self.setFont(QFont("Microsoft YaHei UI", 11))
        self.setStyleSheet(WINDOW_STYLE)
        self.resize(1120, 720)

        self.video = QVideoWidget()
        self.video.setMinimumSize(480, 270)
        self.video.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        self.video.setMouseTracking(True)
        self.video.installEventFilter(self)
        self.backend.set_video_output(self.video)
        self._build_video_overlays()

        self.register_button = QPushButton("导入视频")
        self.register_button.setToolTip("可按 Ctrl 或 Shift 多选视频，一次导入播放列表")
        self.register_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton)
        )
        self.registered = QListWidget()
        self.registered.setMinimumWidth(230)
        self.registered.setWordWrap(True)
        self.registered.setSpacing(3)
        self.registered.setAccessibleName("播放列表")
        self.registered.setToolTip(
            "选择视频后点击底部“播放”；选择本身不会自动播放。"
        )
        self.playlist_label = QLabel("播放列表")
        self.playlist_label.setObjectName("playlistTitle")
        self.playlist_label.setBuddy(self.registered)
        self.playlist_close_button = QPushButton("收起")
        self.playlist_close_button.setToolTip("收起播放列表")
        playlist_header = QHBoxLayout()
        playlist_header.setSpacing(6)
        playlist_header.addWidget(self.playlist_label)
        playlist_header.addStretch(1)
        playlist_header.addWidget(self.playlist_close_button)
        self.playlist_hint = QLabel("双击视频直接播放；也可单击选中后点击“播放”。")
        self.playlist_hint.setObjectName("secondaryLabel")
        self.playlist_hint.setWordWrap(True)
        self.previous_button = QPushButton("上一项")
        self.previous_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_MediaSkipBackward)
        )
        self.next_button = QPushButton("下一项")
        self.next_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_MediaSkipForward)
        )
        playlist_navigation = QHBoxLayout()
        playlist_navigation.setSpacing(6)
        playlist_navigation.addWidget(self.previous_button)
        playlist_navigation.addWidget(self.next_button)

        playlist_layout = QVBoxLayout()
        playlist_layout.setContentsMargins(12, 12, 12, 12)
        playlist_layout.setSpacing(8)
        playlist_layout.addLayout(playlist_header)
        playlist_layout.addWidget(self.playlist_hint)
        playlist_layout.addWidget(self.registered, 1)
        self.relink_button = QPushButton("定位原视频文件")
        self.relink_button.clicked.connect(self._relink_selected_video)
        playlist_layout.addWidget(self.relink_button)
        self.remove_video_button = QPushButton("移除选中视频")
        self.clear_playlist_button = QPushButton("清空播放列表")
        self.remove_video_button.clicked.connect(lambda: self._remove_playlist_entries(False))
        self.clear_playlist_button.clicked.connect(lambda: self._remove_playlist_entries(True))
        for button in (self.remove_video_button, self.clear_playlist_button):
            button.setToolTip("仅从播放列表移除，保留原始视频和想法；重新导入原文件可恢复。")
            playlist_layout.addWidget(button)
        playlist_layout.addLayout(playlist_navigation)
        self.playlist_panel = QFrame()
        self.playlist_panel.setObjectName("playlistPanel")
        self.playlist_panel.setMinimumWidth(250)
        self.playlist_panel.setMaximumWidth(300)
        self.playlist_panel.setLayout(playlist_layout)
        self.playlist_panel.hide()

        self.playlist_toggle_button = QPushButton("播放列表")
        self.playlist_toggle_button.setCheckable(True)
        self.playlist_toggle_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogListView)
        )
        self.playlist_toggle_button.setToolTip("打开或收起左侧播放列表")

        self.play_pause_button = QPushButton("播放")
        self.play_pause_button.setStyleSheet(PLAY_BUTTON_STYLE)
        self.play_pause_button.setToolTip("播放列表中选中的视频；已打开时继续播放")
        self._is_playing = False
        self.pause_button = QPushButton("暂停")
        self.pause_button.setStyleSheet(PAUSE_BUTTON_STYLE)
        self.pause_button.setToolTip("暂停当前正在播放的视频")
        self.pause_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPause))
        self.pause_button.setEnabled(False)
        self.play_pause_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay)
        )
        self.play_pause_button.setEnabled(False)
        self.rewind_button = QPushButton("−10 秒")
        self.rewind_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_MediaSeekBackward)
        )
        self.rewind_button.setEnabled(False)
        self.rewind_button.setToolTip("后退 10 秒（Alt+←）")
        self.forward_button = QPushButton("+10 秒")
        self.forward_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_MediaSeekForward)
        )
        self.forward_button.setEnabled(False)
        self.forward_button.setToolTip("前进 10 秒（Alt+→）")
        self.position = QSlider(Qt.Orientation.Horizontal)
        self.position.setRange(0, 0)
        self.position.setEnabled(False)
        self.time_label = QLabel("00:00 / 00:00")

        timeline_row = QHBoxLayout()
        timeline_row.addWidget(self.position, 1)
        timeline_row.addWidget(self.time_label)

        self.lock_point_button = QPushButton("记录想法")
        self.lock_point_button.setObjectName("primaryAction")
        self.lock_point_button.setIcon(_microphone_icon("#ffffff"))
        self.lock_point_button.setIconSize(QSize(20, 20))
        self.lock_point_button.setToolTip("暂停视频、锁定当前时间点并打开记录面板")
        self.lock_point_button.setEnabled(False)
        self.screenshot_button = QPushButton("保存当前截图")
        self.screenshot_button.setEnabled(False)
        self.screenshot_button.setToolTip("保存当前画面和时间点，可连续截图，稍后逐张补充说明")

        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(70)
        self.volume.setMaximumWidth(118)
        self.rate = _RateSelector()
        for value in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            self.rate.addItem(f"{value:g}×", value)
        self.rate.setCurrentIndex(2)
        self.rate.setObjectName("rateSelector")
        self.rate.setEditable(False)
        self.rate.setFixedWidth(78)
        self.rate.setAccessibleName("播放倍速")
        self.rate.setToolTip("点击当前倍速选择播放速度")
        self.rate_label = QLabel("倍速")
        self.rate_label.setObjectName("rateControlLabel")
        self.rate_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.rate_label.setFixedWidth(62)
        self.rate_label.setBuddy(self.rate)
        rate_control_layout = QHBoxLayout()
        rate_control_layout.setContentsMargins(1, 1, 1, 1)
        rate_control_layout.setSpacing(0)
        rate_control_layout.addWidget(self.rate_label)
        rate_control_layout.addWidget(self.rate)
        self.rate_control = QFrame()
        self.rate_control.setObjectName("rateControl")
        self.rate_control.setLayout(rate_control_layout)
        self.rate_control.setFixedWidth(142)
        self.rate_control.setAccessibleName("倍速，当前 1 倍")
        self.fullscreen_button = QPushButton("进入全屏")
        self.fullscreen_button.setToolTip("全屏后可按 Esc 退出")
        self.exit_fullscreen_shortcut = QShortcut(
            QKeySequence(Qt.Key.Key_Escape), self
        )
        self.rewind_shortcut = QShortcut(QKeySequence("Alt+Left"), self)
        self.forward_shortcut = QShortcut(QKeySequence("Alt+Right"), self)
        self.exit_fullscreen_shortcut.setContext(
            Qt.ShortcutContext.ApplicationShortcut
        )
        self.rewind_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self.forward_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self.rewind_shortcut.setAutoRepeat(False)
        self.forward_shortcut.setAutoRepeat(False)

        transport_row = QHBoxLayout()
        transport_row.setSpacing(8)
        transport_row.addWidget(self.play_pause_button)
        transport_row.addWidget(self.pause_button)
        self.rewind_button.setParent(self)
        self.rewind_button.hide()
        self.forward_button.setParent(self)
        self.forward_button.hide()
        transport_row.addWidget(self.lock_point_button)
        transport_row.addWidget(self.screenshot_button)
        self.history_button = QPushButton("想法和截图")
        self.history_button.setCheckable(True)
        self.history_button.setToolTip("打开或收起想法和截图")
        self.history_button.setEnabled(False)
        transport_row.addWidget(self.history_button)
        self.transport_buttons = (
            self.play_pause_button,
            self.pause_button,
            self.lock_point_button,
            self.screenshot_button,
            self.history_button,
        )
        transport_row.addStretch(1)

        control_row = QHBoxLayout()
        control_row.setSpacing(8)
        control_row.addWidget(self.register_button)
        control_row.addWidget(self.playlist_toggle_button)
        self.library_control_widgets = (
            self.register_button,
            self.playlist_toggle_button,
            self.history_button,
        )
        control_row.addStretch(1)
        volume_label = QLabel("音量")
        volume_label.setPixmap(
            self.style()
            .standardIcon(QStyle.StandardPixmap.SP_MediaVolume)
            .pixmap(QSize(20, 20))
        )
        volume_label.setToolTip("音量")
        control_row.addWidget(volume_label)
        control_row.addWidget(self.volume)
        control_row.addWidget(self.rate_control)
        control_row.addWidget(self.fullscreen_button)
        self.control_layout = control_row

        controls_layout = QVBoxLayout()
        controls_layout.setContentsMargins(10, 10, 10, 10)
        controls_layout.setSpacing(8)
        controls_layout.addLayout(timeline_row)
        controls_layout.addLayout(transport_row)
        controls_layout.addLayout(control_row)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.error_label = QLabel("")
        self.error_label.setStyleSheet("color: #b42318; font-weight: 600;")
        self.error_label.setWordWrap(True)
        feedback_layout = QVBoxLayout()
        feedback_layout.setContentsMargins(9, 7, 9, 7)
        feedback_layout.setSpacing(3)
        feedback_layout.addWidget(self.status_label)
        feedback_layout.addWidget(self.error_label)
        self.feedback_panel = QFrame()
        self.feedback_panel.setObjectName("feedbackPanel")
        self.feedback_panel.setLayout(feedback_layout)
        self.feedback_panel.hide()
        controls_layout.addWidget(self.feedback_panel)
        self.controls_panel = QFrame()
        self.controls_panel.setObjectName("playbackControls")
        self.controls_panel.setLayout(controls_layout)

        player_layout = QVBoxLayout()
        player_layout.setContentsMargins(0, 0, 0, 0)
        player_layout.setSpacing(8)
        player_layout.addWidget(self.video, 1)
        player_layout.addWidget(self.controls_panel)
        player_widget = QWidget()
        player_widget.setLayout(player_layout)

        self._build_composer_panel()
        self._build_history_panel()
        self.content_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(0)
        self.content_layout.addWidget(player_widget, 1)
        self.content_widget = QWidget()
        self.content_widget.setLayout(self.content_layout)

        self.fullscreen_composer_gap = QFrame()
        self.fullscreen_composer_gap.setObjectName("fullscreenComposerGap")
        self.fullscreen_composer_gap.setFixedWidth(10)
        self.fullscreen_composer_gap.hide()

        body_layout = QHBoxLayout()
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(10)
        body_layout.addWidget(self.playlist_panel)
        body_layout.addWidget(self.content_widget, 1)
        body_layout.addWidget(self.fullscreen_composer_gap)
        body_layout.addWidget(self.composer_panel)
        body_layout.addWidget(self.history_panel)
        self.body_layout = body_layout

        layout = QVBoxLayout()
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addLayout(body_layout, 1)
        self.root_layout = layout
        container = QWidget()
        container.setObjectName("rootWidget")
        container.setLayout(layout)
        self.setCentralWidget(container)

        self.register_button.clicked.connect(self._register_video)
        self.registered.currentRowChanged.connect(self._update_queue_navigation)
        self.previous_button.clicked.connect(self._open_previous)
        self.next_button.clicked.connect(self._open_next)
        self.playlist_toggle_button.toggled.connect(self._toggle_playlist)
        self.playlist_close_button.clicked.connect(
            lambda: self.playlist_toggle_button.setChecked(False)
        )
        self.play_pause_button.clicked.connect(self._play_selected_video)
        self.pause_button.clicked.connect(self._pause_playback)
        self.registered.itemDoubleClicked.connect(lambda item: self._play_playlist_item(item))
        self.rewind_button.clicked.connect(lambda: self._seek_relative(-10_000))
        self.forward_button.clicked.connect(lambda: self._seek_relative(10_000))
        self.lock_point_button.clicked.connect(self._lock_current_point)
        self.screenshot_button.clicked.connect(self._save_current_screenshot)
        self.history_button.toggled.connect(self._toggle_history)
        self.cancel_lock_button.clicked.connect(self._cancel_or_close_composer)
        self.position.sliderPressed.connect(self._begin_seek)
        self.position.sliderReleased.connect(self._finish_seek)
        self.fullscreen_position.sliderPressed.connect(self._begin_seek)
        self.fullscreen_position.sliderReleased.connect(
            self._finish_fullscreen_seek
        )
        self.volume.valueChanged.connect(
            lambda value: self.playback.set_volume(value / 100.0)
        )
        self.rate.currentIndexChanged.connect(self._set_rate)
        self.fullscreen_button.clicked.connect(self._toggle_fullscreen)
        self.exit_fullscreen_shortcut.activated.connect(
            self._leave_fullscreen_if_active
        )
        self.rewind_shortcut.activated.connect(lambda: self._seek_relative(-10_000))
        self.forward_shortcut.activated.connect(lambda: self._seek_relative(10_000))

        self.backend.position_changed.connect(self._position_changed)
        self.backend.duration_changed.connect(self._duration_changed)
        self.backend.playback_state_changed.connect(self._playback_state_changed)
        self.backend.media_status_changed.connect(self._media_status_changed)
        self.backend.error_occurred.connect(self._show_media_error)
        self.backend.frame_ready_changed.connect(self._frame_ready_changed)
        self.recorder.state_changed.connect(self._recording_state_changed)
        self.recorder.duration_changed.connect(self._recording_duration_changed)
        self.recorder.level_changed.connect(self._recording_level_changed)
        self.recorder.input_devices_changed.connect(self._refresh_microphone_choices)
        self.recorder.error_occurred.connect(self._recording_error)
        self.microphone_combo.currentIndexChanged.connect(
            self._select_microphone_input
        )
        self.audio_preview.position_changed.connect(self._preview_position_changed)
        self.audio_preview.duration_changed.connect(self._preview_duration_changed)
        self.audio_preview.state_changed.connect(self._preview_state_changed)
        self.audio_preview.error_occurred.connect(self._preview_error)
        self.fullscreen_play_pause_button.clicked.connect(self._play_selected_video)
        self.fullscreen_pause_button.clicked.connect(self._pause_playback)
        self.fullscreen_rewind_button.clicked.connect(
            lambda: self._seek_relative(-10_000)
        )
        self.fullscreen_forward_button.clicked.connect(
            lambda: self._seek_relative(10_000)
        )
        self.fullscreen_lock_point_button.clicked.connect(self._lock_current_point)
        self.fullscreen_screenshot_button.clicked.connect(self._save_current_screenshot)
        self.fullscreen_exit_button.clicked.connect(self._leave_fullscreen_if_active)
        self.fullscreen_volume.valueChanged.connect(self.volume.setValue)
        self.volume.valueChanged.connect(self.fullscreen_volume.setValue)

        self.playback.set_volume(0.7)
        self._refresh_microphone_choices()
        self.playback.set_rate(1.0)
        self._refresh_registered()
        self._sync_transport_button_sizes()
        self._frame_ready_changed(self.backend.has_decoded_frame())
        self.transcription_poll_timer = QTimer(self)
        self.transcription_poll_timer.setInterval(100)
        self.transcription_poll_timer.timeout.connect(self._poll_transcription)
        self.transcription_poll_timer.start()

    def _build_video_overlays(self) -> None:
        self.empty_state_panel = QFrame(self.video)
        self.empty_state_panel.setObjectName("emptyStatePanel")
        self.empty_state_panel.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )
        empty_title = QLabel("打开一个视频，开始学习")
        empty_title.setObjectName("emptyStateTitle")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        empty_text = QLabel("从播放列表选择已有视频，或使用下方的“导入视频”。")
        empty_text.setObjectName("emptyStateText")
        empty_text.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        empty_text.setWordWrap(True)
        empty_layout = QVBoxLayout()
        empty_layout.setContentsMargins(24, 18, 24, 18)
        empty_layout.setSpacing(6)
        empty_layout.addWidget(empty_title)
        empty_layout.addWidget(empty_text)
        self.empty_state_panel.setLayout(empty_layout)

        hint_flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.fullscreen_hint = QLabel("按 Esc 退出全屏", self, hint_flags)
        self.fullscreen_hint.setObjectName("fullscreenHint")
        self.fullscreen_hint.setStyleSheet(
            "background: #090b0f; color: #ffffff; border: 1px solid #303742; "
            "border-radius: 17px; padding: 8px 16px; font-weight: 600;"
        )
        self.fullscreen_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.fullscreen_hint.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.fullscreen_hint.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.fullscreen_hint.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )
        self.fullscreen_hint.hide()

        controls_flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.fullscreen_controls = QFrame(self, controls_flags)
        self.fullscreen_controls.setObjectName("fullscreenControls")
        self.fullscreen_controls.setStyleSheet(FULLSCREEN_CONTROLS_STYLE)
        self.fullscreen_controls.setAttribute(
            Qt.WidgetAttribute.WA_ShowWithoutActivating
        )
        self.fullscreen_controls.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground
        )
        self.fullscreen_play_pause_button = QPushButton("播放")
        self.fullscreen_play_pause_button.setStyleSheet(PLAY_BUTTON_STYLE)
        self.fullscreen_play_pause_button.setAccessibleName("播放选中的视频")
        self.fullscreen_pause_button = QPushButton("暂停")
        self.fullscreen_pause_button.setStyleSheet(PAUSE_BUTTON_STYLE)
        self.fullscreen_pause_button.setEnabled(False)
        self.fullscreen_rewind_button = QPushButton("后退 10 秒")
        self.fullscreen_forward_button = QPushButton("前进 10 秒")
        self.fullscreen_rewind_button.setEnabled(False)
        self.fullscreen_forward_button.setEnabled(False)
        self.fullscreen_lock_point_button = QPushButton("记录想法")
        self.fullscreen_lock_point_button.setIcon(_microphone_icon("#ffffff"))
        self.fullscreen_lock_point_button.setEnabled(False)
        self.fullscreen_screenshot_button = QPushButton("保存当前截图")
        self.fullscreen_screenshot_button.setEnabled(False)
        self.fullscreen_exit_button = QPushButton("退出全屏")
        self.fullscreen_volume = QSlider(Qt.Orientation.Horizontal)
        self.fullscreen_volume.setRange(0, 100)
        self.fullscreen_volume.setValue(70)
        self.fullscreen_volume.setFixedWidth(120)
        fullscreen_volume_label = QLabel("音量")
        self.fullscreen_position = QSlider(Qt.Orientation.Horizontal)
        self.fullscreen_position.setRange(0, 0)
        self.fullscreen_position.setEnabled(False)
        self.fullscreen_time_label = QLabel("00:00 / 00:00")
        fullscreen_timeline = QHBoxLayout()
        fullscreen_timeline.setSpacing(10)
        fullscreen_timeline.addWidget(self.fullscreen_position, 1)
        fullscreen_timeline.addWidget(self.fullscreen_time_label)
        fullscreen_buttons = QHBoxLayout()
        fullscreen_buttons.setSpacing(6)
        fullscreen_buttons.addWidget(self.fullscreen_play_pause_button)
        fullscreen_buttons.addWidget(self.fullscreen_pause_button)
        self.fullscreen_rewind_button.setParent(self)
        self.fullscreen_rewind_button.hide()
        self.fullscreen_forward_button.setParent(self)
        self.fullscreen_forward_button.hide()
        fullscreen_buttons.addWidget(self.fullscreen_lock_point_button)
        fullscreen_buttons.addWidget(self.fullscreen_screenshot_button)
        fullscreen_buttons.addSpacing(8)
        fullscreen_buttons.addWidget(fullscreen_volume_label)
        fullscreen_buttons.addWidget(self.fullscreen_volume)
        fullscreen_buttons.addStretch(1)
        fullscreen_buttons.addWidget(self.fullscreen_exit_button)
        fullscreen_layout = QVBoxLayout()
        fullscreen_layout.setContentsMargins(12, 10, 12, 10)
        fullscreen_layout.setSpacing(8)
        fullscreen_layout.addLayout(fullscreen_timeline)
        fullscreen_layout.addLayout(fullscreen_buttons)
        self.fullscreen_controls.setLayout(fullscreen_layout)
        self.fullscreen_controls.setMaximumHeight(0)
        self.fullscreen_controls.hide()

        self.fullscreen_controls_animation = QPropertyAnimation(
            self.fullscreen_controls, b"maximumHeight", self
        )
        self.fullscreen_controls_animation.setDuration(220)
        self.fullscreen_controls_animation.setEasingCurve(
            QEasingCurve.Type.OutQuart
        )
        self.fullscreen_controls_animation.finished.connect(
            self._fullscreen_controls_animation_finished
        )
        self.fullscreen_controls_animation.valueChanged.connect(
            lambda _value: self._position_fullscreen_controls()
        )

        self.fullscreen_hint_timer = QTimer(self)
        self.fullscreen_hint_timer.setSingleShot(True)
        self.fullscreen_hint_timer.setInterval(3_000)
        self.fullscreen_hint_timer.timeout.connect(self.fullscreen_hint.hide)
        self.fullscreen_controls_hide_timer = QTimer(self)
        self.fullscreen_controls_hide_timer.setSingleShot(True)
        self.fullscreen_controls_hide_timer.setInterval(900)
        self.fullscreen_controls_hide_timer.timeout.connect(
            self._fade_out_fullscreen_controls
        )
        self.fullscreen_pointer_timer = QTimer(self)
        self.fullscreen_pointer_timer.setInterval(
            FULLSCREEN_POINTER_POLL_INTERVAL_MS
        )
        self.fullscreen_pointer_timer.timeout.connect(
            self._poll_fullscreen_pointer
        )
        app = QApplication.instance()
        if app is not None:
            app.applicationStateChanged.connect(self._application_state_changed)

        pointer_widgets = [self.fullscreen_controls]
        pointer_widgets.extend(self.fullscreen_controls.findChildren(QWidget))
        self._fullscreen_pointer_widgets = set(pointer_widgets)
        for widget in pointer_widgets:
            widget.setMouseTracking(True)
            widget.installEventFilter(self)

    def _build_composer_panel(self) -> None:
        self.composer_panel = QFrame()
        self.composer_panel.setObjectName("composerPanel")
        self.composer_panel.setMinimumWidth(310)
        self.composer_panel.setMaximumWidth(360)

        self.composer_title = QLabel("记录想法")
        self.composer_title.setObjectName("composerTitle")
        self.cancel_lock_button = QPushButton("取消")
        self.cancel_lock_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_DialogCancelButton)
        )
        self.cancel_lock_button.setEnabled(False)
        header = QHBoxLayout()
        header.addWidget(self.composer_title)
        header.addStretch(1)
        header.addWidget(self.cancel_lock_button)

        self.locked_point_label = QLabel("未锁定时间点。")
        self.locked_point_label.setObjectName("secondaryLabel")

        saved_banner_layout = QVBoxLayout()
        saved_banner_layout.setContentsMargins(11, 9, 11, 9)
        saved_banner_layout.setSpacing(2)
        self.saved_title_label = QLabel("记录已保存")
        self.saved_title_label.setObjectName("savedTitle")
        self.saved_detail_label = QLabel("")
        self.saved_detail_label.setObjectName("secondaryLabel")
        self.saved_detail_label.setWordWrap(True)
        self.saved_transcription_button = QPushButton("转写中 · 查看进度")
        self.saved_transcription_button.setObjectName("savedTranscriptionAction")
        self.saved_transcription_button.setToolTip(
            "打开已保存想法，查看转写状态、取消或重试"
        )
        self.saved_transcription_button.hide()
        saved_banner_layout.addWidget(self.saved_title_label)
        saved_banner_layout.addWidget(self.saved_detail_label)
        saved_banner_layout.addWidget(self.saved_transcription_button)
        self.saved_banner = QFrame()
        self.saved_banner.setObjectName("savedBanner")
        self.saved_banner.setLayout(saved_banner_layout)
        self.saved_banner.hide()
        self.saved_frame_label = QLabel()
        self.saved_frame_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.saved_frame_label.setMinimumHeight(120)
        self.saved_frame_label.setMaximumHeight(170)
        self.saved_frame_label.setStyleSheet(
            "background: #111827; border: 1px solid #d7dee8; border-radius: 8px;"
        )
        self.saved_frame_label.setAccessibleName("锁定时间点的视频帧")
        self.saved_frame_label.hide()

        self.voice_mode_button = QPushButton("语音")
        self.voice_mode_button.setObjectName("modeAction")
        self.voice_mode_button.setCheckable(True)
        self.voice_mode_button.setIcon(_microphone_icon("#17202a"))
        self.voice_mode_button.setIconSize(QSize(18, 18))
        self.text_mode_button = QPushButton("文字")
        self.text_mode_button.setObjectName("modeAction")
        self.text_mode_button.setCheckable(True)
        self.text_mode_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_group.addButton(self.voice_mode_button)
        self.mode_group.addButton(self.text_mode_button)
        mode_row = QHBoxLayout()
        mode_row.setSpacing(4)
        mode_row.addWidget(self.voice_mode_button, 1)
        mode_row.addWidget(self.text_mode_button, 1)

        self.microphone_combo = QComboBox()
        self.microphone_combo.setAccessibleName("录音麦克风")
        self.microphone_combo.setToolTip("选择本次录音使用的麦克风")
        self.microphone_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.microphone_combo.setMinimumContentsLength(12)
        self.microphone_combo.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        microphone_label = QLabel("麦克风")
        microphone_label.setBuddy(self.microphone_combo)
        self.input_level = QProgressBar()
        self.input_level.setObjectName("inputLevel")
        self.input_level.setRange(0, 100)
        self.input_level.setValue(0)
        self.input_level.setTextVisible(False)
        self.input_level.setAccessibleName("麦克风输入电平")
        self.input_level_status = QLabel("点击录音后可检查声音强弱")
        self.input_level_status.setObjectName("secondaryLabel")
        self.input_level_status.setWordWrap(True)
        input_check_layout = QVBoxLayout()
        input_check_layout.setContentsMargins(10, 9, 10, 9)
        input_check_layout.setSpacing(7)
        input_check_layout.addWidget(microphone_label)
        input_check_layout.addWidget(self.microphone_combo)
        input_check_layout.addWidget(self.input_level)
        input_check_layout.addWidget(self.input_level_status)
        self.input_check_panel = QFrame()
        self.input_check_panel.setObjectName("inputCheckPanel")
        self.input_check_panel.setLayout(input_check_layout)

        self.record_button = QPushButton()
        self.record_button.setObjectName("recordAction")
        self.record_button.setProperty("recording", False)
        self.record_button.setIcon(_microphone_icon("#2563eb"))
        self.record_button.setIconSize(QSize(34, 34))
        self.record_button.setEnabled(False)
        self.record_title = QPushButton("开始录音")
        self.record_title.setObjectName("recordTitleAction")
        self.record_title.setToolTip("开始录音")
        self.record_title.setEnabled(False)
        self.record_note = QLabel("原始 WAV 只保存在本机")
        self.record_note.setObjectName("secondaryLabel")
        self.record_note.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.record_note.setWordWrap(True)
        supplement_label = QLabel("补充文字（可选）")
        self.supplement_text = QTextEdit()
        self.supplement_text.setPlaceholderText("在此输入你想补充的想法……")
        self.supplement_text.setMinimumHeight(96)
        supplement_layout = QVBoxLayout()
        supplement_layout.setContentsMargins(0, 0, 0, 0)
        supplement_layout.setSpacing(6)
        supplement_layout.addWidget(supplement_label)
        supplement_layout.addWidget(self.supplement_text)
        self.supplement_panel = QWidget()
        self.supplement_panel.setLayout(supplement_layout)

        self.audio_preview_panel = QFrame()
        self.audio_preview_panel.setObjectName("audioPreviewPanel")
        self.audio_play_pause_button = QPushButton("播放录音")
        self.audio_stop_button = QPushButton("停止")
        self.audio_preview_position = QSlider(Qt.Orientation.Horizontal)
        self.audio_preview_position.setRange(0, 0)
        self.audio_preview_time = QLabel("00:00 / 00:00")
        audio_button_row = QHBoxLayout()
        audio_button_row.setSpacing(6)
        audio_button_row.addWidget(self.audio_play_pause_button)
        audio_button_row.addWidget(self.audio_stop_button)
        audio_preview_layout = QVBoxLayout()
        audio_preview_layout.setContentsMargins(9, 8, 9, 8)
        audio_preview_layout.setSpacing(6)
        audio_preview_layout.addLayout(audio_button_row)
        audio_preview_layout.addWidget(self.audio_preview_position)
        audio_preview_layout.addWidget(self.audio_preview_time)
        self.audio_preview_panel.setLayout(audio_preview_layout)
        self.audio_preview_panel.hide()
        voice_layout = QVBoxLayout()
        voice_layout.setContentsMargins(0, 10, 0, 0)
        voice_layout.addWidget(self.input_check_panel)
        voice_layout.addSpacing(8)
        voice_layout.addWidget(self.record_button, 0, Qt.AlignmentFlag.AlignHCenter)
        voice_layout.addWidget(self.record_title)
        voice_layout.addWidget(self.record_note)
        voice_layout.addSpacing(10)
        voice_layout.addWidget(self.audio_preview_panel)
        voice_layout.addWidget(self.supplement_panel)
        voice_layout.addStretch(1)
        voice_page = QWidget()
        voice_page.setLayout(voice_layout)

        primary_label = QLabel("我的理解")
        self.primary_text = QTextEdit()
        self.primary_text.setPlaceholderText("用自己的话总结刚刚学到的概念……")
        self.primary_text.setMinimumHeight(190)
        text_note = QLabel("这段文字将作为本次记录的主要原始输入。")
        text_note.setObjectName("secondaryLabel")
        text_note.setWordWrap(True)
        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 10, 0, 0)
        text_layout.addWidget(primary_label)
        text_layout.addWidget(self.primary_text, 1)
        text_layout.addWidget(text_note)
        text_page = QWidget()
        text_page.setLayout(text_layout)

        self.composer_stack = QStackedWidget()
        self.composer_stack.addWidget(voice_page)
        self.composer_stack.addWidget(text_page)

        self.save_record_button = QPushButton("保存记录")
        self.save_record_button.setObjectName("primaryAction")
        self.save_record_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton)
        )
        self.save_record_button.setEnabled(False)
        self.composer_status_label = QLabel("录音或输入文字后即可保存。")
        self.composer_status_label.setObjectName("secondaryLabel")
        self.composer_status_label.setWordWrap(True)

        follow_up_layout = QVBoxLayout()
        follow_up_layout.setContentsMargins(0, 0, 0, 0)
        follow_up_layout.setSpacing(6)
        follow_up_label = QLabel("继续补充")
        self.follow_up_text = QTextEdit()
        self.follow_up_text.setPlaceholderText("记录保存后有了新的想法？写在这里……")
        self.follow_up_text.setMinimumHeight(86)
        self.save_follow_up_button = QPushButton("保存补充")
        self.save_follow_up_button.setEnabled(False)
        follow_up_layout.addWidget(follow_up_label)
        follow_up_layout.addWidget(self.follow_up_text)
        follow_up_layout.addWidget(self.save_follow_up_button)
        self.follow_up_panel = QWidget()
        self.follow_up_panel.setLayout(follow_up_layout)
        self.follow_up_panel.hide()

        composer_body_layout = QVBoxLayout()
        composer_body_layout.setContentsMargins(0, 0, 0, 0)
        composer_body_layout.setSpacing(10)
        composer_body_layout.addWidget(self.locked_point_label)
        composer_body_layout.addWidget(self.saved_banner)
        composer_body_layout.addWidget(self.saved_frame_label)
        composer_body_layout.addLayout(mode_row)
        composer_body_layout.addWidget(self.composer_stack)
        composer_body_layout.addWidget(self.save_record_button)
        composer_body_layout.addWidget(self.composer_status_label)
        composer_body_layout.addWidget(self.follow_up_panel)
        self.thought_feed = QWidget()
        self.thought_feed_layout = QVBoxLayout(self.thought_feed)
        self.thought_feed_layout.setContentsMargins(0, 0, 0, 0)
        self._feed_cards = {}
        self._feed_course_id = None
        self._feed_polled_at = 0.0
        self.feed_empty_label = QLabel("还没有想法。播放课程时点击“记录想法”即可开始。")
        self.feed_empty_label.setWordWrap(True)
        self.thought_feed_layout.addWidget(self.feed_empty_label)
        self.screenshot_groups = ScreenshotGroups(self)
        composer_body_layout.addWidget(self.thought_feed)
        composer_body_layout.addStretch(1)
        composer_body = QWidget()
        composer_body.setLayout(composer_body_layout)
        self.composer_scroll = QScrollArea()
        self.composer_scroll.setWidgetResizable(True)
        self.composer_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.composer_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.composer_scroll.setWidget(composer_body)
        self._register_side_panel_wheel_targets(
            self.composer_scroll,
            self.microphone_combo,
            self.audio_preview_position,
            self.supplement_text,
            self.primary_text,
            self.follow_up_text,
        )

        panel_layout = QVBoxLayout()
        panel_layout.setContentsMargins(18, 16, 18, 16)
        panel_layout.setSpacing(10)
        panel_layout.addLayout(header)
        panel_layout.addWidget(self.screenshot_groups.toolbar)
        panel_layout.addWidget(self.composer_scroll, 1)
        self.composer_panel.setLayout(panel_layout)

        self.voice_mode_button.clicked.connect(
            lambda: self._select_capture_mode("voice")
        )
        self.text_mode_button.clicked.connect(
            lambda: self._select_capture_mode("text")
        )
        self.record_button.clicked.connect(self._toggle_recording)
        self.record_title.clicked.connect(self._toggle_recording)
        self.audio_play_pause_button.clicked.connect(self._toggle_audio_preview)
        self.audio_stop_button.clicked.connect(self._stop_audio_preview)
        self.audio_preview_position.sliderMoved.connect(self.audio_preview.seek)
        self.save_record_button.clicked.connect(self._save_capture)
        self.saved_transcription_button.clicked.connect(
            self._open_saved_transcription
        )
        self.follow_up_text.textChanged.connect(
            lambda: self.save_follow_up_button.setEnabled(
                bool(self.follow_up_text.toPlainText().strip())
                and self._composer_saved_record_id is not None
            )
        )
        self.save_follow_up_button.clicked.connect(self._save_composer_follow_up)
        self.supplement_text.textChanged.connect(self._update_composer_actions)
        self.primary_text.textChanged.connect(self._update_composer_actions)
        self._select_capture_mode(self.capture.default_mode(), persist=False)
        self.composer_panel.hide()

    def _build_history_panel(self) -> None:
        self.history_panel = QFrame()
        self.history_panel.setObjectName("composerPanel")
        self.history_panel.setMinimumWidth(330)
        self.history_panel.setMaximumWidth(380)

        self.history_title = QLabel("已保存的想法")
        self.history_title.setObjectName("composerTitle")
        self.history_close_button = QPushButton("关闭")
        history_header = QHBoxLayout()
        history_header.addWidget(self.history_title)
        history_header.addStretch(1)
        history_header.addWidget(self.history_close_button)

        history_hint = QLabel("按保存时间排列；选择一条查看详情或继续补充。")
        history_hint.setObjectName("secondaryLabel")
        history_hint.setWordWrap(True)
        self.history_list = QListWidget()
        self.history_list.setObjectName("historyList")
        self.history_list.setAccessibleName("已保存的想法")
        self.history_list.setUniformItemSizes(True)
        self._resize_history_list_for_five_items()

        self.history_detail_point = QLabel("请选择一条记录。")
        self.history_detail_point.setObjectName("recordTitle")
        self.history_detail_point.setWordWrap(True)
        self.history_frame_section_label = QLabel("视频截图")
        self.history_frame_section_label.setObjectName("sectionLabel")
        self.history_frame_label = QLabel()
        self.history_frame_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.history_frame_label.setMinimumHeight(86)
        self.history_frame_label.setMaximumHeight(96)
        self.history_frame_label.setStyleSheet(
            "background: #111827; border: 1px solid #d7dee8; border-radius: 8px;"
        )
        self.history_frame_label.setAccessibleName("已保存想法的视频帧")
        self.history_frame_section_label.hide()
        self.history_frame_label.hide()

        self.history_audio_section_label = QLabel("我的想法音频")
        self.history_audio_section_label.setObjectName("sectionLabel")
        self.history_audio_panel = QFrame()
        self.history_audio_panel.setObjectName("audioPreviewPanel")
        self.history_audio_play_pause_button = QPushButton("播放录音")
        self.history_audio_stop_button = QPushButton("停止")
        self.history_audio_position = QSlider(Qt.Orientation.Horizontal)
        self.history_audio_position.setRange(0, 0)
        self.history_audio_time = QLabel("00:00 / 00:00")
        history_audio_buttons = QHBoxLayout()
        history_audio_buttons.setSpacing(6)
        history_audio_buttons.addWidget(self.history_audio_play_pause_button)
        history_audio_buttons.addWidget(self.history_audio_stop_button)
        history_audio_progress = QHBoxLayout()
        history_audio_progress.setSpacing(6)
        history_audio_progress.addWidget(self.history_audio_position, 1)
        history_audio_progress.addWidget(self.history_audio_time)
        history_audio_layout = QVBoxLayout()
        history_audio_layout.setContentsMargins(7, 6, 7, 6)
        history_audio_layout.setSpacing(4)
        history_audio_layout.addLayout(history_audio_buttons)
        history_audio_layout.addLayout(history_audio_progress)
        self.history_audio_panel.setLayout(history_audio_layout)
        self.history_audio_panel.setMinimumHeight(86)
        self.history_audio_panel.setMaximumHeight(96)
        self.history_audio_section_label.hide()
        self.history_audio_panel.hide()

        history_media_labels = QHBoxLayout()
        history_media_labels.setSpacing(8)
        history_media_labels.addWidget(self.history_frame_section_label, 1)
        history_media_labels.addWidget(self.history_audio_section_label, 1)
        history_media_row = QHBoxLayout()
        history_media_row.setSpacing(8)
        history_media_row.addWidget(self.history_frame_label, 1)
        history_media_row.addWidget(self.history_audio_panel, 1)

        self.history_record_text_label = QLabel("音频转录的文字记录")
        self.history_record_text_label.setObjectName("sectionLabel")
        self.history_record_text_label.setWordWrap(True)
        self.history_revision_button = QPushButton("修正转录")
        self.history_revision_button.setObjectName("inlineAction")
        self.history_revision_button.setToolTip(
            "使用下方同一个输入框修正转录；保存会追加新版本"
        )
        self.history_revision_button.hide()
        history_record_text_header = QVBoxLayout()
        history_record_text_header.setSpacing(6)
        history_record_text_header.addWidget(self.history_record_text_label)
        history_record_text_header.addWidget(self.history_revision_button)

        self.history_record_text = QTextEdit()
        self.history_record_text.setReadOnly(True)
        self.history_record_text.setMinimumHeight(78)
        self.history_record_text.setMaximumHeight(96)
        self.history_record_text.setPlaceholderText("还没有转成文字。")
        self.history_record_text.setAccessibleName("想法的文字记录")
        # Compatibility aliases keep the rest of the window and older tests on
        # one visible read-only text surface instead of creating duplicate boxes.
        self.history_original_text = self.history_record_text
        self.history_transcript_text = self.history_record_text

        self.history_transcript_note = QLabel("")
        self.history_transcript_note.setObjectName("secondaryLabel")
        self.history_transcript_note.setWordWrap(True)
        self.history_transcription_action_button = QPushButton("转成文字")
        self.history_transcription_action_button.setMinimumHeight(40)
        self.history_transcription_action_button.setToolTip("将这条已保存的录音转成文字")
        history_record_text_header.addWidget(
            self.history_transcription_action_button
        )
        transcription_layout = QHBoxLayout()
        transcription_layout.setContentsMargins(0, 0, 0, 0)
        transcription_layout.setSpacing(6)
        transcription_layout.addWidget(self.history_transcript_note, 1)
        self.history_transcription_panel = QFrame()
        self.history_transcription_panel.setLayout(transcription_layout)
        self.history_transcription_panel.hide()

        self.history_understanding_toggle = QPushButton("理解卡片 · 0")
        self.history_understanding_toggle.setObjectName("disclosureAction")
        self.history_understanding_toggle.setCheckable(True)
        self.history_understanding_toggle.setToolTip(
            "展开或收起追加式理解卡片"
        )
        understanding_hint = QLabel(
            "三部分合为一张新快照；保存不会修改原始记录或已有卡片。"
        )
        understanding_hint.setObjectName("secondaryLabel")
        understanding_hint.setWordWrap(True)
        self.history_understanding_latest = QTextEdit()
        self.history_understanding_latest.setReadOnly(True)
        self.history_understanding_latest.setMinimumHeight(104)
        self.history_understanding_latest.setMaximumHeight(126)
        self.history_understanding_latest.setPlaceholderText("还没有理解卡片。")

        self.history_understanding_history_toggle = QPushButton("查看以前 0 版")
        self.history_understanding_history_toggle.setObjectName("disclosureAction")
        self.history_understanding_history_toggle.setCheckable(True)
        self.history_understanding_history_toggle.hide()
        self.history_understanding_history = QTextEdit()
        self.history_understanding_history.setReadOnly(True)
        self.history_understanding_history.setMinimumHeight(92)
        self.history_understanding_history.setMaximumHeight(132)
        self.history_understanding_history.hide()

        self.history_understanding_explanation_button = QPushButton("目前理解")
        self.history_understanding_application_button = QPushButton("怎么用")
        self.history_understanding_question_button = QPushButton("不明白")
        understanding_field_group = QButtonGroup(self)
        understanding_field_group.setExclusive(True)
        understanding_field_buttons = (
            self.history_understanding_explanation_button,
            self.history_understanding_application_button,
            self.history_understanding_question_button,
        )
        for button in understanding_field_buttons:
            button.setObjectName("modeAction")
            button.setCheckable(True)
        self.history_understanding_explanation_button.setChecked(True)
        understanding_field_row = QHBoxLayout()
        understanding_field_row.setSpacing(4)
        for index, button in enumerate(understanding_field_buttons):
            understanding_field_group.addButton(button, index)
            understanding_field_row.addWidget(button)

        self.history_understanding_explanation_text = QTextEdit()
        self.history_understanding_explanation_text.setPlaceholderText(
            "我目前的理解……"
        )
        self.history_understanding_application_text = QTextEdit()
        self.history_understanding_application_text.setPlaceholderText(
            "我可以怎么用……"
        )
        self.history_understanding_question_text = QTextEdit()
        self.history_understanding_question_text.setPlaceholderText(
            "我还不明白什么……"
        )
        self.history_understanding_stack = QStackedWidget()
        for editor in (
            self.history_understanding_explanation_text,
            self.history_understanding_application_text,
            self.history_understanding_question_text,
        ):
            editor.setMinimumHeight(76)
            editor.setMaximumHeight(92)
            self.history_understanding_stack.addWidget(editor)
        self.history_save_understanding_button = QPushButton("追加保存理解卡片")
        self.history_save_understanding_button.setEnabled(False)

        understanding_layout = QVBoxLayout()
        understanding_layout.setContentsMargins(9, 8, 9, 8)
        understanding_layout.setSpacing(6)
        understanding_layout.addWidget(understanding_hint)
        understanding_layout.addWidget(self.history_understanding_latest)
        understanding_layout.addWidget(self.history_understanding_history_toggle)
        understanding_layout.addWidget(self.history_understanding_history)
        understanding_layout.addLayout(understanding_field_row)
        understanding_layout.addWidget(self.history_understanding_stack)
        understanding_layout.addWidget(self.history_save_understanding_button)
        self.history_understanding_panel = QFrame()
        self.history_understanding_panel.setObjectName("understandingCard")
        self.history_understanding_panel.setLayout(understanding_layout)
        self.history_understanding_panel.hide()

        self.history_ai_toggle = QPushButton("AI 分析 · 0")
        self.history_ai_toggle.setObjectName("disclosureAction")
        self.history_ai_toggle.setCheckable(True)
        self.history_ai_toggle.setToolTip("准备筛选后的分析文件夹或查看导回结果")
        self.history_ai_grounding = QLabel("")
        self.history_ai_grounding.setObjectName("secondaryLabel")
        self.history_ai_grounding.setWordWrap(True)
        self.history_ai_preview = QTextEdit()
        self.history_ai_preview.setReadOnly(True)
        self.history_ai_preview.setMinimumHeight(78)
        self.history_ai_preview.setMaximumHeight(104)
        self.history_ai_latest = QTextEdit()
        self.history_ai_latest.setReadOnly(True)
        self.history_ai_latest.setMinimumHeight(98)
        self.history_ai_latest.setMaximumHeight(126)
        self.history_ai_latest.setPlaceholderText("还没有导回的 AI 分析结果。")
        self.history_ai_history_toggle = QPushButton("查看以前 0 条")
        self.history_ai_history_toggle.setObjectName("disclosureAction")
        self.history_ai_history_toggle.setCheckable(True)
        self.history_ai_history_toggle.hide()
        self.history_ai_history = QTextEdit()
        self.history_ai_history.setReadOnly(True)
        self.history_ai_history.setMinimumHeight(92)
        self.history_ai_history.setMaximumHeight(132)
        self.history_ai_history.hide()
        self.history_ai_include_frame = QCheckBox("包含这条记录的课程帧")
        self.history_ai_include_frame.setToolTip(
            "只包含当前记录已保存的一张课程帧；不包含完整视频"
        )
        self.history_ai_run_button = QPushButton("准备 AI 分析材料")
        self.history_ai_run_button.setObjectName("primaryAction")
        self.history_ai_run_button.setEnabled(False)
        self.history_ai_import_button = QPushButton("导入 AI 分析结果")
        self.history_ai_import_button.setEnabled(False)
        ai_layout = QVBoxLayout()
        ai_layout.setContentsMargins(9, 8, 9, 8)
        ai_layout.setSpacing(6)
        ai_layout.addWidget(self.history_ai_grounding)
        ai_layout.addWidget(self.history_ai_preview)
        ai_layout.addWidget(self.history_ai_latest)
        ai_layout.addWidget(self.history_ai_history_toggle)
        ai_layout.addWidget(self.history_ai_history)
        ai_layout.addWidget(self.history_ai_include_frame)
        ai_layout.addWidget(self.history_ai_run_button)
        ai_layout.addWidget(self.history_ai_import_button)
        self.history_ai_panel = QFrame()
        self.history_ai_panel.setObjectName("understandingCard")
        self.history_ai_panel.setLayout(ai_layout)
        self.history_ai_panel.hide()

        self.history_supplement_label = QLabel("需要补充")
        self.history_supplement_label.setObjectName("sectionLabel")
        self.history_supplement_text = QTextEdit()
        self.history_supplement_text.setPlaceholderText("补充现在的新想法……")
        self.history_supplement_text.setMinimumHeight(58)
        self.history_supplement_text.setMaximumHeight(66)
        self.history_supplement_text.setAccessibleName("需要补充的想法")
        self.history_save_button = QPushButton("保存")
        self.history_save_button.setObjectName("primaryAction")
        self.history_save_button.setEnabled(False)
        # Compatibility aliases point to the single visible input and record box.
        self.history_follow_up_list = self.history_record_text
        self.history_follow_up_text = self.history_supplement_text
        self.history_save_follow_up_button = self.history_save_button
        self.history_detail_status = QLabel("")
        self.history_detail_status.setObjectName("secondaryLabel")
        self.history_detail_status.setWordWrap(True)

        history_learning_actions = QHBoxLayout()
        history_learning_actions.setSpacing(8)
        history_learning_actions.addWidget(self.history_understanding_toggle, 1)
        history_learning_actions.addWidget(self.history_ai_toggle, 1)

        # Keep legacy detail widgets off the feed. They still back draft/version
        # handling, but media and transcript display belong to the parent card.
        legacy_detail = QWidget(self.history_panel)
        legacy_layout = QVBoxLayout(legacy_detail)
        for widget in (self.history_detail_point, self.history_frame_section_label,
                       self.history_frame_label, self.history_audio_section_label,
                       self.history_audio_panel):
            legacy_layout.addWidget(widget)
        legacy_layout.addLayout(history_record_text_header)
        legacy_layout.addWidget(self.history_record_text)
        legacy_layout.addWidget(self.history_transcription_panel)
        legacy_detail.hide()

        self.analysis_dialog = QDialog(self)
        self.analysis_dialog.setWindowTitle("理解卡片与 AI 分析")
        self.analysis_dialog.resize(560, 660)
        dialog_layout = QVBoxLayout(self.analysis_dialog)
        hint = QLabel("先保存一张理解卡片，再准备材料交给你选择的 AI Agent。")
        hint.setWordWrap(True)
        dialog_layout.addWidget(hint)
        dialog_layout.addLayout(history_learning_actions)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        scroll.setWidget(content)
        dialog_layout.addWidget(scroll)
        learning_layout = QVBoxLayout(content)
        learning_layout.addWidget(self.history_understanding_panel)
        learning_layout.addWidget(self.history_ai_panel)
        learning_layout.addStretch()
        self.analysis_dialog.finished.connect(self._restore_analysis_status)

        detail_widget = QWidget()
        detail_layout = QVBoxLayout(detail_widget)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(7)
        detail_layout.addWidget(self.history_transcription_action_button)
        detail_layout.addWidget(self.history_supplement_label)
        detail_layout.addWidget(self.history_supplement_text)
        detail_layout.addWidget(self.history_save_button)
        detail_layout.addWidget(self.history_detail_status)
        self.history_scroll = QScrollArea()
        self.history_scroll.setWidgetResizable(True)
        self.history_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.history_scroll.setWidget(detail_widget)
        self.history_inline_editor = detail_widget
        self._register_side_panel_wheel_targets(
            self.history_scroll,
            self.history_audio_position,
            self.history_record_text,
            self.history_understanding_latest,
            self.history_understanding_history,
            self.history_understanding_explanation_text,
            self.history_understanding_application_text,
            self.history_understanding_question_text,
            self.history_ai_preview,
            self.history_ai_latest,
            self.history_ai_history,
            self.history_supplement_text,
        )

        panel_layout = QVBoxLayout()
        panel_layout.setContentsMargins(16, 16, 16, 16)
        panel_layout.setSpacing(9)
        panel_layout.addLayout(history_header)
        panel_layout.addWidget(history_hint)
        self.history_export_button = QPushButton("导出本课想法 ZIP")
        self.history_export_button.setToolTip("导出本课程所有已保存想法：文字、原始录音、截图和时间点")
        self.history_export_button.clicked.connect(self._export_course_reflections)
        panel_layout.addWidget(self.history_export_button)
        panel_layout.addWidget(self.history_list)
        panel_layout.addWidget(self.history_scroll, 1)
        self.history_panel.setLayout(panel_layout)
        self.history_panel.hide()
        self.history_scroll.takeWidget()
        self.history_inline_editor.setParent(self.history_panel)
        self.history_inline_editor.hide()
        self.composer_scroll.widget().layout().insertWidget(0, self.history_export_button)

        self.history_close_button.clicked.connect(
            lambda: self.history_button.setChecked(False)
        )
        self.history_list.currentRowChanged.connect(
            self._history_selection_changed
        )
        self.history_audio_play_pause_button.clicked.connect(
            self._toggle_history_audio_preview
        )
        self.history_audio_stop_button.clicked.connect(self._stop_audio_preview)
        self.history_audio_position.sliderMoved.connect(self.audio_preview.seek)
        self.history_supplement_text.textChanged.connect(
            self._update_history_entry_action
        )
        self.history_save_button.clicked.connect(self._save_history_entry)
        self.history_transcription_action_button.clicked.connect(
            self._run_history_transcription_action
        )
        self.history_revision_button.clicked.connect(
            self._toggle_history_revision_mode
        )
        self.history_understanding_toggle.toggled.connect(
            self.history_understanding_panel.setVisible
        )
        self.history_understanding_history_toggle.toggled.connect(
            self.history_understanding_history.setVisible
        )
        understanding_field_group.idClicked.connect(
            self.history_understanding_stack.setCurrentIndex
        )
        for editor in (
            self.history_understanding_explanation_text,
            self.history_understanding_application_text,
            self.history_understanding_question_text,
        ):
            editor.textChanged.connect(self._update_history_understanding_action)
        self.history_save_understanding_button.clicked.connect(
            self._save_history_understanding_snapshot
        )
        self.history_ai_toggle.toggled.connect(self.history_ai_panel.setVisible)
        self.history_ai_history_toggle.toggled.connect(
            self.history_ai_history.setVisible
        )
        self.history_ai_run_button.clicked.connect(self._export_history_agent_package)
        self.history_ai_import_button.clicked.connect(
            self._import_history_agent_result
        )

    def _select_capture_mode(self, mode: str, *, persist: bool = True) -> None:
        if mode not in {"voice", "text"}:
            raise ValueError("capture mode must be voice or text")
        if mode == "text" and self.recorder.is_recording:
            self._request_audio_draft_discard()
        is_voice = mode == "voice"
        self.voice_mode_button.setChecked(is_voice)
        self.text_mode_button.setChecked(not is_voice)
        self.composer_stack.setCurrentIndex(0 if is_voice else 1)
        if persist:
            self.capture.set_default_mode(mode)
        self._update_composer_actions()
        if self.composer_panel.isVisible():
            if is_voice:
                self.voice_mode_button.setFocus()
            else:
                self.primary_text.setFocus()
                self.composer_status_label.setText("输入文字后点击“保存文字想法”。")
        if (persist and is_voice and self.playback.locked_point is not None
                and self._locked_frame_png is not None and not self.recorder.is_recording):
            self._toggle_recording()

    def _set_recording_visual(self, recording: bool) -> None:
        self.record_button.setProperty("recording", recording)
        self.record_button.setIcon(
            _microphone_icon("#ffffff" if recording else "#2563eb")
        )
        self.record_button.style().unpolish(self.record_button)
        self.record_button.style().polish(self.record_button)
        self.record_button.update()

    @staticmethod
    def _input_level_value(level_dbfs: float) -> int:
        return round(min(max((level_dbfs + 60.0) / 48.0, 0.0), 1.0) * 100)

    def _reset_input_level(self) -> None:
        self._recording_peak_dbfs = -100.0
        self._recording_level_seen = False
        self._recording_level_samples = 0
        self._recording_audible_samples = 0
        self.input_level.setValue(0)
        self.input_level_status.setText("开始说话后会显示声音强弱")
        self.input_level_status.setStyleSheet("")

    def _refresh_microphone_choices(self) -> None:
        selected_id = self.recorder.selected_input_id
        choices = self.recorder.input_devices()
        self.microphone_combo.blockSignals(True)
        self.microphone_combo.clear()
        selected_index = -1
        for choice in choices:
            label = choice.description
            if choice.is_default:
                label += "（系统默认）"
            self.microphone_combo.addItem(label, choice.device_id)
            if choice.device_id == selected_id:
                selected_index = self.microphone_combo.count() - 1
        if selected_index < 0 and self.microphone_combo.count():
            self.microphone_combo.setPlaceholderText("所选麦克风已断开，请重新选择")
        self.microphone_combo.setCurrentIndex(selected_index)
        self.microphone_combo.blockSignals(False)
        self.microphone_combo.setEnabled(
            bool(choices) and not self.recorder.is_recording
        )
        self._update_composer_actions()

    def _select_microphone_input(self, index: int) -> None:
        if index < 0 or self.recorder.is_recording:
            return
        device_id = self.microphone_combo.itemData(index)
        if device_id is None:
            return
        try:
            self.recorder.select_input(bytes(device_id))
        except Exception as error:
            self.record_note.setText(str(error) or error.__class__.__name__)
            self.record_note.setStyleSheet("color: #b42318; font-weight: 600;")
            self._refresh_microphone_choices()
            return
        self.record_note.setStyleSheet("")
        self._reset_input_level()
        self._update_composer_actions()

    def _reset_composer_draft(self) -> None:
        self._request_audio_draft_discard()
        self._stop_audio_preview(clear=True)
        self._locked_frame_png = None
        self._composer_saved_record_id = None
        self._saved_transcription_polling = False
        self.supplement_text.clear()
        self.supplement_text.setReadOnly(False)
        self.primary_text.clear()
        self.primary_text.setReadOnly(False)
        self.follow_up_text.clear()
        self.follow_up_panel.hide()
        self.saved_banner.hide()
        self.saved_transcription_button.hide()
        self.saved_transcription_button.setEnabled(False)
        self.saved_transcription_button.setText("转写中 · 查看进度")
        self.saved_frame_label.clear()
        self.saved_frame_label.hide()
        self.voice_mode_button.show()
        self.text_mode_button.show()
        self.input_check_panel.show()
        self.record_button.show()
        self.record_title.show()
        self.record_note.show()
        self.supplement_panel.show()
        self.save_record_button.show()
        self.cancel_lock_button.setText("取消")
        self.screenshot_groups.toolbar.hide()
        self.composer_title.setText("记录想法")
        self.audio_preview_panel.hide()
        self.record_title.setText("开始录音")
        self.record_title.setToolTip("开始录音")
        self.record_button.setToolTip("开始录音")
        self._set_recording_visual(False)
        self.microphone_combo.setEnabled(self.microphone_combo.count() > 0)
        self._reset_input_level()
        self.record_note.setText("原始 WAV 只保存在本机")
        self.record_note.setStyleSheet("")
        self._select_capture_mode(self.capture.default_mode(), persist=False)
        self.composer_status_label.setStyleSheet("")
        self.composer_status_label.setText("录音或输入文字后即可保存。")
        self._update_composer_actions()

    def _toggle_recording(self) -> None:
        if self.playback.locked_point is None:
            return
        if self.recorder.is_recording:
            self._save_on_recording_stop = True
            self.recorder.stop()
            return
        self._stop_audio_preview(clear=True)
        if self._audio_draft_path is not None:
            self.capture.discard_audio_draft(self._audio_draft_path)
        self._audio_draft_path = self.capture.new_audio_draft_path()
        self._audio_ready = False
        self._recording_duration_ms = 0
        self._reset_input_level()
        self._discard_recording_when_stopped = False
        self._save_on_recording_stop = False
        try:
            self._refresh_microphone_choices()
            self.recorder.start(self._audio_draft_path)
        except Exception as error:
            self.capture.discard_audio_draft(self._audio_draft_path)
            self._audio_draft_path = None
            self._recording_error(str(error) or error.__class__.__name__)
            return
        self.record_title.setText("停止录音")
        self.record_title.setToolTip("停止后自动保存并转写")
        self.record_note.setText("正在录音 00:00")
        self._set_recording_visual(True)
        self.voice_mode_button.setEnabled(False)
        self.text_mode_button.setEnabled(True)
        self.microphone_combo.setEnabled(False)
        self.save_record_button.setEnabled(False)
        self.composer_status_label.setStyleSheet("")
        self.composer_status_label.setText("正在录音；点击停止后自动保存并转写。")

    def _recording_state_changed(self, state: str) -> None:
        if state == "recording":
            self.record_title.setText("停止录音")
            self.record_title.setToolTip("停止后自动保存并转写")
            self.record_button.setToolTip("停止录音")
            self._set_recording_visual(True)
            return
        if state != "stopped":
            return
        save_on_stop = getattr(self, "_save_on_recording_stop", False)
        self._save_on_recording_stop = False
        self._set_recording_visual(False)
        self.voice_mode_button.setEnabled(True)
        self.text_mode_button.setEnabled(True)
        self.microphone_combo.setEnabled(self.microphone_combo.count() > 0)
        if self._discard_recording_when_stopped:
            self._discard_recording_when_stopped = False
            self._discard_audio_draft()
            self._finish_pending_close()
            return
        if self._audio_draft_path is None:
            self._update_composer_actions()
            return
        try:
            self.capture.validate_audio_draft(self._audio_draft_path)
        except Exception as error:
            self._recording_error(str(error) or error.__class__.__name__)
            return
        self._audio_ready = True
        self.record_title.setText("重录这段")
        self.record_title.setToolTip("丢弃当前未保存录音并重新开始")
        self.record_button.setToolTip("丢弃当前未保存录音并重新开始")
        self._set_recording_visual(False)
        self.record_note.setText(
            f"录音已就绪 · {_format_time(self._recording_duration_ms)}；"
            "“重录这段”会替换当前未保存录音"
        )
        # Automatic save will load the durable recording for preview afterwards.
        # Loading the draft here races its cleanup on Windows.
        if not save_on_stop:
            self._load_audio_preview(self._audio_draft_path, context="composer")
        # Pauses are normal: never judge speech by its share of the whole take.
        # Missing telemetry is unknown, not evidence that the audio is quiet.
        if (self._recording_duration_ms >= 1_000
                and self._recording_level_seen
                and self._recording_peak_dbfs < -50.0):
            self.input_level.setValue(
                self._input_level_value(self._recording_peak_dbfs)
            )
            self.input_level_status.setText(
                "本次声音偏小；请先试听，若听不清再检查所选麦克风"
            )
            self.input_level_status.setStyleSheet(
                "color: #b54708; font-weight: 600;"
            )
            self.composer_status_label.setText(
                "录音已停止；检测电平偏低，请试听核对。"
            )
            self.composer_status_label.setStyleSheet(
                "color: #b54708; font-weight: 600;"
            )
        else:
            self.input_level_status.setText(
                "已检测到声音，可试听核对" if self._recording_level_seen
                else "未取得音量检测数据，请试听核对录音")
            self.input_level_status.setStyleSheet(
                "color: #176b3a; font-weight: 600;"
            )
            self.composer_status_label.setText("录音已停止。")
            self.composer_status_label.setStyleSheet("")
        self._update_composer_actions()

        if save_on_stop and not self._close_pending:
            low_level = "声音偏小" in self.input_level_status.text()
            self._save_capture()
            if low_level and self._composer_saved_record_id is not None:
                self.composer_status_label.setText("录音已保存；本次声音偏小，建议试听核对。")

    def _recording_duration_changed(self, duration_ms: int) -> None:
        self._recording_duration_ms = max(0, duration_ms)
        if self.recorder.is_recording:
            self.record_note.setText(
                f"正在录音 {_format_time(self._recording_duration_ms)}"
            )

    def _recording_level_changed(self, level_dbfs: float) -> None:
        if not self.recorder.is_recording:
            return
        self._recording_level_seen = True
        self._recording_level_samples += 1
        if level_dbfs >= -40.0:
            self._recording_audible_samples += 1
        self._recording_peak_dbfs = max(self._recording_peak_dbfs, level_dbfs)
        self.input_level.setValue(self._input_level_value(level_dbfs))
        if self._recording_peak_dbfs >= -50.0:
            self.input_level_status.setText(
                "正在收到声音" if level_dbfs >= -50.0 else "已收到声音，正在等待继续说话")
            self.input_level_status.setStyleSheet("color: #176b3a; font-weight: 600;")
        elif self._recording_duration_ms < 3_000:
            self.input_level_status.setText("正在等待说话…")
            self.input_level_status.setStyleSheet("")
        elif level_dbfs < -65.0:
            self.input_level_status.setText("暂未检测到明显声音，请核对上方所选麦克风")
            self.input_level_status.setStyleSheet(
                "color: #b42318; font-weight: 600;"
            )
        elif level_dbfs < -50.0:
            self.input_level_status.setText("输入电平较低；若正在说话，请核对所选麦克风")
            self.input_level_status.setStyleSheet(
                "color: #b54708; font-weight: 600;"
            )
        else:
            self.input_level_status.setText("正在收到声音")
            self.input_level_status.setStyleSheet(
                "color: #176b3a; font-weight: 600;"
            )

    def _load_audio_preview(self, path: Path, *, context: str) -> bool:
        self._stop_audio_preview(clear=True)
        self._preview_path = path
        self._preview_context = context
        try:
            self.audio_preview.load(path)
        except Exception as error:
            self._preview_error(str(error) or error.__class__.__name__)
            self._stop_audio_preview(clear=True)
            return False
        self._sync_preview_controls(position_ms=0)
        if context == "composer":
            self.audio_preview_panel.show()
        elif context == "history":
            self.history_audio_panel.show()
        return True

    def _toggle_audio_preview(self) -> None:
        if self._preview_path is None:
            return
        if self.audio_play_pause_button.text() == "暂停":
            self.audio_preview.pause()
        else:
            self.audio_preview.play()

    def _toggle_history_audio_preview(self) -> None:
        if self._preview_path is None:
            return
        if self.history_audio_play_pause_button.text() == "暂停":
            self.audio_preview.pause()
        else:
            self.audio_preview.play()

    def _stop_audio_preview(self, *, clear: bool = False) -> None:
        self.audio_preview.stop()
        if clear:
            self.audio_preview.close()
            self._preview_path = None
            self._preview_context = None
            self._preview_duration_ms = 0
            if hasattr(self, "audio_preview_panel"):
                self.audio_preview_panel.hide()
            if hasattr(self, "history_audio_panel"):
                self.history_audio_panel.hide()
        self._sync_preview_controls(position_ms=0)

    def _preview_state_changed(self, state: str) -> None:
        playing = state == "PlayingState"
        label = "暂停" if playing else "播放录音"
        self.audio_play_pause_button.setText(label)
        if hasattr(self, "history_audio_play_pause_button"):
            self.history_audio_play_pause_button.setText(label)

    def _preview_duration_changed(self, duration_ms: int) -> None:
        self._preview_duration_ms = max(0, duration_ms)
        self.audio_preview_position.setRange(0, self._preview_duration_ms)
        if hasattr(self, "history_audio_position"):
            self.history_audio_position.setRange(0, self._preview_duration_ms)
        self._sync_preview_controls(position_ms=0)

    def _preview_position_changed(self, position_ms: int) -> None:
        self._sync_preview_controls(position_ms=max(0, position_ms))

    def _sync_preview_controls(self, *, position_ms: int) -> None:
        for path, slider, label in self._feed_audio_controls.values():
            active = path == self._preview_path
            duration = self._preview_duration_ms if active and self._preview_duration_ms else slider.maximum()
            slider.setRange(0, duration)
            slider.setEnabled(active and duration > 0)
            current = min(position_ms, duration) if active else 0
            if not slider.isSliderDown():
                slider.setValue(current)
            label.setText(f"{_format_time(current)} / {_format_time(duration)}")
        if hasattr(self, "audio_preview_position"):
            self.audio_preview_position.setValue(position_ms)
            self.audio_preview_time.setText(
                f"{_format_time(position_ms)} / "
                f"{_format_time(self._preview_duration_ms)}"
            )
        if hasattr(self, "history_audio_position"):
            self.history_audio_position.setValue(position_ms)
            self.history_audio_time.setText(
                f"{_format_time(position_ms)} / "
                f"{_format_time(self._preview_duration_ms)}"
            )

    def _preview_error(self, message: str) -> None:
        target = (
            self.history_detail_status
            if self._preview_context == "history"
            else self.composer_status_label
        )
        target.setText(f"录音播放失败：{message}")
        target.setStyleSheet("color: #b42318; font-weight: 600;")

    def _recording_error(self, message: str) -> None:
        self._save_on_recording_stop = False
        self._request_audio_draft_discard()
        self._stop_audio_preview(clear=True)
        self.record_title.setText("开始录音")
        self.record_title.setToolTip("开始录音")
        self.record_button.setToolTip("开始录音")
        self._set_recording_visual(False)
        self.record_note.setText("录音失败，请检查麦克风后重试。")
        self.composer_status_label.setText(f"录音失败：{message}")
        self.composer_status_label.setStyleSheet("color: #b42318; font-weight: 600;")
        self.voice_mode_button.setEnabled(True)
        self.text_mode_button.setEnabled(True)
        self.microphone_combo.setEnabled(self.microphone_combo.count() > 0)
        self.input_level_status.setText("录音中断，请检查麦克风后重试")
        self.input_level_status.setStyleSheet(
            "color: #b42318; font-weight: 600;"
        )
        self._update_composer_actions()
        self._finish_pending_close()

    def _request_audio_draft_discard(self) -> None:
        self._save_on_recording_stop = False
        self._audio_ready = False
        self._recording_duration_ms = 0
        if self.recorder.is_recording:
            self._discard_recording_when_stopped = True
            self.recorder.stop()
            return
        self._discard_audio_draft()

    def _discard_audio_draft(self) -> None:
        if self._audio_draft_path is not None:
            try:
                self.capture.discard_audio_draft(self._audio_draft_path)
            except PermissionError:
                if self.recorder.is_recording:
                    self._discard_recording_when_stopped = True
                    return
                raise
        self._audio_draft_path = None
        self._audio_ready = False
        self._recording_duration_ms = 0

    def _update_composer_actions(self) -> None:
        if not hasattr(self, "save_record_button"):
            return
        if self._composer_saved_record_id is not None:
            self.record_button.setEnabled(False)
            self.record_title.setEnabled(False)
            self.save_record_button.setEnabled(False)
            return
        locked = self.playback.locked_point is not None
        has_frame = self._locked_frame_png is not None
        voice_mode = self.voice_mode_button.isChecked()
        availability_error = self.recorder.availability_error() if locked else None
        can_record = (
            locked and has_frame and voice_mode and availability_error is None
        )
        self.record_button.setEnabled(can_record)
        self.record_title.setEnabled(can_record)
        if availability_error is not None and voice_mode and not self.recorder.is_recording:
            self.record_note.setText(availability_error)
        elif voice_mode and not self.recorder.is_recording and not self._audio_ready:
            self.record_note.setText("原始 WAV 只保存在本机")
        can_save_voice = voice_mode and self._audio_ready
        self.save_record_button.setVisible(not voice_mode or can_save_voice)
        self.save_record_button.setText("重试保存" if voice_mode else "保存文字想法")
        can_save_text = (
            not voice_mode and bool(self.primary_text.toPlainText().strip())
        )
        self.save_record_button.setEnabled(
            locked
            and has_frame
            and not self.recorder.is_recording
            and (can_save_voice or can_save_text)
        )

    def _save_capture(self) -> None:
        locked_point = self.playback.locked_point
        if locked_point is None or self.recorder.is_recording:
            return
        if self._locked_frame_png is None:
            self.composer_status_label.setText("保存失败：锁定时间点的视频帧不可用")
            self.composer_status_label.setStyleSheet(
                "color: #b42318; font-weight: 600;"
            )
            return
        try:
            if self.voice_mode_button.isChecked():
                if self._audio_draft_path is None or not self._audio_ready:
                    return
                self.audio_preview.close()
                self._preview_path = None
                reflection_id = self.capture.commit_voice(
                    course_id=locked_point.course_id,
                    position_ms=locked_point.position_ms,
                    audio_path=self._audio_draft_path,
                    supplement_text=self.supplement_text.toPlainText(),
                    frame_png=self._locked_frame_png,
                )
                self._audio_draft_path = None
            else:
                reflection_id = self.capture.commit_text(
                    course_id=locked_point.course_id,
                    position_ms=locked_point.position_ms,
                    primary_text=self.primary_text.toPlainText(),
                    frame_png=self._locked_frame_png,
                )
        except Exception as error:
            self.composer_status_label.setText(
                f"保存失败：{str(error) or error.__class__.__name__}"
            )
            self.composer_status_label.setStyleSheet(
                "color: #b42318; font-weight: 600;"
            )
            return
        self._locked_frame_png = None
        self.playback.clear_locked_point()
        self._apply_locked_ui(False)
        record = self.capture.record(locked_point.course_id, reflection_id)
        self._set_saved_composer_state(record)
        if record.audio_path is not None and self.transcription is not None:
            self._start_saved_transcription_automatically(record.reflection_id)
        self._refresh_history(selected_id=reflection_id)
        self.screenshot_groups.set_tab(False)
        self._show_thought_feed()
        def reveal_saved_thought():
            if reflection_id in self._feed_cards:
                card = self._feed_cards[reflection_id][0]
                field = card.findChild(QTextEdit, "thoughtSupplement")
                if field is not None:
                    field.setFocus(Qt.FocusReason.OtherFocusReason)
                    self.composer_scroll.ensureWidgetVisible(field, 0, 8)
        QTimer.singleShot(0, reveal_saved_thought)
        self._set_status("")

    def _set_saved_composer_state(self, record: CaptureRecord) -> None:
        self._composer_saved_record_id = record.reflection_id
        self.composer_title.setText("记录已保存")
        self.cancel_lock_button.setText("关闭")
        self.cancel_lock_button.setEnabled(True)
        self.locked_point_label.setText(
            f"视频时间点 {_format_timestamp(record.position_ms)}"
        )
        if record.audio_path is not None:
            if self.transcription is None:
                self.saved_detail_label.setText(
                    "原始录音已保存在本机；本地转写组件尚未配置。"
                )
                self.saved_transcription_button.setText("本地转写未配置")
                self.saved_transcription_button.setEnabled(False)
            else:
                self.saved_detail_label.setText(
                    "原始录音已保存在本机；正在启动后台转写。"
                )
                self.saved_transcription_button.setText("正在启动…")
                self.saved_transcription_button.setEnabled(False)
            self.saved_transcription_button.show()
        else:
            self.saved_detail_label.setText(
                "原始内容已保存在本机，可以继续补充。"
            )
            self.saved_transcription_button.hide()
        self.saved_banner.show()
        self._set_frame_thumbnail(self.saved_frame_label, record.frame_path)
        self.save_record_button.hide()
        self.voice_mode_button.hide()
        self.text_mode_button.hide()
        self.input_check_panel.hide()
        self.record_button.hide()
        self.record_title.hide()
        self.record_note.hide()
        self.supplement_panel.hide()
        self.record_button.setEnabled(False)
        self.record_title.setEnabled(False)
        self.primary_text.setReadOnly(True)
        self.supplement_text.setReadOnly(True)
        self.follow_up_panel.show()
        self.composer_status_label.setText(
            "后续补充会单独追加，不会覆盖刚才保存的原始内容。"
        )
        self.composer_status_label.setStyleSheet("")
        if record.audio_path is not None:
            self._load_audio_preview(record.audio_path, context="composer")
        self.composer_panel.show()
        self._show_composer_as_fullscreen_overlay()

    def _start_saved_transcription_automatically(self, reflection_id: str) -> None:
        if self.transcription is None:
            return
        self._saved_transcription_polling = False
        self.saved_transcription_button.setEnabled(False)
        self.saved_transcription_button.setText("正在启动…")
        try:
            self.transcription.start(reflection_id)
        except Exception as error:
            self._transcription_action_errors[reflection_id] = (
                f"自动转写未能启动：{str(error) or error.__class__.__name__}")
            self.saved_transcription_button.setEnabled(True)
            self.saved_transcription_button.setText("查看并重试")
            self.saved_detail_label.setText(
                "原始录音已保存；自动转写未能启动，"
                "可打开“已保存想法”重试。"
            )
            self.saved_detail_label.setToolTip(
                str(error) or error.__class__.__name__
            )
            return
        self._saved_transcription_polling = True
        self._transcription_action_errors.pop(reflection_id, None)
        self.saved_detail_label.setToolTip("")
        self._refresh_saved_transcription_status()

    def _open_saved_transcription(self) -> None:
        reflection_id = self._composer_saved_record_id
        if reflection_id is None:
            return
        self.history_button.setChecked(True)
        self._edit_feed_record(reflection_id)

    def _refresh_saved_transcription_status(self) -> None:
        reflection_id = self._composer_saved_record_id
        if reflection_id is None or self.transcription is None:
            return
        try:
            attempts = self.transcription.attempts(reflection_id)
        except Exception as error:
            self._saved_transcription_polling = False
            self.saved_detail_label.setText(
                "原始录音已保存；暂时无法读取转写状态。"
            )
            self.saved_detail_label.setToolTip(
                str(error) or error.__class__.__name__
            )
            self.saved_transcription_button.setText("打开已保存想法")
            self.saved_transcription_button.setEnabled(True)
            return
        if not attempts:
            self._saved_transcription_polling = False
            return
        latest = attempts[-1]
        self._saved_transcription_polling = latest.is_active
        status_copy = {
            "queued": (
                "原始录音已保存；已进入本地转写队列。",
                "转写中 · 查看进度",
            ),
            "running": (
                "原始录音已保存；正在本机后台转写。",
                "转写中 · 查看进度",
            ),
            "cancel_requested": (
                "原始录音已保存；正在取消转写。",
                "正在取消 · 查看进度",
            ),
            "succeeded": (
                "原始录音已保存；本地转写已完成，可查看并修正。",
                "查看转写文字",
            ),
            "failed": (
                "原始录音已保存；自动转写失败，可查看原因并重试。",
                "查看原因并重试",
            ),
            "cancelled": (
                "原始录音已保存；转写已取消，可随时重试。",
                "查看并重试",
            ),
            "interrupted": (
                "原始录音已保存；上次转写中断，可重试。",
                "查看并重试",
            ),
        }
        detail, action = status_copy.get(
            latest.status,
            ("原始录音已保存；转写状态待确认。", "打开已保存想法"),
        )
        self.saved_detail_label.setText(detail)
        self.saved_detail_label.setToolTip("")
        self.saved_transcription_button.setText(action)
        self.saved_transcription_button.setEnabled(True)

    @staticmethod
    def _set_frame_thumbnail(
        label: QLabel,
        path: Path | None,
        maximum_size: QSize = QSize(300, 160),
    ) -> None:
        label.clear()
        if path is None or not path.is_file():
            label.hide()
            return
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            label.hide()
            return
        label.setPixmap(
            pixmap.scaled(
                maximum_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        label.show()

    def _save_composer_follow_up(self) -> None:
        if self._composer_saved_record_id is None:
            return
        body = self.follow_up_text.toPlainText().strip()
        if not body:
            return
        try:
            self.capture.append_follow_up(self._composer_saved_record_id, body)
        except Exception as error:
            self.composer_status_label.setText(
                f"补充保存失败：{str(error) or error.__class__.__name__}"
            )
            self.composer_status_label.setStyleSheet(
                "color: #b42318; font-weight: 600;"
            )
            return
        self.follow_up_text.clear()
        self.composer_status_label.setText("补充已保存；原始记录没有被修改。")
        self.composer_status_label.setStyleSheet("")
        self._refresh_history(selected_id=self._composer_saved_record_id)

    def _cancel_or_close_composer(self) -> None:
        if self.playback.locked_point is not None:
            self._cancel_locked_point()
            return
        self._hide_composer_panel(reset=True)
        self.history_button.blockSignals(True)
        self.history_button.setChecked(False)
        self.history_button.blockSignals(False)

    def moveEvent(self, event) -> None:  # noqa: N802 - Qt API name
        super().moveEvent(event)
        self._reposition_visible_side_overlays()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        super().resizeEvent(event)
        self._reposition_visible_side_overlays()

    def _reposition_visible_side_overlays(self) -> None:
        if self.isFullScreen():
            self._position_video_overlays()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if getattr(self, "_file_job_running", False):
            event.ignore()
            return
        self._remember_history_draft()
        if any(any(values[1:]) for values in self._history_drafts.values()):
            answer = QMessageBox.question(
                self, "还有未保存的编辑", "退出将放弃历史想法中未保存的编辑。仍要退出吗？",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Discard:
                event.ignore()
                return
            self._history_drafts.clear()
            self._history_editor_id = None
        if self.recorder.is_recording:
            self._close_pending = True
            self._discard_recording_when_stopped = True
            if self.transcription is not None:
                self.transcription.begin_shutdown()
            self.recorder.stop()
            event.ignore()
            return
        if self.transcription is not None and not self.transcription.is_idle():
            self._close_pending = True
            self.transcription.begin_shutdown()
            self._set_status("正在安全停止后台转写…")
            event.ignore()
            return
        if self.transcription is not None:
            self.transcription.finish_shutdown()
        self.playlist_panel.hide()
        self._discard_audio_draft()
        self._locked_frame_png = None
        self.audio_preview.close()
        self.transcription_poll_timer.stop()
        if not self._playback_closed:
            self.playback.close()
            self._playback_closed = True
        super().closeEvent(event)

    def _finish_pending_close(self) -> None:
        if not self._close_pending or self.recorder.is_recording:
            return
        if self.transcription is not None and not self.transcription.is_idle():
            return
        self._close_pending = False
        QTimer.singleShot(0, self.close)

    def _register_side_panel_wheel_targets(
        self, scroll_area: QScrollArea, *widgets: QWidget
    ) -> None:
        """Let a side panel keep scrolling when the pointer is over a child control."""

        for widget in widgets:
            targets = [widget]
            if isinstance(widget, QTextEdit):
                targets.append(widget.viewport())
            for target in targets:
                self._side_panel_wheel_targets[target] = scroll_area
                target.installEventFilter(self)

    def _route_side_panel_wheel(
        self,
        watched: QWidget,
        delta_y: int,
        *,
        pixel_delta: bool = False,
    ) -> bool:
        """Move the outer panel, while preserving useful scrolling inside text."""

        scroll_area = self._side_panel_wheel_targets.get(watched)
        if scroll_area is None or delta_y == 0:
            return False
        editor: QTextEdit | None = None
        if isinstance(watched, QTextEdit):
            editor = watched
        elif isinstance(watched.parentWidget(), QTextEdit):
            editor = watched.parentWidget()
        if editor is not None:
            inner_bar = editor.verticalScrollBar()
            can_scroll_up = delta_y > 0 and inner_bar.value() > inner_bar.minimum()
            can_scroll_down = delta_y < 0 and inner_bar.value() < inner_bar.maximum()
            if can_scroll_up or can_scroll_down:
                return False

        outer_bar = scroll_area.verticalScrollBar()
        old_value = outer_bar.value()
        if pixel_delta:
            distance = abs(delta_y)
        else:
            notches = max(1, abs(delta_y) // 120)
            distance = max(outer_bar.singleStep() * 3, 48) * notches
        outer_bar.setValue(
            old_value - distance if delta_y > 0 else old_value + distance
        )
        # Combo boxes and sliders must not change value just because the user
        # is trying to move through the panel. Text editors may handle the
        # wheel normally only when neither scroll surface can move.
        return editor is None or outer_bar.value() != old_value

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API name
        if event.type() == QEvent.Type.Wheel and watched in self._side_panel_wheel_targets:
            pixel_delta_y = event.pixelDelta().y()
            delta_y = pixel_delta_y or event.angleDelta().y()
            if self._route_side_panel_wheel(
                watched,
                delta_y,
                pixel_delta=bool(pixel_delta_y),
            ):
                event.accept()
                return True
        if watched is self.video:
            if event.type() == QEvent.Type.Resize:
                self._position_video_overlays()
        if (
            self.isFullScreen()
            and event.type() == QEvent.Type.MouseMove
            and (
                watched is self.video
                or watched in self._fullscreen_pointer_widgets
            )
        ):
            global_position = event.globalPosition().toPoint()
            self._handle_fullscreen_pointer(
                self.mapFromGlobal(global_position)
            )
        return super().eventFilter(watched, event)

    def _handle_fullscreen_pointer(self, position: QPoint) -> None:
        if not self.isFullScreen():
            return
        in_top_trigger = position.y() <= 48
        if in_top_trigger and not self._pointer_in_top_trigger:
            self._show_fullscreen_hint()
        self._pointer_in_top_trigger = in_top_trigger
        over_controls = (
            self.fullscreen_controls.isVisible()
            and self.fullscreen_controls.rect().contains(
                self.fullscreen_controls.mapFromGlobal(self.mapToGlobal(position))
            )
        )
        in_bottom_trigger = (
            position.y() >= self.height() - FULLSCREEN_BOTTOM_TRIGGER_HEIGHT
        )
        if over_controls:
            self.fullscreen_controls_hide_timer.stop()
        elif in_bottom_trigger and not self._pointer_in_bottom_trigger:
            self._show_fullscreen_controls(auto_hide=False)
        elif (
            not in_bottom_trigger
            and self.fullscreen_controls.isVisible()
            and not self.fullscreen_controls_hide_timer.isActive()
            and not self._fullscreen_controls_fading
        ):
            self.fullscreen_controls_hide_timer.start()
        self._pointer_in_bottom_trigger = in_bottom_trigger

    def _poll_fullscreen_pointer(self) -> None:
        if not self.isFullScreen():
            return
        pointer = QCursor.pos()
        frame = self.frameGeometry()
        if not frame.contains(pointer):
            return
        self._handle_fullscreen_pointer(self.mapFromGlobal(pointer))

    def _position_video_overlays(self) -> None:
        width = self.video.width()
        height = self.video.height()
        if width <= 0 or height <= 0:
            return

        self.empty_state_panel.adjustSize()
        empty_width = min(max(self.empty_state_panel.sizeHint().width(), 340), width - 40)
        empty_height = self.empty_state_panel.sizeHint().height()
        self.empty_state_panel.setGeometry(
            max(20, (width - empty_width) // 2),
            max(20, (height - empty_height) // 2),
            max(1, empty_width),
            max(1, empty_height),
        )

        fullscreen_frame = self.frameGeometry()
        self.fullscreen_hint.adjustSize()
        hint_width = self.fullscreen_hint.sizeHint().width()
        hint_height = self.fullscreen_hint.sizeHint().height()
        self.fullscreen_hint.setGeometry(
            fullscreen_frame.left()
            + max(12, (fullscreen_frame.width() - hint_width) // 2),
            fullscreen_frame.top() + 22,
            hint_width,
            hint_height,
        )

        self.empty_state_panel.raise_()
        self.fullscreen_hint.raise_()
        self._position_fullscreen_controls()

    def _position_fullscreen_controls(self) -> None:
        if not self.isFullScreen():
            return
        width = self.content_widget.width()
        height = self.content_widget.height()
        maximum_height = self.fullscreen_controls.maximumHeight()
        if width <= 0 or height <= 0 or maximum_height <= 0:
            return
        natural_height = self.fullscreen_controls.sizeHint().height()
        overlay_height = min(natural_height, maximum_height, height)
        top_left = self.content_widget.mapToGlobal(QPoint(0, 0))
        self.fullscreen_controls.setGeometry(
            top_left.x(),
            top_left.y() + height - overlay_height,
            width,
            overlay_height,
        )

    def _show_fullscreen_hint(self) -> None:
        if not self.isFullScreen():
            return
        self._position_video_overlays()
        self.fullscreen_hint.show()
        self.fullscreen_hint.raise_()
        self.fullscreen_hint_timer.start()

    def _show_fullscreen_controls(self, *, auto_hide: bool) -> None:
        if not self.isFullScreen():
            return
        self.fullscreen_controls_animation.stop()
        self._fullscreen_controls_fading = False
        natural_height = self.fullscreen_controls.sizeHint().height()
        self.fullscreen_controls.setMaximumHeight(natural_height)
        self._position_video_overlays()
        self.fullscreen_controls.show()
        self.fullscreen_controls.raise_()
        if auto_hide:
            self.fullscreen_controls_hide_timer.start()
        else:
            self.fullscreen_controls_hide_timer.stop()

    def _fade_out_fullscreen_controls(self) -> None:
        if not self.isFullScreen() or not self.fullscreen_controls.isVisible():
            return
        self.fullscreen_controls_animation.stop()
        self._fullscreen_controls_fading = True
        self.fullscreen_controls_animation.setStartValue(
            self.fullscreen_controls.height()
        )
        self.fullscreen_controls_animation.setEndValue(0)
        self.fullscreen_controls_animation.start()

    def _fullscreen_controls_animation_finished(self) -> None:
        if not self._fullscreen_controls_fading:
            return
        self._fullscreen_controls_fading = False
        self.fullscreen_controls.hide()
        self.fullscreen_controls.setMaximumHeight(0)

    def _hide_fullscreen_overlays(self) -> None:
        self.fullscreen_hint_timer.stop()
        self.fullscreen_controls_hide_timer.stop()
        self.fullscreen_pointer_timer.stop()
        self.fullscreen_controls_animation.stop()
        self._fullscreen_controls_fading = False
        self._pointer_in_top_trigger = False
        self._pointer_in_bottom_trigger = False
        self.fullscreen_hint.hide()
        self.fullscreen_controls.hide()
        self.fullscreen_controls.setMaximumHeight(0)

    def _application_state_changed(self, state: Qt.ApplicationState) -> None:
        if state != Qt.ApplicationState.ApplicationActive:
            self._hide_fullscreen_overlays()
            return
        if self.isFullScreen():
            self._pointer_in_top_trigger = False
            self._pointer_in_bottom_trigger = False
            self.fullscreen_pointer_timer.start()

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self._leave_fullscreen()
            return
        self._window_state_before_fullscreen = (
            self.windowState() & ~Qt.WindowState.WindowFullScreen
        )
        self._playlist_visible_before_fullscreen = self.playlist_panel.isVisible()
        self._history_visible_before_fullscreen = self.history_panel.isVisible()
        self.controls_panel.hide()
        self.playlist_panel.hide()
        self.history_panel.hide()
        if self.composer_panel.isVisible() and self.playback.locked_point is None:
            self._hide_composer_panel(reset=True)
        self.root_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(0)
        self.showFullScreen()
        self.fullscreen_button.setText("退出全屏")
        QTimer.singleShot(0, self._enter_fullscreen_overlays)

    def _enter_fullscreen_overlays(self) -> None:
        if not self.isFullScreen():
            return
        self._pointer_in_top_trigger = False
        self._pointer_in_bottom_trigger = False
        self._position_video_overlays()
        self.fullscreen_pointer_timer.start()
        self._set_composer_fullscreen_card(self.composer_panel.isVisible())
        self._show_fullscreen_hint()

    def _leave_fullscreen_if_active(self) -> None:
        if self.isFullScreen():
            self._leave_fullscreen()

    def _leave_fullscreen(self) -> None:
        composer_visible = self.composer_panel.isVisible()
        self._set_composer_fullscreen_card(False)
        self.composer_panel.hide()
        self._hide_fullscreen_overlays()
        was_maximized = bool(
            self._window_state_before_fullscreen & Qt.WindowState.WindowMaximized
        )
        self.showNormal()
        if was_maximized:
            self.showMaximized()
        self.root_layout.setContentsMargins(12, 12, 12, 12)
        self.body_layout.setSpacing(10)
        self.controls_panel.show()
        self.playlist_panel.setVisible(
            self._playlist_visible_before_fullscreen
            and self.playback.locked_point is None
        )
        self.history_panel.setVisible(
            self._history_visible_before_fullscreen
            and self.playback.locked_point is None
        )
        self.composer_panel.setVisible(
            composer_visible
            and (
                self.playback.locked_point is not None
                or self._composer_saved_record_id is not None
            )
        )
        self.fullscreen_button.setText("进入全屏")
        QTimer.singleShot(0, self._restore_normal_video_surface)

    def _restore_normal_video_surface(self) -> None:
        if self.isFullScreen():
            return
        self.root_layout.activate()
        self.body_layout.activate()
        self.content_layout.activate()
        self.video.updateGeometry()
        self.video.update()
        self.video.repaint()
        video_window = self.video.windowHandle()
        if video_window is not None:
            video_window.requestUpdate()

    def _set_composer_fullscreen_card(self, active: bool) -> None:
        active = bool(active and self.isFullScreen())
        self.fullscreen_composer_gap.setVisible(active)
        self.composer_panel.setProperty("fullscreenCard", active)
        self.composer_panel.style().unpolish(self.composer_panel)
        self.composer_panel.style().polish(self.composer_panel)
        self.composer_panel.update()
        if self.isFullScreen():
            QTimer.singleShot(0, self._position_video_overlays)

    def _toggle_playlist(self, visible: bool) -> None:
        if visible and self.playback.locked_point is not None:
            self.playlist_toggle_button.blockSignals(True)
            self.playlist_toggle_button.setChecked(False)
            self.playlist_toggle_button.blockSignals(False)
            return
        if visible:
            if self.history_button.isChecked():
                self.history_button.setChecked(False)
            if self.composer_panel.isVisible():
                self._hide_composer_panel(reset=True)
        self.playlist_panel.setVisible(visible)
        QTimer.singleShot(0, self._restore_normal_video_surface)
        self.playlist_toggle_button.setText(
            "收起列表" if visible else "播放列表"
        )

    def _toggle_history(self, visible: bool) -> None:
        if visible and self.playback.locked_point is not None:
            self.history_button.blockSignals(True)
            self.history_button.setChecked(False)
            self.history_button.blockSignals(False)
            return
        if visible:
            if self.playlist_toggle_button.isChecked():
                self.playlist_toggle_button.setChecked(False)
            self.screenshot_groups.set_tab(False)
            self._show_thought_feed()
            self._refresh_history()
        else:
            self._remember_history_draft()
            self._hide_composer_panel(reset=False)

    def _show_thought_feed(self) -> None:
        self.composer_title.setText("想法和截图")
        for widget in (self.saved_banner, self.saved_frame_label, self.composer_stack,
                       self.voice_mode_button, self.text_mode_button, self.save_record_button,
                       self.composer_status_label, self.follow_up_panel, self.locked_point_label):
            widget.hide()
        self.cancel_lock_button.setText("关闭")
        self.cancel_lock_button.setEnabled(True)
        self.screenshot_groups.toolbar.show()
        self.thought_feed.show()
        self.history_export_button.show()
        self.composer_panel.show()
        self._set_composer_fullscreen_card(True)
        self._refresh_thought_feed()

    def _refresh_thought_feed(self) -> None:
        course_id = self._current_course_id()
        if course_id != self._feed_course_id:
            self._remember_history_draft()
            self.history_inline_editor.setParent(self.history_panel)
            self.history_inline_editor.hide()
            for card, *_ in self._feed_cards.values():
                self.thought_feed_layout.removeWidget(card)
                card.deleteLater()
            self._feed_cards.clear()
            self.screenshot_groups.reset()
            self._feed_audio_controls.clear()
            self._feed_course_id = course_id
        if course_id is None:
            self.feed_empty_label.show()
            return
        records = self.capture.list_records(course_id)
        active_ids = {record.reflection_id for record in records}
        for removed_id in set(self._feed_cards) - active_ids:
            self._feed_audio_controls.pop(removed_id, None)
            card = self._feed_cards.pop(removed_id)[0]
            if self.history_inline_editor.parentWidget() is card:
                self.history_inline_editor.setParent(self.history_panel)
                self.history_inline_editor.hide()
            self.thought_feed_layout.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.feed_empty_label.setVisible(not records)
        for record in reversed(records):
            rid = record.reflection_id
            if rid not in self._feed_cards and record.mode == "screenshot":
                self._feed_cards[rid] = build_screenshot_card(self, record, _format_timestamp(record.position_ms))
                self.thought_feed_layout.addWidget(self._feed_cards[rid][0])
            if rid not in self._feed_cards:
                card = QFrame(self.thought_feed)
                card.setStyleSheet("QFrame#thoughtCard {border: 1px solid #d7dee8; border-radius: 8px; background: white;}")
                card.setObjectName("thoughtCard")
                layout = QVBoxLayout(card)
                heading = QLabel(f"{_format_timestamp(record.position_ms)} · " +
                                 {"voice": "语音想法", "text": "文字想法", "screenshot": "操作截图"}[record.mode])
                heading.setObjectName("sectionLabel")
                color = {"voice": "#1d4ed8", "screenshot": "#a54b0b", "text": "#475569"}[record.mode]
                heading.setStyleSheet(f"color: {color}; font-weight: 700;")
                heading.setWordWrap(True)
                body = CollapsibleThoughtText(card)
                state = QLabel()
                state.setWordWrap(True)
                state.setObjectName("secondaryLabel")
                heading_row = QHBoxLayout()
                type_icon = QLabel(card)
                icon = (_microphone_icon(color) if record.mode == "voice" else
                        screenshot_icon() if record.mode == "screenshot" else
                        self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon))
                type_icon.setPixmap(icon.pixmap(22, 22))
                type_icon.setFixedSize(22, 22)
                heading_row.addWidget(type_icon)
                heading_row.addWidget(heading, 1)
                delete_button = QPushButton("删除")
                delete_button.setObjectName("inlineAction")
                delete_button.setToolTip("删除这一条想法")
                delete_button.clicked.connect(lambda checked=False, key=rid: self._delete_feed_record(key))
                heading_row.addWidget(delete_button)
                layout.addLayout(heading_row)
                layout.addWidget(body)
                layout.addWidget(body.toggle_button, 0, Qt.AlignmentFlag.AlignLeft)
                layout.addWidget(state)
                actions = QHBoxLayout()
                actions.setSpacing(4)
                if record.frame_path is not None:
                    # Thumbnail loading calls show(); it must already belong to
                    # the card or Qt briefly opens it as a standalone window.
                    frame = PreviewLabel(card)
                    frame.setObjectName("frameThumbnail")
                    frame.setAlignment(Qt.AlignmentFlag.AlignLeft)
                    layout.addWidget(frame)
                    self._set_frame_thumbnail(frame, record.frame_path, QSize(250, 160))
                    frame.setToolTip("此处为缩略预览；点击画笔标注，以原尺寸查看小字。")
                    markup = self.capture.frame_markup(rid)
                    if markup is not None:
                        self._set_frame_thumbnail(frame, markup[0], QSize(250, 160))
                    annotate = QPushButton("画笔标注", card)
                    annotate.setIcon(pen_icon())
                    annotate.setIconSize(QSize(14, 14))
                    annotate.clicked.connect(lambda checked=False, key=rid: self._annotate_frame(key))
                    actions.addWidget(annotate)
                if record.audio_path is not None:
                    play = QPushButton("试听")
                    play.clicked.connect(lambda checked=False, path=record.audio_path: self._play_feed_audio(path))
                    stop = QPushButton("停止")
                    stop.clicked.connect(self._stop_audio_preview)
                    actions.addWidget(play)
                    actions.addWidget(stop)
                edit = QPushButton("保存", card)
                edit.setObjectName("saveThoughtSupplement")
                edit.clicked.connect(lambda checked=False, key=rid: self._save_feed_supplement(key))
                actions.addWidget(edit)
                for index in range(actions.count()):
                    button = actions.itemAt(index).widget()
                    button.setStyleSheet("QPushButton {font-size: 12px; padding: 5px 3px; min-height: 22px; border-radius: 6px;}")
                layout.addLayout(actions)
                if record.audio_path is not None:
                    slider = QSlider(Qt.Orientation.Horizontal, card)
                    slider.setAccessibleName("录音播放进度")
                    slider.setEnabled(False)
                    duration = 0
                    try:
                        with wave.open(str(record.audio_path), "rb") as audio:
                            duration = round(audio.getnframes() * 1000 / audio.getframerate())
                    except (OSError, EOFError, wave.Error):
                        pass  # The preview backend will report unreadable recordings.
                    slider.setRange(0, duration)
                    clock_label = QLabel(f"00:00 / {_format_time(duration)}", card)
                    slider.sliderMoved.connect(
                        lambda value, path=record.audio_path: self._seek_feed_audio(path, value))
                    layout.addWidget(slider)
                    layout.addWidget(clock_label)
                    self._feed_audio_controls[rid] = (record.audio_path, slider, clock_label)
                supplement = QTextEdit(card)
                supplement.setObjectName("thoughtSupplement")
                supplement.setAcceptRichText(False)
                supplement.setPlaceholderText("在这里补充想法，填写后点击保存…")
                supplement.setAccessibleName("补充想法")
                supplement.setFixedHeight(supplement.fontMetrics().lineSpacing() * 3 + 24)
                layout.addWidget(supplement)
                footer = QHBoxLayout()
                expand = QPushButton("展开", card)
                expand.setObjectName("inlineAction")
                expand.setCheckable(True)
                expand.toggled.connect(lambda checked, field=supplement, button=expand:
                    (field.setFixedHeight(field.fontMetrics().lineSpacing() * (10 if checked else 3) + 24),
                     button.setText("收起" if checked else "展开")))
                footer.addWidget(expand)
                analyze = QPushButton("AI 分析", card)
                analyze.setObjectName("openAgentAnalysis")
                analyze.clicked.connect(lambda checked=False, key=rid: self._open_analysis(key))
                footer.addWidget(analyze)
                saved_status = QLabel(card)
                saved_status.setObjectName("supplementSaveStatus")
                saved_status.setWordWrap(True)
                footer.addWidget(saved_status, 1)
                layout.addLayout(footer)
                if record.audio_path is not None:
                    retry = QPushButton("重新转写", card)
                    retry.setObjectName("feedTranscriptionAction")
                    retry.setStyleSheet("QPushButton {font-size: 12px; padding: 3px; min-height: 20px;}")
                    retry.clicked.connect(lambda checked=False, key=rid: self._transcribe_feed_record(key))
                    layout.insertWidget(4, retry)
                self.thought_feed_layout.addWidget(card)
                self._feed_cards[rid] = (card, body, state)
            card, body, state = self._feed_cards[rid]
            if record.mode == "screenshot":
                body.sync(record)
                card.setEnabled(self.playback.locked_point is None)
                continue
            active_transcription = False
            transcript = record.raw_transcript or ""
            status = "已保存"
            if record.audio_path is not None:
                status = "录音已保存 · 本地转写未配置" if self.transcription is None else "录音已保存 · 尚未转写"
                if self.transcription is not None:
                    try:
                        attempts = self.transcription.attempts(rid)
                        if attempts:
                            latest = attempts[-1]
                            active_transcription = latest.is_active
                            transcript = next((a.raw_transcript for a in reversed(attempts) if a.raw_transcript is not None), transcript)
                            status = {"queued": "等待转写…", "running": "正在转写…", "succeeded": "转写完成", "failed": "转写失败，可展开重试", "cancelled": "转写已取消", "interrupted": "转写中断，可展开重试", "cancel_requested": "正在取消转写"}.get(latest.status, latest.status)
                            if latest.failure_message:
                                status += "：" + latest.failure_message
                    except Exception:
                        status = "暂时无法读取转写状态，录音仍已保存"
            retry = card.findChild(QPushButton, "feedTranscriptionAction")
            if retry is not None:
                retry.setEnabled(self.transcription is not None and not active_transcription)
                retry.setText("转写中…" if active_transcription else "重新转写" if transcript else "转成文字")
            text = record.learner_revisions[-1] if record.learner_revisions else (record.primary_text or transcript)
            additions = (*record.supplement_texts, *record.follow_up_notes)
            if additions:
                text += "\n\n补充：\n" + "\n".join(additions)
            text = text or ("截图已保存，可稍后补充动作说明和想法。" if record.mode == "screenshot"
                            else "文字将在转写完成后自动显示在这里。")
            if record.learner_revisions:
                status = "已人工修正 · 原始录音保留"
            if body.text() != text:
                body.setText(text)
            state.setText(status)
            if rid in self._transcription_action_errors:
                state.setText(self._transcription_action_errors[rid])
            card.setEnabled(self.playback.locked_point is None)
        self.screenshot_groups.sync(records)

    def _transcribe_feed_record(self, reflection_id: str) -> None:
        self._refresh_history(selected_id=reflection_id)
        self._run_history_transcription_action()

    def _save_feed_supplement(self, reflection_id: str) -> None:
        card = self._feed_cards[reflection_id][0]
        field = card.findChild(QTextEdit, "thoughtSupplement")
        status = card.findChild(QLabel, "supplementSaveStatus")
        body = field.toPlainText().strip()
        if not body or self.playback.locked_point is not None:
            return
        try:
            self.capture.append_follow_up(reflection_id, body)
        except Exception as error:
            status.setText(f"保存失败：{error}")
            return
        position = self.composer_scroll.verticalScrollBar().value()
        field.clear()
        status.setText("已保存，可继续补充")
        self._refresh_thought_feed()
        QTimer.singleShot(0, lambda: self.composer_scroll.verticalScrollBar().setValue(position))

    def _annotate_frame(self, reflection_id: str) -> None:
        from recallframe.ui.frame_markup import FrameMarkupDialog
        if self.playback.locked_point is not None:
            return
        course_id = self._current_course_id()
        if course_id is None:
            return
        try:
            record = self.capture.record(course_id, reflection_id)
            if record.frame_path is None:
                return
            self.playback.pause()
            markup = self.capture.frame_markup(reflection_id)
            dialog = FrameMarkupDialog(record.frame_path, markup[1] if markup else [],
                lambda png, strokes: self.capture.save_frame_markup(reflection_id, png, strokes), self)
            if dialog.exec() == dialog.DialogCode.Accepted:
                latest = self.capture.frame_markup(reflection_id)
                frame = self._feed_cards[reflection_id][0].findChild(QLabel, "frameThumbnail")
                self._set_frame_thumbnail(frame, latest[0], QSize(250, 160))
                self._set_status("截图标注已保存，原始截图保留。")
            dialog.deleteLater()
        except Exception as error:
            self._show_operation_error("标注失败", error)

    def _play_feed_audio(self, path: Path) -> None:
        if self._load_audio_preview(path, context="feed"):
            self.audio_preview.play()

    def _seek_feed_audio(self, path: Path, position_ms: int) -> None:
        if path != self._preview_path:
            return
        self.audio_preview.seek(position_ms)
        self._sync_preview_controls(position_ms=position_ms)

    def _delete_feed_record(self, reflection_id: str) -> None:
        course_id = self._current_course_id()
        if course_id is None or self.playback.locked_point is not None:
            return
        answer = QMessageBox.question(
            self, "删除这条想法",
            "确定删除这条想法？删除后将不再显示或导出这条记录。\n"
            "原始录音和截图会保留在本机，不影响其他想法或课程视频。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            record = self.capture.record(course_id, reflection_id)
            if self.transcription is not None:
                for attempt in self.transcription.attempts(reflection_id):
                    if attempt.is_active:
                        self.transcription.cancel(attempt.id)
            self.capture.delete_record(course_id, reflection_id)
        except Exception as error:
            self._show_operation_error("删除失败", error)
            return
        if self._preview_path == record.audio_path:
            self._stop_audio_preview(clear=True)
        self._history_drafts.pop(reflection_id, None)
        if self._history_editor_id == reflection_id:
            self._history_editor_id = None
        if self._composer_saved_record_id == reflection_id:
            self._composer_saved_record_id = None
            self._saved_transcription_polling = False
        scroll_position = self.composer_scroll.verticalScrollBar().value()
        self._refresh_history()
        QTimer.singleShot(0, lambda: self.composer_scroll.verticalScrollBar().setValue(scroll_position))
        self._set_status("已删除这条想法。")

    def _open_analysis(self, reflection_id: str) -> None:
        self._refresh_history(selected_id=reflection_id)
        record = self._selected_history_record()
        if record is None or record.reflection_id != reflection_id:
            return
        self._history_selection_changed(self.history_list.currentRow())
        self.analysis_dialog.layout().addWidget(self.history_detail_status)
        self.history_detail_status.show()
        ready = self.history_ai_run_button.isEnabled()
        self.history_understanding_toggle.setChecked(not ready)
        self.history_ai_toggle.setChecked(ready)
        self.analysis_dialog.open()

    def _restore_analysis_status(self, _result: int) -> None:
        self.history_inline_editor.layout().addWidget(self.history_detail_status)
        self.history_detail_status.show()

    def _edit_feed_record(self, reflection_id: str) -> None:
        if self._history_editor_id == reflection_id and self.history_inline_editor.isVisible():
            self._remember_history_draft()
            self.history_inline_editor.hide()
            return
        self._refresh_history(selected_id=reflection_id)
        self._history_selection_changed(self.history_list.currentRow())
        card = self._feed_cards[reflection_id][0]
        card.layout().addWidget(self.history_inline_editor)
        self.history_inline_editor.show()
        self.composer_scroll.ensureWidgetVisible(self.history_inline_editor)

    def _current_course_id(self) -> str | None:
        source_id = self.playback.video_source_id
        if source_id is None:
            return None
        return self._course_by_source_id.get(source_id)

    def _sync_transport_button_sizes(self) -> None:
        for button in self.transport_buttons:
            button.ensurePolished()
        width = max(button.sizeHint().width() for button in self.transport_buttons)
        height = max(button.sizeHint().height() for button in self.transport_buttons)
        for button in self.transport_buttons:
            button.setFixedSize(width, height)

    def _refresh_history(self, selected_id: str | None = None) -> None:
        self._remember_history_draft()
        course_id = self._current_course_id()
        self.history_list.blockSignals(True)
        self.history_list.clear()
        self._history_records.clear()
        selected_row = -1
        if course_id is not None:
            for record in self.capture.list_records(course_id):
                self._history_records[record.reflection_id] = record
                content = record.primary_text or (
                    record.supplement_texts[0]
                    if record.supplement_texts
                    else ("待补充动作说明" if record.mode == "screenshot" else "原始录音")
                )
                excerpt = " ".join(content.split())
                if len(excerpt) > 28:
                    excerpt = f"{excerpt[:28]}…"
                kind = {"voice": "语音", "text": "文字", "screenshot": "操作截图"}[record.mode]
                item = QListWidgetItem(
                    f"{_format_timestamp(record.position_ms)} · {kind}\n{excerpt}"
                )
                item.setData(Qt.ItemDataRole.UserRole, record.reflection_id)
                self.history_list.addItem(item)
                if record.reflection_id == selected_id:
                    selected_row = self.history_list.count() - 1
        count = self.history_list.count()
        self._resize_history_list_for_five_items()
        self.history_button.setText(
            f"想法和截图 · {count}" if count else "想法和截图"
        )
        self._sync_transport_button_sizes()
        if count:
            self.history_list.setCurrentRow(
                selected_row if selected_row >= 0 else 0
            )
        self.history_list.blockSignals(False)
        self._refresh_thought_feed()
        if count and (self.composer_panel.isVisible() or self.history_panel.isVisible()):
            self._history_selection_changed(self.history_list.currentRow())
        elif not count:
            self._clear_history_detail()

    def _resize_history_list_for_five_items(self) -> None:
        measured_rows = [
            self.history_list.sizeHintForRow(row)
            for row in range(
                min(self.history_list.count(), HISTORY_VISIBLE_ITEM_TARGET)
            )
        ]
        fallback_height = max(
            36,
            self.history_list.fontMetrics().lineSpacing() * 2 + 8,
        )
        row_height = max(measured_rows, default=fallback_height)
        target_height = (
            self.history_list.frameWidth() * 2
            + row_height * HISTORY_VISIBLE_ITEM_TARGET
            + 2
        )
        self.history_list.setFixedHeight(target_height)

    def _history_selection_changed(self, _row: int) -> None:
        self._remember_history_draft()
        item = self.history_list.currentItem()
        if item is None:
            self._clear_history_detail()
            return
        reflection_id = str(item.data(Qt.ItemDataRole.UserRole))
        record = self._history_records.get(reflection_id)
        if record is None:
            self._clear_history_detail()
            return
        self._stop_audio_preview(clear=True)
        self.history_detail_point.setText(
            f"视频时间点 {_format_timestamp(record.position_ms)} · "
            + {"voice": "语音", "text": "文字", "screenshot": "操作截图"}[record.mode]
        )
        self._set_frame_thumbnail(
            self.history_frame_label,
            record.frame_path,
            QSize(145, 86),
        )
        self.history_frame_section_label.setVisible(
            not self.history_frame_label.isHidden()
        )
        self._history_machine_transcript = record.raw_transcript
        if record.audio_path is not None:
            self._load_audio_preview(record.audio_path, context="history")
            self.history_audio_section_label.show()
            self._refresh_transcription_detail(record)
        else:
            self.history_audio_section_label.hide()
            self.history_audio_panel.hide()
            self.history_transcription_panel.hide()
            self.history_transcript_note.clear()
            self.history_transcription_action_button.hide()
            self._history_transcription_action = None
            self._history_transcription_attempts = ()
            self._render_history_record_text(record)
        self._refresh_history_understanding(record)
        self._refresh_history_ai(record)
        self._reset_history_entry_editor()
        self._history_editor_id = reflection_id
        draft = self._history_drafts.get(reflection_id)
        if draft is not None:
            mode, body, explanation, application, question = draft
            self._history_entry_mode = mode
            if mode == "revision":
                self.history_supplement_label.setText("修正转录")
                self.history_revision_button.setText("取消修正")
            self.history_supplement_text.setPlainText(body)
            self.history_understanding_explanation_text.setPlainText(explanation)
            self.history_understanding_application_text.setPlainText(application)
            self.history_understanding_question_text.setPlainText(question)
            self._update_history_entry_action()
        self.history_detail_status.clear()
        self.history_detail_status.setStyleSheet("")

    def _remember_history_draft(self) -> None:
        if self._history_editor_id is None:
            return
        self._history_drafts[self._history_editor_id] = (
            self._history_entry_mode,
            self.history_supplement_text.toPlainText(),
            self.history_understanding_explanation_text.toPlainText(),
            self.history_understanding_application_text.toPlainText(),
            self.history_understanding_question_text.toPlainText(),
        )

    def _render_history_record_text(self, record: CaptureRecord) -> None:
        supplements = (*record.supplement_texts, *record.follow_up_notes)
        if record.audio_path is not None:
            transcript = (
                record.learner_revisions[-1]
                if record.learner_revisions
                else (
                    self._history_machine_transcript
                    or record.raw_transcript
                    or ""
                )
            )
            self.history_record_text_label.setText(
                "音频转录的文字记录"
                + (" · 已人工修正" if record.learner_revisions else "")
            )
            self.history_record_text.setPlaceholderText("还没有转成文字。")
            self.history_revision_button.setVisible(bool(transcript))
            parts = [transcript] if transcript else []
        else:
            self.history_record_text_label.setText("我的文字记录")
            self.history_record_text.setPlaceholderText("这条记录没有文字内容。")
            self.history_revision_button.hide()
            parts = [record.primary_text] if record.primary_text else []
        if supplements:
            parts.append(
                "已补充\n"
                + "\n".join(
                    f"{index}. {body}"
                    for index, body in enumerate(supplements, start=1)
                )
            )
        self.history_record_text.setPlainText("\n\n".join(parts))

    def _reset_history_entry_editor(self) -> None:
        self._history_entry_mode = "follow_up"
        record = self._selected_history_record()
        screenshot = record is not None and record.mode == "screenshot"
        self.history_supplement_label.setText("动作说明与想法" if screenshot else "需要补充")
        self.history_supplement_text.setPlaceholderText(
            "这一步做了什么？操作要点是什么？还想记录什么？" if screenshot else "补充现在的新想法……")
        self.history_supplement_text.clear()
        self.history_revision_button.setText("修正转录")
        self._update_history_entry_action()

    def _selected_history_record(self) -> CaptureRecord | None:
        item = self.history_list.currentItem()
        if item is None:
            return None
        return self._history_records.get(str(item.data(Qt.ItemDataRole.UserRole)))

    @staticmethod
    def _format_understanding_snapshot(snapshot) -> str:
        return "\n".join(
            (
                f"我目前的理解：{snapshot.explanation or '—'}",
                f"我可以怎么用：{snapshot.application_idea or '—'}",
                f"我还不明白什么：{snapshot.question or '—'}",
            )
        )

    def _refresh_history_understanding(self, record: CaptureRecord) -> None:
        snapshots = record.understanding_snapshots
        count = len(snapshots)
        self.history_understanding_toggle.setText(f"理解卡片 · {count}")
        self.history_understanding_latest.setPlainText(
            ""
            if not snapshots
            else "最新快照\n" + self._format_understanding_snapshot(snapshots[-1])
        )
        older = snapshots[:-1]
        self.history_understanding_history_toggle.setText(
            f"查看以前 {len(older)} 版"
        )
        self.history_understanding_history_toggle.setVisible(bool(older))
        if not older:
            self.history_understanding_history_toggle.setChecked(False)
        self.history_understanding_history.setPlainText(
            "\n\n".join(
                f"第{index}版\n{self._format_understanding_snapshot(snapshot)}"
                for index, snapshot in enumerate(older, start=1)
            )
        )
        for editor in (
            self.history_understanding_explanation_text,
            self.history_understanding_application_text,
            self.history_understanding_question_text,
        ):
            editor.clear()
        self.history_understanding_explanation_button.setChecked(True)
        self.history_understanding_stack.setCurrentIndex(0)
        self._update_history_understanding_action()

    def _update_history_understanding_action(self) -> None:
        if not hasattr(self, "history_save_understanding_button"):
            return
        has_content = any(
            editor.toPlainText().strip()
            for editor in (
                self.history_understanding_explanation_text,
                self.history_understanding_application_text,
                self.history_understanding_question_text,
            )
        )
        self.history_save_understanding_button.setEnabled(
            self._selected_history_record() is not None and has_content
        )

    def _save_history_understanding_snapshot(self) -> None:
        record = self._selected_history_record()
        if record is None:
            return
        values = (
            self.history_understanding_explanation_text.toPlainText().strip(),
            self.history_understanding_application_text.toPlainText().strip(),
            self.history_understanding_question_text.toPlainText().strip(),
        )
        if not any(values):
            return
        try:
            self.capture.append_understanding_snapshot(
                record.reflection_id,
                explanation=values[0],
                application_idea=values[1],
                question=values[2],
            )
        except Exception as error:
            self.history_detail_status.setText(
                f"理解卡片保存失败：{str(error) or error.__class__.__name__}"
            )
            self.history_detail_status.setStyleSheet(
                "color: #b42318; font-weight: 600;"
            )
            return
        for editor in (self.history_understanding_explanation_text,
                       self.history_understanding_application_text,
                       self.history_understanding_question_text):
            editor.clear()
        self._refresh_history(selected_id=record.reflection_id)
        self.history_understanding_toggle.setChecked(True)
        if self.analysis_dialog.isVisible() and self.history_ai_run_button.isEnabled():
            self.history_understanding_toggle.setChecked(False)
            self.history_ai_toggle.setChecked(True)
        self.history_detail_status.setText(
            "理解卡片已追加保存；原始记录和以前的快照没有被修改。"
        )
        self.history_detail_status.setStyleSheet("")

    def _refresh_history_ai(self, record: CaptureRecord) -> None:
        if self.agent_analysis is None:
            self.history_ai_toggle.setText("AI 分析 · 0")
            self.history_ai_grounding.setText(
                "AI 分析文件夹服务未配置；不会调用模型或上传内容。"
            )
            self.history_ai_grounding.setStyleSheet("")
            self.history_ai_preview.clear()
            self.history_ai_latest.clear()
            self.history_ai_history_toggle.hide()
            self.history_ai_history.clear()
            self.history_ai_include_frame.setChecked(False)
            self.history_ai_include_frame.setEnabled(False)
            self.history_ai_run_button.setText("AI 分析服务未配置")
            self.history_ai_run_button.setEnabled(False)
            self.history_ai_import_button.setEnabled(False)
            return

        notes = self.agent_analysis.results(record.reflection_id)
        self.history_ai_toggle.setText(f"AI 分析 · {len(notes)}")
        self.history_ai_latest.setPlainText(
            ""
            if not notes
            else (
                f"来源：{self._agent_result_source(notes[-1])}\n"
                f"{notes[-1].body}"
            )
        )
        older = notes[:-1]
        self.history_ai_history_toggle.setText(f"查看以前 {len(older)} 条")
        self.history_ai_history_toggle.setVisible(bool(older))
        if not older:
            self.history_ai_history_toggle.setChecked(False)
        self.history_ai_history.setPlainText(
            "\n\n".join(
                f"第{index}条 · {self._agent_result_source(note)}\n{note.body}"
                for index, note in enumerate(older, start=1)
            )
        )
        try:
            preview = self.agent_analysis.prepare(record.reflection_id)
        except Exception as error:
            self.history_ai_grounding.setText(
                "暂时不能准备 AI 分析材料："
                f"{str(error) or error.__class__.__name__}"
            )
            self.history_ai_grounding.setStyleSheet(
                "color: #b54708; font-weight: 600;"
            )
            self.history_ai_preview.clear()
            self.history_ai_include_frame.setChecked(False)
            self.history_ai_include_frame.setEnabled(False)
            self.history_ai_run_button.setText("证据尚未就绪")
            self.history_ai_run_button.setEnabled(False)
            self.history_ai_import_button.setEnabled(False)
            return
        grounding_message = (
            "课程依据：已包含教师文字证据。"
            if preview.course_grounding == "grounded"
            else (
                "课程依据：DATA_GAP。只能比较内部一致性，不能判断课程正确性。"
            )
        )
        self.history_ai_grounding.setText(grounding_message)
        self.history_ai_grounding.setStyleSheet(
            "" if preview.course_grounding == "grounded"
            else "color: #b54708; font-weight: 600;"
        )
        self.history_ai_preview.setPlainText(
            "\n".join(
                (
                    f"学习者输入：{preview.learner_input_kind}",
                    f"补充文字：{len(preview.typed_supplements)} 条",
                    f"理解卡片历史：{len(preview.understanding_snapshots)} 版",
                    "只在你选择的位置新建分析包；程序不会调用模型。",
                    "明确排除原始录音、完整视频、绝对路径、账户信息和密钥。",
                )
            )
        )
        has_frame = preview.course_frame_path is not None
        self.history_ai_include_frame.setEnabled(has_frame)
        self.history_ai_include_frame.setChecked(has_frame)
        self.history_ai_include_frame.setText(
            "包含这条记录的课程帧" if has_frame else "这条记录没有可用课程帧"
        )
        self.history_ai_run_button.setText("准备 AI 分析材料")
        self.history_ai_run_button.setEnabled(True)
        self.history_ai_import_button.setEnabled(True)

    @staticmethod
    def _agent_result_source(note) -> str:
        source = (
            "手动文件夹工作流"
            if note.source == "manual-folder-workflow"
            else note.source
        )
        model = "模型未记录" if note.model == "unrecorded" else note.model
        return f"{source} / {model}"

    def _export_course_reflections(self) -> None:
        course_id = self._current_course_id()
        if course_id is None:
            return
        target, _ = QFileDialog.getSaveFileName(
            self, "导出本课程全部已保存想法", "忆帧-想法记录.zip", "ZIP 压缩包 (*.zip)")
        if not target:
            return
        if not target.lower().endswith(".zip"):
            target += ".zip"
            if Path(target).exists() and QMessageBox.question(
                self, "替换已有导出", "该 ZIP 文件已存在，是否替换？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        try:
            result = run_file_job(self, "正在打包已保存的想法…", lambda progress, cancelled:
                self.capture.export_course(course_id, target, progress=progress,
                                           cancelled=cancelled, overwrite=True))
        except InspectionCancelled:
            self.history_detail_status.setText("已取消导出。")
            return
        except Exception as error:
            self._show_operation_error("导出失败", error)
            return
        self.history_detail_status.setText(f"已导出 {result.record_count} 条想法：{result.path}")
        message = QMessageBox(self)
        message.setWindowTitle("想法已导出")
        message.setText(f"已导出 {result.record_count} 条想法。\n{result.path}\n\n解压后打开“想法记录.html”，即可阅读、看图和听录音。")
        if result.warnings:
            message.setInformativeText("部分内容尚未完成或缺失，详见压缩包中的导出提示。")
            message.setDetailedText("\n".join(result.warnings))
        open_folder = message.addButton("打开所在文件夹", QMessageBox.ButtonRole.ActionRole)
        message.addButton("完成", QMessageBox.ButtonRole.AcceptRole)
        message.exec()
        if message.clickedButton() == open_folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(result.path.parent)))

    def _export_history_agent_package(self) -> None:
        record = self._selected_history_record()
        if record is None or self.agent_analysis is None:
            return
        selected_parent = QFileDialog.getExistingDirectory(
            self,
            "选择保存 AI 分析包的位置",
            "",
            QFileDialog.Option.ShowDirsOnly,
        )
        if not selected_parent:
            return
        try:
            package = self.agent_analysis.export_package(
                record.reflection_id,
                Path(selected_parent),
                include_frame=self.history_ai_include_frame.isChecked(),
            )
        except Exception as error:
            self.history_detail_status.setText(
                f"分析包创建失败：{str(error) or error.__class__.__name__}"
            )
            self.history_detail_status.setStyleSheet(
                "color: #b42318; font-weight: 600;"
            )
            return
        self.history_ai_toggle.setChecked(True)
        self.history_detail_status.setText(
            f"AI 分析包已创建：{package.path}。请让 AI Agent 阅读「分析任务.md」，将结果保存为「输出/分析结果.md」。"
        )
        self.history_detail_status.setStyleSheet("")

    def _import_history_agent_result(self) -> None:
        record = self._selected_history_record()
        if record is None or self.agent_analysis is None:
            return
        result_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 AI 分析结果",
            "",
            "分析结果 (*.md)",
        )
        if not result_path:
            return
        try:
            self.agent_analysis.import_result(record.reflection_id, Path(result_path))
        except Exception as error:
            self.history_detail_status.setText(
                f"AI 分析结果导入失败：{str(error) or error.__class__.__name__}"
            )
            self.history_detail_status.setStyleSheet(
                "color: #b42318; font-weight: 600;"
            )
            return
        self._refresh_history(selected_id=record.reflection_id)
        self.history_ai_toggle.setChecked(True)
        self.history_detail_status.setText(
            "AI 分析结果已追加导入；原始记录、理解卡片和以前的结果没有被修改。"
        )
        self.history_detail_status.setStyleSheet("")

    def _refresh_transcription_detail(self, record: CaptureRecord) -> None:
        self._refresh_transcription_detail_state(record)
        error = self._transcription_action_errors.get(record.reflection_id)
        if error:
            self.history_transcript_note.setText(error)
            self.history_transcription_panel.show()

    def _refresh_transcription_detail_state(self, record: CaptureRecord) -> None:
        if record.audio_path is None:
            self.history_transcription_panel.hide()
            self.history_transcription_action_button.hide()
            return
        self._history_transcription_action = None
        # Polling must not hide/disable a pressed button before mouse release.
        if self.transcription is None:
            self.history_transcription_action_button.hide()
            self.history_transcription_action_button.setEnabled(False)
            self._history_transcription_attempts = ()
            self.history_transcript_note.setText(
                "本地转写未配置；不会自动下载模型。"
            )
            self.history_transcription_panel.show()
            self._set_history_machine_transcript(record, record.raw_transcript)
            return
        try:
            attempts = self.transcription.attempts(record.reflection_id)
        except Exception as error:
            self.history_transcription_action_button.hide()
            self.history_transcript_note.setText(
                f"读取转写状态失败：{str(error) or error.__class__.__name__}"
            )
            self.history_transcription_panel.show()
            self._set_history_machine_transcript(record, record.raw_transcript)
            return
        self._history_transcription_attempts = attempts
        if not attempts:
            self.history_transcription_panel.show()
            self.history_transcript_note.setText("还没有转成文字。")
            self._set_history_machine_transcript(record, record.raw_transcript)
            self._history_transcription_action = "start"
            self.history_transcription_action_button.setText("转成文字")
            self.history_transcription_action_button.setEnabled(True)
            self.history_transcription_action_button.show()
            return

        status_labels = {
            "queued": "等待中",
            "running": "转写中",
            "cancel_requested": "正在取消",
            "succeeded": "成功",
            "failed": "失败",
            "cancelled": "已取消",
            "interrupted": "上次运行中断",
        }
        latest = attempts[-1]
        history = "；".join(
            f"第{attempt.attempt_number}次：{status_labels[attempt.status]}"
            for attempt in attempts
        )
        if latest.failure_message:
            history += f"（{latest.failure_message}）"
        self.history_transcript_note.setText(history)
        self.history_transcription_panel.setVisible(latest.status != "succeeded")
        latest_result = next(
            (
                attempt.raw_transcript
                for attempt in reversed(attempts)
                if attempt.raw_transcript is not None
            ),
            record.raw_transcript,
        )
        self._set_history_machine_transcript(record, latest_result)
        if latest.is_active:
            self._history_transcription_action = "cancel"
            self.history_transcription_action_button.setText("取消转写")
        elif latest.can_retry:
            self._history_transcription_action = "retry"
            self.history_transcription_action_button.setText("重新转写")
        if self._history_transcription_action is not None:
            self.history_transcription_action_button.setEnabled(True)
            self.history_transcription_action_button.show()
        else:
            self.history_transcription_action_button.hide()

    def _set_history_machine_transcript(
        self, record: CaptureRecord, transcript: str | None
    ) -> None:
        self._history_machine_transcript = transcript
        self._render_history_record_text(record)

    def _editable_history_transcript(self, record: CaptureRecord) -> str:
        if record.learner_revisions:
            return record.learner_revisions[-1]
        return self._history_machine_transcript or record.raw_transcript or ""

    def _toggle_history_revision_mode(self) -> None:
        record = self._selected_history_record()
        if record is None or record.audio_path is None:
            return
        if self._history_entry_mode == "revision":
            self._reset_history_entry_editor()
            return
        transcript = self._editable_history_transcript(record)
        if not transcript:
            return
        if self.history_supplement_text.toPlainText().strip():
            self.history_detail_status.setText(
                "请先保存或清空当前补充，再修正转录。"
            )
            self.history_detail_status.setStyleSheet("")
            return
        self._history_entry_mode = "revision"
        self.history_supplement_label.setText("修正转录")
        self.history_supplement_text.setPlaceholderText(
            "根据原始录音修改文字……"
        )
        self.history_supplement_text.setPlainText(transcript)
        self.history_supplement_text.selectAll()
        self.history_supplement_text.setFocus()
        self.history_revision_button.setText("取消修正")
        self._update_history_entry_action()

    def _update_history_entry_action(self) -> None:
        record = self._selected_history_record()
        body = self.history_supplement_text.toPlainText().strip()
        enabled = record is not None and bool(body)
        if enabled and self._history_entry_mode == "revision":
            enabled = (
                record.audio_path is not None
                and body != self._editable_history_transcript(record)
            )
        self.history_save_button.setEnabled(enabled)

    def _save_history_entry(self) -> None:
        record = self._selected_history_record()
        if record is None:
            return
        body = self.history_supplement_text.toPlainText().strip()
        if not body:
            return
        is_revision = self._history_entry_mode == "revision"
        try:
            if is_revision:
                self.capture.append_transcript_revision(record.reflection_id, body)
            else:
                self.capture.append_follow_up(record.reflection_id, body)
        except Exception as error:
            action = "转录修正" if is_revision else "补充"
            self.history_detail_status.setText(
                f"{action}保存失败：{str(error) or error.__class__.__name__}"
            )
            self.history_detail_status.setStyleSheet(
                "color: #b42318; font-weight: 600;"
            )
            return
        self._reset_history_entry_editor()
        self._refresh_history(selected_id=record.reflection_id)
        self.history_detail_status.setText(
            (
                "转录修正已保存为新版本；原始录音和机器转写没有被修改。"
                if is_revision
                else "补充已保存；原始记录没有被修改。"
            )
        )
        self.history_detail_status.setStyleSheet("")

    def _run_history_transcription_action(self) -> None:
        actions = {
            "start": self._start_history_transcription,
            "cancel": self._cancel_history_transcription,
            "retry": self._retry_history_transcription,
        }
        action = actions.get(self._history_transcription_action or "")
        if action is not None:
            action()

    def _start_history_transcription(self) -> None:
        record = self._selected_history_record()
        if record is None or record.audio_path is None or self.transcription is None:
            return
        try:
            self.transcription.start(record.reflection_id)
        except Exception as error:
            self._transcription_action_errors[record.reflection_id] = (
                f"开始转写失败：{str(error) or error.__class__.__name__}")
            self._refresh_transcription_detail(record)
            self._refresh_thought_feed()
            return
        self._transcription_action_errors.pop(record.reflection_id, None)
        self._refresh_transcription_detail(record)

    def _cancel_history_transcription(self) -> None:
        record = self._selected_history_record()
        if (
            record is None
            or self.transcription is None
            or not self._history_transcription_attempts
        ):
            return
        try:
            self.transcription.cancel(self._history_transcription_attempts[-1].id)
        except Exception as error:
            self._transcription_action_errors[record.reflection_id] = (
                f"取消转写失败：{str(error) or error.__class__.__name__}")
            self._refresh_transcription_detail(record)
            return
        self._transcription_action_errors.pop(record.reflection_id, None)
        self._refresh_transcription_detail(record)

    def _retry_history_transcription(self) -> None:
        record = self._selected_history_record()
        if record is None or self.transcription is None:
            return
        try:
            self.transcription.retry(record.reflection_id)
        except Exception as error:
            self._transcription_action_errors[record.reflection_id] = (
                f"重试失败：{str(error) or error.__class__.__name__}")
            self._refresh_transcription_detail(record)
            return
        self._transcription_action_errors.pop(record.reflection_id, None)
        self._refresh_transcription_detail(record)

    def _poll_transcription(self) -> None:
        if (
            self.composer_panel.isVisible()
            and self._composer_saved_record_id is not None
            and self._saved_transcription_polling
        ):
            self._refresh_saved_transcription_status()
        if self.composer_panel.isVisible() and monotonic() - self._feed_polled_at > 0.5:
            self._feed_polled_at = monotonic()
            self._refresh_thought_feed()
        if self.history_inline_editor.isVisible() or self.history_panel.isVisible():
            record = self._selected_history_record()
            if record is not None and record.audio_path is not None:
                self._refresh_transcription_detail(record)
        if (
            self._close_pending
            and self.transcription is not None
            and self.transcription.is_idle()
        ):
            self.transcription.finish_shutdown()
            self._finish_pending_close()

    def _clear_history_detail(self) -> None:
        self._remember_history_draft()
        self._history_editor_id = None
        self._stop_audio_preview(clear=True)
        self.history_detail_point.setText("还没有保存过想法。")
        self.history_frame_section_label.hide()
        self.history_frame_label.clear()
        self.history_frame_label.hide()
        self.history_audio_section_label.hide()
        self.history_audio_panel.hide()
        self.history_record_text_label.setText("文字记录")
        self.history_record_text.clear()
        self.history_revision_button.hide()
        self.history_transcription_panel.hide()
        self.history_transcript_note.clear()
        self.history_transcription_action_button.hide()
        self._history_transcription_action = None
        self._history_machine_transcript = None
        self._history_transcription_attempts = ()
        self.history_understanding_toggle.setText("理解卡片 · 0")
        self.history_understanding_toggle.setChecked(False)
        self.history_understanding_latest.clear()
        self.history_understanding_history_toggle.setChecked(False)
        self.history_understanding_history_toggle.hide()
        self.history_understanding_history.clear()
        for editor in (
            self.history_understanding_explanation_text,
            self.history_understanding_application_text,
            self.history_understanding_question_text,
        ):
            editor.clear()
        self.history_save_understanding_button.setEnabled(False)
        self.history_ai_toggle.setText("AI 分析 · 0")
        self.history_ai_toggle.setChecked(False)
        self.history_ai_grounding.clear()
        self.history_ai_grounding.setStyleSheet("")
        self.history_ai_preview.clear()
        self.history_ai_latest.clear()
        self.history_ai_history_toggle.setChecked(False)
        self.history_ai_history_toggle.hide()
        self.history_ai_history.clear()
        self.history_ai_include_frame.setChecked(False)
        self.history_ai_include_frame.setEnabled(False)
        self.history_ai_include_frame.setText("包含这条记录的课程帧")
        self.history_ai_run_button.setText("准备 AI 分析材料")
        self.history_ai_run_button.setEnabled(False)
        self.history_ai_import_button.setEnabled(False)
        self._reset_history_entry_editor()
        self.history_detail_status.clear()

    def _show_composer_as_fullscreen_overlay(self) -> None:
        if self.playlist_toggle_button.isChecked():
            self.playlist_toggle_button.setChecked(False)
        if self.history_button.isChecked():
            self.history_button.setChecked(False)
        self.composer_panel.show()
        self._set_composer_fullscreen_card(True)

    def _hide_composer_panel(self, *, reset: bool) -> None:
        self._set_composer_fullscreen_card(False)
        self.composer_panel.hide()
        if self._preview_context in {"composer", "history", "feed"}:
            self._stop_audio_preview(clear=True)
        if reset:
            self._reset_composer_draft()

    def _update_feedback_visibility(self) -> None:
        self.status_label.setVisible(bool(self.status_label.text()))
        self.error_label.setVisible(bool(self.error_label.text()))
        self.feedback_panel.setVisible(
            bool(self.status_label.text() or self.error_label.text())
        )

    def _set_status(self, message: str) -> None:
        self.status_label.setText(message)
        self._update_feedback_visibility()

    def _set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self._update_feedback_visibility()

    def _clear_error(self) -> None:
        self.error_label.clear()
        self._update_feedback_visibility()

    def _refresh_registered(self, selected_id: str | None = None) -> None:
        self.registered.clear()
        self._course_by_source_id.clear()
        selected_row = -1
        for entry in self.library.list_registered_videos():
            self._course_by_source_id[entry.video_source_id] = entry.course_id
            suffix = "缺失" if entry.availability == "missing" else "已登记"
            item = QListWidgetItem(f"{entry.title} — {suffix}")
            item.setData(Qt.ItemDataRole.UserRole, entry.video_source_id)
            item.setToolTip(str(entry.path))
            self.registered.addItem(item)
            if entry.video_source_id == selected_id:
                selected_row = self.registered.count() - 1
        has_items = self.registered.count() > 0
        if has_items:
            self.registered.setCurrentRow(selected_row if selected_row >= 0 else 0)
        if self.playback.video_source_id is None:
            self.empty_state_panel.show()
            self._position_video_overlays()
        self._update_queue_navigation()

    def _register_video(self) -> None:
        path_strings, _ = QFileDialog.getOpenFileNames(
            self, "选择本地视频（可多选）", "", MEDIA_FILTER
        )
        if not path_strings:
            return
        try:
            inspected, failures = run_file_job(
                self, f"正在检查 {len(path_strings)} 个视频；取消将放弃本次导入…",
                lambda progress, cancelled: inspect_video_files(
                    path_strings, progress=progress, cancelled=cancelled))
        except InspectionCancelled:
            self._set_status("已取消导入。")
            return
        except Exception as error:
            self._show_operation_error("登记失败", error)
            return
        registered = []
        for info in inspected:
            try:
                registered.append(self.library.register_inspected_video(info.path.stem, info))
            except Exception as error:
                failures.append((str(info.path), str(error) or error.__class__.__name__))
        if registered:
            self._refresh_registered(registered[0].video_source_id)
        self._clear_error()
        self._set_status(f"已导入 {len(registered)} 个视频" + (f"，失败 {len(failures)} 个。" if failures else "。"))
        if failures:
            message = QMessageBox(self)
            message.setWindowTitle("视频导入结果")
            message.setText(f"已导入 {len(registered)} 个视频，失败 {len(failures)} 个。已成功的文件可以正常播放。")
            message.setDetailedText("\n\n".join(f"{path}\n{reason}" for path, reason in failures))
            message.exec()

    def _relink_selected_video(self) -> None:
        source_id = self._selected_source_id()
        if source_id is None or self.playback.locked_point is not None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "定位原视频文件", "", MEDIA_FILTER)
        if not path:
            return
        try:
            check = run_file_job(self, "正在核对原视频…", lambda progress, cancelled:
                self.library.inspect_relink_candidate(source_id, path,
                    progress=progress, cancelled=cancelled))
            if not check.can_confirm:
                raise ValueError("所选文件内容与原视频不一致，不能重新关联。")
            answer = QMessageBox.question(self, "确认定位文件",
                f"文件内容与原视频一致。将原课程关联到：\n{check.candidate.path}\n保留原有想法和播放位置。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
            run_file_job(self, "正在重新核验并关联…", lambda progress, cancelled:
                self.library.confirm_relink(check, confirmed=True, progress=progress),
                cancellable=False)
        except InspectionCancelled:
            self._set_status("已取消定位。")
            return
        except Exception as error:
            self._show_operation_error("定位失败", error)
            return
        self._refresh_registered(source_id)
        self._set_status("已定位原视频；原有想法和播放位置已保留。")
        self._clear_error()

    def _selected_source_id(self) -> str | None:
        item = self.registered.currentItem()
        value = None if item is None else item.data(Qt.ItemDataRole.UserRole)
        return str(value) if value else None

    def _remove_playlist_entries(self, clear_all: bool) -> None:
        if self.playback.locked_point is not None or getattr(self, "_file_job_running", False):
            return
        selected_id = self._selected_source_id()
        source_ids = ([str(self.registered.item(i).data(Qt.ItemDataRole.UserRole))
                       for i in range(self.registered.count())]
                      if clear_all else ([selected_id] if selected_id else []))
        if not source_ids:
            return
        if clear_all:
            answer = QMessageBox.question(
                self, "清空播放列表",
                f"将从列表移除全部 {len(source_ids)} 个视频。\n原始视频、想法记录和播放进度都会保留。\n重新导入原文件可恢复。确定清空？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        row = self.registered.currentRow()
        closes_current = self.playback.video_source_id in source_ids
        try:
            if closes_current:
                self._remember_history_draft()
                self.playback.close()
                self._disable_playback_controls()
                self._duration_ms = 0
                self._frame_ready_changed(False)
                for slider in (self.position, self.fullscreen_position):
                    slider.setRange(0, 0)
                self.time_label.setText("00:00 / 00:00")
                self.fullscreen_time_label.setText("00:00 / 00:00")
            self.library.remove_from_playlist(source_ids)
        except Exception as error:
            self._update_queue_navigation()
            self._show_operation_error("移除失败", error)
            return
        self._refresh_registered()
        if self.registered.count():
            self.registered.setCurrentRow(min(row, self.registered.count() - 1))
        self._clear_error()
        self._set_status("已清空播放列表。" if clear_all else "已从播放列表移除选中视频。")

    def _update_queue_navigation(self) -> None:
        index = self.registered.currentRow()
        count = self.registered.count()
        unlocked = self.playback.locked_point is None
        self.remove_video_button.setEnabled(unlocked and index >= 0)
        self.clear_playlist_button.setEnabled(unlocked and count > 0)
        self.previous_button.setEnabled(unlocked and index > 0)
        self.next_button.setEnabled(unlocked and 0 <= index < count - 1)
        self.play_pause_button.setEnabled(unlocked and count > 0)
        self.fullscreen_play_pause_button.setEnabled(unlocked and count > 0)
        can_pause = unlocked and self.playback.video_source_id is not None and self._is_playing
        self.pause_button.setEnabled(can_pause)
        self.fullscreen_pause_button.setEnabled(can_pause)

    def _open_previous(self) -> None:
        self._open_queue_index(self.registered.currentRow() - 1)

    def _open_next(self) -> None:
        self._open_queue_index(self.registered.currentRow() + 1)

    def _open_queue_index(self, index: int) -> None:
        if not 0 <= index < self.registered.count():
            return
        self.registered.setCurrentRow(index)
        self._open_selected()

    def _open_selected(self) -> bool:
        source_id = self._selected_source_id()
        if source_id is None:
            return False
        try:
            try:
                saved_position = self.playback.open(source_id)
            except VideoVerificationRequired:
                entry = next(item for item in self.library.list_registered_videos()
                             if item.video_source_id == source_id)
                inspected = run_file_job(self, "正在核验视频内容…", lambda progress, cancelled:
                    inspect_video_file(entry.path, progress=progress, cancelled=cancelled),
                    show_delay_ms=750)
                self.library.accept_verified_source(source_id, inspected)
                saved_position = self.playback.open(source_id)
        except InspectionCancelled:
            self._disable_playback_controls()
            self._update_queue_navigation()
            self._set_status("已取消打开。")
            return False
        except FileNotFoundError:
            self._disable_playback_controls()
            self._refresh_registered(source_id)
            self._show_media_error(
                "已登记的视频文件缺失；请在播放列表中点击“定位原视频文件”。"
            )
            return False
        except Exception as error:
            self._disable_playback_controls()
            self._show_operation_error("打开失败", error)
            return False
        self._clear_error()
        self.empty_state_panel.hide()
        self.history_button.setEnabled(True)
        self._duration_ms = 0
        self.position.setRange(0, 0)
        self.position.setValue(0)
        self.fullscreen_position.setRange(0, 0)
        self.fullscreen_position.setValue(0)
        self.time_label.setText("00:00 / 00:00")
        self.fullscreen_time_label.setText("00:00 / 00:00")
        self._resume_pending = saved_position is not None
        self.locked_point_label.setText("未锁定时间点。")
        if self.history_button.isChecked():
            self.history_button.setChecked(False)
        self._hide_composer_panel(reset=True)
        self._set_status("正在加载媒体…")
        self.play_pause_button.setEnabled(True)
        self.fullscreen_play_pause_button.setEnabled(True)
        self.position.setEnabled(True)
        self.fullscreen_position.setEnabled(True)
        self.rewind_button.setEnabled(False)
        self.forward_button.setEnabled(False)
        self.fullscreen_rewind_button.setEnabled(False)
        self.fullscreen_forward_button.setEnabled(False)
        self.fullscreen_lock_point_button.setEnabled(False)
        self._refresh_history()
        return True

    def _play_selected_video(self) -> None:
        if self.playback.locked_point is not None:
            return
        selected_source_id = self._selected_source_id()
        if (
            selected_source_id is not None
            and selected_source_id != self.playback.video_source_id
        ):
            if not self._open_selected():
                return
        if self.playback.video_source_id is not None:
            self.playback.play()

    def _pause_playback(self) -> None:
        if self.playback.video_source_id is not None and self.playback.locked_point is None:
            self.playback.pause()

    def _play_playlist_item(self, item: QListWidgetItem) -> None:
        if self.playback.locked_point is not None:
            return
        self.registered.setCurrentItem(item)
        self._play_selected_video()

    def _begin_seek(self) -> None:
        self._seeking = True

    def _finish_seek(self) -> None:
        self.playback.seek(self.position.value())
        self._seeking = False

    def _finish_fullscreen_seek(self) -> None:
        target_ms = self.fullscreen_position.value()
        self.playback.seek(target_ms)
        self.position.setValue(target_ms)
        self._seeking = False

    def _seek_relative(self, delta_ms: int) -> None:
        if (
            self.playback.video_source_id is None
            or self.playback.locked_point is not None
            or self._duration_ms <= 0
        ):
            return
        was_playing = self._is_playing
        target_ms = self.playback.seek_relative(
            self.position.value(), delta_ms, self._duration_ms
        )
        if not was_playing:
            self.playback.pause()
        self.position.setValue(target_ms)
        self.fullscreen_position.setValue(target_ms)
        self.time_label.setText(
            f"{_format_time(target_ms)} / {_format_time(self._duration_ms)}"
        )
        self.fullscreen_time_label.setText(
            f"{_format_time(target_ms)} / {_format_time(self._duration_ms)}"
        )

    def _save_current_screenshot(self) -> None:
        if (self.playback.locked_point is not None or not self._decoded_frame_ready
                or self.playback.video_source_id is None or self._duration_ms <= 0
                or getattr(self, "_file_job_running", False)):
            return
        try:
            point = self.playback.pause_and_lock(self.position.value(), self._duration_ms)
            try:
                frame = self.backend.capture_current_frame_png()
                rid = self.capture.commit_screenshot(course_id=point.course_id,
                    position_ms=point.position_ms, frame_png=frame)
            finally:
                self.playback.clear_locked_point()
        except Exception as error:
            self._show_operation_error("截图保存失败", error)
            return
        self.history_button.setEnabled(True)
        self.history_button.setChecked(True)
        self._show_thought_feed()
        self.screenshot_groups.set_tab(True)
        self._refresh_history(selected_id=rid)
        def reveal():
            if rid in self._feed_cards:
                card, editor, _ = self._feed_cards[rid]
                self.composer_scroll.ensureWidgetVisible(card, 0, 8)
                editor.setFocus(Qt.FocusReason.OtherFocusReason)
        QTimer.singleShot(0, reveal)
        self._set_status("截图已保存，可直接在右侧填写说明。")

    def _lock_current_point(self) -> None:
        if (
            self.playback.video_source_id is None
            or self._duration_ms <= 0
            or not self._decoded_frame_ready
        ):
            return
        try:
            locked_point = self.playback.pause_and_lock(
                self.position.value(), self._duration_ms
            )
        except Exception as error:
            self._show_operation_error("锁定失败", error)
            return
        try:
            frame_png = self.backend.capture_current_frame_png()
        except Exception as error:
            self.playback.clear_locked_point()
            self._apply_locked_ui(False)
            self._set_error(
                "视频帧提取失败："
                f"{str(error) or error.__class__.__name__}"
            )
            return
        if self.playlist_toggle_button.isChecked():
            self.playlist_toggle_button.setChecked(False)
        if self.history_button.isChecked():
            self.history_button.setChecked(False)
        self._reset_composer_draft()
        self.composer_stack.show()
        self.composer_status_label.show()
        self.locked_point_label.show()
        self.history_inline_editor.hide()
        self._refresh_thought_feed()
        self._locked_frame_png = frame_png
        self._select_capture_mode("voice", persist=False)
        self._apply_locked_ui(True)
        self._update_composer_actions()
        self.locked_point_label.setText(
            f"绑定时间点 {_format_timestamp(locked_point.position_ms)}"
        )
        self.composer_panel.show()
        self._show_composer_as_fullscreen_overlay()
        self.composer_scroll.verticalScrollBar().setValue(0)
        self._set_status("")

        if self.voice_mode_button.isChecked():
            self._toggle_recording()

    def _cancel_locked_point(self) -> None:
        if self.playback.locked_point is None:
            return
        self.playback.clear_locked_point()
        self.locked_point_label.setText("未锁定时间点。")
        self._hide_composer_panel(reset=True)
        self._apply_locked_ui(False)
        self._set_status("")

    def _apply_locked_ui(self, locked: bool) -> None:
        has_items = self.registered.count() > 0
        has_open_source = self.playback.video_source_id is not None
        can_seek = has_open_source and self._duration_ms > 0
        self.register_button.setEnabled(not locked)
        self.playlist_toggle_button.setEnabled(not locked)
        self.history_button.setEnabled(has_open_source and not locked)
        for widget in self.library_control_widgets:
            widget.setVisible(not locked)
        self.fullscreen_button.setEnabled(not locked)
        self.registered.setEnabled(has_items and not locked)
        self.play_pause_button.setEnabled(has_items and not locked)
        self.position.setEnabled(has_open_source and not locked)
        self.fullscreen_position.setEnabled(has_open_source and not locked)
        self.rewind_button.setEnabled(can_seek and not locked)
        self.forward_button.setEnabled(can_seek and not locked)
        self.fullscreen_play_pause_button.setEnabled(has_items and not locked)
        self.fullscreen_rewind_button.setEnabled(can_seek and not locked)
        self.fullscreen_forward_button.setEnabled(can_seek and not locked)
        can_lock = can_seek and self._decoded_frame_ready and not locked
        self.fullscreen_lock_point_button.setEnabled(can_lock)
        self.lock_point_button.setEnabled(can_lock)
        self.screenshot_button.setEnabled(can_lock)
        self.fullscreen_screenshot_button.setEnabled(can_lock)
        self.lock_point_button.setVisible(not locked)
        self.cancel_lock_button.setEnabled(locked)
        self.rewind_shortcut.setEnabled(not locked)
        self.forward_shortcut.setEnabled(not locked)
        self._update_queue_navigation()

    def _set_rate(self) -> None:
        rate = self.rate.currentData()
        if rate is not None:
            self.playback.set_rate(float(rate))
            self.rate_control.setAccessibleName(
                f"倍速，当前 {self.rate.currentText()}"
            )

    def _position_changed(self, position_ms: int) -> None:
        if self.playback.video_source_id is not None:
            self.playback.observe_position(position_ms)
        if not self._seeking:
            self.position.setValue(position_ms)
            self.fullscreen_position.setValue(position_ms)
        self.time_label.setText(
            f"{_format_time(position_ms)} / {_format_time(self._duration_ms)}"
        )
        self.fullscreen_time_label.setText(
            f"{_format_time(position_ms)} / {_format_time(self._duration_ms)}"
        )

    def _duration_changed(self, duration_ms: int) -> None:
        self._duration_ms = max(0, duration_ms)
        self.position.setRange(0, self._duration_ms)
        self.fullscreen_position.setRange(0, self._duration_ms)
        can_seek = (
            self.playback.video_source_id is not None and self._duration_ms > 0
        )
        unlocked = self.playback.locked_point is None
        self.rewind_button.setEnabled(can_seek and unlocked)
        self.forward_button.setEnabled(can_seek and unlocked)
        self.fullscreen_rewind_button.setEnabled(can_seek and unlocked)
        self.fullscreen_forward_button.setEnabled(can_seek and unlocked)
        can_lock = can_seek and self._decoded_frame_ready and unlocked
        self.fullscreen_lock_point_button.setEnabled(can_lock)
        self.fullscreen_position.setEnabled(can_seek and unlocked)
        self.lock_point_button.setEnabled(can_lock)
        self.screenshot_button.setEnabled(can_lock)
        self.fullscreen_screenshot_button.setEnabled(can_lock)
        restored = self._restore_position_if_ready()
        displayed_position = self.position.value() if restored is None else restored
        self.time_label.setText(
            f"{_format_time(displayed_position)} / {_format_time(self._duration_ms)}"
        )
        self.fullscreen_time_label.setText(
            f"{_format_time(displayed_position)} / {_format_time(self._duration_ms)}"
        )

    def _frame_ready_changed(self, ready: bool) -> None:
        self._decoded_frame_ready = bool(ready)
        unlocked = self.playback.locked_point is None
        can_lock = (
            self.playback.video_source_id is not None
            and self._duration_ms > 0
            and self._decoded_frame_ready
            and unlocked
        )
        self.lock_point_button.setEnabled(can_lock)
        self.screenshot_button.setEnabled(can_lock)
        self.fullscreen_screenshot_button.setEnabled(can_lock)
        self.fullscreen_lock_point_button.setEnabled(can_lock)
        tooltip = (
            "暂停视频、锁定当前时间点并打开记录面板"
            if self._decoded_frame_ready
            else "请先播放视频，画面出现后才能记录想法"
        )
        self.lock_point_button.setToolTip(tooltip)
        self.fullscreen_lock_point_button.setToolTip(tooltip)

    def _playback_state_changed(self, state: str) -> None:
        self._is_playing = state == "PlayingState"
        self._update_queue_navigation()
        if state == "PlayingState":
            self._set_status("")
        elif state == "PausedState":
            self._set_status("")

    def _media_status_changed(self, status: str) -> None:
        messages = {
            "LoadingMedia": "正在加载媒体…",
            "LoadedMedia": "媒体已加载，可以播放。",
            "BufferingMedia": "正在缓冲…",
            "BufferedMedia": "缓冲完成。",
            "StalledMedia": "播放暂时停滞。",
            "EndOfMedia": "播放结束。",
            "InvalidMedia": "媒体无效或格式不受支持。",
            "NoMedia": "未加载媒体。",
        }
        if status in {"LoadedMedia", "BufferedMedia"}:
            self._set_status("")
        elif status in messages:
            self._set_status(messages[status])
        if status == "NoMedia":
            self.empty_state_panel.show()
            self._position_video_overlays()
        if status == "EndOfMedia" and self.playback.video_source_id is not None:
            self.playback.mark_completed()
        if status in {"LoadedMedia", "BufferedMedia"}:
            self._restore_position_if_ready()

    def _restore_position_if_ready(self) -> int | None:
        if not self._resume_pending or self._duration_ms <= 0:
            return None
        restored = self.playback.restore_open_position(self._duration_ms)
        self._resume_pending = False
        if restored is not None:
            self.position.setValue(restored)
            self.fullscreen_position.setValue(restored)
        if restored is not None and restored > 0:
            self._set_status(f"已恢复到 {_format_time(restored)}。")
        return restored

    def _show_media_error(self, message: str) -> None:
        self._set_error(f"媒体错误：{message}")
        self._set_status("媒体加载或播放失败。")

    def _disable_playback_controls(self) -> None:
        self._is_playing = False
        self.pause_button.setEnabled(False)
        self.fullscreen_pause_button.setEnabled(False)
        self._resume_pending = False
        self.play_pause_button.setText("播放")
        self.fullscreen_play_pause_button.setText("播放")
        self.play_pause_button.setEnabled(False)
        self.fullscreen_play_pause_button.setEnabled(False)
        self.position.setEnabled(False)
        self.fullscreen_position.setEnabled(False)
        self.rewind_button.setEnabled(False)
        self.forward_button.setEnabled(False)
        self.fullscreen_rewind_button.setEnabled(False)
        self.fullscreen_forward_button.setEnabled(False)
        self.fullscreen_lock_point_button.setEnabled(False)
        self.lock_point_button.setEnabled(False)
        self.screenshot_button.setEnabled(False)
        self.fullscreen_screenshot_button.setEnabled(False)
        self.history_button.setEnabled(False)
        if self.history_button.isChecked():
            self.history_button.setChecked(False)
        self.cancel_lock_button.setEnabled(False)
        self.locked_point_label.setText("未锁定时间点。")
        self._hide_composer_panel(reset=True)
        if self.playback.video_source_id is None:
            self.empty_state_panel.show()
            self._position_video_overlays()

    def _show_operation_error(self, title: str, error: Exception) -> None:
        message = str(error) or error.__class__.__name__
        self._set_error(f"{title}：{message}")
        QMessageBox.critical(self, title, message)


def _format_time(milliseconds: int) -> str:
    total_seconds = max(0, milliseconds) // 1000
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def _format_timestamp(milliseconds: int) -> str:
    total_seconds, remainder_ms = divmod(max(0, milliseconds), 1000)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{seconds:02d}.{remainder_ms:03d}"
    return f"{minutes:02d}:{seconds:02d}.{remainder_ms:03d}"


def _microphone_icon(color: str) -> QIcon:
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 2.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(8, 2, 8, 13, 4, 4)
    painter.drawArc(5, 6, 14, 14, 180 * 16, 180 * 16)
    painter.drawLine(12, 20, 12, 23)
    painter.drawLine(8, 23, 16, 23)
    painter.end()
    return QIcon(pixmap)


def default_data_root() -> Path:
    return Path(__file__).resolve().parents[3] / ".local-data" / "manual-trial"


def main() -> int:
    configure_windows_identity()
    app = QApplication(sys.argv)
    app.setWindowIcon(application_icon())
    data_root = default_data_root()
    try:
        instance_lock = acquire_instance_lock(data_root)
    except RuntimeError as error:
        QMessageBox.information(None, "忆帧已在运行或目录不可用", str(error))
        return 1
    store = RecallFrameStore(data_root)
    store.initialize()
    library = VideoLibraryService(store)
    capture = CaptureComposerService(store)
    backend = PySide6PlaybackBackend()
    playback = PlaybackService(library, backend)
    recorder = PySide6AudioRecorder()
    audio_preview = PySide6AudioPreview()
    transcription = discover_local_transcription_service(store, data_root.parent)
    agent_analysis = AgentAnalysisService(store)
    window = ManualTrialWindow(
        library,
        playback,
        backend,
        capture,
        recorder,
        audio_preview,
        transcription,
        agent_analysis,
    )
    from recallframe.ui.transcription_menu import add_transcription_menu
    add_transcription_menu(window, store, data_root.parent)
    window.show()
    try:
        return app.exec()
    finally:
        instance_lock.unlock()


if __name__ == "__main__":
    raise SystemExit(main())
