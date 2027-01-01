# UI recipe book

I use this page as a practical map for the local browser UI. Each recipe names
the input files, the Flowmpeg command to preview or run, the output to expect,
and the reason I would reach for it.

The UI runs the same `flowmpeg` command shown in each block. Open it with:

```console
flowmpeg ui
```

## Recipes

### Choose a review output without starting the encode

Input: `lecture.mov`, with **remove-audio** selected and an existing `reviews`
folder. Open **Browse** beside the output field, enter that folder, and type
`review-small.mp4` as the output name.

While the picker is open, **Ctrl+Enter** or **Cmd+Enter** does not run the
command behind it or build a preview. The `/` search shortcut also stays out
of the picker. Pressing **Enter** in **Current folder** opens the typed folder.
Tab to **Use path** and press **Enter** to accept the destination. **Escape**
closes the picker without changing the form's path.

After accepting the path, the command to preview is:

```console
flowmpeg remove-audio lecture.mov -o reviews/review-small.mp4
```

Output at this point: the output field contains the selected path; no media
file has been created. Once the picker closes, command shortcuts work again.
I preview the destination before choosing **Run locally** or pressing
**Ctrl+Enter** (**Cmd+Enter** on macOS).

### Correct the next review while a submission is pending

Input: `lecture.mov`, with **remove-audio** selected and `muted.mp4` as the
output. The intended command is:

```console
flowmpeg remove-audio lecture.mov -o muted.mp4
```

After choosing **Run locally**, I can still edit the fields or switch to
**probe** to prepare another task. If the earlier submission is rejected,
its notification names **remove-audio**. It does not mark the edited form's
fields as invalid or replace newer preview errors. If I leave the original
form unchanged, field errors still appear beside that form.

Failures such as a full job queue appear as notifications, even when the form
has not changed. **Run locally** becomes available again after the request
finishes. **Cancel submission** still applies to the pending request, not the
next form I am preparing.

Output: either a visible accepted job using the submitted values, or an error
for that submission. Editing the next task does not cancel or hide an accepted
job. No second job starts until I choose **Run locally** again.

### Clear old review jobs while a new encode runs

Input: finished review jobs in **Local jobs**, plus a new encode of `master.mov`.

Choose **Clear finished** to remove the old job records. I can keep working in
the command form and start another encode while that request finishes. A job
submitted after the clear was processed keeps its card, even if the encode
finishes before the clear response arrives.

Output: the older finished records disappear. The newer job stays visible and
updates when it finishes. A delayed history response cannot bring cleared
cards back or change a completed job to running. Active jobs keep polling.

Clearing history does not delete source files or encoded outputs. To keep a
project's history in a named local file:

```console
flowmpeg ui --history-file review-jobs.json
```

### Keep a review preset when browser storage is unavailable

Input: `lecture.mov`, with **remove-audio** selected in the UI.

Choose `muted.mp4` as the output and save a preset named `Lecture review`.
If the browser blocks storage or has no space left, the preset still works
in the current tab. Favorites and theme changes also take effect there.
The status reports that the changes were not saved, rather than claiming they
will survive a reload.

Select **Export presets** before closing or reloading the page. The downloaded
`flowmpeg-presets.json` contains the current presets, including unsaved ones.
Use **Import presets** in a later session to restore them. Theme and favorites
are not part of that export.

To save preferences in an explicit local file instead of browser storage:

```console
flowmpeg ui --preferences-file private-ui.json
```

Output: a reusable preset export, or an opt-in preferences file. A failed save
to that file remains visible as an error; it does not silently switch to
browser storage. Neither method starts a media job by itself.

### Import review presets without losing saved choices

Save this JSON as `review-presets.json`, then choose **Import presets**:

```json
[
  {
    "id": "archive-review",
    "name": "Archive review",
    "command": "grid",
    "values": {
      "sources": ["cam-a.mov", "cam-b.mov"],
      "columns": 2,
      "output": "review.mp4"
    }
  }
]
```

Select **grid**, then load **Archive review** from the preset menu. The inputs,
column count, and output field are restored. The command to preview is:

```console
flowmpeg grid cam-a.mov cam-b.mov --columns 2 -o review.mp4
```

Input: two existing camera recordings. Output after I choose **Run locally**:
a two-column review video. Importing or validating the preset starts no media
job and does not inspect those recordings.

