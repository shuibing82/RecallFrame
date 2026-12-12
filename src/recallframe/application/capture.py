"""Application boundary for capture-composer preferences."""

from __future__ import annotations

import wave
import logging
import json
from dataclasses import dataclass
from pathlib import Path
from struct import unpack
from uuid import uuid4

from recallframe.storage import RecallFrameStore


@dataclass(frozen=True, slots=True)
class UnderstandingSnapshot:
    id: str
    explanation: str | None
    application_idea: str | None
    question: str | None
    created_at: str


@dataclass(frozen=True, slots=True)
class CaptureRecord:
    reflection_id: str
    course_id: str
    position_ms: int
    created_at: str
    audio_path: Path | None
    frame_path: Path | None
    raw_transcript: str | None
    learner_revisions: tuple[str, ...]
    primary_text: str | None
    supplement_texts: tuple[str, ...]
    follow_up_notes: tuple[str, ...]
    understanding_snapshots: tuple[UnderstandingSnapshot, ...]
    screenshot_notes: tuple[str, ...] = ()

    @property
    def mode(self) -> str:
        if self.audio_path is not None:
            return "voice"
        return "screenshot" if self.frame_path is not None and self.primary_text is None else "text"


class CaptureComposerService:
    """Expose composer preferences without giving the UI storage access."""

    def __init__(self, store: RecallFrameStore) -> None:
        self._store = store

    def default_mode(self) -> str:
        return self._store.get_default_capture_mode()

    def export_course(self, course_id, destination, **options):
        from recallframe.application.export import ReflectionExportService
        return ReflectionExportService(self._store).export_course(course_id, destination, **options)

    def set_default_mode(self, mode: str) -> None:
        self._store.set_default_capture_mode(mode)

    def new_audio_draft_path(self) -> Path:
        """Return one unique managed temporary path for original WAV capture."""

        return self._store.layout.temporary / f"capture-{uuid4()}.wav"

    def discard_audio_draft(self, path: Path | None) -> None:
        if path is None:
            return
        resolved = self._managed_audio_draft(path)
        resolved.unlink(missing_ok=True)

    def commit_voice(
        self,
        *,
        course_id: str,
        position_ms: int,
        audio_path: Path,
        supplement_text: str,
        frame_png: bytes,
    ) -> str:
        managed_path = self._managed_audio_draft(audio_path)
        content = self._read_valid_wav(managed_path)
        self._validate_frame_png(frame_png)
        result = self._store.commit_capture(
            course_id,
            position_ms,
            mode="voice",
            frame_content=frame_png,
            audio_content=content,
            text=supplement_text or None,
        )
        # The durable commit has succeeded. Windows media readers can retain a
        # temporary-file handle after close(); cleanup must not report a failed
        # save and invite a duplicate commit. Retain the temporary copy safely.
        try:
            self.discard_audio_draft(managed_path)
        except OSError:
            logging.getLogger(__name__).warning(
                "Recording saved; temporary audio copy retained because cleanup failed."
            )
        return str(result["reflection_id"])

    def validate_audio_draft(self, path: Path) -> None:
        self._read_valid_wav(self._managed_audio_draft(path))

    def commit_text(
        self,
        *,
        course_id: str,
        position_ms: int,
        primary_text: str,
        frame_png: bytes,
    ) -> str:
        self._validate_frame_png(frame_png)
        result = self._store.commit_capture(
            course_id,
            position_ms,
            mode="text",
            frame_content=frame_png,
            text=primary_text,
        )
        return str(result["reflection_id"])

    def delete_record(self, course_id: str, reflection_id: str) -> None:
        self._store.delete_reflection(course_id, reflection_id)

    def commit_screenshot(self, *, course_id: str, position_ms: int, frame_png: bytes,
                          group_id: str | None = None) -> str:
        self._validate_frame_png(frame_png)
        result = self._store.commit_capture(
            course_id, position_ms, mode="screenshot", frame_content=frame_png, screenshot_group_id=group_id)
        return str(result["reflection_id"])

    def screenshot_groups(self, course_id):
        return self._store.screenshot_groups(course_id)

    def create_screenshot_group(self, course_id, title):
        return self._store.create_screenshot_group(course_id, title)

    def assign_screenshot_group(self, course_id, ids, group_id):
        self._store.assign_screenshot_group(course_id, ids, group_id)

    def combine_screenshots(self, course_id, ids, title, description=""):
        return self._store.combine_screenshots(course_id, ids, title, description)

    def frame_markup(self, reflection_id: str):
        versions = self._store.list_frame_markups(reflection_id)
        if not versions:
            return None
        latest = versions[-1]
        return (self._store.layout.root / latest["relative_path"], json.loads(latest["strokes_json"]))

    def save_frame_markup(self, reflection_id: str, png: bytes, strokes: list) -> str:
        self._validate_frame_png(png)
        return self._store.save_frame_markup(reflection_id, png, json.dumps(strokes, allow_nan=False))

    def list_records(self, course_id: str) -> tuple[CaptureRecord, ...]:
        records: list[CaptureRecord] = []
        for row in self._store.list_capture_records(course_id):
            entries = tuple(row["text_entries"])
            primary = next(
                (
                    str(entry["body"])
                    for entry in entries
                    if entry["role"] == "primary"
                ),
                None,
            )
            supplements = tuple(
                str(entry["body"])
                for entry in entries
                if entry["role"] == "supplement"
            )
            relative_audio = row["audio_relative_path"]
            audio_path = None
            if relative_audio is not None:
                candidate = (
                    self._store.layout.root / Path(str(relative_audio))
                ).resolve()
                candidate.relative_to(self._store.layout.root.resolve())
                audio_path = candidate
            relative_frame = row["frame_relative_path"]
            frame_path = None
            if relative_frame is not None:
                candidate = (
                    self._store.layout.root / Path(str(relative_frame))
                ).resolve()
                candidate.relative_to(self._store.layout.root.resolve())
                frame_path = candidate
            records.append(
                CaptureRecord(
                    reflection_id=str(row["id"]),
                    course_id=str(row["course_id"]),
                    position_ms=int(row["position_ms"]),
                    created_at=str(row["created_at"]),
                    audio_path=audio_path,
                    frame_path=frame_path,
                    raw_transcript=(
                        None
                        if row["raw_transcript"] is None
                        else str(row["raw_transcript"])
                    ),
                    screenshot_notes=tuple(str(note["body"]) for note in row["screenshot_notes"]),
                    learner_revisions=tuple(
                        str(revision["corrected_transcript"])
                        for revision in row["learner_revisions"]
                    ),
                    primary_text=primary,
                    supplement_texts=supplements,
                    follow_up_notes=tuple(
                        str(note["follow_up_note"])
                        for note in row["follow_up_notes"]
                    ),
                    understanding_snapshots=tuple(
                        UnderstandingSnapshot(
                            id=str(snapshot["id"]),
                            explanation=(
                                None
                                if snapshot["explanation"] is None
                                else str(snapshot["explanation"])
                            ),
                            application_idea=(
                                None
                                if snapshot["application_idea"] is None
                                else str(snapshot["application_idea"])
                            ),
                            question=(
                                None
                                if snapshot["question"] is None
                                else str(snapshot["question"])
                            ),
                            created_at=str(snapshot["created_at"]),
                        )
                        for snapshot in row["understanding_snapshots"]
                    ),
                )
            )
        return tuple(records)

    def record(self, course_id: str, reflection_id: str) -> CaptureRecord:
        for record in self.list_records(course_id):
            if record.reflection_id == reflection_id:
                return record
        raise KeyError(reflection_id)

    def append_follow_up(self, reflection_id: str, body: str) -> str:
        return self._store.add_follow_up_note(reflection_id, body)

    def append_understanding_snapshot(
        self,
        reflection_id: str,
        *,
        explanation: str,
        application_idea: str,
        question: str,
    ) -> str:
        return self._store.add_understanding_snapshot(
            reflection_id,
            explanation=explanation,
            application_idea=application_idea,
            question=question,
        )

    def save_screenshot_note(self, reflection_id: str, body: str) -> str:
        return self._store.add_screenshot_note(reflection_id, body)

    def append_transcript_revision(
        self, reflection_id: str, corrected_transcript: str
    ) -> str:
        return self._store.add_learner_revision(
            reflection_id, corrected_transcript
        )

    @staticmethod
    def _read_valid_wav(path: Path) -> bytes:
        if not path.is_file():
            raise FileNotFoundError("recorded WAV is missing")
        try:
            with wave.open(str(path), "rb") as stream:
                if stream.getnchannels() < 1 or stream.getframerate() < 1:
                    raise ValueError("recorded WAV has an invalid audio format")
                if stream.getsampwidth() not in {1, 2, 3, 4}:
                    raise ValueError("recorded WAV has an unsupported sample width")
                if stream.getnframes() < 1:
                    raise ValueError("recorded WAV contains no audio frames")
                expected_frame_bytes = stream.getnchannels() * stream.getsampwidth()
                if len(stream.readframes(1)) != expected_frame_bytes:
                    raise ValueError("recorded WAV audio data is truncated")
        except (EOFError, wave.Error) as error:
            raise ValueError("recorded file is not a valid PCM WAV") from error
        return path.read_bytes()

    @staticmethod
    def _validate_frame_png(content: bytes) -> None:
        if (
            len(content) < 24
            or content[:8] != b"\x89PNG\r\n\x1a\n"
            or content[12:16] != b"IHDR"
            or unpack(">I", content[8:12])[0] != 13
            or unpack(">I", content[16:20])[0] < 1
            or unpack(">I", content[20:24])[0] < 1
        ):
            raise ValueError("video frame must be a valid non-empty PNG")

    def _managed_audio_draft(self, path: Path) -> Path:
        resolved = path.resolve()
        temporary_root = self._store.layout.temporary.resolve()
        try:
            resolved.relative_to(temporary_root)
        except ValueError as error:
            raise ValueError(
                "audio draft is outside the managed temporary directory"
            ) from error
        if not resolved.name.startswith("capture-") or resolved.suffix.lower() != ".wav":
            raise ValueError("audio draft path is not a managed capture")
        return resolved


__all__ = ["CaptureComposerService", "CaptureRecord", "UnderstandingSnapshot"]
