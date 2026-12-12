"""Shared application identity and packaged artwork."""

from pathlib import Path
import sys

from PySide6.QtGui import QIcon


def application_icon() -> QIcon:
    return QIcon(str(Path(__file__).parent / "assets" / "recallframe.ico"))


def configure_windows_identity() -> None:
    """Keep the player's taskbar identity separate from the Python host."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "RecallFrame.Player"
        )
