"""Local whisper.cpp command adapter with process-level cancellation."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import warnings
import wave
from pathlib import Path
from threading import Lock
from typing import Sequence

from .contracts import (
    AdapterDescriptor,
    CancellationToken,
    TranscriptionCancelled,
    TranscriptionOutput,
)


WHISPER_CPP_VERSION = "1.9.2"
WHISPER_CPP_CLI_SHA256 = (
    "95e3c0b0e778ad9499eb0125f97c1dcf437dd9eb4ea77050b043574f93c2631d"
)
WHISPER_SMALL_SHA256 = (
    "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b"
)
WHISPER_SAMPLE_RATE = 16_000


class WhisperCppAdapter:
    """Run one verified local whisper.cpp CLI process per attempt."""

    def __init__(
        self,
        command: Sequence[str | Path],
        model_path: Path,
        temporary_root: Path,
        *,
        version: str = WHISPER_CPP_VERSION,
        language: str = "zh",
        threads: int = 4,
        expected_executable_sha256: str | None = None,
        expected_model_sha256: str | None = None,
        poll_interval_seconds: float = 0.05,
    ) -> None:
        if not command:
            raise ValueError("whisper.cpp command must not be empty")
        if threads < 1:
            raise ValueError("threads must be positive")
        if poll_interval_seconds <= 0:
            raise ValueError("poll interval must be positive")
        self._command = tuple(str(part) for part in command)
        self._model_path = Path(model_path).resolve()
        self._temporary_root = Path(temporary_root).resolve()
        self._version = version
        self._language = language
        self._threads = threads
        self._expected_executable_sha256 = self._normalized_hash(
            expected_executable_sha256
        )
        self._expected_model_sha256 = self._normalized_hash(expected_model_sha256)
        self._poll_interval_seconds = poll_interval_seconds
        self._verification_lock = Lock()
        self._verified_signatures: dict[Path, tuple[int, int]] = {}

    @property
    def descriptor(self) -> AdapterDescriptor:
        model_hash = self._expected_model_sha256
        model_id = self._model_path.name
        if model_hash is not None:
            model_id = f"{model_id}@sha256:{model_hash}"
        return AdapterDescriptor(
            adapter_id="whisper.cpp.cli",
            adapter_version=self._version,
            model_id=model_id,
            configuration={
                "language": self._language,
                "threads": self._threads,
                "device": "cpu",
                "input_audio": "pcm_s16le_mono_16000",
                "result_format": "whisper_cpp_json_v1",
            },
        )

    def transcribe(
        self, audio_path: Path, cancellation: CancellationToken
    ) -> TranscriptionOutput:
        cancellation.raise_if_cancelled()
        self._verify_installation(cancellation)
        self._temporary_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix="whisper-cpp-", dir=self._temporary_root
        ) as temporary_directory:
            working_root = Path(temporary_directory)
            prepared_audio = self._prepare_audio(
                Path(audio_path), working_root, cancellation
            )
            output_base = working_root / "result"
            command = [
                *self._command,
                "-m",
                str(self._model_path),
                "-f",
                str(prepared_audio),
                "-l",
                self._language,
                "-t",
                str(self._threads),
                "-ng",
                "-ojf",
                "-of",
                str(output_base),
                "-nt",
                "-np",
            ]
            try:
                process = subprocess.Popen(
                    command,
                    cwd=working_root,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError as error:
                detail = self._sanitized_process_detail(
                    str(error), prepared_audio, working_root
                )
                raise RuntimeError(f"whisper.cpp could not start: {detail}") from error
            stdout, stderr = self._communicate(process, cancellation)
            if process.returncode != 0:
                detail = self._sanitized_process_detail(
                    stderr or stdout, prepared_audio, working_root
                )
                raise RuntimeError(
                    f"whisper.cpp exited with code {process.returncode}: {detail}"
                )
            cancellation.raise_if_cancelled()
            result_path = Path(f"{output_base}.json")
            if not result_path.is_file():
                raise RuntimeError("whisper.cpp did not create its JSON result")
            try:
                payload = json.loads(result_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as error:
                raise RuntimeError("whisper.cpp returned invalid JSON") from error
            return self._parse_output(payload)

    def _verify_installation(self, cancellation: CancellationToken) -> None:
        with self._verification_lock:
            executable_path = Path(self._command[0])
            if not executable_path.is_file():
                raise FileNotFoundError("whisper.cpp executable is missing")
            if not self._model_path.is_file():
                raise FileNotFoundError("Whisper model is missing")
            signatures = {
                executable_path: self._file_signature(executable_path),
                self._model_path: self._file_signature(self._model_path),
            }
            if signatures == self._verified_signatures:
                return
            self._verify_hash(
                executable_path,
                self._expected_executable_sha256,
                "whisper.cpp executable",
                cancellation,
            )
            self._verify_hash(
                self._model_path,
                self._expected_model_sha256,
                "Whisper model",
                cancellation,
            )
            self._verified_signatures = signatures

    @staticmethod
    def _verify_hash(
        path: Path,
        expected: str | None,
        label: str,
        cancellation: CancellationToken,
    ) -> None:
        if expected is None:
            return
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                cancellation.raise_if_cancelled()
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError(f"{label} failed its SHA-256 check")

    @staticmethod
    def _prepare_audio(
        source: Path, temporary_root: Path, cancellation: CancellationToken
    ) -> Path:
        cancellation.raise_if_cancelled()
        try:
            source_stream = wave.open(str(source), "rb")
        except (OSError, EOFError, wave.Error) as error:
            raise ValueError("saved audio is not a readable PCM WAV") from error
        with source_stream:
            channels = source_stream.getnchannels()
            sample_width = source_stream.getsampwidth()
            sample_rate = source_stream.getframerate()
            compression = source_stream.getcomptype()
            if channels != 1 or sample_width != 2 or compression != "NONE":
                raise ValueError("saved audio must be mono 16-bit PCM WAV")
            if sample_rate == WHISPER_SAMPLE_RATE:
                return source
            if sample_rate <= 0:
                raise ValueError("saved audio has an invalid sample rate")
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", DeprecationWarning)
                    import audioop
            except ImportError as error:  # pragma: no cover - Python 3.12 provides it
                raise RuntimeError("PCM resampling is unavailable") from error
            prepared = temporary_root / "input-16000.wav"
            with wave.open(str(prepared), "wb") as destination:
                destination.setnchannels(1)
                destination.setsampwidth(2)
                destination.setframerate(WHISPER_SAMPLE_RATE)
                state = None
                while True:
                    cancellation.raise_if_cancelled()
                    frames = source_stream.readframes(48_000)
                    if not frames:
                        break
                    converted, state = audioop.ratecv(
                        frames,
                        sample_width,
                        channels,
                        sample_rate,
                        WHISPER_SAMPLE_RATE,
                        state,
                    )
                    destination.writeframesraw(converted)
                destination.writeframes(b"")
            cancellation.raise_if_cancelled()
            return prepared

    def _communicate(
        self, process: subprocess.Popen[str], cancellation: CancellationToken
    ) -> tuple[str, str]:
        while True:
            if cancellation.is_cancelled:
                self._terminate(process)
                raise TranscriptionCancelled("transcription was cancelled")
            try:
                return process.communicate(timeout=self._poll_interval_seconds)
            except subprocess.TimeoutExpired:
                continue

    @staticmethod
    def _terminate(process: subprocess.Popen[str]) -> None:
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()

    def _sanitized_process_detail(
        self, value: str, prepared_audio: Path, working_root: Path
    ) -> str:
        detail = " ".join(value.replace("\r", " ").replace("\n", " ").split())
        replacements = {
            str(self._model_path): "<model>",
            str(prepared_audio): "<audio>",
            str(working_root): "<temporary>",
        }
        for part in self._command:
            command_path = Path(part)
            if command_path.is_absolute():
                replacements[str(command_path)] = "<runtime>"
        for path in sorted(replacements, key=len, reverse=True):
            replacement = replacements[path]
            detail = detail.replace(path, replacement)
            detail = detail.replace(path.replace("\\", "/"), replacement)
        return (detail or "no diagnostic output")[:2000]

    @staticmethod
    def _parse_output(payload: object) -> TranscriptionOutput:
        if not isinstance(payload, dict):
            raise RuntimeError("whisper.cpp JSON result must be an object")
        transcription = payload.get("transcription")
        if not isinstance(transcription, list):
            raise RuntimeError("whisper.cpp JSON result has no transcription list")
        texts: list[str] = []
        segments: list[dict[str, object]] = []
        for item in transcription:
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                raise RuntimeError("whisper.cpp JSON result has an invalid segment")
            text = str(item["text"])
            texts.append(text)
            segment: dict[str, object] = {"text": text}
            timestamps = item.get("timestamps")
            if isinstance(timestamps, dict):
                start = timestamps.get("from")
                end = timestamps.get("to")
                if isinstance(start, str):
                    segment["from"] = start
                if isinstance(end, str):
                    segment["to"] = end
            segments.append(segment)
        detected_language = None
        result = payload.get("result")
        if isinstance(result, dict) and isinstance(result.get("language"), str):
            detected_language = str(result["language"])
        return TranscriptionOutput(
            raw_transcript="".join(texts).strip(),
            detected_language=detected_language,
            result_format="whisper_cpp_json_v1",
            details={"segments": segments},
        )

    @staticmethod
    def _normalized_hash(value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower()
        if len(normalized) != 64 or any(
            character not in "0123456789abcdef" for character in normalized
        ):
            raise ValueError("expected SHA-256 must contain 64 hexadecimal characters")
        return normalized

    @staticmethod
    def _file_signature(path: Path) -> tuple[int, int]:
        stat = path.stat()
        return stat.st_size, stat.st_mtime_ns


def discover_whisper_cpp_adapter(
    local_root: Path, temporary_root: Path
) -> WhisperCppAdapter | None:
    """Return the approved local installation without downloading anything."""

    root = Path(local_root).resolve()
    executable = (
        root
        / "runtime"
        / "whisper.cpp"
        / f"v{WHISPER_CPP_VERSION}"
        / "Release"
        / "whisper-cli.exe"
    )
    model = root / "models" / "whisper.cpp" / "ggml-small.bin"
    if not executable.is_file() or not model.is_file():
        return None
    return WhisperCppAdapter(
        (executable,),
        model,
        temporary_root,
        version=WHISPER_CPP_VERSION,
        language="zh",
        threads=max(1, min(8, os.cpu_count() or 4)),
        expected_executable_sha256=WHISPER_CPP_CLI_SHA256,
        expected_model_sha256=WHISPER_SMALL_SHA256,
    )


__all__ = [
    "WHISPER_CPP_CLI_SHA256",
    "WHISPER_CPP_VERSION",
    "WHISPER_SAMPLE_RATE",
    "WHISPER_SMALL_SHA256",
    "WhisperCppAdapter",
    "discover_whisper_cpp_adapter",
]
