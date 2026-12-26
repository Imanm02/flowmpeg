from __future__ import annotations

import http.client
import json
import socket
import threading
from collections.abc import Iterator

import pytest

from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.config import UiAddress
from flowmpeg.ui.schema import UiSchema
from flowmpeg.ui.server import UiHttpServer, create_server
from flowmpeg.ui.session import UiSession


@pytest.fixture
def local_server() -> Iterator[UiHttpServer]:
    application = UiApplication(UiSchema(1, (), ()), UiSession("test-token"))
    server = create_server(UiAddress(), application)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        application.close()
        thread.join(timeout=2)


def _request(
    server: UiHttpServer,
    *,
    hosts: tuple[str, ...],
    method: str = "GET",
    path: str = "/",
    origins: tuple[str, ...] = (),
    authorized: bool = True,
    body_length: int | None = None,
) -> tuple[int, dict[str, object] | str]:
    connection = http.client.HTTPConnection(
        server.bound_address.host, server.bound_address.port, timeout=2
    )
    try:
        connection.putrequest(method, path, skip_host=True)
        for host in hosts:
            connection.putheader("Host", host)
        for origin in origins:
            connection.putheader("Origin", origin)
        if authorized:
            connection.putheader("X-Flowmpeg-Token", "test-token")
        if body_length is not None:
            connection.putheader("Content-Length", str(body_length))
        connection.endheaders()
        response = connection.getresponse()
        text = response.read().decode("utf-8")
        if response.getheader("Content-Type", "").startswith("application/json"):
            return response.status, json.loads(text)
        return response.status, text
    finally:
        connection.close()


@pytest.mark.parametrize("path", ["/", "/api/jobs", "/api/schema", "/api/health"])
def test_foreign_host_cannot_read_index_or_local_data(
    local_server: UiHttpServer, path: str
) -> None:
    status, body = _request(local_server, hosts=("untrusted.example",), path=path)
    assert status == 403
    assert isinstance(body, dict) and body["error"] == "invalid-host"
    assert "test-token" not in str(body)


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "localhost:1",
        "localhost:0",
        "localhost:65536",
        "localhost:abc",
        "localhost:1,localhost:1",
        "example-user@localhost",
        "localhost/path",
        "localhost#fragment",
        "localhost?query",
        "localhost\\other",
        "[::1]junk",
        "::1",
    ],
)
def test_malformed_or_wrong_port_host_is_rejected(
    local_server: UiHttpServer, host: str
) -> None:
    status, body = _request(local_server, hosts=(host,))
    assert status == 403
    assert isinstance(body, dict) and body["error"] == "invalid-host"


@pytest.mark.parametrize("count", [0, 2])
def test_missing_or_duplicate_host_is_rejected(
    local_server: UiHttpServer, count: int
) -> None:
    host = f"localhost:{local_server.bound_address.port}"
    status, _ = _request(local_server, hosts=(host,) * count)
    assert status == 403


@pytest.mark.parametrize("host", ["localhost", "LOCALHOST", "127.0.0.1", "[::1]"])
def test_loopback_host_aliases_with_the_bound_port_are_accepted(
    local_server: UiHttpServer, host: str
) -> None:
    status, body = _request(
        local_server, hosts=(f"{host}:{local_server.bound_address.port}",)
    )
    assert status == 200
    assert isinstance(body, str) and "test-token" in body


@pytest.mark.parametrize(
    "origin",
    [
        "http://untrusted.example",
        "null",
        "https://localhost:{port}",
        "http://localhost:1",
        "http://localhost:{port}/",
        "http://example-user@localhost:{port}",
        "http://localhost:{port}?query",
    ],
)
def test_foreign_origin_is_rejected_even_with_a_valid_token(
    local_server: UiHttpServer, origin: str
) -> None:
    host = f"localhost:{local_server.bound_address.port}"
    status, body = _request(
        local_server,
        method="POST",
        path="/api/jobs/clear",
        hosts=(host,),
        origins=(origin.format(port=local_server.bound_address.port),),
    )
    assert status == 403
    assert isinstance(body, dict) and body["error"] == "invalid-origin"


def test_duplicate_origin_is_rejected(local_server: UiHttpServer) -> None:
    host = f"localhost:{local_server.bound_address.port}"
    status, _ = _request(
        local_server,
        method="POST",
        path="/api/jobs/clear",
        hosts=(host,),
        origins=(f"http://{host}",) * 2,
    )
    assert status == 403


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_matching_local_origin_is_accepted(
    local_server: UiHttpServer, host: str
) -> None:
    authority = f"{host}:{local_server.bound_address.port}"
    status, body = _request(
        local_server,
        method="POST",
        path="/api/jobs/clear",
        hosts=(authority,),
        origins=(f"http://{authority}",),
    )
    assert status == 200
    assert body == {"cleared": 0}


def test_local_origin_does_not_replace_launch_token(local_server: UiHttpServer) -> None:
    authority = f"localhost:{local_server.bound_address.port}"
    status, body = _request(
        local_server,
        method="POST",
        path="/api/jobs/clear",
        hosts=(authority,),
        origins=(f"http://{authority}",),
        authorized=False,
    )
    assert status == 403
    assert isinstance(body, dict) and body["error"] == "invalid-token"


def test_foreign_host_is_rejected_before_reading_post_body(
    local_server: UiHttpServer,
) -> None:
    status, body = _request(
        local_server,
        method="POST",
        path="/api/jobs/clear",
        hosts=("untrusted.example",),
        body_length=1_000_000,
    )
    assert status == 403
    assert isinstance(body, dict) and body["error"] == "invalid-host"


def test_ipv6_server_accepts_its_local_authority() -> None:
    if not socket.has_ipv6:
        pytest.skip("IPv6 is unavailable")
    application = UiApplication(UiSchema(1, (), ()), UiSession("test-token"))
    try:
        server = create_server(UiAddress(host="::1"), application)
    except OSError:
        application.close()
        pytest.skip("IPv6 loopback is unavailable")
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    try:
        authority = f"[::1]:{server.bound_address.port}"
        status, body = _request(
            server,
            method="POST",
            path="/api/jobs/clear",
            hosts=(authority,),
            origins=(f"http://{authority}",),
        )
        assert status == 200 and body == {"cleared": 0}
    finally:
        server.shutdown()
        server.server_close()
        application.close()
        thread.join(timeout=2)
