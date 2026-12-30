from __future__ import annotations

import subprocess
from pathlib import Path
from typing import cast

import pytest

from flowmpeg import GraphError, JobCancelledError, shrink_hdr
from flowmpeg.cli import main
from flowmpeg.hdr import HdrPolicy, _require_capabilities, _static_parameters
from flowmpeg.plan import Plan
from flowmpeg.probe import parse_probe_data, probe_raw
from flowmpeg.runner import RunResult
from flowmpeg.ui.schema_builder import build_ui_schema


def test_hdr_plans_require_known_input_colour() -> None:
    workflow = shrink_hdr("in.mov", "out.mp4", policy="sdr")
    with pytest.raises(GraphError, match="known BT.2020"):
        workflow.plan(
            parse_probe_data({"streams": [{"index": 0, "codec_type": "video"}]}), {}
        )
    with pytest.raises(GraphError, match="requires a video"):
        workflow.plan(parse_probe_data({}), {})


def test_hdr_terminal_dry_run_and_ui_policy(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(["hdr", "missing.mov", "--policy", "sdr", "-o", "out.mp4", "--dry-run"])
        == 0
    )
    assert "Policy: sdr" in capsys.readouterr().out
    command = build_ui_schema().command("shrink-hdr")
    assert command is not None
    policy = next(field for field in command.fields if field.name == "policy")
    assert policy.required and policy.choices == ("preserve", "sdr")


def test_dynamic_retention_is_not_a_supported_policy() -> None:
    with pytest.raises(GraphError, match="dynamic HDR retention"):
        shrink_hdr("in.mov", "out.mp4", policy=cast(HdrPolicy, "dolby-vision"))


@pytest.mark.parametrize(
    "kind", ["DOVI configuration record", "HDR Dynamic Metadata SMPTE2094-40 (HDR10+)"]
)
def test_detected_dynamic_metadata_stops_encoding(kind: str) -> None:
    with pytest.raises(GraphError, match="dynamic HDR"):
        _static_parameters({"frames": [{"side_data_list": [{"side_data_type": kind}]}]})


def test_static_metadata_requires_exact_encoder_units() -> None:
    with pytest.raises(GraphError, match="invalid rational"):
        _static_parameters(
            {
                "streams": [
                    {
                        "side_data_list": [
                            {"side_data_type": "Mastering display metadata"}
                        ]
                    }
                ]
            }
        )
    with pytest.raises(GraphError, match="represented"):
        _static_parameters(
            {
                "frames": [
                    {
                        "side_data_list": [
                            {
                                "side_data_type": "Content light level metadata",
                                "max_content": "1/3",
                                "max_average": 0,
                            }
                        ]
                    }
                ]
            }
        )


def test_static_light_metadata_is_deduplicated_and_must_not_change() -> None:
    light = {
        "side_data_type": "Content light level metadata",
        "max_content": 1000,
        "max_average": 400,
    }
    sample = {"frames": [{"side_data_list": [light, light]}]}
    assert _static_parameters(sample) == ("max-cll=1000,400",)
    with pytest.raises(GraphError, match="Changing static"):
        _static_parameters(
            {"frames": [{"side_data_list": [light, {**light, "max_content": 2000}]}]}
        )


def test_missing_tone_map_filter_has_an_explanation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flowmpeg.hdr.capture_text",
        lambda *a, **k: subprocess.CompletedProcess([], 0, " ... scale\n", ""),
    )
    with pytest.raises(GraphError, match="Missing FFmpeg filters: tonemap, zscale"):
        _require_capabilities("ffmpeg", {"zscale", "tonemap"}, set(), 10)


@pytest.mark.parametrize("packets", [0, 65, True, 1.5])
def test_probe_frame_sample_is_bounded(packets: int) -> None:
    with pytest.raises(ValueError, match="between 1 and 64"):
        probe_raw("source.mov", video_packets=packets)


@pytest.mark.parametrize("use_cli", [False, True])
def test_hdr_progress_duration_is_forwarded(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    use_cli: bool,
) -> None:
    info = parse_probe_data(
        {
            "format": {"duration": "2"},
            "streams": [
                {
                    "index": 0,
                    "codec_type": "video",
                    "color_primaries": "bt2020",
                    "color_transfer": "smpte2084",
                    "color_space": "bt2020nc",
                    "color_range": "tv",
                }
            ],
        }
    )
    monkeypatch.setattr("flowmpeg.hdr.probe", lambda *a, **k: info)
    monkeypatch.setattr("flowmpeg.hdr.probe_raw", lambda *a, **k: {})
    monkeypatch.setattr("flowmpeg.hdr._require_capabilities", lambda *a, **k: None)
    durations: list[object] = []

    def run(self: Plan, **kwargs: object) -> RunResult:
        durations.append(kwargs["expected_duration"])
        (Path(str(kwargs["cwd"])) / "candidate.mp4").write_bytes(b"candidate")
        return RunResult(0, 0, "", None, ())

    monkeypatch.setattr(Plan, "run", run)
    source, target = tmp_path / "in.mov", tmp_path / "out.mp4"
    if use_cli:
        assert (
            main(
                [
                    "hdr",
                    str(source),
                    "-o",
                    str(target),
                    "--policy",
                    "sdr",
                    "--expected-duration",
                    "7.5",
                    "--no-progress",
                ]
            )
            == 0
        )
    else:
        shrink_hdr(source, target, policy="sdr").run(expected_duration=7.5)
    assert durations == [7.5]


def test_hdr_capability_listings_share_the_remaining_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [100.0]
    timeouts: list[object] = []
    monkeypatch.setattr("flowmpeg.compression.time.monotonic", lambda: clock[0])

    def run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        timeouts.append(kwargs["timeout"])
        clock[0] += 2
        return subprocess.CompletedProcess([], 0, " ... scale\n V..... libx264\n", "")

    monkeypatch.setattr("flowmpeg.hdr.capture_text", run)
    _require_capabilities("ffmpeg", {"scale"}, {"libx264"}, 10, deadline=105)
    assert timeouts == [5, 3]


def test_hdr_capability_checks_observe_cancellation_between_listings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[object] = []

    def run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess([], 0, " ... scale\n", "")

    monkeypatch.setattr("flowmpeg.hdr.capture_text", run)
    with pytest.raises(JobCancelledError):
        _require_capabilities(
            "ffmpeg", {"scale"}, {"libx264"}, 10, cancelled=lambda: bool(calls)
        )
    assert len(calls) == 1
