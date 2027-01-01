import io
import os
import queue
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from importlib import import_module
from math import inf, nan
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from flowmpeg import (
    BinaryNotFoundError,
    BinaryUnusableError,
    ExecutionError,
    GraphError,
    JobCancelledError,
    JobTimeoutError,
    OutputExistsError,
    Progress,
    input,
    output,
    probe,
    shortcuts,
)
from flowmpeg.plan import Plan
from flowmpeg.probe import parse_probe_data
from flowmpeg.processes import (
    _WINDOWS_CREATE_NEW_PROCESS_GROUP,
    _signal_process_tree,
    stop_process_tree,
)
from flowmpeg.runner import (
    RunResult,
    _put_latest,
    _read_stderr,
    _TextTail,
    _warn_unconfirmed_cleanup,
)


def test_runner_reports_missing_binary(tmp_path: Path) -> None:
    target = tmp_path / "copy.mp4"
    plan = output(input("movie.mp4").video(), to=target)

    with pytest.raises(BinaryNotFoundError, match="was not found"):
        plan.run(ffmpeg="missing-flowmpeg-ffmpeg")


def test_runner_reports_unusable_binary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    def deny_start(*args: object, **kwargs: object) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(subprocess, "Popen", deny_start)

    with pytest.raises(BinaryUnusableError, match="could not be started"):
        plan.run(ffmpeg="blocked-ffmpeg")


def test_runner_refuses_existing_output(tmp_path: Path) -> None:
    target = tmp_path / "copy.mp4"
    target.touch()
    plan = output(input("movie.mp4").video(), to=target)

    with pytest.raises(OutputExistsError, match="already exists"):
        plan.run()


@pytest.mark.parametrize("destination", ["copy.mp4", "file:copy.mp4"])
def test_runner_checks_existing_outputs_in_its_working_directory(
    tmp_path: Path,
    destination: str,
) -> None:
    (tmp_path / "copy.mp4").write_bytes(b"keep this output")
    plan = output(input("input.mp4").video(), to=destination)

    with pytest.raises(OutputExistsError, match="already exists"):
        plan.run(cwd=tmp_path, ffmpeg="missing-flowmpeg-ffmpeg")

    assert (tmp_path / "copy.mp4").read_bytes() == b"keep this output"


def test_runner_does_not_check_relative_outputs_in_the_callers_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caller = tmp_path / "caller"
    working = tmp_path / "working"
    caller.mkdir()
    working.mkdir()
    (caller / "copy.mp4").write_bytes(b"unrelated output")
    monkeypatch.chdir(caller)
    plan = output(input("input.mp4").video(), to="copy.mp4")

    with pytest.raises(BinaryNotFoundError, match="was not found"):
        plan.run(cwd=working, ffmpeg="missing-flowmpeg-ffmpeg")


@pytest.mark.parametrize(
    "source",
    ["clip.mp4", "file:clip.mp4", "https://example.com/clip.mp4"],
)
def test_audio_fallback_probe_uses_the_working_directory_without_changing_argv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
) -> None:
    sources: list[str] = []
    selected: list[Plan] = []

    def inspect(value: str, **kwargs: object) -> object:
        del kwargs
        sources.append(value)
        return parse_probe_data({"streams": []})

    def run(plan: Plan, **kwargs: object) -> RunResult:
        del kwargs
        selected.append(plan)
        return RunResult(0, 0, "", None, ("out.mp4",))

    monkeypatch.setattr(import_module("flowmpeg.probe"), "probe", inspect)
    monkeypatch.setattr("flowmpeg.runner.run", run)
    plan = shortcuts.trim(source, "out.mp4", duration=1)
    plan.run(cwd=tmp_path)

    expected = source if "://" in source else str(tmp_path / "clip.mp4")
    assert sources == [expected]
    assert selected[0].graph.inputs[0].source == source
    assert selected[0].outputs[0].destination == "out.mp4"


def test_working_directory_alias_check_runs_before_audio_probes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "input.mp4"
    source.write_bytes(b"original input")
    plan = shortcuts.trim(source, "input.mp4", duration=1, overwrite=True)
    monkeypatch.setattr(
        import_module("flowmpeg.probe"),
        "probe",
        lambda *args, **kwargs: pytest.fail("Input alias checks must precede probes"),
    )

    with pytest.raises(GraphError, match="cannot replace a plan input"):
        plan.run(cwd=tmp_path)

    assert source.read_bytes() == b"original input"


