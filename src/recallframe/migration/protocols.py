"""Legacy migration boundary; no legacy implementation belongs in milestone 1."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Protocol


class LegacyImportAdapter(Protocol):
    """Read-only adapter whose normalized records are written to a new store."""

    source_kind: str

    def inspect(self) -> Mapping[str, object]: ...

    def iter_normalized_records(self) -> Iterable[Mapping[str, object]]: ...
