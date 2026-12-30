"""Shared process handling for FFmpeg media analysis."""

from __future__ import annotations

import math
import queue
import subprocess
import threading
import time
import warnings
from collections.abc import Callable
from contextlib import suppress
from typing import Generic, TextIO, TypeVar

from flowmpeg.diagnostics import redact_text
from flowmpeg.errors import (
    AnalysisLimitError,
    BinaryNotFoundError,
    BinaryUnusableError,
    GraphError,
    JobCancelledError,
    JobTimeoutError,
)
from flowmpeg.processes import release_process_tree, start_process, stop_process_tree

MAX_ANALYSIS_LINE = 16_384
MAX_ANALYSIS_RESULTS = 100_000
ANALYSIS_STDERR_LIMIT = 128_000
_Item = TypeVar("_Item")


class AnalysisEvents(Generic[_Item]):
    """Bound retained typed events without silently truncating a report."""

    def __init__(self, limit: int = MAX_ANALYSIS_RESULTS) -> None:
        if type(limit) is not int or not 1 <= limit <= MAX_ANALYSIS_RESULTS:
            raise GraphError("Analysis result limit is out of range")
        self.limit = limit
        self.values: list[_Item] = []

    def append(self, value: _Item) -> None:
        """Keep an event or fail before the result grows past its limit."""

        if len(self.values) >= self.limit:
            raise AnalysisLimitError("Analysis exceeded its retained result limit")
        self.values.append(value)


def run_ffmpeg_analysis(
    argv: tuple[str, ...],
    *,
    timeout: float | None,
    activity: str,
    on_line: Callable[[str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> tuple[str, int]:
    """Parse diagnostics as they arrive and keep only a bounded redacted tail."""

    return run_text_analysis(
        argv,
        tool="ffmpeg",
        timeout=timeout,
        activity=activity,
        on_stderr=on_line,
        cancelled=cancelled,
    )


def run_text_analysis(
    argv: tuple[str, ...],
    *,
    tool: str,
    timeout: float | None,
    activity: str,
    on_stdout: Callable[[str], None] | None = None,
    on_stderr: Callable[[str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    stderr_limit: int = ANALYSIS_STDERR_LIMIT,
    line_limit: int = MAX_ANALYSIS_LINE,
) -> tuple[str, int]:
    """Read bounded chunks through a small queue, with one shared deadline."""

    if not argv or not argv[0]:
        raise BinaryNotFoundError(f"The {tool} executable cannot be empty", tool=tool)
    if timeout is not None:
        valid = not isinstance(timeout, bool) and isinstance(timeout, int | float)
        try:
            valid = valid and math.isfinite(timeout) and timeout > 0
        except OverflowError:
            valid = False
        if not valid:
            raise GraphError("Analysis timeout must be positive and finite")
    for name, bound, upper in (
        ("stderr", stderr_limit, ANALYSIS_STDERR_LIMIT),
        ("line", line_limit, MAX_ANALYSIS_LINE),
    ):
        if type(bound) is not int or not 1 <= bound <= upper:
            raise GraphError(f"Analysis {name} limit is out of range")
    for callback in (on_stdout, on_stderr, cancelled):
        if callback is not None and not callable(callback):
            raise GraphError("Analysis callbacks must be callable")
    started = time.monotonic()

    def check() -> None:
        if cancelled is not None and cancelled():
            raise JobCancelledError(f"{tool} {activity} was cancelled")
        if timeout is not None and time.monotonic() - started >= timeout:
            raise JobTimeoutError(f"{tool} {activity} timed out")

    check()

    try:
        process = start_process(
            argv,
            stdout=subprocess.PIPE if on_stdout is not None else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
        )
    except FileNotFoundError as error:
        raise BinaryNotFoundError(
            f"{tool} was not found: {argv[0]}",
            tool=tool,
        ) from error
    except OSError as error:
        raise BinaryUnusableError(
            f"{tool} could not be started: {argv[0]}",
            tool=tool,
        ) from error
    events: queue.Queue[tuple[str, str | BaseException | None]] = queue.Queue(16)
    stop = threading.Event()
    readers: list[threading.Thread] = []

    def put(name: str, value: str | BaseException | None) -> None:
        while not stop.is_set():
            try:
                events.put((name, value), timeout=0.05)
                return
            except queue.Full:
                continue

    def read(name: str, stream: TextIO) -> None:
        try:
            while chunk := stream.readline(4096):
                put(name, chunk)
        except BaseException as error:
            put(name, error)
        finally:
            put(name, None)
            with suppress(BaseException):
                stream.close()

    pending = {"stderr": ""}
    if on_stdout is not None:
        pending["stdout"] = ""
    tail = ""
    try:
        for name in pending:
            stream = getattr(process, name)
            if stream is None:
                raise BinaryUnusableError(
                    f"{tool} {name} pipe is unavailable", tool=tool
                )
            reader = threading.Thread(target=read, args=(name, stream), daemon=True)
            readers.append(reader)
            reader.start()
        while pending:
            check()
            try:
                name, value = events.get(timeout=0.05)
            except queue.Empty:
                continue
            if isinstance(value, BaseException):
                if isinstance(value, subprocess.TimeoutExpired):
                    raise JobTimeoutError(f"{tool} {activity} timed out") from value
                raise value
            data = pending[name] + (value or "")
            lines = data.split("\n")
            pending[name] = lines.pop()
            if value is None:
                if pending[name]:
                    lines.append(pending[name])
                del pending[name]
            elif len(pending[name]) > line_limit:
                raise AnalysisLimitError("Analysis exceeded its line length limit")
            for line in lines:
                check()
                if len(line) > line_limit:
                    raise AnalysisLimitError("Analysis exceeded its line length limit")
                if name == "stderr":
                    tail = (tail + redact_text(line + "\n"))[-stderr_limit:]
                callback = on_stdout if name == "stdout" else on_stderr
                if callback is not None:
                    callback(line.rstrip("\r"))
        while True:
            check()
            try:
                code = process.wait(timeout=0.05)
                break
            except subprocess.TimeoutExpired:
                continue
        if code is None:
            raise BinaryUnusableError(f"{tool} ended without a return code", tool=tool)
        return tail.rstrip("\n"), code
    except BaseException:
        stop.set()
        _stop_after_failure(process)
        raise
    finally:
        stop.set()
        release_process_tree(process)
        for reader in readers:
            reader.join(timeout=2.0)
        if not any(reader.is_alive() for reader in readers):
            _close_pipes(process)


def _stop_after_failure(process: subprocess.Popen[str]) -> None:
    try:
        stopped = stop_process_tree(process, 2.0)
    except BaseException:
        stopped = False
    if not stopped:
        try:
            warnings.warn(
                "FFmpeg analysis cleanup could not confirm process exit",
                RuntimeWarning,
                stacklevel=3,
            )
        except Warning:
            return


def _close_pipes(process: subprocess.Popen[str]) -> None:
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(process, name, None)
        close = getattr(stream, "close", None)
        if callable(close):
            try:
                close()
            except BaseException:
                continue


__all__ = ["run_ffmpeg_analysis", "run_text_analysis", "AnalysisEvents"]
