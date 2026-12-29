from pathlib import Path

import pytest

from flowmpeg import (
    CompilationError,
    GraphError,
    StreamKind,
    apply_filter,
    input,
    output,
)
from flowmpeg.compiler import serialize_filter_value
from flowmpeg.diagnostics import redact_text
from flowmpeg.model import FilterValue, expr


def test_direct_streams_compile_with_scoped_arguments() -> None:
    source = input("input file.mp4", "-ss", "2")
    plan = output(
        source.video(),
        source.audio(),
        to="output.mp4",
        args=("-c:v", "libx264"),
        global_args=("-loglevel", "warning"),
    )
    assert plan.raw_argv() == (
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        "-n",
        "-loglevel",
        "warning",
        "-ss",
        "2",
        "-i",
        "input file.mp4",
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-c:v",
        "libx264",
        "output.mp4",
    )


@pytest.mark.parametrize("option", ["-i", "-i=extra.mp4"])
def test_input_arguments_cannot_change_input_order(option: str) -> None:
    with pytest.raises(GraphError, match="cannot add another input"):
        input("actual.mp4", option, "extra.mp4")


@pytest.mark.parametrize(
    "option",
    [
        "-filter_complex",
        "-lavfi",
        "-map",
        "-n",
        "-progress=pipe:2",
        "-stats",
        "-stdin",
        "-y",
    ],
)
def test_global_arguments_cannot_override_plan_structure(option: str) -> None:
    with pytest.raises(GraphError, match="Global arguments cannot set"):
        output(
            input("movie.mp4").video(),
            to="copy.mp4",
            global_args=(option,),
        )


@pytest.mark.parametrize(
    "option",
    ["-filter_complex", "-i=extra.mp4", "-map", "-progress", "-y"],
)
def test_output_arguments_cannot_override_plan_structure(option: str) -> None:
    with pytest.raises(GraphError, match="Output arguments cannot set"):
        output(input("movie.mp4").video(), to="copy.mp4", args=(option,))


@pytest.mark.parametrize(
    "option",
    ["-filter_complex", "-map", "-nostats", "-progress", "-stats_period"],
)
def test_input_arguments_cannot_override_runner_structure(option: str) -> None:
    with pytest.raises(GraphError, match="Input arguments cannot set"):
        output(input("movie.mp4", option).video(), to="copy.mp4")


def test_optional_input_audio_compiles_to_optional_map() -> None:
    source = input("silent.mp4")
    plan = output(source.video(), source.audio(optional=True), to="copy.mp4")

    argv = plan.raw_argv()
    assert ("-map", "0:a:0?") in tuple(zip(argv, argv[1:], strict=False))


def test_optional_input_streams_cannot_feed_filters() -> None:
    audio = input("maybe-silent.mp4").audio(optional=True)

    with pytest.raises(GraphError, match="cannot feed filters"):
        audio.filter("volume", volume=0.5)


def test_filter_graph_uses_deterministic_typed_labels() -> None:
    video = input("movie.mp4").video().filter("scale", 1280, -2)
    plan = output(video, to="scaled.mp4")

    assert plan.filter_graph() == "[0:v:0]scale=1280:-2[v0]"
    assert plan.raw_argv()[-3:] == ("-map", "[v0]", "scaled.mp4")


def test_multi_input_filter_compiles_in_stream_order() -> None:
    background = input("movie.mp4").video()
    foreground = input("logo.png").video()
    options: dict[str, FilterValue] = {"x": expr("W-w-20"), "y": 20}
    (composite,) = apply_filter(
        (background, foreground),
        "overlay",
        output_kinds=(StreamKind.VIDEO,),
        options=options,
    )

    plan = output(composite, to="branded.mp4")

    assert plan.filter_graph() == ("[0:v:0][1:v:0]overlay=x=W-w-20:y=20[v0]")


def test_filter_values_escape_graph_separators() -> None:
    assert serialize_filter_value(r"a:b,c;[x]'\tail") == (
        r"a\\:b\,c\;\[x\]\\\'\\\\tail"
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (":", "\\" * 2 + ":"),
        ("'", "\\" * 3 + "'"),
        ("\\", "\\" * 4),
        (",;[]", r"\,\;\[\]"),
        (" ", "\\" * 3 + " "),
        ("\t\r\n", "\\" * 3 + "\t" + "\\" * 3 + "\r" + "\\" * 3 + "\n"),
    ],
)
def test_filter_values_preserve_both_parser_layers(value: str, expected: str) -> None:
    assert serialize_filter_value(value) == expected
    assert serialize_filter_value(expr(value)) == expected


def test_overwrite_returns_a_new_plan() -> None:
    source = input("movie.mp4").video()
    original = output(source, to="copy.mp4")

    replacement = original.overwrite()

    assert original.raw_argv()[3] == "-n"
    assert replacement.raw_argv()[3] == "-y"


def test_display_redacts_url_credentials_and_headers() -> None:
    source = input(
        "https://example-user:REDACT_ME@example.com/live",
        "-headers",
        "Authorization: REDACT_ME",
    )
    plan = output(source.video(), to="capture.mp4")

    command = plan.command()

    assert "REDACT_ME" not in command
    assert "<redacted>" in command

    plain = "x" * 50_000
    assert redact_text(plain) == plain
    assert (
        redact_text(plain + " https://example-user:private@example.com/file")
        == plain + " https://<redacted>@example.com/file"
    )
    scheme = "a" * 200
    assert (
        redact_text(f"{scheme}://example-user:private@example.com/file")
        == f"{scheme}://<redacted>@example.com/file"
    )


