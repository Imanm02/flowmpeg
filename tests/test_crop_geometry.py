from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from flowmpeg import GraphError, input, output, probe
from flowmpeg.recipes.video import crop_video


def test_crop_defaults_to_exact_geometry_and_allows_chroma_alignment() -> None:
    for exact in (True, False):
        stream = crop_video(
            input("source.mkv").video(), width=31, height=33, x=1, y=1, exact=exact
        )
        assert output(stream, to="crop.mkv").filter_graph() == (
            f"[0:v:0]crop=w=31:h=33:x=1:y=1:exact={int(exact)}[v0]"
        )
    with pytest.raises(GraphError, match="Boolean"):
        crop_video(input("source.mkv").video(), width=31, height=33, exact=1)  # type: ignore[arg-type]


@pytest.mark.integration
@pytest.mark.parametrize("exact", [True, False])
def test_real_subsampled_crop_preserves_requested_pixels(
    tmp_path: Path, exact: bool
) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source, target = tmp_path / "source.mkv", tmp_path / "crop.mkv"
    subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "nullsrc=s=64x64,geq=lum='X+2*Y':cb=128:cr=128,format=yuv420p",
            "-frames:v",
            "1",
            "-c:v",
            "ffv1",
            str(source),
        ),
        capture_output=True,
        check=True,
        timeout=15,
    )
    output(
        crop_video(input(source).video(), width=31, height=33, x=1, y=1, exact=exact),
        to=target,
        args=("-c:v", "ffv1"),
    ).run(ffmpeg=ffmpeg, timeout=15)
    width, height, origin = (31, 33, 1) if exact else (30, 32, 0)
    video = probe(target, ffprobe=ffprobe).video_streams[0]
    assert (video.width, video.height) == (width, height)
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
            "yuv420p",
            "-f",
            "rawvideo",
            "pipe:1",
        ),
        capture_output=True,
        check=True,
        timeout=15,
    ).stdout
    assert frame[: width * height] == bytes(
        x + origin + 2 * (y + origin) for y in range(height) for x in range(width)
    )
