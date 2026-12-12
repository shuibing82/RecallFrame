"""Cancellable background transcription behind the application boundary."""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from recallframe.storage import RecallFrameStore
from recallframe.transcription import (
    CancellationToken,
    LocalTranscriptionAdapter,
    TranscriptionCancelled,
    discover_whisper_cpp_adapter,
)
from recallframe.transcription.sensevoice import discover_sensevoice_adapter


TERMINAL_TRANSCRIPTION_STATES = frozenset(
    {"succeeded", "failed", "cancelled", "interrupted"}
)


@dataclass(frozen=True, slots=True)
class TranscriptionAttempt:
    id: str
    reflection_id: str
    attempt_number: int
    retry_of_attempt_id: str | None
    status: str
    adapter_id: str
    failure_code: str | None
    failure_message: str | None
    raw_transcript: str | None
    detected_language: str | None

    @property
    def is_active(self) -> bool:
        return self.status in {"queued", "running", "cancel_requested"}

    @property
    def can_retry(self) -> bool:
        return self.status in TERMINAL_TRANSCRIPTION_STATES


class TranscriptionService:
    """Run one local adapter off the caller thread and persist every attempt."""

    def __init__(
        self,
        store: RecallFrameStore,
        adapter: LocalTranscriptionAdapter,
        *,
        max_workers: int = 1,
    ) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be positive")
        self._store = store
        self._adapter = adapter
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="recallframe-transcription"
        )
        self._lock = Lock()
        self._tokens: dict[str, CancellationToken] = {}
        self._futures: dict[str, Future[None]] = {}
        self._closing = False
        self._executor_closed = False
        self._adapter_closed = False
        self._store.interrupt_active_transcriptions()

    def start(self, reflection_id: str) -> TranscriptionAttempt:
        return self._enqueue(reflection_id, retry_of_attempt_id=None)

    def retry(self, reflection_id: str) -> TranscriptionAttempt:
        attempts = self.attempts(reflection_id)
        if not attempts:
            raise RuntimeError("there is no transcription attempt to retry")
        latest = attempts[-1]
        if not latest.can_retry:
            raise RuntimeError("the latest transcription attempt is still active")
        return self._enqueue(reflection_id, retry_of_attempt_id=latest.id)

    def cancel(self, attempt_id: str) -> TranscriptionAttempt:
        with self._lock:
            token = self._tokens.get(attempt_id)
            if token is not None:
                token.cancel()
        row = self._store.request_transcription_cancel(attempt_id)
        return self._attempt(row)

    def attempts(self, reflection_id: str) -> tuple[TranscriptionAttempt, ...]:
        return tuple(
            self._attempt(row)
            for row in self._store.list_transcription_attempts(reflection_id)
        )

    def begin_shutdown(self) -> None:
        """Stop accepting work and request cancellation without blocking the UI."""

        with self._lock:
            self._closing = True
            active_ids = tuple(self._tokens)
        for attempt_id in active_ids:
            try:
                self.cancel(attempt_id)
            except (KeyError, RuntimeError):
                continue

    def is_idle(self) -> bool:
        with self._lock:
            return not self._futures

    def finish_shutdown(self) -> bool:
        """Release the executor after workers finish; never waits on the caller."""

        if not self.is_idle():
            return False
        with self._lock:
            if self._executor_closed:
                return True
            self._executor_closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._release_adapter_if_idle()
        return True

    def shutdown(self, *, wait: bool = True) -> None:
        """Test/application teardown helper; UI should use the non-blocking pair."""

        self.begin_shutdown()
        with self._lock:
            if self._executor_closed:
                return
            self._executor_closed = True
        self._executor.shutdown(wait=wait, cancel_futures=True)
        self._release_adapter_if_idle()

    def _enqueue(
        self, reflection_id: str, *, retry_of_attempt_id: str | None
    ) -> TranscriptionAttempt:
        with self._lock:
            if self._closing or self._executor_closed:
                raise RuntimeError("transcription service is shutting down")
        descriptor = self._adapter.descriptor
        row = self._store.create_transcription_attempt(
            reflection_id,
            adapter_id=descriptor.adapter_id,
            adapter_version=descriptor.adapter_version,
            model_id=descriptor.model_id,
            configuration=descriptor.configuration,
            retry_of_attempt_id=retry_of_attempt_id,
        )
        attempt_id = str(row["id"])
        token = CancellationToken()
        with self._lock:
            self._tokens[attempt_id] = token
            try:
                future = self._executor.submit(
                    self._run_attempt,
                    attempt_id,
                    str(row["audio_relative_path"]),
                    str(row["input_audio_sha256"]),
                    int(row["input_audio_byte_length"]),
                    token,
                )
            except Exception as error:
                self._tokens.pop(attempt_id, None)
                self._store.fail_transcription_attempt(
                    attempt_id,
                    code="submission_failed",
                    message=self._safe_failure_message(error),
                )
                raise
            self._futures[attempt_id] = future
        future.add_done_callback(
            lambda _future, current_id=attempt_id: self._worker_finished(current_id)
        )
        return self._attempt(row)

    def _run_attempt(
        self,
        attempt_id: str,
        audio_relative_path: str,
        expected_sha256: str,
        expected_byte_length: int,
        token: CancellationToken,
    ) -> None:
        try:
            try:
                self._store.start_transcription_attempt(attempt_id)
            except RuntimeError:
                return
            token.raise_if_cancelled()
            audio_path = self._resolve_audio_path(audio_relative_path)
            self._verify_audio(
                audio_path,
                expected_sha256=expected_sha256,
                expected_byte_length=expected_byte_length,
            )
            output = self._adapter.transcribe(audio_path, token)
            token.raise_if_cancelled()
            self._store.complete_transcription_attempt(
                attempt_id,
                output.raw_transcript,
                detected_language=output.detected_language,
                result_format=output.result_format,
                details=output.details,
            )
        except TranscriptionCancelled:
            self._finish_cancelled(attempt_id)
        except Exception as error:
            if token.is_cancelled:
                self._finish_cancelled(attempt_id)
                return
            try:
                self._store.fail_transcription_attempt(
                    attempt_id,
                    code="adapter_failed",
                    message=self._safe_failure_message(error),
                )
            except RuntimeError:
                # A concurrent cancel owns the terminal state.
                self._finish_cancelled(attempt_id)

    def _finish_cancelled(self, attempt_id: str) -> None:
        try:
            row = self._store.request_transcription_cancel(attempt_id)
            if row["status"] == "cancel_requested":
                self._store.finish_transcription_cancelled(attempt_id)
        except (KeyError, RuntimeError):
            return

    def _resolve_audio_path(self, relative_path: str) -> Path:
        root = self._store.layout.root.resolve()
        candidate = (root / Path(relative_path)).resolve()
        try:
            candidate.relative_to(root)
        except ValueError as error:
            raise ValueError("transcription audio path escapes the data root") from error
        return candidate

    @staticmethod
    def _verify_audio(
        path: Path, *, expected_sha256: str, expected_byte_length: int
    ) -> None:
        if not path.is_file():
            raise FileNotFoundError("saved original WAV is missing")
        digest = hashlib.sha256()
        byte_length = 0
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                byte_length += len(chunk)
                digest.update(chunk)
        if byte_length != expected_byte_length or digest.hexdigest() != expected_sha256:
            raise ValueError("saved original WAV no longer matches its recorded hash")

    def _worker_finished(self, attempt_id: str) -> None:
        with self._lock:
            self._tokens.pop(attempt_id, None)
            self._futures.pop(attempt_id, None)
        self._release_adapter_if_idle()

    def _release_adapter_if_idle(self) -> None:
        with self._lock:
            if not self._closing or self._futures or self._adapter_closed:
                return
            self._adapter_closed = True
        close = getattr(self._adapter, "close", None)
        if close is not None:
            close()

    def _safe_failure_message(self, error: Exception) -> str:
        message = str(error).strip() or error.__class__.__name__
        message = message.replace("\r", " ").replace("\n", " ")
        root = str(self._store.layout.root)
        for value in {root, root.replace("\\", "/")}:
            message = message.replace(value, "<data-root>")
        return message[:2000]

    @staticmethod
    def _attempt(row: dict[str, object]) -> TranscriptionAttempt:
        return TranscriptionAttempt(
            id=str(row["id"]),
            reflection_id=str(row.get("reflection_id") or ""),
            attempt_number=int(row["attempt_number"]),
            retry_of_attempt_id=(
                None
                if row["retry_of_attempt_id"] is None
                else str(row["retry_of_attempt_id"])
            ),
            status=str(row["status"]),
            adapter_id=str(row["adapter_id"]),
            failure_code=(
                None if row["failure_code"] is None else str(row["failure_code"])
            ),
            failure_message=(
                None
                if row["failure_message"] is None
                else str(row["failure_message"])
            ),
            raw_transcript=(
                None if row["raw_transcript"] is None else str(row["raw_transcript"])
            ),
            detected_language=(
                None
                if row["detected_language"] is None
                else str(row["detected_language"])
            ),
        )


