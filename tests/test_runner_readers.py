from __future__ import annotations

import io
import queue
import shutil
import subprocess
from pathlib import Path
from typing import Any, NoReturn, TextIO

import pytest

from flowmpeg import Progress, input, output
from flowmpeg.processes import stop_process_tree
from flowmpeg.progress import ProgressParser
from flowmpeg.runner import _read_stderr, _TextTail


@pytest.mark.parametrize("finished", [False, True])
@pytest.mark.parametrize("failure_kind", ["parser", "stream", "stderr"])
def test_progress_reader_errors_stop_the_job_and_reach_the_caller(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    finished: bool,
    failure_kind: str,
) -> None:
    failure = (
        RuntimeError("Unexpected progress parser failure")
        if failure_kind == "parser"
        else OSError("Unexpected progress stream failure")
    )

    class BrokenStream(io.StringIO):
        def readline(self, size: int | None = -1) -> NoReturn:
            raise failure

    class FakeProcess:
        def __init__(self) -> None:
            self.stdout = (
                BrokenStream()
                if failure_kind == "stream"
                else io.StringIO("progress=end\n")
            )
            self.stderr = BrokenStream() if failure_kind == "stderr" else io.StringIO()
            self.returncode: int | None = 0 if finished else None
            self.stopped = False
            self.reaped = False

        def poll(self) -> int | None:
            return self.returncode

    process = FakeProcess()

    def fail_parse(self: ProgressParser, line: str) -> Progress | None:
        del self, line
        raise failure

    def stop(process_to_stop: object, grace: float) -> bool:
        assert process_to_stop is process
        del grace
        process.stopped = True
        process.returncode = -15 if process.returncode is None else process.returncode
        process.reaped = True
        return True

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr("flowmpeg.runner.stop_process_tree", stop)
    if failure_kind == "parser":
        monkeypatch.setattr(ProgressParser, "feed_line", fail_parse)
    plan = output(input("input.mp4").video(), to=tmp_path / "output.mp4")

    with pytest.raises(type(failure)) as caught:
        plan.run(timeout=2, termination_grace=0.1)

    assert caught.value is failure
    assert process.stopped and process.reaped
    assert process.stdout.closed and process.stderr.closed


@pytest.mark.integration
@pytest.mark.parametrize("reader", ["parser", "stderr"])
def test_unexpected_reader_error_stops_real_ffmpeg(
    monkeypatch: pytest.MonkeyPatch,
    reader: str,
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is required")
    started: list[subprocess.Popen[str]] = []
    alive_at_failure: list[bool] = []
    original_start = subprocess.Popen
    failure = (
        RuntimeError("Unexpected progress parser failure")
        if reader == "parser"
        else OSError("Unexpected stderr stream failure")
    )

    def start(*args: Any, **kwargs: Any) -> subprocess.Popen[str]:
        process = original_start(*args, **kwargs)
        if args[0][0] == ffmpeg:
            started.append(process)
        return process

    def fail_parse(self: ProgressParser, line: str) -> Progress | None:
        del self, line
        alive_at_failure.append(started[0].poll() is None)
        raise failure

    class BrokenStream(io.StringIO):
        def readline(self, size: int | None = -1) -> NoReturn:
            raise failure

    def fail_stderr_read(
        stream: TextIO,
        tail: _TextTail,
        failures: queue.Queue[BaseException] | None = None,
    ) -> None:
        del stream
        alive_at_failure.append(started[0].poll() is None)
        _read_stderr(BrokenStream(), tail, failures)

    monkeypatch.setattr(subprocess, "Popen", start)
    if reader == "parser":
        monkeypatch.setattr(ProgressParser, "feed_line", fail_parse)
    else:
        monkeypatch.setattr("flowmpeg.runner._read_stderr", fail_stderr_read)
    source = input("testsrc2=size=32x32:rate=10:duration=60", "-re", "-f", "lavfi")
    plan = output(source.video(), to="null:", args=("-f", "null")).overwrite()

    try:
        with pytest.raises(type(failure)) as caught:
            plan.run(ffmpeg=ffmpeg, timeout=5)
        assert caught.value is failure
        assert alive_at_failure == [True]
        assert len(started) == 1 and started[0].poll() is not None
        assert started[0].stdout is not None and started[0].stdout.closed
        assert started[0].stderr is not None and started[0].stderr.closed
    finally:
        for process in started:
            if process.poll() is None:
                stop_process_tree(process, 1)
