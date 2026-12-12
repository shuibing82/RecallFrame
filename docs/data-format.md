# Data format — version 5 contract

Schema versions 1 through 5 are implemented by the forward-only migrations in
`src/recallframe/storage/migrations.py`. SQLite `PRAGMA user_version` and the
`schema_migrations` ledger both record the applied version.

Versions 1 through 3 remain additive foundations. Version 4 adds asynchronous
transcription attempts and immutable machine results without rebuilding,
updating, or reinterpreting the existing voice-evidence table.

The record-thought save path continues to use the v3 capture contract. Every
newly saved voice or text capture includes
one locked-time PNG under `assets/frames`, one frame `assets` row, and one
`course_evidence` row whose `captured_at_ms` equals the reflection position and
whose `frame_asset_id` points to that PNG. A voice draft is finalized as a 48
kHz, 16-bit, mono PCM WAV and committed as a second `assets` row plus one
`original_reflections` row. Text typed during that same voice session is an
immutable `original_text_entries` supplement. A text-first save creates an
immutable primary entry without an audio asset. The frame, audio when present,
reflection, evidence, and original text metadata share one commit/cleanup
boundary. Later additions use `provisional_understandings.follow_up_note` and
never rewrite saved original input. The selected OS microphone and measured
  input level are transient UI state and are not stored as evidence metadata.

## Version 5 additions

- `video_sources.playlist_removed_at` hides an entry from the playlist without
  deleting its course, evidence, transcription jobs, or playback position.
- Clearing the playlist marks all selected sources in one transaction. Importing
  a removed source with the same resolved path and SHA-256 restores its original
  course identity. Changed file contents create a new course.
- Existing v1–v4 databases receive a verified
  `backups/pre-schema-vN-to-v5-*.sqlite3` backup before the additive migration.
  No media assets are rewritten. Rollback requires the prior code and its
  pre-migration database backup; old code cannot open schema v5.

## Version 4 additions

- `transcription_attempts`: one append-preserved execution record tied to the
  precise `original_reflections` row and its immutable audio size/SHA-256.
  Adapter identity and non-secret configuration are captured without selecting
  a permanent engine or model at schema level. The current adapter records
  `whisper.cpp.cli`, engine version, model filename plus expected SHA-256,
  language, CPU thread count, input format, and result format. It stores no
  executable, model, audio, or temporary absolute path.
- States are `queued`, `running`, `cancel_requested`, `succeeded`, `failed`,
  `cancelled`, and `interrupted`. Database triggers permit only the documented
  forward transitions. Terminal attempts cannot be changed or deleted.
- Each retry is a new attempt with the next `attempt_number` and a
  `retry_of_attempt_id`; earlier failures, cancellations, and successes remain.
  A partial unique index permits only one active attempt per original audio.
- `transcription_results`: at most one immutable raw machine result per attempt.
  Result insertion is allowed only while an attempt is running, and result plus
  `succeeded` state share one transaction. Failed, cancelled, or interrupted
  attempts cannot contain a result.
- Asynchronous transcription never updates
  `original_reflections.raw_transcript`. Existing non-null values remain legacy
  capture-time evidence. Human corrections remain separate
  `learner_revisions`, which v4 makes trigger-protected append-only records.
  Multiple revisions may point to one immutable `original_reflections` row and
  are read in creation order. They correct what the learner said rather than
  replacing or mutating any particular machine-attempt result, so no direct
  `transcription_result` foreign key or schema v5 is required.
- Opening an existing v1/v2/v3 database creates and verifies a consistent
  `backups/pre-schema-vN-to-v4-*.sqlite3` backup before migration. No evidence
  asset is rewritten by the migration.

## Version 3 additions

- `original_text_entries`: immutable text captured during the original
  reflection session. `primary` is the main content for a text-first capture;
  `supplement` is content typed alongside a voice capture. A reflection can
  contain voice and text together, so the role is not an exclusive capture mode.
- `sequence_index`: preserves the order of text components within one
  reflection. Each reflection can have at most one `primary` entry.
- `text_entry_revisions`: append-only corrections that never replace the saved
  original text.
- `capture_preferences`: one local application-state row whose `default_mode`
  is `voice` or `text`. It defaults to `voice` and selects only the initially
  opened composer; it does not restrict the modalities a reflection may contain.
- Existing `original_reflections` rows, audio asset references, raw transcripts,
  learner revisions, and immutability triggers remain structurally unchanged.
- At the v3 milestone, opening an existing v1/v2 store created a
  `pre-schema-vN-to-v3` backup. Current installations follow the v4 backup rule
  above. Recovery still uses a backup in a new data root; Git rollback does not
  downgrade a migrated database.

## Version 2 addition

- `playback_positions`: one row per `video_source`, containing a non-negative
  `position_ms` and `updated_at`.
- The row is mutable application state, not learning evidence and not part of
  the immutable original-reflection layer.
- The application service upserts the row with a five-second continuous-play
  throttle and forced saves on pause, explicit seek, source switch, and close.
- Normal end-of-media stores zero. Hard termination can lose approximately the
  final five seconds of progress.
- Restore is requested only after media loading and duration discovery; a value
  longer than the current media duration is clamped before seeking.

## Stable entities

- `course`: logical learning item and non-public local video reference.
- `reflection`: a learner-created point bound to one video timestamp.
- `course_evidence`: timestamp, frame, optional teacher transcript reference, and source locator.
- `original_reflection`: immutable original WAV and raw local transcript.
- `original_text_entry`: immutable primary typed thought or typed supplement
  captured in the original session.