@pytest.mark.parametrize(
    "query",
    [
        "token=REDACT_ME",
        "access_token=REDACT_ME",
        "api_key=REDACT_ME",
        "sig=REDACT_ME",
        "signature=REDACT_ME",
        "X-Amz-Signature=REDACT_ME",
        "X-Amz-Security-Token=REDACT_ME",
        "X-Goog-Signature=REDACT_ME",
        "Policy=REDACT_ME",
    ],
)
def test_display_redacts_signed_url_queries(query: str) -> None:
    source = input(f"https://example.com/live?quality=high&{query}")
    command = output(source.video(), to="capture.mp4").command()

    assert "REDACT_ME" not in command
    assert "quality=high" in command
    assert "<redacted>" in command


def test_plan_explanation_redacts_input_and_output_urls() -> None:
    source = input("https://user:REDACT_ME@example.com/live?token=REDACT_ME")
    plan = output(
        source.video(),
        to="https://example.com/upload?signature=REDACT_ME",
    )

    explanation = plan.explain()

    assert "REDACT_ME" not in explanation
    assert explanation.count("<redacted>") == 3


def test_unconnected_split_output_is_rejected() -> None:
    first, _ = input("movie.mp4").video().split()

    with pytest.raises(CompilationError, match="not connected"):
        output(first, to="first.mp4").compile()


def test_reused_filter_output_requires_split() -> None:
    scaled = input("movie.mp4").video().filter("scale", 640, -2)
    plan = output(scaled, to="first.mp4").add_output(
        scaled,
        to="second.mp4",
    )

    with pytest.raises(CompilationError, match="requires split"):
        plan.compile()


def test_deep_filter_chain_compiles_without_recursion() -> None:
    stream = input("movie.mp4").video()
    for _ in range(1_000):
        stream = stream.filter("null")

    graph = output(stream, to="copy.mp4").filter_graph()

    assert graph is not None
    assert graph.count("null") == 1_000


def test_unordered_raw_arguments_are_rejected() -> None:
    with pytest.raises(GraphError, match="stable order"):
        output(input("movie.mp4").video(), to="copy.mp4", args={"-an"})


def test_local_output_aliases_are_rejected() -> None:
    source = input("in.mp4")
    plan = output(source.video(), to="out.mp4")
    absolute_alias = Path.cwd() / "out.mp4"

    with pytest.raises(GraphError, match="must be unique"):
        plan.add_output(source.video(), to=absolute_alias)


def test_output_cannot_alias_an_input() -> None:
    source_path = Path.cwd() / "same.mp4"
    source = input(source_path)

    with pytest.raises(GraphError, match="cannot replace a plan input"):
        output(source.video(), to="same.mp4")


def test_compilation_checks_aliases_in_the_selected_working_directory(
    tmp_path: Path,
) -> None:
    source = input(tmp_path / "same.mp4")
    plan = output(source.video(), to="same.mp4")

    with pytest.raises(GraphError, match="cannot replace a plan input"):
        plan.compile(cwd=tmp_path)


def test_compilation_keeps_exact_path_arguments_with_a_working_directory(
    tmp_path: Path,
) -> None:
    plan = output(input("input.mp4").video(), to="output.mp4")
    assert plan.compile(cwd=tmp_path).argv == plan.raw_argv()


def test_compilation_rejects_output_aliases_in_the_working_directory(
    tmp_path: Path,
) -> None:
    source = input("input.mp4")
    plan = output(source.video(), to="output.mp4").add_output(
        source.video(), to=tmp_path / "output.mp4"
    )

    with pytest.raises(GraphError, match="must be unique"):
        plan.compile(cwd=tmp_path)


def test_file_protocol_output_cannot_alias_an_input(tmp_path: Path) -> None:
    source_path = tmp_path / "same.mp4"
    source = input(source_path)

    with pytest.raises(GraphError, match="cannot replace a plan input"):
        output(source.video(), to=f"file:{source_path}")


@pytest.mark.parametrize("name", ["clip%20name.mp4", "clip#name.mp4"])
def test_file_protocol_keeps_literal_filename_text(tmp_path: Path, name: str) -> None:
    source_path = tmp_path / name
    source = input(source_path)

    with pytest.raises(GraphError, match="cannot replace a plan input"):
        output(source.video(), to=f"file:{source_path}")


def test_existing_hardlink_outputs_are_not_unique(tmp_path: Path) -> None:
    first = tmp_path / "first.mp4"
    second = tmp_path / "second.mp4"
    first.touch()
    second.hardlink_to(first)
    source = input("in.mp4")

    with pytest.raises(GraphError, match="must be unique"):
        output(source.video(), to=first).add_output(source.video(), to=second)


def test_symlink_output_cannot_alias_an_input(tmp_path: Path) -> None:
    source_path = tmp_path / "source.mp4"
    alias_path = tmp_path / "alias.mp4"
    source_path.touch()
    try:
        alias_path.symlink_to(source_path)
    except OSError:
        pytest.skip("Creating symlinks is not permitted")

    with pytest.raises(GraphError, match="cannot replace a plan input"):
        output(input(source_path).video(), to=alias_path)
