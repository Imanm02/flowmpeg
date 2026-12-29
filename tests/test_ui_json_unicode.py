import errno
import json
import os
from pathlib import Path

import pytest

from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.files import DirectoryListing, FileEntry
from flowmpeg.ui.http_types import json_response
from flowmpeg.ui.schema import FieldKind, UiCommand, UiField, UiSchema
from flowmpeg.ui.session import UiSession


@pytest.mark.parametrize(
    "value",
    [
        "caf\u00e9",
        "\u0648\u06cc\u062f\u06cc\u0648",
        "\U0001d11e",
        "clip-\udcff.mov",
        "\ud800",
    ],
)
def test_ui_json_response_keeps_unicode_and_surrogate_values(value: str) -> None:
    response = json_response({"source": value})

    assert response.status == 200
    assert response.content_type == "application/json; charset=utf-8"
    assert json.loads(response.body.decode("utf-8")) == {"source": value}


@pytest.mark.parametrize("value", ["clip-\udcff.mov", "\ud800.mov"])
def test_ui_preview_returns_valid_json_for_escaped_surrogate_paths(value: str) -> None:
    command = UiCommand(
        "probe",
        "inspect",
        "Inspect media",
        fields=(UiField("source", "Source", FieldKind.TEXT, required=True),),
    )
    application = UiApplication(
        UiSchema(1, ("inspect",), (command,)), UiSession("test-token")
    )
    try:
        response = application.handle(
            "POST",
            "/api/preview",
            headers={"X-Flowmpeg-Token": "test-token"},
            body=json.dumps({"command": "probe", "values": {"source": value}}).encode(),
        )

        assert response.status == 200
        data = json.loads(response.body.decode("utf-8"))
        assert data["arguments"] == ["probe", value]
        assert value in data["display"]
    finally:
        application.close()


def test_ui_directory_response_preserves_surrogate_paths_on_every_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "camera-\udcff.mov"
    path = str(tmp_path / name)
    listing = DirectoryListing(
        str(tmp_path),
        str(tmp_path.parent),
        (FileEntry(name, path, False, 0, None),),
        False,
    )
    monkeypatch.setattr("flowmpeg.ui.application.list_directory", lambda _: listing)
    application = UiApplication(UiSchema(1, (), ()), UiSession("test-token"))
    try:
        response = application.handle(
            "POST",
            "/api/files",
            headers={"X-Flowmpeg-Token": "test-token"},
            body=json.dumps({"path": str(tmp_path)}).encode(),
        )
        assert response.status == 200
        entry = json.loads(response.body.decode("utf-8"))["entries"][0]
        assert entry["name"] == name and entry["path"] == path
    finally:
        application.close()


@pytest.mark.skipif(
    os.name == "nt", reason="POSIX filenames can contain non-UTF-8 bytes"
)
def test_ui_lists_a_non_utf8_filename_without_losing_its_path(tmp_path: Path) -> None:
    source_name = b"camera-\xff.mov"
    source_path = os.fsencode(tmp_path) + b"/" + source_name
    try:
        descriptor = os.open(source_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except OSError as error:
        if error.errno == errno.EILSEQ:
            pytest.skip("This filesystem requires valid encoded filenames")
        raise
    os.close(descriptor)
    application = UiApplication(UiSchema(1, (), ()), UiSession("test-token"))
    try:
        response = application.handle(
            "POST",
            "/api/files",
            headers={"X-Flowmpeg-Token": "test-token"},
            body=json.dumps({"path": str(tmp_path)}).encode(),
        )

        assert response.status == 200
        data = json.loads(response.body.decode("utf-8"))
        assert len(data["entries"]) == 1
        assert os.fsencode(data["entries"][0]["name"]) == source_name
        assert os.fsencode(data["entries"][0]["path"]) == source_path
    finally:
        application.close()
