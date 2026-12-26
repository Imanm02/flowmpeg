import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from flowmpeg.ui.files import (
    DirectoryListing,
    FileEntry,
    create_directory,
    list_directory,
)


def test_ui_directory_listing_distinguishes_files_and_folders() -> None:
    entry = FileEntry("clip.mp4", "C:/media/clip.mp4", False, 42, 1.0)
    listing = DirectoryListing("C:/media", "C:/", (entry,), False)

    assert listing.entries[0].directory is False
    assert listing.entries[0].size == 42
    assert listing.truncated is False


def test_ui_directory_listing_sorts_folders_before_files(tmp_path: Path) -> None:
    (tmp_path / "z-folder").mkdir()
    (tmp_path / "a-file.mp4").write_bytes(b"video")

    listing = list_directory(str(tmp_path))

    assert [entry.name for entry in listing.entries] == ["z-folder", "a-file.mp4"]
    assert listing.parent == str(tmp_path.parent)


def test_ui_directory_listing_rejects_files_and_missing_paths(
    tmp_path: Path,
) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")

    with pytest.raises(ValueError, match="not a directory"):
        list_directory(str(source))
    with pytest.raises(ValueError, match="does not exist"):
        list_directory(str(tmp_path / "missing"))


def test_ui_directory_listing_reports_truncation(tmp_path: Path) -> None:
    (tmp_path / "one").touch()
    (tmp_path / "two").touch()

    listing = list_directory(str(tmp_path), limit=1)

    assert len(listing.entries) == 1
    assert listing.truncated is True


def test_ui_directory_discovery_stops_before_sorting_or_statting_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scanned: list[str] = []
    inspected: list[str] = []
    closed: list[bool] = []

    class Entry:
        def __init__(self, name: str) -> None:
            self.name = name

        def stat(self) -> os.stat_result:
            inspected.append(self.name)
            return tmp_path.stat()

    @contextmanager
    def scandir(path: Path) -> Iterator[Iterator[Entry]]:
        assert path == tmp_path.resolve()

        def entries() -> Iterator[Entry]:
            for name in ("z-folder", "a-folder", "not-inspected", "not-discovered"):
                scanned.append(name)
                assert name != "not-discovered"
                yield Entry(name)

        try:
            yield entries()
        finally:
            closed.append(True)

    monkeypatch.setattr("flowmpeg.ui.files.os.scandir", scandir)
    listing = list_directory(str(tmp_path), limit=2)

    assert scanned == ["z-folder", "a-folder", "not-inspected"]
    assert inspected == ["z-folder", "a-folder"]
    assert [entry.name for entry in listing.entries] == ["a-folder", "z-folder"]
    assert listing.truncated is True
    assert closed == [True]


def test_ui_directory_listing_skips_unreadable_children_without_scanning_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Entry:
        name = "unreadable.mp4"

        def stat(self) -> os.stat_result:
            raise PermissionError("entry cannot be read")

    @contextmanager
    def scandir(path: Path) -> Iterator[Iterator[Entry]]:
        del path
        yield iter((Entry(), Entry()))

    monkeypatch.setattr("flowmpeg.ui.files.os.scandir", scandir)
    listing = list_directory(str(tmp_path), limit=1)

    assert listing.entries == ()
    assert listing.truncated is True


@pytest.mark.parametrize("limit", [True, 1.5, "1", None, 0, 1001])
def test_ui_directory_listing_validates_limits(limit: int) -> None:
    with pytest.raises(ValueError, match="out of range"):
        list_directory(limit=limit)


def test_ui_creates_a_direct_child_folder(tmp_path: Path) -> None:
    created = create_directory(str(tmp_path), "exports")

    assert Path(created) == tmp_path / "exports"
    assert Path(created).is_dir()


@pytest.mark.parametrize("name", ["", ".", "..", "a/b", "a\\b", "bad\nname"])
def test_ui_rejects_unsafe_new_folder_names(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="plain path component"):
        create_directory(str(tmp_path), name)
