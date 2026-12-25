# Alpha release checks

I published [0.2.0a2](https://github.com/Imanm02/flowmpeg/releases/tag/v0.2.0a2)
from commit `139ea0933d56277211149c3bde2ac89516cee11d`. Earlier release assets
were not replaced. The package remains an alpha, not a promise of stable APIs.

## Tests and installation

The [release CI run](https://github.com/Imanm02/flowmpeg/actions/runs/51861036437)
passed all nine jobs on the tagged commit.

| Environment | Checked result |
|---|---|
| Local Windows, Python 3.12 | 1,517 tests passed, one symlink-permission skip, 89.86 percent coverage |
| Linux, Python 3.10 through 3.14 | Unit and documentation tests passed |
| Windows, Python 3.14 | Unit tests and fresh-wheel checks passed |
| macOS, Python 3.14 | Unit tests and fresh-wheel checks passed |
| Linux, Python 3.14 | Fresh-wheel checks passed |
| Linux, Python 3.12 | Lint, formatting, typing, coverage, wheel smoke checks, and FFmpeg integration passed |

Fresh-wheel checks install only the built local wheel into an isolated new
environment outside the checkout. They check the console command, module
entry point, compression APIs, Windows command helper, and UI assets. Locally,
the Windows module path was checked without changing application-control
policy. CI also tested the generated console launchers.

## Published artifacts

GitHub's asset digests matched these locally measured SHA-256 values:

```text
1e1c3dcc2ddd17cbec3e052f2b57b0296b1f9458eb3104595e984de8f8078655  flowmpeg-0.2.0a2-py3-none-any.whl
abb3f8841147a5cf0c5d94ac41bada2cc99d17166e2f1a20b291c7f6b995fef3  flowmpeg-0.2.0a2.tar.gz
```

The release includes `SHA256SUMS`. No PyPI upload or paid service was added.
FFmpeg and FFprobe remain required tools; their installation is opt-in through
the setup command, not part of importing the Python package.

## Scope of the media checks

Real generated PQ and HLG fixtures exercise static HDR preservation and SDR
conversion. Tests check ten-bit output, colour signalling, retained static
metadata, and removal of HDR frame side data from SDR output. They are not a
display calibration or a full-file certification for dynamic metadata.

Target-size tests check both passes, measured byte limits, cancellation
cleanup, and preservation of an existing destination after a failed candidate.
A byte budget does not guarantee acceptable visible quality. UI history tests
check bounds, redaction, invalid-file handling, exclusive writers, interrupted
recovery, clearing, and the absence of automatic execution after restart.
