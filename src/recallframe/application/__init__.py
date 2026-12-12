"""In-process application services for RecallFrame."""

from .ai_comparison import (
    GPTAnalysisMaterials,
    GPTAnalysisPackage,
    GPTAnalysisResult,
    GPTAnalysisService,
    GPTUnderstandingSnapshot,
)
from .capture import CaptureComposerService, CaptureRecord, UnderstandingSnapshot
from .playback import (
    CandidateRelinkCheck,
    LockedPlaybackPoint,
    PlaybackBackend,
    PlaybackService,
    RegisteredVideo,
    RegisteredVideoEntry,
    VideoLibraryService,
)
from .transcription import (
    TERMINAL_TRANSCRIPTION_STATES,
    TranscriptionAttempt,
    TranscriptionService,
    discover_local_transcription_service,
)

__all__ = [
    "CandidateRelinkCheck",
    "CaptureComposerService",
    "CaptureRecord",
    "GPTAnalysisMaterials",
    "GPTAnalysisPackage",
    "GPTAnalysisResult",
    "GPTAnalysisService",
    "GPTUnderstandingSnapshot",
    "LockedPlaybackPoint",
    "PlaybackBackend",
    "PlaybackService",
    "RegisteredVideo",
    "RegisteredVideoEntry",
    "TERMINAL_TRANSCRIPTION_STATES",
    "TranscriptionAttempt",
    "TranscriptionService",
    "UnderstandingSnapshot",
    "VideoLibraryService",
    "discover_local_transcription_service",
]
