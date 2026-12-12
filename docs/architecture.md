# Architecture — provisional MVP

## Direction

RecallFrame is planned as a Windows-first Python/PySide6 desktop application with no required cloud service and no fixed localhost port.

```text
PySide6 UI
  -> application services
     -> SQLite metadata
     -> local evidence files
     -> transcription adapter
     -> filtered GPT analysis folders
     -> export/import service
```

## Why no mandatory local HTTP backend

The desktop MVP does not need a browser client. Direct in-process services reduce startup failures, port conflicts, unauthenticated localhost endpoints, and process coordination.

## Storage

- SQLite stores structured metadata, schema versions, relationships, and state.
- WAV and PNG files remain ordinary files addressed by relative identifiers.
- Development data uses `.local-data/`.
- Production data uses a new RecallFrame namespace and never the legacy application's directory.
- Original video files remain in place and are not copied by default.

## Major modules

- `ui`: playback, library, evidence cards, recording states, and user feedback.
- `application`: use cases and transaction boundaries.
- `storage`: SQLite migrations, repositories, backups, and recovery.
- `media`: video identity, frame capture, audio recording, and playback.
- `transcription`: replaceable local-engine adapter and background job lifecycle.
- `application/ai_comparison.py`: no-API GPT analysis-package export and
  verified manual-result import; the historical filename matches the schema-v4
  annotation layer and is not a model adapter.
- `exporting`: HTML/JSON packages, hashes, safe paths, and re-import.
- `migration`: later, isolated legacy read-only import.

## Playback foundation

The first playback slice deliberately has no UI dependency. `media` inspects a
selected local file and computes its full-file SHA-256 fingerprint.
`VideoLibraryService` registers that result, checks whether the path is still
available, previews a possible moved-file match without changing data, and
commits a relink only after explicit confirmation. `PlaybackService` delegates
basic controls to a small `PlaybackBackend` protocol. A later PySide6 adapter
can implement that protocol in the same process without exposing a network
port or coupling application rules to Qt.

The final dependency versions and packaging tools remain pending license and build verification.

## Playback-position recovery

Playback position is application state, not course evidence. Schema v2 therefore
adds one `playback_positions` row per registered `video_source` instead of
overloading `reflections`. The PySide6 UI reports observed positions and media
readiness only to `PlaybackService`; it never reads or writes SQLite.

`PlaybackService` keeps the latest position in memory and writes at most once
per five seconds during continuous playback. Pause, an explicit seek, switching
or closing the source force a final write. A hard process or power failure can
therefore lose roughly the latest five seconds, while normal shutdown should
lose none. Normal end-of-media resets the saved position to zero.

On open, the service reads the saved value but does not seek immediately.
Restoration happens once, only after Qt reports loaded/buffered media and a
positive duration is known; the service clamps stale values to the current
duration before commanding the backend. This keeps storage, timing rules, and
backend control below the UI boundary.

## Thin PySide6 adapter

The provisional `PySide6PlaybackBackend` translates the existing backend
protocol into one `QMediaPlayer` and one `QAudioOutput`. The manual trial window
owns the `QVideoWidget`, listens to adapter status signals, and sends all
library and playback operations through `VideoLibraryService` and
`PlaybackService`. It never opens SQLite directly. Registered-path failure
remains explicit: a candidate is fingerprinted without mutation, shown for
confirmation, and inspected again before the application service commits the
relink audit event.

## Fullscreen UI slice

Fullscreen is presentation state owned only by the existing manual-trial
`QMainWindow`. Entering fullscreen calls `showFullScreen()` on that window; it
does not construct another `QMediaPlayer`, `QVideoWidget`, playback service, or
SQLite connection. The same video surface and the same playback, timeline,
volume, speed, status, error, and relink controls remain in the window's widget
tree.

