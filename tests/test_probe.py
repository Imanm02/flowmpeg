import importlib
import shutil
import subprocess
from math import inf, nan
from pathlib import Path
from typing import cast

import pytest

from flowmpeg import (
    BinaryNotFoundError,
    BinaryUnusableError,
    ProbeError,
    probe,
    probe_raw,
)
from flowmpeg.probe import AudioStreamInfo, Rational, parse_probe_data


def test_parse_probe_data_returns_typed_streams() -> None:
    info = parse_probe_data(
        {
            "format": {
                "filename": "sample.mp4",
                "format_name": "mov,mp4",
                "duration": "2.500000",
                "size": "1000",
                "tags": {"title": "Sample"},
            },
            "streams": [
                {
                    "index": 0,
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1920,
                    "height": 1080,
                    "avg_frame_rate": "30000/1001",
                    "sample_aspect_ratio": "4:3",
                    "time_base": "1/90000",
                },
                {
                    "index": 1,
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "sample_rate": "48000",
                    "channels": 2,
                },
            ],
        }
    )

    assert info.duration == 2.5
    assert info.video_streams[0].width == 1920
    assert info.video_streams[0].average_frame_rate == Rational(30000, 1001)
    assert info.video_streams[0].sample_aspect_ratio == Rational(4, 3)
    assert isinstance(info.audio_streams[0], AudioStreamInfo)
    assert info.audio_streams[0].sample_rate == 48000
    assert info.format is not None
    assert info.format.tags == (("title", "Sample"),)


def test_unknown_stream_fields_remain_optional() -> None:
    info = parse_probe_data(
        {"streams": [{"index": 0, "codec_type": "video", "width": "N/A"}]}
    )

    assert info.format is None
    assert info.video_streams[0].width is None
    assert info.video_streams[0].time_base is None
    assert info.video_streams[0].color_transfer is None
    assert info.video_streams[0].color_primaries is None
    assert info.video_streams[0].color_space is None
    assert info.video_streams[0].color_range is None
    assert info.video_streams[0].rotation is None


@pytest.mark.parametrize("transfer", ["smpte2084", "arib-std-b67", "bt709"])
def test_parse_video_colour_signalling(transfer: str) -> None:
    (video,) = parse_probe_data(
        {
            "streams": [
                {
                    "index": 0,
                    "codec_type": "video",
                    "pix_fmt": "yuv420p10le",
                    "color_primaries": "bt2020",
                    "color_transfer": transfer,
                    "color_space": "bt2020nc",
                    "color_range": "tv",
                }
            ]
        }
    ).video_streams
    assert video.pixel_format == "yuv420p10le"
    assert video.color_primaries == "bt2020"
    assert video.color_transfer == transfer
    assert video.color_space == "bt2020nc"
    assert video.color_range == "tv"


@pytest.mark.parametrize("angle", [-90, 0, 90, 180, 270, 12.5])
def test_display_matrix_rotation_takes_precedence(angle: float) -> None:
    (video,) = parse_probe_data(
        {
            "streams": [
                {
                    "index": 0,
                    "codec_type": "video",
                    "tags": {"rotate": "45"},
                    "side_data_list": [
                        {"side_data_type": "Other data", "rotation": 123},
                        {"side_data_type": "Display Matrix", "rotation": angle},
                    ],
                }
            ]
        }
    ).video_streams
    assert video.rotation == angle


@pytest.mark.parametrize(
    "side_data",
    [
        None,
        {},
        [None],
        ["invalid"],
        [{"side_data_type": "Display Matrix", "rotation": "NaN"}],
    ],
)
def test_legacy_rotation_tag_is_a_fallback(side_data: object) -> None:
    (video,) = parse_probe_data(
        {
            "streams": [
                {
                    "index": 0,
                    "codec_type": "video",
                    "tags": {"rotate": "-90"},
                    "side_data_list": side_data,
                }
            ]
        }
    ).video_streams
    assert video.rotation == -90


def test_invalid_stream_collection_is_rejected() -> None:
    with pytest.raises(ProbeError, match="streams must be a list"):
        parse_probe_data({"streams": {"index": 0}})


@pytest.mark.parametrize(
    "value", [inf, -inf, nan, "Infinity", "-Infinity", "NaN", True]
)
def test_nonfinite_probe_fields_stay_unknown(value: object) -> None:
    info = parse_probe_data(
        {
            "format": {"duration": value, "size": value, "bit_rate": value},
            "streams": [
                {"index": 0, "codec_type": "video", "duration": value, "width": value}
            ],
        }
    )
    assert info.format is not None
    assert info.format.duration is None
    assert info.format.size is None
    assert info.format.bit_rate is None
    assert info.video_streams[0].duration is None
    assert info.video_streams[0].width is None


def test_oversized_probe_duration_stays_unknown() -> None:
    info = parse_probe_data({"format": {"duration": 10**1000}})
    assert info.duration is None


def test_probe_failure_keeps_bounded_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    completed = subprocess.CompletedProcess(
        args=("ffprobe",),
        returncode=1,
        stdout="",
        stderr="first failure\n" + "x" * 9_000,
    )
    monkeypatch.setattr(
        importlib.import_module("flowmpeg.probe"),
        "capture_text",
        lambda *args, **kwargs: completed,
    )

    with pytest.raises(ProbeError) as captured:
        probe_raw("input.mp4")

    assert str(captured.value) == "FFprobe exited with code 1"
    assert len(captured.value.stderr) <= 8_000
    assert captured.value.returncode == 1
    assert captured.value.command.startswith("ffprobe")


def test_probe_failure_redacts_before_bounding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    completed = subprocess.CompletedProcess(
        args=("ffprobe",),
        returncode=1,
        stdout="",
        stderr=("https://media.example/video?token=" + "x" * 9_000 + "hidden-value\n"),
    )
    monkeypatch.setattr(
        importlib.import_module("flowmpeg.probe"),
        "capture_text",
        lambda *args, **kwargs: completed,
    )

    with pytest.raises(ProbeError) as captured:
        probe_raw("input.mp4")

    assert "hidden-value" not in captured.value.stderr
    assert "token=<redacted>" in captured.value.stderr


def test_missing_probe_binary_has_specific_error() -> None:
    with pytest.raises(BinaryNotFoundError, match="was not found"):
        probe("sample.mp4", ffprobe="missing-flowmpeg-ffprobe")


def test_unusable_probe_binary_has_specific_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def deny_start(*args: object, **kwargs: object) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(subprocess, "Popen", deny_start)

    with pytest.raises(BinaryUnusableError, match="could not be started"):
        probe_raw("sample.mp4", ffprobe="blocked-ffprobe")


@pytest.mark.parametrize(
    "timeout",
    [0.0, -1.0, inf, nan, True, "1", 10**1_000],
)
def test_probe_rejects_invalid_timeouts(timeout: object) -> None:
    with pytest.raises(ValueError, match="positive and finite"):
        probe_raw("sample.mp4", timeout=cast(float, timeout))


@pytest.mark.integration
def test_probe_reads_generated_media(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")

    target = tmp_path / "tone.wav"
    subprocess.run(
        (
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.1",
            str(target),
        ),
        check=True,
    )

    info = probe(target, ffprobe=ffprobe)

    assert info.audio_streams[0].sample_rate == 44100
