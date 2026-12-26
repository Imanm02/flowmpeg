from __future__ import annotations

from pathlib import Path
from typing import NoReturn

import pytest

from flowmpeg import shrink_hdr, shrink_to_size
from flowmpeg.cli import main
from flowmpeg.hdr import HdrPolicy


def test_target_size_preview_includes_fixed_and_requested_settings() -> None:
    text = shrink_to_size(
        "missing.mov",
        "out.mp4",
        target_bytes=24_000_000,
        max_height=1080,
        fps=24,
        audio_kbps=64,
        overwrite=True,
    ).explain("custom-ffmpeg")

    for detail in (
        "Source: missing.mov",
        "Target: at most 24000000 bytes",
        "FFmpeg: custom-ffmpeg",
        "H.264 (libx264), yuv420p",
        "two-pass bitrate, preset medium; CRF is not used",
        "cap height at 1080 px, no upscaling, even dimensions",
        "Frame rate: 24 fps (fps filter)",
        "first audio track if present, AAC 64 kbit/s",
        "max(5% of target, 65536 bytes)",
        "duration estimate does not trim streams",
        "Pending probe:",
        "final argv",
        "MP4 with faststart",
        "Overwrite: allowed after the size check",
        "Output: out.mp4",
    ):
        assert detail in text


def test_target_size_preview_shows_disabled_audio_and_source_geometry() -> None:
    text = shrink_to_size(
        "missing.mov",
        "out.mp4",
        target_bytes=2_000_000,
        max_height=None,
        include_audio=False,
    ).explain()

    assert "Geometry: source size, no upscaling, even dimensions" in text
    assert "Audio: disabled" in text
    assert "AAC" not in text
    assert "Overwrite: no" in text


@pytest.mark.parametrize("policy", ["preserve", "sdr"])
def test_hdr_preview_describes_only_the_selected_policy(policy: HdrPolicy) -> None:
    text = shrink_hdr(
        "missing.mov",
        "out.mp4",
        policy=policy,
        crf=22,
        preset="slow",
        max_height=1080,
        fps=24,
        include_audio=False,
        overwrite=True,
    ).explain("custom-ffmpeg")

    assert f"Policy: {policy}" in text
    assert "FFmpeg: custom-ffmpeg" in text
    assert "CRF 22, preset slow" in text
    assert "cap height at 1080 px" in text
    assert "Frame rate: 24 fps (fps filter)" in text
    assert "Audio: disabled" in text
    assert "Other tracks: subtitles, extra audio, and data are not selected" in text
    assert "Pending probe: source tags" in text
    assert "Sample up to 64 packets" in text
    assert "Overwrite: allowed after a successful encode" in text
    assert ("HEVC (libx265), yuv420p10le" in text) is (policy == "preserve")
    assert ("Hable tone mapping (desat=2, npl=100)" in text) is (policy == "sdr")
    assert ("Static HDR metadata: pass sampled values" in text) is (
        policy == "preserve"
    )
    assert ("Static HDR metadata: remove after conversion" in text) is (policy == "sdr")


def test_hdr_default_preview_reports_unchanged_timing_and_optional_audio() -> None:
    text = shrink_hdr("missing.mov", "out.mp4", policy="preserve").explain()

    assert "Frame rate: source timing (no fps filter)" in text
    assert "Audio: first audio track if present, AAC 96 kbit/s" in text
    assert "CRF 28, preset medium" in text
    assert "Overwrite: no" in text


@pytest.mark.parametrize("kind", ["size", "hdr"])
def test_compression_preview_redacts_executable_query_credentials(kind: str) -> None:
    workflow = (
        shrink_to_size("missing.mov", "out.mp4", target_bytes=2_000_000)
        if kind == "size"
        else shrink_hdr("missing.mov", "out.mp4", policy="sdr")
    )
    text = workflow.explain("https://example.com/tool?token=private")

    assert "private" not in text
    assert "<redacted>" in text


@pytest.mark.parametrize("kind", ["size", "hdr"])
def test_compression_terminal_preview_reports_execution_controls_without_io(
    kind: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected(*args: object, **kwargs: object) -> NoReturn:
        del args, kwargs
        pytest.fail("A dry run must not start tools or probe media")

    monkeypatch.setattr("flowmpeg.compression.probe", unexpected)
    monkeypatch.setattr("flowmpeg.hdr.probe", unexpected)
    monkeypatch.setattr("flowmpeg.hdr.probe_raw", unexpected)
    monkeypatch.setattr("flowmpeg.hdr.subprocess.Popen", unexpected)
    output = tmp_path / "not-created.mp4"
    specific = (
        ["fit-size", "--target-mb", "24"]
        if kind == "size"
        else ["hdr", "--policy", "sdr"]
    )
    assert (
        main(
            [
                *specific,
                "missing.mov",
                "--dry-run",
                "-o",
                str(output),
                "--max-height",
                "1080",
                "--fps",
                "24",
                "--no-audio",
                "--overwrite",
                "--ffmpeg",
                "custom-ffmpeg",
                "--ffprobe",
                "custom-ffprobe",
                "--probe-timeout",
                "3",
                "--timeout",
                "120",
                "--expected-duration",
                "45",
                "--no-progress",
            ]
        )
        == 0
    )
    text = capsys.readouterr().out

    assert "FFmpeg: custom-ffmpeg" in text
    assert "FFprobe: custom-ffprobe" in text
    assert "Probe timeout: 3 s per lookup, within workflow deadline" in text
    assert "Workflow timeout: 120 s" in text
    assert "Expected duration: 45 s (progress only)" in text
    assert "Progress during run: disabled" in text
    assert "Audio: disabled" in text
    assert "cap height at 1080 px" in text
    assert "Frame rate: 24 fps" in text
    assert not output.exists()
    assert tuple(tmp_path.iterdir()) == ()


@pytest.mark.parametrize("kind", ["size", "hdr"])
def test_compression_terminal_preview_reports_default_execution_controls(
    kind: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    specific = (
        ["fit-size", "--target-mb", "24"]
        if kind == "size"
        else ["hdr", "--policy", "sdr"]
    )
    assert main([*specific, "missing.mov", "--dry-run", "-o", "out.mp4"]) == 0
    text = capsys.readouterr().out

    assert "Workflow timeout: none" in text
    assert "Expected duration: automatic from probed media" in text
    assert "Progress during run: enabled" in text
