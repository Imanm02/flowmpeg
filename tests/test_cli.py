from __future__ import annotations

import json
import platform
import shlex
import shutil
import subprocess
import sys
from datetime import timedelta
from importlib.metadata import entry_points
from io import StringIO
from pathlib import Path
from typing import TextIO

import pytest

from flowmpeg import __version__, cli, diagnostics
from flowmpeg.artifacts import ArtifactSet, FrameSet, FrameWorkflow, SegmentWorkflow
from flowmpeg.batch import BatchItemResult, BatchResult
from flowmpeg.black import BlackInterval, BlackReport
from flowmpeg.catalog import COMMAND_CATALOG
from flowmpeg.comparison import MediaComparison, MediaSummary
from flowmpeg.crop_detection import CropCandidate, CropReport
from flowmpeg.demo import DemoMediaResult
from flowmpeg.errors import (
    BinaryNotFoundError,
    BinaryUnusableError,
    CompilationError,
    ExecutionError,
    FlowmpegError,
    JobCancelledError,
    JobTimeoutError,
    OutputExistsError,
    ProbeError,
)
from flowmpeg.loudness import LoudnessMeasurement
from flowmpeg.plan import Plan
from flowmpeg.probe import (
    AudioStreamInfo,
    FormatInfo,
    MediaInfo,
    VideoStreamInfo,
    parse_probe_data,
)
from flowmpeg.progress import Progress
from flowmpeg.quality import (
    PsnrScore,
    QualityComponent,
    QualityReport,
    SsimScore,
    VmafScore,
)
from flowmpeg.runner import RunResult
from flowmpeg.scenes import SceneChange, SceneReport
from flowmpeg.silence import SilenceInterval, SilenceReport
from flowmpeg.ui.config import UiAddress, UiLaunchOptions
from flowmpeg.ui.history import default_history_path
from flowmpeg.workflows import LoudnessWorkflow, LoudnessWorkflowResult


