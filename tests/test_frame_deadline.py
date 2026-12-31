from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from flowmpeg import artifacts
from flowmpeg.artifacts import frame_sequence
from flowmpeg.errors import JobCancelledError, JobTimeoutError
from flowmpeg.plan import Plan
from flowmpeg.runner import RunResult


def test_pre_cancelled_frame_job_does_not_create_directories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "new-parent" / "review"
    monkeypatch.setattr(Plan, "run", lambda *a, **k: pytest.fail("No encoder"))
    with pytest.raises(JobCancelledError):
        frame_sequence("camera.mov", target).run(cancelled=lambda: True)
    assert not target.parent.exists()


def test_frame_preparation_consumes_the_encoding_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [100.0]
    monkeypatch.setattr("flowmpeg.compression.time.monotonic", lambda: clock[0])
    original = artifacts._existing_owned_kind

    def existing(root: Path) -> Any:
        clock[0] += 1
        return original(root)

    def encode(plan: Plan, **kwargs: object) -> RunResult:
        assert kwargs["timeout"] == 2
        raise JobCancelledError("Stop the test encode")

    monkeypatch.setattr(artifacts, "_existing_owned_kind", existing)
    monkeypatch.setattr(Plan, "run", encode)
    target = tmp_path / "review"
    with pytest.raises(JobCancelledError):
        frame_sequence("camera.mov", target).run(timeout=3)
    assert not target.exists()


@pytest.mark.parametrize("cancel", [True, False])
@pytest.mark.parametrize("existing", [True, False])
@pytest.mark.parametrize("after_marker", [True, False])
def test_frame_job_does_not_publish_after_cancellation_or_deadline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cancel: bool,
    existing: bool,
    after_marker: bool,
) -> None:
    clock = [100.0]
    cancelled = [False]
    monkeypatch.setattr("flowmpeg.compression.time.monotonic", lambda: clock[0])

    def interrupt() -> None:
        if cancel:
            cancelled[0] = True
        else:
            clock[0] += 4

    def encode(plan: Plan, **kwargs: object) -> RunResult:
        root = Path(plan.outputs[0].destination).parent
        (root / "frame-000001.jpg").write_bytes(b"new image")
        if not after_marker:
            interrupt()
        return RunResult(0, 1, "", None, ())

    original_write_marker = artifacts._write_marker

    def write_marker(*args: Any, **kwargs: Any) -> None:
        original_write_marker(*args, **kwargs)
        if after_marker:
            interrupt()

    monkeypatch.setattr(Plan, "run", encode)
    monkeypatch.setattr(artifacts, "_write_marker", write_marker)
    target = tmp_path / "review"
    if existing:
        target.mkdir()
        (target / "frame-000001.jpg").write_bytes(b"original image")
        (target / ".flowmpeg-artifacts.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "kind": "frames",
                    "files": ["frame-000001.jpg"],
                    "pattern": "frame-%06d.jpg",
                }
            ),
            encoding="utf-8",
        )
    with pytest.raises(JobCancelledError if cancel else JobTimeoutError):
        frame_sequence("camera.mov", target, overwrite=existing).run(
            timeout=3, cancelled=lambda: cancelled[0]
        )
    if existing:
        assert (target / "frame-000001.jpg").read_bytes() == b"original image"
        assert (target / ".flowmpeg-artifacts.json").is_file()
    else:
        assert not target.exists()
    assert not list(tmp_path.glob(".*.flowmpeg-*"))
