"""UI-independent video-library and playback service boundaries."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Callable, Protocol

from recallframe.media import VideoFileInfo, inspect_video_file
from recallframe.storage import RecallFrameStore


@dataclass(frozen=True, slots=True)
class RegisteredVideo:
    course_id: str
    video_source_id: str
    file: VideoFileInfo


@dataclass(frozen=True, slots=True)
class RegisteredVideoEntry:
    course_id: str
    video_source_id: str
    title: str
    path: Path
    availability: str


@dataclass(frozen=True, slots=True)
class CandidateRelinkCheck:
    video_source_id: str
    candidate: VideoFileInfo
    fingerprint_matches: bool
    size_matches: bool

    @property
    def can_confirm(self) -> bool:
        return self.fingerprint_matches


@dataclass(frozen=True, slots=True)
class LockedPlaybackPoint:
    """One non-persistent active-learning capture draft."""

    course_id: str
    video_source_id: str
    position_ms: int


class VideoVerificationRequired(ValueError):
    """File metadata changed; verify content before reusing course identity."""


class VideoLibraryService:
    """Select, register, verify, and explicitly relink local videos."""

    def __init__(self, store: RecallFrameStore) -> None:
        self.store = store
        self._verified_files: dict[str, tuple[int, int, int]] = {}

    def register_local_video(self, title: str, path: Path | str) -> RegisteredVideo:
        inspected = inspect_video_file(path)
        return self.register_inspected_video(title, inspected)

    def register_inspected_video(self, title: str, inspected: VideoFileInfo) -> RegisteredVideo:
        self._require_current_inspection(inspected)
        course_id, source_id = self.store.register_course_video(
            title,
            inspected.path,
            file_size=inspected.file_size,
            mtime_ns=inspected.mtime_ns,
            fingerprint_sha256=inspected.fingerprint_sha256,
        )
        return RegisteredVideo(course_id, source_id, inspected)

    @staticmethod
    def _require_current_inspection(info: VideoFileInfo) -> None:
        stat = info.path.stat()
        if (stat.st_size, stat.st_mtime_ns) != (info.file_size, info.mtime_ns):
            raise ValueError("视频在检查后发生变化，请重试")

    def accept_verified_source(self, source_id: str, info: VideoFileInfo) -> None:
        source = self.store.get_video_source(source_id)
        self._require_current_inspection(info)
        if info.path != Path(str(source["local_path"])).resolve() or (
            info.fingerprint_sha256 != source["fingerprint_sha256"]
        ):
            raise ValueError("视频内容已改变，不能关联到原课程；请定位原文件或作为新课程导入。")
        stat = info.path.stat()
        self._verified_files[source_id] = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)

    def require_source_identity(self, source_id: str) -> None:
        source = self.store.get_video_source(source_id)
        stat = Path(str(source["local_path"])).stat()
        signature = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        cached = self._verified_files.get(source_id)
        if cached == signature:
            return
        if cached is None and (stat.st_size, stat.st_mtime_ns) == (
            source["file_size"], source["mtime_ns"]
        ):
            self._verified_files[source_id] = signature
            return
        raise VideoVerificationRequired("视频文件属性发生变化，需要核验内容。")

    def list_registered_videos(self) -> tuple[RegisteredVideoEntry, ...]:
        """List registered sources without exposing storage access to the UI."""

        return tuple(
            RegisteredVideoEntry(
                course_id=str(source["course_id"]),
                video_source_id=str(source["id"]),
                title=str(source["course_title"]),
                path=Path(str(source["local_path"])),
                availability=str(source["availability"]),
            )
            for source in self.store.list_video_sources()
            if source["playlist_removed_at"] is None
        )

    def remove_from_playlist(self, source_ids: list[str]) -> None:
        self.store.remove_playlist_sources(source_ids)

    def check_availability(self, video_source_id: str) -> bool:
        source = self.store.get_video_source(video_source_id)
        present = Path(str(source["local_path"])).is_file()
        self.store.set_video_availability(
            video_source_id, "present" if present else "missing"
        )
        return present

    def inspect_relink_candidate(
        self, video_source_id: str, candidate_path: Path | str, **inspection_options
    ) -> CandidateRelinkCheck:
        source = self.store.get_video_source(video_source_id)
        candidate = inspect_video_file(candidate_path, **inspection_options)
        expected_fingerprint = source["fingerprint_sha256"]
        expected_size = source["file_size"]
        return CandidateRelinkCheck(
            video_source_id=video_source_id,
            candidate=candidate,
            fingerprint_matches=(
                expected_fingerprint is not None
                and candidate.fingerprint_sha256 == expected_fingerprint
            ),
            size_matches=(
                expected_size is not None and candidate.file_size == expected_size
            ),
        )

    def confirm_relink(
        self, check: CandidateRelinkCheck, *, confirmed: bool, **inspection_options
    ) -> str:
        if not confirmed:
            raise PermissionError("video relink requires explicit user confirmation")
        if not check.can_confirm:
            raise ValueError("replacement video fingerprint does not match")

        # Re-inspect at commit time so a candidate changed after preview cannot
        # be silently accepted.
        current = inspect_video_file(check.candidate.path, **inspection_options)
        if current != check.candidate:
            raise ValueError("replacement video changed after candidate inspection")
        return self.store.relink_video(
            check.video_source_id,
            current.path,
            observed_fingerprint_sha256=current.fingerprint_sha256,
            file_size=current.file_size,
            mtime_ns=current.mtime_ns,
            confirmed=True,
        )


class PlaybackBackend(Protocol):
    """Adapter boundary a future PySide6 QMediaPlayer backend can implement."""

    def load(self, path: Path) -> None: ...

    def play(self) -> None: ...

    def pause(self) -> None: ...

    def seek(self, position_ms: int) -> None: ...

    def set_volume(self, volume: float) -> None: ...

    def set_rate(self, rate: float) -> None: ...

    def close(self) -> None: ...


class PlaybackService:
    """In-process playback façade with throttled position persistence."""

    def __init__(
        self,
        library: VideoLibraryService,
        backend: PlaybackBackend,
        *,
        save_interval_seconds: float = 5.0,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if save_interval_seconds <= 0:
            raise ValueError("save_interval_seconds must be positive")
        self.library = library
        self.backend = backend
        self.save_interval_seconds = save_interval_seconds
        self._clock = clock
        self.video_source_id: str | None = None
        self._latest_position_ms: int | None = None
        self._pending_resume_ms: int | None = None
        self._last_saved_at: float | None = None
        self._locked_point: LockedPlaybackPoint | None = None

    @property
    def locked_point(self) -> LockedPlaybackPoint | None:
        return self._locked_point

    def open(self, video_source_id: str) -> int | None:
        self._require_unlocked()
        self._flush_position()
        if not self.library.check_availability(video_source_id):
            self.backend.close()
            self._clear_open_state()
            raise FileNotFoundError("registered video is missing")
        source = self.library.store.get_video_source(video_source_id)
        try:
            self.library.require_source_identity(video_source_id)
            self.backend.load(Path(str(source["local_path"])))
        except Exception:
            self.backend.close()
            self._clear_open_state()
            raise
        self.video_source_id = video_source_id
        self._latest_position_ms = None
        self._pending_resume_ms = self.library.store.get_playback_position(
            video_source_id
        )
        self._last_saved_at = self._clock()
        return self._pending_resume_ms

    def restore_open_position(self, duration_ms: int) -> int | None:
        """Seek once after media load and duration discovery, never before."""

        self._require_open()
        if duration_ms <= 0 or self._pending_resume_ms is None:
            return None
        restored = min(self._pending_resume_ms, duration_ms)
        self._pending_resume_ms = None
        self._latest_position_ms = restored
        if restored > 0:
            self.backend.seek(restored)
        return restored

    def observe_position(self, position_ms: int) -> None:
        """Receive backend progress and persist it at a bounded frequency."""

        self._require_open()
        if position_ms < 0:
            raise ValueError("position_ms cannot be negative")
        if self._locked_point is not None:
            return
        self._latest_position_ms = position_ms
        now = self._clock()
        if (
            self._last_saved_at is None
            or now - self._last_saved_at >= self.save_interval_seconds
        ):
            self._flush_position(now=now)

    def play(self) -> None:
        self._require_open()
        self._require_unlocked()
        self.backend.play()

    def pause(self) -> None:
        self._require_open()
        self.backend.pause()
        self._flush_position()

    def seek(self, position_ms: int) -> None:
        self._require_open()
        self._require_unlocked()
        if position_ms < 0:
            raise ValueError("position_ms cannot be negative")
        self.backend.seek(position_ms)
        self._latest_position_ms = position_ms
        self._flush_position()

    def seek_relative(
        self, position_ms: int, delta_ms: int, duration_ms: int
    ) -> int:
        """Seek by a fixed offset, clamped to the loaded media duration."""

        self._require_open()
        if position_ms < 0:
            raise ValueError("position_ms cannot be negative")
        if duration_ms <= 0:
            raise ValueError("duration_ms must be positive")
        target_ms = min(max(position_ms + delta_ms, 0), duration_ms)
        self.seek(target_ms)
        return target_ms

    def pause_and_lock(self, position_ms: int, duration_ms: int) -> LockedPlaybackPoint:
        """Pause and create one in-memory timestamp draft without evidence rows."""

        self._require_open()
        self._require_unlocked()
        if position_ms < 0:
            raise ValueError("position_ms cannot be negative")
        if duration_ms <= 0:
            raise ValueError("duration_ms must be positive")
        locked_position_ms = min(position_ms, duration_ms)
        self.backend.pause()
        self._latest_position_ms = locked_position_ms
        self._flush_position()
        source = self.library.store.get_video_source(self.video_source_id)
        self._locked_point = LockedPlaybackPoint(
            course_id=str(source["course_id"]),
            video_source_id=self.video_source_id,
            position_ms=locked_position_ms,
        )
        return self._locked_point

    def clear_locked_point(self) -> LockedPlaybackPoint | None:
        """Discard the current draft without writing a reflection or asset."""

        locked_point = self._locked_point
        self._locked_point = None
        return locked_point

    def set_volume(self, volume: float) -> None:
        if not 0.0 <= volume <= 1.0:
            raise ValueError("volume must be between 0.0 and 1.0")
        self.backend.set_volume(volume)

    def set_rate(self, rate: float) -> None:
        if rate <= 0:
            raise ValueError("rate must be positive")
        self.backend.set_rate(rate)

    def mark_completed(self) -> None:
        """Reset a normally completed video so the next open starts at zero."""

        self._require_open()
        self._pending_resume_ms = None
        self._latest_position_ms = 0
        self._flush_position()

    def close(self) -> None:
        self._flush_position()
        self.backend.close()
        self._clear_open_state()

    def _require_open(self) -> None:
        if self.video_source_id is None:
            raise RuntimeError("no video is open")

    def _require_unlocked(self) -> None:
        if self._locked_point is not None:
            raise RuntimeError("playback point is locked")

    def _flush_position(self, *, now: float | None = None) -> None:
        if self.video_source_id is None or self._latest_position_ms is None:
            return
        self.library.store.save_playback_position(
            self.video_source_id, self._latest_position_ms
        )
        self._last_saved_at = self._clock() if now is None else now

    def _clear_open_state(self) -> None:
        self.video_source_id = None
        self._latest_position_ms = None
        self._pending_resume_ms = None
        self._last_saved_at = None
        self._locked_point = None
