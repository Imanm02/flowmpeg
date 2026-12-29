from __future__ import annotations

import importlib
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from flowmpeg import (
    BinaryNotFoundError,
    BinaryUnusableError,
    JobCancelledError,
    JobTimeoutError,
    ProbeError,
    probe,
    probe_raw,
    shortcuts,
    shrink_hdr,
    shrink_to_size,
)
from flowmpeg.probe import parse_probe_data


def _stub(monkeypatch: pytest.MonkeyPatch, program: str) -> list[subprocess.Popen[str]]:
    original = subprocess.Popen
    children: list[subprocess.Popen[str]] = []

    def start(argv: tuple[str, ...], **kwargs: Any) -> subprocess.Popen[str]:
        if argv[0] != "test-ffprobe":
            return original(argv, **kwargs)
        child = original((sys.executable, "-u", "-c", program), **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", start)
    return children


@pytest.mark.parametrize("typed", [False, True])
def test_pre_cancelled_probe_never_starts_a_child(
    monkeypatch: pytest.MonkeyPatch, typed: bool
) -> None:
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("No child"))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("No child"))
    inspect = probe if typed else probe_raw
    with pytest.raises(JobCancelledError):
        inspect("camera.mov", cancelled=lambda: True)


def test_probe_rejects_a_noncallable_cancellation_predicate() -> None:
    with pytest.raises(ValueError, match="predicate must be callable"):
        probe_raw("camera.mov", cancelled=cast(Callable[[], bool], True))


@pytest.mark.parametrize("timeout", [None, 10])
def test_inflight_probe_cancellation_stops_and_reaps_a_quiet_child(
    monkeypatch: pytest.MonkeyPatch, timeout: float | None
) -> None:
    children = _stub(monkeypatch, "import time; time.sleep(20)")
    cancelled = threading.Event()
    timer = threading.Timer(0.2, cancelled.set)
    timer.start()
    started = time.monotonic()
    try:
        with pytest.raises(JobCancelledError):
            probe_raw(
                "camera.mov",
                ffprobe="test-ffprobe",
                timeout=timeout,
                cancelled=cancelled.is_set,
            )
    finally:
        timer.cancel()
        timer.join()
    assert time.monotonic() - started < 5
    assert len(children) == 1 and children[0].poll() is not None
    assert children[0].stdout is not None and children[0].stdout.closed
    assert children[0].stderr is not None and children[0].stderr.closed


def test_cancellable_probe_keeps_local_timeouts_as_probe_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    children = _stub(monkeypatch, "import time; time.sleep(20)")
    with pytest.raises(ProbeError, match="timed out") as captured:
        probe_raw(
            "camera.mov",
            ffprobe="test-ffprobe",
            timeout=0.15,
            cancelled=lambda: False,
        )
    assert isinstance(captured.value.__cause__, subprocess.TimeoutExpired)
    assert len(children) == 1 and children[0].poll() is not None
    assert children[0].stdout is not None and children[0].stdout.closed
    assert children[0].stderr is not None and children[0].stderr.closed


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError("Cancellation callback failed"),
        OSError("Cancellation callback file access failed"),
        FileNotFoundError("Cancellation callback file is missing"),
        subprocess.TimeoutExpired("callback operation", 1),
    ],
)
def test_cancellation_callback_failure_also_cleans_up_the_probe(
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
) -> None:
    children = _stub(monkeypatch, "import time; time.sleep(20)")

    def cancelled() -> bool:
        if children:
            raise failure
        return False

    with pytest.raises(type(failure)) as captured:
        probe_raw("camera.mov", ffprobe="test-ffprobe", cancelled=cancelled)
    assert captured.value is failure
    assert children[0].poll() is not None
    assert children[0].stdout is not None and children[0].stdout.closed
    assert children[0].stderr is not None and children[0].stderr.closed


@pytest.mark.parametrize("failure", [FileNotFoundError(), PermissionError()])
def test_cancellable_probe_keeps_tool_start_failures_specific(
    monkeypatch: pytest.MonkeyPatch, failure: OSError
) -> None:
    def start(*args: Any, **kwargs: Any) -> None:
        raise failure

    monkeypatch.setattr(subprocess, "Popen", start)
    with pytest.raises(
        BinaryNotFoundError
        if isinstance(failure, FileNotFoundError)
        else BinaryUnusableError
    ) as captured:
        probe_raw("camera.mov", ffprobe="blocked-ffprobe", cancelled=lambda: False)
    assert captured.value.__cause__ is failure


