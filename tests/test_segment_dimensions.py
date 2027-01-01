from __future__ import annotations

import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from flowmpeg import probe
from flowmpeg.artifacts import dash_package, hls_package
from flowmpeg.catalog import command_spec
from flowmpeg.cli import _FEATURE_REQUIREMENTS


@pytest.mark.parametrize("factory", [hls_package, dash_package])
def test_single_segment_plan_requires_even_video_dimensions(factory: Any) -> None:
    graph = factory("screen-capture.mkv", "delivery").plan().filter_graph()
    assert graph is not None
    assert "scale=w=if(lt(iw\\,2)+lt(ih\\,2)\\,iw*2\\,trunc(iw/2)*2)" in graph
    assert ":h=if(lt(iw\\,2)+lt(ih\\,2)\\,ih*2\\,trunc(ih/2)*2)" in graph


@pytest.mark.parametrize("command", ["hls", "dash"])
def test_segment_capability_checks_cover_dimension_normalization(command: str) -> None:
    spec = command_spec(command)
    assert spec is not None
    assert "filter:scale" in spec.requirements
    assert "filter:scale" in _FEATURE_REQUIREMENTS["segmented-video"]


@pytest.mark.integration
@pytest.mark.parametrize("factory", [hls_package, dash_package])
@pytest.mark.parametrize(
    ("width", "height", "sar"),
    [
        (63, 47, 1),
        (64, 47, 1),
        (63, 48, 2),
        (64, 48, 2),
        (1365, 767, 1),
        (1, 3, 1),
        (3, 1, 1),
        (1, 3, 2),
    ],
)
def test_segment_packages_normalize_stored_grid_and_keep_display_aspect(
    tmp_path: Path,
    factory: Any,
    width: int,
    height: int,
    sar: int,
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    tiny = min(width, height) == 1
    source = tmp_path / ("thin-grid.nut" if tiny else "screen-capture.mkv")
    generated = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size={width}x{height}:rate=5:duration=1",
            "-vf",
            f"setsar={sar}",
            "-c:v",
            "rawvideo" if tiny else "ffv1",
            "-pix_fmt",
            "rgb24" if tiny else "yuv444p",
            str(source),
        ],
        capture_output=True,
        timeout=10,
    )
    assert generated.returncode == 0, generated.stderr.decode(errors="replace")
    original = probe(source, ffprobe=ffprobe, timeout=10).video_streams[0]
    assert original.sample_aspect_ratio is not None
    assert float(original.sample_aspect_ratio) == sar
    target = tmp_path / "delivery"
    result = factory(source, target, include_audio=False, segment_duration=1).run(
        ffmpeg=ffmpeg, timeout=20
    )
    video = probe(result.manifest, ffprobe=ffprobe, timeout=10).video_streams[0]

    expected = (width * 2, height * 2) if tiny else (width // 2 * 2, height // 2 * 2)
    assert (video.width, video.height) == expected
    assert video.width is not None and video.height is not None
    assert video.sample_aspect_ratio is not None
    display_ratio = Fraction(video.width, video.height) * Fraction(
        video.sample_aspect_ratio.numerator, video.sample_aspect_ratio.denominator
    )
    expected_ratio = Fraction(width * sar, height)
    if (width, height) == (1365, 767):
        assert float(display_ratio) == pytest.approx(float(expected_ratio), rel=1e-6)
    else:
        assert display_ratio == expected_ratio
    assert video.codec_name == "h264"
    assert video.pixel_format == "yuv420p"
    assert (target / ".flowmpeg-artifacts.json").is_file()
    assert Path(result.manifest).is_file()
    assert result.encoding.outputs == (result.manifest,)
