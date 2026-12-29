# FFmpeg compatibility checks

Flowmpeg uses FFmpeg and FFprobe installed on the machine. I test released
source versions instead of assuming the runner's default package represents
every supported installation.

## Version matrix

The Linux integration matrix builds these exact source archives from
[FFmpeg's release directory](https://ffmpeg.org/releases/):

| Series | Pinned test release |
|---|---|
| 5.1 | 5.1.11 |
| 6.1 | 6.1.7 |
| 7.1 | 7.1.6 |
| 8.0 | 8.0.4 |

Checksums are recorded in `scripts/ffmpeg_versions.json` and verified before
extraction or compilation. They were calculated from archives downloaded from
the official HTTPS origin. The source builder refuses unpinned versions and
an existing build destination. It installs only inside this checkout's
`build/ffmpeg/VERSION` folder, never into a system folder.

All four entries run the same generated-media integration suite, including
phone-video colour and rotation, VFR timing, HDR metadata scans and conversion,
target-size publication, batch workflows, streaming artifacts, and measured
quality spans. The build enables x264, x265, Opus, VPX, AOM, libass, and zimg.
VMAF and SVT-AV1 are optional and are not included in this build profile; their
real-media tests skip when libvmaf and libsvtav1 are unavailable. All four
0.2.0a3 jobs passed 87 integration cases with those two skips. A passing matrix
does not mean every third-party FFmpeg build includes every codec or filter.

These are tested series, not a guarantee for every older patch release or
every platform-specific build. Versions older than 5.1 are not covered. Newer
series may work, but are outside this matrix until added and tested. Keep
supported patch releases current and use capability checks on the actual PC:

```console
flowmpeg doctor
flowmpeg doctor --command shrink-hdr
flowmpeg doctor --command shrink-to-size
```

Privacy blur treats the requested radius as an upper bound. Each actual luma,
chroma, and alpha plane uses a radius below half its smaller side. This also
covers tiny cropped regions and chroma subsampling, where a radius valid for
luma may be too large for chroma. Inspect the result; fixed-region blur does
not establish that a moving subject or text is unrecognizable.

Edge-silence trimming uses peak detection with a 20 ms window in both passes.
The reverse-and-scan RMS combination can produce empty audio on FFmpeg 5.1,
even for a short non-silent input. The threshold is a detection choice, not
an EBU loudness measurement. Internal pauses remain in the recording.

Still-image videos and audiograms disable H.264 B-frames and rate-control
lookahead. This lets `-shortest` react to short audio without first queueing
seconds of video, including on FFmpeg 5.1. Output duration still follows frame
granularity and audio encoder padding, not a sample-exact container end time.

## Reproduce a test build

On Linux with a compiler and the development libraries listed in the CI
workflow, inspect the settings first:

```console
python scripts/build_ffmpeg.py 8.0.4 --describe
python scripts/build_ffmpeg.py 8.0.4
```

Add `build/ffmpeg/8.0.4/bin` to the test process's PATH, then run
`python -m pytest -m integration`. The builder accepts `--archive` for an
already downloaded, checksum-matching archive. Source archives and build
outputs are not part of the Flowmpeg wheel.

Temporary download failures, including a handshake timeout, a reset connection,
or an HTTP 503 response, get at most three attempts at the same HTTPS origin.
Retries wait one second, then two seconds; each network operation has a
30-second socket timeout. A retried response replaces partial bytes instead
of appending to them. The 64 MiB download bound and pinned checksum still
apply. Certificate verification failures, permanent HTTP errors such as 404,
and checksum mismatches fail without retrying or compiling unverified bytes.
There is no fallback to HTTP or disabled certificate checking.

For an offline Linux build, provide the archive yourself:

```console
python scripts/build_ffmpeg.py 7.1.6 --archive /srv/sources/ffmpeg-7.1.6.tar.xz
```

This path skips downloading, not checksum validation. It does not install
FFmpeg into the system or change Flowmpeg's default executable paths.

Code, tests, examples, build inputs, and CI changes run the native matrix.
Documentation-only pushes still run the Python, documentation, and package
checks, but do not compile FFmpeg again. An unknown Git comparison runs the
native tests rather than skipping them.

## CI cost boundary

CI uses standard GitHub-hosted runners and runs only for public repositories.
Changing this repository or a fork to private skips these jobs rather than
starting metered private-repository work. No source-build cache or Actions
artifact upload is added. Build files are discarded with the runner.
Earlier immutable GitHub release downloads remain separate from Actions
artifact storage. The billing boundary follows
[GitHub's public-runner policy](https://docs.github.com/en/billing/concepts/product-billing/github-actions).
