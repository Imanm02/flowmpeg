from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from flowmpeg.cli import main
from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.config import UiAddress
from flowmpeg.ui.preferences import MAX_PREFERENCES_BYTES, PreferencesFile
from flowmpeg.ui.server import create_server


def _values() -> dict[str, Any]:
    return {
        "theme": "dark",
        "favorites": ["grid"],
        "presets": [
            {
                "id": "camera",
                "name": "Camera review",
                "command": "grid",
                "values": {
                    "sources": ["caf\u00e9.mov", "tape.mkv"],
                    "cell_fit": "crop",
                    "crf": 0,
                    "overwrite": False,
                    "duration": None,
                    "output": "",
                },
            }
        ],
    }


def test_preferences_are_opt_in_and_store_no_startup_actions(tmp_path: Path) -> None:
    app = UiApplication.create()
    try:
        data = json.loads(app.handle("GET", "/api/preferences").body)
        assert data == {"enabled": False, "values": None, "warning": None}
        assert (
            app.handle(
                "POST",
                "/api/preferences",
                headers={"X-Flowmpeg-Token": app.session.token},
                body=b"{}",
            ).status
            == 409
        )
    finally:
        app.close()
    path = tmp_path / "preferences.json"
    store = PreferencesFile(path)
    try:
        assert not path.exists()
        store.save(_values())
    finally:
        store.close()
    app = UiApplication.create(preferences_file=str(path))
    try:
        assert (
            json.loads(app.handle("GET", "/api/preferences").body)["values"]
            == _values()
        )
        assert app.jobs.list() == ()
    finally:
        app.close()


def test_preferences_roundtrip_with_an_exclusive_writer(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    store = PreferencesFile(path)
    try:
        store.save(_values())
        assert path.stat().st_size <= MAX_PREFERENCES_BYTES
        assert store.values == _values()
        with pytest.raises(ValueError, match="Another UI"):
            PreferencesFile(path)
    finally:
        store.close()
    reopened = PreferencesFile(path)
    try:
        assert reopened.values == _values()
    finally:
        reopened.close()


@pytest.mark.parametrize(
    "patch",
    [
        {"theme": "unknown"},
        {"favorites": ["grid", "grid"]},
        {"presets": [None]},
        {
            "presets": [
                {
                    "id": "x",
                    "name": "x",
                    "command": "grid",
                    "values": {"crf": float("inf")},
                }
            ]
        },
        {"extra": True},
    ],
)
def test_invalid_updates_keep_the_previous_file(
    tmp_path: Path, patch: dict[str, Any]
) -> None:
    store = PreferencesFile(tmp_path / "settings.json")
    try:
        store.save(_values())
        previous = store.path.read_bytes()
        with pytest.raises(ValueError):
            store.save({**_values(), **patch})
        assert store.path.read_bytes() == previous
        assert store.values == _values()
    finally:
        store.close()


def test_storage_byte_limit_and_atomic_failure_keep_previous_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = PreferencesFile(tmp_path / "settings.json")
    try:
        store.save(_values())
        previous = store.path.read_bytes()
        large = _values()
        large["presets"][0]["values"] = {f"value-{i}": "x" * 4096 for i in range(20)}
        with pytest.raises(ValueError, match="64 KiB"):
            store.save(large)

        def deny(*args: Any) -> None:
            raise PermissionError("Test replacement was denied")

        monkeypatch.setattr("flowmpeg.ui.preferences.os.replace", deny)
        with pytest.raises(PermissionError):
            store.save({**_values(), "theme": "light"})
        assert store.path.read_bytes() == previous
        assert not list(tmp_path.glob(".preferences-*"))
    finally:
        store.close()


def test_corrupt_preferences_do_not_disable_jobs_or_replace_the_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "settings.json"
    path.write_bytes(b"invalid JSON")
    app = UiApplication.create(preferences_file=str(path))
    try:
        data = json.loads(app.handle("GET", "/api/preferences").body)
        assert data["enabled"] is False and data["warning"]
        assert app.jobs.list() == ()
        assert path.read_bytes() == b"invalid JSON"
    finally:
        app.close()


def test_preferences_api_requires_token_and_reports_bad_values(tmp_path: Path) -> None:
    app = UiApplication.create(preferences_file=str(tmp_path / "settings.json"))
    try:
        body = json.dumps(_values()).encode()
        assert app.handle("POST", "/api/preferences", body=body).status == 403
        headers = {"X-Flowmpeg-Token": app.session.token}
        assert (
            app.handle("POST", "/api/preferences", body=b"{}", headers=headers).status
            == 400
        )
        assert (
            app.handle("POST", "/api/preferences", body=body, headers=headers).status
            == 200
        )
        assert app.preferences is not None and app.preferences.values == _values()
    finally:
        app.close()


def test_cli_rejects_preferences_aliasing_history(tmp_path: Path) -> None:
    target = str(tmp_path / "settings.json")
    assert (
        main(
            [
                "ui",
                "--no-browser",
                "--history-file",
                target,
                "--preferences-file",
                target,
            ]
        )
        == 2
    )
    assert not Path(target).exists()


def test_preferences_write_failure_is_visible_and_keeps_jobs_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "settings.json"
    app = UiApplication.create(preferences_file=str(path))
    try:
        headers = {"X-Flowmpeg-Token": app.session.token}
        assert (
            app.handle(
                "POST",
                "/api/preferences",
                headers=headers,
                body=json.dumps(_values()).encode(),
            ).status
            == 200
        )
        previous = path.read_bytes()

        def deny(*args: Any) -> None:
            raise PermissionError("Test write was denied")

        monkeypatch.setattr("flowmpeg.ui.preferences.os.replace", deny)
        result = app.handle(
            "POST",
            "/api/preferences",
            headers=headers,
            body=json.dumps({**_values(), "theme": "light"}).encode(),
        )
        assert result.status == 503
        assert path.read_bytes() == previous
        assert app.handle("GET", "/api/jobs").status == 200
    finally:
        app.close()


def test_preferences_endpoint_keeps_origin_checks(tmp_path: Path) -> None:
    app = UiApplication.create(preferences_file=str(tmp_path / "settings.json"))
    server = create_server(UiAddress(), app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    connection = http.client.HTTPConnection(
        server.bound_address.host, server.bound_address.port, timeout=3
    )
    try:
        connection.request(
            "POST",
            "/api/preferences",
            body=json.dumps(_values()),
            headers={
                "Content-Type": "application/json",
                "Origin": "https://example.com",
                "X-Flowmpeg-Token": app.session.token,
            },
        )
        response = connection.getresponse()
        assert response.status == 403
        response.read()
        assert not (tmp_path / "settings.json").exists()
    finally:
        connection.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        app.close()
