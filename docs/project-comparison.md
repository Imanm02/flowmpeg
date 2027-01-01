# What I learned from other FFmpeg libraries

I compared the entry points, documentation, and execution boundaries of four
projects. This is a design review, not a speed test or a claim that Flowmpeg
replaces every tool below. The links point to the projects' own documentation
and source; their default branches can change after this review.

## Different tools for different layers

| Project | Main abstraction | Useful documentation or implementation choice | What it means for Flowmpeg |
|---|---|---|---|
| [ffmpeg-python](https://github.com/kkroening/ffmpeg-python) | A graph that compiles to FFmpeg arguments | The README starts with a small graph and links directly to an [API reference](https://kkroening.github.io/ffmpeg-python/). Its [runner source](https://github.com/kkroening/ffmpeg-python/blob/master/ffmpeg/_run.py) exposes argument building separately from execution. | Keep inspection separate from execution. Make the first example small, and give Python users a direct route to public names. |
| [python-ffmpeg](https://python-ffmpeg.readthedocs.io/en/stable/) | A command builder with execution events and synchronous or asynchronous interfaces | The [monitoring example](https://python-ffmpeg.readthedocs.io/en/stable/examples/monitoring-status/) explains lifecycle events. The [implementation](https://github.com/jonghwanhyeon/python-ffmpeg/blob/master/ffmpeg/ffmpeg.py) keeps option building and progress tracking in separate components. | Document progress and failures as part of the job lifecycle. A future async interface needs explicit cancellation and process ownership, not just a different return type. |
| [ffmpeg-progress-yield](https://github.com/slhck/ffmpeg-progress-yield) | Progress iteration around an existing FFmpeg command | Its README separates library and terminal use, shows a context manager, and explains duration overrides and cleanup. | Keep execution controls understandable even when source duration is unknown. Test cleanup and late completion paths, not only the normal progress callback. |
| [PyAV](https://github.com/PyAV-Org/PyAV) | Bindings to FFmpeg libraries and access to frames, packets, streams, and containers | Its README makes the lower-level scope explicit and describes binary wheels with FFmpeg bundled. | State the boundary: Flowmpeg builds command plans and runs executables. It is not an in-process decoded-frame API and does not bundle FFmpeg in its wheel. |

The last distinction matters for installation. Flowmpeg's Python package has
no required Python dependencies, but media execution still needs FFmpeg and
FFprobe. `flowmpeg setup` checks for them. Installation is a separate,
confirmed action. A package that links to FFmpeg libraries has a different
distribution model; it is not evidence that Flowmpeg can stop needing its
executables. See [installation](installation.md) for supported setup paths.

## Changes made from this review

The [README](../README.md#inspect-a-job-then-run-it) now puts a short,
inspect-first phone-video example before the longer command lists. It states
what gets written and what stays untouched.

The generated [Python API index](python-api.md) covers every name exported by
`flowmpeg` and `flowmpeg.shortcuts`. It groups the root exports by module,
shows their kind and purpose, and links to the source definition. A test
checks that the generated page is current and includes every public export.
It is a symbol index, not a full parameter reference.

The implementation review also checked the boundaries these projects make
visible: graph building, command inspection, process execution, and result
handling. Flowmpeg already separates those in `model.py`, `compiler.py`,
`plan.py`, and `runner.py`. I kept those boundaries rather than renaming the
package layout for appearance. The fixes in this pass address observed
behavior inside them:

- Short jobs recheck cancellation and deadlines before reporting success.
- Temporary-workspace cleanup does not replace an active encoding failure.
- Streaming and frame destinations reject filesystem-link roots and recheck
  their location before publication.
- Single-representation streaming packages normalize odd frame dimensions.
- Late UI responses cannot restore cleared history or overwrite newer form
  state.

The [roadmap review](../ROADMAP.md#peer-project-and-boundary-review) records
the shipped fixes, verification, and work that remains.

## Next quality targets

These are separate tasks, not capabilities claimed by the current release:

| Target | Acceptance check |
|---|---|
| Parameter-level Python reference | Document signatures, defaults, return types, and important method controls. Test the reference against source, without rendering version-dependent runtime object representations. Keep task examples beside it. |
| Async execution with owned cancellation | Cancelling an awaited job must stop and reap its process tree. Deadline sharing, bounded progress, callback errors, and staged publication need the same guarantees as synchronous execution, tested on the supported operating systems. |
| Repeatable local resource measurements | A local command generates its own fixtures and records tool versions, elapsed time, peak memory where available, and output bytes. Distinguish cold setup from execution. Keep it optional and do not add a hosted service or paid CI runner. |

I would not add another collection of command aliases before these contracts
are clear. The command catalog already generates the terminal and UI forms;
the useful improvement is making each path easier to inspect and trust.