def test_ui_command_starts_the_local_application(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    launches: list[UiLaunchOptions] = []

    def record(options: UiLaunchOptions, output: TextIO) -> None:
        del output
        launches.append(options)

    monkeypatch.setattr("flowmpeg.ui.launcher.serve_ui", record)

    assert cli.main(["ui", "--no-browser", "--port", "8123"]) == 0
    assert launches == [
        UiLaunchOptions(
            address=UiAddress(port=8123),
            open_browser=False,
            history_file=str(default_history_path()),
        )
    ]


def test_ui_command_opens_the_browser_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    launches: list[UiLaunchOptions] = []

    def record(options: UiLaunchOptions, output: TextIO) -> None:
        del output
        launches.append(options)

    monkeypatch.setattr("flowmpeg.ui.launcher.serve_ui", record)

    assert cli.main(["ui"]) == 0
    assert launches == [UiLaunchOptions(history_file=str(default_history_path()))]


def test_ui_help_does_not_mark_no_browser_as_default(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["ui", "--help"])

    assert exit_info.value.code == 0
    assert "(default: True)" not in capsys.readouterr().out


def test_demo_media_command_reports_created_files(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = DemoMediaResult(
        directory=tmp_path,
        files=(tmp_path / "sample.mp4", tmp_path / "voice.wav"),
        video_duration=2.0,
    )
    monkeypatch.setattr(
        "flowmpeg.cli.generate_demo_media", lambda *args, **kwargs: result
    )

    assert cli.main(["demo-media", str(tmp_path)]) == 0

    output = capsys.readouterr().out
    assert "Created 2 demo files" in output
    assert "sample.mp4" in output
    assert "flowmpeg cut sample.mp4" in output


def test_demo_media_command_prints_json(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = DemoMediaResult(
        directory=tmp_path,
        files=(tmp_path / "sample.mp4",),
        video_duration=2.0,
    )
    monkeypatch.setattr(
        "flowmpeg.cli.generate_demo_media", lambda *args, **kwargs: result
    )

    assert cli.main(["demo", str(tmp_path), "--json"]) == 0

    assert json.loads(capsys.readouterr().out) == result.as_dict()


@pytest.mark.parametrize("port", ["-1", "65536"])
def test_ui_command_rejects_invalid_ports(port: str) -> None:
    with pytest.raises(SystemExit):
        cli.main(["ui", "--port", port])


@pytest.mark.parametrize(
    "arguments",
    [
        ["transcode", "in.mov", "-o", "out.mp4"],
        ["transcode-webm", "in.mov", "-o", "out.webm"],
        ["transcode-hevc", "in.mov", "-o", "out.mp4"],
        ["transcode-av1", "in.mov", "-o", "out.webm"],
        ["trim", "in.mp4", "--start", "2", "--duration", "5", "-o", "out.mp4"],
        ["loop-video", "in.mp4", "--duration", "30", "-o", "out.mp4"],
        ["resize", "in.mp4", "--width", "640", "-o", "out.mp4"],
        ["remove-audio", "in.mp4", "-o", "out.mp4"],
        ["extract-audio", "in.mp4", "-o", "out.mp3"],
        ["replace-audio", "in.mp4", "music.wav", "-o", "out.mp4"],
        ["watermark", "in.mp4", "mark.png", "-o", "out.mp4"],
        ["add-music", "in.mp4", "music.mp3", "-o", "out.mp4"],
        ["join-matching", "one.mp4", "two.mp4", "-o", "out.mp4"],
        ["join-normalized", "one.mp4", "two.mp4", "-o", "out.mp4"],
        ["mix-audio", "one.wav", "two.wav", "-o", "out.wav"],
        ["grid", "one.mp4", "two.mp4", "-o", "out.mp4"],
        ["thumbnail", "in.mp4", "-o", "out.jpg"],
        ["make-gif", "in.mp4", "-o", "out.gif"],
        ["rotate", "in.mp4", "-o", "out.mp4"],
        ["crop", "in.mp4", "--width", "320", "--height", "180", "-o", "out.mp4"],
        ["change-speed", "in.mp4", "--factor", "1.5", "-o", "out.mp4"],
        ["normalize-loudness", "in.wav", "-o", "out.wav"],
        ["fit-canvas", "in.mp4", "-o", "out.mp4"],
        ["picture-in-picture", "main.mp4", "inset.mp4", "-o", "out.mp4"],
        ["waveform-image", "in.mp3", "-o", "out.png"],
        ["spectrum-image", "in.mp3", "-o", "out.png"],
        ["still-image-video", "cover.jpg", "in.mp3", "-o", "out.mp4"],
        ["contact-sheet", "in.mp4", "-o", "out.jpg"],
        ["duck-music", "in.mp4", "music.mp3", "-o", "out.mp4"],
        ["fade-edges", "in.mp4", "--duration", "8", "-o", "out.mp4"],
        ["blurred-background", "in.mp4", "-o", "out.mp4"],
        ["reverse-clip", "in.mp4", "--duration", "5", "-o", "out.mp4"],
        ["compress-video", "in.mov", "-o", "out.mp4"],
        ["shrink-video", "in.mov", "-o", "out.mp4"],
        ["reframe", "in.mp4", "-o", "out.mp4"],
        ["social-video", "in.mp4", "-o", "out.mp4"],
        ["set-frame-rate", "in.mp4", "-o", "out.mp4"],
        ["deinterlace", "in.mp4", "-o", "out.mp4"],
        ["flip-video", "in.mp4", "-o", "out.mp4"],
        ["adjust-colors", "in.mp4", "-o", "out.mp4"],
        ["sharpen", "in.mp4", "-o", "out.mp4"],
        ["freeze-end", "in.mp4", "-o", "out.mp4"],
        [
            "mute-section",
            "in.mp4",
            "--start",
            "1",
            "--end",
            "2",
            "-o",
            "out.mp4",
        ],
        [
            "blur-region",
            "in.mp4",
            "--x",
            "0",
            "--y",
            "0",
            "--width",
            "100",
            "--height",
            "100",
            "-o",
            "out.mp4",
        ],
        ["boomerang", "in.mp4", "--duration", "2", "-o", "out.mp4"],
        ["denoise-audio", "in.wav", "-o", "out.wav"],
        ["compress-audio", "in.wav", "-o", "out.wav"],
        ["podcast-voice", "in.wav", "-o", "out.wav"],
        ["trim-silence", "in.wav", "--duration", "120", "-o", "out.wav"],
        ["trim-audio", "in.wav", "--duration", "5", "-o", "out.wav"],
        ["mono-audio", "in.wav", "-o", "out.wav"],
        ["resample-audio", "in.wav", "--sample-rate", "48000", "-o", "out.wav"],
        ["volume-audio", "in.wav", "--gain-db", "4", "-o", "out.wav"],
        ["fade-audio", "in.wav", "--duration", "30", "-o", "out.wav"],
        ["delay-audio", "in.wav", "--seconds", "0.5", "-o", "out.wav"],
        ["speed-audio", "in.wav", "--factor", "1.5", "-o", "out.wav"],
        ["crossfade-audio", "one.wav", "two.wav", "-o", "out.wav"],
        ["join-audio", "one.wav", "two.wav", "-o", "out.wav"],
        ["extract-subtitles", "in.mkv", "-o", "out.srt"],
        ["add-subtitles", "in.mp4", "captions.srt", "-o", "out.mp4"],
        ["burn-subtitles", "in.mp4", "captions.srt", "-o", "out.mp4"],
        ["remove-subtitles", "in.mkv", "-o", "out.mp4"],
        ["image-sequence-video", "frame-%04d.png", "-o", "out.mp4"],
        ["podcast-audiogram", "in.wav", "cover.jpg", "-o", "out.mp4"],
        ["strip-metadata", "in.mkv", "-o", "out.mkv"],
        ["remux", "in.mp4", "-o", "out.mkv"],
        ["tag-media", "in.mp4", "--title", "Camera master", "-o", "out.mp4"],
        ["tag-audio", "in.m4a", "--title", "Episode 1", "-o", "out.m4a"],
    ],
)
def test_every_media_command_builds_a_dry_run(
    arguments: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = cli.main([*arguments, "--dry-run"])

    captured = capsys.readouterr()
    assert code == 0
    assert captured.out.startswith("ffmpeg ")
    assert captured.err == ""


def test_audio_commands_accept_opus_output(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        cli.main(
            [
                "extract-audio",
                "in.mp4",
                "--codec",
                "opus",
                "--bitrate",
                "96k",
                "-o",
                "out.opus",
                "--dry-run",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "-c:a libopus" in output
    assert "-b:a 96k" in output


def test_shrink_command_builds_small_phone_export(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        cli.main(
            [
                "shrink",
                "IMG_9357.MOV",
                "--codec",
                "hevc",
                "--max-height",
                "720",
                "--fps",
                "30",
                "--crf",
                "28",
                "--audio-codec",
                "opus",
                "--audio-bitrate",
                "32k",
                "-o",
                "IMG_9357.mp4",
                "--dry-run",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "scale=w=-2:h=trunc(min(ih\\,720)/2)*2" in output
    assert "fps=fps=30" in output
    assert "-c:v libx265" in output
    assert "-crf 28" in output
    assert "-c:a libopus" in output
    assert "-b:a 32k" in output
    assert "-max_muxing_queue_size 1024" in output


def test_shrink_command_can_keep_size_and_frame_rate(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        cli.main(
            [
                "shrink",
                "input.mov",
                "--keep-size",
                "--keep-fps",
                "-o",
                "output.mp4",
                "--dry-run",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "scale=w=trunc(iw/2)*2:h=trunc(ih/2)*2" in output
    assert "fps=fps=" not in output


@pytest.mark.parametrize(
    "arguments",
    [
        ["convert", "in.mov", "-o", "out.mp4"],
        ["webm", "in.mov", "-o", "out.webm"],
        ["h265", "in.mov", "-o", "out.mp4"],
        ["av1", "in.mov", "-o", "out.webm"],
        ["cut", "in.mp4", "--duration", "2", "-o", "out.mp4"],
        ["loop", "in.mp4", "--duration", "30", "-o", "out.mp4"],
        ["mute", "in.mp4", "-o", "out.mp4"],
        ["strip-audio", "in.mp4", "-o", "out.mp4"],
        ["audio", "in.mp4", "-o", "out.mp3"],
        ["pip", "main.mp4", "inset.mp4", "-o", "out.mp4"],
        ["gif", "in.mp4", "-o", "out.gif"],
        ["waveform", "in.mp3", "-o", "out.png"],
        ["spectrum", "in.mp3", "-o", "out.png"],
        ["sheet", "in.mp4", "-o", "out.jpg"],
        ["reverse", "in.mp4", "--duration", "2", "-o", "out.mp4"],
        ["mix-audio-files", "one.wav", "two.wav", "-o", "out.wav"],
        ["compress", "in.mov", "-o", "out.mp4"],
        ["shrink", "in.mov", "-o", "out.mp4"],
        ["reduce-size", "in.mov", "-o", "out.mp4"],
        ["social", "in.mp4", "-o", "out.mp4"],
        ["fps", "in.mp4", "-o", "out.mp4"],
        ["mirror", "in.mp4", "-o", "out.mp4"],
        ["color", "in.mp4", "-o", "out.mp4"],
        ["freeze", "in.mp4", "-o", "out.mp4"],
        [
            "privacy-blur",
            "in.mp4",
            "--x",
            "0",
            "--y",
            "0",
            "--width",
            "100",
            "--height",
            "100",
            "-o",
            "out.mp4",
        ],
        ["bounce", "in.mp4", "--duration", "2", "-o", "out.mp4"],
        ["denoise", "in.wav", "-o", "out.wav"],
        ["voice", "in.wav", "-o", "out.wav"],
        ["mono", "in.wav", "-o", "out.wav"],
        ["cut-audio", "in.wav", "--end", "5", "-o", "out.wav"],
        ["audio-standard", "in.wav", "--layout", "mono", "-o", "out.wav"],
        ["gain", "in.wav", "--gain-db", "-3", "-o", "out.wav"],
        ["audio-fade", "in.wav", "--duration", "30", "-o", "out.wav"],
        ["sync-audio", "in.wav", "--seconds", "0.5", "-o", "out.wav"],
        ["tempo", "in.wav", "--factor", "1.5", "-o", "out.wav"],
        ["crossfade", "one.wav", "two.wav", "-o", "out.wav"],
        ["audio-join", "one.wav", "two.wav", "-o", "out.wav"],
        ["captions", "in.mp4", "captions.srt", "-o", "out.mp4"],
        ["burn-captions", "in.mp4", "captions.srt", "-o", "out.mp4"],
        ["join-any", "one.mp4", "two.mp4", "-o", "out.mp4"],
        ["timelapse", "frame-%04d.png", "-o", "out.mp4"],
        ["audiogram", "in.wav", "cover.jpg", "-o", "out.mp4"],
        ["clean-metadata", "in.mkv", "-o", "out.mkv"],
        ["rewrap", "in.mp4", "-o", "out.mkv"],
        ["label-media", "in.mp4", "--title", "Camera master", "-o", "out.mp4"],
        ["tag", "in.m4a", "--title", "Episode 1", "-o", "out.m4a"],
    ],
)
def test_short_aliases_build_the_same_kind_of_plan(
    arguments: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main([*arguments, "--dry-run"]) == 0
    assert capsys.readouterr().out.startswith("ffmpeg ")


def test_dry_run_does_not_start_ffmpeg(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail_run(self: Plan, **kwargs: object) -> RunResult:
        del self, kwargs
        raise AssertionError("Plan.run was called")

    monkeypatch.setattr(Plan, "run", fail_run)

    code = cli.main(["mute", "in.mp4", "-o", "out.mp4", "--dry-run"])

    assert code == 0
    assert "-c:v copy" in capsys.readouterr().out


def test_media_command_runs_and_reports_output(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    received: dict[str, object] = {}

    def fake_run(self: Plan, **kwargs: object) -> RunResult:
        received.update(kwargs)
        return RunResult(0, 1.25, "", None, (self.outputs[0].destination,))

    monkeypatch.setattr(Plan, "run", fake_run)

    code = cli.main(
        [
            "trim",
            "in.mp4",
            "--duration",
            "2",
            "-o",
            "out.mp4",
            "--ffmpeg",
            "custom-ffmpeg",
            "--ffprobe",
            "custom-ffprobe",
            "--probe-timeout",
            "4",
            "--timeout",
            "12",
            "--expected-duration",
            "2",
            "--no-progress",
        ]
    )

    captured = capsys.readouterr()
    assert code == 0
    assert captured.out == "Finished in 1.25s: out.mp4\n"
    assert received == {
        "ffmpeg": "custom-ffmpeg",
        "ffprobe": "custom-ffprobe",
        "probe_timeout": 4.0,
        "on_progress": None,
        "expected_duration": 2.0,
        "timeout": 12.0,
    }


def test_finished_output_hides_url_secrets(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fake_run(self: Plan, **kwargs: object) -> RunResult:
        del self, kwargs
        return RunResult(
            0,
            0.1,
            "",
            None,
            ("https://example.com/upload?token=REDACT_ME",),
        )

    monkeypatch.setattr(Plan, "run", fake_run)

    assert cli.main(["mute", "in.mp4", "-o", "out.mp4"]) == 0
    output = capsys.readouterr().out
    assert "REDACT_ME" not in output
    assert "token=<redacted>" in output


def test_known_duration_drives_progress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    received: dict[str, object] = {}

    def fake_run(self: Plan, **kwargs: object) -> RunResult:
        received.update(kwargs)
        return RunResult(0, 0.1, "", None, (self.outputs[0].destination,))

    monkeypatch.setattr(Plan, "run", fake_run)

    assert cli.main(["reverse", "in.mp4", "--duration", "4", "-o", "out.mp4"]) == 0
    assert received["expected_duration"] == 4.0


def test_trim_range_drives_progress_duration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    received: dict[str, object] = {}

    def fake_run(self: Plan, **kwargs: object) -> RunResult:
        received.update(kwargs)
        return RunResult(0, 0.1, "", None, (self.outputs[0].destination,))

    monkeypatch.setattr(Plan, "run", fake_run)

    assert (
        cli.main(["trim", "in.mp4", "--start", "5", "--end", "12", "-o", "out.mp4"])
        == 0
    )
    assert received["expected_duration"] == 7.0


def test_boomerang_doubles_progress_duration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    received: dict[str, object] = {}

    def fake_run(self: Plan, **kwargs: object) -> RunResult:
        received.update(kwargs)
        return RunResult(0, 0.1, "", None, (self.outputs[0].destination,))

    monkeypatch.setattr(Plan, "run", fake_run)

    assert cli.main(["bounce", "in.mp4", "--duration", "2.5", "-o", "out.mp4"]) == 0
    assert received["expected_duration"] == 5.0


def test_rotate_accepts_270_degrees(capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(
        ["rotate", "in.mp4", "--degrees", "270", "-o", "out.mp4", "--dry-run"]
    )

    assert code == 0
    assert "transpose=dir=cclock" in capsys.readouterr().out


def test_no_audio_drops_the_audio_mapping(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        cli.main(["transcode", "in.mov", "-o", "out.mp4", "--no-audio", "--dry-run"])
        == 0
    )
    assert "0:a:0" not in capsys.readouterr().out


def test_batch_dry_run_discovers_directory_in_order(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source_dir = tmp_path / "recordings"
    source_dir.mkdir()
    (source_dir / "b.mov").touch()
    (source_dir / "a.mkv").touch()
    (source_dir / "notes.txt").touch()
    output_dir = tmp_path / "converted"

    code = cli.main(
        [
            "batch",
            str(source_dir),
            "-o",
            str(output_dir),
            "--dry-run",
        ]
    )

    output = capsys.readouterr().out
    assert code == 0
    assert output.index("a.mkv") < output.index("b.mov")
    assert "a.mp4" in output
    assert "b.mp4" in output
    assert "notes.txt" not in output
    assert not output_dir.exists()


def test_batch_dry_run_expands_quoted_pattern(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "one.mov").touch()
    (tmp_path / "two.mov").touch()

    code = cli.main(
        [
            "batch-convert",
            str(tmp_path / "*.mov"),
            "-o",
            str(tmp_path / "converted"),
            "--name-suffix=-web",
            "--dry-run",
        ]
    )

    output = capsys.readouterr().out
    assert code == 0
    assert "one-web.mp4" in output
    assert "two-web.mp4" in output


@pytest.mark.parametrize("command", ["batch", "shrink-batch"])
@pytest.mark.parametrize("discovery", ["directory", "pattern"])
def test_recursive_batch_does_not_discover_its_nested_exports(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    command: str,
    discovery: str,
) -> None:
    source_dir = tmp_path / "recordings"
    original = source_dir / "day-one" / "original.mov"
    original.parent.mkdir(parents=True)
    original.touch()
    output_dir = source_dir / "small"
    output_dir.mkdir()
    exported = output_dir / "original-small.mp4"
    exported.write_bytes(b"previous export")
    (output_dir / "nested").mkdir()
    (output_dir / "nested" / "older.mp4").touch()
    source = source_dir if discovery == "directory" else source_dir / "**" / "*"
    assert (
        cli.main(
            [
                command,
                str(source),
                "-o",
                str(output_dir),
                "--recursive",
                "--dry-run",
                "--json",
            ]
        )
        == 0
    )
    jobs = json.loads(capsys.readouterr().out)["jobs"]
    assert [job["name"] for job in jobs] == ["original.mov"]
    assert exported.read_bytes() == b"previous export"


@pytest.mark.parametrize("command", ["batch", "shrink-batch"])
def test_batch_accepts_an_explicit_prior_export(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    source = tmp_path / "old.mp4"
    source.touch()
    assert (
        cli.main(
            [
                command,
                str(source),
                "-o",
                str(tmp_path),
                "--name-suffix=-new",
                "--dry-run",
                "--json",
            ]
        )
        == 0
    )
    jobs = json.loads(capsys.readouterr().out)["jobs"]
    assert [job["name"] for job in jobs] == ["old.mp4"]
    assert jobs[0]["outputs"] == [str(tmp_path / "old-new.mp4")]


@pytest.mark.parametrize("command", ["batch", "shrink-batch"])
def test_batch_output_ancestor_does_not_hide_source_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    source_dir = tmp_path / "recordings"
    source_dir.mkdir()
    (source_dir / "clip.mov").touch()
    assert (
        cli.main([command, str(source_dir), "-o", str(tmp_path), "--dry-run", "--json"])
        == 0
    )
    jobs = json.loads(capsys.readouterr().out)["jobs"]
    assert [job["name"] for job in jobs] == ["clip.mov"]


@pytest.mark.integration
def test_shrink_batch_rerun_does_not_recompress_its_exports(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is required")
    source_dir = tmp_path / "recordings"
    source_dir.mkdir()
    source = source_dir / "original.mov"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x48:duration=0.2",
            "-c:v",
            "mpeg4",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=10,
    )
    original = source.read_bytes()
    output_dir = source_dir / "small"
    args = [
        "shrink-batch",
        str(source_dir),
        "-o",
        str(output_dir),
        "--recursive",
        "--codec",
        "h264",
        "--no-audio",
        "--no-progress",
        "--timeout",
        "15",
    ]
    assert cli.main(args) == 0
    assert cli.main([*args, "--overwrite"]) == 0
    assert [path.name for path in output_dir.iterdir()] == ["original-small.mp4"]
    assert source.read_bytes() == original


def test_batch_recursive_directory_discovery(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source_dir = tmp_path / "recordings"
    nested = source_dir / "day-one"
    nested.mkdir(parents=True)
    (nested / "clip.mov").touch()
    output_dir = tmp_path / "converted"

    code = cli.main(["batch", str(source_dir), "-o", str(output_dir), "--dry-run"])

    assert code == 2
    assert "No supported videos" in capsys.readouterr().err

    code = cli.main(
        [
            "batch",
            str(source_dir),
            "-o",
            str(output_dir),
            "--recursive",
            "--dry-run",
        ]
    )

    assert code == 0
    assert "clip.mov" in capsys.readouterr().out


def test_batch_rejects_duplicate_output_names(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    first = tmp_path / "first" / "clip.mov"
    second = tmp_path / "second" / "clip.mkv"
    first.parent.mkdir()
    second.parent.mkdir()
    first.touch()
    second.touch()

    code = cli.main(
        [
            "batch",
            str(first),
            str(second),
            "-o",
            str(tmp_path / "converted"),
            "--dry-run",
        ]
    )

    assert code == 2
    assert "same output name" in capsys.readouterr().err


def test_batch_preflights_existing_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "clip.mov"
    source.touch()
    output_dir = tmp_path / "converted"
    output_dir.mkdir()
    (output_dir / "clip.mp4").touch()
    monkeypatch.setattr(
        cli,
        "run_batch",
        lambda *args, **kwargs: pytest.fail("Preflight must run before the batch"),
    )

    code = cli.main(["batch", str(source), "-o", str(output_dir)])

    assert code == 4
    assert "already exists" in capsys.readouterr().err


def test_batch_prints_result_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "clip.mov"
    source.touch()
    output_dir = tmp_path / "converted"
    result = BatchResult(
        (
            BatchItemResult(
                "clip.mov",
                "completed",
                0.4,
                (str(output_dir / "clip.mp4"),),
            ),
        ),
        0.5,
    )
    monkeypatch.setattr(cli, "run_batch", lambda *args, **kwargs: result)

    code = cli.main(
        ["batch-transcode", str(source), "-o", str(output_dir), "--no-progress"]
    )

    output = capsys.readouterr().out
    assert code == 0
    assert "COMPLETED clip.mov" in output
    assert "1 completed, 0 failed" in output
    assert output_dir.is_dir()


def test_batch_json_reports_failure_exit_code(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "clip.mov"
    source.touch()
    result = BatchResult(
        (
            BatchItemResult(
                "clip.mov",
                "failed",
                0.1,
                error="FFmpeg exited with code 1",
                error_type="ExecutionError",
            ),
        ),
        0.1,
    )
    monkeypatch.setattr(cli, "run_batch", lambda *args, **kwargs: result)

    code = cli.main(
        [
            "batch",
            str(source),
            "-o",
            str(tmp_path / "converted"),
            "--json",
            "--no-progress",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert code == 6
    assert report["ok"] is False
    assert report["counts"]["failed"] == 1
    assert report["items"][0]["error_type"] == "ExecutionError"


def test_batch_json_dry_run_lists_commands(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "clip.mov"
    source.touch()

    code = cli.main(
        [
            "batch",
            str(source),
            "-o",
            str(tmp_path / "converted"),
            "--json",
            "--dry-run",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["jobs"][0]["name"] == "clip.mov"
    assert report["jobs"][0]["command"].startswith("ffmpeg ")


def test_batch_shrink_dry_run_uses_size_controls(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "IMG_9357.MOV"
    source.touch()

    code = cli.main(
        [
            "shrink-batch",
            str(source),
            "-o",
            str(tmp_path / "small"),
            "--codec",
            "hevc",
            "--max-height",
            "720",
            "--fps",
            "30",
            "--crf",
            "28",
            "--audio-codec",
            "opus",
            "--audio-bitrate",
            "32k",
            "--dry-run",
        ]
    )

    output = capsys.readouterr().out
    assert code == 0
    assert "IMG_9357-small.mp4" in output
    assert "scale=w=-2:h=trunc(min(ih\\,720)/2)*2" in output
    assert "fps=fps=30" in output
    assert "-c:v libx265" in output
    assert "-c:a libopus" in output
    assert "-b:a 32k" in output


def test_batch_shrink_json_dry_run_lists_commands(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "clip.mov"
    source.touch()

    code = cli.main(
        [
            "batch-shrink",
            str(source),
            "-o",
            str(tmp_path / "small"),
            "--keep-size",
            "--keep-fps",
            "--max-width",
            "1280",
            "--json",
            "--dry-run",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["jobs"][0]["name"] == "clip.mov"
    assert "clip-small.mp4" in report["jobs"][0]["outputs"][0]
    assert "--keep-size" not in report["jobs"][0]["command"]
    assert "fps=fps=" not in report["jobs"][0]["command"]
    assert "min(iw" not in report["jobs"][0]["command"]
    assert "min(ih" not in report["jobs"][0]["command"]


def test_gif_full_omits_trim_filter(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["gif", "in.mp4", "--full", "-o", "out.gif", "--dry-run"]) == 0
    assert "trim=" not in capsys.readouterr().out


def test_gif_original_width_omits_scale(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        cli.main(
            [
                "gif",
                "in.mp4",
                "--original-width",
                "-o",
                "out.gif",
                "--dry-run",
            ]
        )
        == 0
    )
    assert "scale=" not in capsys.readouterr().out


def test_boolean_shortcut_options_reach_the_plan(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        cli.main(
            [
                "add-music",
                "silent.mp4",
                "music.mp3",
                "--no-source-audio",
                "-o",
                "out.mp4",
                "--dry-run",
            ]
        )
        == 0
    )
    assert "0:a:0" not in capsys.readouterr().out

    assert (
        cli.main(
            [
                "duck",
                "in.mp4",
                "music.mp3",
                "--no-loop-music",
                "-o",
                "out.mp4",
                "--dry-run",
            ]
        )
        == 0
    )
    assert "-stream_loop" not in capsys.readouterr().out

    assert (
        cli.main(
            [
                "add-music",
                "silent.mp4",
                "music.mp3",
                "--silent-source",
                "-o",
                "out.mp4",
                "--dry-run",
            ]
        )
        == 0
    )
    assert "0:a:0" not in capsys.readouterr().out


def test_overwrite_changes_the_ffmpeg_policy(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        cli.main(["mute", "in.mp4", "-o", "out.mp4", "--overwrite", "--dry-run"]) == 0
    )
    assert " -y " in capsys.readouterr().out


def test_explain_prints_plan_before_dry_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = cli.main(
        [
            "resize",
            "in.mp4",
            "--width",
            "640",
            "-o",
            "out.mp4",
            "--dry-run",
            "--explain",
        ]
    )

    output = capsys.readouterr().out
    assert code == 0
    assert "Inputs:" in output
    assert "Outputs:" in output
    assert output.rstrip().endswith("out.mp4")


def test_dry_run_hides_url_credentials(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = cli.main(
        [
            "transcode",
            "https://example-user:REDACT_ME@example.com/live.mp4",
            "-o",
            "out.mp4",
            "--dry-run",
        ]
    )

    output = capsys.readouterr().out
    assert code == 0
    assert "REDACT_ME" not in output
    assert "<redacted>@example.com" in output


@pytest.mark.parametrize(
    ("error", "expected_code"),
    [
        (CompilationError("bad compile"), 2),
        (BinaryNotFoundError("missing binary"), 3),
        (BinaryUnusableError("blocked binary"), 3),
        (OutputExistsError("output exists"), 4),
        (
            ExecutionError(
                "failed",
                returncode=1,
                stderr="failure",
                command="ffmpeg",
            ),
            6,
        ),
        (JobTimeoutError("too slow"), 7),
        (FlowmpegError("other failure"), 1),
    ],
)
def test_media_errors_have_stable_exit_codes(
    error: FlowmpegError,
    expected_code: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail_run(self: Plan, **kwargs: object) -> RunResult:
        del self, kwargs
        raise error

    monkeypatch.setattr(Plan, "run", fail_run)

    code = cli.main(["mute", "in.mp4", "-o", "out.mp4"])

    assert code == expected_code
    captured = capsys.readouterr()
    if isinstance(error, ExecutionError):
        assert "FFmpeg exited with code 1" in captured.err
        assert "Reason: failure" in captured.err
    else:
        assert str(error) in captured.err
    assert "FMG" in captured.err
    if isinstance(error, BinaryUnusableError):
        assert "FMG302" in captured.err
    if isinstance(error, OutputExistsError):
        assert "--overwrite" in captured.err


def test_graph_error_returns_usage_code(capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(
        [
            "fade",
            "in.mp4",
            "--duration",
            "1",
            "--fade-in",
            "1",
            "--fade-out",
            "1",
            "-o",
            "out.mp4",
        ]
    )

    assert code == 2
    assert "Combined fades" in capsys.readouterr().err


def test_probe_error_prints_one_bounded_reason(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    error = ProbeError(
        "FFprobe exited with code 1",
        returncode=1,
        stderr="x" * 2_000,
        command="ffprobe input.mp4",
    )
    monkeypatch.setattr(cli, "_run_probe", lambda args: (_ for _ in ()).throw(error))

    assert cli.main(["probe", "input.mp4"]) == 5
    captured = capsys.readouterr().err
    assert "FFprobe exited with code 1" in captured
    assert "Reason: " in captured
    assert len(captured) < 700


def test_ffmpeg_path_containing_probe_uses_ffmpeg_error_id(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    error = BinaryNotFoundError(
        "FFmpeg was not found: C:/probe-tools/ffmpeg.exe", tool="ffmpeg"
    )

    def fail_run(self: Plan, **kwargs: object) -> RunResult:
        del self, kwargs
        raise error

    monkeypatch.setattr(Plan, "run", fail_run)

    assert cli.main(["mute", "in.mp4", "-o", "out.mp4"]) == 3
    assert "FMG300" in capsys.readouterr().err


def test_shortcut_dash_input_returns_usage_code(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = cli.main(["mute", "-", "-o", "out.mp4"])

    assert code == 2
    assert "start with a dash" in capsys.readouterr().err


def test_keyboard_interrupt_returns_130(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def interrupt(self: Plan, **kwargs: object) -> RunResult:
        del self, kwargs
        raise KeyboardInterrupt

    monkeypatch.setattr(Plan, "run", interrupt)

    assert cli.main(["mute", "in.mp4", "-o", "out.mp4"]) == 130
    assert "interrupted" in capsys.readouterr().err


def test_job_cancellation_returns_130(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def cancel(self: Plan, **kwargs: object) -> RunResult:
        del self, kwargs
        raise JobCancelledError("FFmpeg job was cancelled")

    monkeypatch.setattr(Plan, "run", cancel)

    assert cli.main(["mute", "in.mp4", "-o", "out.mp4"]) == 130
    assert "cancelled" in capsys.readouterr().err


def test_probe_human_output(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "probe", lambda *args, **kwargs: _media_info())

    code = cli.main(["probe", "movie.mp4"])

    output = capsys.readouterr().out
    assert code == 0
    assert "Container: QuickTime / MOV" in output
    assert "video #0: h264, 1920x1080" in output
    assert "audio #1: aac, 48000 Hz, 2 channel(s)" in output
    assert "REDACT_ME" not in output
    assert "<redacted>@example.com" in output


def test_probe_typed_json(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "probe", lambda *args, **kwargs: _media_info())

    assert cli.main(["probe", "movie.mp4", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["schema_version"] == 1
    assert data["format"]["duration"] == 12.5
    assert data["format"]["filename"] == "https://<redacted>@example.com/movie.mp4"
    assert data["streams"][0]["width"] == 1920


def test_probe_reports_colour_and_rotation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    info = parse_probe_data(
        {
            "streams": [
                {
                    "index": 0,
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "width": 1920,
                    "height": 1080,
                    "pix_fmt": "yuv420p10le",
                    "color_primaries": "bt2020",
                    "color_transfer": "smpte2084",
                    "color_space": "bt2020nc",
                    "color_range": "tv",
                    "side_data_list": [
                        {"side_data_type": "Display Matrix", "rotation": -90}
                    ],
                }
            ]
        }
    )
    monkeypatch.setattr(cli, "probe", lambda *args, **kwargs: info)
    assert cli.main(["probe", "phone.mov"]) == 0
    text = capsys.readouterr().out
    assert "Pixel format: yuv420p10le" in text
    assert "Colour: bt2020 primaries, smpte2084 transfer, bt2020nc matrix" in text
    assert "Colour range: tv" in text
    assert "Rotation: -90 degrees" in text
    assert cli.main(["probe", "phone.mov", "--json"]) == 0
    video = json.loads(capsys.readouterr().out)["streams"][0]
    assert video["color_transfer"] == "smpte2084"
    assert video["rotation"] == -90


def test_probe_raw_json(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "probe_raw",
        lambda *args, **kwargs: {
            "format": {
                "filename": "https://example-user:REDACT_ME@example.com/movie.mp4"
            },
            "streams": [{"codec_type": "video"}],
        },
    )

    assert cli.main(["probe", "movie.mp4", "--raw"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["streams"][0]["codec_type"] == "video"
    assert data["format"]["filename"] == "https://<redacted>@example.com/movie.mp4"


def test_audit_human_report_applies_expectation(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "probe", lambda *args, **kwargs: _media_info())

    assert cli.main(["audit", "movie.mp4", "--expect", "av"]) == 0
    output = capsys.readouterr().out
    assert "Media audit: pass" in output
    assert "Streams: 1 video, 1 audio, 0 subtitle" in output
    assert "Video: 1920x1080" in output
    assert "Audio: 48000 Hz, 2 channel(s)" in output
    assert "AUD214: Video frame rate is unavailable" in output


def test_audit_json_warning_policy_controls_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "probe", lambda *args, **kwargs: _media_info())

    assert (
        cli.main(
            [
                "check-media",
                "movie.mp4",
                "--expect",
                "av",
                "--fail-on",
                "warning",
                "--json",
            ]
        )
        == 9
    )
    data = json.loads(capsys.readouterr().out)
    assert data["schema_version"] == 1
    assert data["passed"] is False
    assert data["fail_on"] == "warning"
    assert data["findings"][0]["code"] == "AUD214"


def test_audit_applies_exact_delivery_constraints(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "probe", lambda *args, **kwargs: _media_info())

    assert (
        cli.main(
            [
                "audit",
                "movie.mp4",
                "--expect",
                "av",
                "--min-duration",
                "10",
                "--max-duration",
                "90",
                "--width",
                "1920",
                "--height",
                "1080",
                "--video-codec",
                "h264",
                "--audio-codec",
                "aac",
                "--sample-rate",
                "48000",
                "--channels",
                "2",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "Media audit: pass" in output
    assert "duration >= 10s" in output
    assert "video codec = h264" in output


def test_audit_constraint_failure_returns_nine(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "probe", lambda *args, **kwargs: _media_info())

    assert cli.main(["audit", "movie.mp4", "--width", "1280", "--json"]) == 9
    data = json.loads(capsys.readouterr().out)

    assert data["constraints"]["width"] == 1280
    assert any(item["code"] == "AUD215" for item in data["findings"])


def test_audit_rejects_reversed_duration_bounds(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "probe", lambda *args, **kwargs: _media_info())

    assert (
        cli.main(
            [
                "audit",
                "movie.mp4",
                "--min-duration",
                "20",
                "--max-duration",
                "10",
            ]
        )
        == 2
    )
    assert "minimum duration cannot exceed" in capsys.readouterr().err


def test_probe_error_returns_five(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail_probe(*args: object, **kwargs: object) -> MediaInfo:
        raise ProbeError("cannot inspect input")

    monkeypatch.setattr(cli, "probe", fail_probe)

    assert cli.main(["probe", "movie.mp4"]) == 5
    assert "cannot inspect input" in capsys.readouterr().err


def test_compare_prints_a_before_and_after_table(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "compare_media", lambda *args, **kwargs: _comparison())

    assert cli.main(["compare", "before.mp4", "after.mp4"]) == 0
    output = capsys.readouterr().out

    assert "Measure | Before | After | Change" in output
    assert "Size | 1000.00 B | 600.00 B | -400.00 B (-40.0%)" in output
    assert "Video codec | h264 | hevc" in output
    assert "Streams | 1 video, 1 audio, 1 subtitle" in output


def test_compare_json_reports_source_values(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "compare_media", lambda *args, **kwargs: _comparison())

    assert cli.main(["compare", "before.mp4", "after.mp4", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)

    assert report["schema_version"] == 1
    assert report["size_delta"] == -400
    assert report["before"]["video_codec"] == "h264"
    assert report["after"]["width"] == 1280


def test_quality_prints_psnr_and_ssim(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "measure_quality", lambda *args, **kwargs: _quality())

    assert cli.main(["metrics", "reference.mp4", "candidate.mp4"]) == 0
    output = capsys.readouterr().out

    assert "Visual quality report" in output
    assert "Dimensions: 1920x1080" in output
    assert "average: 42.700 dB" in output
    assert "maximum: inf dB" in output
    assert "all: 0.993000 (21.549 dB)" in output
    assert "Y 0.991000 (20.457 dB)" in output
    assert "score: 98.714706" in output


def test_quality_json_serializes_infinite_psnr(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "measure_quality", lambda *args, **kwargs: _quality())

    assert (
        cli.main(["compare-quality", "reference.mp4", "candidate.mp4", "--json"]) == 0
    )
    report = json.loads(capsys.readouterr().out)

    assert report["schema_version"] == 1
    assert report["psnr"]["maximum_db"] == "inf"
    assert report["ssim"]["all"] == 0.993
    assert report["vmaf"]["score"] == 98.714706
    assert report["width"] == 1920


def test_loudness_prints_measured_values(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "measure_loudness", lambda *args, **kwargs: _loudness())

    assert cli.main(["loudness", "episode.wav"]) == 0
    output = capsys.readouterr().out

    assert "Integrated: -18.4 LUFS" in output
    assert "True peak: -2.1 dBFS" in output
    assert "Target: -16 LUFS" in output


def test_loudness_json_has_schema_version(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "measure_loudness", lambda *args, **kwargs: _loudness())

    assert cli.main(["measure-loudness", "episode.wav", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)

    assert report["schema_version"] == 1
    assert report["integrated_lufs"] == -18.4
    assert report["target_true_peak_dbfs"] == -1.5


def test_two_pass_loudness_dry_run_starts_no_process(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("measurement started")

    monkeypatch.setattr("flowmpeg.workflows.measure_loudness", fail)

    assert (
        cli.main(
            [
                "normalize-exact",
                "episode.wav",
                "-o",
                "exact.wav",
                "--dry-run",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "Pass 1: measure EBU R128 values" in output
    assert "Pass 2 command: available after" in output


def test_two_pass_loudness_analyze_prints_exact_plan(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        "flowmpeg.workflows.measure_loudness",
        lambda *args, **kwargs: _loudness(),
    )

    assert (
        cli.main(
            [
                "loudnorm-two-pass",
                "episode.wav",
                "-o",
                "exact.wav",
                "--analyze-only",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "Integrated: -18.4 LUFS" in output
    assert "Pass 2: ffmpeg" in output
    assert "measured_I=-18.4" in output


def test_two_pass_loudness_runs_both_passes(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = LoudnessWorkflowResult(
        _loudness(),
        RunResult(0, 1.25, "", None, ("exact.wav",)),
    )
    monkeypatch.setattr(LoudnessWorkflow, "run", lambda *args, **kwargs: result)

    assert (
        cli.main(
            [
                "normalize-loudness-two-pass",
                "episode.wav",
                "-o",
                "exact.wav",
                "--no-progress",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "Measured -18.4 LUFS" in output
    assert "finished in 1.25s: exact.wav" in output


def test_hls_dry_run_prints_owned_directory_plan(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "hls"

    assert (
        cli.main(
            [
                "hls",
                "input.mp4",
                "-o",
                str(target),
                "--segment-duration",
                "5",
                "--dry-run",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "Artifact kind: hls" in output
    assert "index.m3u8" in output
    assert "segment-%05d.ts" in output
    assert not target.exists()


def test_dash_command_reports_created_artifacts(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = ArtifactSet(
        "dash",
        "delivery",
        "delivery/manifest.mpd",
        (
            "delivery/manifest.mpd",
            "delivery/init-0.m4s",
            "delivery/chunk-0-00001.m4s",
        ),
        RunResult(0, 1.0, "", None, ("delivery/manifest.mpd",)),
    )
    monkeypatch.setattr(SegmentWorkflow, "run", lambda *args, **kwargs: result)

    assert (
        cli.main(
            [
                "mpeg-dash",
                "input.mp4",
                "-o",
                "delivery",
                "--no-progress",
            ]
        )
        == 0
    )
    assert "Created 3 DASH artifacts: delivery/manifest.mpd" in capsys.readouterr().out


def test_frames_dry_run_prints_owned_directory_plan(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "frames"

    assert (
        cli.main(
            [
                "frames",
                "input.mp4",
                "-o",
                str(target),
                "--interval",
                "2.5",
                "--start",
                "3",
                "--duration",
                "10",
                "--width",
                "640",
                "--max-frames",
                "4",
                "--dry-run",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "Artifact kind: frames" in output
    assert "frame-%06d.jpg" in output
    assert "one frame every 2.5s" in output
    assert "fps=fps=0.4" in output
    assert not target.exists()


def test_frames_command_reports_created_images(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = FrameSet(
        "review-frames",
        "frame-%06d.png",
        (
            "review-frames/frame-000001.png",
            "review-frames/frame-000002.png",
        ),
        RunResult(
            0,
            1.0,
            "",
            None,
            (
                "review-frames/frame-000001.png",
                "review-frames/frame-000002.png",
            ),
        ),
    )
    monkeypatch.setattr(FrameWorkflow, "run", lambda *args, **kwargs: result)

    assert (
        cli.main(
            [
                "frame-sequence",
                "input.mp4",
                "-o",
                "review-frames",
                "--fps",
                "2",
                "--format",
                "png",
                "--no-progress",
            ]
        )
        == 0
    )
    assert "Created 2 frames: review-frames" in capsys.readouterr().out


def test_frames_rejects_conflicting_sampling_options() -> None:
    with pytest.raises(SystemExit) as raised:
        cli.main(
            [
                "frames",
                "input.mp4",
                "-o",
                "frames",
                "--interval",
                "1",
                "--fps",
                "2",
            ]
        )

    assert raised.value.code == 2


def test_frames_rejects_invalid_jpeg_quality(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = cli.main(
        [
            "frames",
            "input.mp4",
            "-o",
            "frames",
            "--quality",
            "32",
            "--dry-run",
        ]
    )

    assert code == 2
    assert "JPEG quality" in capsys.readouterr().err


def test_silence_report_prints_intervals(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "detect_silence", lambda *args, **kwargs: _silence())

    assert cli.main(["find-silence", "interview.wav", "--minimum", "0.4"]) == 0
    output = capsys.readouterr().out

    assert "Silence report: 2 intervals" in output
    assert "Total silence: 2.970s" in output
    assert "5.250s to 7.500s (2.250s)" in output


def test_silence_report_json_includes_summary_values(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "detect_silence", lambda *args, **kwargs: _silence())

    assert cli.main(["silence-report", "interview.wav", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)

    assert report["schema_version"] == 1
    assert report["total_silence"] == pytest.approx(2.97)
    assert report["longest_silence"] == 2.25
    assert len(report["intervals"]) == 2


def test_black_report_prints_intervals(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "detect_black", lambda *args, **kwargs: _black())

    assert cli.main(["find-black", "tape.mp4", "--minimum", "0.4"]) == 0
    output = capsys.readouterr().out

    assert "Black report: 2 intervals" in output
    assert "Total black: 2.900s" in output
    assert "5.200s to 7.400s (2.200s)" in output


def test_black_report_json_includes_summary_values(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "detect_black", lambda *args, **kwargs: _black())

    assert cli.main(["black-report", "tape.mp4", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)

    assert report["schema_version"] == 1
    assert report["total_black"] == pytest.approx(2.9)
    assert report["longest_black"] == 2.2
    assert len(report["intervals"]) == 2


def test_scene_report_prints_timecodes(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "detect_scenes", lambda *args, **kwargs: _scenes())

    assert cli.main(["scenes", "interview.mp4", "--threshold", "0.3"]) == 0
    output = capsys.readouterr().out

    assert "Scene report: 2 changes" in output
    assert "Strongest change: 8.500s (score 0.910)" in output
    assert "2.000s (score 0.400)" in output


def test_scene_report_json_includes_strongest_change(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "detect_scenes", lambda *args, **kwargs: _scenes())

    assert cli.main(["scene-report", "interview.mp4", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)

    assert report["schema_version"] == 1
    assert report["strongest_change"] == {"score": 0.91, "time": 8.5}
    assert len(report["changes"]) == 2


def test_crop_report_prints_ranked_candidates(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "detect_crop", lambda *args, **kwargs: _crop_report())

    assert cli.main(["crop-report", "letterboxed.mp4", "--duration", "20"]) == 0
    output = capsys.readouterr().out

    assert "Crop report: 4 samples, 2 candidates" in output
    assert "Recommended: crop=120:100:20:10" in output
    assert "Agreement: 75.0%" in output


def test_crop_report_json_includes_recommendation(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "detect_crop", lambda *args, **kwargs: _crop_report())

    assert cli.main(["detect-crop", "letterboxed.mp4", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)

    assert report["schema_version"] == 1
    assert report["agreement"] == 0.75
    assert report["recommended"]["filter_value"] == "crop=120:100:20:10"


def test_doctor_json_reports_ready(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def tool_report(
        executable: str,
        timeout: float,
        expected_tool: str,
    ) -> dict[str, object]:
        del expected_tool
        return {"ok": True, "path": executable, "version": f"{executable} 1.0"}

    monkeypatch.setattr(cli, "_tool_report", tool_report)
    monkeypatch.setattr(
        cli, "_capability_report", lambda *args: {"filter:overlay": True}
    )

    assert cli.main(["doctor", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["schema_version"] == 1
    assert report["ok"] is True
    assert report["flowmpeg_version"] == __version__
    assert report["python_version"]
    assert report["capabilities"]["filter:overlay"] is True


def test_doctor_returns_three_when_a_tool_is_missing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def tool_report(
        executable: str,
        timeout: float,
        expected_tool: str,
    ) -> dict[str, object]:
        del timeout, expected_tool
        return {"ok": executable == "ffmpeg", "path": executable, "version": None}

    monkeypatch.setattr(cli, "_tool_report", tool_report)
    monkeypatch.setattr(
        cli, "_capability_report", lambda *args: {"filter:overlay": True}
    )

    assert cli.main(["doctor"]) == 3
    output = capsys.readouterr().out
    assert "ffprobe: missing or unusable" in output
    assert "Core ready: no" in output


def test_doctor_marks_missing_feature_without_failing_core(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {"ok": True, "path": "tool", "version": "tool 1.0"},
    )
    monkeypatch.setattr(
        cli,
        "_capability_report",
        lambda *args: {"encoder:aac": True, "encoder:libx264": False},
    )

    assert cli.main(["doctor"]) == 0
    output = capsys.readouterr().out
    assert "web-video: limited" in output
    assert "Core ready: yes" in output


def test_doctor_checks_filters_and_ass_subtitles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checked: list[str] = []
    monkeypatch.setattr(cli, "_listing", lambda *args: "listing")

    def listing_has(listing: str, name: str) -> bool:
        del listing
        checked.append(name)
        return True

    monkeypatch.setattr(cli, "_listing_has", listing_has)

    report = cli._capability_report("ffmpeg", 1)

    for name in (
        "acrossfade",
        "adelay",
        "aformat",
        "asplit",
        "gblur",
        "ipod",
        "libopus",
        "libvpx-vp9",
        "setsar",
        "yadif",
        "ass",
        "matroska",
        "opus",
        "srt",
        "webm",
    ):
        assert name in checked
    assert report["encoder:ass"] is True


def test_failed_capability_listing_is_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "_listing", lambda *args: None)

    report = cli._capability_report("ffmpeg", 1)
    features = cli._feature_report(report)

    assert report
    assert set(report.values()) == {None}
    assert set(features.values()) == {None}


def test_doctor_required_group_controls_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {"ok": True, "status": "ready", "path": "tool"},
    )
    monkeypatch.setattr(cli, "_capability_report", lambda *args: {})
    monkeypatch.setattr(
        cli,
        "_feature_report",
        lambda capabilities: {"web-video": False},
    )

    assert cli.main(["doctor", "--require", "web-video"]) == 3
    assert "Required group: web-video (limited)" in capsys.readouterr().out


def test_doctor_without_requirement_reports_null_state(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {"ok": True, "status": "ready", "path": "tool"},
    )
    monkeypatch.setattr(cli, "_capability_report", lambda *args: {})

    assert cli.main(["doctor", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["required_group"] is None
    assert report["required_ready"] is None
    assert report["required_command"] is None
    assert report["command_ready"] is None


def test_doctor_required_command_checks_exact_capabilities(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {"ok": True, "status": "ready", "path": "tool"},
    )
    monkeypatch.setattr(
        cli,
        "_capability_report",
        lambda *args: {
            "encoder:aac": True,
            "encoder:libx264": True,
            "filter:scale": False,
            "muxer:mp4": True,
        },
    )

    assert cli.main(["doctor", "--command", "resize", "--json"]) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["required_command"] == "resize"
    assert report["command_ready"] is False
    assert report["command_requirements"] == [
        "encoder:aac",
        "encoder:libx264",
        "filter:scale",
        "muxer:mp4",
    ]


def test_doctor_command_accepts_shortcut_aliases(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {"ok": True, "status": "ready", "path": "tool"},
    )
    monkeypatch.setattr(
        cli,
        "_capability_report",
        lambda *args: {
            "encoder:aac": True,
            "encoder:libx264": True,
            "filter:scale": True,
            "muxer:mp4": True,
        },
    )

    assert cli.main(["doctor", "--command", "scale", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["required_command"] == "resize"
    assert report["command_ready"] is True


def test_doctor_rejects_two_requirement_modes() -> None:
    with pytest.raises(SystemExit) as raised:
        cli.main(
            [
                "doctor",
                "--require",
                "web-video",
                "--command",
                "transcode",
            ]
        )

    assert raised.value.code == 2


def test_doctor_smoke_test_is_reported(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda executable, *args: {
            "ok": True,
            "status": "ready",
            "path": executable,
        },
    )
    monkeypatch.setattr(cli, "_capability_report", lambda *args: {})
    monkeypatch.setattr(
        cli,
        "_smoke_report",
        lambda *args: {
            "ok": True,
            "status": "ready",
            "reason": None,
            "video": {"codec_name": "mpeg4", "width": 16, "height": 16},
        },
    )

    assert cli.main(["doctor", "--smoke-test", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["smoke_test"] == {
        "ok": True,
        "status": "ready",
        "reason": None,
        "video": {"codec_name": "mpeg4", "width": 16, "height": 16},
    }


def test_doctor_smoke_failure_controls_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda executable, *args: {
            "ok": True,
            "status": "ready",
            "path": executable,
        },
    )
    monkeypatch.setattr(cli, "_capability_report", lambda *args: {})
    monkeypatch.setattr(
        cli,
        "_smoke_report",
        lambda *args: {
            "ok": False,
            "status": "encode-failed",
            "reason": "Encoder stopped",
            "video": None,
        },
    )

    assert cli.main(["doctor", "--smoke-test"]) == 3
    output = capsys.readouterr().out
    assert "Smoke test: encode-failed" in output
    assert "reason: Encoder stopped" in output


def test_smoke_report_encodes_then_probes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []
    results = iter(
        (
            subprocess.CompletedProcess((), 0, "", ""),
            subprocess.CompletedProcess(
                (),
                0,
                json.dumps(
                    {"streams": [{"codec_name": "mpeg4", "width": 16, "height": 16}]}
                ),
                "",
            ),
        )
    )

    def run(
        argv: tuple[str, ...], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        del kwargs
        calls.append(argv)
        return next(results)

    monkeypatch.setattr(cli, "_run_captured_process", run)

    report = cli._smoke_report("custom-ffmpeg", "custom-ffprobe", 2)

    assert report["ok"] is True
    assert calls[0][0] == "custom-ffmpeg"
    assert "lavfi" in calls[0]
    assert calls[1][0] == "custom-ffprobe"
    assert calls[0][-1] == calls[1][-1]


def test_smoke_report_bounds_encode_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        del args, kwargs
        raise subprocess.TimeoutExpired("ffmpeg", 2)

    monkeypatch.setattr(cli, "_run_captured_process", run)

    report = cli._smoke_report("ffmpeg", "ffprobe", 2)

    assert report["ok"] is False
    assert report["status"] == "encode-timeout"
    assert report["reason"] == "Encode exceeded 2 seconds"


def test_captured_process_stops_tree_on_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Process:
        returncode = None

        def communicate(self, *, timeout: float) -> tuple[str, str]:
            raise subprocess.TimeoutExpired("ffmpeg", timeout)

    process = Process()
    stopped: list[tuple[object, float]] = []
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)

    def stop(item: object, grace: float) -> bool:
        stopped.append((item, grace))
        return True

    monkeypatch.setattr(cli, "stop_process_tree", stop)

    with pytest.raises(subprocess.TimeoutExpired):
        cli._run_captured_process(("ffmpeg", "-version"), timeout=3)

    assert stopped == [(process, 2.0)]


@pytest.mark.integration
def test_doctor_smoke_test_with_local_tools(
    capsys: pytest.CaptureFixture[str],
) -> None:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("FFmpeg and FFprobe are not installed")

    assert cli.main(["doctor", "--smoke-test", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["smoke_test"]["status"] == "ready"
    assert report["smoke_test"]["video"]["width"] == 16


def test_setup_ready_is_read_only(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {
            "ok": True,
            "status": "ready",
            "path": "tool",
            "version": "tool 1.0",
        },
    )
    monkeypatch.setattr(cli, "_detect_installer", lambda: None)

    assert cli.main(["setup"]) == 0
    output = capsys.readouterr().out
    assert "FFmpeg and FFprobe are ready" in output
    assert "No changes were made" in output


def test_setup_checks_custom_tool_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checked: list[str] = []

    def tool_report(
        executable: str,
        timeout: float,
        expected_tool: str,
    ) -> dict[str, object]:
        del timeout, expected_tool
        checked.append(executable)
        return {"ok": True, "status": "ready", "path": executable}

    monkeypatch.setattr(cli, "_tool_report", tool_report)
    monkeypatch.setattr(cli, "_detect_installer", lambda: None)

    assert (
        cli.main(
            [
                "setup",
                "--ffmpeg",
                "C:/media/ffmpeg.exe",
                "--ffprobe",
                "C:/media/ffprobe.exe",
            ]
        )
        == 0
    )
    assert checked == ["C:/media/ffmpeg.exe", "C:/media/ffprobe.exe"]


def test_setup_missing_prints_exact_suggestion(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {
            "ok": False,
            "status": "missing",
            "path": None,
            "version": None,
        },
    )
    monkeypatch.setattr(
        cli,
        "_detect_installer",
        lambda: cli._Installer(
            "winget",
            (("winget", "install", "--id", "Gyan.FFmpeg", "-e"),),
            "Install the exact package.",
        ),
    )

    assert cli.main(["setup"]) == 3
    output = capsys.readouterr().out
    assert "suggested: winget install --id Gyan.FFmpeg -e" in output
    assert "Add --install" in output


def test_setup_install_yes_runs_fixed_argv(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    checks = iter((False, False, True, True))
    calls: list[tuple[tuple[str, ...], float]] = []

    def tool_report(*args: object) -> dict[str, object]:
        ready = next(checks)
        return {
            "ok": ready,
            "status": "ready" if ready else "missing",
            "path": "tool" if ready else None,
            "version": "tool 1.0" if ready else None,
        }

    def run(
        command: tuple[str, ...],
        timeout: float,
    ) -> int:
        calls.append((command, timeout))
        return 0

    monkeypatch.setattr(cli, "_tool_report", tool_report)
    monkeypatch.setattr(
        cli,
        "_detect_installer",
        lambda: cli._Installer(
            "test-manager",
            (("manager", "install", "ffmpeg"),),
            "Test package source.",
        ),
    )
    monkeypatch.setattr(cli, "_run_installer_command", run)

    assert cli.main(["setup", "--install", "--yes"]) == 0
    assert calls == [(("manager", "install", "ffmpeg"), 600.0)]
    assert "FFmpeg and FFprobe are ready" in capsys.readouterr().out


def test_setup_install_needs_yes_outside_a_tty(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {
            "ok": False,
            "status": "missing",
            "path": None,
            "version": None,
        },
    )
    monkeypatch.setattr(
        cli,
        "_detect_installer",
        lambda: cli._Installer(
            "manager",
            (("manager", "install", "ffmpeg"),),
            "Test package source.",
        ),
    )
    monkeypatch.setattr(sys, "stdin", StringIO())

    assert cli.main(["setup", "--install"]) == 2
    assert "requires --yes" in capsys.readouterr().err


def test_setup_prompt_eof_cancels_installation(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class EmptyTty(StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {"ok": False, "status": "missing", "path": None},
    )
    monkeypatch.setattr(
        cli,
        "_detect_installer",
        lambda: cli._Installer(
            "manager",
            (("manager", "install", "ffmpeg"),),
            "Test package source.",
        ),
    )
    monkeypatch.setattr(sys, "stdin", EmptyTty())

    assert cli.main(["setup", "--install"]) == 3
    assert "Installation cancelled" in capsys.readouterr().out


def test_setup_install_failure_returns_eight(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {
            "ok": False,
            "status": "missing",
            "path": None,
            "version": None,
        },
    )
    monkeypatch.setattr(
        cli,
        "_detect_installer",
        lambda: cli._Installer(
            "manager",
            (("manager", "install", "ffmpeg"),),
            "Test package source.",
        ),
    )
    monkeypatch.setattr(cli, "_run_installer_command", lambda *args: 5)

    assert cli.main(["setup", "--install", "--yes"]) == 8
    assert "FMG304" in capsys.readouterr().err


def test_setup_install_timeout_returns_eight(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {"ok": False, "status": "missing", "path": None},
    )
    monkeypatch.setattr(
        cli,
        "_detect_installer",
        lambda: cli._Installer(
            "manager",
            (("manager", "install", "ffmpeg"),),
            "Test package source.",
        ),
    )

    def time_out(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise subprocess.TimeoutExpired(("manager", "install", "ffmpeg"), 2.0)

    monkeypatch.setattr(cli, "_run_installer_command", time_out)

    assert cli.main(["setup", "--install", "--yes", "--install-timeout", "2"]) == 8
    output = capsys.readouterr().err
    assert "timed out after 2 seconds" in output
    assert "FMG304" in output


def test_installer_command_starts_a_process_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class Process:
        def wait(self, timeout: float | None = None) -> int:
            captured["timeout"] = timeout
            return 0

    def start(*args: object, **kwargs: object) -> Process:
        captured["args"] = args
        captured["kwargs"] = kwargs
        return Process()

    monkeypatch.setattr(subprocess, "Popen", start)
    monkeypatch.setattr(
        cli,
        "popen_group_options",
        lambda: {"start_new_session": True},
    )

    assert cli._run_installer_command(("manager", "install"), 12) == 0
    assert captured["args"] == (("manager", "install"),)
    assert captured["kwargs"] == {
        "shell": False,
        "start_new_session": True,
    }
    assert captured["timeout"] == 12


def test_installer_timeout_stops_descendants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped: list[tuple[object, float]] = []

    class Process:
        def wait(self, timeout: float | None = None) -> int:
            assert timeout is not None
            raise subprocess.TimeoutExpired("manager", timeout)

    process = Process()
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)

    def stop_tree(value: object, grace: float) -> bool:
        stopped.append((value, grace))
        return True

    monkeypatch.setattr(
        cli,
        "stop_process_tree",
        stop_tree,
    )

    with pytest.raises(subprocess.TimeoutExpired):
        cli._run_installer_command(("manager", "install"), 10)

    assert stopped == [(process, 2.0)]


def test_setup_json_describes_state_without_changes(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli,
        "_tool_report",
        lambda *args: {
            "ok": False,
            "status": "missing",
            "path": None,
            "version": None,
        },
    )
    monkeypatch.setattr(cli, "_detect_installer", lambda: None)

    assert cli.main(["setup", "--json"]) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["schema_version"] == 1
    assert report["changed"] is False
    assert report["installer"] is None


def test_setup_rejects_install_only_flags(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["setup", "--yes"]) == 2
    assert "--yes requires --install" in capsys.readouterr().err

    assert cli.main(["setup", "--install", "--json"]) == 2
    assert "--json cannot be combined" in capsys.readouterr().err


def test_setup_rejects_install_with_custom_tool_paths(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = cli.main(
        [
            "setup",
            "--install",
            "--ffmpeg",
            "C:/tools/ffmpeg.exe",
            "--ffprobe",
            "C:/tools/ffprobe.exe",
        ]
    )

    assert code == 2
    assert "cannot be combined with custom tool paths" in capsys.readouterr().err


def test_windows_installer_uses_exact_winget_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(platform, "system", lambda: "Windows")
    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: f"C:/tools/{name}.exe" if name == "winget" else None,
    )

    installer = cli._detect_installer()

    assert installer is not None
    assert installer.manager == "winget"
    assert installer.commands[0][:7] == (
        "winget",
        "install",
        "--id",
        "Gyan.FFmpeg",
        "-e",
        "--source",
        "winget",
    )


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (PermissionError(), "permission-denied"),
        (subprocess.TimeoutExpired("ffmpeg", 1), "timeout"),
        (OSError(), "unusable"),
    ],
)
def test_tool_report_describes_start_failures(
    failure: OSError | subprocess.TimeoutExpired,
    status: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda executable: "tool")

    def fail(*args: object, **kwargs: object) -> None:
        raise failure

    monkeypatch.setattr(subprocess, "run", fail)

    assert cli._tool_report("ffmpeg", 1)["status"] == status


def test_tool_report_keeps_failure_code_and_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda executable: "tool")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0],
            2,
            stdout="",
            stderr="configuration rejected\n",
        ),
    )

    report = cli._tool_report("ffmpeg", 1)

    assert report["status"] == "failed"
    assert report["returncode"] == 2
    assert report["reason"] == "configuration rejected"


@pytest.mark.parametrize("expected_tool", ["ffmpeg", "ffprobe"])
def test_tool_report_rejects_a_different_ffmpeg_program(
    monkeypatch: pytest.MonkeyPatch,
    expected_tool: str,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda executable: "ffplay")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0],
            0,
            stdout="ffplay version 7.1\n",
            stderr="",
        ),
    )

    report = cli._tool_report("ffplay", 1, expected_tool)

    assert report["ok"] is False
    assert report["status"] == "wrong-tool"
    assert report["reason"] == f"Expected {expected_tool} version output"


def test_error_catalog_lists_and_explains_identifiers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["errors"]) == 0
    listed = capsys.readouterr().out
    assert "FMG300  FFmpeg missing" in listed
    assert "FMG700  Job timed out" in listed

    assert cli.main(["explain-error", "fmg610"]) == 0
    explained = capsys.readouterr().out
    assert "FMG610: Encoder missing" in explained
    assert "Cause:" in explained
    assert "Try:" in explained


@pytest.mark.parametrize(
    ("stderr", "error_id"),
    [
        ("Unknown encoder 'madeup'", "FMG610"),
        ("Unknown decoder 'madeup'", "FMG611"),
        ("No such filter: madeup", "FMG612"),
        ("Permission denied", "FMG620"),
        ("No space left on device", "FMG621"),
        ("HTTP error 403 Forbidden", "FMG630"),
        ("Invalid argument", "FMG600"),
    ],
)
def test_execution_errors_get_specific_identifiers(
    stderr: str,
    error_id: str,
) -> None:
    assert cli._execution_error_id(stderr) == error_id


def test_execution_error_output_is_bounded(
    capsys: pytest.CaptureFixture[str],
) -> None:
    error = ExecutionError(
        "failed",
        returncode=1,
        stderr="x" * 2_000,
        command="ffmpeg",
    )

    assert cli._execution_error(error) == 6
    output = capsys.readouterr().err
    assert len(output) < 700


def test_execution_error_prefers_the_causal_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    error = ExecutionError(
        "failed",
        returncode=1,
        stderr="Unknown encoder 'madeup'\nNothing was written into output file",
        command="ffmpeg",
    )

    assert cli._execution_error(error) == 6
    output = capsys.readouterr().err
    assert "Reason: Unknown encoder 'madeup'" in output
    assert "Reason: Nothing was written" not in output
    assert "A partial output may remain" in output


def test_progress_completion_is_printed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    progress = Progress(
        frame=50,
        fps=25.0,
        output_time=timedelta(seconds=2),
        total_size=1024,
        speed=1.5,
        percent=100.0,
        state="end",
        raw=(),
    )

    cli._show_progress(progress)

    assert (
        capsys.readouterr().err == "Progress: 100.0% time=0:00:02 speed=1.5x frame=50\n"
    )


def test_progress_printer_closes_an_open_tty_line() -> None:
    class TtyBuffer(StringIO):
        def isatty(self) -> bool:
            return True

    stream = TtyBuffer()
    printer = cli._ProgressPrinter(stream)
    progress = Progress(None, None, None, None, 1.0, None, "continue", ())

    printer(progress)
    printer.close()

    assert stream.getvalue() == "Progress: speed=1x\r\n"


def test_examples_are_ready_to_edit(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["examples"]) == 0
    output = capsys.readouterr().out
    assert "flowmpeg cut" in output
    assert "flowmpeg doctor" in output
    assert output.count("flowmpeg ") >= 50


def test_example_catalog_parses_every_command() -> None:
    parser = cli.build_parser()

    for example in cli._EXAMPLES:
        args = parser.parse_args(shlex.split(example.command)[1:])
        assert callable(args.handler), example.command


def test_example_categories_match_the_command_catalog() -> None:
    commands = {
        name: spec for spec in COMMAND_CATALOG for name in (spec.name, *spec.aliases)
    }

    for example in cli._EXAMPLES:
        command = shlex.split(example.command)[1]
        assert commands[command].category == example.category, example.command


def test_examples_cover_every_catalog_command() -> None:
    commands = {
        name: spec for spec in COMMAND_CATALOG for name in (spec.name, *spec.aliases)
    }
    covered = {
        commands[shlex.split(example.command)[1]].name for example in cli._EXAMPLES
    }

    assert {spec.name for spec in COMMAND_CATALOG} <= covered


def test_editing_examples_build_dry_run_plans(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    for example in cli._EXAMPLES:
        values = shlex.split(example.command)[1:]
        args = parser.parse_args(values)
        if args.handler is not cli._run_media:
            continue
        assert cli.main([*values, "--dry-run"]) == 0, example.command
        assert capsys.readouterr().out.startswith("ffmpeg "), example.command


def test_examples_filter_by_category_and_search(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["examples", "--category", "images", "--search", "wave"]) == 0
    output = capsys.readouterr().out
    assert "flowmpeg waveform" in output
    assert "flowmpeg cut" not in output


def test_examples_filter_by_use_case_tag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["examples", "--tag", "privacy"]) == 0
    output = capsys.readouterr().out

    assert "flowmpeg mute" in output
    assert "flowmpeg privacy-blur" in output
    assert "flowmpeg convert" not in output


def test_examples_report_an_empty_search(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["examples", "--search", "not-a-real-command"]) == 2
    assert "no examples matched" in capsys.readouterr().err


def test_examples_json_keeps_active_filters(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        cli.main(["examples", "--category", "images", "--search", "wave", "--json"])
        == 0
    )
    report = json.loads(capsys.readouterr().out)

    assert report["schema_version"] == 1
    assert report["examples"] == [
        {
            "category": "images",
            "command": "flowmpeg waveform song.mp3 -o waveform.png",
            "tags": ["creator"],
        }
    ]


def test_commands_are_grouped_by_task(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["commands"]) == 0
    output = capsys.readouterr().out
    assert "VIDEO (" in output
    assert "AUDIO (" in output
    assert "transcode (convert):" in output
    assert "crossfade-audio (crossfade):" in output


def test_commands_filter_one_task_category(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["commands", "--category", "images"]) == 0
    output = capsys.readouterr().out
    assert "IMAGES (" in output
    assert "make-gif (gif):" in output
    assert "VIDEO (" not in output


def test_commands_filter_by_use_case_tag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["commands", "--tag", "privacy"]) == 0
    output = capsys.readouterr().out

    assert "remove-audio" in output
    assert "blur-region" in output
    assert "transcode" not in output


def test_commands_report_empty_category_and_tag_pair(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["commands", "--category", "help", "--tag", "privacy"]) == 2
    assert "no commands matched" in capsys.readouterr().err


def test_commands_json_exposes_discovery_fields(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["commands", "--category", "subtitles", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["schema_version"] == 1
    data = report["commands"]
    assert {item["name"] for item in data} == {
        "extract-subtitles",
        "add-subtitles",
        "burn-subtitles",
        "remove-subtitles",
    }
    assert data[0]["category"] == "subtitles"
    assert data[0]["tags"] == ["accessibility", "archive", "copy"]
    assert "input_kind" in data[0]
    assert "capability_group" in data[0]
    assert "requirements" in data[0]


def test_no_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([]) == 0
    assert "usage: flowmpeg" in capsys.readouterr().out


def test_long_options_cannot_be_abbreviated() -> None:
    with pytest.raises(SystemExit) as raised:
        cli.main(["transcode", "in.mov", "-o", "out.mp4", "--overw"])
    assert raised.value.code == 2


@pytest.mark.parametrize(
    "arguments",
    [
        ["mute", "in.mp4", "-o", "out.mp4", "--timeout", "nan"],
        ["mute", "in.mp4", "-o", "out.mp4", "--expected-duration", "inf"],
        ["trim", "in.mp4", "--start", "-inf", "-o", "out.mp4"],
        ["watermark", "in.mp4", "mark.png", "--opacity", "nan", "-o", "out.mp4"],
    ],
)
def test_nonfinite_numbers_are_rejected(arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        cli.main(arguments)
    assert raised.value.code == 2


def test_negative_crop_coordinates_are_rejected() -> None:
    with pytest.raises(SystemExit) as raised:
        cli.main(
            [
                "crop",
                "in.mp4",
                "--width",
                "320",
                "--height",
                "180",
                "--x",
                "-1",
                "-o",
                "out.mp4",
            ]
        )
    assert raised.value.code == 2


def test_windows_display_quotes_cmd_metacharacters() -> None:
    command = diagnostics._windows_display_argv(
        ("ffmpeg", "layout=0_0|w0_0", "(PTS-STARTPTS)/2", "plain")
    )

    assert command == 'ffmpeg "layout=0_0|w0_0" "(PTS-STARTPTS)/2" plain'


def test_console_entry_point_is_installed() -> None:
    matches = [
        item
        for item in entry_points(group="console_scripts")
        if item.name == "flowmpeg"
    ]
    assert len(matches) == 1
    assert matches[0].value == "flowmpeg.cli:main"


def test_module_entry_point_runs() -> None:
    completed = subprocess.run(
        (sys.executable, "-m", "flowmpeg", "--version"),
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0
    assert completed.stdout == f"flowmpeg {__version__}\n"


def test_console_program_runs() -> None:
    executable = shutil.which("flowmpeg")
    assert executable is not None
    completed = subprocess.run(
        (executable, "--version"),
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0
    assert completed.stdout == f"flowmpeg {__version__}\n"


def _media_info() -> MediaInfo:
    return MediaInfo(
        FormatInfo(
            filename="https://example-user:REDACT_ME@example.com/movie.mp4",
            format_name="mov,mp4,m4a,3gp,3g2,mj2",
            format_long_name="QuickTime / MOV",
            duration=12.5,
            size=1_048_576,
            bit_rate=671_088,
        ),
        (
            VideoStreamInfo(
                index=0,
                codec_type="video",
                codec_name="h264",
                codec_long_name="H.264",
                duration=12.5,
                time_base=None,
                width=1920,
                height=1080,
                pixel_format="yuv420p",
            ),
            AudioStreamInfo(
                index=1,
                codec_type="audio",
                codec_name="aac",
                codec_long_name="AAC",
                duration=12.5,
                time_base=None,
                sample_rate=48_000,
                channels=2,
                channel_layout="stereo",
            ),
        ),
    )


def _comparison() -> MediaComparison:
    before = MediaSummary(
        "before.mp4",
        1_000,
        10.0,
        800_000,
        "h264",
        "aac",
        1920,
        1080,
        30.0,
        1,
        1,
        1,
    )
    after = MediaSummary(
        "after.mp4",
        600,
        9.5,
        500_000,
        "hevc",
        "aac",
        1280,
        720,
        24.0,
        1,
        1,
        0,
    )
    return MediaComparison(before, after, -400, -40.0, -0.5)


def _quality() -> QualityReport:
    return QualityReport(
        "reference.mp4",
        "candidate.mp4",
        0,
        0,
        1920,
        1080,
        None,
        None,
        PsnrScore(
            42.7,
            40.1,
            float("inf"),
            (QualityComponent("y", 42.1),),
        ),
        SsimScore(
            0.993,
            21.549,
            (QualityComponent("y", 0.991, 20.457),),
        ),
        VmafScore(98.714706),
        1.25,
    )


def _loudness() -> LoudnessMeasurement:
    return LoudnessMeasurement(
        source="episode.wav",
        track=0,
        integrated_lufs=-18.4,
        true_peak_dbfs=-2.1,
        loudness_range_lu=3.2,
        threshold_lufs=-28.5,
        target_offset_lu=0.1,
        target_integrated_lufs=-16,
        target_true_peak_dbfs=-1.5,
        target_loudness_range_lu=11,
    )


def _silence() -> SilenceReport:
    return SilenceReport(
        source="interview.wav",
        track=0,
        noise_db=-40,
        minimum_duration=0.5,
        intervals=(
            SilenceInterval(0, 0.72, 0.72),
            SilenceInterval(5.25, 7.5, 2.25),
        ),
    )


def _black() -> BlackReport:
    return BlackReport(
        source="tape.mp4",
        track=0,
        picture_ratio=0.98,
        pixel_threshold=0.1,
        minimum_duration=0.5,
        intervals=(
            BlackInterval(0, 0.7, 0.7),
            BlackInterval(5.2, 7.4, 2.2),
        ),
    )


def _scenes() -> SceneReport:
    return SceneReport(
        source="interview.mp4",
        track=0,
        threshold=0.35,
        changes=(
            SceneChange(2, 0.4),
            SceneChange(8.5, 0.91),
        ),
    )


def _crop_report() -> CropReport:
    return CropReport(
        source="letterboxed.mp4",
        track=0,
        limit=24,
        round_to=2,
        skip_frames=2,
        start=0,
        duration=20,
        sample_count=4,
        candidates=(
            CropCandidate(120, 100, 20, 10, 3),
            CropCandidate(118, 100, 22, 10, 1),
        ),
    )
