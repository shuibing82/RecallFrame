from __future__ import annotations

import io
import math
import struct
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path

from recallframe.application import (
    TranscriptionService,
    discover_local_transcription_service,
)
from recallframe.storage import RecallFrameStore
from recallframe.transcription import (
    CancellationToken,
    TranscriptionCancelled,
    WhisperCppAdapter,
    discover_whisper_cpp_adapter,
)


FAKE_CLI = r'''from __future__ import annotations
import json
import sys
import time
import wave
from pathlib import Path

args = sys.argv[1:]
def value(flag: str) -> str:
    return args[args.index(flag) + 1]

model = Path(value("-m"))
audio = Path(value("-f"))
output = Path(value("-of"))
mode = model.read_text(encoding="utf-8").strip()
if mode == "failure":
    print(f"synthetic failure model={model} audio={audio} output={output}", file=sys.stderr)
    raise SystemExit(7)
if mode == "sleep":
    model.with_suffix(".started").write_text("started", encoding="utf-8")
    time.sleep(30)
with wave.open(str(audio), "rb") as stream:
    if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (1, 2, 16000):
        print("unexpected input format", file=sys.stderr)
        raise SystemExit(8)
payload = {
    "result": {"language": "zh"},
    "transcription": [
        {
            "timestamps": {"from": "00:00:00,000", "to": "00:00:01,000"},
            "text": " 合成转写成功",
        }
    ],
}
Path(f"{output}.json").write_text(
    json.dumps(payload, ensure_ascii=False), encoding="utf-8"
)
'''