def test_cancelled_plan_does_not_probe_for_audio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = shortcuts.trim("input.mp4", "out.mp4", duration=1)
    monkeypatch.setattr(
        import_module("flowmpeg.probe"),
        "probe",
        lambda *args, **kwargs: pytest.fail("Cancelled plans must not probe"),
    )
    monkeypatch.setattr(
        "flowmpeg.runner.run",
        lambda *args, **kwargs: pytest.fail("Cancelled plans must not start FFmpeg"),
    )

    with pytest.raises(JobCancelledError, match="was cancelled"):
        plan.run(cancelled=lambda: True)


def test_audio_probe_cancellation_stops_before_later_sources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cancelled = threading.Event()
    sources: list[str] = []

    def inspect(value: str, **kwargs: object) -> object:
        del kwargs
        sources.append(value)
        cancelled.set()
        return parse_probe_data({"streams": [{"index": 0, "codec_type": "audio"}]})

    monkeypatch.setattr(import_module("flowmpeg.probe"), "probe", inspect)
    monkeypatch.setattr(
        "flowmpeg.runner.run",
        lambda *args, **kwargs: pytest.fail("Cancelled plans must not start FFmpeg"),
    )
    plan = shortcuts.join_matching(("one.mp4", "two.mp4"), "joined.mp4")

    with pytest.raises(JobCancelledError, match="was cancelled"):
        plan.run(cwd=tmp_path, cancelled=cancelled.is_set)

    assert sources == [str(tmp_path / "one.mp4")]


def test_audio_fallback_rejects_noncallable_cancellation_before_probing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = shortcuts.trim("input.mp4", "out.mp4", duration=1)
    monkeypatch.setattr(
        import_module("flowmpeg.probe"),
        "probe",
        lambda *args, **kwargs: pytest.fail("Invalid controls must not start probes"),
    )

    with pytest.raises(ValueError, match="predicate must be callable"):
        plan.run(cancelled=cast(Callable[[], bool], True))


