# Contributing

I want Flowmpeg changes to stay easy to review. A change should solve one
problem, include tests for its behavior, and keep command compilation separate
from process execution.

## Set up the repository

```console
git clone https://github.com/Imanm02/flowmpeg.git
cd flowmpeg
python -m pip install -e ".[dev]"
```

FFmpeg and FFprobe are needed for integration tests. Unit tests for graphs,
compilation, and parsing run without either binary.

CI installs the versions in `uv.lock`. With uv installed, use
`uv sync --locked --extra dev --python python` to use the Python already on
`PATH`, then prefix the check commands below with `uv run --frozen`.

## Run the checks

```console
python -m ruff check .
python -m ruff format --check .
python -m mypy src tests examples
python scripts/content_scan.py
python -m pytest
python -m pip wheel . --no-deps --wheel-dir dist
```

Markdown examples keep their copyable one-line calls. Ruff checks Python
files; documentation tests parse the Markdown code blocks and build their
plans separately.

The content scan includes packaged JavaScript, HTML, and CSS as well as Python
and documentation. For example, a token pasted into `ui/static/app.js` fails
the same check as one pasted into a Python example. Keep credentials out of
all tracked text; passing the pattern scan is not a substitute for reviewing
the staged diff before a commit.

Tests that start FFmpeg use the `integration` marker:

```console
python -m pytest -m integration
python -m pytest -m "not integration and not browser"
```

## Keep changes focused

CI checks pushes to `main` and pull requests. A dependency pull request runs
one CI matrix instead of separate push and pull-request matrices. The jobs
use standard GitHub-hosted runners in this public repository.

The Python 3.14 matrix jobs also build a wheel and run
`python scripts/check_wheel.py` on Windows, macOS, and Linux. The check creates
a fresh environment, installs only the local wheel without dependency
downloads, and verifies the console command, module entry point, compression
APIs, Windows command helper, and packaged UI assets. It runs outside the
checkout with Python isolation enabled so an editable install cannot hide a
missing wheel file. Pass an explicit wheel path when a local `dist` contains
several wheels. `--module-only` skips unsigned console launchers on a computer
whose application policy blocks them; CI runs the console check too.

The FFmpeg integration jobs build four pinned source releases, described in
the [compatibility guide](docs/ffmpeg-compatibility.md). They use no build cache
or Actions artifact uploads. All CI jobs are restricted to public repositories.

- Add exact argv assertions for compiler behavior.
- Generate short media fixtures with `lavfi` when possible.
- Keep new public objects immutable unless process state requires mutation.
- Put high-level behavior in recipes and reusable mechanics in graph modules.
- Keep raw FFmpeg arguments scoped to global, input, or output positions.
- Do not log credentials, authorization headers, or unredacted input URLs.

Commit subjects should be short and state the real change. Documentation must
describe behavior that exists in the same commit.
