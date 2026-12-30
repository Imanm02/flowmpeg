from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from flowmpeg import GraphError, probe, shortcuts
from flowmpeg.cli import main
from flowmpeg.ui.schema_builder import build_ui_schema


@pytest.mark.parametrize("mode", ["fit", "crop", "stretch"])
def test_grid_mode_has_an_explicit_square_pixel_graph(mode: Any) -> None:
    graph = shortcuts.grid(
        ("tape.mkv", "phone.mp4"), "grid.mp4", cell_fit=mode
    ).filter_graph()
    assert graph is not None and graph.count("setsar=1") == 2
    assert ("pad=" in graph) == (mode == "fit")
    assert ("crop=" in graph) == (mode == "crop")
    if mode == "crop":
        assert graph.count("ceil(max(") == 4
    if mode == "stretch":
        assert graph.count("scale=640:360") == 2
    assert (
        main(
            [
                "grid",
                "tape.mkv",
                "phone.mp4",
                "--cell-fit",
                mode,
                "-o",
                "grid.mp4",
                "--dry-run",
            ]
        )
        == 0
    )


def test_grid_rejects_unknown_modes_and_exposes_ui_choices() -> None:
    with pytest.raises(GraphError, match="Grid cell fit"):
        shortcuts.grid(("one.mp4", "two.mp4"), "grid.mp4", cell_fit="zoom")  # type: ignore[arg-type]
    schema = build_ui_schema()
    command = next(command for command in schema.commands if command.name == "grid")
    field = next(field for field in command.fields if field.name == "cell_fit")
    assert field.default == "fit"
    assert field.choices == ("fit", "crop", "stretch")


@pytest.mark.integration
@pytest.mark.parametrize(
    ("mode", "shape"), [("fit", (16, 8)), ("crop", (32, 16)), ("stretch", (16, 16))]
)
def test_real_grid_modes_preserve_or_stretch_a_measured_subject(
    tmp_path: Path, mode: Any, shape: tuple[int, int]
) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source, target = tmp_path / "tape.mkv", tmp_path / "grid.mp4"
    subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=64x48:r=5:d=0.4,drawbox=x=24:y=16:w=16:h=16:color=white:t=fill,setsar=2",
            "-c:v",
            "ffv1",
            str(source),
        ),
        capture_output=True,
        check=True,
        timeout=15,
    )
    shortcuts.grid(
        (source, source), target, cell_width=64, cell_height=48, cell_fit=mode
    ).run(ffmpeg=ffmpeg, timeout=15)
    video = probe(target, ffprobe=ffprobe).video_streams[0]
    assert (video.width, video.height) == (128, 48)
    assert (
        video.sample_aspect_ratio is not None and float(video.sample_aspect_ratio) == 1
    )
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
        capture_output=True,
        check=True,
        timeout=15,
    ).stdout
    active = [(x, y) for y in range(48) for x in range(64) if frame[y * 128 + x] > 128]
    xs, ys = zip(*active, strict=True)
    assert (max(xs) - min(xs) + 1, max(ys) - min(ys) + 1) == shape