The normal toolbar is hidden in fullscreen. A top-edge hint explains that Esc
exits, hides after roughly three seconds, and returns on a new pointer entry at
the top edge. A black bottom-edge control panel expands over a reserved layout
strip and contains the timeline, play/pause, ten-second navigation,
record-thought, volume, and exit actions. It retracts after the pointer leaves;
the controls are not a separate tool window and therefore remain above the
native video surface. A window-scoped Esc shortcut exits even when a child
control has keyboard focus. Opening record-thought uses the existing right-side
composer without leaving fullscreen or creating a second player. Exit restores
the prior normal or maximized state. This slice adds no stored state and
requires no schema migration.

## Minimal playback queue UI slice

The manual-trial window projects the existing registered-video listing into a
collapsible, non-persistent queue in registration order. Its visible panel is
the first ordinary widget in the horizontal body layout. Opening it creates a
separate left column and moves the complete player column to the right; it
never covers lesson pixels. A maximized window has no unused outer width, so
the video becomes temporarily narrower while the column is open. Hiding the
column returns that width to the player. The queue adds no table, ordering
field, direct SQLite access, or second media state. Import remains an
independent bottom-toolbar action. Selecting an item changes only the visible
selection; pressing the ordinary play button then opens that selection through
`PlaybackService` and starts playback. There is no separate `Open selected`
action.

`Play`, `Previous`, and `Next` use the same UI open path and call
`PlaybackService.open(video_source_id)`. The service therefore force-saves the
latest observed position for the previously open source before loading the new
one, then applies the existing delayed position-restore rule to the selected
source. Reaching end-of-media still resets only that source to zero and does not
advance the queue. Missing-file errors and explicit confirmed relinking retain
their existing application-service paths. The playlist column, capture
composer, and saved-record history remain mutually exclusive. Opening and
closing the playlist reactivates the root, body, and player layouts, then
updates and repaints the existing video surface and requests a native-window
refresh. This prevents the Windows video surface from retaining the temporary
narrow geometry after the column has been hidden. Persistent reordering remains
outside this slice and would require a separate data-format decision.

## Fixed-interval playback navigation slice

Ten-second rewind and forward actions remain transient playback commands. The
UI supplies the current observed position and known media duration to
`PlaybackService`, which clamps the target to zero or the duration and delegates
through the existing backend seek path. The resulting position therefore uses
the existing forced-save rule without adding direct SQLite access or stored
preferences.

The visible buttons and window-scoped `Alt+Left` / `Alt+Right` shortcuts share
that application-service path. Shortcut auto-repeat is disabled to avoid a held
key producing a burst of seeks and SQLite writes. The actions are disabled until
a source is open and its positive duration is known, and they do not alter
play/pause state, queue selection, fullscreen state, or end-of-media behavior.
Because Qt can leave end-of-media while seeking, the UI explicitly reapplies
pause when the command began in a non-playing state. No schema migration or
persistent shortcut setting is introduced.

## In-memory timestamp capture draft

The first active-learning slice adds one optional `LockedPlaybackPoint` owned by
`PlaybackService`. It contains the current course ID, video-source ID, and
millisecond position. Locking pauses the backend, force-saves ordinary playback
position, and freezes the capture value in memory; later backend position events
cannot rewrite the draft.

The service rejects play, seek, relative seek, and source-open operations while
the point is locked, so correctness does not depend only on disabled widgets.
The UI also disables registration, relinking, queue navigation, playback, and
timeline controls, and exposes an explicit cancel action. Cancellation clears
only the in-memory draft and does not resume playback.

This slice deliberately does not insert a `reflections` row or create frame,
audio, screenshot, transcript, or AI assets. A later evidence-capture slice must
define when a draft becomes a durable reflection and how partial capture failure
is rolled back. No schema migration is introduced here.

## Multimodal original-input storage

Schema v3 keeps voice-first capture without making voice mandatory. The
existing `original_reflections` table remains the immutable home for original
WAV audio and raw machine transcript. The additive `original_text_entries`
table stores either a text-first primary thought or text typed as part of the
same original voice-capture session. One reflection may therefore contain both
voice and text; `default_mode` is only a composer preference, not an evidence
classification.

