"""Loopback HTTP server for the local Flowmpeg interface."""

from __future__ import annotations

import errno
import re
import secrets
import socket
import threading
from contextlib import suppress
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast
from urllib.parse import urlsplit

from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.config import UiAddress
from flowmpeg.ui.http_types import ApiResponse, json_response
from flowmpeg.ui.request_data import MAX_JSON_BYTES

REQUEST_READ_TIMEOUT = 10.0

_LOOPBACK_AUTHORITY = re.compile(
    r"(localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?",
    re.IGNORECASE | re.ASCII,
)


class UiHttpServer(ThreadingHTTPServer):
    """A threaded loopback server carrying one UI application."""

    daemon_threads = True

    def __init__(self, address: UiAddress, application: UiApplication) -> None:
        self.application = application
        super().__init__((address.host, address.port), UiRequestHandler)

    @property
    def bound_address(self) -> UiAddress:
        """Return the address selected by the operating system."""

        host, port = self.server_address[:2]
        return UiAddress(str(host), int(port))


class UiHttpServerV6(UiHttpServer):
    """IPv6 form of the local UI server."""

    address_family = socket.AF_INET6


class UiRequestHandler(BaseHTTPRequestHandler):
    """Translate HTTP requests into application router calls."""

    server_version = "FlowmpegUI"

    def setup(self) -> None:
        """Apply an inactivity limit to socket reads and writes."""

        super().setup()
        self.connection.settimeout(REQUEST_READ_TIMEOUT)

    def handle_one_request(self) -> None:
        """Give headers and the body one shared absolute read deadline."""

        self._read_lock = threading.Lock()
        self._reading_request = True
        self._read_expired = False
        self._read_timer = threading.Timer(REQUEST_READ_TIMEOUT, self._expire_read)
        self._read_timer.daemon = True
        self._read_timer.start()
        try:
            super().handle_one_request()
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        finally:
            self._finish_read()

    def _expire_read(self) -> None:
        with self._read_lock:
            if not self._reading_request:
                return
            self._read_expired = True
            self.close_connection = True
            with suppress(OSError):
                self.connection.shutdown(socket.SHUT_RD)

    def _finish_read(self) -> bool:
        with self._read_lock:
            self._reading_request = False
            self._read_timer.cancel()
            return not self._read_expired

    def _reject_body(self, code: str, message: str, status: int = 400) -> None:
        self.close_connection = True
        self._send(
            json_response(
                {"error": code, "message": message}, status=status
            ).with_security_headers()
        )

    def log_message(self, format: str, *args: object) -> None:
        """Keep routine browser polling out of the terminal."""

        del format, args

    def do_GET(self) -> None:
        """Serve an application GET route."""

        if not self._finish_read():
            self._reject_body("request-timeout", "Request read deadline exceeded", 408)
            return
        if not self._accept_request_origin():
            return
        self._send(self._application.handle("GET", urlsplit(self.path).path))

    def do_POST(self) -> None:
        """Serve an application POST route with a bounded body."""

        if not self._accept_request_origin(check_origin=True):
            return
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get_all("Transfer-Encoding", []):
            self._reject_body("bad-framing", "Transfer-Encoding is not supported")
            return
        raw_length = lengths[0] if len(lengths) == 1 else "0"
        if len(lengths) > 1 or not re.fullmatch(r"[0-9]{1,10}", raw_length):
            self._reject_body("bad-length", "Invalid Content-Length")
            return
        length = int(raw_length)
        if length < 0 or length > MAX_JSON_BYTES:
            self._reject_body("body-too-large", "Request body is too large", 413)
            return
        try:
            body = self.rfile.read(length)
        except TimeoutError:
            self._reject_body("request-timeout", "Request read deadline exceeded", 408)
            return
        if not self._finish_read():
            self._reject_body("request-timeout", "Request read deadline exceeded", 408)
            return
        if len(body) != length:
            self._reject_body(
                "incomplete-body", "Request body ended before Content-Length"
            )
            return
        headers = {name: value for name, value in self.headers.items()}
        response = self._application.handle(
            "POST",
            urlsplit(self.path).path,
            headers=headers,
            body=body,
        )
        self._send(response)

    def _accept_request_origin(self, *, check_origin: bool = False) -> bool:
        """Reject foreign authorities before exposing a token or reading a body."""

        hosts = self.headers.get_all("Host", [])
        port = cast(UiHttpServer, self.server).bound_address.port
        authority = _loopback_authority(hosts[0], port) if len(hosts) == 1 else None
        if authority is None:
            self._reject_origin(
                "invalid-host", "Host must identify this loopback server"
            )
            return False
        if check_origin:
            origins = self.headers.get_all("Origin", [])
            if origins and (
                len(origins) != 1 or _http_origin(origins[0], port) != authority
            ):
                self._reject_origin(
                    "invalid-origin", "Origin must match this local page"
                )
                return False
        return True

    def _reject_origin(self, code: str, message: str) -> None:
        self.close_connection = True
        self._send(
            json_response(
                {"error": code, "message": message}, status=403
            ).with_security_headers()
        )

    def _send(self, response: ApiResponse) -> None:
        self._finish_read()
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        for name, value in response.headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(response.body)

    @property
    def _application(self) -> UiApplication:
        return cast(UiHttpServer, self.server).application


def create_server(address: UiAddress, application: UiApplication) -> UiHttpServer:
    """Bind a local UI server without starting its request loop."""

    server_type = UiHttpServerV6 if address.host == "::1" else UiHttpServer
    if address.port:
        return server_type(address, application)
    # Some system ephemeral ranges include ports that browsers refuse to open.
    for _ in range(32):
        candidate = replace(address, port=16_384 + secrets.randbelow(49_152))
        try:
            return server_type(candidate, application)
        except OSError as error:
            if error.errno not in {errno.EADDRINUSE, errno.EACCES}:
                raise
    raise OSError(errno.EADDRINUSE, "No free high loopback port was found")


def _loopback_authority(value: str, bound_port: int) -> tuple[str, int] | None:
    match = _LOOPBACK_AUTHORITY.fullmatch(value)
    if match is None:
        return None
    host, raw_port = match.groups()
    port = 80 if raw_port is None else int(raw_port)
    return (host.lower(), port) if port == bound_port else None


def _http_origin(value: str, bound_port: int) -> tuple[str, int] | None:
    scheme, separator, authority = value.partition("://")
    if separator != "://" or scheme.lower() != "http":
        return None
    return _loopback_authority(authority, bound_port)


__all__ = ["UiHttpServer", "UiRequestHandler", "create_server"]
