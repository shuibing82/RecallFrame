"""Private on-disk layout used by the local application store."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class StorageLayout:
    """Resolved paths below one caller-owned data root."""

    root: Path

    @property
    def database(self) -> Path:
        return self.root / "recallframe.sqlite3"

    @property
    def assets(self) -> Path:
        return self.root / "assets"

    @property
    def audio(self) -> Path:
        return self.assets / "audio"

    @property
    def frames(self) -> Path:
        return self.assets / "frames"

    @property
    def screenshots(self) -> Path:
        return self.assets / "screenshots"

    @property
    def exports(self) -> Path:
        return self.root / "exports"

    @property
    def trash(self) -> Path:
        return self.root / "trash"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    @property
    def temporary(self) -> Path:
        return self.root / "tmp"

    def ensure(self) -> None:
        """Create the private directory tree without adding example user data."""

        for path in (
            self.root,
            self.audio,
            self.frames,
            self.screenshots,
            self.exports,
            self.trash,
            self.backups,
            self.temporary,
        ):
            path.mkdir(parents=True, exist_ok=True)