Raw machine transcript, a human transcript correction, and a typed supplement
remain distinct. A transcript correction states what the learner actually said;
a supplement adds content that was not spoken. Saved original text is immutable,
while later corrections are appended in `text_entry_revisions`. Application
services expose these components without requiring the UI to reinterpret one as
another.

The v3 migration creates new tables, indexes, triggers, and the voice-default
preference row. It does not rebuild the v1 voice table or access evidence files.
Before migrating an existing v1/v2 database, store initialization creates a
consistent pre-migration SQLite backup and verifies its integrity. Migration
does not begin if that backup cannot be created or verified.
The capture UI keeps all content in draft state until the learner saves, then
creates the durable reflection and its input components transactionally.

## Minimal record-thought capture

`CaptureComposerService` owns the managed draft-path and durable-commit
boundary. The UI requests a unique WAV path under the private temporary
directory, but it never opens SQLite. Cancel, recorder error, mode switch, and
window close stop recording before discarding the managed draft. A successful
voice commit validates the finalized PCM WAV and locked-frame PNG, passes their
bytes plus the optional typed supplement to one storage transaction, then
removes the temporary WAV. A text-first commit stores one immutable primary
entry plus the same required locked-frame evidence without an audio asset.

`PySide6AudioRecorder` uses `QMediaDevices` only to enumerate local inputs and
`QAudioSource` to capture the selected device as 48 kHz, 16-bit, mono PCM. It
writes those bytes directly into the draft WAV while emitting duration and RMS
dBFS signals from the same stream. The UI maps those signals to a compact input
meter and warns when a recording is predominantly below a useful input level;
the warning does not discard or block the learner's original evidence. Device
selection is disabled while recording, and no device identifier or audio level
is added to schema v3.

After saving, the composer stays open in a confirmed state rather than
disappearing. It reloads the stored record through the application service,
supports local audio replay, and exposes later follow-up input separately from
the immutable original voice or text. The history side panel lists saved
records and can seek playback back to the bound timestamp. Frame capture,
transcription, and AI annotation were deliberately absent from the original
record-thought slice. Frame capture and the provider-neutral transcription job
boundary are now separate extensions below; AI annotation remains absent.

Re-recording belongs only to the unsaved draft state. The circular microphone
and the adjacent `重录这段` text share one action; after commit, both are
removed instead of presenting an unavailable replacement for immutable audio.
The composer and history use a wider vertical scrollbar. Wheel events over
combos and sliders route to the containing panel, while nested text editors
retain scrolling until their own top or bottom edge. These rules are UI-only
and add no persisted preference, schema migration, or storage access.

## Locked-time video-frame evidence

The existing `QMediaPlayer` still has exactly one display output: the
window-owned `QVideoWidget`. At the moment `PlaybackService.pause_and_lock()`
freezes the timestamp, the PySide6 backend reads the current decoded
`QVideoFrame` from that output's existing `QVideoSink`, applies presentation
rotation/mirroring, and copies it to PNG bytes. It does not attach a second sink
and does not capture the desktop, application window, or widget pixels.

The same sink emits a presentation-readiness signal when its current frame
becomes valid or invalid. Loading a source clears readiness. The UI enables both
record-thought actions only after a valid frame has appeared, so media duration
alone cannot start a capture. The actual PNG conversion still revalidates the
frame at lock time to handle a frame disappearing between signal and click.

The PNG remains an in-memory draft tied to the immutable `LockedPlaybackPoint`.
Later player position events cannot replace it. Cancel, frame-conversion
failure, recorder failure, mode switch, and window close therefore create no
frame file or metadata. A frame-conversion failure clears the lock and keeps
the ordinary playback state retryable.

