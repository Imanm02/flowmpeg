"""Run named media plans with cancellation and clear result states."""

from __future__ import annotations

import math
import os
import tempfile
import threading
import time
import warnings
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path, PurePath, PureWindowsPath
from typing import Literal, TypeAlias

from flowmpeg.compression import TargetSizeError, TargetSizeWorkflow
from flowmpeg.diagnostics import redact_text
from flowmpeg.errors import FlowmpegError, JobCancelledError
from flowmpeg.hdr import HdrWorkflow
from flowmpeg.loudness import LoudnessMeasurement
from flowmpeg.plan import Plan
from flowmpeg.progress import Progress
from flowmpeg.workflows import LoudnessStage, LoudnessWorkflow

BatchStatus: TypeAlias = Literal["completed", "failed", "cancelled", "skipped"]
Pathish: TypeAlias = str | os.PathLike[str]


@dataclass(frozen=True, slots=True)
class BatchJob:
    """One named plan and its execution limits."""

    name: str
    plan: Plan
    expected_duration: float | None = None
    timeout: float | None = None
    cwd: Pathish | None = None
    depends_on: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Batch job names cannot be empty")
        _validate_dependencies(self.name, self.depends_on)
        if not isinstance(self.plan, Plan):
            raise TypeError("Batch jobs require a Plan")
        _optional_positive("Expected duration", self.expected_duration)
        _optional_positive("Timeout", self.timeout)
        if self.cwd is not None and not isinstance(self.cwd, str | os.PathLike):
            raise TypeError("Batch job working directories must be path-like")
        if self.cwd is not None and os.fspath(self.cwd) == "":
            raise ValueError("Batch job working directories cannot be empty")


@dataclass(frozen=True, slots=True)
class WorkflowJob:
    """A named staged media workflow with per-job execution controls."""

    name: str
    workflow: TargetSizeWorkflow | HdrWorkflow | LoudnessWorkflow
    expected_duration: float | None = None
    timeout: float | None = None
    depends_on: tuple[str, ...] = ()
    measurement_timeout: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Batch job names cannot be empty")
        _validate_dependencies(self.name, self.depends_on)
        if not isinstance(
            self.workflow, TargetSizeWorkflow | HdrWorkflow | LoudnessWorkflow
        ):
            raise TypeError("Workflow jobs require a measured media workflow")
        _optional_positive("Expected duration", self.expected_duration)
        _optional_positive("Timeout", self.timeout)
        _optional_positive("Measurement timeout", self.measurement_timeout)
        if self.measurement_timeout is not None and not isinstance(
            self.workflow, LoudnessWorkflow
        ):
            raise ValueError("Measurement timeout is only supported for loudness jobs")


BatchEntry: TypeAlias = BatchJob | WorkflowJob


def job_outputs(job: BatchEntry) -> tuple[str, ...]:
    """Return final destinations, never temporary workflow candidates."""

    if isinstance(job, BatchJob):
        return tuple(value.destination for value in job.plan.outputs)
    return (job.workflow.destination,)


@dataclass(frozen=True, slots=True)
class BatchItemResult:
    """The final state of one named batch job."""

    name: str
    status: BatchStatus
    elapsed: float = 0.0
    outputs: tuple[str, ...] = ()
    error: str | None = None
    error_type: str | None = None
    actual_bytes: int | None = None
    target_bytes: int | None = None
    hdr_policy: str | None = None
    published: bool | None = None
    depends_on: tuple[str, ...] = ()
    blocked_by: tuple[str, ...] = ()
    loudness: LoudnessMeasurement | None = None
    failed_stage: LoudnessStage | None = None


@dataclass(frozen=True, slots=True)
class BatchResult:
    """Ordered results for one batch execution."""

    items: tuple[BatchItemResult, ...]
    elapsed: float

    @property
    def completed(self) -> int:
        return self._count("completed")

    @property
    def failed(self) -> int:
        return self._count("failed")

    @property
    def cancelled(self) -> int:
        return self._count("cancelled")

    @property
    def skipped(self) -> int:
        return self._count("skipped")

    @property
    def ok(self) -> bool:
        return bool(self.items) and self.completed == len(self.items)

    def _count(self, status: BatchStatus) -> int:
        return sum(item.status == status for item in self.items)


