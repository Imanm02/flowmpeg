"""Bound complete tool responses while checking cancellation during reads."""

from __future__ import annotations

import io
import math
import queue
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from contextlib import suppress

from flowmpeg.errors import (
    AnalysisLimitError,
    BinaryNotFoundError,
    BinaryUnusableError,
    JobCancelledError,
    JobTimeoutError,
)
from flowmpeg.processes import release_process_tree, start_process, stop_process_tree


def capture_text(
    argv: Sequence[str],
    *,
    tool: str,
    activity: str,
    timeout: float | None,
    cancelled: Callable[[], bool] | None = None,
    stdout_limit: int = 8_388_608,
    stderr_limit: int = 131_072,
) -> subprocess.CompletedProcess[str]:
    """Retain at most the selected byte budgets, never an unbounded pipe."""

    if not argv or not argv[0]:
        raise BinaryNotFoundError(f"{tool} was not found", tool=tool)
    if timeout is not None:
        try:
            valid = (
                not isinstance(timeout, bool) and math.isfinite(timeout) and timeout > 0
            )
        except (TypeError, OverflowError):
            valid = False
        if not valid:
            raise ValueError("Capture timeout must be positive and finite")
    if cancelled is not None and not callable(cancelled):
        raise ValueError("Cancellation predicate must be callable")
    for bound in (stdout_limit, stderr_limit):
        if type(bound) is not int or not 1 <= bound <= 67_108_864:
            raise ValueError("Capture byte limits must be between 1 and 67108864")
    started = time.monotonic()

    def check() -> None:
        if cancelled is not None and cancelled():
            raise JobCancelledError(f"{tool} {activity} was cancelled")
        if timeout is not None and time.monotonic() - started >= timeout:
            raise JobTimeoutError(f"{tool} {activity} timed out")

    check()
    try:
        child = start_process(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
        )
    except FileNotFoundError as error:
        raise BinaryNotFoundError(
            f"{tool} was not found: {argv[0]}", tool=tool
        ) from error
    except OSError as error:
        raise BinaryUnusableError(
            f"{tool} could not be started: {argv[0]}", tool=tool
        ) from error
    events: queue.Queue[tuple[int, bytes | BaseException | None]] = queue.Queue(16)
    stopped = threading.Event()

    def put(index: int, value: bytes | BaseException | None) -> None:
        while not stopped.is_set():
            try:
                events.put((index, value), timeout=0.05)
                return
            except queue.Full:
                continue

    def read(index: int, stream: io.BufferedReader) -> None:
        try:
            while chunk := stream.read1(65_536):
                put(index, chunk)
        except BaseException as error:
            put(index, error)
        finally:
            put(index, None)
            with suppress(BaseException):
                stream.close()

    buffers = (bytearray(), bytearray())
    limits = (stdout_limit, stderr_limit)
    readers: list[threading.Thread] = []
    try:
        for index, stream in enumerate((child.stdout, child.stderr)):
            assert stream is not None
            thread = threading.Thread(target=read, args=(index, stream), daemon=True)
            thread.start()
            readers.append(thread)
        pending = 2
        while pending:
            check()
            try:
                index, value = events.get(timeout=0.05)
            except queue.Empty:
                continue
            if isinstance(value, BaseException):
                raise value
            if value is None:
                pending -= 1
                continue
            if len(buffers[index]) + len(value) > limits[index]:
                pipe = "stdout" if index == 0 else "stderr"
                raise AnalysisLimitError(
                    f"{tool} {pipe} exceeds its {limits[index]} byte limit"
                )
            buffers[index].extend(value)
        while child.poll() is None:
            check()
            try:
                child.wait(timeout=0.05)
            except subprocess.TimeoutExpired:
                continue
        check()
        assert child.returncode is not None
        return subprocess.CompletedProcess(
            argv,
            child.returncode,
            buffers[0].decode("utf-8", errors="replace"),
            buffers[1].decode("utf-8", errors="replace"),
        )
    except BaseException:
        stopped.set()
        with suppress(BaseException):
            stop_process_tree(child, 2.0)
        raise
    finally:
        stopped.set()
        release_process_tree(child)
        for thread in readers:
            thread.join(timeout=2)
        if not any(thread.is_alive() for thread in readers):
            for stream in (child.stdout, child.stderr):
                if stream is not None:
                    with suppress(OSError):
                        stream.close()
