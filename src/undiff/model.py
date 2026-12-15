"""Data shared across Undiff's modules."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Segment:
    """A changed region. Lines are 0-based and half-open: before[b0:b1] became after[a0:a1]."""

    b0: int
    b1: int
    a0: int
    a1: int


@dataclass
class FileChange:
    path: str                 # path after the change (posix)
    old_path: str | None      # set for renames
    status: str               # A, M, D, R or T
    before: bytes | None      # None when the file is new
    after: bytes | None       # None when the file was deleted
    hunks: list[Segment] = field(default_factory=list)
    skip: str | None = None   # reason the whole file is not checked


@dataclass
class Piece:
    id: str
    path: str
    segments: list[Segment]
    skip: str | None
    excerpt: str

    @property
    def lines(self) -> list[tuple[int, int]]:
        """1-based line ranges in the changed file. A pure deletion points at the line it follows."""
        result = []
        for s in self.segments:
            if s.a1 > s.a0:
                result.append((s.a0 + 1, s.a1))
            else:
                result.append((max(s.a0, 1), max(s.a0, 1)))
        return result

    def describe_lines(self) -> str:
        parts = []
        for start, end in self.lines:
            parts.append(str(start) if start == end else f"{start}-{end}")
        return ",".join(parts)
