# Changelog

## Unreleased · 0.1.0a1 preview update

- Added a visible AI analysis action on thought cards, provider-neutral Markdown exchange and backward-compatible imports.
- Added a synthetic walkthrough, feedback templates, screenshot notes and topic grouping, inline supplements and course ZIP export.
- Refresh audio output on device changes. Preserve insertion order for simultaneous follow-ups and initialize Qt GUI tests consistently.

All notable changes to RecallFrame will be documented in this file.

## 0.1.0a1 — local source-preview candidate (2026-08-31)

### Added

- Local Windows video playback, playlist, seeking, common speeds, fullscreen,
  and playback-position recovery.
- Timestamp-locked frame capture with voice-first or text-first thought records.
- Original WAV preservation, automatic local transcription, append-only human
  corrections, later supplements, and understanding-card snapshots.
- Saved-record history with jump-back navigation and captured evidence review.
- Provider-neutral, no-API AI analysis-folder export and verified manual
  Markdown import without overwriting learner-owned evidence.
- Schema-v4 SQLite storage, atomic asset writes, backups, and relink auditing.
- MIT project license and source-preview third-party component notices.

### Verified

- 110 automated tests use temporary directories, synthetic fixtures, and one
  repository-only release-metadata consistency check.
- An isolated temporary wheel build verifies `0.1.0a1`, SPDX `MIT`, the tested
  optional dependency pin, and inclusion of both legal files; no artifact is
  retained or published.
- Windows-visible synthetic acceptance covers the primary playback, capture,
  history, fullscreen, and side-panel geometry paths documented in
  `PROJECT_STATUS.md`.

### Historical exclusions at the August baseline

- No installer, portable executable, release archive, code signature, or
  clean-machine installation claim.
- No Qt, FFmpeg, `whisper.cpp`, Whisper model, private media, or public demo
  media is bundled.
- General HTML/JSON evidence export, re-import, user-facing deletion/uninstall,
  and legacy migration remain roadmap work.
- A complete real teaching-video workflow acceptance remains required before
  public release approval.
