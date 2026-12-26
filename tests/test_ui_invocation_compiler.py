import json
from pathlib import Path

import pytest

from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.invocation import UiInvocation, UiValue
from flowmpeg.ui.invocation_compiler import compile_invocation
from flowmpeg.ui.schema import FieldKind, PathRole, UiCommand, UiField, UiSchema
from flowmpeg.ui.schema_builder import build_ui_schema
from flowmpeg.ui.session import TOKEN_HEADER
from flowmpeg.ui.validation import UiValidationError


def _schema(*commands: UiCommand) -> UiSchema:
    categories = tuple(dict.fromkeys(command.category for command in commands))
    return UiSchema(version=1, categories=categories, commands=commands)


def test_ui_compiler_returns_canonical_command_name() -> None:
    command = UiCommand(
        name="trim",
        category="video",
        summary="Cut video",
        aliases=("cut",),
    )

    assert compile_invocation(_schema(command), UiInvocation("cut")) == ("trim",)


def test_ui_compiler_rejects_unknown_commands() -> None:
    with pytest.raises(UiValidationError) as caught:
        compile_invocation(_schema(), UiInvocation("missing"))

    assert caught.value.issues[0].code == "unknown-command"


def test_ui_compiler_rejects_fields_from_another_command() -> None:
    command = UiCommand(name="errors", category="help", summary="List errors")
    invocation = UiInvocation("errors", (UiValue("source", "input.mp4"),))

    with pytest.raises(UiValidationError) as caught:
        compile_invocation(_schema(command), invocation)

    assert caught.value.issues[0].code == "unknown-field"
    assert caught.value.issues[0].field == "source"


def test_ui_compiler_reports_every_missing_required_field() -> None:
    command = UiCommand(
        name="trim",
        category="video",
        summary="Cut video",
        fields=(
            UiField("source", "Source", FieldKind.TEXT, required=True),
            UiField("output", "Output", FieldKind.TEXT, required=True),
        ),
    )

    with pytest.raises(UiValidationError) as caught:
        compile_invocation(_schema(command), UiInvocation("trim"))

    assert [issue.field for issue in caught.value.issues] == ["source", "output"]


def test_ui_compiler_builds_positional_and_option_arguments() -> None:
    command = UiCommand(
        name="trim",
        category="video",
        summary="Cut video",
        fields=(
            UiField("source", "Source", FieldKind.TEXT, required=True),
            UiField(
                "start",
                "Start",
                FieldKind.NUMBER,
                flags=("--start",),
            ),
            UiField(
                "output",
                "Output",
                FieldKind.TEXT,
                flags=("-o", "--output"),
                required=True,
            ),
        ),
    )
    invocation = UiInvocation(
        "trim",
        (
            UiValue("source", "input file.mp4"),
            UiValue("start", 2.5),
            UiValue("output", "clip file.mp4"),
        ),
    )

    assert compile_invocation(_schema(command), invocation) == (
        "trim",
        "input file.mp4",
        "--start",
        "2.5",
        "--output",
        "clip file.mp4",
    )


def test_ui_compiler_omits_unchanged_optional_defaults() -> None:
    command = UiCommand(
        name="doctor",
        category="inspect",
        summary="Check tools",
        fields=(
            UiField(
                "timeout",
                "Timeout",
                FieldKind.NUMBER,
                flags=("--timeout",),
                default=10.0,
            ),
        ),
    )
    invocation = UiInvocation("doctor", (UiValue("timeout", 10.0),))

    assert compile_invocation(_schema(command), invocation) == ("doctor",)


def test_ui_compiler_uses_positive_and_negative_boolean_flags() -> None:
    field = UiField(
        "include_audio",
        "Include audio",
        FieldKind.BOOLEAN,
        flags=("--audio",),
        negative_flags=("--no-audio", "--silent"),
        default=True,
    )
    command = UiCommand(
        name="transcode",
        category="video",
        summary="Convert video",
        fields=(field,),
    )

    assert compile_invocation(
        _schema(command),
        UiInvocation("transcode", (UiValue("include_audio", False),)),
    ) == ("transcode", "--no-audio")
    assert compile_invocation(
        _schema(command),
        UiInvocation("transcode", (UiValue("include_audio", True),)),
    ) == ("transcode",)


