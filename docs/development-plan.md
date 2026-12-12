# Development plan

## Operating constraints

- Build only inside the independent RecallFrame repository.
- Keep the legacy player operational and untouched.
- Use small, verifiable Git commits so work can resume safely after usage-limit interruptions.
- Do not connect a Git remote until the user approves the exact publication action.

## Milestone 0 — safety baseline

- Repository skeleton, ignore rules, privacy boundaries, project status, and rollback policy.
- Confirm that no legacy identifiers, private paths, media, secrets, databases, models, or binaries are tracked.
- Initial local commit.

## Milestone 1 — storage foundation

- Versioned SQLite schema and migrations.
- Filesystem layout for audio, frames, screenshots, exports, and trash.
- Four-layer record model.
- Atomic writes, database backup, and recovery tests.
- No legacy data access.

## Milestone 2 — playback parity

- Local video import, playlist, playback, seeking, volume, common speeds, and fullscreen.
- Completed interaction correction: the fullscreen bottom controls use a
  48-pixel immediate trigger with 16 ms pointer fallback; the displayed rate
  value is the dropdown target; the control bar overlays instead of resizing
  the video; the normal playlist expands as a separate layout-contained left
  column rather than covering lesson pixels, and closing it explicitly refreshes
  the restored video surface; fullscreen capture keeps a narrow visual gutter
  between the player and record card.
- Playback-position recovery and missing/moved-file handling.
- Windows x64 real-device trial.
- Review actual Plus usage after this milestone; upgrade to Pro or buy credits only if interruptions materially block work.

## Milestone 3 — active-learning loop

- Completed: pause and lock the video timestamp.
- Completed: voice-first or text-first capture with selectable local microphone,
  visible input level, original WAV playback, optional typed supplement,
  transactional save, saved-record history, and later follow-up notes.
- Completed: capture one decoded video frame at the locked timestamp, commit it
  with the original record, and display it in saved state and history.
- Completed: provider-neutral local transcription adapter boundary with
  cancellable background execution, append-preserved attempts, explicit
  success/failure/cancel/interrupted states, retry history, and safe window
  shutdown.
- Completed: approved `whisper.cpp` 1.9.2 CPU x64 adapter using a hash-verified
  local `ggml-small.bin`, temporary 48-to-16 kHz conversion, path-redacted JSON
  results, and child-process cancellation. Automated coverage remains synthetic;
  the model and runtime stay outside Git.
- Completed: a successful voice save automatically queues local transcription
  when the configured component is available. The saved confirmation stays in
  place, reports progress/result/failure, and opens matching history only when
  the learner asks to view it. Text-only saves create no task; unavailable
  components remain disabled; history retains cancel and retry.
- Completed: one isolated single-note workflow trial plus a six-record approved
  natural-Chinese batch covering ordinary speech, project terms, numbers and
  English, faster speech, and mild room noise. `small` is accepted as a draft
  engine only; terminology errors still require human review.
- Completed: record-thought remains disabled in ordinary and fullscreen controls
  until the existing video sink reports a valid decoded frame. A source change
  clears readiness, while capture-time validation remains the final safeguard.
- Completed: append-only human transcript correction in review. The default
  view has one read-only text record and one reusable input. That input normally
  saves a later supplement; the inline `修正转录` action seeds the same input
  from the latest text and appends a human revision. Machine results and every
  prior revision remain retained, with no schema v5 or direct UI-to-SQLite path.
- Completed: compact three-part understanding cards in saved-record review.
  Each save appends one `provisional_understandings` snapshot containing the
  learner's current explanation, application idea, and open question. Latest
  and earlier snapshots remain distinct; schema v4 is unchanged.
- Review keeps the captured frame and audio together, presents the latest
  appropriate transcript plus accumulated supplements in one read-only box,
  and exposes one supplement/save path. Transcription uses one stateful action
  instead of separate start/cancel/retry rows. Understanding cards and GPT
  analysis remain collapsed optional tools rather than permanent text inputs.
- Completed: history terminology separates `记录想法` from `已保存想法`, and
  the history panel prioritizes browsing with five complete two-line rows before
  its independently scrollable selected-record detail.
- Completed: clarified the capture-state boundary and side-panel navigation.
  `重录这段` replaces only an unsaved audio draft and is clickable from
  both its icon and text; saved originals expose no replacement action. Wider
  scrollbars plus nested-control wheel routing keep the composer and history
  panels movable without changing microphone or slider values accidentally.
- Completed: the no-API GPT analysis-folder workflow uses existing schema-v4
  final `ai_annotations`, versioned evidence references, explicit `DATA_GAP`
  grounding, and a compact history group. RecallFrame creates a filtered,
  hash-manifested package only below a user-selected non-Git folder; it never
  sends the package or runs a model. A manually selected
  `输出/GPT分析结果.md` can be verified and appended without rewriting any
  learner-owned layer. Provider/model adapters are not part of the product
  direction; persistent automated jobs would require a separately approved
  schema-v5 design.

## Milestone 4 — export and portability

- Completed 2026-09-10: current-course saved-thought ZIP export with an offline
  HTML index, versioned JSON, relative original audio/frame files, SHA-256
  manifest, and video references without copying the lesson video. Metadata is
  snapshotted; cancellation/failure preserves an existing destination, while
  missing assets and pending transcription are explicitly reported.
- Re-import and deletion flows.

## Milestone 5 — release quality

- Functional, restart-recovery, privacy, path-isolation, and coexistence tests.
- Portable Windows x64 build and installer without administrator rights by default.
- Agent installation contract and machine-readable release manifest.
- Bilingual README, beginner guide, privacy/security documents, third-party notices, and changelog.

## Milestone 6 — legacy migration

- Separate opt-in tool.
- Back up the legacy store before any migration attempt.
- Read legacy data without modifying it; write only into a new RecallFrame store.
- Compare record counts, timestamps, hashes, and file availability.
- User trial and explicit acceptance before any replacement discussion.
- Keep the legacy app and original backup available for rollback.

## Milestone 7 — publication gate

- Completed for the local source-preview baseline: audit all tracked files and
  reachable Git history for personal paths, common secret patterns, prohibited
  assets, oversized blobs, and private commit identity.
- Completed for source-only scope: owner-approved MIT license, `0.1.0a1`
  metadata, official PySide6/Qt and Whisper provenance, third-party notices,
  changelog, and local audit report.
- Pending: one complete real teaching-video workflow trial and owner review of
  the exact repository settings and upload set.
- Binary packaging, installer behavior, clean-machine testing, SBOM, and
  artifact-matched notices remain Milestone 5 work and are not implied by a
  public source preview.
- Create or push a remote repository only after explicit final approval.
