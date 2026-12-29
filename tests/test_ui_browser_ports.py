import errno

import pytest

from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.config import UiAddress
from flowmpeg.ui.schema import UiSchema
from flowmpeg.ui.server import create_server
from flowmpeg.ui.session import UiSession


def _app() -> UiApplication:
    return UiApplication(UiSchema(1, (), ()), UiSession.create())


def test_automatic_browser_port_is_high_and_loopback() -> None:
    app = _app()
    server = create_server(UiAddress(), app)
    try:
        assert 16_384 <= server.bound_address.port <= 65_535
        assert server.bound_address.host == "127.0.0.1"
    finally:
        server.server_close()
        app.close()


@pytest.mark.parametrize("failure", [errno.EADDRINUSE, errno.EACCES])
def test_port_selection_retries_only_binding_conflicts(
    monkeypatch: pytest.MonkeyPatch, failure: int
) -> None:
    app = _app()
    ports: list[int] = []
    values = iter((0, 1))
    monkeypatch.setattr("flowmpeg.ui.server.secrets.randbelow", lambda _: next(values))

    def bind(address: UiAddress, application: UiApplication) -> object:
        ports.append(address.port)
        if len(ports) == 1:
            raise OSError(failure, "Busy or reserved test port")
        return object()

    monkeypatch.setattr("flowmpeg.ui.server.UiHttpServer", bind)
    try:
        create_server(UiAddress(), app)
        assert ports == [16_384, 16_385]
    finally:
        app.close()


def test_unrelated_bind_error_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app()

    def bind(*args: object) -> object:
        raise OSError(errno.EAFNOSUPPORT, "Unsupported address family")

    monkeypatch.setattr("flowmpeg.ui.server.UiHttpServer", bind)
    try:
        with pytest.raises(OSError, match="Unsupported address family"):
            create_server(UiAddress(), app)
    finally:
        app.close()


def test_explicit_port_does_not_use_random_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _app()
    observed: list[int] = []

    def bind(address: UiAddress, application: UiApplication) -> object:
        observed.append(address.port)
        return object()

    monkeypatch.setattr("flowmpeg.ui.server.UiHttpServer", bind)
    monkeypatch.setattr(
        "flowmpeg.ui.server.secrets.randbelow", lambda _: pytest.fail("No random port")
    )
    try:
        create_server(UiAddress(port=8123), app)
        assert observed == [8123]
    finally:
        app.close()


def test_automatic_port_attempts_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app()
    attempts: list[int] = []

    def bind(address: UiAddress, application: UiApplication) -> object:
        attempts.append(address.port)
        raise OSError(errno.EADDRINUSE, "Busy test port")

    monkeypatch.setattr("flowmpeg.ui.server.UiHttpServer", bind)
    try:
        with pytest.raises(OSError, match="No free high loopback port"):
            create_server(UiAddress(), app)
        assert len(attempts) == 32
    finally:
        app.close()
