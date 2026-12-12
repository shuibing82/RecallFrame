"""Deterministic inspection of user-selected local video files."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


class InspectionCancelled(RuntimeError):
    """A user cancelled inspection before registration."""


@dataclass(frozen=True, slots=True)
class VideoFileInfo:
    path: Path
    file_size: int
    mtime_ns: int
    fingerprint_sha256: str


def inspect_video_files(paths, *, progress=None, cancelled=None):
    """Inspect a selection in order without registering anything on cancellation."""
    inspected = []
    failures = []
    for index, path in enumerate(paths):
        if cancelled is not None and cancelled():
            raise InspectionCancelled("已取消导入")
        try:
            inspected.append(inspect_video_file(
                path,
                progress=(lambda percent, index=index:
                    progress((index * 100 + percent) // len(paths))) if progress else None,
                cancelled=cancelled,
            ))
        except InspectionCancelled:
            raise
        except Exception as error:
            failures.append((str(path), str(error) or error.__class__.__name__))
    return inspected, failures


def inspect_video_file(
    path: Path | str,
    *,
    progress: Callable[[int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> VideoFileInfo:
    """Return reproducible metadata and a full-file SHA-256 fingerprint."""

    resolved = Path(path).expanduser().resolve(strict=True)
    if not resolved.is_file():
        raise ValueError(f"video path is not a regular file: {resolved}")

    digest = hashlib.sha256()
    before = resolved.stat()
    processed = 0
    last_progress = -1
    with resolved.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            if cancelled is not None and cancelled():
                raise InspectionCancelled("已取消文件检查")
            digest.update(chunk)
            processed += len(chunk)
            percent = min(99, processed * 100 // max(1, before.st_size))
            if progress is not None and percent != last_progress:
                progress(percent)
                last_progress = percent
    stat = resolved.stat()
    if cancelled is not None and cancelled():
        raise InspectionCancelled("已取消文件检查")
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
        stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
    ) or processed != stat.st_size:
        raise ValueError("视频在检查期间发生变化，请重试")
    return VideoFileInfo(
        path=resolved,
        file_size=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        fingerprint_sha256=digest.hexdigest(),
    )
