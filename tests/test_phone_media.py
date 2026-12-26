"""Real encodes for phone-video colour, orientation, and timing contracts."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import cast

import pytest

from flowmpeg import input, output, probe, probe_raw, shortcuts, shrink_hdr
from flowmpeg.cli import main
from flowmpeg.hdr import HdrPolicy

_X265 = "pools=1:frame-threads=1:log-level=error"
_MASTERING = "master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,50):max-cll=1000,400"


@pytest.fixture(scope="module")
def tools() -> tuple[str, str]:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    return ffmpeg, ffprobe


def _encode(tools: tuple[str, str], *arguments: str) -> None:
    subprocess.run(
        [tools[0], "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *arguments],
        capture_output=True,
        check=True,
        timeout=30,
    )


def _stream(path: Path, tools: tuple[str, str]) -> dict[str, object]:
    return cast(
        list[dict[str, object]],
        probe_raw(path, ffprobe=tools[1], timeout=10)["streams"],
    )[0]


def _frames(path: Path, tools: tuple[str, str]) -> list[dict[str, object]]:
    result = subprocess.run(
        [
            tools[1],
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_frames",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        check=True,
        timeout=10,
    )
    return cast(list[dict[str, object]], json.loads(result.stdout)["frames"])


def _hashes(path: Path, tools: tuple[str, str]) -> list[str]:
    result = subprocess.run(
        [
            tools[0],
            "-v",
            "error",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-an",
            "-pix_fmt",
            "yuv420p10le",
            "-f",
            "framemd5",
            "-",
        ],
        capture_output=True,
        check=True,
        timeout=10,
    )
    return [
        line.rsplit(",", 1)[-1].strip()
        for line in result.stdout.decode().splitlines()
        if line and not line.startswith("#")
    ]


@pytest.fixture(scope="module", params=["smpte2084", "arib-std-b67"])
def hdr_source(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    tools: tuple[str, str],
) -> tuple[Path, str]:
    encoders = subprocess.run(
        [tools[0], "-encoders"], capture_output=True, check=True, timeout=10
    ).stdout
    if b"libx265" not in encoders:
        pytest.skip("HDR encoding tests require libx265")
    transfer = cast(str, request.param)
    source = tmp_path_factory.mktemp("hdr-phone") / "source.mkv"
    parameters = _X265 + (":" + _MASTERING if transfer == "smpte2084" else "")
    _encode(
        tools,
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=96x64:rate=10:duration=0.6",
        "-vf",
        f"format=yuv420p10le,setparams=color_primaries=bt2020:color_trc={transfer}:colorspace=bt2020nc:range=limited",
        "-c:v",
        "libx265",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p10le",
        "-color_primaries",
        "bt2020",
        "-color_trc",
        transfer,
        "-colorspace",
        "bt2020nc",
        "-color_range",
        "tv",
        "-x265-params",
        parameters,
        str(source),
    )
    stream = _stream(source, tools)
    assert stream["pix_fmt"] == "yuv420p10le"
    assert stream["color_transfer"] == transfer
    return source, transfer


@pytest.mark.integration
def test_hdr_remux_preserves_signalling_and_decoded_pixels(
    hdr_source: tuple[Path, str],
    tools: tuple[str, str],
    tmp_path: Path,
) -> None:
    source, transfer = hdr_source
    target = tmp_path / "copy.mp4"
    shortcuts.remux_media(source, target).run(
        ffmpeg=tools[0], ffprobe=tools[1], timeout=20
    )
    stream = _stream(target, tools)
    for key, expected in {
        "codec_name": "hevc",
        "pix_fmt": "yuv420p10le",
        "color_primaries": "bt2020",
        "color_transfer": transfer,
        "color_space": "bt2020nc",
        "color_range": "tv",
    }.items():
        assert stream[key] == expected
    hashes = _hashes(source, tools)
    assert len(hashes) == 6
    assert _hashes(target, tools) == hashes
    video = probe(target, ffprobe=tools[1], timeout=10).video_streams[0]
    assert video.color_transfer == transfer
    assert video.color_primaries == "bt2020"
    assert video.color_space == "bt2020nc"
    assert video.color_range == "tv"
    if transfer == "smpte2084":

        def mastering(path: Path) -> list[dict[str, object]]:
            return [
                item
                for item in cast(
                    list[dict[str, object]], _frames(path, tools)[0]["side_data_list"]
                )
                if item["side_data_type"]
                in {"Mastering display metadata", "Content light level metadata"}
            ]

        original = mastering(source)
        assert len(original) == 2
        assert mastering(target) == original


@pytest.mark.integration
def test_explicit_hdr_encode_keeps_ten_bit_colour_signalling(
    hdr_source: tuple[Path, str],
    tools: tuple[str, str],
    tmp_path: Path,
) -> None:
    source, transfer = hdr_source
    target = tmp_path / "small-hdr.mp4"
    plan = output(
        input(source).video().filter("scale", w=-2, h=48),
        to=target,
        args=(
            "-c:v",
            "libx265",
            "-crf",
            "28",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p10le",
            "-color_primaries",
            "bt2020",
            "-color_trc",
            transfer,
            "-colorspace",
            "bt2020nc",
            "-color_range",
            "tv",
            "-x265-params",
            _X265,
            "-tag:v",
            "hvc1",
        ),
    )
    plan.run(ffmpeg=tools[0], timeout=20)
    stream = _stream(target, tools)
    assert stream["pix_fmt"] == "yuv420p10le"
    assert stream["color_transfer"] == transfer
    assert stream["color_primaries"] == "bt2020"
    assert stream["color_space"] == "bt2020nc"
    assert (stream["width"], stream["height"]) == (72, 48)


@pytest.mark.integration
@pytest.mark.parametrize("policy", ["preserve", "sdr"])
@pytest.mark.parametrize("full_scan", [False, True])
def test_hdr_workflow_encodes_pq_and_hlg_with_explicit_policy(
    hdr_source: tuple[Path, str],
    tools: tuple[str, str],
    tmp_path: Path,
    policy: HdrPolicy,
    full_scan: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, transfer = hdr_source
    target = tmp_path / f"{policy}.mp4"
    result = shrink_hdr(
        source,
        target,
        policy=policy,
        max_height=48,
        preset="ultrafast",
        include_audio=False,
        full_scan=full_scan,
    ).run(ffmpeg=tools[0], ffprobe=tools[1], timeout=30)
    video = probe(target, ffprobe=tools[1]).video_streams[0]
    assert (video.width, video.height) == (72, 48)
    assert result.actual_bytes == target.stat().st_size
    assert result.metadata_scan == ("full" if full_scan else "sample")
    assert result.scanned_frames == (6 if full_scan else None)
    assert not list(tmp_path.glob(".flowmpeg-hdr-*"))
    assert video.color_transfer == (transfer if policy == "preserve" else "bt709")
    assert video.pixel_format == ("yuv420p10le" if policy == "preserve" else "yuv420p")
    assert video.color_primaries == ("bt2020" if policy == "preserve" else "bt709")
    metadata = cast(
        list[dict[str, object]], _frames(target, tools)[0].get("side_data_list", [])
    )
    hdr_metadata = [
        item
        for item in metadata
        if item["side_data_type"]
        in {"Mastering display metadata", "Content light level metadata"}
    ]
    if policy == "sdr":
        assert not hdr_metadata
        assert (
            main(
                [
                    "hdr",
                    str(source),
                    "--policy",
                    "sdr",
                    "--preset",
                    "ultrafast",
                    "--max-height",
                    "48",
                    "--no-progress",
                    "--json",
                    "-o",
                    str(tmp_path / "cli-sdr.mp4"),
                ]
            )
            == 0
        )
        report = json.loads(capsys.readouterr().out)
        assert report["policy"] == "sdr" and report["actual_bytes"] > 0
    elif transfer == "smpte2084":
        original = [
            item
            for item in cast(
                list[dict[str, object]], _frames(source, tools)[0]["side_data_list"]
            )
            if item["side_data_type"]
            in {"Mastering display metadata", "Content light level metadata"}
        ]
        assert hdr_metadata == original
        assert set(result.static_metadata) == {"master-display", "max-cll"}


@pytest.mark.integration
@pytest.mark.parametrize("angle", [90, 180, 270])
def test_shrink_bakes_rotation_once_and_caps_display_dimensions(
    tools: tuple[str, str],
    tmp_path: Path,
    angle: int,
) -> None:
    base, source, target = (
        tmp_path / name for name in ("base.mp4", "phone.mov", "small.mp4")
    )
    _encode(
        tools,
        "-f",
        "lavfi",
        "-i",
        "color=red:size=96x64:rate=10:duration=0.6",
        "-vf",
        "drawbox=x=48:y=0:w=48:h=32:color=0x00ff00:t=fill,drawbox=x=0:y=32:w=48:h=32:color=blue:t=fill,drawbox=x=48:y=32:w=48:h=32:color=white:t=fill",
        "-c:v",
        "libx264",
        str(base),
    )
    help_text = subprocess.run(
        [tools[0], "-h", "full"], capture_output=True, check=True, timeout=10
    ).stdout
    if b"-display_rotation" in help_text:
        _encode(
            tools,
            "-display_rotation",
            str(angle),
            "-i",
            str(base),
            "-c",
            "copy",
            str(source),
        )
    else:
        _encode(
            tools,
            "-i",
            str(base),
            "-c",
            "copy",
            "-metadata:s:v:0",
            f"rotate={angle}",
            str(source),
        )
    source_data = cast(
        list[dict[str, object]], _stream(source, tools)["side_data_list"]
    )
    assert any(
        int(cast(int, item.get("rotation", 0))) % 360 == angle for item in source_data
    )
    rotation = probe(source, ffprobe=tools[1], timeout=10).video_streams[0].rotation
    assert rotation is not None and rotation % 360 == angle
    shortcuts.shrink_video(source, target, codec="h264", max_height=48, fps=None).run(
        ffmpeg=tools[0], timeout=20
    )
    stream = _stream(target, tools)
    dimensions = (32, 48) if angle in {90, 270} else (72, 48)
    assert (stream["width"], stream["height"]) == dimensions
    assert all(
        int(cast(int, item.get("rotation", 0))) % 360 == 0
        for item in cast(list[dict[str, object]], stream.get("side_data_list", []))
    )
    raw = subprocess.run(
        [
            tools[0],
            "-v",
            "error",
            "-noautorotate",
            "-i",
            str(target),
            "-frames:v",
            "1",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        check=True,
        timeout=10,
    ).stdout
    colours = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255))
    width, height = dimensions
    actual = []
    for y, x in (
        (height // 4, width // 4),
        (height // 4, width * 3 // 4),
        (height * 3 // 4, width // 4),
        (height * 3 // 4, width * 3 // 4),
    ):
        pixel = raw[(y * width + x) * 3 : (y * width + x) * 3 + 3]
        distances = [
            sum((pixel[c] - colour[c]) ** 2 for c in range(3)) for colour in colours
        ]
        actual.append(distances.index(min(distances)))
    assert actual == {90: [1, 3, 0, 2], 180: [3, 2, 1, 0], 270: [2, 0, 3, 1]}[angle]


@pytest.mark.integration
@pytest.mark.parametrize("fps", [None, 30])
def test_shrink_variable_frame_rate_timing(
    tools: tuple[str, str],
    tmp_path: Path,
    fps: int | None,
) -> None:
    source, target = tmp_path / "vfr.mov", tmp_path / "small.mp4"
    # Keep synthetic timestamps outside MOV edit-list and frame-reordering rules.
    _encode(
        tools,
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=96x64:rate=10:duration=1",
        "-vf",
        "setpts=if(lt(N\\,4)\\,N\\,2*N-4)",
        "-vsync",
        "vfr",
        "-c:v",
        "libx264",
        "-bf",
        "0",
        "-use_editlist",
        "0",
        str(source),
    )
    original = [
        float(cast(str, frame["best_effort_timestamp_time"]))
        for frame in _frames(source, tools)
    ]
    gaps = [round(b - a, 4) for a, b in zip(original, original[1:], strict=False)]
    assert len(original) == 10 and original[-1] == pytest.approx(1.4)
    assert len(set(gaps)) == 2
    shortcuts.shrink_video(source, target, codec="h264", max_height=48, fps=fps).run(
        ffmpeg=tools[0], timeout=20
    )
    result = [
        float(cast(str, frame["best_effort_timestamp_time"]))
        for frame in _frames(target, tools)
    ]
    if fps is None:
        assert result == pytest.approx(original, abs=0.0001)
    else:
        assert len(result) > len(original)
        assert all(
            abs((b - a) - 1 / fps) < 0.0001
            for a, b in zip(result, result[1:], strict=False)
        )
        assert result[-1] + 1 / fps == pytest.approx(original[-1] + 0.1, abs=1 / fps)
