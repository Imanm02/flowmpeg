from __future__ import annotations

import io
import subprocess
import sys
import threading
from typing import Any

import pytest

from flowmpeg.analysis import MAX_ANALYSIS_LINE, run_text_analysis
from flowmpeg.errors import AnalysisLimitError, JobCancelledError, JobTimeoutError


def _record_children(monkeypatch: pytest.MonkeyPatch) -> list[subprocess.Popen[str]]:
    original = subprocess.Popen
    children: list[subprocess.Popen[str]] = []

    def start(argv: tuple[str, ...], **kwargs: Any) -> subprocess.Popen[str]:
        child = original(argv, **kwargs)
        if argv[0] == sys.executable:
            children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", start)
    return children


def _assert_closed(child: subprocess.Popen[str]) -> None:
    assert child.poll() is not None
    assert child.stdout is not None and child.stdout.closed
    assert child.stderr is not None and child.stderr.closed


def test_short_flushed_lines_arrive_while_the_child_is_still_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    children = _record_children(monkeypatch)
    seen: list[tuple[str, str]] = []
    finished_reading = RuntimeError("Both live diagnostic lines arrived")

    def collect(pipe: str, line: str) -> None:
        assert children[0].poll() is None
        seen.append((pipe, line))
        if len(seen) == 2:
            raise finished_reading

    with pytest.raises(RuntimeError) as captured:
        run_text_analysis(
            (
                sys.executable,
                "-u",
                "-c",
                "import sys, time; print('frame', flush=True); "
                "print('diagnostic', file=sys.stderr, flush=True); time.sleep(20)",
            ),
            tool="python",
            activity="live diagnostic fixture",
            timeout=5,
            on_stdout=lambda line: collect("stdout", line),
            on_stderr=lambda line: collect("stderr", line),
        )
    assert captured.value is finished_reading
    assert set(seen) == {("stdout", "frame"), ("stderr", "diagnostic")}
    _assert_closed(children[0])


def test_split_utf8_and_crlf_are_decoded_before_live_callbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    children = _record_children(monkeypatch)
    seen: list[str] = []
    finished_reading = RuntimeError("Both split Unicode lines arrived")
    payload = b"caf\xc3\xa9 \xe4\xb8\xad\r\n"
    program = (
        "import os, time\n"
        f"payload = {payload!r}\n"
        "for fd in (1, 2):\n"
        "    start = 0\n"
        "    for end in (4, 7, 9, 10, 11):\n"
        "        os.write(fd, payload[start:end])\n"
        "        start = end\n"
        "        time.sleep(0.01)\n"
        "time.sleep(20)\n"
    )

    def collect(line: str) -> None:
        assert children[0].poll() is None
        seen.append(line)
        if len(seen) == 2:
            raise finished_reading

    with pytest.raises(RuntimeError) as captured:
        run_text_analysis(
            (sys.executable, "-u", "-c", program),
            tool="python",
            activity="split Unicode fixture",
            timeout=5,
            on_stdout=collect,
            on_stderr=collect,
        )
    assert captured.value is finished_reading
    assert seen == ["caf\u00e9 \u4e2d"] * 2
    _assert_closed(children[0])


def test_eof_delivers_final_partial_lines_once_on_both_pipes() -> None:
    stdout: list[str] = []
    stderr: list[str] = []
    tail, code = run_text_analysis(
        (
            sys.executable,
            "-u",
            "-c",
            "import os; os.write(1, b'first\\r\\nlast'); "
            "os.write(2, b'notice\\r\\nend')",
        ),
        tool="python",
        activity="partial line fixture",
        timeout=5,
        on_stdout=stdout.append,
        on_stderr=stderr.append,
    )
    assert code == 0
    assert stdout == ["first", "last"]
    assert stderr == ["notice", "end"]
    assert tail == "notice\nend"


@pytest.mark.parametrize("pipe", [1, 2])
@pytest.mark.parametrize("length", [4095, 4096, 4097, MAX_ANALYSIS_LINE])
def test_chunk_boundaries_do_not_split_one_logical_callback(
    pipe: int, length: int
) -> None:
    stdout: list[str] = []
    stderr: list[str] = []
    tail, code = run_text_analysis(
        (
            sys.executable,
            "-u",
            "-c",
            f"import os; os.write({pipe}, b'x' * {length} + b'\\nnext\\n')",
        ),
        tool="python",
        activity="line boundary fixture",
        timeout=5,
        on_stdout=stdout.append,
        on_stderr=stderr.append,
        stderr_limit=32,
    )
    assert code == 0
    assert (stdout if pipe == 1 else stderr) == ["x" * length, "next"]
    assert (stderr if pipe == 1 else stdout) == []
    assert len(tail) <= 32


@pytest.mark.parametrize("pipe", [1, 2])
def test_oversized_live_line_stops_and_reaps_the_child(
    monkeypatch: pytest.MonkeyPatch, pipe: int
) -> None:
    children = _record_children(monkeypatch)
    with pytest.raises(AnalysisLimitError, match="line length"):
        run_text_analysis(
            (
                sys.executable,
                "-u",
                "-c",
                f"import os, time; os.write({pipe}, b'x' * {MAX_ANALYSIS_LINE + 1} "
                "+ b'\\n'); time.sleep(20)",
            ),
            tool="python",
            activity="oversized live line fixture",
            timeout=5,
            on_stdout=lambda _: pytest.fail("No oversized callback"),
            on_stderr=lambda _: pytest.fail("No oversized callback"),
        )
    _assert_closed(children[0])


@pytest.mark.parametrize("cancel", [False, True])
def test_live_callbacks_keep_timeout_and_cancellation_cleanup(
    monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    children = _record_children(monkeypatch)
    token = threading.Event()
    seen: list[str] = []

    def collect(line: str) -> None:
        seen.append(line)
        if cancel:
            token.set()

    with pytest.raises(JobCancelledError if cancel else JobTimeoutError):
        run_text_analysis(
            (
                sys.executable,
                "-u",
                "-c",
                "import time; print('ready', flush=True); time.sleep(20)",
            ),
            tool="python",
            activity="live cancellation fixture",
            timeout=5 if cancel else 0.5,
            on_stdout=collect,
            cancelled=token.is_set,
        )
    assert seen == ["ready"]
    _assert_closed(children[0])


def test_analysis_reader_always_requests_a_bounded_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sizes: list[int] = []

    class Bounded:
        def __init__(self, value: str) -> None:
            self.stream = io.StringIO(value)

        def readline(self, size: int = -1) -> str:
            sizes.append(size)
            assert 0 < size <= 4096
            return self.stream.readline(size)

        def close(self) -> None:
            self.stream.close()

        @property
        def closed(self) -> bool:
            return self.stream.closed

    class Finished:
        def __init__(self) -> None:
            self.stderr = Bounded("first\nlast")

        def wait(self, timeout: float | None = None) -> int:
            return 0

    child = Finished()
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: child)
    seen: list[str] = []
    assert run_text_analysis(
        ("fixture",),
        tool="fixture",
        activity="bounded reader",
        timeout=5,
        on_stderr=seen.append,
    ) == ("first\nlast", 0)
    assert seen == ["first", "last"] and sizes
    assert child.stderr.closed
