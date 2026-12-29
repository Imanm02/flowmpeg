"""Check fixed grid cells in displayed, square-pixel coordinates."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from flowmpeg import probe, shortcuts


def test_grid_fits_each_display_shape_before_stacking() -> None:
    plan = shortcuts.grid(
        ("left.mkv", "right.mkv"),
        "grid.mp4",
        columns=2,
        cell_width=64,
        cell_height=48,
    )
    assert plan.filter_graph() == (
        "[0:v:0]scale=w=max(2\\,trunc(min(64\\,48*dar)/2)*2):"
        "h=max(2\\,trunc(min(48\\,64/dar)/2)*2)[v0];"
        "[v0]setsar=1[v1];"
        "[v1]pad=w=64:h=48:x=(ow-iw)/2:y=(oh-ih)/2:color=black[v2];"
        "[1:v:0]scale=w=max(2\\,trunc(min(64\\,48*dar)/2)*2):"
        "h=max(2\\,trunc(min(48\\,64/dar)/2)*2)[v3];"
        "[v3]setsar=1[v4];"
        "[v4]pad=w=64:h=48:x=(ow-iw)/2:y=(oh-ih)/2:color=black[v5];"
        "[v2][v5]xstack=inputs=2:layout=0_0|w0_0:fill=black:shortest=1[v6]"
    )


def test_grid_none_gap_fill_still_uses_valid_cell_padding() -> None:
    graph = shortcuts.grid(("left.mkv", "right.mkv"), "grid.mp4", fill="none")
    text = graph.filter_graph()
    assert text is not None
    assert text.count(":color=black") == 2
    assert ":fill=none:" in text


@pytest.mark.integration
@pytest.mark.parametrize("anamorphic_first", [True, False])
@pytest.mark.parametrize("fill", ["black", "none"])
def test_real_mixed_sar_grid_keeps_each_cell_geometry(
    tmp_path: Path, anamorphic_first: bool, fill: str
) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    wide, square = tmp_path / "wide-pixels.mkv", tmp_path / "square-pixels.mkv"
    for path, sar in ((wide, "2/1"), (square, "1/1")):
        subprocess.run(
            (
                ffmpeg,
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=white:s=64x48:r=5:d=0.4,setsar={sar}",
                "-c:v",
                "ffv1",
                str(path),
            ),
            check=True,
            capture_output=True,
            timeout=15,
        )
    target = tmp_path / "grid.mp4"
    sources = (wide, square) if anamorphic_first else (square, wide)
    shortcuts.grid(
        sources,
        target,
        columns=2,
        cell_width=64,
        cell_height=48,
        fill=fill,
    ).run(ffmpeg=ffmpeg, timeout=15)
    stream = probe(target, ffprobe=ffprobe).video_streams[0]
    assert (stream.width, stream.height) == (128, 48)
    assert stream.sample_aspect_ratio is not None
    assert float(stream.sample_aspect_ratio) == 1
    frame = subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(target),
            "-frames:v",
            "1",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
            "pipe:1",
        ),
        check=True,
        capture_output=True,
        timeout=15,
    ).stdout
    assert len(frame) == 128 * 48
    heights = []
    for column in (32, 96):
        active = [row for row in range(48) if frame[row * 128 + column] > 128]
        heights.append(len(active))
        assert abs(active[0] - (47 - active[-1])) <= 2
    # A 64x48 image with 2:1 pixels displays twice as wide, so it fits at 64x24.
    assert heights == ([24, 48] if anamorphic_first else [48, 24])
    assert sum(frame[24 * 128 + column] > 128 for column in range(128)) == 128
