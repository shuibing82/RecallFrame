"""Local media inspection without UI or playback-framework dependencies."""

from .inspection import VideoFileInfo, inspect_video_file

__all__ = ["VideoFileInfo", "inspect_video_file"]
