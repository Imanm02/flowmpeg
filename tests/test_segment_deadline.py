from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from flowmpeg import VideoRendition, artifacts
from flowmpeg.artifacts import dash_package, hls_package
from flowmpeg.errors import JobCancelledError, JobTimeoutError, ProbeError
from flowmpeg.plan import Plan
from flowmpeg.probe import parse_probe_data
from flowmpeg.runner import RunResult


@pytest.mark.parametrize("factory", [hls_package, dash_package])
@pytest.mark.parametrize("control", ["cancel", "deadline", "probe-timeout"])
def test_ladder_controls_stop_a_live_audio_inspector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, factory: Any, control: str
) -> None:
    original = subprocess.Popen
    children: list[subprocess.Popen[bytes]] = []

    def start(argv: Any, **kwargs: Any) -> Any:
        if argv[0] != "test-ffprobe":
            return original(argv, **kwargs)
        child = original(
            (sys.executable, "-u", "-c", "import time; time.sleep(20)"), **kwargs
        )
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", start)
    monkeypatch.setattr(Plan, "run", lambda *a, **k: pytest.fail("No encoder"))
    target = tmp_path / "new-parent" / "delivery"
    workflow = factory(
        "camera.mov", target, renditions=(VideoRendition("sd", 64, 48, 128),)
    )
    expected = (
        JobCancelledError
        if control == "cancel"
        else JobTimeoutError
        if control == "deadline"
        else ProbeError
    )
    with pytest.raises(expected):
        workflow.run(
            ffprobe="test-ffprobe",
            cancelled=(lambda: bool(children)) if control == "cancel" else None,
            timeout=0.3 if control == "deadline" else 5,
            probe_timeout=0.3,
        )
    assert len(children) == 1 and children[0].poll() is not None
    assert not target.parent.exists()


@pytest.mark.parametrize("factory", [hls_package, dash_package])
def test_cancelled_ladder_does_not_probe_or_create_a_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, factory: Any
) -> None:
    monkeypatch.setattr(
        "flowmpeg.artifacts.probe", lambda *a, **k: pytest.fail("No probe")
    )
    target = tmp_path / "new-parent" / "delivery"
    workflow = factory(
        "input.mp4", target, renditions=(VideoRendition("small", 64, 64, 50),)
    )

    with pytest.raises(JobCancelledError, match="Media workflow was cancelled"):
        workflow.run(cancelled=lambda: True)

    assert not target.parent.exists()


@pytest.mark.parametrize("factory", [hls_package, dash_package])
def test_ladder_observes_cancellation_after_the_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, factory: Any
) -> None:
    cancelled = [False]

    def inspect(*args: object, **kwargs: object) -> object:
        cancelled[0] = True
        return parse_probe_data({})

    monkeypatch.setattr("flowmpeg.artifacts.probe", inspect)
    monkeypatch.setattr(Plan, "run", lambda *a, **k: pytest.fail("No encoder"))
    target = tmp_path / "delivery"
    workflow = factory(
        "input.mp4", target, renditions=(VideoRendition("small", 64, 64, 50),)
    )

    with pytest.raises(JobCancelledError):
        workflow.run(cancelled=lambda: cancelled[0])

    assert not target.exists()


@pytest.mark.parametrize(
    ("timeout", "probe_timeout", "expected_probe", "expected_encode"),
    [(3, 10, 3, 2), (10, 2, 2, 9), (None, 4, 4, None), (3, None, 3, 2)],
)
def test_ladder_shares_the_deadline_with_its_audio_probe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    timeout: float | None,
    probe_timeout: float | None,
    expected_probe: float,
    expected_encode: float | None,
) -> None:
    clock = [100.0]
    monkeypatch.setattr("flowmpeg.compression.time.monotonic", lambda: clock[0])

    def inspect(*args: object, **kwargs: object) -> object:
        assert kwargs["timeout"] == expected_probe
        clock[0] += 1
        return parse_probe_data({})

    def encode(plan: Plan, **kwargs: object) -> RunResult:
        assert kwargs["timeout"] == expected_encode
        raise JobCancelledError("Stop the test encode")

    monkeypatch.setattr("flowmpeg.artifacts.probe", inspect)
    monkeypatch.setattr(Plan, "run", encode)
    target = tmp_path / "delivery"
    workflow = hls_package(
        "input.mp4", target, renditions=(VideoRendition("small", 64, 64, 50),)
    )

    with pytest.raises(JobCancelledError):
        workflow.run(timeout=timeout, probe_timeout=probe_timeout)

    assert not target.exists()


@pytest.mark.parametrize("factory", [hls_package, dash_package])
def test_expired_ladder_probe_does_not_start_the_encoder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, factory: Any
) -> None:
    clock = [100.0]
    monkeypatch.setattr("flowmpeg.compression.time.monotonic", lambda: clock[0])

    def inspect(*args: object, **kwargs: object) -> object:
        clock[0] += 4
        return parse_probe_data({})

    monkeypatch.setattr("flowmpeg.artifacts.probe", inspect)
    monkeypatch.setattr(Plan, "run", lambda *a, **k: pytest.fail("No encoder"))
    target = tmp_path / "delivery"
    workflow = factory(
        "input.mp4", target, renditions=(VideoRendition("small", 64, 64, 50),)
    )

    with pytest.raises(JobTimeoutError):
        workflow.run(timeout=3)

    assert not target.exists()


@pytest.mark.parametrize("factory", [hls_package, dash_package])
@pytest.mark.parametrize("cancel", [True, False])
@pytest.mark.parametrize("existing", [True, False])
@pytest.mark.parametrize("after_marker", [True, False])
def test_segment_workflow_does_not_publish_after_cancellation_or_deadline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    factory: Any,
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
        manifest = root / ("index.m3u8" if factory is hls_package else "manifest.mpd")
        manifest.write_text("unfinished", encoding="utf-8")
        if not after_marker:
            interrupt()
        return RunResult(0, 1, "", None, (str(manifest),))

    original_write_marker = artifacts._write_marker

    def write_marker(*args: Any, **kwargs: Any) -> None:
        original_write_marker(*args, **kwargs)
        if after_marker:
            interrupt()

    monkeypatch.setattr(Plan, "run", encode)
    monkeypatch.setattr(artifacts, "_write_marker", write_marker)
    target = tmp_path / "delivery"
    kind = "hls" if factory is hls_package else "dash"
    manifest_name = "index.m3u8" if kind == "hls" else "manifest.mpd"
    if existing:
        target.mkdir()
        (target / manifest_name).write_text("original", encoding="utf-8")
        (target / ".flowmpeg-artifacts.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "kind": kind,
                    "files": [manifest_name],
                    "manifest": manifest_name,
                }
            ),
            encoding="utf-8",
        )
    workflow = factory("input.mp4", target, include_audio=False, overwrite=existing)

    with pytest.raises(JobCancelledError if cancel else JobTimeoutError):
        workflow.run(timeout=3, cancelled=lambda: cancelled[0])

    if existing:
        assert (target / manifest_name).read_text(encoding="utf-8") == "original"
        assert (target / ".flowmpeg-artifacts.json").is_file()
    else:
        assert not target.exists()
    assert not list(tmp_path.glob(".*.flowmpeg-*"))
