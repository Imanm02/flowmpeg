"""Background local commands started from the browser interface."""

from __future__ import annotations

import secrets
import subprocess
import sys
import threading
import time
import warnings
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import cast

from flowmpeg.diagnostics import redact_text
from flowmpeg.processes import release_process_tree, start_process, stop_process_tree
from flowmpeg.ui.history import JobHistory

MAX_JOB_OUTPUT = 200_000
MAX_PENDING_JOBS = 20
MAX_RETAINED_JOBS = 100


class JobQueueFullError(RuntimeError):
    """The session cannot accept another unfinished submission."""


class BoundedOutput:
    """Keep only the newest text from a command process."""

    def __init__(self, limit: int = MAX_JOB_OUTPUT) -> None:
        if limit < 1:
            raise ValueError("output limit must be positive")
        self.limit = limit
        self._value = ""

    def append(self, text: str) -> None:
        """Append text while retaining the configured tail."""

        self._value = (self._value + text)[-self.limit :]

    @property
    def value(self) -> str:
        """Return the retained output tail."""

        return self._value


class JobStatus(str, Enum):
    """Stable states exposed by the local job API."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


@dataclass(slots=True)
class UiJob:
    """Mutable internal state for one local command process."""

    id: str
    arguments: tuple[str, ...]
    display: str
    status: JobStatus = JobStatus.QUEUED
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    returncode: int | None = None
    output: str = ""
    cancel_requested: bool = False
    process: subprocess.Popen[str] | None = field(default=None, repr=False)
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def snapshot(self) -> UiJobSnapshot:
        """Copy public state while holding the job lock."""

        with self.lock:
            return UiJobSnapshot(
                id=self.id,
                display=self.display,
                status=self.status,
                created_at=self.created_at,
                started_at=self.started_at,
                finished_at=self.finished_at,
                returncode=self.returncode,
                output=self.output,
            )


@dataclass(frozen=True, slots=True)
class UiJobSnapshot:
    """Public state returned to browser polling requests."""

    id: str
    display: str
    status: JobStatus
    created_at: float
    started_at: float | None
    finished_at: float | None
    returncode: int | None
    output: str


JobRunner = Callable[[UiJob], int]


class JobManager:
    """Run local commands in a small ordered worker pool."""

    def __init__(
        self,
        *,
        max_parallel: int = 1,
        runner: JobRunner | None = None,
        history_file: Path | None = None,
        max_pending: int = MAX_PENDING_JOBS,
        max_retained: int = MAX_RETAINED_JOBS,
    ) -> None:
        if type(max_parallel) is not int or not 1 <= max_parallel <= 4:
            raise ValueError("max_parallel must be between 1 and 4")
        if type(max_pending) is not int or not 1 <= max_pending <= MAX_PENDING_JOBS:
            raise ValueError(f"max_pending must be between 1 and {MAX_PENDING_JOBS}")
        if (
            type(max_retained) is not int
            or not max_pending <= max_retained <= MAX_RETAINED_JOBS
        ):
            raise ValueError(
                f"max_retained must be between max_pending and {MAX_RETAINED_JOBS}"
            )
        self._max_pending = max_pending
        self._max_retained = max_retained
        self._pending = 0
        self._executor = ThreadPoolExecutor(
            max_workers=max_parallel,
            thread_name_prefix="flowmpeg-ui",
        )
        self._runner = runner or self._run_process
        self._jobs: dict[str, UiJob] = {}
        self._futures: dict[str, Future[None]] = {}
        self._lock = threading.RLock()
        self._closed = False
        self._history: JobHistory | None = None
        self.history_error: str | None = None
        if history_file is not None:
            try:
                self._history = JobHistory(history_file)
                for record in self._history.load():
                    status = JobStatus(cast(str, record["status"]))
                    interrupted = status in {JobStatus.QUEUED, JobStatus.RUNNING}
                    job = UiJob(
                        cast(str, record["id"]),
                        (),
                        cast(str, record["display"]),
                        status=JobStatus.INTERRUPTED if interrupted else status,
                        created_at=cast(float, record["created_at"]),
                        started_at=cast(float | None, record["started_at"]),
                        finished_at=time.time()
                        if interrupted
                        else cast(float | None, record["finished_at"]),
                        returncode=None
                        if interrupted
                        else cast(int | None, record["returncode"]),
                        output=cast(str, record["output"]),
                    )
                    self._jobs[job.id] = job
                self._prune_finished(self._max_retained)
                self._persist()
            except (OSError, ValueError, TypeError, RecursionError) as error:
                self._history_failed(error)

    def _history_failed(self, error: Exception) -> None:
        del error
        if self._history is not None:
            self._history.close()
            self._history = None
        if self.history_error is None:
            self.history_error = "UI history is unavailable; jobs continue in memory. Check --history-file or use --no-history."
            warnings.warn(self.history_error, RuntimeWarning, stacklevel=2)

    def _persist(self) -> None:
        with self._lock:
            if self._history is not None:
                try:
                    self._history.save(
                        [asdict(job.snapshot()) for job in self._jobs.values()]
                    )
                except (OSError, ValueError, TypeError, RecursionError) as error:
                    self._history_failed(error)

    def start(self, arguments: tuple[str, ...], display: str) -> UiJobSnapshot:
        """Queue one already validated Flowmpeg argument list."""

        if not arguments:
            raise ValueError("job arguments cannot be empty")
        if arguments[0] == "ui":
            raise ValueError("the UI command cannot be started from the UI")
        with self._lock:
            if self._closed:
                raise RuntimeError("job manager is closed")
            if self._pending >= self._max_pending:
                raise JobQueueFullError(
                    f"The local job queue is full ({self._max_pending} pending). "
                    "Wait for work to finish before submitting another job."
                )
            self._prune_finished(self._max_retained - 1)
            job = UiJob(secrets.token_urlsafe(12), arguments, display)
            self._jobs[job.id] = job
            self._persist()
            self._pending += 1
            self._futures[job.id] = self._executor.submit(self._execute, job)
            return job.snapshot()

    def _prune_finished(self, keep: int) -> None:
        """Make room by removing the oldest terminal records, never active work."""

        for job in sorted(self._jobs.values(), key=lambda item: item.created_at):
            if len(self._jobs) <= keep:
                break
            with job.lock:
                if job.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
                    continue
            self._jobs.pop(job.id, None)
            self._futures.pop(job.id, None)

    def get(self, job_id: str) -> UiJobSnapshot | None:
        """Return one current job snapshot."""

        with self._lock:
            job = self._jobs.get(job_id)
        return None if job is None else job.snapshot()

    def list(self) -> tuple[UiJobSnapshot, ...]:
        """Return newest jobs first."""

        with self._lock:
            jobs = tuple(reversed(self._jobs.values()))
        return tuple(job.snapshot() for job in jobs)

    def wait(self, job_id: str, timeout: float | None = None) -> UiJobSnapshot:
        """Wait for one job, primarily for callers that need synchronization."""

        with self._lock:
            future = self._futures.get(job_id)
        if future is None:
            raise KeyError(job_id)
        future.result(timeout=timeout)
        snapshot = self.get(job_id)
        if snapshot is None:
            raise KeyError(job_id)
        return snapshot

    def cancel(self, job_id: str) -> bool:
        """Cancel a queued or running job."""

        return self.cancel_snapshot(job_id) is not None

    def cancel_snapshot(self, job_id: str) -> UiJobSnapshot | None:
        """Cancel work and return its snapshot even if retention removes the record."""

        with self._lock:
            job = self._jobs.get(job_id)
            future = self._futures.get(job_id)
        if job is None or future is None:
            return None
        process: subprocess.Popen[str] | None = None
        with job.lock:
            if job.status in {
                JobStatus.SUCCEEDED,
                JobStatus.FAILED,
                JobStatus.CANCELLED,
                JobStatus.INTERRUPTED,
            }:
                return None
            job.cancel_requested = True
            if job.status is JobStatus.QUEUED:
                job.status = JobStatus.CANCELLED
                job.finished_at = time.time()
            process = job.process
        if process is not None:
            stop_process_tree(process, 2.0)
        self._persist()
        return job.snapshot()

    def clear_finished(self) -> int:
        """Remove terminal jobs from the session list."""

        terminal = {
            JobStatus.SUCCEEDED,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
            JobStatus.INTERRUPTED,
        }
        with self._lock:
            job_ids = [
                job_id for job_id, job in self._jobs.items() if job.status in terminal
            ]
            for job_id in job_ids:
                self._jobs.pop(job_id, None)
                self._futures.pop(job_id, None)
            self._persist()
        return len(job_ids)

    def close(self, *, wait: bool = True) -> None:
        """Stop accepting jobs and release worker threads."""

        with self._lock:
            self._closed = True
            active_ids = [
                job.id
                for job in self._jobs.values()
                if job.status in {JobStatus.QUEUED, JobStatus.RUNNING}
            ]
        for job_id in active_ids:
            self.cancel(job_id)
        self._executor.shutdown(wait=wait, cancel_futures=True)
        self._persist()
        with self._lock:
            if self._history is not None:
                self._history.close()
                self._history = None

    def _execute(self, job: UiJob) -> None:
        try:
            self._execute_job(job)
        finally:
            with self._lock:
                self._pending -= 1

    def _execute_job(self, job: UiJob) -> None:
        with job.lock:
            if job.cancel_requested:
                job.status = JobStatus.CANCELLED
                if job.finished_at is None:
                    job.finished_at = time.time()
                job.arguments = ()
                return
            job.status = JobStatus.RUNNING
            job.started_at = time.time()
        self._persist()
        try:
            returncode = self._runner(job)
        except Exception as error:
            with job.lock:
                job.output = redact_text(str(error))[-MAX_JOB_OUTPUT:]
            returncode = -1
        with job.lock:
            job.returncode = returncode
            job.finished_at = time.time()
            job.status = (
                JobStatus.CANCELLED
                if job.cancel_requested
                else JobStatus.SUCCEEDED
                if returncode == 0
                else JobStatus.FAILED
            )
            job.arguments = ()
        self._persist()

    def _run_process(self, job: UiJob) -> int:
        with job.lock:
            if job.cancel_requested:
                return 130
        process = start_process(
            (sys.executable, "-m", "flowmpeg", *job.arguments),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            shell=False,
        )
        output = BoundedOutput()
        with job.lock:
            job.process = process
            cancelled_at_handoff = job.cancel_requested
        try:
            if cancelled_at_handoff:
                stop_process_tree(process, 2.0)
                return process.wait(timeout=2.0)
            if process.stdout is None:
                raise RuntimeError("job output pipe is unavailable")
            while True:
                chunk = process.stdout.read(4096)
                if not chunk:
                    break
                output.append(chunk)
                with job.lock:
                    job.output = output.value
            return process.wait()
        finally:
            try:
                if process.poll() is None:
                    stop_process_tree(process, 2.0)
                    process.wait(timeout=2.0)
            finally:
                release_process_tree(process)
                try:
                    if process.stdout is not None:
                        process.stdout.close()
                finally:
                    with job.lock:
                        job.process = None


__all__ = [
    "BoundedOutput",
    "JobStatus",
    "JobManager",
    "JobQueueFullError",
    "JobRunner",
    "MAX_JOB_OUTPUT",
    "MAX_PENDING_JOBS",
    "MAX_RETAINED_JOBS",
    "UiJob",
    "UiJobSnapshot",
]
