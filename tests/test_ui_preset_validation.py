from __future__ import annotations

import http.client
import json
import re
import threading
from pathlib import Path
from typing import Any

import pytest

from flowmpeg.cli import build_parser
from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.config import UiAddress
from flowmpeg.ui.invocation import parse_invocation
from flowmpeg.ui.invocation_compiler import compile_invocation
from flowmpeg.ui.preferences import MAX_PREFERENCES_BYTES, encode_preferences
from flowmpeg.ui.schema_builder import build_ui_schema
from flowmpeg.ui.server import create_server


def _preset(**changes: Any) -> dict[str, Any]:
    return {
        "id": "archive",
        "name": "Archive",
        "command": "grid",
        "values": {"sources": ["one.mov", "two.mov"]},
        **changes,
    }


def _values(presets: list[dict[str, Any]]) -> dict[str, Any]:
    return {"theme": "light", "favorites": ["grid"], "presets": presets}


@pytest.mark.parametrize("file_enabled", [False, True])
def test_preset_validation_does_not_write_or_change_preferences(
    tmp_path: Path, file_enabled: bool
) -> None:
    path = tmp_path / "preferences.json"
    app = UiApplication.create(preferences_file=str(path) if file_enabled else None)
    try:
        original = _values([])
        if app.preferences is not None:
            app.preferences.save(original)
        before = path.read_bytes() if file_enabled else None
        response = app.handle(
            "POST",
            "/api/preferences/validate",
            headers={"X-Flowmpeg-Token": app.session.token},
            body=json.dumps(_values([_preset()])).encode(),
        )
        assert response.status == 200
        assert json.loads(response.body) == {"valid": True}
        if file_enabled:
            assert path.read_bytes() == before
            assert app.preferences is not None and app.preferences.values == original
        else:
            assert not path.exists()
        assert app.jobs.list() == ()
    finally:
        app.close()


@pytest.mark.parametrize(
    "presets",
    [
        [_preset(values={"source": {"nested": True}})],
        [_preset(values={"sources": ["one.mov", 2]})],
        [_preset(values={"factor": float("inf")})],
        [_preset(values={"source": "\0"})],
        [_preset(values={"source": "x" * 4097})],
        [_preset(values={"sources": ["x"] * 1001})],
        [_preset(values={str(index): "x" for index in range(257)})],
        [_preset(values={"x" * 101: "x"})],
        [_preset(id="x" * 129)],
        [_preset(name="x" * 201)],
        [_preset(command="x" * 101)],
        [_preset(extra=True)],
        [_preset(), _preset()],
        [_preset(id=str(index)) for index in range(101)],
        [_preset(values={str(index): "\u00e9" * 4000 for index in range(3)})],
    ],
)
def test_preset_preflight_uses_the_storage_validator(
    tmp_path: Path, presets: list[dict[str, Any]]
) -> None:
    app = UiApplication.create(preferences_file=str(tmp_path / "preferences.json"))
    try:
        assert app.preferences is not None
        original = _values([])
        app.preferences.save(original)
        before = app.preferences.path.read_bytes()
        candidate = _values(presets)
        with pytest.raises(ValueError):
            encode_preferences(candidate)
        response = app.handle(
            "POST",
            "/api/preferences/validate",
            headers={"X-Flowmpeg-Token": app.session.token},
            body=json.dumps(candidate, ensure_ascii=False).encode(),
        )
        assert response.status == 400
        assert app.preferences.path.read_bytes() == before
        assert app.preferences.values == original
        with pytest.raises(ValueError):
            app.preferences.save(candidate)
    finally:
        app.close()


def test_preset_preflight_and_storage_share_the_exact_byte_boundary() -> None:
    values = {str(index): "x" * 4096 for index in range(15)}
    values["tail"] = ""
    document = _values([_preset(values=values)])
    padding = MAX_PREFERENCES_BYTES - len(encode_preferences(document))
    assert 0 < padding <= 4096
    values["tail"] = "x" * padding
    assert len(encode_preferences(document)) == MAX_PREFERENCES_BYTES
    values["tail"] += "x"
    with pytest.raises(ValueError, match="byte limit"):
        encode_preferences(document)


def test_preset_validation_requires_the_session_token() -> None:
    app = UiApplication.create()
    try:
        assert app.handle("POST", "/api/preferences/validate", body=b"{}").status == 403
    finally:
        app.close()


def test_preset_validation_rejects_a_foreign_origin() -> None:
    app = UiApplication.create()
    server = create_server(UiAddress(), app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    connection = http.client.HTTPConnection(
        server.bound_address.host, server.bound_address.port, timeout=3
    )
    try:
        connection.request(
            "POST",
            "/api/preferences/validate",
            body=json.dumps(_values([_preset()])),
            headers={
                "Content-Type": "application/json",
                "Origin": "https://example.com",
                "X-Flowmpeg-Token": app.session.token,
            },
        )
        response = connection.getresponse()
        assert response.status == 403
        response.read()
    finally:
        connection.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        app.close()


def test_documented_review_preset_passes_validation_and_builds() -> None:
    path = Path(__file__).parents[1] / "docs" / "ui-recipes.md"
    match = re.search(
        r"```json\n(.*?)\n```", path.read_text(encoding="utf-8"), re.DOTALL
    )
    assert match is not None
    presets = json.loads(match.group(1))
    encode_preferences(_values(presets))
    schema = build_ui_schema()
    invocation = parse_invocation(
        {
            "command": presets[0]["command"],
            "values": presets[0]["values"],
        }
    )
    arguments = compile_invocation(schema, invocation)
    assert arguments[:3] == ("grid", "cam-a.mov", "cam-b.mov")
    args = build_parser().parse_args(arguments)
    assert args.output == "review.mp4"
    assert args.columns == 2