def test_cancellable_probe_collects_stdout_and_stderr_without_deadlock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    children = _stub(
        monkeypatch,
        "import sys; sys.stderr.write('diagnostic\\n' * 20000); "
        "print('{\"streams\": []}')",
    )
    assert probe_raw(
        "camera.mov", ffprobe="test-ffprobe", timeout=10, cancelled=lambda: False
    ) == {"streams": []}
    assert children[0].returncode == 0


def _job(kind: str, tmp_path: Path) -> Callable[..., Any]:
    if kind == "plan":
        return shortcuts.trim("camera.mov", tmp_path / "out.mp4", duration=1).run
    if kind == "size":
        return shrink_to_size(
            "camera.mov", tmp_path / "out.mp4", target_bytes=1_000_000
        ).run
    return shrink_hdr("camera.mov", tmp_path / "out.mp4", policy="sdr").run


@pytest.mark.parametrize("kind", ["plan", "size", "hdr", "hdr-sample"])
@pytest.mark.parametrize("elapsed", [0.05, 0.5])
def test_shared_deadlines_distinguish_probe_limits_from_job_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, elapsed: float
) -> None:
    clock = [100.0]
    monkeypatch.setattr("time.monotonic", lambda: clock[0])

    def token() -> bool:
        return False

    module_name = (
        "plan" if kind == "plan" else "compression" if kind == "size" else "hdr"
    )
    module = importlib.import_module("flowmpeg." + module_name)
    limits: list[float] = []

    def fail(*args: Any, **kwargs: Any) -> Any:
        assert kwargs["cancelled"] is token
        limits.append(kwargs["timeout"])
        clock[0] += elapsed
        raise ProbeError("FFprobe timed out")

    if kind == "plan":
        monkeypatch.setattr(importlib.import_module("flowmpeg.probe"), "probe", fail)
    elif kind == "hdr-sample":
        monkeypatch.setattr(module, "probe", lambda *a, **k: parse_probe_data({}))
        monkeypatch.setattr(module, "probe_raw", fail)
    else:
        monkeypatch.setattr(module, "probe", fail)
    run = _job(kind, tmp_path)
    with pytest.raises(JobTimeoutError if elapsed > 0.2 else ProbeError):
        run(timeout=0.2, probe_timeout=0.1, cancelled=token)
    assert limits == [pytest.approx(0.1)]
    assert not (tmp_path / "out.mp4").exists()
    assert not list(tmp_path.glob(".flowmpeg-*"))


@pytest.mark.parametrize("kind", ["plan", "size", "hdr", "hdr-sample"])
def test_jobs_preserve_probe_cancellation_instead_of_starting_encoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    def token() -> bool:
        return False

    module_name = (
        "probe" if kind == "plan" else "compression" if kind == "size" else "hdr"
    )
    module = importlib.import_module("flowmpeg." + module_name)

    def stop(*args: Any, **kwargs: Any) -> Any:
        assert kwargs["cancelled"] is token
        raise JobCancelledError("Inspection cancelled")

    if kind == "hdr-sample":
        monkeypatch.setattr(module, "probe", lambda *a, **k: parse_probe_data({}))
        monkeypatch.setattr(module, "probe_raw", stop)
    else:
        monkeypatch.setattr(module, "probe", stop)
    with pytest.raises(JobCancelledError):
        _job(kind, tmp_path)(cancelled=token, probe_timeout=None)
    assert not (tmp_path / "out.mp4").exists()


@pytest.mark.parametrize("kind", ["plan", "size", "hdr"])
@pytest.mark.parametrize("cancellable", [False, True])
def test_shared_deadline_timeout_uses_job_error_with_a_real_child(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    cancellable: bool,
) -> None:
    children = _stub(monkeypatch, "import time; time.sleep(20)")
    with pytest.raises(JobTimeoutError):
        _job(kind, tmp_path)(
            ffprobe="test-ffprobe",
            timeout=0.15,
            probe_timeout=5,
            cancelled=(lambda: False) if cancellable else None,
        )
    assert len(children) == 1 and children[0].poll() is not None
    assert children[0].stdout is not None and children[0].stdout.closed
    assert children[0].stderr is not None and children[0].stderr.closed
    assert not (tmp_path / "out.mp4").exists()


@pytest.mark.integration
def test_cancellable_probe_reads_a_generated_camera_clip(tmp_path: Path) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source = tmp_path / "camera.mkv"
    subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x48:rate=10:duration=0.2",
            "-c:v",
            "ffv1",
            str(source),
        ),
        check=True,
        capture_output=True,
        timeout=15,
    )
    report = probe_raw(
        source,
        ffprobe=ffprobe,
        timeout=10,
        video_packets=1,
        cancelled=lambda: False,
    )
    assert len(cast(list[object], report["frames"])) == 1
    assert probe(source, ffprobe=ffprobe, cancelled=lambda: False).video_streams
