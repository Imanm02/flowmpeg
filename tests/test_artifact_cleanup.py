from __future__ import annotations

import json
import os
import subprocess
import warnings
from collections.abc import Callable
from pathlib import Path

import pytest

from flowmpeg import ExecutionError, JobCancelledError
from flowmpeg.artifacts import (
    FrameWorkflow,
    SegmentWorkflow,
    dash_package,
    frame_sequence,
    hls_package,
)
from flowmpeg.plan import Plan
from flowmpeg.runner import RunResult

Factory = Callable[..., FrameWorkflow | SegmentWorkflow]


def _primary_error(cancelled: bool) -> ExecutionError | JobCancelledError:
    if cancelled:
        return JobCancelledError("Review export cancelled")
    return ExecutionError(
        "Review export failed", returncode=1, stderr="encoder failed", command=""
    )


def _owned(root: Path, factory: Factory) -> dict[str, bytes]:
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
    marker = {"schema_version": 1, "kind": kind, "files": [name]}
    marker["pattern" if kind == "frames" else "manifest"] = name
    files = {
        name: b"previous delivery",
        ".flowmpeg-artifacts.json": json.dumps(marker).encode("utf-8"),
    }
    for filename, content in files.items():
        (root / filename).write_bytes(content)
    return files


@pytest.mark.parametrize("factory", [hls_package, dash_package, frame_sequence])
@pytest.mark.parametrize("overwrite", [False, True])
@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize("warning_as_error", [False, True])
def test_artifact_cleanup_failure_preserves_encoding_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    factory: Factory,
    overwrite: bool,
    cancelled: bool,
    warning_as_error: bool,
) -> None:
    source = tmp_path / "recording.mp4"
    source.write_bytes(b"original recording")
    target = tmp_path / "delivery"
    previous = _owned(target, factory) if overwrite else {}
    primary = _primary_error(cancelled)
    workspaces: list[Path] = []

    def run(plan: Plan, **kwargs: object) -> RunResult:
        del kwargs
        root = Path(plan.outputs[0].destination).parent
        workspaces.append(root)
        (root / "partial.bin").write_bytes(b"partial encode")
        raise primary

    def deny_cleanup(root: Path) -> None:
        assert root == workspaces[0]
        raise PermissionError("A preview player still has a file open")

    monkeypatch.setattr(Plan, "run", run)
    monkeypatch.setattr("flowmpeg.artifacts._remove_created_tree", deny_cleanup)
    with warnings.catch_warnings(record=True) as reported:
        warnings.simplefilter("error" if warning_as_error else "always")
        with pytest.raises(type(primary)) as caught:
            factory(source, target, overwrite=overwrite).run()

    assert caught.value is primary
    assert source.read_bytes() == b"original recording"
    assert (workspaces[0] / "partial.bin").read_bytes() == b"partial encode"
    if not warning_as_error:
        assert len(reported) == 1
        assert "Could not remove artifact workspace" in str(reported[0].message)
    if overwrite:
        assert workspaces[0] != target
        assert {path.name: path.read_bytes() for path in target.iterdir()} == previous
    else:
        assert workspaces[0] == target
        assert not (target / ".flowmpeg-artifacts.json").exists()


def _link_directory(alias: Path, target: Path) -> None:
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(alias), str(target)],
            capture_output=True,
            check=True,
            timeout=10,
        )
    else:
        alias.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("factory", [hls_package, dash_package, frame_sequence])
@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize("warning_as_error", [False, True])
def test_artifact_link_cleanup_guard_keeps_original_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    factory: Factory,
    cancelled: bool,
    warning_as_error: bool,
) -> None:
    source = tmp_path / "recording.mp4"
    source.write_bytes(b"original recording")
    external = tmp_path / "outside-workflow"
    external.mkdir()
    sentinel = external / "personal.txt"
    sentinel.write_bytes(b"keep this file")
    target = tmp_path / "delivery"
    displaced = tmp_path / "displaced-workspace"
    primary = _primary_error(cancelled)

    def run(plan: Plan, **kwargs: object) -> RunResult:
        del kwargs
        root = Path(plan.outputs[0].destination).parent
        assert root == target
        (root / "partial.bin").write_bytes(b"partial encode")
        root.rename(displaced)
        _link_directory(root, external)
        raise primary

    monkeypatch.setattr(Plan, "run", run)
    try:
        with warnings.catch_warnings(record=True) as reported:
            warnings.simplefilter("error" if warning_as_error else "always")
            with pytest.raises(type(primary)) as caught:
                factory(source, target).run()
        assert caught.value is primary
        assert source.read_bytes() == b"original recording"
        assert sentinel.read_bytes() == b"keep this file"
        assert list(external.iterdir()) == [sentinel]
        assert (displaced / "partial.bin").read_bytes() == b"partial encode"
        assert target.resolve() == external.resolve()
        if not warning_as_error:
            assert len(reported) == 1
            assert "Could not remove artifact workspace" in str(reported[0].message)
    finally:
        if os.path.lexists(target):
            if os.name == "nt":
                target.rmdir()
            elif target.is_symlink():
                target.unlink()