The local server checks the incoming list and the complete merged collection
with the same validator used by file-backed preferences. This check also runs
when browser storage is selected. No preset data is sent to a hosted service.
Matching identifiers replace existing presets; new identifiers add entries.

| Limit | What it means |
|---|---|
| 1 MiB import file | Larger files are refused before reading their contents |
| 100 presets | The incoming list and merged collection must each fit |
| 64 KiB preferences document | Includes theme, favorites, and storage metadata, with Unicode escaped as in the local file |
| Flat field values | Text, finite numbers, booleans, null, or lists of text; nested objects are rejected |
| Bounded text and lists | At most 256 fields per preset, 4096 characters per text value, and 1000 strings per list |

A malformed entry rejects the whole import, including any valid entries beside
it. The existing presets, form values, and saved file stay unchanged. The error
message names the failed limit when one is known. A number such as `1e999` is
rejected rather than silently becoming null during transfer.

Valid presets for commands missing from this version are ignored. Duplicate
identifiers within the imported file are invalid. A failed local validation
request also keeps the old collection. If preferences change while checking
an import, the UI asks me to try again instead of overwriting those changes.
Creating a preset from the form checks the merged count and byte budget too.

Storage errors after a valid import still use the normal unsaved-state warning.
Export presets before closing the tab if a save failed. Validation checks the
preference format, not whether a media option is appropriate; preview the
loaded form before running it.

### Create demo media

Input: an empty folder such as `flowmpeg-demo`.

```console
flowmpeg demo-media flowmpeg-demo --overwrite
```

Output: small video, audio, image, subtitle, and image-sequence files in that
folder.

Why I use it: it gives me safe local files for testing the UI before I touch a
real project.

### Check local tools

Input: the current computer.

```console
flowmpeg doctor --smoke-test
```

Output: a capability report with the FFmpeg and FFprobe paths, feature groups,
and a tiny encode-and-probe test result.

Why I use it: I want setup problems to appear before a long encode starts.

### Inspect a media file

Input: `sample.mp4`.

```console
flowmpeg probe sample.mp4
```

Output: container duration, size, streams, codecs, dimensions, and audio layout.

Why I use it: I can confirm track shape before choosing trim, audio extraction,
captions, or delivery settings.

### Convert to a browser MP4

Input: `recording.mov`.

```console
flowmpeg convert recording.mov -o recording.mp4
```

Output: an MP4 with H.264 video and AAC audio.

Why I use it: this is the plain delivery file I can send to a browser, chat
app, or video review tool.

### Cut an exact clip

Input: `sample.mp4`.

```console
flowmpeg cut sample.mp4 --start 5 --duration 10 -o clip.mp4
```

Output: a new MP4 containing the 10 second range that starts at 5 seconds.

Why I use it: previewing the command makes the time math visible before the
edit runs.

### Choose a review destination on a slow drive

Input: `master.mov`, with existing folders `reviews/June` and `reviews/July`.

Open **convert**, choose the source, and select **Browse** beside the output
field. If the drive is slow, you can enter the July folder and press **Go**
while an earlier June listing is still loading. The picker keeps the latest
requested folder, even if the June response arrives later.

**Use selected path**, **New folder**, and **Parent** stay disabled while that
listing loads. If the folder cannot be opened, correct the path and press
**Go** again. The picker cannot reuse the previous destination after an error.

Once July is shown, enter `review.mp4`, use that path, and preview:

```console
flowmpeg convert master.mov -o reviews/July/review.mp4
```

Output: the preview points to `reviews/July/review.mp4`. Closing the picker and
opening it again also ignores unfinished requests from the previous dialog.
No encode starts until I choose **Run locally**.

### Resize for review

Input: `sample.mp4`.

```console
flowmpeg resize sample.mp4 --width 1280 -o review.mp4
```

Output: a smaller MP4 whose width is 1280 pixels while the height follows the
source aspect ratio.

Why I use it: I can make a review copy without typing filter syntax.

### Compress a delivery copy

Input: `master.mov`.

```console
flowmpeg compress master.mov --crf 24 --max-width 1280 -o delivery.mp4
```

Output: an H.264 MP4 with a smaller review size and AAC audio.

Why I use it: the CRF and width controls are easier to compare in a form than
inside a long command line.

