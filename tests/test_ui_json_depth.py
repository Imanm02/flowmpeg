import http.client
import json
import threading
from contextlib import closing

import pytest

from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.config import UiAddress
from flowmpeg.ui.request_data import MAX_JSON_DEPTH, decode_json_body
from flowmpeg.ui.schema import UiSchema
from flowmpeg.ui.server import create_server
from flowmpeg.ui.session import UiSession


@pytest.mark.parametrize("depth", [1, MAX_JSON_DEPTH])
def test_ui_request_accepts_nesting_at_the_limit(depth: int) -> None:
    decoded = decode_json_body(b"[" * depth + b"0" + b"]" * depth)

    for _ in range(depth):
        assert isinstance(decoded, list) and len(decoded) == 1
        decoded = decoded[0]
    assert decoded == 0


@pytest.mark.parametrize("depth", [MAX_JSON_DEPTH + 1, 10_000])
def test_ui_request_rejects_deep_json_before_decoding(
    monkeypatch: pytest.MonkeyPatch, depth: int
) -> None:
    def unexpected_decode(*args: object, **kwargs: object) -> object:
        pytest.fail("JSON decoder ran before the nesting check")

    monkeypatch.setattr("flowmpeg.ui.request_data.json.loads", unexpected_decode)
    with pytest.raises(ValueError, match="nesting exceeds"):
        decode_json_body(b"[" * depth + b"0" + b"]" * depth)


def test_ui_request_depth_check_ignores_quoted_brackets_and_escapes() -> None:
    message = '{["\\' * (MAX_JSON_DEPTH + 10)
    data = {"message": message, "path": "C:\\media\\exports\\"}

    assert decode_json_body(json.dumps(data).encode()) == data


def test_ui_request_depth_check_counts_objects_and_arrays_together() -> None:
    body = b'{"items":[' * (MAX_JSON_DEPTH // 2) + b"0" + b"]}" * (MAX_JSON_DEPTH // 2)

    assert isinstance(decode_json_body(body), dict)
    with pytest.raises(ValueError, match="nesting exceeds"):
        decode_json_body(b"[" + body + b"]")


def test_ui_request_maps_decoder_recursion_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_decode(*args: object, **kwargs: object) -> object:
        raise RecursionError("decoder nesting failure")

    monkeypatch.setattr("flowmpeg.ui.request_data.json.loads", fail_decode)
    with pytest.raises(ValueError, match="nesting is too deep"):
        decode_json_body(b"{}")


@pytest.mark.parametrize(
    ("endpoint", "error_code"),
    [
        ("/api/preview", "bad-request"),
        ("/api/jobs", "bad-request"),
        ("/api/files", "file-request"),
        ("/api/directories", "folder-request"),
    ],
)
def test_ui_endpoints_return_validation_errors_for_deep_json(
    endpoint: str, error_code: str
) -> None:
    application = UiApplication(UiSchema(1, (), ()), UiSession("test-token"))
    try:
        response = application.handle(
            "POST",
            endpoint,
            headers={"X-Flowmpeg-Token": "test-token"},
            body=b"[" * 10_000 + b"0" + b"]" * 10_000,
        )

        assert response.status == 400
        data = json.loads(response.body)
        assert data["error"] == error_code
        assert "nesting exceeds" in data["message"]
        assert application.jobs.list() == ()
    finally:
        application.close()


def test_ui_http_server_keeps_serving_after_a_deep_json_request() -> None:
    application = UiApplication(UiSchema(1, (), ()), UiSession("test-token"))
    server = create_server(UiAddress(port=0), application)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with closing(
            http.client.HTTPConnection(
                server.bound_address.host, server.bound_address.port, timeout=2
            )
        ) as connection:
            connection.request(
                "POST",
                "/api/jobs",
                body=b"[" * 10_000 + b"0" + b"]" * 10_000,
                headers={
                    "Content-Type": "application/json",
                    "X-Flowmpeg-Token": "test-token",
                },
            )
            response = connection.getresponse()
            assert response.status == 400
            assert "nesting exceeds" in json.loads(response.read())["message"]
        with closing(
            http.client.HTTPConnection(
                server.bound_address.host, server.bound_address.port, timeout=2
            )
        ) as connection:
            connection.request("GET", "/api/health")
            response = connection.getresponse()
            assert response.status == 200
            assert json.loads(response.read())["status"] == "ok"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        application.close()