def discover_local_transcription_service(
    store: RecallFrameStore, local_root: Path, *, engine: str | None = None
) -> TranscriptionService | None:
    """Compose the approved local adapter without downloading components."""

    selected = engine or selected_transcription_engine(local_root)
    if selected == "sensevoice":
        adapter = discover_sensevoice_adapter(local_root)
    elif selected == "whisper":
        adapter = discover_whisper_cpp_adapter(local_root, store.layout.temporary)
    else:
        raise ValueError("unknown transcription engine")
    if adapter is None:
        return None
    return TranscriptionService(store, adapter)


def selected_transcription_engine(local_root: Path) -> str:
    path = Path(local_root) / "transcription-engine.json"
    try:
        selected = json.loads(path.read_text(encoding="utf-8"))["engine"]
        return selected if selected in {"sensevoice", "whisper"} else "whisper"
    except (OSError, ValueError, KeyError, TypeError):
        return "whisper"


def save_transcription_engine(local_root: Path, engine: str) -> None:
    if engine not in {"sensevoice", "whisper"}:
        raise ValueError("unknown transcription engine")
    root = Path(local_root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "transcription-engine.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps({"engine": engine}) + "\n", encoding="utf-8")
    temporary.replace(path)


__all__ = [
    "TERMINAL_TRANSCRIPTION_STATES",
    "TranscriptionAttempt",
    "TranscriptionService",
    "discover_local_transcription_service",
]
