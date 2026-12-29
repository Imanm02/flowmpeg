from __future__ import annotations

import http.client
import io
import runpy
import ssl
import urllib.error
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

ROOT = Path(__file__).parents[1]
URL = "https://example.com/ffmpeg-source.tar.xz"


@pytest.fixture
def downloader(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Callable[[str, Path], None], list[float]]:
    module = runpy.run_path(str(ROOT / "scripts/build_ffmpeg.py"))
    waits: list[float] = []
    monkeypatch.setattr("time.sleep", waits.append)
    return cast(Callable[[str, Path], None], module["download_archive"]), waits


def test_handshake_and_connection_failures_have_bounded_retries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    downloader: tuple[Callable[[str, Path], None], list[float]],
) -> None:
    download, waits = downloader
    attempts: list[tuple[str, int]] = []

    def open_url(url: str, *, timeout: int) -> io.BytesIO:
        attempts.append((url, timeout))
        if len(attempts) == 1:
            raise TimeoutError("The handshake operation timed out")
        if len(attempts) == 2:
            raise urllib.error.URLError(ConnectionResetError("Connection reset"))
        return io.BytesIO(b"source archive")

    monkeypatch.setattr("urllib.request.urlopen", open_url)
    target = tmp_path / "source.tar.xz"
    download(URL, target)
    assert target.read_bytes() == b"source archive"
    assert attempts == [(URL, 30)] * 3
    assert waits == [1, 2]


@pytest.mark.parametrize("status", [408, 425, 429, 500, 502, 503, 504])
def test_temporary_http_errors_retry_the_same_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    downloader: tuple[Callable[[str, Path], None], list[float]],
    status: int,
) -> None:
    download, waits = downloader
    attempts: list[str] = []

    def open_url(url: str, **kwargs: Any) -> io.BytesIO:
        attempts.append(url)
        if len(attempts) == 1:
            raise urllib.error.HTTPError(
                url, status, "Temporary test failure", Message(), None
            )
        return io.BytesIO(b"source archive")

    monkeypatch.setattr("urllib.request.urlopen", open_url)
    download(URL, tmp_path / "source.tar.xz")
    assert attempts == [URL, URL] and waits == [1]


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.HTTPError(URL, 403, "Forbidden", Message(), None),
        urllib.error.HTTPError(URL, 404, "Not found", Message(), None),
        urllib.error.URLError(ssl.SSLCertVerificationError("Invalid certificate")),
        ssl.SSLCertVerificationError("Invalid certificate"),
    ],
)
def test_permanent_and_certificate_failures_do_not_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    downloader: tuple[Callable[[str, Path], None], list[float]],
    error: Exception,
) -> None:
    download, waits = downloader
    attempts: list[str] = []

    def open_url(url: str, **kwargs: Any) -> None:
        attempts.append(url)
        raise error

    monkeypatch.setattr("urllib.request.urlopen", open_url)
    with pytest.raises(type(error)):
        download(URL, tmp_path / "source.tar.xz")
    assert attempts == [URL] and not waits


def test_exhausted_network_retries_keep_the_final_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    downloader: tuple[Callable[[str, Path], None], list[float]],
) -> None:
    download, waits = downloader
    attempts: list[str] = []

    def open_url(url: str, **kwargs: Any) -> None:
        attempts.append(url)
        raise TimeoutError(f"Timeout {len(attempts)}")

    monkeypatch.setattr("urllib.request.urlopen", open_url)
    with pytest.raises(TimeoutError, match="Timeout 3"):
        download(URL, tmp_path / "source.tar.xz")
    assert attempts == [URL] * 3 and waits == [1, 2]


def test_read_retry_replaces_partial_bytes_and_closes_streams(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    downloader: tuple[Callable[[str, Path], None], list[float]],
) -> None:
    download, waits = downloader

    class Interrupted(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            if self.tell():
                raise http.client.IncompleteRead(b"", 10)
            return super().read(size)

    partial = Interrupted(b"incomplete source")
    complete = io.BytesIO(b"valid")
    responses = iter((partial, complete))
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: next(responses))
    target = tmp_path / "source.tar.xz"
    download(URL, target)
    assert target.read_bytes() == b"valid"
    assert partial.closed and complete.closed and waits == [1]


def test_download_limits_and_local_errors_are_not_retried(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    downloader: tuple[Callable[[str, Path], None], list[float]],
) -> None:
    download, waits = downloader
    download.__globals__["MAX_ARCHIVE_BYTES"] = 4
    response = io.BytesIO(b"oversized")
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: response)
    with pytest.raises(ValueError, match="download limit"):
        download(URL, tmp_path / "source.tar.xz")
    assert response.closed and not waits
    response = io.BytesIO(b"valid")
    with pytest.raises(OSError):
        download(URL, tmp_path)
    assert response.closed and not waits


def test_downloaded_checksum_failure_never_retries_or_extracts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = runpy.run_path(str(ROOT / "scripts/build_ffmpeg.py"))
    build = cast(Callable[[str], Path], module["build"])
    build.__globals__["ROOT"] = tmp_path
    build.__globals__["sys"] = SimpleNamespace(platform="linux")
    attempts: list[str] = []

    def open_url(url: str, **kwargs: Any) -> io.BytesIO:
        attempts.append(url)
        return io.BytesIO(b"not the pinned archive")

    monkeypatch.setattr("urllib.request.urlopen", open_url)
    monkeypatch.setattr(
        "subprocess.run", lambda *a, **k: pytest.fail("No extraction or compiler")
    )
    monkeypatch.setattr("time.sleep", lambda _: pytest.fail("No checksum retry"))
    with pytest.raises(ValueError, match="checksum"):
        build("8.0.4")
    assert attempts == ["https://ffmpeg.org/releases/ffmpeg-8.0.4.tar.xz"]
