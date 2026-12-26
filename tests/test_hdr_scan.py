from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from flowmpeg import GraphError, scan_hdr_metadata, shrink_hdr
from flowmpeg.cli import main
from flowmpeg.hdr_scan import HdrMetadataReport, _HdrParser
from flowmpeg.probe import parse_probe_data
from flowmpeg.ui.schema_builder import build_ui_schema


def test_full_hdr_parser_finds_dynamic_metadata_after_the_old_sample_window() -> None:
    parser = _HdrParser()
    parser.feed("<ffprobe><frames>")
    for _ in range(129):
        parser.feed("<frame />")
    parser.feed(
        '<frame><side_data_list><side_data side_data_type="DOVI configuration record" /></side_data_list></frame>'
    )
    parser.feed("</frames></ffprobe>")
    parser.finish()

    assert parser.frames == 130
    assert parser.dynamic == {"DOVI configuration record"}
    assert parser.stack == []


def test_full_hdr_parser_tracks_static_changes_without_retaining_frames() -> None:
    parser = _HdrParser()
    parser.feed("<ffprobe><frames>")
    for value in (1000, 1000, 2000):
        parser.feed(
            f'<frame><side_data_list><side_data side_data_type="Content light level metadata" max_content="{value}" max_average="400" /></side_data_list></frame>'
        )
    parser.feed("</frames></ffprobe>")
    parser.finish()

    assert parser.frames == 3 and parser.changing
    assert parser.parameters == {"max-cll": "max-cll=1000,400"}
    assert parser.stack == []


@pytest.mark.parametrize(
    "xml", ["<ffprobe><broken></ffprobe>", '<!DOCTYPE x [<!ENTITY y "z">]><x/>']
)
def test_full_hdr_parser_rejects_invalid_xml_and_declarations(xml: str) -> None:
    with pytest.raises(GraphError):
        _HdrParser().feed(xml)


def test_full_hdr_parser_rejects_incomplete_xml() -> None:
    parser = _HdrParser()
    parser.feed("<ffprobe><frames><frame />")
    with pytest.raises(GraphError, match="incomplete"):
        parser.finish()


def test_full_hdr_scan_passes_cancellation_and_timeout_to_the_streaming_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def token() -> bool:
        return False

    def run(argv: tuple[str, ...], **kwargs: object) -> tuple[str, int]:
        assert (
            "-read_intervals" not in argv
            and argv[argv.index("-select_streams") + 1] == "v:1"
        )
        assert kwargs["timeout"] == 12 and kwargs["cancelled"] is token
        feed = kwargs["on_stdout"]
        assert callable(feed)
        feed("<ffprobe><frames><frame /><frame /></frames></ffprobe>")
        return "", 0

    monkeypatch.setattr("flowmpeg.hdr_scan.run_text_analysis", run)
    report = scan_hdr_metadata("missing.mov", track=1, timeout=12, cancelled=token)
    assert report.frames_scanned == 2
    assert report.dynamic_metadata == ()


@pytest.mark.parametrize("dynamic", [True, False])
def test_full_hdr_workflow_rejects_unsupported_metadata_before_any_encode(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    dynamic: bool,
) -> None:
    target = tmp_path / "keep.mp4"
    target.write_bytes(b"existing")
    report = HdrMetadataReport(
        "in.mov",
        0,
        130,
        (),
        (),
        ("HDR Dynamic Metadata",) if dynamic else (),
        not dynamic,
    )
    monkeypatch.setattr("flowmpeg.hdr.probe", lambda *a, **k: parse_probe_data({}))
    monkeypatch.setattr("flowmpeg.hdr.scan_hdr_metadata", lambda *a, **k: report)
    monkeypatch.setattr(
        "flowmpeg.hdr.probe_raw", lambda *a, **k: pytest.fail("No sample probe")
    )
    monkeypatch.setattr(
        "flowmpeg.hdr._require_capabilities", lambda *a, **k: pytest.fail("No encoder")
    )
    with pytest.raises(GraphError, match="dynamic HDR|Changing static"):
        shrink_hdr(
            tmp_path / "in.mov",
            target,
            policy="preserve",
            full_scan=True,
            overwrite=True,
        ).run()
    assert target.read_bytes() == b"existing"
    assert not list(tmp_path.glob(".flowmpeg-hdr-*"))


def test_full_hdr_scan_terminal_and_ui_are_registered(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = HdrMetadataReport("phone.mov", 0, 130, (), (), (), False)
    monkeypatch.setattr("flowmpeg.cli.scan_hdr_metadata", lambda *a, **k: report)
    assert main(["hdr-scan", "phone.mov", "--json", "--timeout", "300"]) == 0
    assert json.loads(capsys.readouterr().out)["frames_scanned"] == 130
    schema = build_ui_schema()
    assert schema.command("scan-hdr") is not None
    hdr = schema.command("shrink-hdr")
    assert hdr is not None and any(field.name == "full_scan" for field in hdr.fields)


def test_full_hdr_dry_run_does_not_scan(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(
            [
                "hdr",
                "missing.mov",
                "--policy",
                "sdr",
                "--full-scan",
                "-o",
                "out.mp4",
                "--dry-run",
            ]
        )
        == 0
    )
    assert "Scan every decoded frame" in capsys.readouterr().out


def test_full_hdr_parser_reads_key_value_side_data_used_by_newer_ffprobe() -> None:
    parser = _HdrParser()
    parser.feed(
        '<ffprobe><frames><frame><side_data_list><side_data type="Content light level metadata">'
    )
    parser.feed(
        '<side_datum key="side_data_type" value="Content light level metadata"/>'
    )
    parser.feed(
        '<side_datum key="max_content" value="1000"/><side_datum key="max_average" value="400"/>'
    )
    parser.feed("</side_data></side_data_list></frame></frames></ffprobe>")
    parser.finish()
    assert parser.parameters == {"max-cll": "max-cll=1000,400"}
    assert parser.types == {"Content light level metadata"}


@pytest.mark.integration
def test_full_hdr_scan_decodes_more_than_sixty_four_frames(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None or shutil.which("ffprobe") is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source = tmp_path / "longer.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=96x64:rate=10:duration=7",
            "-c:v",
            "mpeg4",
            str(source),
        ],
        check=True,
        timeout=15,
    )
    report = scan_hdr_metadata(source, timeout=15)
    assert report.frames_scanned == 70
    assert not report.dynamic_metadata and not report.changing_static_metadata
