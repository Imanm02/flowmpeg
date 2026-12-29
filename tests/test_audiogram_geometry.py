"""Keep audiogram waveforms visible on compact and full-size canvases."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from flowmpeg import GraphError, probe, shortcuts


@pytest.mark.parametrize(
    ("width", "height", "wave_width", "wave_height", "left", "top"),
    [
        (1920, 1080, 1600, 240, 160, 760),
        (1280, 720, 1000, 180, 140, 460),
        (128, 96, 128, 48, 0, 0),
        (64, 48, 48, 12, 8, 0),
        (128, 96, 128, 96, 0, 0),
        (128, 96, 64, 16, 32, 0),
        (128, 96, 64, 14, 32, 2),
        (2, 2, 2, 2, 0, 0),
    ],
)
def test_audiogram_placement_is_inside_every_accepted_canvas(
    width: int,
    height: int,
    wave_width: int,
    wave_height: int,
    left: int,
    top: int,
) -> None:
    plan = shortcuts.podcast_audiogram(
        "voice.wav",
        "cover.png",
        "audiogram.mp4",
        width=width,
        height=height,
        wave_width=wave_width,
        wave_height=wave_height,
    )
    graph = plan.filter_graph()
    assert graph is not None
    assert f"showwaves=s={wave_width}x{wave_height}:" in graph
    assert "overlay=x=(W-w)/2:y=max(0\\,H-h-80):shortest=1" in graph
    assert left == (width - wave_width) // 2
    assert top == max(0, height - wave_height - 80)
    assert 0 <= left <= width - wave_width
    assert 0 <= top <= height - wave_height


@pytest.mark.parametrize(
    ("wave_width", "wave_height"), [(129, 48), (64, 97), (129, 97)]
)
def test_audiogram_rejects_waveforms_larger_than_its_canvas(
    wave_width: int, wave_height: int
) -> None:
    with pytest.raises(GraphError, match="must fit inside"):
        shortcuts.podcast_audiogram(
            "voice.wav",
            "cover.png",
            "audiogram.mp4",
            width=128,
            height=96,
            wave_width=wave_width,
            wave_height=wave_height,
        )


@pytest.mark.integration
@pytest.mark.parametrize(
    ("width", "height", "wave_width", "wave_height"),
    [(128, 96, 128, 48), (64, 48, 48, 12), (96, 96, 96, 96)],
)
def test_real_compact_audiogram_contains_an_unclipped_waveform(
    tmp_path: Path, width: int, height: int, wave_width: int, wave_height: int
) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    cover, voice = tmp_path / "black-cover.png", tmp_path / "test-tone.wav"
    for source, path in (
        (f"color=black:s={width}x{height}", cover),
        ("sine=frequency=200:sample_rate=48000:duration=0.6,volume=6", voice),
    ):
        subprocess.run(
            (
                ffmpeg,
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                source,
                *(("-frames:v", "1") if path == cover else ()),
                str(path),
            ),
            check=True,
            capture_output=True,
            timeout=15,
        )
    target = tmp_path / "audiogram.mp4"
    shortcuts.podcast_audiogram(
        voice,
        cover,
        target,
        width=width,
        height=height,
        wave_width=wave_width,
        wave_height=wave_height,
        frame_rate=10,
    ).run(ffmpeg=ffmpeg, timeout=15)
    info = probe(target, ffprobe=ffprobe)
    assert (info.video_streams[0].width, info.video_streams[0].height) == (
        width,
        height,
    )
    assert info.audio_streams
    frame = subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(target),
            "-ss",
            "0.2",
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
    assert len(frame) == width * height
    active = [index for index, pixel in enumerate(frame) if pixel > 80]
    assert active
    rows = [index // width for index in active]
    columns = [index % width for index in active]
    left, top = (width - wave_width) // 2, max(0, height - wave_height - 80)
    assert left <= min(columns) <= max(columns) < left + wave_width
    assert top <= min(rows) <= max(rows) < top + wave_height
    # The test tone spans both halves of the waveform, not only a clipped edge.
    assert min(rows) < top + wave_height / 2 < max(rows)
