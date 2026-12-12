from __future__ import annotations

import io
import tempfile
import time
import unittest
import wave
from pathlib import Path
from threading import Event

from recallframe.application import TranscriptionService
from recallframe.storage import RecallFrameStore
from recallframe.transcription import (
    AdapterDescriptor,
    CancellationToken,
    TranscriptionOutput,
)


def _synthetic_wav() -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(16_000)
        stream.writeframes(b"\x01\x00" * 320)
    return output.getvalue()


class _SequenceAdapter:
    descriptor = AdapterDescriptor("fake.sequence", "1")

    def __init__(self, outcomes: list[TranscriptionOutput | Exception]) -> None:
        self.outcomes = outcomes
        self.paths: list[Path] = []

    def transcribe(
        self, audio_path: Path, cancellation: CancellationToken
    ) -> TranscriptionOutput:
        cancellation.raise_if_cancelled()
        self.paths.append(audio_path)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _LateResultAdapter:
    descriptor = AdapterDescriptor("fake.late-result", "1")

    def __init__(self) -> None:
        self.started = Event()
        self.release = Event()

    def transcribe(
        self, audio_path: Path, cancellation: CancellationToken
    ) -> TranscriptionOutput:
        self.started.set()
        if not self.release.wait(3):
            raise TimeoutError("synthetic adapter release timed out")
        return TranscriptionOutput("result returned after cancellation")


class _CooperativeBlockingAdapter:
    descriptor = AdapterDescriptor("fake.cooperative", "1")

    def __init__(self) -> None:
        self.started = Event()

    def transcribe(
        self, audio_path: Path, cancellation: CancellationToken
    ) -> TranscriptionOutput:
        self.started.set()
        while not cancellation.is_cancelled:
            time.sleep(0.005)
        cancellation.raise_if_cancelled()
        raise AssertionError("unreachable")


class TranscriptionServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.store = RecallFrameStore(Path(self.temporary.name) / "synthetic-store")
        self.store.initialize()
        self.course_id = self.store.create_course("Synthetic course")
        self.reflection_id = self.store.create_reflection(self.course_id, 1_234)
        self.audio_bytes = _synthetic_wav()
        self.audio_asset_id = self.store.write_asset(
            "assets/audio/synthetic-transcription.wav",
            self.audio_bytes,
            kind="audio",
            media_type="audio/wav",
        )
        self.store.add_original_reflection(
            self.reflection_id, self.audio_asset_id, None
        )
        self.services: list[TranscriptionService] = []

    def tearDown(self) -> None:
        for service in self.services:
            service.shutdown()
        self.temporary.cleanup()

    def _service(self, adapter) -> TranscriptionService:
        service = TranscriptionService(self.store, adapter)
        self.services.append(service)
        return service

    def _wait_for_status(
        self, service: TranscriptionService, expected: str, timeout: float = 3
    ):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            attempts = service.attempts(self.reflection_id)
            if attempts and attempts[-1].status == expected:
                return attempts[-1]
            time.sleep(0.01)
        self.fail(f"transcription did not reach {expected}")

    def test_synthetic_wav_succeeds_without_rewriting_original_record(self) -> None:
        adapter = _SequenceAdapter(
            [TranscriptionOutput("deterministic transcript", "en")]
        )
        service = self._service(adapter)

        queued = service.start(self.reflection_id)
        succeeded = self._wait_for_status(service, "succeeded")

        self.assertEqual(queued.attempt_number, 1)
        self.assertEqual(succeeded.raw_transcript, "deterministic transcript")
        self.assertEqual(succeeded.detected_language, "en")
        self.assertEqual(adapter.paths[0].read_bytes(), self.audio_bytes)
        with self.store.connect() as connection:
            original = connection.execute(
                """SELECT raw_transcript, transcript_engine
                   FROM original_reflections WHERE reflection_id = ?""",
                (self.reflection_id,),
            ).fetchone()
            reflection_count = connection.execute(
                "SELECT count(*) FROM reflections"
            ).fetchone()[0]
        self.assertEqual(tuple(original), (None, None))
        self.assertEqual(reflection_count, 1)

    def test_failure_is_visible_and_retry_keeps_the_failed_attempt(self) -> None:
        adapter = _SequenceAdapter(
            [
                RuntimeError("synthetic engine failure"),
                TranscriptionOutput("retry succeeded", "en"),
            ]
        )
        service = self._service(adapter)

        service.start(self.reflection_id)
        failed = self._wait_for_status(service, "failed")
        retried = service.retry(self.reflection_id)
        succeeded = self._wait_for_status(service, "succeeded")

        self.assertEqual(failed.failure_code, "adapter_failed")
        self.assertEqual(failed.failure_message, "synthetic engine failure")
        self.assertEqual(retried.attempt_number, 2)
        self.assertEqual(retried.retry_of_attempt_id, failed.id)
        self.assertEqual(succeeded.raw_transcript, "retry succeeded")
        attempts = service.attempts(self.reflection_id)
        self.assertEqual(
            [(attempt.attempt_number, attempt.status) for attempt in attempts],
            [(1, "failed"), (2, "succeeded")],
        )
        audio = self.store.get_original_audio_for_reflection(self.reflection_id)
        self.assertEqual(
            (self.store.layout.root / str(audio["audio_relative_path"])).read_bytes(),
            self.audio_bytes,
        )

    def test_cancelled_attempt_discards_a_late_adapter_result(self) -> None:
        adapter = _LateResultAdapter()
        service = self._service(adapter)

        attempt = service.start(self.reflection_id)
        self.assertTrue(adapter.started.wait(1))
        requested = service.cancel(attempt.id)
        self.assertEqual(requested.status, "cancel_requested")
        adapter.release.set()
        cancelled = self._wait_for_status(service, "cancelled")

        self.assertIsNone(cancelled.raw_transcript)
        with self.store.connect() as connection:
            result_count = connection.execute(
                "SELECT count(*) FROM transcription_results"
            ).fetchone()[0]
        self.assertEqual(result_count, 0)

    def test_non_blocking_shutdown_cancels_worker_then_becomes_idle(self) -> None:
        adapter = _CooperativeBlockingAdapter()
        service = self._service(adapter)
        service.start(self.reflection_id)
        self.assertTrue(adapter.started.wait(1))

        started = time.monotonic()
        service.begin_shutdown()
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.25)
        self._wait_for_status(service, "cancelled")
        deadline = time.monotonic() + 2
        while not service.is_idle() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(service.is_idle())
        self.assertTrue(service.finish_shutdown())

    def test_startup_marks_abandoned_attempt_interrupted_without_autoretry(self) -> None:
        queued = self.store.create_transcription_attempt(
            self.reflection_id, adapter_id="fake.abandoned"
        )
        adapter = _SequenceAdapter([TranscriptionOutput("must not run")])

        service = self._service(adapter)

        attempt = service.attempts(self.reflection_id)[0]
        self.assertEqual(attempt.id, queued["id"])
        self.assertEqual(attempt.status, "interrupted")
        self.assertEqual(attempt.failure_code, "process_interrupted")
        self.assertEqual(adapter.paths, [])


if __name__ == "__main__":
    unittest.main()
