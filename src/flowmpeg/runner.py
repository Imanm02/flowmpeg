"""Synchronous FFmpeg plan execution."""

from __future__ import annotations

import math
import os
import queue
import subprocess
import threading
import time
import warnings
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, TextIO, TypeVar

from flowmpeg.diagnostics import display_argv, redact_text
from flowmpeg.errors import (
    BinaryNotFoundError,
    BinaryUnusableError,
    ExecutionError,
    GraphError,
    JobCancelledError,
    JobTimeoutError,
    OutputExistsError,
)
from flowmpeg.pathing import local_path
from flowmpeg.plan import Plan
from flowmpeg.processes import release_process_tree, start_process, stop_process_tree
from flowmpeg.progress import Progress, ProgressParser
from flowmpeg.protocol import bounded_lines

_QueueValue = TypeVar("_QueueValue")


@dataclass(frozen=True, slots=True)
class RunResult:
    """The outcome of a completed FFmpeg process."""

    returncode: int
    elapsed: float
    stderr: str
    last_progress: Progress | None
    outputs: tuple[str, ...]


def run(
    plan: Plan,
    *,
    ffmpeg: str = "ffmpeg",
    cwd: str | os.PathLike[str] | None = None,
    cancelled: Callable[[], bool] | None = None,
    on_progress: Callable[[Progress], None] | None = None,
    expected_duration: float | None = None,
    timeout: float | None = None,
    progress_interval: float = 0.5,
    stderr_limit: int = 128_000,
    termination_grace: float = 2.0,
) -> RunResult:
    """Run a plan and report machine-readable FFmpeg progress."""

    _validate_run_controls(
        cancelled,
        on_progress,
        expected_duration,
        timeout,
        progress_interval,
        stderr_limit,
        termination_grace,
    )
    started = time.monotonic()
    working_directory = None if cwd is None else os.fspath(cwd)
    if working_directory == "":
        raise ValueError("Working directory cannot be empty")

    _raise_cancelled(cancelled)
    _check_outputs(plan, working_directory)
    _check_pipes(plan)
    compiled = plan.compile(ffmpeg, cwd=working_directory)
    argv = (
        compiled.argv[0],
        "-progress",
        "pipe:1",
        "-nostats",
        "-stats_period",
        f"{progress_interval:g}",
        *compiled.argv[1:],
    )
    command = display_argv(argv)
    _raise_cancelled(cancelled)
    _raise_timeout(timeout, started)

    try:
        process = start_process(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            cwd=working_directory,
        )
    except FileNotFoundError as error:
        raise BinaryNotFoundError(
            f"FFmpeg was not found: {ffmpeg}", tool="ffmpeg"
        ) from error
    except OSError as error:
        raise BinaryUnusableError(
            f"FFmpeg could not be started: {ffmpeg}", tool="ffmpeg"
        ) from error

    assert process.stdout is not None
    assert process.stderr is not None
    progress_events: queue.Queue[Progress] = queue.Queue(maxsize=1)
    reader_failures: queue.Queue[BaseException] = queue.Queue(maxsize=1)
    parser = ProgressParser(expected_duration)
    stderr_tail = _TextTail(stderr_limit)
    callback_events: queue.Queue[Progress] | None = None
    callback_failures: queue.Queue[BaseException] | None = None
    callback_stop = threading.Event()
    callback_thread: threading.Thread | None = None
    if on_progress is not None:
        callback_events = queue.Queue(maxsize=1)
        callback_failures = queue.Queue(maxsize=1)
        callback_thread = threading.Thread(
            target=_dispatch_progress,
            args=(
                callback_events,
                callback_stop,
                on_progress,
                callback_failures,
            ),
            name="flowmpeg-callback",
            daemon=True,
        )
    progress_thread = threading.Thread(
        target=_owned_reader,
        args=(_read_progress, process.stdout, parser, progress_events, reader_failures),
        name="flowmpeg-progress",
        daemon=True,
    )
    stderr_thread = threading.Thread(
        target=_owned_reader,
        args=(_read_stderr, process.stderr, stderr_tail, reader_failures),
        name="flowmpeg-stderr",
        daemon=True,
    )
    last_progress: Progress | None = None
    progress_started = False
    stderr_started = False
    callback_started = False

    try:
        if callback_thread is not None:
            callback_thread.start()
            callback_started = True
        progress_thread.start()
        progress_started = True
        stderr_thread.start()
        stderr_started = True
        while (
            process.poll() is None
            or progress_thread.is_alive()
            or stderr_thread.is_alive()
        ):
            _raise_cancelled(cancelled)
            _raise_worker_failure(reader_failures)
            _raise_worker_failure(callback_failures)
            _raise_timeout(timeout, started)
            try:
                event = progress_events.get(timeout=0.05)
            except queue.Empty:
                continue
            last_progress = event
            if callback_events is not None:
                _put_latest(callback_events, event)

        _raise_worker_failure(reader_failures)
        remaining = _take_latest_progress(progress_events)
        if remaining is not None:
            last_progress = remaining
            if callback_events is not None:
                _put_latest(callback_events, remaining)
        callback_stop.set()
        while callback_thread is not None and callback_thread.is_alive():
            _raise_cancelled(cancelled)
            _raise_worker_failure(callback_failures)
            _raise_timeout(timeout, started)
            callback_thread.join(timeout=0.05)
        _raise_worker_failure(callback_failures)
        _raise_cancelled(cancelled)
        _raise_timeout(timeout, started)
    except BaseException:
        if not stop_process_tree(process, termination_grace):
            _warn_unconfirmed_cleanup()
        raise
    finally:
        callback_stop.set()
        release_process_tree(process)
        if progress_started:
            progress_thread.join(timeout=termination_grace)
        if stderr_started:
            stderr_thread.join(timeout=termination_grace)
        if callback_started and callback_thread is not None:
            callback_thread.join(timeout=termination_grace)
        if not progress_thread.is_alive():
            _close_pipe(process.stdout)
        if not stderr_thread.is_alive():
            _close_pipe(process.stderr)

    returncode = process.wait()
    elapsed = time.monotonic() - started
    stderr = redact_text(stderr_tail.text())
    if returncode != 0:
        message = f"FFmpeg exited with code {returncode}"
        raise ExecutionError(
            message,
            returncode=returncode,
            stderr=stderr,
            command=command,
        )

    _raise_cancelled(cancelled)
    _raise_timeout(timeout, started)
    return RunResult(
        returncode,
        elapsed,
        stderr,
        last_progress,
        tuple(output.destination for output in plan.outputs),
    )