def test_ui_compiler_uses_clear_flags_for_explicit_nulls() -> None:
    field = UiField(
        "duration",
        "Duration",
        FieldKind.NUMBER,
        flags=("--duration",),
        clear_flags=("--full", "--full-length"),
        default=5.0,
    )
    command = UiCommand(
        name="make-gif",
        category="images",
        summary="Create GIF",
        fields=(field,),
    )

    assert compile_invocation(
        _schema(command),
        UiInvocation("make-gif", (UiValue("duration", None),)),
    ) == ("make-gif", "--full")


def test_ui_compiler_builds_ladder_arguments() -> None:
    from flowmpeg.cli import build_parser

    invocation = UiInvocation(
        "package-hls",
        (
            UiValue("source", "input.mp4"),
            UiValue("output", "hls"),
            UiValue("renditions", ("hd:1280:720:2500", "sd:640:360:800")),
        ),
    )
    arguments = compile_invocation(build_ui_schema(), invocation)
    parsed = build_parser().parse_args(arguments)
    assert [item.name for item in parsed.renditions] == ["hd", "sd"]
    assert parsed.output == "hls"


def test_ui_compiler_builds_shrink_video_arguments() -> None:
    schema = build_ui_schema()
    invocation = UiInvocation(
        "shrink",
        (
            UiValue("source", "IMG_9357.MOV"),
            UiValue("codec", "h264"),
            UiValue("keep_size", True),
            UiValue("keep_fps", True),
            UiValue("audio_codec", "opus"),
            UiValue("audio_bitrate", "32k"),
            UiValue("output", "IMG_9357.mp4"),
        ),
    )

    assert compile_invocation(schema, invocation) == (
        "shrink-video",
        "IMG_9357.MOV",
        "--codec",
        "h264",
        "--keep-size",
        "--keep-fps",
        "--audio-codec",
        "opus",
        "--audio-bitrate",
        "32k",
        "--output",
        "IMG_9357.mp4",
    )


def test_ui_compiler_expands_repeatable_values_without_shell_joining() -> None:
    field = UiField(
        "sources",
        "Sources",
        FieldKind.TEXT,
        required=True,
        multiple=True,
    )
    command = UiCommand(
        name="join-matching",
        category="composition",
        summary="Join videos",
        fields=(field,),
    )

    assert compile_invocation(
        _schema(command),
        UiInvocation(
            "join-matching",
            (UiValue("sources", ("one clip.mp4", "two;clip.mp4")),),
        ),
    ) == ("join-matching", "one clip.mp4", "two;clip.mp4")


def test_ui_compiler_rejects_values_outside_field_choices() -> None:
    field = UiField(
        "codec",
        "Codec",
        FieldKind.CHOICE,
        flags=("--codec",),
        choices=("aac", "mp3"),
    )
    command = UiCommand(
        name="extract-audio",
        category="audio",
        summary="Save audio",
        fields=(field,),
    )

    with pytest.raises(UiValidationError) as caught:
        compile_invocation(
            _schema(command),
            UiInvocation("extract-audio", (UiValue("codec", "flac"),)),
        )

    assert caught.value.issues[0].code == "invalid-choice"


