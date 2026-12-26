"""Skip native rebuilds only when a push changes documentation alone."""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Iterable


def needs_integration(paths: Iterable[str]) -> bool:
    """Include code, tests, examples, build inputs, and CI configuration."""

    return any(
        path.startswith(("src/", "tests/", "examples/", "scripts/", ".github/"))
        or path in {"pyproject.toml", "uv.lock"}
        for path in paths
    )


def changed(base: str, head: str) -> bool:
    """Fail toward running tests when a comparison cannot be established."""

    if not all(
        re.fullmatch(r"[0-9a-f]{40}", value) and value != "0" * 40
        for value in (base, head)
    ):
        return True
    try:
        output = subprocess.check_output(
            ("git", "diff", "--name-only", "--no-renames", base, head),
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return True
    return needs_integration(output.splitlines())


if __name__ == "__main__":
    needed = len(sys.argv) != 3 or changed(sys.argv[1], sys.argv[2])
    print(f"needed={'true' if needed else 'false'}")
