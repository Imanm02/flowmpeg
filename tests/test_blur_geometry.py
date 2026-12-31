from __future__ import annotations

import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from flowmpeg import ExecutionError, GraphError, probe, shortcuts
from flowmpeg.catalog import command_spec


def test_blur_keeps_full_resolution_until_after_compositing() -> None:
    plan = shortcuts.blur_region(
        "camera.mkv",
        "private.mp4",
        x=5,
        y=5,
        width=15,
        height=15,
        radius=3,
        include_audio=False,
    )
    graph = plan.filter_graph()
    assert graph is not None
    assert graph.startswith("[0:v:0]format=pix_fmts=yuv444p")
    assert "crop=w=15:h=15:x=5:y=5:exact=1" in graph
    assert "overlay=x=5:y=5:shortest=1:eof_action=repeat:format=yuv444" in graph
    argv = plan.raw_argv()
    assert argv[argv.index("-pix_fmt") + 1] == "yuv420p"


@pytest.mark.parametrize(("width", "height"), [(2, 2), (2, 3), (3, 2), (4, 4)])
def test_tiny_blur_regions_have_a_nonzero_portable_working_radius(
    width: int, height: int
) -> None:
    graph = shortcuts.blur_region(
        "camera.mkv",
        "private.mp4",
        x=5,
        y=5,
        width=width,
        height=height,
        radius=1,
        include_audio=False,
    ).filter_graph()
    assert graph is not None
    assert r"luma_radius=min(1\,floor((min(w\,h)-1)/2))" in graph
    if min(width, height) == 2:
        expand = f"scale={width * 2}:{height * 2}:flags=neighbor"
        restore = f"scale={width}:{height}:flags=area"
        assert graph.index("crop=") < graph.index(expand) < graph.index("boxblur=")
        assert graph.index("boxblur=") < graph.index(restore) < graph.index("overlay=")
    else:
        assert "scale=" not in graph


def test_blur_declares_its_tiny_region_scale_requirement() -> None:
    spec = command_spec("blur-region")
    assert spec is not None
    assert {"filter:scale", "filter:format"} <= set(spec.requirements)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("x", "y", "width", "height", "radius"),
    [
        (5, 5, 15, 15, 3),
        (4, 5, 16, 15, 3),
        (4, 4, 16, 16, 3),
        (5, 5, 2, 2, 1),
        (5, 5, 3, 3, 1),
        (4, 4, 4, 4, 2),
        (5, 5, 2, 3, 1),
    ],
)
def test_blur_changes_exactly_the_requested_luma_rectangle(
    tmp_path: Path, x: int, y: int, width: int, height: int, radius: int
) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source, target = tmp_path / "checker.mkv", tmp_path / "private.mp4"
    subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "nullsrc=s=32x32,geq=lum='if(eq(mod(X+Y,2),0),16,235)':"
            "cb=128:cr=128,format=yuv420p",
            "-frames:v",
            "1",
            "-c:v",
            "ffv1",
            str(source),
        ),
        check=True,
        capture_output=True,
        timeout=15,
    )
    plan = shortcuts.blur_region(
        source,
        target,
        x=x,
        y=y,
        width=width,
        height=height,
        radius=radius,
        include_audio=False,
    )
    lossless_target = tmp_path / "private-lossless.mkv"
    lossless = replace(
        plan,
        outputs=(
            replace(
                plan.outputs[0],
                destination=str(lossless_target),
                args=("-c:v", "ffv1", "-pix_fmt", "yuv444p"),
            ),
        ),
    )
    try:
        lossless.run(ffmpeg=ffmpeg, timeout=15)
    except ExecutionError as error:
        pytest.fail(error.stderr)

    def luma(path: Path) -> bytes:
        return subprocess.run(
            (
                ffmpeg,
                "-v",
                "error",
                "-i",
                str(path),
                "-frames:v",
                "1",
                "-pix_fmt",
                "yuv444p",
                "-f",
                "rawvideo",
                "pipe:1",
            ),
            check=True,
            capture_output=True,
            timeout=15,
        ).stdout[: 32 * 32]

    original, blurred = luma(source), luma(lossless_target)
    assert len(original) == len(blurred) == 32 * 32
    for index, (before, after) in enumerate(zip(original, blurred, strict=True)):
        column, row = index % 32, index // 32
        inside = x <= column < x + width and y <= row < y + height
        assert (before != after) == inside, (column, row, before, after)

    try:
        plan.run(ffmpeg=ffmpeg, timeout=15)
    except ExecutionError as error:
        pytest.fail(error.stderr)
    video = probe(target, ffprobe=ffprobe).video_streams[0]
    assert (video.width, video.height, video.pixel_format) == (32, 32, "yuv420p")


@pytest.mark.parametrize(
    ("width", "height", "radius"),
    [(2, 2, 2), (3, 3, 2), (4, 4, 3), (1, 2, 1)],
)
def test_blur_rejects_radius_above_half_the_smaller_side(
    width: int, height: int, radius: int
) -> None:
    with pytest.raises(GraphError, match="half the smaller region side"):
        shortcuts.blur_region(
            "camera.mkv",
            "private.mp4",
            x=5,
            y=5,
            width=width,
            height=height,
            radius=radius,
            include_audio=False,
        )
