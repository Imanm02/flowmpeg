from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.history import JobHistory
from flowmpeg.ui.jobs import (
    MAX_JOB_OUTPUT,
    JobManager,
    JobQueueFullError,
    JobStatus,
    UiJob,
    UiJobSnapshot,
)
from flowmpeg.ui.schema import UiCommand, UiSchema
from flowmpeg.ui.session import UiSession


@pytest.mark.parametrize(
    "options",
    [
        {"max_parallel": True},
        {"max_parallel": 1.5},
        {"max_pending": 0},
        {"max_pending": True},
        {"max_pending": 1.5},
        {"max_pending": 21},
        {"max_retained": True},
        {"max_retained": 20.5},
        {"max_retained": 101},
        {"max_pending": 3, "max_retained": 2},
    ],
)
def test_ui_job_limits_reject_invalid_configuration(options: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="must be between"):
        JobManager(**options)


def test_ui_job_queue_refuses_excess_work_then_accepts_after_completion() -> None:
    release = threading.Event()
    started = threading.Event()

    def run(job: UiJob) -> int:
        del job
        started.set()
        assert release.wait(timeout=5)
        return 0

    manager = JobManager(runner=run, max_pending=2)
    try:
        first = manager.start(("errors",), "first")
        assert started.wait(timeout=2)
        second = manager.start(("errors",), "second")
        with pytest.raises(JobQueueFullError, match="queue is full"):
            manager.start(("errors",), "not accepted")
        assert len(manager.list()) == 2

        release.set()
        manager.wait(first.id, timeout=2)
        manager.wait(second.id, timeout=2)
        third = manager.start(("errors",), "third")
        assert manager.wait(third.id, timeout=2).status is JobStatus.SUCCEEDED
    finally:
        release.set()
        manager.close()


def test_cancel_and_clear_cannot_bypass_the_executor_queue_bound() -> None:
    release = threading.Event()
    started = threading.Event()
    executed: list[str] = []

    def run(job: UiJob) -> int:
        executed.append(job.display)
        started.set()
        assert release.wait(timeout=5)
        return 0

    manager = JobManager(runner=run, max_pending=3)
    try:
        first = manager.start(("errors",), "running")
        assert started.wait(timeout=2)
        for name in ("cancelled one", "cancelled two"):
            queued = manager.start(("errors",), name)
            assert manager.cancel(queued.id)
            assert manager.clear_finished() == 1
        with pytest.raises(JobQueueFullError):
            manager.start(("errors",), "not accepted")
        assert len(manager.list()) == 1
        release.set()
        manager.wait(first.id, timeout=2)
    finally:
        release.set()
        manager.close()

    assert executed == ["running"]


def test_ui_job_submission_limit_is_atomic_across_request_threads() -> None:
    release = threading.Event()

    def run(job: UiJob) -> int:
        del job
        assert release.wait(timeout=5)
        return 0

    manager = JobManager(runner=run, max_pending=3)

    def submit(index: int) -> bool:
        try:
            manager.start(("errors",), str(index))
        except JobQueueFullError:
            return False
        return True

    try:
        with ThreadPoolExecutor(max_workers=8) as callers:
            accepted = tuple(callers.map(submit, range(30)))
        assert sum(accepted) == 3
        assert len(manager.list()) == 3
    finally:
        release.set()
        manager.close()


def test_ui_retention_evicts_old_records_and_bounds_future_references() -> None:
    manager = JobManager(runner=lambda job: 0, max_pending=1, max_retained=3)
    identifiers: list[str] = []
    try:
        for index in range(15):
            queued = manager.start(("errors",), str(index))
            identifiers.append(queued.id)
            manager.wait(queued.id, timeout=2)
            assert len(manager.list()) <= 3
            assert len(manager._futures) <= 3
        assert [job.id for job in manager.list()] == list(reversed(identifiers[-3:]))
        assert manager.get(identifiers[0]) is None
        with pytest.raises(KeyError):
            manager.wait(identifiers[0], timeout=2)
    finally:
        manager.close()


