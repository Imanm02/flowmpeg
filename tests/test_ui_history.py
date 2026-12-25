from __future__ import annotations

import json
from pathlib import Path

import pytest

from flowmpeg.cli import main
from flowmpeg.ui.config import UiLaunchOptions
from flowmpeg.ui.history import MAX_HISTORY_BYTES, JobHistory
from flowmpeg.ui.jobs import JobManager, JobStatus, UiJob
from flowmpeg.ui.launcher import prepare_ui


def _record(identifier: str = "job-1", status: str = "running") -> dict[str, object]:
    return {
        "id": identifier,
        "display": "flowmpeg errors",
        "status": status,
        "created_at": 1.0,
        "started_at": None,
        "finished_at": None,
        "returncode": None,
        "output": "",
    }


def test_history_survives_restart_without_rerunning(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    manager = JobManager(history_file=path, runner=lambda job: 0)
    queued = manager.start(("errors",), "flowmpeg errors")
    manager.wait(queued.id, timeout=2)
    manager.close()
    restored = JobManager(
        history_file=path, runner=lambda job: pytest.fail("Saved jobs must never run")
    )
    try:
        assert restored.get(queued.id).status is JobStatus.SUCCEEDED  # type: ignore[union-attr]
        assert restored.clear_finished() == 1
    finally:
        restored.close()
    history = JobHistory(path)
    try:
        assert history.load() == []
    finally:
        history.close()


@pytest.mark.parametrize("status", ["queued", "running"])
def test_unfinished_history_is_interrupted_and_not_executable(
    tmp_path: Path, status: str
) -> None:
    path = tmp_path / "history.json"
    history = JobHistory(path)
    history.save([_record(status=status)])
    history.close()
    manager = JobManager(
        history_file=path, runner=lambda job: pytest.fail("History cannot execute")
    )
    try:
        job = manager.get("job-1")
        assert job is not None and job.status is JobStatus.INTERRUPTED
        assert job.finished_at is not None and job.returncode is None
        assert manager.cancel(job.id) is False
        assert manager.clear_finished() == 1
    finally:
        manager.close()


def test_history_is_bounded_redacted_and_has_no_arguments(tmp_path: Path) -> None:
    history = JobHistory(tmp_path / "history.json")
    try:
        records = [
            {
                **_record(f"job-{index}", "succeeded"),
                "created_at": index,
                "output": "https://example.com/in.mp4?token=private-value\n"
                + "x" * 20_000,
            }
            for index in range(120)
        ]
        history.save(records)
        loaded = history.load()
        assert len(loaded) == 100
        assert loaded[0]["id"] == "job-20"
        assert all(len(str(record["output"]).encode()) <= 16_000 for record in loaded)
        assert history.path.stat().st_size <= MAX_HISTORY_BYTES
        text = history.path.read_text(encoding="utf-8")
        assert "private-value" not in text and "arguments" not in text
    finally:
        history.close()


def test_history_lock_has_only_one_writer(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    first = JobHistory(path)
    try:
        with pytest.raises(ValueError, match="Another UI"):
            JobHistory(path)
    finally:
        first.close()
    second = JobHistory(path)
    second.close()


@pytest.mark.parametrize(
    "text",
    [
        "invalid",
        '{"application":"other"}',
        '{"application":"flowmpeg-ui-history","schema_version":true,"jobs":[]}',
    ],
)
def test_invalid_history_is_preserved_and_ui_uses_memory(
    tmp_path: Path, text: str
) -> None:
    path = tmp_path / "history.json"
    path.write_text(text, encoding="utf-8")
    with pytest.warns(RuntimeWarning, match="history is unavailable"):
        manager = JobManager(history_file=path, runner=lambda job: 0)
    try:
        job = manager.start(("errors",), "flowmpeg errors")
        assert manager.wait(job.id, timeout=2).status is JobStatus.SUCCEEDED
        assert manager.history_error is not None
    finally:
        manager.close()
    assert path.read_text(encoding="utf-8") == text


def test_saved_output_redacts_before_truncating(tmp_path: Path) -> None:
    path = tmp_path / "history.json"

    def run(job: UiJob) -> int:
        job.output = "https://example.com/a?token=" + "x" * 40_000 + "hidden-tail"
        return 0

    manager = JobManager(history_file=path, runner=run)
    try:
        queued = manager.start(("errors",), "flowmpeg errors")
        manager.wait(queued.id, timeout=2)
    finally:
        manager.close()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "hidden-tail" not in data["jobs"][0]["output"]
    assert "<redacted>" in data["jobs"][0]["output"]


def test_terminal_can_disable_history_without_reading_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    options: list[UiLaunchOptions] = []
    monkeypatch.setattr(
        "flowmpeg.ui.launcher.serve_ui", lambda value, output: options.append(value)
    )
    assert main(["ui", "--no-history", "--no-browser"]) == 0
    assert options[0].history_file is None
    assert main(["ui", "--no-history", "--history-file", "other.json"]) == 2


def test_terminal_accepts_an_explicit_history_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    options: list[UiLaunchOptions] = []
    monkeypatch.setattr(
        "flowmpeg.ui.launcher.serve_ui", lambda value, output: options.append(value)
    )
    assert main(["ui", "--history-file", "other.json", "--no-browser"]) == 0
    assert options[0].history_file == "other.json"


def test_history_write_failure_does_not_fail_the_media_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "history.json"
    manager = JobManager(history_file=path, runner=lambda job: 0)
    original = path.read_bytes()

    def deny(*args: object) -> None:
        raise PermissionError("storage unavailable")

    monkeypatch.setattr("flowmpeg.ui.history.os.replace", deny)
    try:
        with pytest.warns(RuntimeWarning, match="history is unavailable"):
            queued = manager.start(("errors",), "flowmpeg errors")
        assert manager.wait(queued.id, timeout=2).status is JobStatus.SUCCEEDED
        assert path.read_bytes() == original
        assert not list(tmp_path.glob(".history-*"))
    finally:
        manager.close()


def test_failed_server_start_releases_history_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "history.json"

    def fail(*args: object) -> None:
        raise OSError("port unavailable")

    monkeypatch.setattr("flowmpeg.ui.launcher.create_server", fail)
    with pytest.raises(OSError, match="port unavailable"):
        prepare_ui(UiLaunchOptions(history_file=str(path)))
    history = JobHistory(path)
    history.close()
