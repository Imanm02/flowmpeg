"""Check fitted canvas content against the source display aspect ratio."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from flowmpeg import probe, shortcuts


@pytest.mark.integration
@pytest.mark.parametrize(("sar", "content_width"), [("16/15", 120), ("4/5", 90)])
@pytest.mark.parametrize("operation", ["fit", "join", "sheet"])
def test_fitted_anamorphic_content_keeps_its_display_shape(
    tmp_path: Path, sar: str, content_width: int, operation: str
) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source = tmp_path / "non-square-pixels.mkv"
    subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=white:size=80x64:rate=5:duration=0.6,setsar={sar}",
            "-c:v",
            "ffv1",
            str(source),
        ),
        check=True,
        capture_output=True,
        timeout=15,
    )
    target = tmp_path / ("sheet.png" if operation == "sheet" else "canvas.mp4")
    if operation == "fit":
        plan = shortcuts.fit_canvas(
            source, target, width=160, height=90, include_audio=False
        )
    elif operation == "join":
        plan = shortcuts.join_normalized(
            (source, source), target, width=160, height=90, fps=5, include_audio=False
        )
    else:
        plan = shortcuts.contact_sheet(
            source,
            target,
            columns=1,
            rows=1,
            interval=1,
            cell_width=160,
            cell_height=90,
            padding=0,
            margin=0,
        )
    plan.run(ffmpeg=ffmpeg, timeout=15)
    stream = probe(target, ffprobe=ffprobe).video_streams[0]
    assert (stream.width, stream.height) == (160, 90)
    assert stream.sample_aspect_ratio is not None
    assert (
        stream.sample_aspect_ratio.numerator == stream.sample_aspect_ratio.denominator
    )
    raw = subprocess.run(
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
    assert len(raw) == 160 * 90
    active = [column for column in range(160) if raw[45 * 160 + column] > 128]
    assert len(active) == content_width
    # YUV chroma alignment can put one extra pixel on either side of the center.
    assert abs(active[0] - (160 - active[-1] - 1)) <= 2


@pytest.mark.integration
@pytest.mark.parametrize(
    ("operation", "box_width", "box_height"),
    [
        ("crop", 80, 60),
        ("blur", 60, 45),
    ],
)
def test_filled_anamorphic_content_keeps_its_display_shape(
    tmp_path: Path, operation: str, box_width: int, box_height: int
) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source, target = tmp_path / "non-square-box.mkv", tmp_path / "filled.mp4"
    subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:size=80x64:rate=5:duration=0.4,"
            "drawbox=x=20:y=16:w=40:h=32:color=white:t=fill,setsar=16/15",
            "-c:v",
            "ffv1",
            str(source),
        ),
        check=True,
        capture_output=True,
        timeout=15,
    )
    factory = shortcuts.reframe if operation == "crop" else shortcuts.blurred_background
    factory(source, target, width=160, height=90, include_audio=False).run(
        ffmpeg=ffmpeg, timeout=15
    )
    stream = probe(target, ffprobe=ffprobe).video_streams[0]
    assert (stream.width, stream.height) == (160, 90)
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
    assert len(frame) == 160 * 90
    observed_width = sum(frame[45 * 160 + column] > 128 for column in range(160))
    observed_height = sum(frame[row * 160 + 80] > 128 for row in range(90))
    assert abs(observed_width - box_width) <= 1
    assert abs(observed_height - box_height) <= 1