`CaptureComposerService` validates the PNG and passes it to the existing
`RecallFrameStore.commit_capture` boundary. The store atomically places one PNG
under `assets/frames` and, for voice, one WAV under `assets/audio`, then inserts
the reflection, frame `assets` row, `course_evidence`, original audio metadata,
and original text in one SQLite transaction. Any file-write or metadata failure
removes all files produced by that attempt. Schema v3 already provides
`course_evidence.frame_asset_id`, so the frame slice itself required no schema
change or second persistence path.

Application-service reads resolve the optional frame path for saved records.
The composer confirmation and history detail render a bounded,
keep-aspect-ratio thumbnail inside the existing mutually exclusive side-panel
layout. A pre-existing record with no frame keeps `frame_path=None` and remains
fully readable.

## Cancellable background transcription

Schema v4 keeps asynchronous machine output outside the immutable
`original_reflections` row. `transcription_attempts` records every execution,
input-audio hash, adapter identity, state, failure reason, and retry link;
`transcription_results` stores at most one immutable raw result for a successful
attempt. Human corrections remain separate `learner_revisions`. Existing
capture-time `original_reflections.raw_transcript` values remain readable but
are never updated by the asynchronous path.

`TranscriptionService` is an application service above storage and below the
UI. It verifies the saved WAV against its immutable size and SHA-256 metadata,
runs one replaceable `LocalTranscriptionAdapter` on a worker thread, and commits
result plus success state in one SQLite transaction. Cancellation first changes
the stored state and signals a cooperative token. A result returned after that
request is discarded, so a cancelled attempt cannot become a false success.
Failure, cancellation, and retry never alter audio, text, frame, or reflection
records.

The first concrete adapter is `whisper.cpp` 1.9.2 CPU x64 with the multilingual
`small` model. It verifies approved executable/model hashes, makes a temporary
16 kHz PCM derivative of the immutable 48 kHz capture, and starts one child
process without a shell or network listener. Only path-free segment text,
timestamps, language, engine version, model hash, and non-secret settings cross
back into the application boundary. Cancellation terminates the child process,
which is more reliable than depending on an in-process engine callback. Process
output paths are redacted before a failure can be persisted.

After a voice record commits successfully, the UI asks the existing application
service to queue local transcription automatically. This post-commit action
cannot roll back or rewrite the saved WAV, frame, or reflection. The confirmation
stays open and reports queued/running/success/failure; a secondary action opens
the matching history detail without creating another attempt. Text-only records
create no task, and missing local components leave transcription disabled. The
confirmation polls only while its attempt is active; history owns cancellation,
retry, and human correction. Neither UI path opens SQLite or runs adapter work
on the Qt thread.
Window close requests cancellation and remains responsive until workers finish;
the close completes from a timer once the service is idle. On a later process
start, abandoned active attempts become `interrupted` and require explicit
retry. Startup discovers only the approved files already under Git-ignored
`.local-data/`; it never downloads a model or creates a second persistence path.
Missing components leave transcription disabled. See
`docs/whisper-cpp-engine-review.md` for provenance and remaining acceptance gaps.

Human review reuses the schema-v1 `learner_revisions` relationship strengthened
by schema-v4 append-only triggers, so it needs no schema v5. A revision belongs
to the same immutable `original_reflections` row as the source audio, while each
machine draft remains in its own immutable `transcription_results` row. The
history UI has one read-only record surface and one reusable input. The record
surface shows the latest human revision when one exists, otherwise the latest
machine result, together with separately labelled supplements. The input
defaults to a later supplement; an explicit inline correction action seeds that
same input from the latest transcript. Saving calls `CaptureComposerService`,
which appends either a follow-up or a learner-revision row and never updates
audio, original-reflection metadata, machine results, or prior human revisions.
Text-only records have no original-audio relationship and therefore cannot use
the transcript-revision path.

The default 1120 x 720 review layout gives saved-history navigation a stable
five-item viewport. Its height is derived from the actual two-line row height,
so font and display scaling do not return it to the former two-item strip.
Additional records scroll inside the list; captured frame, audio, transcript,
supplement, and Save remain together in a separate detail scroll surface.
Understanding-card and GPT groups stay collapsed until the learner asks for
them. The visible language deliberately distinguishes the action `记录想法`
from the destination `已保存想法`.

