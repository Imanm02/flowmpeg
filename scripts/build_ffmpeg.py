"""Build pinned FFmpeg source releases for Linux integration tests."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = Path(__file__).with_name("ffmpeg_versions.json")
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
DOWNLOAD_ATTEMPTS = 3


def download_archive(url: str, destination: Path) -> None:
    """Retry temporary network failures without relaxing source validation."""

    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        try:
            with (
                urllib.request.urlopen(url, timeout=30) as response,
                destination.open("wb") as output,
            ):
                total = 0
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_ARCHIVE_BYTES:
                        raise ValueError("FFmpeg archive exceeds its download limit")
                    output.write(chunk)
            return
        except urllib.error.HTTPError as error:
            error.close()
            if error.code not in {408, 425, 429, 500, 502, 503, 504}:
                raise
            if attempt == DOWNLOAD_ATTEMPTS:
                raise
        except urllib.error.URLError as error:
            if isinstance(error.reason, ssl.SSLCertVerificationError):
                raise
            if attempt == DOWNLOAD_ATTEMPTS:
                raise
        except (TimeoutError, ConnectionError, http.client.IncompleteRead):
            if attempt == DOWNLOAD_ATTEMPTS:
                raise
        print(
            f"Retrying FFmpeg source download (attempt {attempt + 1} of {DOWNLOAD_ATTEMPTS})",
            file=sys.stderr,
        )
        time.sleep(attempt)


def versions() -> dict[str, str]:
    """Read the reviewed source checksums, rejecting unpinned versions."""

    data = json.loads(PINS.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data:
        raise ValueError("FFmpeg version pins must be a nonempty object")
    if not all(
        isinstance(key, str)
        and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", key)
        and isinstance(value, str)
        and re.fullmatch(r"[0-9a-f]{64}", value)
        for key, value in data.items()
    ):
        raise ValueError("FFmpeg version pins have invalid values")
    return data


def configure_flags(version: str, prefix: Path) -> tuple[str, ...]:
    """Keep the tested feature profile consistent across release series."""

    return (
        f"--prefix={prefix}",
        "--disable-doc",
        "--disable-debug",
        "--disable-ffplay",
        "--enable-gpl",
        "--enable-libx264",
        "--enable-libx265",
        "--enable-libass",
        "--enable-libopus",
        "--enable-libvpx",
        "--enable-libaom",
        "--enable-libzimg",
        "--enable-libfreetype",
        "--enable-fontconfig",
        "--enable-gnutls",
        *(("--enable-libharfbuzz",) if int(version.split(".")[0]) >= 6 else ()),
    )


def verify_archive(archive: Path, expected: str) -> None:
    """Check a bounded archive before invoking any extraction or build tools."""

    digest = hashlib.sha256()
    total = 0
    with archive.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            total += len(chunk)
            if total > MAX_ARCHIVE_BYTES:
                raise ValueError("FFmpeg archive exceeds its download limit")
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ValueError("FFmpeg source checksum does not match its reviewed pin")


def build(version: str, archive: Path | None = None) -> Path:
    """Install only into a new repository-local build folder, without sudo."""

    pins = versions()
    if version not in pins:
        raise ValueError("Choose a pinned FFmpeg version")
    if sys.platform != "linux":
        raise ValueError("Source builds require Linux; use --describe on other systems")
    prefix = ROOT / "build" / "ffmpeg" / version
    if not prefix.resolve().is_relative_to(ROOT.resolve() / "build"):
        raise ValueError(
            "FFmpeg build paths must stay inside the repository build folder"
        )
    if prefix.exists():
        raise ValueError("FFmpeg build destination already exists")
    with tempfile.TemporaryDirectory(prefix="flowmpeg-ffmpeg-") as temporary:
        directory = Path(temporary)
        source_archive = directory / f"ffmpeg-{version}.tar.xz"
        if archive is not None:
            shutil.copyfile(archive, source_archive)
        else:
            url = f"https://ffmpeg.org/releases/ffmpeg-{version}.tar.xz"
            download_archive(url, source_archive)
        verify_archive(source_archive, pins[version])
        subprocess.run(
            ("tar", "-xJf", str(source_archive), "-C", temporary),
            check=True,
            timeout=60,
        )
        source = directory / f"ffmpeg-{version}"
        subprocess.run(
            (str(source / "configure"), *configure_flags(version, prefix)),
            cwd=source,
            check=True,
            timeout=120,
        )
        subprocess.run(("make", "-j2"), cwd=source, check=True, timeout=1200)
        subprocess.run(("make", "install"), cwd=source, check=True, timeout=120)
    for tool in ("ffmpeg", "ffprobe"):
        output = subprocess.check_output(
            (str(prefix / "bin" / tool), "-version"), text=True, timeout=10
        )
        if not output.startswith(f"{tool} version {version} "):
            raise ValueError(f"Installed {tool} does not match the requested version")
    return prefix


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", choices=tuple(versions()))
    parser.add_argument(
        "--archive", type=Path, help="Use an already downloaded source archive"
    )
    parser.add_argument(
        "--describe",
        action="store_true",
        help="Print build settings without downloading or installing",
    )
    args = parser.parse_args()
    if args.describe:
        print(
            json.dumps(
                {
                    "version": args.version,
                    "sha256": versions()[args.version],
                    "flags": configure_flags(
                        args.version, ROOT / "build" / "ffmpeg" / args.version
                    ),
                },
                indent=2,
            )
        )
        return 0
    try:
        print(build(args.version, args.archive))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"FFmpeg test build failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
