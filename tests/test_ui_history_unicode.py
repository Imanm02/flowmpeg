from __future__ import annotations

import json
from pathlib import Path

import pytest

from flowmpeg.ui.history import MAX_HISTORY_BYTES, JobHistory, _text
from flowmpeg.ui.jobs import JobManager, JobStatus, UiJob


def _record(identifier: str = "job-1", text: str = "") -> dict[str, object]:
    return {
        "id": identifier,
        "display": text,
        "status": "succeeded",
        "created_at": 1.0,
        "started_at": 1.0,
        "finished_at": 2.0,
        "returncode": 0,
        "output": text,
    }


@pytest.mark.parametrize(
    "value",
    [
        "caf\u00e9.mov",
        "\u0648\u06cc\u062f\u06cc\u0648.mov",
        "symbol-\U0001d11e.mov",
        "camera-\udcff.mov",
        "\ud800-fragment",
        "\udc00-fragment",
        "\udc80\udcff\udcfe.mov",
    ],
)
def test_history_roundtrips_unicode_and_lone_surrogates(
    tmp_path: Path, value: str
) -> None:
    path = tmp_path / "history.json"
    history = JobHistory(path)
    try:
        history.save([_record(text=value)])
        raw = path.read_bytes()
        decoded = raw.decode("utf-8", errors="strict")
        assert decoded.isascii()
        assert json.loads(decoded)["jobs"][0]["display"] == value
        assert history.load() == [_record(text=value)]
    finally:
        history.close()


@pytest.mark.parametrize(
    "value",
    [
        "ascii",
        "a\u00e9b",
        "a\u0648\u06ccb",
        "a\U0001d11eb",
        "a\udcffb",
        "a\ud800b",
        "\udc80\udcff\udcfe",
    ],
)
@pytest.mark.parametrize("limit", [0, 1, 2, 3, 4, 5, 7, 9, 12])
def test_history_text_bounds_preserve_complete_code_points(
    value: str, limit: int
) -> None:
    expected: list[str] = []
    used = 0
    for character in reversed(value):
        size = len(character.encode("utf-8", errors="surrogatepass"))
        if used + size > limit:
            break
        expected.append(character)
        used += size
    actual = _text(value, limit)
    assert actual == "".join(reversed(expected))
    assert value.endswith(actual)
    assert len(actual.encode("utf-8", errors="surrogatepass")) <= limit


@pytest.mark.parametrize("limit", [4_000, 16_000])
def test_history_text_exact_field_bounds_keep_native_name_bytes(limit: int) -> None:
    name_bytes = b"camera-\xff\x80.mov"
    name = name_bytes.decode("utf-8", errors="surrogateescape")
    size = len(name.encode("utf-8", errors="surrogatepass"))
    exact = "x" * (limit - size) + name
    assert _text(exact, limit) == exact
    assert _text("x" + exact, limit) == exact
    assert _text("\u00e9" + exact, limit) == exact
    assert _text(exact, limit).endswith(name)
    assert name.encode("utf-8", errors="surrogateescape") == name_bytes


def test_history_redacts_before_truncating_surrogate_text(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    name = "camera-\udcff.mov"
    url = "https://example.com/clip?token=" + "x" * 40_000 + "example-tail"
    history = JobHistory(path)
    try:
        history.save([_record(text=name + "\n" + url)])
        loaded = history.load()[0]
        for field in ("display", "output"):
            assert loaded[field] == name + "\nhttps://example.com/clip?token=<redacted>"
        raw = path.read_bytes()
        assert b"example-tail" not in raw and b"<redacted>" in raw
    finally:
        history.close()


@pytest.mark.parametrize("escaped", [False, True])
def test_history_loads_previous_schema_with_literal_or_escaped_unicode(
    tmp_path: Path, escaped: bool
) -> None:
    path = tmp_path / "history.json"
    value = "caf\u00e9 \u0648\u06cc\u062f\u06cc\u0648 \U0001d11e"
    record = _record(text=value)
    path.write_text(
        json.dumps(
            {
                "application": "flowmpeg-ui-history",
                "schema_version": 1,
                "jobs": [record],
            },
            ensure_ascii=escaped,
        ),
        encoding="utf-8",
    )
    original = path.read_bytes()
    history = JobHistory(path)
    try:
        assert history.load() == [record]
        assert path.read_bytes() == original
        history.save(history.load())
        assert history.load() == [record]
    finally:
        history.close()


def test_history_serialized_byte_cap_keeps_the_newest_whole_records(
    tmp_path: Path,
) -> None:
    path = tmp_path / "history.json"
    records = [
        {
            **_record(f"job-{index}", "\u00e9" * 10_000),
            "created_at": index,
        }
        for index in range(120)
    ]
    history = JobHistory(path)
    try:
        history.save(records)
        assert path.stat().st_size <= MAX_HISTORY_BYTES
        loaded = history.load()
        assert 0 < len(loaded) < 100
        assert [item["id"] for item in loaded] == [
            f"job-{index}" for index in range(120 - len(loaded), 120)
        ]
        for item in loaded:
            assert item["display"] == "\u00e9" * 2_000
            assert item["output"] == "\u00e9" * 8_000
        history.save(loaded)
        assert history.load() == loaded
    finally:
        history.close()


def test_job_manager_persists_native_name_bytes_without_execution_on_reload(
    tmp_path: Path,
) -> None:
    path = tmp_path / "history.json"
    name_bytes = b"camera-\xff\x80.mov"
    name = name_bytes.decode("utf-8", errors="surrogateescape")
    display = "flowmpeg probe " + name

    def run(job: UiJob) -> int:
        job.output = "Inspected " + name
        return 0

    manager = JobManager(history_file=path, runner=run)
    try:
        queued = manager.start(("probe", name), display)
        assert manager.wait(queued.id, timeout=2).status is JobStatus.SUCCEEDED
        assert manager.history_error is None
    finally:
        manager.close()
    restored = JobManager(
        history_file=path, runner=lambda job: pytest.fail("History must not execute")
    )
    try:
        assert restored.history_error is None
        job = restored.get(queued.id)
        assert job is not None and job.status is JobStatus.SUCCEEDED
        assert job.display == display and job.output == "Inspected " + name
        assert (
            job.display.removeprefix("flowmpeg probe ").encode(
                "utf-8", errors="surrogateescape"
            )
            == name_bytes
        )
        assert len(restored.list()) == 1
    finally:
        restored.close()
