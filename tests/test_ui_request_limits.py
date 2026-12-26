from __future__ import annotations

import http.client
import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import suppress

import pytest

from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.config import UiAddress
from flowmpeg.ui.http_types import ApiResponse
from flowmpeg.ui.jobs import JobManager
from flowmpeg.ui.schema import UiCommand, UiSchema
from flowmpeg.ui.server import UiHttpServer, create_server
from flowmpeg.ui.session import UiSession


@pytest.fixture
def limited_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[UiHttpServer]:
    monkeypatch.setattr("flowmpeg.ui.server.REQUEST_READ_TIMEOUT", 0.4)
    application = UiApplication(
        UiSchema(1, ("help",), (UiCommand("errors", "help", "List errors"),)),
        UiSession("test-token"),
        jobs=JobManager(runner=lambda job: 0),
    )
    server = create_server(UiAddress(port=0), application)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        application.close()


def _headers(server: UiHttpServer, method: str, route: str) -> bytes:
    return (
        f"{method} {route} HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{server.bound_address.port}\r\n"
        "X-Flowmpeg-Token: test-token\r\n"
    ).encode()


def _receive(connection: socket.socket) -> bytes:
    parts = []
    with suppress(ConnectionResetError):
        while part := connection.recv(65536):
            parts.append(part)
    return b"".join(parts)


@pytest.mark.parametrize("stage", ["headers", "body"])
def test_ui_closes_incomplete_requests_without_dispatching(
    limited_server: UiHttpServer, stage: str
) -> None:
    with socket.create_connection(
        (limited_server.bound_address.host, limited_server.bound_address.port),
        timeout=2,
    ) as connection:
        head = _headers(limited_server, "POST", "/api/jobs")
        if stage == "body":
            head += b"Content-Length: 50\r\n\r\n{"
        connection.sendall(head)
        response = _receive(connection)

    assert not response or b"408" in response.split(b"\r\n", 1)[0]
    assert limited_server.application.jobs.list() == ()


def test_ui_read_deadline_is_not_extended_by_dripping_bytes(
    limited_server: UiHttpServer,
) -> None:
    stopped = threading.Event()
    with socket.create_connection(
        (limited_server.bound_address.host, limited_server.bound_address.port),
        timeout=2,
    ) as connection:
        connection.sendall(
            _headers(limited_server, "POST", "/api/jobs")
            + b"Content-Length: 1000\r\n\r\n"
        )

        def drip() -> None:
            while not stopped.wait(0.03):
                try:
                    connection.sendall(b" ")
                except OSError:
                    return

        thread = threading.Thread(target=drip, daemon=True)
        started = time.monotonic()
        thread.start()
        try:
            response = _receive(connection)
        finally:
            stopped.set()
            thread.join(timeout=2)

    assert time.monotonic() - started < 1.5
    assert not response or b"408" in response.split(b"\r\n", 1)[0]
    assert limited_server.application.jobs.list() == ()


def test_ui_rejects_short_bodies_even_if_the_received_json_is_valid(
    limited_server: UiHttpServer,
) -> None:
    body = b'{"command":"errors","values":{}}'
    with socket.create_connection(
        (limited_server.bound_address.host, limited_server.bound_address.port),
        timeout=2,
    ) as connection:
        connection.sendall(
            _headers(limited_server, "POST", "/api/jobs")
            + f"Content-Length: {len(body) + 5}\r\n\r\n".encode()
            + body
        )
        connection.shutdown(socket.SHUT_WR)
        response = _receive(connection)

    assert b"400" in response.split(b"\r\n", 1)[0]
    assert b"incomplete-body" in response
    assert limited_server.application.jobs.list() == ()


@pytest.mark.parametrize(
    ("headers", "error"),
    [
        ((("Content-Length", "0"), ("Content-Length", "0")), "bad-length"),
        ((("Content-Length", "+1"),), "bad-length"),
        ((("Content-Length", "1, 1"),), "bad-length"),
        ((("Content-Length", "9" * 100),), "bad-length"),
        ((("Transfer-Encoding", "chunked"),), "bad-framing"),
        (
            (("Content-Length", "0"), ("Transfer-Encoding", "identity")),
            "bad-framing",
        ),
    ],
)
def test_ui_rejects_ambiguous_framing_before_reading_a_body(
    limited_server: UiHttpServer,
    headers: tuple[tuple[str, str], ...],
    error: str,
) -> None:
    connection = http.client.HTTPConnection(
        limited_server.bound_address.host, limited_server.bound_address.port, timeout=2
    )
    try:
        connection.putrequest("POST", "/api/jobs")
        connection.putheader("X-Flowmpeg-Token", "test-token")
        for name, value in headers:
            connection.putheader(name, value)
        connection.endheaders()
        response = connection.getresponse()

        assert response.status == 400
        assert json.loads(response.read())["error"] == error
        assert response.getheader("X-Content-Type-Options") == "nosniff"
        assert limited_server.application.jobs.list() == ()
    finally:
        connection.close()


def test_ui_read_deadline_does_not_limit_application_work(
    monkeypatch: pytest.MonkeyPatch, limited_server: UiHttpServer
) -> None:
    original = UiApplication.handle

    def delayed_handle(
        self: UiApplication,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes = b"",
    ) -> ApiResponse:
        time.sleep(0.6)
        return original(self, method, path, headers=headers, body=body)

    monkeypatch.setattr(UiApplication, "handle", delayed_handle)
    connection = http.client.HTTPConnection(
        limited_server.bound_address.host, limited_server.bound_address.port, timeout=2
    )
    try:
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read())["status"] == "ok"
    finally:
        connection.close()