- `text_entry_revision`: append-only correction to original typed content.
- `learner_revision`: human-corrected transcript without replacing the raw transcript.
- `transcription_attempt`: one execution, state, failure reason, retry link, and
  immutable input-audio identity.
- `transcription_result`: immutable raw machine output for one successful
  attempt.
- `provisional_understanding`: explanation, application idea, question, and follow-up note, explicitly provisional.
- `ai_annotation`: optional later output with evidence references; never a replacement for another layer.
- `asset`: relative path, media type, byte length, and SHA-256.

## Required rules

- Every database and export format has an explicit schema version.
- Primary identifiers are random stable IDs, not hashes of absolute paths.
- Local absolute paths may exist only in the private local store and must be removed or redacted from shareable exports.
- Original audio, raw transcript, and original typed text are append-only
  evidence. Corrections, supplements created after the capture session, and
  annotations are separate records.
- Asynchronous machine text is appended only through `transcription_results`;
  it is never disguised as typed supplement text or copied back into an
  immutable `original_reflections` row.
- Every capture saved by the current application creates exactly one PNG frame
  asset and one `course_evidence` link at the locked millisecond timestamp.
  Older schema-v1/v2/v3 records may legitimately have a null
  `course_evidence.frame_asset_id` and remain readable.
- A video-frame asset contains decoded lesson-video pixels only. Desktop,
  application-window, and widget screenshots use no fallback role in frame
  evidence.
- Deletion first moves recoverable assets and records to an application trash area.
- Imports validate archive paths, sizes, schema versions, and hashes before writing.
- Video relocation uses user confirmation plus metadata/fingerprint matching; it never silently rebinds evidence.
- A three-part understanding card uses one `provisional_understandings` row:
  `explanation` is “我目前的理解”, `application_idea` is “我可以怎么用”, and
  `question` is “我还不明白什么”. Saving another card inserts another row for
  the same reflection; the application never updates an earlier snapshot.
  Rows containing only `follow_up_note` remain separate later-thought entries.
- Manually imported GPT analysis results keep schema v4 and append one completed
  result to the historical `ai_annotations` table. `evidence_refs_json` uses
  `recallframe.ai-evidence-refs.v1` and records the reflection, course-evidence
  identity/frame hash, selected learner-input identity/content hash, separate
  typed-supplement identities/content hashes, selected understanding-snapshot
  identity/content hash, `recallframe.gpt-folder-analysis.v1`, and `grounded` or
  `DATA_GAP` state.
  Storage rejects references whose IDs, ownership, hashes, or grounding claim
  do not match the current record. Absolute paths and
  copied private text are not stored in this envelope. The result attribution
  is `manual-folder-workflow / unrecorded`; RecallFrame does not infer which GPT
  model the learner used.

## Version 1 table groups (unchanged)

- Library and location: `courses`, `video_sources`, `video_relink_events`, `reflections`.
- Four separate layers: `course_evidence`, `original_reflections`,
  `provisional_understandings`, `ai_annotations`.
- Human corrections: `learner_revisions`; these do not replace raw transcripts.
- Files and recovery: `assets`, `trash_entries`.
- Future opt-in import provenance: `import_batches`, `import_mappings`.

Database triggers reject updates or physical deletion of an original reflection
and its original audio asset. A new capture or correction is appended as a new
record. Files also carry size and SHA-256 metadata so later verification and
export do not depend on their names. Non-original assets can be moved to and
restored from the application trash; SQLite backups restore only into a new,
empty data root so recovery cannot silently overwrite a live store.

## Private local directory

```text
<data-root>/
  recallframe.sqlite3
  assets/
    audio/
    frames/
    screenshots/
  exports/
  trash/
  backups/
  tmp/
```

During development, `<data-root>` must be a child of the Git-ignored
`.local-data/` directory. Automated tests use operating-system temporary
directories only. Asset paths stored in SQLite are slash-normalized relative
paths; lesson-video locations remain private local-store data and are excluded
from shareable exports.

Local model and runtime components are not evidence assets and are not stored
inside the schema-managed `<data-root>`. Development discovery uses these
Git-ignored siblings and performs no automatic download:

```text
.local-data/
  manual-trial/             # schema-managed development data root
  models/whisper.cpp/       # local third-party model
  runtime/whisper.cpp/      # local third-party executable and DLLs
  downloads/                # verified local installation archive
```

## GPT analysis package — version 1

This user-chosen, ordinary folder is not part of the SQLite data root and is not
the Milestone-4 portable session export. RecallFrame refuses to create it inside
a Git worktree or its private data root.

```text
分析任务.md
课程证据.md
学习者输入.md
理解卡片历史.md
manifest.json
课程帧/课程帧.png          # optional one selected frame
输出/结果说明.md
输出/GPT分析结果.md        # created outside RecallFrame, then selected to import
```

`manifest.json` uses `recallframe.gpt-analysis-package.v1`. It lists each
generated input by relative path, byte length, and SHA-256; carries the existing
versioned evidence-reference envelope and result contract; and contains no
absolute path or copied learner text. Import rechecks every declared input
before appending the result. Original audio and full video are never package
members.

## Export package target

```text
index.html
README.md
manifest.json
data/session.json
assets/audio/*.wav
assets/frames/*.png
```

The lesson video is referenced but not copied unless a future explicit, rights-aware option is designed.
