from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from flowmpeg import input, output, probe, shortcuts


@pytest.fixture(scope="module")
def filter_tools() -> tuple[str, str, str]:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    filters = subprocess.run(
        (ffmpeg, "-hide_banner", "-filters"),
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    ).stdout
    return ffmpeg, ffprobe, filters


@pytest.mark.integration
@pytest.mark.parametrize(
    "literal",
    [
        "Meet at 09:30",
        "Editor's cut",
        r"folder\file",
        "[Draft], review; final",
        " leading and trailing ",
        "\tTabbed\t",
        r"C:\Review [one], editor's cut: 50%",
    ],
)
def test_literal_filter_text_reaches_ffmpeg_unchanged(
    filter_tools: tuple[str, str, str], literal: str
) -> None:
    ffmpeg, _, filters = filter_tools
    if not any(line.split()[1:2] == ["drawtext"] for line in filters.splitlines()):
        pytest.skip("The FFmpeg build does not include drawtext")
    # Percent expansion belongs to drawtext, not the graph serializer.
    video = input("color=c=black:s=64x64:d=0.1", "-f", "lavfi").video()
    video = video.filter("drawtext", text=literal, expansion="none")
    plan = output(
        video,
        to="null:",
        args=("-f", "null"),
        global_args=("-loglevel", "debug"),
    ).overwrite()

    result = plan.run(ffmpeg=ffmpeg, timeout=10)

    assert f"Setting 'text' to value '{literal}'" in result.stderr


@pytest.mark.integration
@pytest.mark.parametrize("shortcut", [False, True])
def test_subtitle_paths_keep_punctuation_and_spaces(
    tmp_path: Path,
    filter_tools: tuple[str, str, str],
    shortcut: bool,
) -> None:
    ffmpeg, ffprobe, filters = filter_tools
    if not any(line.split()[1:2] == ["subtitles"] for line in filters.splitlines()):
        pytest.skip("The FFmpeg build does not include subtitles")
    directory = tmp_path / "Client [review], one"
    directory.mkdir()
    captions = directory / "Editor's captions.srt"
    captions.write_text(
        "1\n00:00:00,000 --> 00:00:00,100\nReview at 09:30\n", encoding="utf-8"
    )
    target = tmp_path / "captioned.mp4"
    source = input("color=c=black:s=128x96:d=0.2", "-f", "lavfi").video()
    if shortcut:
        source_path = tmp_path / "source.mp4"
        output(source, to=source_path, args=("-c:v", "libx264")).run(
            ffmpeg=ffmpeg, timeout=10
        )
        plan = shortcuts.burn_subtitles(
            source_path, captions, target, include_audio=False, font_size=14
        )
    else:
        video = source.filter("subtitles", filename=captions.as_posix())
        plan = output(video, to=target, args=("-c:v", "libx264"))

    plan.run(ffmpeg=ffmpeg, timeout=10)

    info = probe(target, ffprobe=ffprobe, timeout=10)
    assert info.video_streams[0].width == 128
    assert not info.subtitle_streams
