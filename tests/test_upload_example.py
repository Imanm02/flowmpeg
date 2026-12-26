from __future__ import annotations

import json
import runpy
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

import pytest

import flowmpeg
from flowmpeg.batch import job_outputs
from flowmpeg.compression import CompressionResult, SizeBudget
from flowmpeg.runner import RunResult

_ROOT = Path(__file__).parents[1]


def _main() -> Callable[[Sequence[str] | None], int]:
    namespace = runpy.run_path(str(_ROOT / "examples" / "upload_copy.py"))
    return cast(Callable[[Sequence[str] | None], int], namespace["main"])


def test_upload_example_dry_run_reads_no_media(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source, target = tmp_path / "missing.mov", tmp_path / "upload.mp4"
    assert (
        _main()([str(source), "-o", str(target), "--target-mb", "24", "--dry-run"]) == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "planned"
    assert report["target_bytes"] == 24_000_000
    assert report["published"] is False
    assert "actual_bytes" not in report and "source_bytes" not in report
    assert not source.exists() and not target.exists()


def test_upload_example_reports_measured_changes_and_options(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, target = tmp_path / "input.mov", tmp_path / "upload.mp4"
    source.write_bytes(b"x" * 1_000)
    options: dict[str, object] = {}

    class Workflow:
        target_bytes = 250_000

        def run(self, *, timeout: float | None) -> CompressionResult:
            assert timeout == 12
            target.write_bytes(b"x" * 600)
            budget = SizeBudget(250_000, 2.0, 65_536, 400_000, 0)
            return CompressionResult(
                RunResult(0, 0.5, "", None, (str(target),)), 600, budget
            )

    def build(*args: object, **kwargs: object) -> Workflow:
        assert args == (source, target)
        options.update(kwargs)
        return Workflow()

    monkeypatch.setattr(flowmpeg, "shrink_to_size", build)
    assert (
        _main()(
            [
                str(source),
                "-o",
                str(target),
                "--target-mb",
                "0.25",
                "--no-audio",
                "--overwrite",
                "--timeout",
                "12",
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert options == {
        "target_bytes": 250_000,
        "include_audio": False,
        "overwrite": True,
    }
    assert report["source_bytes"] == 1_000 and report["actual_bytes"] == 600
    assert report["size_change_bytes"] == -400
    assert report["size_change_percent"] == -40
    assert report["within_limit"] is True
    assert report["budget"]["audio_bits_per_second"] == 0
    assert report["budget"]["video_duration_seconds"] == 2
    assert report["budget"]["audio_duration_seconds"] is None
    assert "visual quality" in report["quality_note"]
    assert source.read_bytes() == b"x" * 1_000


def test_upload_example_reports_a_rejected_candidate_without_replacing_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, target = tmp_path / "input.mov", tmp_path / "upload.mp4"
    source.write_bytes(b"source")
    target.write_bytes(b"keep this file")

    class Workflow:
        def run(self, *, timeout: float | None) -> CompressionResult:
            del timeout
            raise flowmpeg.TargetSizeError(250_000, 260_000)

    monkeypatch.setattr(flowmpeg, "shrink_to_size", lambda *a, **k: Workflow())
    assert (
        _main()([str(source), "-o", str(target), "--target-mb", "0.25", "--overwrite"])
        == 1
    )
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "rejected" and report["published"] is False
    assert report["error_type"] == "TargetSizeError"
    assert report["actual_bytes"] == 260_000
    assert target.read_bytes() == b"keep this file"


def test_upload_example_rejects_input_replacement_as_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "input.mp4"
    source.write_bytes(b"original")
    assert _main()([str(source), "-o", str(source), "--target-mb", "1"]) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "failed" and report["error_type"] == "GraphError"
    assert source.read_bytes() == b"original"


@pytest.mark.parametrize("value", ["0", "-1", "NaN", "Infinity", "1e1000", "0.0000001"])
def test_upload_example_rejects_invalid_mb_limits(value: str) -> None:
    with pytest.raises(SystemExit) as error:
        _main()(["missing.mov", "-o", "out.mp4", "--target-mb", value])
    assert error.value.code == 2


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0.1000009", 100_000),
        ("0.999999999999999999999999999999999999", 999_999),
    ],
)
def test_upload_example_rounds_fractional_bytes_down(
    capsys: pytest.CaptureFixture[str], value: str, expected: int
) -> None:
    assert (
        _main()(["missing.mov", "-o", "out.mp4", "--target-mb", value, "--dry-run"])
        == 0
    )
    assert json.loads(capsys.readouterr().out)["target_bytes"] == expected


@pytest.mark.parametrize("value", ["0", "-1", "NaN", "Infinity"])
def test_upload_example_validates_timeouts_even_for_dry_runs(
    value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        _main()(
            [
                "missing.mov",
                "-o",
                "out.mp4",
                "--target-mb",
                "1",
                "--timeout",
                value,
                "--dry-run",
            ]
        )
        == 2
    )
    report = json.loads(capsys.readouterr().out)
    assert report["error_type"] == "GraphError" and report["status"] == "failed"


def test_delivery_playbook_manifest_builds_from_its_documented_json(
    tmp_path: Path,
) -> None:
    text = (_ROOT / "docs" / "delivery-playbooks.md").read_text(encoding="utf-8")
    manifest = text.split("```json\n", 1)[1].split("```", 1)[0]
    path = tmp_path / "delivery-jobs.json"
    path.write_text(manifest, encoding="utf-8")
    jobs = flowmpeg.load_batch_manifest(path)
    assert [job.name for job in jobs] == ["Chat copy", "Review audio"]
    assert [Path(job_outputs(job)[0]).name for job in jobs] == [
        "meeting-chat.mp4",
        "meeting-review.mp3",
    ]


@pytest.mark.integration
def test_upload_example_encodes_a_bounded_synthetic_delivery(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source, target = tmp_path / "demo.mov", tmp_path / "demo-upload.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x240:rate=15:duration=1",
            "-c:v",
            "mpeg4",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=15,
    )
    before = source.read_bytes()
    result = subprocess.run(
        [
            sys.executable,
            str(_ROOT / "examples" / "upload_copy.py"),
            str(source),
            "-o",
            str(target),
            "--target-mb",
            "0.3",
            "--no-audio",
            "--timeout",
            "20",
        ],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    report = json.loads(result.stdout)
    assert report["status"] == "completed" and report["published"] is True
    assert report["actual_bytes"] == target.stat().st_size <= 300_000
    assert report["within_limit"] is True
    info = flowmpeg.probe(target, ffprobe=ffprobe, timeout=10)
    assert info.video_streams[0].codec_name == "h264"
    assert not info.audio_streams
    assert source.read_bytes() == before
    assert not list(tmp_path.glob(".flowmpeg-size-*"))