def test_runner_refuses_dangling_output_symlink(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "copy.mp4"
    plan = output(input("movie.mp4").video(), to=target)
    original_lexists = os.path.lexists

    def report_dangling_link(path: str | os.PathLike[str]) -> bool:
        return os.fspath(path) == os.fspath(target) or original_lexists(path)

    monkeypatch.setattr(os.path, "lexists", report_dangling_link)

    with pytest.raises(OutputExistsError, match="already exists"):
        plan.run()


@pytest.mark.parametrize("name", ["copy file.mp4", "copy%20file.mp4", "copy#file.mp4"])
def test_runner_refuses_existing_file_protocol_path(
    tmp_path: Path,
    name: str,
) -> None:
    target = tmp_path / name
    target.touch()
    plan = output(input("movie.mp4").video(), to=f"file:{target}")

    with pytest.raises(OutputExistsError, match="already exists"):
        plan.run()


def test_plan_rejects_dash_output() -> None:
    with pytest.raises(GraphError, match="start with a dash"):
        output(input("movie.mp4").video(), to="-")


def test_runner_rejects_output_pipe_conflicts() -> None:
    plan = output(input("movie.mp4").video(), to="pipe:1")

    with pytest.raises(GraphError, match="reserves standard output"):
        plan.run()


@pytest.mark.parametrize("source", ["-", "pipe:0"])
def test_runner_rejects_input_pipe_conflicts(source: str, tmp_path: Path) -> None:
    plan = output(input(source).video(), to=tmp_path / "copy.mp4")

    with pytest.raises(GraphError, match="does not accept standard input"):
        plan.run()


def test_stderr_tail_keeps_the_latest_text() -> None:
    tail = _TextTail(10)

    tail.append("12345678")
    tail.append("abcde")

    assert tail.text() == "45678abcde"


def test_stderr_reader_redacts_before_bounding() -> None:
    tail = _TextTail(64)
    stream = io.StringIO(
        "https://media.example/video?token=" + "x" * 9_000 + "hidden-value\n"
    )

    _read_stderr(stream, tail)

    assert "hidden-value" not in tail.text()
    assert "token=<redacted>" in tail.text()


@pytest.mark.parametrize("value", [0.0, -1.0, inf, nan, True, "1"])
def test_runner_rejects_invalid_expected_duration(
    tmp_path: Path,
    value: object,
) -> None:
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    with pytest.raises(ValueError, match="positive and finite"):
        plan.run(expected_duration=cast(float, value))


@pytest.mark.parametrize("value", [0.0, -1.0, inf, nan, True, "1"])
def test_runner_rejects_invalid_timeout(tmp_path: Path, value: object) -> None:
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    with pytest.raises(ValueError, match="positive and finite"):
        plan.run(timeout=cast(float, value))


@pytest.mark.parametrize("value", [0.0, -1.0, inf, nan, True, "1"])
def test_runner_rejects_invalid_progress_interval(
    tmp_path: Path,
    value: object,
) -> None:
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    with pytest.raises(ValueError, match="positive and finite"):
        plan.run(progress_interval=cast(float, value))


@pytest.mark.parametrize("value", [-1.0, -inf, inf, nan, True, "1"])
def test_runner_rejects_invalid_termination_grace(
    tmp_path: Path,
    value: object,
) -> None:
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    with pytest.raises(ValueError, match="nonnegative and finite"):
        plan.run(termination_grace=cast(float, value))


@pytest.mark.parametrize("value", [0, -1, True, 1.5, "10"])
def test_runner_rejects_invalid_stderr_limit(
    tmp_path: Path,
    value: object,
) -> None:
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    with pytest.raises(ValueError, match="positive integer"):
        plan.run(stderr_limit=cast(int, value))


def test_runner_rejects_noncallable_cancellation(tmp_path: Path) -> None:
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    with pytest.raises(ValueError, match="predicate must be callable"):
        plan.run(cancelled=cast(Callable[[], bool], True))


def test_runner_cancels_before_starting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = False

    def start(*args: object, **kwargs: object) -> None:
        nonlocal started
        del args, kwargs
        started = True

    monkeypatch.setattr(subprocess, "Popen", start)
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    with pytest.raises(JobCancelledError, match="was cancelled"):
        plan.run(cancelled=lambda: True)

    assert not started


def test_runner_stops_process_after_cancellation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    process_started = False
    stopped = False

    class RunningProcess:
        def __init__(self) -> None:
            self.stdout = io.StringIO()
            self.stderr = io.StringIO()

        def poll(self) -> None:
            return None

    process = RunningProcess()

    def cancelled() -> bool:
        return process_started

    def start(*args: object, **kwargs: object) -> RunningProcess:
        nonlocal process_started
        process_started = True
        return process

    def stop(*args: object) -> bool:
        nonlocal stopped
        del args
        stopped = True
        return True

    monkeypatch.setattr(subprocess, "Popen", start)
    monkeypatch.setattr("flowmpeg.runner.stop_process_tree", stop)
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    with pytest.raises(JobCancelledError, match="was cancelled"):
        plan.run(cancelled=cancelled, termination_grace=0.01)

    assert stopped
    assert process.stdout.closed
    assert process.stderr.closed


def test_process_cleanup_does_not_mask_a_job_error() -> None:
    class BrokenProcess:
        def poll(self) -> None:
            return None

        def terminate(self) -> None:
            raise OSError("terminate failed")

        def kill(self) -> None:
            raise OSError("kill failed")

    process = cast(subprocess.Popen[str], BrokenProcess())

    assert stop_process_tree(process, 0.0) is False


def test_cleanup_warning_cannot_mask_a_job_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_warning(*args: object, **kwargs: object) -> None:
        raise RuntimeWarning("warnings are errors")

    monkeypatch.setattr("flowmpeg.runner.warnings.warn", fail_warning)

    _warn_unconfirmed_cleanup()


def test_process_cleanup_kills_after_poll_failure() -> None:
    class PollFailure:
        def __init__(self) -> None:
            self.killed = False

        def poll(self) -> int | None:
            raise OSError("poll failed")

        def kill(self) -> None:
            self.killed = True

        def wait(self, timeout: float | None = None) -> int:
            del timeout
            return -9

    value = PollFailure()
    process = cast(subprocess.Popen[str], value)

    assert stop_process_tree(process, 0.0) is True
    assert value.killed


def test_process_cleanup_reports_unconfirmed_exit() -> None:
    class StuckProcess:
        def __init__(self) -> None:
            self.killed = False

        def poll(self) -> None:
            return None

        def terminate(self) -> None:
            return None

        def kill(self) -> None:
            self.killed = True

        def wait(self, timeout: float | None = None) -> int:
            raise subprocess.TimeoutExpired(
                "ffmpeg",
                timeout if timeout is not None else 0.0,
            )

    value = StuckProcess()
    process = cast(subprocess.Popen[str], value)

    assert stop_process_tree(process, 0.0) is False
    assert value.killed


def test_runner_configures_a_separate_process_group(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FinishedProcess:
        def __init__(self) -> None:
            self.stdout = io.StringIO()
            self.stderr = io.StringIO()

        def poll(self) -> int:
            return 0

        def wait(self, timeout: float | None = None) -> int:
            del timeout
            return 0

    def start(*args: object, **kwargs: object) -> FinishedProcess:
        del args
        captured.update(kwargs)
        return FinishedProcess()

    monkeypatch.setattr(subprocess, "Popen", start)
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    plan.run(cwd=tmp_path)

    assert captured["cwd"] == str(tmp_path)

    if os.name == "nt":
        assert captured["creationflags"] == _WINDOWS_CREATE_NEW_PROCESS_GROUP | 4
    else:
        assert captured["start_new_session"] is True


@pytest.mark.parametrize("transition", ["startup", "cleanup", "wait"])
@pytest.mark.parametrize("control", ["timeout", "cancellation"])
def test_direct_runner_checks_controls_after_fast_exit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transition: str,
    control: str,
) -> None:
    runner = import_module("flowmpeg.runner")
    clock = [0.0]
    cleanup: list[str] = []

    class FinishedProcess:
        stdout = io.StringIO()
        stderr = io.StringIO()

        def poll(self) -> int:
            return 0

        def wait(self) -> int:
            if transition == "wait":
                clock[0] = 2.0
            return 0

    def start(*args: object, **kwargs: object) -> FinishedProcess:
        if transition == "startup":
            clock[0] = 2.0
        return FinishedProcess()

    def release(*args: object) -> None:
        cleanup.append("release")
        if transition == "cleanup":
            clock[0] = 2.0

    def stop(*args: object) -> bool:
        cleanup.append("stop")
        return True

    original_start = threading.Thread.start

    def finish_reader(thread: threading.Thread) -> None:
        original_start(thread)
        thread.join(timeout=2)
        assert not thread.is_alive()

    monkeypatch.setattr(runner, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(runner, "start_process", start)
    monkeypatch.setattr(runner, "release_process_tree", release)
    monkeypatch.setattr(runner, "stop_process_tree", stop)
    monkeypatch.setattr(threading.Thread, "start", finish_reader)
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")
    error = JobTimeoutError if control == "timeout" else JobCancelledError

    with pytest.raises(error):
        runner.run(
            plan,
            timeout=1 if control == "timeout" else None,
            cancelled=(lambda: clock[0] >= 2) if control == "cancellation" else None,
        )

    assert cleanup == (["stop", "release"] if transition == "startup" else ["release"])


def test_posix_cleanup_signals_the_process_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    signals: list[tuple[int, int]] = []

    class Process:
        pid = 123

    monkeypatch.setattr("flowmpeg.processes._WINDOWS", False)
    monkeypatch.setattr(os, "getpgid", lambda pid: pid + 1, raising=False)
    monkeypatch.setattr(signal, "SIGKILL", 9, raising=False)
    monkeypatch.setattr(
        os,
        "killpg",
        lambda group, value: signals.append((group, value)),
        raising=False,
    )
    process = cast(subprocess.Popen[str], Process())

    assert _signal_process_tree(process, force=False, grace=0)
    assert _signal_process_tree(process, force=True, grace=0)
    assert signals == [
        (124, signal.SIGTERM),
        (124, 9),
    ]


def test_windows_cleanup_targets_descendants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    class Process:
        pid = 456

    def run_taskkill(
        command: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        del kwargs
        commands.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr("flowmpeg.processes._WINDOWS", True)
    monkeypatch.setattr(subprocess, "run", run_taskkill)
    process = cast(subprocess.Popen[str], Process())

    assert _signal_process_tree(process, force=False, grace=1)
    assert _signal_process_tree(process, force=True, grace=1)
    assert commands == [
        ["taskkill", "/PID", "456", "/T"],
        ["taskkill", "/PID", "456", "/T", "/F"],
    ]


def test_progress_queue_keeps_only_the_latest_event() -> None:
    events: queue.Queue[Progress] = queue.Queue(maxsize=1)
    first = Progress(None, None, None, None, None, None, "continue", ())
    latest = Progress(None, None, None, None, None, None, "end", ())

    _put_latest(events, first)
    _put_latest(events, latest)

    assert events.qsize() == 1
    assert events.get_nowait() is latest


def test_slow_progress_callback_does_not_block_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callback_entered = threading.Event()
    release_callback = threading.Event()

    class RunningProcess:
        def __init__(self) -> None:
            self.stdout = io.StringIO("progress=continue\n")
            self.stderr = io.StringIO()

        def poll(self) -> None:
            return None

    process = RunningProcess()
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr("flowmpeg.runner.stop_process_tree", lambda *args: True)
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    def wait_on_progress(event: Progress) -> None:
        del event
        callback_entered.set()
        release_callback.wait(timeout=5)

    started = time.monotonic()
    try:
        with pytest.raises(JobTimeoutError, match="timed out"):
            plan.run(
                on_progress=wait_on_progress,
                timeout=0.1,
                termination_grace=0.01,
            )
    finally:
        release_callback.set()

    assert callback_entered.is_set()
    assert time.monotonic() - started < 1


@pytest.mark.parametrize("failed_start", [1, 2])
def test_thread_start_failure_stops_the_process(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failed_start: int,
) -> None:
    class FakeProcess:
        def __init__(self) -> None:
            self.stdout = io.StringIO()
            self.stderr = io.StringIO()
            self.returncode: int | None = None
            self.terminated = False

        def poll(self) -> int | None:
            return self.returncode

        def terminate(self) -> None:
            self.terminated = True
            self.returncode = -15

        def wait(self, timeout: float | None = None) -> int:
            del timeout
            assert self.returncode is not None
            return self.returncode

        def kill(self) -> None:
            self.returncode = -9

    process = FakeProcess()
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)
    original_start = threading.Thread.start
    starts = 0

    def fail_selected_start(thread: threading.Thread) -> None:
        nonlocal starts
        starts += 1
        if starts == failed_start:
            raise RuntimeError("thread start failed")
        original_start(thread)

    monkeypatch.setattr(threading.Thread, "start", fail_selected_start)
    plan = output(input("movie.mp4").video(), to=tmp_path / "copy.mp4")

    with pytest.raises(RuntimeError, match="thread start failed"):
        plan.run()

    assert process.terminated
    assert process.stdout.closed
    assert process.stderr.closed


@pytest.mark.integration
def test_runner_executes_generated_video(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is required")

    target = tmp_path / "generated.mp4"
    source = input(
        "testsrc2=duration=0.3:size=32x32:rate=10",
        "-f",
        "lavfi",
    )
    plan = output(
        source.video(),
        to=target,
        args=("-c:v", "mpeg4"),
    )
    events: list[Progress] = []

    result = plan.run(
        ffmpeg=ffmpeg,
        on_progress=events.append,
        expected_duration=0.3,
        timeout=10,
    )

    assert result.returncode == 0
    assert result.outputs == (str(target),)
    assert target.exists()
    assert events[-1].state == "end"


@pytest.mark.integration
def test_silent_relative_clip_runs_from_cwd_and_cannot_replace_its_input(
    tmp_path: Path,
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source = tmp_path / "input.mp4"
    subprocess.run(
        (
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x48:rate=10:duration=0.3",
            "-c:v",
            "mpeg4",
            str(source),
        ),
        check=True,
        timeout=10,
    )
    original = source.read_bytes()
    plan = shortcuts.trim("input.mp4", "trimmed.mp4", duration=0.2)
    result = plan.run(cwd=tmp_path, ffmpeg=ffmpeg, ffprobe=ffprobe, timeout=10)
    assert result.returncode == 0
    target = tmp_path / "trimmed.mp4"
    info = probe(target, ffprobe=ffprobe)
    assert len(info.video_streams) == 1
    assert not info.audio_streams

    unsafe = output(input(source).video(), to="input.mp4", args=("-c:v", "mpeg4"))
    with pytest.raises(GraphError, match="cannot replace a plan input"):
        unsafe.overwrite().run(cwd=tmp_path, ffmpeg=ffmpeg, timeout=10)
    assert source.read_bytes() == original


@pytest.mark.integration
def test_runner_raises_structured_execution_error(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is required")

    target = tmp_path / "bad.mp4"
    source = input(
        "color=black:size=16x16:duration=0.1",
        "-f",
        "lavfi",
    )
    plan = output(
        source.video(),
        to=target,
        args=("-c:v", "missing_flowmpeg_codec"),
    )

    with pytest.raises(ExecutionError) as captured:
        plan.run(ffmpeg=ffmpeg, timeout=10)

    assert str(captured.value) == f"FFmpeg exited with code {captured.value.returncode}"
    assert captured.value.returncode != 0
    assert "missing_flowmpeg_codec" in captured.value.stderr
    assert captured.value.command.startswith(ffmpeg)