### Shrink a large phone video

Input: `IMG_9357.MOV`.

```console
flowmpeg shrink IMG_9357.MOV --max-height 720 --fps 30 --crf 28 -o IMG_9357.mp4
```

Output: a small MP4 capped at 720p and 30 fps.

Why I use it: the UI shows the codec, CRF, frame size, frame rate, audio codec,
and audio bitrate in one form. That is easier for a normal user than editing a
long FFmpeg filter string by hand.

Use the Opus audio version when size matters more than player compatibility:

```console
flowmpeg shrink IMG_9357.MOV --audio-codec opus --audio-bitrate 32k -o IMG_9357-tiny.mp4
```

### Shrink a folder of phone videos

Input: a folder or quoted pattern such as `clips/*.MOV`.

```console
flowmpeg shrink-batch "clips/*.MOV" -o small-clips
```

Output: one small MP4 per source, named like `clip-small.mp4`.

Why I use it: this keeps the safe batch behavior, output checks, dry-run
preview, and JSON report while exposing the same size controls as the single
file shrink form.

### Make a vertical social clip

Input: `demo.mp4`.

```console
flowmpeg social demo.mp4 --target vertical -o vertical.mp4
```

Output: a 1080 by 1920 MP4 with the source placed into a vertical frame.

Why I use it: the UI exposes the target choice without asking me to remember
the canvas dimensions.

### Extract audio from video

Input: `interview.mp4`.

```console
flowmpeg audio interview.mp4 -o interview.mp3
```

Output: an audio-only MP3 file from the selected media track.

Why I use it: this is a quick way to prepare transcripts, voice cleanup, or
podcast editing.

### Normalize speech loudness

Input: `voice.wav`.

```console
flowmpeg normalize-exact voice.wav --target-integrated -16 -o voice-ready.wav
```

Output: a measured, normalized audio file aimed at the selected integrated LUFS
target.

Why I use it: the UI keeps the target visible while Flowmpeg handles the
measure-then-encode workflow.

### Clean a voice recording

Input: `recording.wav`.

```console
flowmpeg voice recording.wav -o finished.wav
```

Output: a speech-focused audio file with the voice chain applied.

Why I use it: one form collects the common voice cleanup settings I would
otherwise repeat by hand.

### Mix two audio tracks

Input: `host.wav` and `guest.wav`.

```console
flowmpeg mix host.wav guest.wav -o conversation.wav
```

Output: one mixed audio file containing both inputs.

Why I use it: the UI makes source order obvious before FFmpeg combines the
tracks.

### Duck music under speech

Input: `talk.mp4` and `music.mp3`.

```console
flowmpeg duck talk.mp4 music.mp3 -o ducked.mp4
```

Output: an MP4 where the music lowers under the spoken track.

Why I use it: sidechain-style audio work is easier to trust when the form names
the speech and music sources separately.

### Burn open captions

Input: `lesson.mp4` and `captions.srt`.

```console
flowmpeg burn-captions lesson.mp4 captions.srt -o lesson-open.mp4
```

Output: an MP4 where caption text is rendered into the video frames.

Why I use it: open captions survive players that ignore selectable subtitle
tracks.

### Add selectable captions

Input: `movie.mp4` and `subtitles.srt`.

```console
flowmpeg captions movie.mp4 subtitles.srt -o captioned.mp4
```

Output: an MP4 with a selectable subtitle track.

Why I use it: this keeps the video image unchanged while still carrying text
for players that support captions.

### Add a corner logo

Input: `video.mp4` and `logo.png`.

```console
flowmpeg mark video.mp4 logo.png -o branded.mp4
```

Output: an MP4 with the image overlaid on the video.

Why I use it: choosing the two inputs in the UI makes it clear which file is
the video and which file is the mark.

### Add picture in picture

Input: `screen.mp4` and `camera.mp4`.

```console
flowmpeg pip screen.mp4 camera.mp4 -o with-camera.mp4
```

Output: an MP4 with the second video placed over the first.

Why I use it: this is a common tutorial layout, and the UI keeps the base and
inset clips separate.

### Compare clips in a grid

Input: `cam-1.mp4`, `cam-2.mp4`, `cam-3.mp4`, and `cam-4.mp4`.

```console
flowmpeg grid cam-1.mp4 cam-2.mp4 cam-3.mp4 cam-4.mp4 --columns 2 -o grid.mp4
```

