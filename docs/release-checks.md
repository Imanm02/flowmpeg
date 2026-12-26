# Alpha release checks

## 0.2.0a3

I published [0.2.0a3](https://github.com/Imanm02/flowmpeg/releases/tag/v0.2.0a3)
from commit `7aceb9c741bde3fa5e3687d91c94602db1979b81`. The tag and release use
my existing repository identity. Earlier tags and release assets are unchanged.
This remains an alpha, not a promise of stable APIs.

### Tests and installation

The [tagged-source CI run](https://github.com/Imanm02/flowmpeg/actions/runs/51903807232)
passed all 12 jobs before publication:

| Environment | Checked result |
|---|---|
| Local Windows, Python 3.12, FFmpeg 8.0.1 | 1,889 tests passed, two symlink-permission skips, 90.31 percent coverage |
| Linux, Python 3.10 through 3.14 | Unit and documentation tests passed |
| Windows and macOS, Python 3.14 | Unit tests and fresh-wheel checks passed |
| Linux, Python 3.14 | Fresh-wheel checks passed |
| Linux, Python 3.12 | Lint, formatting, typing, coverage, and wheel smoke checks passed |
| Linux, FFmpeg 5.1.11, 6.1.7, 7.1.6, 8.0.4 | Each exact source build passed 87 integration cases, with two optional-capability skips |

The source-build profile does not include libvmaf or libsvtav1, so their two
real-media cases skip explicitly. The local full suite exercised those
capabilities with the installed FFmpeg build. The version matrix covers the
listed patch releases, not every older patch or third-party build.

Fresh-wheel checks install the local artifact outside the checkout. They test
the module and console entry points, public workflow APIs, Windows command
helper, UI assets, full-scan preview, and a mixed HDR/target-size manifest.
Local application-control policy blocks unsigned generated launchers, so the
local wheel check used the module entry point. CI tested the console launchers
on Windows, macOS, and Linux without changing local security policy.

I also ran the ready `examples/batches/phone-delivery.json` unchanged beside a
generated ten-bit PQ clip. Both stages completed: full-file inspection and
SDR conversion, then a two-pass upload checked against the 24 MB cap. Both
reported `published: true`. This tiny synthetic example checks the workflow,
not visible quality on a real phone recording.

### Published artifacts

GitHub's asset digests matched these locally measured SHA-256 values:

```text
51ed3afff31dd09e95b7d26dcf4d32ef3198e20e388c7e42605bd0b3c214dfa9  flowmpeg-0.2.0a3-py3-none-any.whl
82bac57f5ba0c01678f8cd93aa1bc578f90509872333ad364a28f1e1da4629c4  flowmpeg-0.2.0a3.tar.gz
```

The third asset is `SHA256SUMS`, with digest
`69bdacf7223342b4aa7aa9dee5a45b02548fb58817307335b773206d7f9bedbb`.
The wheel has no Python runtime dependencies and does not bundle FFmpeg.
Tool installation remains opt-in. No PyPI upload or paid service was added.
Documentation records on `main` after publication are separate from the
tested source tag above.

### Scope and limits

The six follow-up tasks are shipped: full-file HDR inspection, measured saved
batches, quality geometry and spans, bounded incremental analysis, a pinned
FFmpeg source matrix, and this release. Existing `BatchJob` plans remain valid;
measured stages use the new `WorkflowJob`. Reports add fields rather than
removing the previous ones. Full HDR scanning is opt-in.

Full-file HDR inspection reads metadata exposed by the decoder. It is not a
Dolby Vision or HDR10+ preservation certificate. Quality spans count observed
metric frames and timestamp endpoints, not a guessed full-frame duration.
Size limits remain byte limits, not visual-quality guarantees. Keep originals
and inspect encoded results before replacing an archive.

## Previous alpha 0.2.0a2

I published [0.2.0a2](https://github.com/Imanm02/flowmpeg/releases/tag/v0.2.0a2)
from commit `139ea0933d56277211149c3bde2ac89516cee11d`. Earlier release assets
were not replaced. The package remains an alpha, not a promise of stable APIs.

### Earlier tests and installation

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

### Earlier published artifacts

GitHub's asset digests matched these locally measured SHA-256 values:

```text
1e1c3dcc2ddd17cbec3e052f2b57b0296b1f9458eb3104595e984de8f8078655  flowmpeg-0.2.0a2-py3-none-any.whl
abb3f8841147a5cf0c5d94ac41bada2cc99d17166e2f1a20b291c7f6b995fef3  flowmpeg-0.2.0a2.tar.gz
```

The release includes `SHA256SUMS`. No PyPI upload or paid service was added.
FFmpeg and FFprobe remain required tools; their installation is opt-in through
the setup command, not part of importing the Python package.

### Earlier scope of the media checks

Real generated PQ and HLG fixtures exercise static HDR preservation and SDR
conversion. Tests check ten-bit output, colour signalling, retained static
metadata, and removal of HDR frame side data from SDR output. They are not a
display calibration or a full-file certification for dynamic metadata.

Target-size tests check both passes, measured byte limits, cancellation
cleanup, and preservation of an existing destination after a failed candidate.
A byte budget does not guarantee acceptable visible quality. UI history tests
check bounds, redaction, invalid-file handling, exclusive writers, interrupted
recovery, clearing, and the absence of automatic execution after restart.
