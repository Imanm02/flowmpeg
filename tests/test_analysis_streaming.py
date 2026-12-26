from __future__ import annotations

import io
import subprocess
import sys
import threading
from typing import Any

import pytest

from flowmpeg.analysis import MAX_ANALYSIS_LINE, run_ffmpeg_analysis, run_text_analysis
from flowmpeg.errors import (
    AnalysisLimitError,
    GraphError,
    JobCancelledError,
    JobTimeoutError,
)
from flowmpeg.silence import detect_silence


class Finished:
    def __init__(self, text: str) -> None:
        self.stderr = io.StringIO(text)
        self.returncode = 0

    def poll(self) -> int:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        return self.returncode


def test_analysis_retains_early_events_after_their_diagnostics_leave_the_tail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = "silence_start: 0\nsilence_end: 1 | silence_duration: 1\n"
    text += "irrelevant diagnostic\n" * 20_000
    process = Finished(text)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: process)

    report = detect_silence("missing.wav")

    assert len(report.intervals) == 1
    assert report.intervals[0].duration == 1
    assert process.stderr.closed


def test_analysis_tail_is_bounded_and_redacted_before_truncation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    process = Finished("x" * 100 + "\nhttps://example.com/a?token=private\nend\n")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: process)
    text, code = run_text_analysis(
        ("ffmpeg",),
        tool="ffmpeg",
        activity="test",
        timeout=1,
        stderr_limit=50,
    )
    assert code == 0 and len(text) <= 50
    assert "private" not in text
    assert "<redacted>" in text and text.endswith("end")


def test_analysis_rejects_a_line_that_exceeds_its_memory_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    process = Finished("x" * (MAX_ANALYSIS_LINE + 1))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: process)
    with pytest.raises(AnalysisLimitError, match="line length"):
        run_ffmpeg_analysis(("ffmpeg",), timeout=1, activity="test")
    assert process.stderr.closed


@pytest.mark.parametrize(
    "options",
    [
        {"timeout": True},
        {"timeout": 10**1000},
        {"timeout": 0},
        {"timeout": float("nan")},
        {"line_limit": 0},
        {"stderr_limit": True},
        {"cancelled": True},
    ],
)
def test_analysis_validates_controls_before_starting_tools(
    monkeypatch: pytest.MonkeyPatch,
    options: dict[str, Any],
) -> None:
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("No child"))
    with pytest.raises(GraphError):
        run_text_analysis(
            ("ffmpeg",), tool="ffmpeg", activity="test", **{"timeout": 1, **options}
        )


def test_analysis_checks_cancellation_before_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("No child"))
    with pytest.raises(JobCancelledError):
        run_ffmpeg_analysis(
            ("ffmpeg",), timeout=1, activity="test", cancelled=lambda: True
        )


@pytest.mark.parametrize("cancel", [False, True])
def test_analysis_stops_a_real_quiet_child_on_timeout_or_cancellation(
    cancel: bool,
) -> None:
    token = threading.Event()
    timer = threading.Timer(0.2, token.set)
    timer.start()
    try:
        with pytest.raises(JobCancelledError if cancel else JobTimeoutError):
            run_text_analysis(
                (sys.executable, "-u", "-c", "import time; time.sleep(20)"),
                tool="python",
                activity="quiet child",
                timeout=2 if cancel else 0.2,
                cancelled=token.is_set if cancel else None,
            )
    finally:
        timer.cancel()


def test_analysis_drains_stdout_and_stderr_without_pipe_deadlock() -> None:
    count = 0

    def collect(line: str) -> None:
        nonlocal count
        assert line.startswith("frame")
        count += 1

    text, code = run_text_analysis(
        (
            sys.executable,
            "-u",
            "-c",
            "import sys\nfor i in range(10000):\n print('frame', i)\n print('diagnostic', i, file=sys.stderr)",
        ),
        tool="python",
        activity="two pipes",
        timeout=10,
        on_stdout=collect,
        stderr_limit=1000,
    )
    assert code == 0 and count == 10_000
    assert len(text) <= 1000 and text.endswith("diagnostic 9999")


def test_analysis_preserves_callback_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    failure = RuntimeError("parser failed")
    process = Finished("first\nsecond\n")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: process)

    def collect(line: str) -> None:
        del line
        raise failure

    with pytest.raises(RuntimeError) as caught:
        run_ffmpeg_analysis(("ffmpeg",), timeout=1, activity="test", on_line=collect)
    assert caught.value is failure and process.stderr.closed
