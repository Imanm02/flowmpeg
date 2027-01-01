from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from flowmpeg.artifacts import (
    _publish_replacement,
    _remove_created_tree,
    dash_package,
    frame_sequence,
    hls_package,
)
from flowmpeg.errors import OutputExistsError
from flowmpeg.plan import Plan
from flowmpeg.runner import RunResult


def _link(alias: Path, target: Path, kind: str) -> None:
    if kind == "junction":
        if os.name != "nt":
            pytest.skip("Junctions require Windows")
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(alias), str(target)],
            check=True,
            capture_output=True,
            timeout=10,
        )
    else:
        try:
            alias.symlink_to(target, target_is_directory=True)
        except OSError as error:
            pytest.skip(f"Directory symlinks are unavailable: {error}")


def _unlink(alias: Path, kind: str) -> None:
    if kind == "junction":
        alias.rmdir()
    else:
        alias.unlink()


def _owned(root: Path, factory: Any) -> None:
    root.mkdir()
    kind = (
        "frames"
        if factory is frame_sequence
        else ("hls" if factory is hls_package else "dash")
    )
    name = {
        "frames": "frame-000001.jpg",
        "hls": "index.m3u8",
        "dash": "manifest.mpd",
    }[kind]
    (root / name).write_bytes(b"original media")
    marker = {"schema_version": 1, "kind": kind, "files": [name]}
    marker["pattern" if kind == "frames" else "manifest"] = name
    (root / ".flowmpeg-artifacts.json").write_text(json.dumps(marker), encoding="utf-8")


@pytest.mark.parametrize("factory", [hls_package, dash_package, frame_sequence])
@pytest.mark.parametrize("kind", ["symlink", "junction"])
@pytest.mark.parametrize("dangling", [False, True])
def test_linked_artifact_output_is_rejected_before_encoding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    factory: Any,
    kind: str,
    dangling: bool,
) -> None:
    target = tmp_path / "real"
    if not dangling:
        _owned(target, factory)
    alias = tmp_path / "alias"
    _link(alias, target, kind)
    monkeypatch.setattr(Plan, "run", lambda *a, **k: pytest.fail("No encoder"))
    try:
        with pytest.raises(OutputExistsError, match="filesystem link"):
            factory("input.mp4", alias, overwrite=True).run()
        if not dangling:
            assert (target / ".flowmpeg-artifacts.json").is_file()
            assert (
                next(
                    path for path in target.iterdir() if path.suffix != ".json"
                ).read_bytes()
                == b"original media"
            )
        else:
            assert not target.exists()
        assert not tuple(tmp_path.glob(".real.flowmpeg-*"))
    finally:
        _unlink(alias, kind)


@pytest.mark.parametrize("factory", [hls_package, dash_package, frame_sequence])
@pytest.mark.parametrize("kind", ["symlink", "junction"])
def test_artifact_replacement_rechecks_output_links_before_publication(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    factory: Any,
    kind: str,
) -> None:
    # Create the link first so unavailable symlink privileges skip without a job.
    external = tmp_path / "external"
    external.mkdir()
    personal = external / "personal.txt"
    personal.write_bytes(b"keep personal file")
    alias = tmp_path / "alias-check"
    _link(alias, external, kind)
    _unlink(alias, kind)
    target = tmp_path / "delivery"
    _owned(target, factory)
    previous = tmp_path / "previous"

    def run(plan: Plan, **kwargs: object) -> RunResult:
        del kwargs
        destination = Path(plan.outputs[0].destination)
        if factory is frame_sequence:
            destination = destination.parent / "frame-000001.jpg"
        destination.write_bytes(b"new media")
        target.rename(previous)
        _link(target, external, kind)
        return RunResult(0, 0.1, "", None, (str(destination),))

    monkeypatch.setattr(Plan, "run", run)
    try:
        with pytest.raises(OutputExistsError, match="filesystem link"):
            factory("input.mp4", target, overwrite=True).run()
        assert personal.read_bytes() == b"keep personal file"
        assert (previous / ".flowmpeg-artifacts.json").is_file()
        assert not tuple(tmp_path.glob(".delivery.flowmpeg-*"))
    finally:
        if os.path.lexists(target):
            _unlink(target, kind)


@pytest.mark.parametrize("kind", ["symlink", "junction"])
def test_artifact_publish_and_cleanup_refuse_directory_links(
    tmp_path: Path, kind: str
) -> None:
    target = tmp_path / "real"
    _owned(target, hls_package)
    alias = tmp_path / "alias"
    _link(alias, target, kind)
    stage = tmp_path / "stage"
    stage.mkdir()
    try:
        with pytest.raises(OutputExistsError, match="filesystem link"):
            _publish_replacement(stage, alias)
        with pytest.raises(OSError, match="filesystem link"):
            _remove_created_tree(alias)
        assert stage.is_dir()
        assert (target / "index.m3u8").read_bytes() == b"original media"
    finally:
        _unlink(alias, kind)


@pytest.mark.parametrize("factory", [hls_package, dash_package, frame_sequence])
@pytest.mark.parametrize("kind", ["symlink", "junction"])
def test_artifact_parent_link_cannot_change_location_before_publication(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    factory: Any,
    kind: str,
) -> None:
    original = tmp_path / "original"
    original.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    parent_alias = tmp_path / "parent-alias"
    _link(parent_alias, original, kind)
    target = original / "delivery"
    _owned(target, factory)

    def run(plan: Plan, **kwargs: object) -> RunResult:
        del kwargs
        destination = Path(plan.outputs[0].destination)
        if factory is frame_sequence:
            destination = destination.parent / "frame-000001.jpg"
        destination.write_bytes(b"new media")
        _unlink(parent_alias, kind)
        _link(parent_alias, external, kind)
        return RunResult(0, 0.1, "", None, (str(destination),))

    monkeypatch.setattr(Plan, "run", run)
    try:
        with pytest.raises(OutputExistsError, match="changed location"):
            factory("input.mp4", parent_alias / "delivery", overwrite=True).run()
        assert (target / ".flowmpeg-artifacts.json").is_file()
        assert not tuple(original.glob(".delivery.flowmpeg-*"))
        assert not tuple(external.iterdir())
    finally:
        _unlink(parent_alias, kind)
