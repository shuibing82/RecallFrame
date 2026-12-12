"""Replaceable local transcription contracts."""

from .contracts import (
    AdapterDescriptor,
    CancellationToken,
    LocalTranscriptionAdapter,
    TranscriptionCancelled,
    TranscriptionOutput,
)
from .whisper_cpp import (
    WHISPER_CPP_CLI_SHA256,
    WHISPER_CPP_VERSION,
    WHISPER_SMALL_SHA256,
    WhisperCppAdapter,
    discover_whisper_cpp_adapter,
)

__all__ = [
    "AdapterDescriptor",
    "CancellationToken",
    "LocalTranscriptionAdapter",
    "TranscriptionCancelled",
    "TranscriptionOutput",
    "WHISPER_CPP_CLI_SHA256",
    "WHISPER_CPP_VERSION",
    "WHISPER_SMALL_SHA256",
    "WhisperCppAdapter",
    "discover_whisper_cpp_adapter",
]
