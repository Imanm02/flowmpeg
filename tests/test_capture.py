from __future__ import annotations

import subprocess
import sys
import threading
from typing import Any

import pytest

from flowmpeg.capture import capture_text
from flowmpeg.errors import AnalysisLimitError, JobCancelledError, JobTimeoutError
from flowmpeg.hdr import _require_capabilities


def _children(
    monkeypatch: pytest.MonkeyPatch, program: str
) -> list[subprocess.Popen[bytes]]:
    original = subprocess.Popen
    children: list[subprocess.Popen[bytes]] = []

    def start(argv: Any, **kwargs: Any) -> Any:
        if argv[0] != "test-inspector":
            return original(argv, **kwargs)
        child = original((sys.executable, "-u", "-c", program), **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", start)
    return children


@pytest.mark.parametrize("pipe", [1, 2])
@pytest.mark.parametrize("oversized", [True, False])
def test_capture_enforces_byte_limits_before_retaining_output(
    monkeypatch: pytest.MonkeyPatch, pipe: int, oversized: bool
) -> None:
    payload = ("\u00e9" * (5 if oversized else 4)).encode()
    children = _children(
        monkeypatch,
        f"import os, time; os.write({pipe}, {payload!r}); "
        + ("time.sleep(20)" if oversized else ""),
    )
    if oversized:
        with pytest.raises(AnalysisLimitError, match="8 byte limit"):
            capture_text(
                ("test-inspector",),
                tool="fixture",
                activity="byte bound",
                timeout=5,
                stdout_limit=8,
                stderr_limit=8,
            )
    else:
        result = capture_text(
            ("test-inspector",),
            tool="fixture",
            activity="byte bound",
            timeout=5,
            stdout_limit=8,
            stderr_limit=8,
        )
        assert (result.stdout if pipe == 1 else result.stderr) == "\u00e9" * 4
    assert children[0].poll() is not None
    assert children[0].stdout is not None and children[0].stdout.closed
    assert children[0].stderr is not None and children[0].stderr.closed


@pytest.mark.parametrize("cancel", [True, False])
def test_hdr_capability_reads_observe_controls_while_child_is_alive(
    monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    children = _children(
        monkeypatch, "import time; print(' ... scale', flush=True); time.sleep(20)"
    )
    token = threading.Event()
    timer = threading.Timer(0.2, token.set)
    if cancel:
        timer.start()
    try:
        with pytest.raises(JobCancelledError if cancel else JobTimeoutError):
            _require_capabilities(
                "test-inspector",
                {"scale"},
                {"libx264"},
                None if cancel else 0.2,
                cancelled=token.is_set,
            )
    finally:
        if cancel:
            timer.cancel()
            timer.join()
    assert len(children) == 1 and children[0].poll() is not None
    assert children[0].stdout is not None and children[0].stdout.closed


def test_capture_cancellation_callback_exception_is_not_a_tool_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    children = _children(monkeypatch, "import time; time.sleep(20)")
    failure = OSError("Application callback failed")

    def cancelled() -> bool:
        if children:
            raise failure
        return False

    with pytest.raises(OSError) as captured:
        capture_text(
            ("test-inspector",),
            tool="fixture",
            activity="callback",
            timeout=5,
            cancelled=cancelled,
        )
    assert captured.value is failure
    assert children[0].poll() is not None
