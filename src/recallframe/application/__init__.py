"""In-process application services for RecallFrame."""

from .ai_comparison import (
    AgentAnalysisMaterials,
    AgentAnalysisPackage,
    AgentAnalysisResult,
    AgentAnalysisService,
    AgentUnderstandingSnapshot,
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
    "AgentAnalysisMaterials",
    "AgentAnalysisPackage",
    "AgentAnalysisResult",
    "AgentAnalysisService",
    "AgentUnderstandingSnapshot",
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
