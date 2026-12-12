# Privacy statement — 0.1.0a1 source preview

RecallFrame is designed to keep local lesson media and learning records on the user's computer.

## Core expectations

- The MVP must not require an account, cloud synchronization, or an API key.
- Local videos are referenced in place and are not copied into exports by default.
- Recordings, screenshots, transcripts, corrections, and learner notes remain local unless the user explicitly exports them.
- RecallFrame does not call an AI provider. It can create a deliberately
  filtered GPT analysis folder at a user-selected destination. If the user
  gives that folder to a locally configured Codex/GPT session, the model may
  still be a cloud service; "local folder" does not guarantee offline analysis.

## Data that must never enter this repository

- private course videos or copyrighted lesson extracts;
- personal recordings, transcripts, notes, screenshots, or databases;
- usernames, email addresses, account identifiers, tokens, keys, cookies, or browser history;
- absolute paths from a developer or user's computer;
- unrelated business or personal files;
- downloaded Whisper models or third-party binaries without an approved redistribution record.

## Development storage

Local development data belongs under `.local-data/` and is ignored by Git. Automated tests must use temporary directories and synthetic fixtures.

## Export safety

- **Course ZIP** includes saved text, original recordings and screenshots when available, offline HTML, JSON and checksums. It excludes the lesson video and unsaved drafts. Treat both the ZIP and extracted files as private.
- **GPT analysis folder** excludes original audio and full video. It can still contain sensitive text or a lesson frame. Review every file before providing it to any external service.
- Never share either export in public issues. Reproduce problems with the synthetic demo instead.