Output: a two-column MP4 grid built from the selected videos.

Why I use it: the multi-input field is easier to review than a hand-built
filter graph.

### Keep exact archive filenames

Some archive filenames contain a leading space or a space after the extension.
In a multi-file field such as **grid** Sources, put one literal path on each
line. Do not add shell quotes or indent the lines. Spaces, tabs, and nonbreaking
spaces at either edge are part of that path; only completely empty lines are
ignored. Files selected with **Browse** follow the same rule.

For example, these two filenames keep the spaces inside the quotes:

```console
flowmpeg grid " camera one.mov " "tape.mov " -o archive-review.mp4
```

Input: the two existing files with those exact names. Output: one review grid.
The preview, saved preset, and local run all use the same paths. The operating
system must support the names; Windows may normalize trailing spaces when
creating ordinary files. This change does not rename a file or change those
filesystem rules.

The line-based field cannot represent a literal newline inside one filename;
use the Python list API for that case. Non-path lists, such as HLS rendition
settings, still trim whitespace around each value.

### Make a short GIF

Input: `sample.mp4`.

```console
flowmpeg gif sample.mp4 --start 3 --duration 4 -o preview.gif
```

Output: a palette-based animated GIF for a short selected range.

Why I use it: the UI keeps the start time and duration visible while the
palette work happens behind the command.

### Save a thumbnail

Input: `video.mp4`.

```console
flowmpeg thumb video.mp4 --at 12 -o moment.jpg
```

Output: one JPG image from the selected timestamp.

Why I use it: I can pick a review frame without typing a seek command.

### Extract review frames

Input: `video.mp4`.

```console
flowmpeg frames video.mp4 --interval 5 -o review-frames
```

Output: a marked folder containing numbered image files sampled every 5
seconds.

Why I use it: the UI makes the output folder explicit, which matters because
this command creates several files.

### Build a contact sheet

Input: `video.mp4`.

```console
flowmpeg sheet video.mp4 --interval 8 -o sheet.jpg
```

Output: one JPG contact sheet with sampled frames laid out in a grid.

Why I use it: a single image is often faster to scan than scrubbing through the
whole file.

### Draw an audio waveform

Input: `song.mp3`.

```console
flowmpeg waveform song.mp3 -o waveform.png
```

Output: a PNG waveform image for the audio.

Why I use it: it gives a quick visual check of silence, loud sections, and
rough pacing.

### Package HLS delivery

Input: `movie.mp4`.

```console
flowmpeg hls movie.mp4 --segment-duration 4 -o movie-hls
```

Output: an owned HLS folder with a playlist and media segments.

Why I use it: the UI makes the artifact folder clear before a multi-file
delivery package is created.

### Package DASH delivery

Input: `movie.mp4`.

```console
flowmpeg dash movie.mp4 --segment-duration 2 -o movie-dash
```

Output: an owned MPEG-DASH folder with a manifest and segments.

Why I use it: the UI keeps the destination folder and segment length visible
for a package with several files.

### Audit delivery shape

Input: `delivery.mp4`.

```console
flowmpeg audit delivery.mp4 --expect av --max-duration 60 --width 1920 --height 1080
```

Output: a pass or finding report with stable finding codes.

Why I use it: I can check the file against a delivery policy before I send it.

### Compare before and after

Input: `original.mp4` and `compressed.mp4`.

```console
flowmpeg compare original.mp4 compressed.mp4
```

Output: a report comparing stream counts, codecs, dimensions, duration, and
container size.

Why I use it: I can see what changed after a conversion without opening two
separate probe reports.

### Measure visual quality

Input: `reference.mp4` and `candidate.mp4`.

```console
flowmpeg quality reference.mp4 candidate.mp4 --duration 30
```

Output: PSNR and SSIM values for the compared range.

Why I use it: this gives a numeric check when a smaller file still needs to
look close to the source.

### Find quiet ranges

Input: `interview.wav`.

```console
flowmpeg find-silence interview.wav --noise-db -45 --minimum-duration 0.5
```

Output: start, end, and duration values for detected silent intervals.

Why I use it: the report gives edit candidates without changing the original
recording.

### Find black video ranges

Input: `tape.mp4`.

