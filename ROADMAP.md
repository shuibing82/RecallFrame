# RecallFrame roadmap

## Included in the 0.1.0a1 source-preview candidate

- Windows x64 local video playback and playlist.
- Playback position and speed persistence.
- Pause, timestamp, frame capture, original voice recording, and local transcription.
- Separate raw transcript, human correction, provisional understanding, and follow-up notes.
- Evidence cards with jump-back navigation.
- SQLite persistence and filesystem media storage.
- No-API GPT analysis folder with manifest/hashes and append-only result import.
- Two-action voice capture: record immediately, then stop to save and transcribe.
- Current-course ZIP export with readable HTML, layered JSON, original assets,
  and a SHA-256 manifest; missing/pending content is reported explicitly.
- Synthetic automated tests and Windows-visible synthetic acceptance.
- MIT license, source-preview notices, tracked-file audit, and Git-history audit.

## Before public source-preview approval

- Complete one real teaching-video workflow trial from playback through several
  saved thoughts, transcription/correction, restart, jump-back, and GPT-folder
  round trip.
- Review the exact GitHub owner, repository name, visibility, description,
  upload set, and private security-reporting route.
- Obtain separate explicit approval before creating or pushing a remote.

## Before the first installable MVP

- Re-import and user-facing deletion/uninstall flows.
- Verify the included sample on a clean Windows installation.
- Agent-first installation guidance, portable ZIP, installer, and release
  checksums.
- Artifact-level PySide6/Qt/FFmpeg/codec notices and clean-machine tests.

## After stable real-world trial

- Read-only legacy data importer with backup, validation, and rollback.
- Full-course transcription in a background worker.
- Key-frame extraction and deduplication.
- Evidence-grounded AI comparison notes.
- Long-term review and retrieval.
- Evaluated macOS and Linux support.

## Explicitly out of the first MVP

- cloud sync, accounts, collaboration, mobile apps, OCR, automatic course summaries, and automatic GitHub upload.
