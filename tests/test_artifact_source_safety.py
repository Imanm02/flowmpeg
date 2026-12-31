from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from flowmpeg.artifacts import dash_package, frame_sequence, hls_package
from flowmpeg.errors import GraphError
from flowmpeg.plan import Plan


@pytest.mark.parametrize("factory", [hls_package, dash_package, frame_sequence])
@pytest.mark.parametrize("file_protocol", [False, True])
def test_artifact_directory_cannot_contain_its_input(
    tmp_path: Path, factory: Any, file_protocol: bool
) -> None:
    target = tmp_path / "delivery"
    target.mkdir()
    source = target / "originals" / "camera.mov"
    source.parent.mkdir()
    source.write_bytes(b"original camera file")
    value = ("file:" if file_protocol else "") + str(source)
    with pytest.raises(GraphError, match="contain its input"):
        factory(value, target, overwrite=True)
    assert source.read_bytes() == b"original camera file"


@pytest.mark.parametrize("factory", [hls_package, dash_package, frame_sequence])
def test_artifact_run_rechecks_input_against_the_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, factory: Any
) -> None:
    source = tmp_path / "camera.mov"
    source.write_bytes(b"original camera file")
    # A relative output changes meaning if a controller changes its directory.
    monkeypatch.chdir(tmp_path)
    workflow = factory(source, tmp_path.name, overwrite=True)
    monkeypatch.chdir(tmp_path.parent)
    monkeypatch.setattr(Plan, "run", lambda *a, **k: pytest.fail("No encoder"))
    with pytest.raises(GraphError, match="contain its input"):
        workflow.run()
    assert source.read_bytes() == b"original camera file"


@pytest.mark.parametrize("factory", [hls_package, dash_package, frame_sequence])
def test_sibling_input_and_artifact_paths_are_allowed(
    tmp_path: Path, factory: Any
) -> None:
    workflow = factory(tmp_path / "delivery-source.mov", tmp_path / "delivery")
    assert workflow.destination == str(tmp_path / "delivery")