@pytest.mark.parametrize(
    "value", [True, "3", float("nan"), float("inf"), 10**1000, -(10**1000)]
)
def test_ui_compiler_rejects_invalid_numeric_values(value: object) -> None:
    field = UiField(
        "start",
        "Start",
        FieldKind.NUMBER,
        flags=("--start",),
    )
    command = UiCommand(
        name="trim",
        category="video",
        summary="Cut video",
        fields=(field,),
    )

    with pytest.raises(UiValidationError):
        compile_invocation(
            _schema(command),
            UiInvocation("trim", (UiValue("start", value),)),  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("value", ["", 3, True])
def test_ui_compiler_rejects_invalid_text_values(value: object) -> None:
    field = UiField("source", "Source", FieldKind.TEXT)
    command = UiCommand(
        name="probe",
        category="inspect",
        summary="Inspect media",
        fields=(field,),
    )

    with pytest.raises(UiValidationError):
        compile_invocation(
            _schema(command),
            UiInvocation("probe", (UiValue("source", value),)),  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("value", [-1, -2.5])
def test_ui_compiler_keeps_allowed_negative_finite_values(value: int | float) -> None:
    field = UiField("gain", "Gain", FieldKind.NUMBER, flags=("--gain",))
    command = UiCommand(
        name="volume-audio", category="audio", summary="Change gain", fields=(field,)
    )
    assert compile_invocation(
        _schema(command), UiInvocation("volume-audio", (UiValue("gain", value),))
    ) == ("volume-audio", "--gain", str(value))


@pytest.mark.parametrize("route", ["/api/preview", "/api/jobs"])
def test_ui_api_rejects_oversized_integers_as_field_validation(route: str) -> None:
    application = UiApplication.create()
    try:
        response = application.handle(
            "POST",
            route,
            headers={TOKEN_HEADER: application.session.token},
            body=json.dumps(
                {
                    "command": "shrink-video",
                    "values": {
                        "source": "input.mov",
                        "output": "small.mp4",
                        "crf": 10**1000,
                    },
                }
            ).encode("utf-8"),
        )
        assert response.status == 422
        data = json.loads(response.body)
        assert data["error"] == "validation"
        assert data["issues"][0]["code"] == "nonfinite-number"
        assert data["issues"][0]["field"] == "crf"
        assert application.jobs.list() == ()
    finally:
        application.close()


def test_ui_compiler_rejects_fractional_integer_fields() -> None:
    field = UiField(
        "width",
        "Width",
        FieldKind.NUMBER,
        flags=("--width",),
        integer=True,
    )
    command = UiCommand(
        name="resize",
        category="video",
        summary="Resize video",
        fields=(field,),
    )

    with pytest.raises(UiValidationError) as caught:
        compile_invocation(
            _schema(command),
            UiInvocation("resize", (UiValue("width", 640.5),)),
        )

    assert caught.value.issues[0].code == "integer-required"


@pytest.mark.parametrize(
    ("value", "exclusive"),
    [(0, True), (-1, False)],
)
def test_ui_compiler_enforces_numeric_minimums(
    value: int,
    exclusive: bool,
) -> None:
    field = UiField(
        "duration",
        "Duration",
        FieldKind.NUMBER,
        flags=("--duration",),
        minimum=0,
        exclusive_minimum=exclusive,
    )
    command = UiCommand(
        name="trim",
        category="video",
        summary="Cut video",
        fields=(field,),
    )

    with pytest.raises(UiValidationError) as caught:
        compile_invocation(
            _schema(command),
            UiInvocation("trim", (UiValue("duration", value),)),
        )

    assert caught.value.issues[0].code == "below-minimum"


@pytest.mark.parametrize("token", ["--overwrite", "--ffmpeg", "--install", "--", "-"])
@pytest.mark.parametrize("flags", [(), ("--inputs",)])
def test_ui_compiler_rejects_controls_inside_multiple_values(
    token: str, flags: tuple[str, ...]
) -> None:
    field = UiField("sources", "Sources", FieldKind.TEXT, flags=flags, multiple=True)
    command = UiCommand(
        name="batch-transcode",
        category="video",
        summary="Batch videos",
        fields=(field,),
    )
    with pytest.raises(UiValidationError) as caught:
        compile_invocation(
            _schema(command),
            UiInvocation("batch-transcode", (UiValue("sources", ("clip.mov", token)),)),
        )
    issue = caught.value.issues[0]
    assert issue.code == "unsafe-option-value" and issue.field == "sources"
    assert "./" in issue.message and "absolute path" in issue.message


@pytest.mark.parametrize("token", ["--overwrite", "--ffmpeg=other-tool", "--install"])
def test_ui_compiler_rejects_option_like_positional_text(token: str) -> None:
    command = UiCommand(
        name="transcode",
        category="video",
        summary="Convert video",
        fields=(UiField("source", "Source", FieldKind.TEXT),),
    )
    with pytest.raises(UiValidationError) as caught:
        compile_invocation(
            _schema(command), UiInvocation("transcode", (UiValue("source", token),))
        )
    assert caught.value.issues[0].code == "unsafe-option-value"
    assert caught.value.issues[0].field == "source"


@pytest.mark.parametrize("route", ["/api/preview", "/api/jobs"])
@pytest.mark.parametrize(
    ("command", "field", "values"),
    [
        (
            "batch-transcode",
            "sources",
            {"sources": ["clip.mov", "--overwrite"], "output_dir": "ready"},
        ),
        (
            "batch-transcode",
            "sources",
            {"sources": ["clip.mov", "--ffmpeg", "other-tool"], "output_dir": "ready"},
        ),
        (
            "batch-transcode",
            "sources",
            {"sources": ["clip.mov", "--install"], "output_dir": "ready"},
        ),
        ("transcode", "source", {"source": "--overwrite", "output": "out.mp4"}),
        ("transcode", "source", {"source": "--ffmpeg=other-tool", "output": "out.mp4"}),
        ("transcode", "output", {"source": "clip.mov", "output": "--overwrite"}),
        (
            "package-hls",
            "renditions",
            {
                "source": "clip.mov",
                "output": "hls",
                "renditions": ["sd:640:360:800", "--overwrite"],
            },
        ),
        (
            "package-hls",
            "renditions",
            {
                "source": "clip.mov",
                "output": "hls",
                "renditions": ["sd:640:360:800", "--ffmpeg=other-tool"],
            },
        ),
    ],
)
def test_ui_preview_and_job_submission_cannot_turn_values_into_controls(
    route: str,
    command: str,
    field: str,
    values: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = UiApplication.create()

    def do_not_queue(arguments: tuple[str, ...], display: str) -> None:
        del arguments, display
        raise AssertionError("A rejected value must not reach the job queue")

    monkeypatch.setattr(application.jobs, "start", do_not_queue)
    try:
        response = application.handle(
            "POST",
            route,
            headers={TOKEN_HEADER: application.session.token},
            body=json.dumps({"command": command, "values": values}).encode("utf-8"),
        )
        assert response.status == 422
        data = json.loads(response.body)
        assert data["error"] == "validation"
        assert data["issues"][0]["code"] == "unsafe-option-value"
        assert data["issues"][0]["field"] == field
        assert application.jobs.list() == ()
    finally:
        application.close()


def test_safe_paths_keep_parser_controls_unchanged(tmp_path: Path) -> None:
    from flowmpeg.cli import build_parser

    sources = (
        "one clip.mov",
        "کلیپ.mov",
        "./--overwrite",
        "./--ffmpeg",
        str(tmp_path / "--install"),
    )
    invocation = UiInvocation(
        "batch-transcode",
        (UiValue("sources", sources), UiValue("output_dir", "ready copies")),
    )
    arguments = compile_invocation(build_ui_schema(), invocation)
    parsed = build_parser().parse_args(arguments)
    assert parsed.sources == list(sources)
    assert parsed.output_dir == "ready copies"
    assert parsed.overwrite is False and parsed.ffmpeg == "ffmpeg"
    single = compile_invocation(
        build_ui_schema(),
        UiInvocation(
            "transcode",
            (UiValue("source", "./--install"), UiValue("output", "safe copy.mp4")),
        ),
    )
    parsed_single = build_parser().parse_args(single)
    assert parsed_single.source == "./--install"
    assert parsed_single.overwrite is False and parsed_single.ffmpeg == "ffmpeg"


def test_scalar_option_text_cannot_become_a_parser_control() -> None:
    from flowmpeg.cli import build_parser

    arguments = compile_invocation(
        build_ui_schema(),
        UiInvocation(
            "transcode",
            (
                UiValue("source", "clip.mov"),
                UiValue("output", "out.mp4"),
                UiValue("ffmpeg", "--overwrite"),
            ),
        ),
    )
    assert "--ffmpeg=--overwrite" in arguments
    parsed = build_parser().parse_args(arguments)
    assert parsed.ffmpeg == "--overwrite"
    assert parsed.overwrite is False


def test_dash_prefixed_metadata_stays_a_literal_value() -> None:
    from flowmpeg.cli import build_parser

    arguments = compile_invocation(
        build_ui_schema(),
        UiInvocation(
            "tag-media",
            (
                UiValue("source", "clip.mp4"),
                UiValue("output", "tagged.mp4"),
                UiValue("title", "--install"),
            ),
        ),
    )
    parsed = build_parser().parse_args(arguments)
    assert parsed.title == "--install" and parsed.overwrite is False


def test_option_path_values_use_the_same_literal_filename_guard() -> None:
    field = UiField(
        "output",
        "Output",
        FieldKind.TEXT,
        flags=("--output",),
        path_role=PathRole.OUTPUT_FILE,
    )
    command = UiCommand(
        name="transcode", category="video", summary="Convert video", fields=(field,)
    )
    with pytest.raises(UiValidationError) as caught:
        compile_invocation(
            _schema(command),
            UiInvocation("transcode", (UiValue("output", "--overwrite"),)),
        )
    assert caught.value.issues[0].field == "output"


def test_negative_scientific_numeric_values_are_not_parsed_as_options() -> None:
    from flowmpeg.cli import build_parser

    arguments = compile_invocation(
        build_ui_schema(),
        UiInvocation(
            "volume-audio",
            (
                UiValue("source", "input.wav"),
                UiValue("output", "output.wav"),
                UiValue("gain_db", -1e-10),
            ),
        ),
    )
    assert "--gain-db=-1e-10" in arguments
    parsed = build_parser().parse_args(arguments)
    assert parsed.gain_db == -1e-10 and parsed.overwrite is False
