# Flowmpeg 0.2.0a3

I added the delivery checks and saved workflows I needed for repeated media
jobs, then reviewed the local UI and process handling before this alpha.

## New in this alpha

- `scan-hdr` reads metadata across every decoded video frame without retaining
  frame lists. `hdr --full-scan` uses that inspection before encoding.
- Saved manifests accept `fit-size` and `hdr` jobs, including ordered delivery
  chains and measured per-job results.
- Quality reports include observed frame counts, timestamp endpoints, and
  sample aspect ratios. Mismatched non-square-pixel geometry is rejected.
- Analysis reads diagnostics incrementally, with limits on lines, queued
  chunks, log tails, and retained events.
- Target-size budgets account for unequal audio and video lengths. Complete
  track tails are kept, and oversized candidates are rejected before publishing.
- Compression previews show chosen settings and identify source-dependent
  values that are not known until probing.

The review also fixed relative-path overwrite checks, UI Host and Origin
validation, option-value boundaries, cancellation races, sparse frame sampling,
silent-video caption exports, and corrupt artifact markers. UI queues,
retention, directory discovery, and HTTP reads now have explicit bounds.

The four-version media matrix caught differences in VFR output timing, blur
radius limits, edge-silence trimming, and short still-image video duration.
Those fixes have real-media regression tests. Synthetic MOV fixtures also
verify their decoded source timestamps before testing tail retention.

## Try it

```console
python -m pip install "https://github.com/Imanm02/flowmpeg/releases/download/v0.2.0a3/flowmpeg-0.2.0a3-py3-none-any.whl"
flowmpeg setup
flowmpeg fit-size meeting.mov --target-mb 24 -o meeting-upload.mp4 --dry-run
flowmpeg scan-hdr phone.mov --timeout 1800 --json
flowmpeg ui
```

FFmpeg and FFprobe remain required tools. Setup checks them without installing
anything unless installation is requested. There are no Python runtime
dependencies. Restart an already running UI after an upgrade.

Ready [delivery manifests](batch-jobs.md#save-measured-delivery-workflows),
[size-reduction recipes](size-reduction.md), and the
[quality guide](quality.md) show input choices and expected report fields.

## Limits to keep in mind

This is still an alpha. Full-file HDR inspection reports metadata exposed by
the installed decoder; it is not a Dolby Vision or HDR10+ retention certificate.
Size limits do not guarantee acceptable visual quality. Inspect the result
and keep the original. Native batches run in order and do not automatically
resume after a restart.

The source-version matrix covers four released FFmpeg series. Optional VMAF
needs a build that provides libvmaf. See [compatibility](ffmpeg-compatibility.md).
The release contains a wheel, source archive, and `SHA256SUMS`. Earlier tagged
assets are unchanged. No PyPI upload or paid service is part of this release.
