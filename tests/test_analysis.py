from __future__ import annotations

import io
import subprocess
import warnings
from typing import NoReturn, cast

import pytest

from flowmpeg.analysis import run_ffmpeg_analysis
from flowmpeg.errors import BinaryNotFoundError, BinaryUnusableError, JobTimeoutError


class _AnalysisProcess:
    def __init__(self, failure: BaseException | None = None) -> None:
        self.stdin: None = None
        self.stdout: None = None

        class Pipe(io.StringIO):
            def readline(self, size: int | None = -1) -> NoReturn:
                assert failure is not None
                raise failure

        self.stderr = (
            io.StringIO("analysis output")
            if failure is None
            else Pipe("analysis output")
        )
        self.failure = failure
        self.returncode: int | None = None
        self.waited = False

    def communicate(self, timeout: float | None = None) -> tuple[None, str]:
        del timeout
        if self.failure is not None:
            raise self.failure
        self.returncode = 0
        return None, self.stderr.getvalue()

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        self.waited = True
        self.returncode = 0 if self.failure is None else -1
        return self.returncode


@pytest.mark.parametrize(
    "failure",
    [KeyboardInterrupt(), RuntimeError("read failed"), OSError("pipe failed")],
)
def test_analysis_stops_the_process_on_exceptional_exits(
    monkeypatch: pytest.MonkeyPatch,
    failure: BaseException,
) -> None:
    process = _AnalysisProcess(failure)
    stopped: list[float] = []
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)

    def stop(value: subprocess.Popen[str], grace: float) -> bool:
        assert cast(object, value) is process
        stopped.append(grace)
        value.wait(timeout=grace)
        return True

    monkeypatch.setattr("flowmpeg.analysis.stop_process_tree", stop)
    with pytest.raises(type(failure)) as captured:
        run_ffmpeg_analysis(("ffmpeg",), timeout=5, activity="test")

    assert captured.value is failure
    assert stopped == [2.0]
    assert process.waited
    assert process.stderr.closed


def test_analysis_timeout_stops_and_closes_the_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expired = subprocess.TimeoutExpired("ffmpeg", 1)
    process = _AnalysisProcess(expired)
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)

    def stop(value: subprocess.Popen[str], grace: float) -> bool:
        value.wait(timeout=grace)
        return True

    monkeypatch.setattr("flowmpeg.analysis.stop_process_tree", stop)
    with pytest.raises(JobTimeoutError, match="test timed out") as captured:
        run_ffmpeg_analysis(("ffmpeg",), timeout=1, activity="test")

    assert captured.value.__cause__ is expired
    assert process.waited
    assert process.stderr.closed


@pytest.mark.parametrize("failure", [FileNotFoundError(), PermissionError()])
def test_analysis_startup_errors_keep_their_typed_error(
    monkeypatch: pytest.MonkeyPatch,
    failure: OSError,
) -> None:
    def start(*args: object, **kwargs: object) -> None:
        raise failure

    monkeypatch.setattr(subprocess, "Popen", start)
    expected = (
        BinaryNotFoundError
        if isinstance(failure, FileNotFoundError)
        else BinaryUnusableError
    )
    with pytest.raises(expected):
        run_ffmpeg_analysis(("ffmpeg",), timeout=1, activity="test")


def test_analysis_closes_pipes_after_normal_completion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    process = _AnalysisProcess()
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(
        "flowmpeg.analysis.stop_process_tree",
        lambda *args: pytest.fail("Completed processes do not need stopping"),
    )

    assert run_ffmpeg_analysis(("ffmpeg",), timeout=1, activity="test") == (
        "analysis output",
        0,
    )
    assert process.stderr.closed


def test_cleanup_failure_cannot_replace_the_original_interrupt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failure = KeyboardInterrupt()
    process = _AnalysisProcess(failure)
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)

    def stop(*args: object) -> bool:
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr("flowmpeg.analysis.stop_process_tree", stop)
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        with pytest.raises(KeyboardInterrupt) as captured:
            run_ffmpeg_analysis(("ffmpeg",), timeout=1, activity="test")
    assert captured.value is failure
    assert process.stderr.closed


def test_pipe_close_failure_cannot_replace_the_original_interrupt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BadPipe:
        def readline(self, size: int) -> str:
            del size
            raise failure

        def close(self) -> None:
            raise RuntimeError("close failed")

    failure = KeyboardInterrupt()
    process = _AnalysisProcess(failure)
    process.stderr = cast(io.StringIO, BadPipe())
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr("flowmpeg.analysis.stop_process_tree", lambda *args: True)

    with pytest.raises(KeyboardInterrupt) as captured:
        run_ffmpeg_analysis(("ffmpeg",), timeout=1, activity="test")
    assert captured.value is failure


def test_analysis_event_collection_fails_instead_of_truncating() -> None:
    from flowmpeg.analysis import AnalysisEvents
    from flowmpeg.errors import AnalysisLimitError

    events = AnalysisEvents[int](limit=2)
    events.append(1)
    events.append(2)
    with pytest.raises(AnalysisLimitError, match="result limit"):
        events.append(3)
    assert events.values == [1, 2]
