"""Cancellable file inspection with a responsive modal progress window."""

from threading import Event

from PySide6.QtCore import QEventLoop, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import QProgressDialog

from recallframe.media.inspection import InspectionCancelled


class FileJob(QThread):
    progress = Signal(int)

    def __init__(self, operation):
        super().__init__()
        self.operation = operation
        self.cancelled = Event()
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.operation(self.progress.emit, self.cancelled.is_set)
        except Exception as error:
            self.error = error


def run_file_job(parent, title, operation, *, cancellable=True, show_delay_ms=0):
    job = FileJob(operation)
    dialog = QProgressDialog(title, "取消" if cancellable else "", 0, 100, parent)
    if not cancellable:
        dialog.setCancelButton(None)
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.setAutoClose(False)
    dialog.setAutoReset(False)
    # Control visibility ourselves: progress estimates must not bypass the delay.
    dialog.setMinimumDuration(2_147_483_647)
    loop = QEventLoop()
    dialog.canceled.connect(job.cancelled.set)
    job.progress.connect(dialog.setValue)
    job.finished.connect(loop.quit)
    was_enabled = parent.isEnabled()
    show_timer = QTimer(dialog)
    show_timer.setSingleShot(True)

    def show_progress():
        parent.setEnabled(was_enabled)
        dialog.show()

    show_timer.timeout.connect(show_progress)
    parent._file_job_running = True
    if show_delay_ms > 0:
        # Prevent another play/import while the modal dialog is still hidden.
        parent.setEnabled(False)
        show_timer.start(show_delay_ms)
    else:
        show_progress()
    try:
        job.start()
        loop.exec()
        job.wait()
    finally:
        show_timer.stop()
        parent._file_job_running = False
        dialog.canceled.disconnect(job.cancelled.set)
        dialog.close()
        parent.setEnabled(was_enabled)
        dialog.deleteLater()
    if job.error is not None:
        raise job.error
    if cancellable and job.cancelled.is_set():
        raise InspectionCancelled("已取消文件检查")
    return job.result