## Fullscreen interaction and playback-rate control

The fullscreen control bar is an owned, frameless tool overlay positioned over
the bottom of the current player surface. It is deliberately absent from the
vertical player layout: appearing, fading, or hiding therefore cannot change
the `QVideoWidget` geometry or introduce control-induced letterboxing. The
owned tool form also stays above the native Windows video surface while keeping
all actions connected to the same window and application services.

Entering the bottom 48-pixel band reveals the overlay at its natural height in
the same event cycle; a 16 ms global-pointer poll is only a fallback for native
video surfaces that do not forward every mouse-move event. Leaving the trigger
starts the existing delayed fade-out, so only the overlay changes size. Escape,
seek shortcuts, and the overlay buttons remain active while the tool has focus.
Leaving fullscreen restores margins and optional panels, reactivates every
normal layout, and requests a video-surface refresh.

Video remains in `KeepAspectRatio`: the player never stretches lesson content
or crops spreadsheet edges merely to remove bars caused by a genuine mismatch
between the source-video and window aspect ratios. This is separate from the
fixed defect where the old control row reduced the available video height.

The normal playback-rate control is a fixed `倍速` label followed by a
non-editable current-value selector. The selector opens after a complete click
anywhere on its visible value, avoiding the former split between an inert `1×`
surface and a separate blank dropdown target.

When capture opens during fullscreen, the composer stays in the central layout
and continues to use application services. A 10-pixel dark gutter and a rounded
card border separate it from the player, so video plus bottom controls remain
one complete visual surface. The gutter disappears outside fullscreen and adds
no new persistence or overlay-window path.

## Append-only understanding-card snapshots

The schema-v1 `provisional_understandings` row already contains the three
semantically separate card fields: `explanation`, `application_idea`, and
`question`. One row is therefore one complete point-in-time snapshot, and
multiple rows linked to the same reflection preserve later versions without a
schema v5 migration. Existing `follow_up_note` rows remain independent and are
not reinterpreted as cards.

`CaptureComposerService` exposes the only UI write path. It normalizes the
three draft values and asks storage to insert a new row; it never updates a
prior provisional row or any original audio, machine transcript, human
transcript revision, or original typed text. Reads return snapshots in append
order and keep the latest one separate from earlier versions.

The history panel uses a collapsed understanding-card group. When expanded it
shows the latest snapshot, an optional second disclosure for older snapshots,
and one active editor at a time selected by the three card prompts. This avoids
adding three permanently expanded text boxes to the already scrollable
1120 x 720 side panel. Playlist, composer, and history exclusivity and the
application-service-only UI boundary are unchanged.

## No-API GPT analysis-folder boundary

`GPTAnalysisService` sits between the history UI and storage. It selects the
latest appropriate learner-text source, keeps typed supplements separate,
includes every understanding-card snapshot, and binds the package to available
course evidence through the existing hashed `evidence_refs_json` envelope. The
UI previews that boundary before any file is written.

On `准备 GPT 分析材料`, the service writes a new package below a folder the
learner explicitly selected. It rejects Git worktrees and the private data root,
uses relative paths plus SHA-256, and excludes original audio, full video,
absolute paths, accounts, and secrets. At most one already captured course frame
is copied when selected. RecallFrame does not call, host, download, or monitor a
model.

The learner's Codex/GPT session creates `输出/GPT分析结果.md`. A later explicit
import verifies the package inputs, record ownership, grounding, and output
sections, then appends one separately attributed schema-v4 `ai_annotations`
row. It never updates course evidence, original input, machine text, human
revision, understanding cards, or earlier results. Missing teacher text remains
visible `DATA_GAP`; a frame alone cannot establish course correctness. See
`docs/ai-comparison-design.md` for the package and result contracts.
