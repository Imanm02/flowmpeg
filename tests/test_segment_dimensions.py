from __future__ import annotations

import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from flowmpeg import probe
from flowmpeg.artifacts import dash_package, hls_package
from flowmpeg.catalog import command_spec
from flowmpeg.cli import _FEATURE_REQUIREMENTS
from flowmpeg.errors import ProbeError
from flowmpeg.probe import VideoStreamInfo, parse_probe_data


def _probe_video(source: Path, ffprobe: str) -> VideoStreamInfo:
    try:
        info = probe(source, ffprobe=ffprobe, timeout=10)
    except ProbeError as error:
        pytest.fail(
            f"Could not inspect test media {source}: {error}\n"
            f"Command: {error.command}\nFFprobe stderr:\n{error.stderr}",
            pytrace=False,
        )
    assert len(info.video_streams) == 1, f"Expected one video stream in {source}"
    return info.video_streams[0]


def _dash_fragment_source(manifest: Path, assembled: Path) -> tuple[Path, ET.Element]:
    # Probe the encoded fMP4 payload without requiring the DASH input demuxer.
    document = ET.parse(manifest).getroot()
    assert document.tag == "{urn:mpeg:dash:schema:mpd:2011}MPD"
    assert document.get("type") == "static"
    representations = document.findall(".//{*}Representation")
    assert len(representations) == 1
    representation = representations[0]
    assert representation.get("mimeType") == "video/mp4"
    assert representation.get("codecs", "").startswith("avc1.")
    representation_id = representation.attrib["id"]
    assert representation_id.isdecimal()
    template = representation.find("{*}SegmentTemplate")
    assert template is not None
    assert template.get("initialization") == "init-$RepresentationID$.m4s"
    assert template.get("media") == "chunk-$RepresentationID$-$Number%05d$.m4s"
    entries = template.findall("{*}SegmentTimeline/{*}S")
    assert entries
    assert all(int(entry.attrib["d"]) > 0 for entry in entries)
    repeats = [int(entry.get("r", "0")) for entry in entries]
    assert all(0 <= repeat < 100 for repeat in repeats)
    start = int(template.get("startNumber", "1"))
    count = sum(repeat + 1 for repeat in repeats)
    assert start >= 1 and 1 <= count <= 100
    fragments = [manifest.parent / f"init-{representation_id}.m4s"]
    fragments += [
        manifest.parent / f"chunk-{representation_id}-{number:05d}.m4s"
        for number in range(start, start + count)
    ]
    for fragment in fragments:
        assert fragment.is_file(), (
            f"DASH manifest references missing fragment: {fragment}"
        )
        assert fragment.stat().st_size > 0, f"Empty DASH fragment: {fragment}"
    assert set(manifest.parent.glob("*.m4s")) == set(fragments)
    assembled.write_bytes(b"".join(fragment.read_bytes() for fragment in fragments))
    return assembled, representation


def _dash_fixture(tmp_path: Path) -> Path:
    manifest = tmp_path / "manifest.mpd"
    manifest.write_text(
        '<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static">'
        '<Period><AdaptationSet><Representation id="0" mimeType="video/mp4" '
        'codecs="avc1.64000a" width="62" height="46" sar="1449:1457">'
        '<SegmentTemplate initialization="init-$RepresentationID$.m4s" '
        'media="chunk-$RepresentationID$-$Number%05d$.m4s" startNumber="1">'
        '<SegmentTimeline><S t="0" d="10" r="1"/></SegmentTimeline>'
        "</SegmentTemplate></Representation></AdaptationSet></Period></MPD>",
        encoding="utf-8",
    )
    (tmp_path / "init-0.m4s").write_bytes(b"initialization")
    (tmp_path / "chunk-0-00001.m4s").write_bytes(b"first fragment")
    (tmp_path / "chunk-0-00002.m4s").write_bytes(b"second fragment")
    return manifest


def test_dash_fragment_probe_uses_init_and_all_timeline_segments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = _dash_fixture(tmp_path)
    source, _ = _dash_fragment_source(manifest, tmp_path / "encoded-video.mp4")
    assert source.read_bytes() == b"initializationfirst fragmentsecond fragment"
    requested: list[Path] = []

    def inspect(path: Path, **kwargs: object) -> Any:
        requested.append(path)
        assert path.suffix == ".mp4"
        assert path != manifest
        return parse_probe_data(
            {"streams": [{"index": 0, "codec_type": "video", "width": 62}]}
        )

    monkeypatch.setattr(sys.modules[__name__], "probe", inspect)
    assert _probe_video(source, "test-ffprobe").width == 62
    assert requested == [source]


@pytest.mark.parametrize("missing", ["init-0.m4s", "chunk-0-00002.m4s"])
def test_dash_fragment_probe_rejects_missing_referenced_media(
    tmp_path: Path, missing: str
) -> None:
    manifest = _dash_fixture(tmp_path)
    (tmp_path / missing).unlink()
    with pytest.raises(AssertionError, match=f"missing fragment: .*{missing}"):
        _dash_fragment_source(manifest, tmp_path / "encoded-video.mp4")
    assert not (tmp_path / "encoded-video.mp4").exists()


def test_fragment_probe_failure_includes_command_and_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def inspect(*args: object, **kwargs: object) -> Any:
        raise ProbeError(
            "FFprobe exited with code 1",
            command="test-ffprobe encoded-video.mp4",
            stderr="moov atom not found",
        )

    monkeypatch.setattr(sys.modules[__name__], "probe", inspect)
    with pytest.raises(pytest.fail.Exception) as failure:
        _probe_video(tmp_path / "encoded-video.mp4", "test-ffprobe")
    assert "test-ffprobe encoded-video.mp4" in str(failure.value)
    assert "moov atom not found" in str(failure.value)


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
    original = _probe_video(source, ffprobe)
    assert (original.width, original.height) == (width, height)
    assert original.sample_aspect_ratio is not None
    assert float(original.sample_aspect_ratio) == sar
    target = tmp_path / "delivery"
    result = factory(source, target, include_audio=False, segment_duration=1).run(
        ffmpeg=ffmpeg, timeout=20
    )
    expected = (width * 2, height * 2) if tiny else (width // 2 * 2, height // 2 * 2)
    manifest = Path(result.manifest)
    probe_source = manifest
    if factory is dash_package:
        probe_source, representation = _dash_fragment_source(
            manifest, tmp_path / "encoded-video.mp4"
        )
        assert (representation.get("width"), representation.get("height")) == (
            str(expected[0]),
            str(expected[1]),
        )
        manifest_sar = Fraction(representation.attrib["sar"].replace(":", "/"))
        manifest_ratio = Fraction(*expected) * manifest_sar
        assert float(manifest_ratio) == pytest.approx(width * sar / height, rel=1e-6)
    video = _probe_video(probe_source, ffprobe)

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