def test_ui_retention_never_evicts_a_running_job_to_keep_finished_ones() -> None:
    release = threading.Event()
    started = threading.Event()

    def run(job: UiJob) -> int:
        if job.display == "running":
            started.set()
            assert release.wait(timeout=5)
        return 0

    manager = JobManager(runner=run, max_parallel=2, max_pending=2, max_retained=3)
    try:
        first = manager.start(("errors",), "running")
        assert started.wait(timeout=2)
        for index in range(8):
            queued = manager.start(("errors",), str(index))
            manager.wait(queued.id, timeout=2)
        snapshot = manager.get(first.id)
        assert snapshot is not None and snapshot.status is JobStatus.RUNNING
        assert len(manager.list()) == 3
    finally:
        release.set()
        manager.close()


def test_ui_loaded_history_uses_the_session_retention_bound(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    history = JobHistory(path)
    try:
        history.save(
            [
                asdict(
                    UiJob(
                        str(index),
                        (),
                        str(index),
                        status=JobStatus.SUCCEEDED,
                        created_at=float(index),
                        finished_at=float(index + 1),
                        returncode=0,
                    ).snapshot()
                )
                for index in range(5)
            ]
        )
    finally:
        history.close()
    manager = JobManager(history_file=path, max_pending=1, max_retained=2)
    try:
        assert [job.id for job in manager.list()] == ["4", "3"]
        assert manager.get("0") is None
    finally:
        manager.close()
    assert len(json.loads(path.read_text(encoding="utf-8"))["jobs"]) == 2


def test_ui_failure_output_is_bounded_and_finished_arguments_are_discarded() -> None:
    seen: list[UiJob] = []

    def run(job: UiJob) -> int:
        seen.append(job)
        raise RuntimeError("x" * (MAX_JOB_OUTPUT + 1))

    manager = JobManager(runner=run)
    try:
        queued = manager.start(("errors",), "failure")
        result = manager.wait(queued.id, timeout=2)
        assert result.status is JobStatus.FAILED
        assert len(result.output) == MAX_JOB_OUTPUT
        assert seen[0].arguments == ()
    finally:
        manager.close()


def test_ui_reports_a_full_queue_without_accepting_another_job() -> None:
    release = threading.Event()

    def run(job: UiJob) -> int:
        del job
        assert release.wait(timeout=5)
        return 0

    application = UiApplication(
        UiSchema(1, ("help",), (UiCommand("errors", "help", "List errors"),)),
        UiSession("test-token"),
        jobs=JobManager(runner=run, max_pending=1),
    )
    try:
        application.jobs.start(("errors",), "first")
        response = application.handle(
            "POST",
            "/api/jobs",
            headers={"X-Flowmpeg-Token": "test-token"},
            body=b'{"command":"errors","values":{}}',
        )
        assert response.status == 429
        assert json.loads(response.body)["error"] == "queue-full"
        assert dict(response.headers)["X-Content-Type-Options"] == "nosniff"
        assert len(application.jobs.list()) == 1
    finally:
        release.set()
        application.close()


def test_ui_cancel_response_survives_concurrent_record_removal() -> None:
    release = threading.Event()
    started = threading.Event()

    def run(job: UiJob) -> int:
        del job
        started.set()
        assert release.wait(timeout=5)
        return 0

    class ClearingManager(JobManager):
        def cancel_snapshot(self, job_id: str) -> UiJobSnapshot | None:
            snapshot = super().cancel_snapshot(job_id)
            self.clear_finished()
            return snapshot

    manager = ClearingManager(runner=run)
    application = UiApplication(
        UiSchema(1, (), ()), UiSession("test-token"), jobs=manager
    )
    try:
        manager.start(("errors",), "first")
        assert started.wait(timeout=2)
        queued = manager.start(("errors",), "queued")
        response = application.handle(
            "POST",
            f"/api/jobs/{queued.id}/cancel",
            headers={"X-Flowmpeg-Token": "test-token"},
        )
        assert response.status == 202
        assert json.loads(response.body)["status"] == "cancelled"
        assert manager.get(queued.id) is None
    finally:
        release.set()
        manager.close()