class CancellationToken:
    """A thread-safe cancellation signal shared by related jobs."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        """Request cancellation for the current and remaining jobs."""

        self._event.set()

    def is_cancelled(self) -> bool:
        """Return true after cancellation has been requested."""

        return self._event.is_set()


class BatchWorkspace:
    """A temporary directory removed when its context exits."""

    def __init__(self, parent: Pathish | None = None) -> None:
        directory = None if parent is None else str(Path(parent).resolve())
        self._temporary = tempfile.TemporaryDirectory(
            prefix="flowmpeg-batch-",
            dir=directory,
        )
        self._root = Path(self._temporary.name).resolve()
        self._closed = False

    @property
    def root(self) -> Path:
        """Return the live workspace root."""

        self._require_open()
        return self._root

    def path(self, relative: Pathish) -> Path:
        """Return a safe path contained by this workspace."""

        self._require_open()
        value = PurePath(os.fspath(relative))
        windows_value = PureWindowsPath(os.fspath(relative))
        if (
            value.anchor
            or windows_value.anchor
            or not value.parts
            or ".." in value.parts
            or ".." in windows_value.parts
        ):
            raise ValueError("Workspace paths must stay under the workspace root")
        target = self._root.joinpath(*value.parts)
        try:
            contained = target.resolve().is_relative_to(self._root)
        except (OSError, RuntimeError) as error:
            raise ValueError(
                "Workspace paths must stay under the workspace root"
            ) from error
        if not contained:
            raise ValueError("Workspace paths must stay under the workspace root")
        return target

    def allocate(self, relative: Pathish) -> Path:
        """Return a contained path after creating its parent directory."""

        target = self.path(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def cleanup(self) -> None:
        """Remove this workspace and every temporary file under it."""

        if self._closed:
            return
        self._temporary.cleanup()
        self._closed = True

    def __enter__(self) -> BatchWorkspace:
        self._require_open()
        return self

    def __exit__(
        self,
        error_type: type[BaseException] | None,
        error: BaseException | None,
        traceback: object,
    ) -> None:
        del error_type, traceback
        try:
            self.cleanup()
        except OSError:
            if error is None:
                raise
            with suppress(Warning):
                warnings.warn(
                    "Could not remove batch workspace; the original error is preserved",
                    RuntimeWarning,
                    stacklevel=2,
                )

    def _require_open(self) -> None:
        if self._closed:
            raise RuntimeError("Batch workspace is closed")


def run_batch(
    jobs: Iterable[BatchEntry],
    *,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    probe_timeout: float | None = 10.0,
    token: CancellationToken | None = None,
    continue_on_error: bool = False,
    on_progress: Callable[[BatchEntry, Progress], None] | None = None,
    on_item: Callable[[BatchItemResult], None] | None = None,
    progress_interval: float = 0.5,
    stderr_limit: int = 128_000,
    termination_grace: float = 2.0,
) -> BatchResult:
    """Run plans in order and return one result for every job."""

    values = tuple(jobs)
    _validate_jobs(values)
    cancellation = token if token is not None else CancellationToken()
    if not isinstance(cancellation, CancellationToken):
        raise TypeError("Batch token must be a CancellationToken")
    if not isinstance(continue_on_error, bool):
        raise TypeError("Continue-on-error must be Boolean")
    if on_progress is not None and not callable(on_progress):
        raise TypeError("Batch progress callback must be callable")
    if on_item is not None and not callable(on_item):
        raise TypeError("Batch item callback must be callable")
    if any(isinstance(job, WorkflowJob) for job in values) and (
        progress_interval != 0.5 or stderr_limit != 128_000 or termination_grace != 2.0
    ):
        raise ValueError(
            "Workflow jobs use the default progress interval, stderr limit, and termination grace"
        )

    started = time.monotonic()
    items: list[BatchItemResult] = []
    completed: set[str] = set()
    for index, job in enumerate(values):
        if cancellation.is_cancelled():
            items.extend(_remaining(values[index:], "cancelled", on_item))
            break

        blocked = tuple(name for name in job.depends_on if name not in completed)
        if blocked:
            item = _blocked_item(job, blocked)
            items.append(item)
            _notify(on_item, item)
            continue

        def report(progress: Progress, current: BatchEntry = job) -> None:
            if on_progress is not None:
                on_progress(current, progress)

        job_started = time.monotonic()
        loudness_measurement: LoudnessMeasurement | None = None
        loudness_stage: LoudnessStage | None = None

        def stage_report(
            stage: LoudnessStage, measurement: LoudnessMeasurement | None
        ) -> None:
            nonlocal loudness_measurement, loudness_stage
            loudness_stage, loudness_measurement = stage, measurement

        try:
            actual_bytes = None
            target_bytes = None
            hdr_policy = None
            if isinstance(job, BatchJob):
                result = job.plan.run(
                    ffmpeg=ffmpeg,
                    ffprobe=ffprobe,
                    probe_timeout=probe_timeout,
                    cwd=job.cwd,
                    cancelled=cancellation.is_cancelled,
                    on_progress=report if on_progress is not None else None,
                    expected_duration=job.expected_duration,
                    timeout=job.timeout,
                    progress_interval=progress_interval,
                    stderr_limit=stderr_limit,
                    termination_grace=termination_grace,
                )
            elif isinstance(job.workflow, LoudnessWorkflow):
                normalized = job.workflow.run(
                    ffmpeg=ffmpeg,
                    measurement_timeout=job.measurement_timeout,
                    timeout=job.timeout,
                    cancelled=cancellation.is_cancelled,
                    on_progress=report if on_progress is not None else None,
                    expected_duration=job.expected_duration,
                    on_stage=stage_report,
                )
                result = normalized.encoding
                actual_bytes = normalized.actual_bytes
                loudness_measurement = normalized.measurement
            else:
                measured = job.workflow.run(
                    ffmpeg=ffmpeg,
                    ffprobe=ffprobe,
                    probe_timeout=probe_timeout,
                    cancelled=cancellation.is_cancelled,
                    on_progress=report if on_progress is not None else None,
                    expected_duration=job.expected_duration,
                    timeout=job.timeout,
                )
                result = measured.encoding
                actual_bytes = measured.actual_bytes
                if isinstance(job.workflow, TargetSizeWorkflow):
                    target_bytes = job.workflow.target_bytes
                else:
                    hdr_policy = job.workflow.policy
        except JobCancelledError as error:
            item = BatchItemResult(
                job.name,
                "cancelled",
                time.monotonic() - job_started,
                error=redact_text(str(error)),
                error_type=type(error).__name__,
                published=False if isinstance(job, WorkflowJob) else None,
                depends_on=job.depends_on,
                loudness=loudness_measurement,
                failed_stage=loudness_stage,
            )
            items.append(item)
            _notify(on_item, item)
            items.extend(_remaining(values[index + 1 :], "cancelled", on_item))
            break
        except FlowmpegError as error:
            item = BatchItemResult(
                job.name,
                "failed",
                time.monotonic() - job_started,
                error=redact_text(str(error)),
                error_type=type(error).__name__,
                actual_bytes=error.actual_bytes
                if isinstance(error, TargetSizeError)
                else None,
                target_bytes=error.requested_bytes
                if isinstance(error, TargetSizeError)
                else None,
                published=False
                if isinstance(job, WorkflowJob)
                and (
                    isinstance(error, TargetSizeError)
                    or loudness_stage in {"preflight", "measurement", "encoding"}
                )
                else None,
                depends_on=job.depends_on,
                loudness=loudness_measurement,
                failed_stage=loudness_stage,
            )
            items.append(item)
            _notify(on_item, item)
            if not continue_on_error:
                items.extend(
                    _remaining(values[index + 1 :], "skipped", on_item, completed)
                )
                break
        else:
            item = BatchItemResult(
                job.name,
                "completed",
                time.monotonic() - job_started
                if isinstance(job, WorkflowJob)
                else result.elapsed,
                result.outputs,
                actual_bytes=actual_bytes,
                target_bytes=target_bytes,
                hdr_policy=hdr_policy,
                published=True if isinstance(job, WorkflowJob) else None,
                depends_on=job.depends_on,
                loudness=loudness_measurement,
            )
            completed.add(job.name)
            items.append(item)
            _notify(on_item, item)

    return BatchResult(tuple(items), time.monotonic() - started)


def _remaining(
    jobs: Iterable[BatchEntry],
    status: Literal["cancelled", "skipped"],
    callback: Callable[[BatchItemResult], None] | None = None,
    completed: set[str] | None = None,
) -> list[BatchItemResult]:
    items: list[BatchItemResult] = []
    completed_names = completed if completed is not None else set()
    for job in jobs:
        blocked = tuple(name for name in job.depends_on if name not in completed_names)
        items.append(
            _blocked_item(job, blocked)
            if status == "skipped" and blocked
            else BatchItemResult(
                job.name,
                status,
                published=False if isinstance(job, WorkflowJob) else None,
                depends_on=job.depends_on,
            )
        )
    for item in items:
        _notify(callback, item)
    return items


def _blocked_item(job: BatchEntry, blocked: tuple[str, ...]) -> BatchItemResult:
    return BatchItemResult(
        job.name,
        "skipped",
        error="Prerequisite jobs did not complete: "
        + ", ".join(redact_text(name) for name in blocked),
        error_type="DependencyFailed",
        published=False if isinstance(job, WorkflowJob) else None,
        depends_on=job.depends_on,
        blocked_by=blocked,
    )


def _notify(
    callback: Callable[[BatchItemResult], None] | None,
    item: BatchItemResult,
) -> None:
    if callback is not None:
        callback(item)


def _validate_jobs(jobs: tuple[BatchEntry, ...]) -> None:
    if not jobs:
        raise ValueError("Batches require at least one job")
    if not all(isinstance(job, BatchJob | WorkflowJob) for job in jobs):
        raise TypeError("Batches require BatchJob or WorkflowJob values")
    names = [job.name for job in jobs]
    all_names = set(names)
    if len(all_names) != len(names):
        raise ValueError("Batch job names must be unique")
    earlier: set[str] = set()
    for job in jobs:
        for dependency in job.depends_on:
            if dependency not in all_names:
                raise ValueError("Unknown batch dependency: " + dependency)
            if dependency not in earlier:
                raise ValueError("Batch dependencies must refer to earlier jobs")
        earlier.add(job.name)


def _validate_dependencies(name: str, dependencies: tuple[str, ...]) -> None:
    if not isinstance(dependencies, tuple) or any(
        not isinstance(value, str) or not value.strip() for value in dependencies
    ):
        raise ValueError("Batch dependencies must be a tuple of nonempty job names")
    if len(set(dependencies)) != len(dependencies):
        raise ValueError("Batch dependencies cannot repeat job names")
    if name in dependencies:
        raise ValueError("A batch job cannot depend on itself")


def _optional_positive(name: str, value: float | None) -> None:
    if value is None:
        return
    valid = False
    if not isinstance(value, bool) and isinstance(value, int | float) and value > 0:
        with suppress(OverflowError):
            valid = math.isfinite(value)
    if not valid:
        raise ValueError(f"{name} must be positive and finite")


__all__ = [
    "BatchItemResult",
    "BatchJob",
    "WorkflowJob",
    "BatchEntry",
    "job_outputs",
    "BatchResult",
    "BatchStatus",
    "BatchWorkspace",
    "CancellationToken",
    "run_batch",
]