```console
flowmpeg find-black tape.mp4 --picture-ratio 0.98 --minimum-duration 0.5
```

Output: time ranges where the picture is mostly black.

Why I use it: this helps find slates, gaps, or capture dropouts before cutting.

### Find scene changes

Input: `interview.mp4`.

```console
flowmpeg scenes interview.mp4 --threshold 0.35
```

Output: scene-change times and scores.

Why I use it: strong scene changes are useful thumbnail and chapter candidates.

### Suggest a crop rectangle

Input: `letterboxed.mp4`.

```console
flowmpeg crop-report letterboxed.mp4 --duration 30
```

Output: ranked crop candidates and the recommended FFmpeg crop value.

Why I use it: the report gives a starting rectangle before I commit to a crop
operation.

### Convert a folder batch

Input: local files matching `recordings/*.mov`.

```console
flowmpeg batch "recordings/*.mov" --name-suffix=-web -o converted
```

Output: converted MP4 files in the selected output folder, processed in order.

Why I use it: the UI makes the input pattern, suffix, and output folder easy to
review before a batch starts.

### Remux without re-encoding

Input: `camera.mp4`.

```console
flowmpeg remux camera.mp4 -o camera.mkv
```

Output: a new container file that copies selected streams when compatible.

Why I use it: the UI keeps this separate from transcoding, so I do not choose a
slower encode by mistake.

### Remove shareable metadata

Input: `camera.mkv`.

```console
flowmpeg clean-metadata camera.mkv -o share.mkv
```

Output: a copied media file with standard metadata fields cleared.

Why I use it: I can make a sharing copy without changing the original file.

### Add a title tag

Input: `camera.mp4`.

```console
flowmpeg tag-media camera.mp4 --title "Camera master" -o tagged.mp4
```

Output: a media file with the selected title metadata.

Why I use it: the form keeps metadata text visible and quoted correctly in the
previewed command.

### Turn images into video

Input: numbered files like `frames/frame-0001.png`.

```console
flowmpeg timelapse frames/frame-%04d.png -o timelapse.mp4
```

Output: an MP4 created from the numbered image sequence.

Why I use it: the UI keeps the pattern and output file together, which reduces
mistakes with frame sequence names.

### Make a podcast audiogram

Input: `episode.wav` and `cover.jpg`.

```console
flowmpeg audiogram episode.wav cover.jpg -o episode.mp4
```

Output: a video with cover art and waveform-style motion for the audio.

Why I use it: it turns an audio-only file into a shareable video without a
custom composition graph.

### Fill a wide frame with blur

Input: `portrait.mp4`.

```console
flowmpeg blurred-background portrait.mp4 -o portrait-wide.mp4
```

Output: a wide MP4 where a blurred copy fills the empty frame behind the
original video.

Why I use it: the result looks intentional when a vertical clip must fit a
horizontal layout.

### Blur a private region

Input: `street.mp4`.

```console
flowmpeg privacy-blur street.mp4 --x 20 --y 20 --width 200 --height 80 -o private.mp4
```

Output: an MP4 with one fixed rectangular region blurred.

Why I use it: coordinates are easier to review in named form fields than in a
raw filter string.

### Change clip speed

Input: `lesson.mp4`.

```console
flowmpeg speed lesson.mp4 --factor 1.5 -o lesson-fast.mp4
```

Output: a faster MP4 with matching video timing and audio tempo.

Why I use it: previewing the factor helps avoid accidentally making a clip too
slow or too fast.

### Hold the final frame

Input: `announcement.mp4`.

```console
flowmpeg freeze announcement.mp4 --seconds 3 -o held.mp4
```

Output: an MP4 that keeps the last frame visible for 3 extra seconds.

Why I use it: this gives a title, slate, or call-to-action more time on screen.

### Loop to an exact duration

Input: `motion.mp4`.

```console
flowmpeg loop motion.mp4 --duration 30 -o background.mp4
```

Output: a 30 second MP4 made by repeating the input.

Why I use it: it creates a background plate with predictable duration for a
title or audio bed.

### Adjust color values

Input: `flat.mp4`.

```console
flowmpeg color flat.mp4 --contrast 1.12 --saturation 1.08 -o graded.mp4
```

Output: an MP4 with the selected color adjustment values applied.

Why I use it: the UI makes small numeric changes easier to compare before the
encode starts.
