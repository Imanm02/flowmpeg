"""Check one built wheel from a fresh isolated Python environment."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import venv
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path, nargs="?")
    parser.add_argument(
        "--module-only",
        action="store_true",
        help="Skip generated console launchers when local application policy blocks them",
    )
    args = parser.parse_args()
    if args.wheel is None:
        candidates = sorted(Path("dist").glob("*.whl"))
        if len(candidates) != 1:
            parser.error(
                "Pass one wheel path when dist does not contain exactly one wheel"
            )
        wheel = candidates[0].resolve(strict=True)
    else:
        wheel = args.wheel.resolve(strict=True)
    if wheel.suffix != ".whl":
        parser.error("Expected a wheel file")
    with tempfile.TemporaryDirectory(prefix="flowmpeg-wheel-") as directory:
        root = Path(directory)
        environment = root / "env"
        venv.EnvBuilder(with_pip=True).create(environment)
        scripts = environment / ("Scripts" if sys.platform == "win32" else "bin")
        python = scripts / ("python.exe" if sys.platform == "win32" else "python")
        subprocess.run(
            (
                str(python),
                "-I",
                "-m",
                "pip",
                "install",
                "--no-index",
                "--no-deps",
                str(wheel),
            ),
            cwd=root,
            check=True,
            timeout=120,
        )
        commands = [
            (str(python), "-I", "-m", "flowmpeg", "--version"),
            (
                str(python),
                "-I",
                "-m",
                "flowmpeg",
                "hdr",
                "missing.mov",
                "--policy",
                "sdr",
                "--full-scan",
                "-o",
                "out.mp4",
                "--dry-run",
            ),
            (
                str(python),
                "-I",
                "-m",
                "flowmpeg",
                "fit-size",
                "missing.mov",
                "--target-mb",
                "25",
                "-o",
                "out.mp4",
                "--dry-run",
            ),
            (str(python), "-I", "-m", "flowmpeg.windows_command", "--help"),
            (
                str(python),
                "-I",
                "-c",
                "from pathlib import Path; import sys, flowmpeg; from flowmpeg.ui.assets import load_asset; assert Path(flowmpeg.__file__).is_relative_to(Path(sys.prefix)); assert all(load_asset(name) is not None for name in ('index.html', 'app.css', 'app.js')); from flowmpeg.ui.history import JobHistory; from flowmpeg import shrink_hdr, shrink_to_size, scan_hdr_metadata, WorkflowJob, QualitySpan, AnalysisLimitError; print('Installed APIs and UI assets passed')",
            ),
        ]
        manifest = root / "delivery.json"
        manifest.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "jobs": [
                        {
                            "name": "HDR",
                            "command": [
                                "hdr",
                                "missing.mov",
                                "--policy",
                                "sdr",
                                "--full-scan",
                                "-o",
                                "sdr.mp4",
                            ],
                        },
                        {
                            "name": "Upload",
                            "command": [
                                "fit-size",
                                "sdr.mp4",
                                "--target-mb",
                                "24",
                                "-o",
                                "upload.mp4",
                            ],
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        commands.extend(
            [
                (str(python), "-I", "-m", "flowmpeg", "scan-hdr", "--help"),
                (
                    str(python),
                    "-I",
                    "-m",
                    "flowmpeg",
                    "manifest",
                    str(manifest),
                    "--dry-run",
                    "--json",
                ),
            ]
        )
        if not args.module_only:
            console = scripts / (
                "flowmpeg.exe" if sys.platform == "win32" else "flowmpeg"
            )
            commands.append((str(console), "--version"))
        for command in commands:
            subprocess.run(command, cwd=root, check=True, timeout=30)
    print("Fresh wheel checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
