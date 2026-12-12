"""Exclusive ownership of one player data root, before database recovery."""

from pathlib import Path
from PySide6.QtCore import QLockFile


def acquire_instance_lock(data_root: Path) -> QLockFile:
    data_root.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(data_root / "player.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        raise RuntimeError("这个资料目录已由另一个忆帧窗口使用，或无法取得目录锁。请检查已有窗口和目录权限。")
    return lock