def _owned_reader(reader: Callable[..., None], stream: TextIO, *args: Any) -> None:
    try:
        reader(stream, *args)
    finally:
        with suppress(BaseException):
            stream.close()


def _read_progress(
    stream: TextIO,
    parser: ProgressParser,
    events: queue.Queue[Progress],
    failures: queue.Queue[BaseException],
) -> None:
    try:
        for line in bounded_lines(stream):
            event = parser.feed_line(line)
            if event is not None:
                _put_latest(events, event)
    except BaseException as error:
        _put_latest(failures, error)


def _dispatch_progress(
    events: queue.Queue[Progress],
    stop: threading.Event,
    callback: Callable[[Progress], None],
    failures: queue.Queue[BaseException],
) -> None:
    while not stop.is_set() or not events.empty():
        try:
            event = events.get(timeout=0.05)
        except queue.Empty:
            continue
        try:
            callback(event)
        except BaseException as error:
            _put_latest(failures, error)
            stop.set()
            return


def _put_latest(
    events: queue.Queue[_QueueValue],
    event: _QueueValue,
) -> None:
    try:
        events.put_nowait(event)
        return
    except queue.Full:
        pass
    with suppress(queue.Empty):
        events.get_nowait()
    try:
        events.put_nowait(event)
    except queue.Full:
        return


def _take_latest_progress(events: queue.Queue[Progress]) -> Progress | None:
    latest: Progress | None = None
    while True:
        try:
            latest = events.get_nowait()
        except queue.Empty:
            return latest


