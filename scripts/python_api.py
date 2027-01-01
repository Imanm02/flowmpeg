"""Generate an index of the documented public Python exports."""

from __future__ import annotations

import argparse
import ast
import inspect
import sys
from collections import defaultdict
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import flowmpeg  # noqa: E402
from flowmpeg import shortcuts  # noqa: E402

TARGET = ROOT / "docs" / "python-api.md"


def _export_modules() -> dict[str, str]:
    source = ROOT / "src" / "flowmpeg" / "__init__.py"
    modules = {"__version__": "flowmpeg.__init__"}
    for node in ast.parse(source.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            for item in node.names:
                modules[item.asname or item.name] = (
                    f"{node.module}.{item.name}"
                    if node.module == "flowmpeg"
                    else node.module
                )
    return modules


def _description(value: object) -> tuple[str, str]:
    if isinstance(value, ModuleType):
        return (
            "Module",
            "One-call plan builders; see the [shortcut guide](shortcuts.md).",
        )
    if inspect.isfunction(value) or inspect.isclass(value):
        kind = "Function" if inspect.isfunction(value) else "Class"
        doc = inspect.cleandoc(value.__doc__ or "")
        summary = " ".join(doc.split("\n\n", 1)[0].split()) or "See source definition."
        return kind, summary.replace("|", "\\|")
    if value is flowmpeg.__version__:
        return "Constant", "Installed package version."
    if value is flowmpeg.AUDIT_CODES:
        return "Constant", "Stable media audit finding identifiers."
    return "Type alias", "See the accepted types in the source definition."


def _source_link(module: str) -> str:
    return "../src/" + module.replace(".", "/") + ".py"


def _table(namespace: ModuleType, names: list[str], module: str) -> list[str]:
    lines = [
        "| Export | Kind | Purpose |",
        "|---|---|---|",
    ]
    for name in sorted(names, key=str.casefold):
        kind, description = _description(getattr(namespace, name))
        lines.append(f"| [`{name}`]({_source_link(module)}) | {kind} | {description} |")
    return lines


def render() -> str:
    """Render every public root and shortcut export without running media jobs."""

    lines = [
        "# Python API index",
        "",
        "I keep task examples in the [shortcut guide](shortcuts.md) and",
        "[graph lab](graph-lab.md). Use this index when you know a Python name",
        "and need its definition, types, or implementation. Each export links",
        "to its source file. Only names in `__all__` are listed; internal",
        "helpers are not part of this index.",
        "",
        "This file is generated from the public exports and their docstrings.",
        "Run `python scripts/python_api.py --check` to check it, or `--write`",
        "after changing a public export. Generation does not run FFmpeg.",
        "",
        "## Choose an entry point",
        "",
        "| Task | Entry point | Next guide |",
        "|---|---|---|",
        "| Build one edit without executing it | `shortcuts` | [One-line Python](shortcuts.md) |",
        "| Combine video and audio streams | `media`, `Clip` | [Graph lab](graph-lab.md) |",
        "| Build a custom filter graph | `input`, `apply_filter`, `output` | [Design](design.md) |",
        "| Inspect commands before execution | `Plan.command`, `Plan.explain`, `Plan.compile` | [Examples](examples.md) |",
        "| Execute with progress or cancellation | `Plan.run`, `CancellationToken` | [Batch jobs](batch-jobs.md) |",
        "| Inspect a recording or a deliverable | `probe`, `audit_media`, `measure_quality` | [Analysis](analysis.md) |",
        "| Meet a byte limit | `shrink_to_size` | [Size reduction](size-reduction.md) |",
        "| Package segments or numbered images | `hls_package`, `dash_package`, `frame_sequence` | [Streaming](streaming.md) |",
        "| Handle failures by type | `FlowmpegError` and subclasses | [Errors](errors.md) |",
        "",
        "A shortcut returns a `Plan`; creating or compiling that plan does not",
        "start a media process. `Plan.run()` starts execution and may",
        "probe optional audio. Analysis functions such as `probe()` execute",
        "immediately. Staged builders return workflow objects; call their",
        "`.run()` method to create files. Check each source signature for",
        "arguments and return types rather than assuming every export is a plan.",
        "",
        "## Root exports",
        "",
        "Import these names from `flowmpeg`.",
        "",
    ]
    groups: dict[str, list[str]] = defaultdict(list)
    modules = _export_modules()
    for name in flowmpeg.__all__:
        groups[modules[name]].append(name)
    for module, names in sorted(groups.items()):
        lines.extend([f"### {module}", "", *_table(flowmpeg, names, module), ""])
    lines.extend(
        [
            "## Shortcut exports",
            "",
            "Import the module with `from flowmpeg import shortcuts as ff`,",
            "then call `ff.NAME(...)`. See the [shortcut guide](shortcuts.md)",
            "for arguments and copyable examples.",
            "",
            *_table(shortcuts, shortcuts.__all__, "flowmpeg.shortcuts"),
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args()
    content = render()
    if args.write:
        TARGET.write_text(content, encoding="utf-8", newline="\n")
        print(f"Wrote {TARGET.relative_to(ROOT)}")
        return 0
    if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != content:
        print("Python API index is out of date", file=sys.stderr)
        return 1
    print("Python API index is current")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
