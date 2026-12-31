# Flowmpeg project statistics

This file is generated from the command catalog, tests, documentation,
and roadmap. Run `python scripts/project_stats.py --check` before a
release, or `python scripts/project_stats.py --write` after an intended
source change.

## Current surface

| Measure | Count | Source |
|---|---:|---|
| Canonical terminal commands | 95 | `COMMAND_CATALOG` |
| Generated UI command forms | 95 | UI schema builder |
| Command aliases | 120 | `COMMAND_CATALOG` |
| Python shortcut functions | 69 | `shortcuts.__all__` |
| One-line terminal examples | 97 | CLI example catalog |
| Stable error identifiers | 16 | CLI error guide |
| Stable audit findings | 20 | Media audit |
| Doctor feature groups | 19 | Doctor requirements |
| Test function definitions | 1032 | `tests/test_*.py` |
| UI test function definitions | 262 | `tests/test_ui_*.py` |
| Real-browser test function definitions | 23 | `tests/test_ui_browser.py` |
| FFmpeg integration tests | 80 | Pytest markers |
| Documentation pages | 26 | `docs/*.md` |
| Documented command lines | 710 | Markdown code lines |
| Completed roadmap items | 199 | `ROADMAP.md` |
| Open roadmap items | 0 | `ROADMAP.md` |

## Category matrix

The command bar uses one `#` per canonical command. Example coverage
counts distinct canonical commands with at least one built-in example.

| Category | Commands | Aliases | Examples | Coverage | Python | Bar |
|---|---:|---:|---:|---:|---:|---|
| inspect | 12 | 17 | 12 | 12/12 (100%) | 0 | `############` |
| composition | 10 | 10 | 10 | 10/10 (100%) | 9 | `##########` |
| video | 27 | 38 | 29 | 27/27 (100%) | 21 | `###########################` |
| audio | 21 | 29 | 21 | 21/21 (100%) | 14 | `#####################` |
| effects | 5 | 4 | 5 | 5/5 (100%) | 5 | `#####` |
| images | 7 | 9 | 7 | 7/7 (100%) | 6 | `#######` |
| subtitles | 4 | 5 | 4 | 4/4 (100%) | 4 | `####` |
| metadata | 3 | 4 | 3 | 3/3 (100%) | 2 | `###` |
| help | 6 | 4 | 6 | 6/6 (100%) | 0 | `######` |

## Use-case coverage

The bar uses one `#` per canonical command carrying the tag.

| Tag | Commands | Examples | Bar |
|---|---:|---:|---|
| accessibility | 4 | 4 | `####` |
| archive | 21 | 21 | `#####################` |
| copy | 7 | 7 | `#######` |
| creator | 54 | 56 | `######################################################` |
| delivery | 28 | 29 | `############################` |
| discover | 6 | 6 | `######` |
| inspect | 12 | 12 | `############` |
| podcast | 21 | 21 | `#####################` |
| privacy | 4 | 4 | `####` |
| silent-input | 39 | 40 | `#######################################` |

## What the counts mean

Aliases are alternate terminal spellings, not separate operations.
Python counts catalog commands with a shortcut that has the same
canonical or alias spelling after hyphens become underscores.
A test function may contain several assertions or parameter cases.
Documented command lines count lines beginning with `flowmpeg` after
leading spaces are removed. The report does not claim a count of all
possible FFmpeg operations.
