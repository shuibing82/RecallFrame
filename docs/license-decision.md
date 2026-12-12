# License decision — MIT

Approved by the project owner on 2026-08-31 for the RecallFrame source-preview
candidate.

## Decision

RecallFrame's own repository content is released under the MIT License unless a
file explicitly states otherwise. The root `LICENSE` uses:

`Copyright (c) 2026 RecallFrame contributors`

The neutral contributor label avoids publishing a private legal name or email
address. It does not change the authorship recorded by Git.

## Why MIT

- It is short, well-known, and permits private, commercial, and modified use.
- It keeps the source-preview contribution and reuse barrier low.
- It requires recipients to retain the copyright and license notice.
- It disclaims warranty and liability to the extent stated in the license.

The deliberate tradeoff is that downstream users may distribute modified or
larger works under different terms and without publishing their source. MIT is
therefore not a copyleft choice.

## Scope boundary

The MIT license does not relicense PySide6, Qt, FFmpeg, `whisper.cpp`, Whisper
model weights, Python, or any other third-party component. Their own terms
continue to apply. See `THIRD_PARTY_NOTICES.md`.

The first candidate is source-only. It contains no Qt/FFmpeg binaries,
`whisper.cpp` executable, Whisper model, private media, or installer. A future
binary release requires a separate artifact-level license and notice audit.

## Publication and rollback

Before any remote publication, the owner must review the exact upload scope and
approve remote creation and push separately. Before publication, this local
decision can be rolled back to tag `recallframe-before-mit-preview-prep`.

Once MIT-licensed copies have been distributed, recipients' rights under those
copies should not be treated as retroactively revocable. This document records
the project decision and is not legal advice.
