"""Local path browsing for command form fields."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from itertools import islice
from pathlib import Path, PureWindowsPath

MAX_DIRECTORY_ENTRIES = 1000


@dataclass(frozen=True, slots=True)
class FileEntry:
    """One child path shown in the local file browser."""

    name: str
    path: str
    directory: bool
    size: int | None
    modified_at: float | None


@dataclass(frozen=True, slots=True)
class DirectoryListing:
    """A bounded view of one local directory."""

    path: str
    parent: str | None
    entries: tuple[FileEntry, ...]
    truncated: bool


def list_directory(
    requested_path: str | None = None,
    *,
    limit: int = MAX_DIRECTORY_ENTRIES,
) -> DirectoryListing:
    """List one local directory without reading file contents."""

    if type(limit) is not int or not 1 <= limit <= MAX_DIRECTORY_ENTRIES:
        raise ValueError("directory limit is out of range")
    path = Path.cwd() if not requested_path else Path(requested_path).expanduser()
    path = path.resolve()
    if not path.exists():
        raise ValueError("directory does not exist")
    if not path.is_dir():
        raise ValueError("path is not a directory")
    entries: list[FileEntry] = []
    with os.scandir(path) as children:
        sampled = tuple(islice(children, limit + 1))
        for child in sampled[:limit]:
            try:
                metadata = child.stat()
                directory = stat.S_ISDIR(metadata.st_mode)
                entries.append(
                    FileEntry(
                        name=child.name,
                        path=str(path / child.name),
                        directory=directory,
                        size=None if directory else metadata.st_size,
                        modified_at=metadata.st_mtime,
                    )
                )
            except OSError:
                continue
    entries.sort(key=lambda entry: (not entry.directory, entry.name.casefold()))
    parent = None if path.parent == path else str(path.parent)
    return DirectoryListing(
        path=str(path),
        parent=parent,
        entries=tuple(entries),
        truncated=len(sampled) > limit,
    )


def create_directory(parent_path: str, name: str) -> str:
    """Create one direct child folder after strict name checks."""

    if (
        not name
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or PureWindowsPath(name).drive
        or any(ord(character) < 32 for character in name)
    ):
        raise ValueError("folder name must be one plain path component")
    parent = Path(parent_path).expanduser().resolve()
    if not parent.is_dir():
        raise ValueError("parent path is not a directory")
    target = parent / name
    if target.exists():
        raise ValueError("folder already exists")
    target.mkdir()
    return str(target.resolve())


__all__ = [
    "DirectoryListing",
    "FileEntry",
    "MAX_DIRECTORY_ENTRIES",
    "create_directory",
    "list_directory",
]