def _raise_worker_failure(
    failures: queue.Queue[BaseException] | None,
) -> None:
    if failures is None:
        return
    try:
        error = failures.get_nowait()
    except queue.Empty:
        return
    raise error


def _raise_timeout(timeout: float | None, started: float) -> None:
    if timeout is not None and time.monotonic() - started >= timeout:
        raise JobTimeoutError(f"FFmpeg timed out after {timeout:g} seconds")


def _raise_cancelled(cancelled: Callable[[], bool] | None) -> None:
    if cancelled is not None and cancelled():
        raise JobCancelledError("FFmpeg job was cancelled")


def _require_positive_finite(name: str, value: float) -> None:
    if not _is_finite_number(value) or value <= 0:
        raise ValueError(f"{name} must be positive and finite")


def _validate_run_controls(
    cancelled: Callable[[], bool] | None,
    on_progress: Callable[[Progress], None] | None,
    expected_duration: float | None,
    timeout: float | None,
    progress_interval: float,
    stderr_limit: int,
    termination_grace: float,
) -> None:
    if expected_duration is not None:
        _require_positive_finite("Expected duration", expected_duration)
    if cancelled is not None and not callable(cancelled):
        raise ValueError("Cancellation predicate must be callable")
    if on_progress is not None and not callable(on_progress):
        raise ValueError("Progress callback must be callable")
    if timeout is not None:
        _require_positive_finite("Timeout", timeout)
    _require_positive_finite("Progress interval", progress_interval)
    if (
        isinstance(stderr_limit, bool)
        or not isinstance(stderr_limit, int)
        or stderr_limit <= 0
    ):
        raise ValueError("Stderr limit must be a positive integer")
    _require_nonnegative_finite("Termination grace", termination_grace)
    if termination_grace > threading.TIMEOUT_MAX:
        raise ValueError(
            f"Termination grace cannot exceed {threading.TIMEOUT_MAX:g} seconds"
        )


def _require_nonnegative_finite(name: str, value: float) -> None:
    if not _is_finite_number(value) or value < 0:
        raise ValueError(f"{name} must be nonnegative and finite")


def _is_finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _read_stderr(
    stream: TextIO,
    tail: _TextTail,
    failures: queue.Queue[BaseException] | None = None,
) -> None:
    try:
        for line in bounded_lines(stream):
            tail.append(redact_text(line))
    except BaseException as error:
        if failures is None:
            raise
        _put_latest(failures, error)


def _warn_unconfirmed_cleanup() -> None:
    try:
        warnings.warn(
            "FFmpeg cleanup could not confirm process exit",
            RuntimeWarning,
            stacklevel=3,
        )
    except Warning:
        return


def _close_pipe(stream: IO[Any]) -> None:
    try:
        stream.close()
    except OSError:
        return


def _check_outputs(plan: Plan, cwd: str | None = None) -> None:
    if plan.overwrite_enabled:
        return
    for output in plan.outputs:
        path = local_path(output.destination)
        if path is not None and cwd is not None and not path.is_absolute():
            path = Path(cwd) / path
        if path is not None and os.path.lexists(path):
            raise OutputExistsError(f"Output already exists: {path}")


def _check_pipes(plan: Plan) -> None:
    if any(
        node.source == "-" or node.source.startswith("pipe:")
        for node in plan.graph.inputs
    ):
        raise GraphError("The synchronous runner does not accept standard input")
    if any(
        output.destination == "-" or output.destination.startswith("pipe:")
        for output in plan.outputs
    ):
        raise GraphError("The synchronous runner reserves standard output")


class _TextTail:
    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._size = 0
        self._parts: deque[str] = deque()

    def append(self, value: str) -> None:
        if len(value) >= self._limit:
            self._parts.clear()
            self._parts.append(value[-self._limit :])
            self._size = self._limit
            return
        self._parts.append(value)
        self._size += len(value)
        while self._size > self._limit and self._parts:
            removed = self._parts.popleft()
            self._size -= len(removed)
            overflow = self._size - self._limit
            if overflow < 0:
                kept = removed[overflow:]
                self._parts.appendleft(kept)
                self._size += len(kept)

    def text(self) -> str:
        return "".join(self._parts)