def _synthetic_wav(sample_rate: int = 48_000) -> bytes:
    frames = bytearray()
    for index in range(sample_rate // 20):
        sample = int(2_000 * math.sin(2 * math.pi * 440 * index / sample_rate))
        frames.extend(struct.pack("<h", sample))
    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(sample_rate)
        stream.writeframes(bytes(frames))
    return output.getvalue()


class WhisperCppAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.script = self.root / "fake_whisper_cli.py"
        self.script.write_text(FAKE_CLI, encoding="utf-8")
        self.model = self.root / "fake-model.bin"
        self.working = self.root / "working"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _adapter(self, mode: str) -> WhisperCppAdapter:
        self.model.write_text(mode, encoding="utf-8")
        return WhisperCppAdapter(
            (sys.executable, self.script),
            self.model,
            self.working,
            version="synthetic",
            language="zh",
            threads=2,
            poll_interval_seconds=0.01,
        )

    def test_resamples_48khz_wav_and_parses_path_free_json(self) -> None:
        audio = self.root / "input.wav"
        original = _synthetic_wav()
        audio.write_bytes(original)

        output = self._adapter("success").transcribe(audio, CancellationToken())

        self.assertEqual(output.raw_transcript, "合成转写成功")
        self.assertEqual(output.detected_language, "zh")
        self.assertEqual(output.result_format, "whisper_cpp_json_v1")
        self.assertEqual(
            output.details,
            {
                "segments": [
                    {
                        "text": " 合成转写成功",
                        "from": "00:00:00,000",
                        "to": "00:00:01,000",
                    }
                ]
            },
        )
        self.assertEqual(audio.read_bytes(), original)
        self.assertEqual(list(self.working.iterdir()), [])

    def test_failure_redacts_runtime_model_audio_and_temporary_paths(self) -> None:
        audio = self.root / "input.wav"
        audio.write_bytes(_synthetic_wav(16_000))

        with self.assertRaisesRegex(RuntimeError, "exited with code 7") as raised:
            self._adapter("failure").transcribe(audio, CancellationToken())

        message = str(raised.exception)
        self.assertNotIn(str(self.root), message)
        self.assertIn("<model>", message)
        self.assertIn("<audio>", message)
        self.assertEqual(list(self.working.iterdir()), [])

    def test_process_start_failure_does_not_expose_the_runtime_path(self) -> None:
        audio = self.root / "input.wav"
        audio.write_bytes(_synthetic_wav(16_000))
        broken_executable = self.root / "broken-whisper.exe"
        broken_executable.write_bytes(b"not an executable")
        self.model.write_text("success", encoding="utf-8")
        adapter = WhisperCppAdapter(
            (broken_executable,), self.model, self.working, version="synthetic"
        )

        with self.assertRaisesRegex(RuntimeError, "could not start") as raised:
            adapter.transcribe(audio, CancellationToken())

        self.assertNotIn(str(self.root), str(raised.exception))
        self.assertEqual(list(self.working.iterdir()), [])

    def test_cancellation_terminates_the_child_process_and_cleans_temporary_files(
        self,
    ) -> None:
        audio = self.root / "input.wav"
        audio.write_bytes(_synthetic_wav(16_000))
        adapter = self._adapter("sleep")
        cancellation = CancellationToken()
        errors: list[BaseException] = []

        def run() -> None:
            try:
                adapter.transcribe(audio, cancellation)
            except BaseException as error:  # captured for the test thread
                errors.append(error)

        worker = threading.Thread(target=run)
        worker.start()
        marker = self.model.with_suffix(".started")
        deadline = time.monotonic() + 3
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(marker.exists())
        started = time.monotonic()
        cancellation.cancel()
        worker.join(3)

        self.assertFalse(worker.is_alive())
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], TranscriptionCancelled)
        self.assertEqual(list(self.working.iterdir()), [])

    def test_discovery_is_local_only_and_does_not_validate_until_work_starts(
        self,
    ) -> None:
        executable = (
            self.root
            / "runtime"
            / "whisper.cpp"
            / "v1.9.2"
            / "Release"
            / "whisper-cli.exe"
        )
        executable.parent.mkdir(parents=True)
        executable.write_bytes(b"synthetic executable")
        model = self.root / "models" / "whisper.cpp" / "ggml-small.bin"
        model.parent.mkdir(parents=True)
        model.write_bytes(b"synthetic model")

        adapter = discover_whisper_cpp_adapter(self.root, self.working)

        self.assertIsNotNone(adapter)
        assert adapter is not None
        self.assertEqual(adapter.descriptor.adapter_id, "whisper.cpp.cli")
        self.assertIn("sha256:", adapter.descriptor.model_id or "")

        store = RecallFrameStore(self.root / "store")
        store.initialize()
        service = discover_local_transcription_service(store, self.root)
        self.assertIsNotNone(service)
        assert service is not None
        service.shutdown()

    def test_application_service_preserves_failed_attempt_then_retries_process(
        self,
    ) -> None:
        store = RecallFrameStore(self.root / "store")
        store.initialize()
        course_id = store.create_course("Synthetic course")
        reflection_id = store.create_reflection(course_id, 1_234)
        audio_bytes = _synthetic_wav()
        asset_id = store.write_asset(
            "assets/audio/process-retry.wav",
            audio_bytes,
            kind="audio",
            media_type="audio/wav",
        )
        store.add_original_reflection(reflection_id, asset_id, None)
        adapter = self._adapter("failure")
        service = TranscriptionService(store, adapter)
        try:
            service.start(reflection_id)
            failed = self._wait_for_status(service, reflection_id, "failed")
            self.model.write_text("success", encoding="utf-8")
            service.retry(reflection_id)
            succeeded = self._wait_for_status(service, reflection_id, "succeeded")

            self.assertEqual(failed.failure_code, "adapter_failed")
            self.assertEqual(succeeded.raw_transcript, "合成转写成功")
            self.assertEqual(
                [attempt.status for attempt in service.attempts(reflection_id)],
                ["failed", "succeeded"],
            )
            saved_audio = store.get_original_audio_for_reflection(reflection_id)
            self.assertEqual(
                (store.layout.root / str(saved_audio["audio_relative_path"])).read_bytes(),
                audio_bytes,
            )
        finally:
            service.shutdown()

    def _wait_for_status(
        self,
        service: TranscriptionService,
        reflection_id: str,
        expected: str,
        timeout: float = 3,
    ):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            attempts = service.attempts(reflection_id)
            if attempts and attempts[-1].status == expected:
                return attempts[-1]
            time.sleep(0.01)
        self.fail(f"transcription did not reach {expected}")


if __name__ == "__main__":
    unittest.main()
