from __future__ import annotations

import io
import queue
import subprocess
import sys
from pathlib import Path
from typing import Any, TextIO, cast

import pytest

from flowmpeg import ProtocolLimitError, input, output
from flowmpeg.processes import stop_process_tree
from flowmpeg.progress import ProgressParser
from flowmpeg.protocol import (
    MAX_PROGRESS_FIELDS,
    MAX_PROGRESS_RECORD,
    MAX_PROTOCOL_LINE,
    bounded_lines,
)
from flowmpeg.runner import _read_stderr, _TextTail


@pytest.mark.parametrize("ending", ["", "\n", "\r\n"])
def test_protocol_line_boundary_and_unterminated_final_line(ending: str) -> None:
    line = "x" * MAX_PROTOCOL_LINE + ending
    assert list(bounded_lines(io.StringIO(line))) == [line]
    with pytest.raises(ProtocolLimitError, match="line exceeds"):
        list(bounded_lines(io.StringIO("x" * (MAX_PROTOCOL_LINE + 1) + ending)))


def test_pipe_reads_never_request_an_unbounded_line() -> None:
    sizes: list[int] = []

    class CheckedStream:
        def __init__(self, text: str) -> None:
            self.stream = io.StringIO(text)

        def readline(self, size: int = -1) -> str:
            sizes.append(size)
            assert 0 < size <= MAX_PROTOCOL_LINE + 2
            return self.stream.readline(size)

    assert list(bounded_lines(cast(TextIO, CheckedStream("first\nlast")))) == [
        "first\n",
        "last",
    ]
    assert sizes == [MAX_PROTOCOL_LINE + 2] * 3


def test_progress_raw_field_limit_resets_without_losing_later_records() -> None:
    parser = ProgressParser()
    for index in range(MAX_PROGRESS_FIELDS):
        parser.feed_line(f"extra_{index}=value")
    with pytest.raises(ProtocolLimitError, match="record exceeds"):
        parser.feed_line("progress=continue")
    parser.feed_line("frame=2")
    event = parser.feed_line("progress=end")
    assert event is not None and event.frame == 2
    assert len(event.raw) == 2


def test_duplicate_progress_keys_cannot_bypass_record_text_limit() -> None:
    parser = ProgressParser()
    line = "field=" + "x" * (MAX_PROTOCOL_LINE - 6)
    for _ in range(MAX_PROGRESS_RECORD // len(line)):
        parser.feed_line(line)
    with pytest.raises(ProtocolLimitError, match="record exceeds"):
        parser.feed_line(line)
    assert parser.feed_line("progress=end") is not None


def test_stderr_limit_failures_reach_the_runner_without_retaining_raw_text() -> None:
    failures: queue.Queue[BaseException] = queue.Queue(1)
    tail = _TextTail(128_000)
    _read_stderr(io.StringIO("x" * (MAX_PROTOCOL_LINE + 1)), tail, failures)
    assert isinstance(failures.get_nowait(), ProtocolLimitError)
    assert not tail.text()


def test_many_valid_records_keep_no_accumulated_raw_fields() -> None:
    parser = ProgressParser()
    for index in range(10_000):
        parser.feed_line(f"frame={index}")
        event = parser.feed_line("progress=continue")
        assert event is not None and len(event.raw) == 2


def test_progress_record_accepts_its_exact_text_budget() -> None:
    parser = ProgressParser()
    for key in ("a", "b", "c"):
        parser.feed_line(key + "=" + "x" * (MAX_PROTOCOL_LINE - 2))
    end = "progress=end"
    remaining = MAX_PROGRESS_RECORD - 3 * MAX_PROTOCOL_LINE - len(end)
    parser.feed_line("d=" + "x" * (remaining - 2))
    event = parser.feed_line(end)
    assert event is not None and len(event.raw) == 5


@pytest.mark.parametrize("channel", ["stdout", "stderr"])
def test_oversized_live_pipes_stop_and_reap_the_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, channel: str
) -> None:
    original_start = subprocess.Popen
    children: list[subprocess.Popen[str]] = []

    def start(*args: Any, **kwargs: Any) -> subprocess.Popen[str]:
        if args[0][0] != "ffmpeg":
            return original_start(*args, **kwargs)
        script = (
            f"import sys,time;sys.{channel}.write('x'*{MAX_PROTOCOL_LINE + 4});"
            f"sys.{channel}.flush();time.sleep(30)"
        )
        child = original_start((sys.executable, "-u", "-c", script), **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", start)
    plan = output(input("missing.mp4").video(), to=tmp_path / "unused.mp4")
    try:
        with pytest.raises(ProtocolLimitError, match="line exceeds"):
            plan.run(timeout=5)
        assert len(children) == 1 and children[0].poll() is not None
        assert children[0].stdout is not None and children[0].stdout.closed
        assert children[0].stderr is not None and children[0].stderr.closed
    finally:
        for child in children:
            if child.poll() is None:
                stop_process_tree(child, 1)
