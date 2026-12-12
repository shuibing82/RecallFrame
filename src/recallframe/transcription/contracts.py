"""Provider-neutral contracts for local speech transcription."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Protocol


class TranscriptionCancelled(RuntimeError):
    """Raised by a cooperative adapter after cancellation is requested."""


class CancellationToken:
    """Thread-safe cooperative cancellation observed by local adapters."""

    def __init__(self) -> None:
        self._event = Event()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()

    def raise_if_cancelled(self) -> None:
        if self.is_cancelled:
            raise TranscriptionCancelled("transcription was cancelled")


@dataclass(frozen=True, slots=True)
class AdapterDescriptor:
    adapter_id: str
    adapter_version: str | None = None
    model_id: str | None = None
    configuration: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TranscriptionOutput:
    raw_transcript: str
    detected_language: str | None = None
    result_format: str = "plain_text_v1"
    details: dict[str, object] = field(default_factory=dict)


class LocalTranscriptionAdapter(Protocol):
    """One replaceable local engine; no model is selected by this contract."""

    @property
    def descriptor(self) -> AdapterDescriptor: ...

    def transcribe(
        self, audio_path: Path, cancellation: CancellationToken
    ) -> TranscriptionOutput: ...


__all__ = [
    "AdapterDescriptor",
    "CancellationToken",
    "LocalTranscriptionAdapter",
    "TranscriptionCancelled",
    "TranscriptionOutput",
]
