# RecallFrame agent instructions

RecallFrame (忆帧) is a local-first active-learning video player. The product must preserve a learner's original spoken reflection and bind it to the exact video time, screenshot, audio, and transcript.

## Hard boundaries

- Work only inside this repository unless the user explicitly authorizes a narrowly scoped read-only legacy audit or migration test.
- Never read, copy, modify, or publish private courses, recordings, transcripts, screenshots, account data, browser data, or business material.
- Never connect this repository to a remote, create a GitHub repository, push, publish, or upload artifacts without the user's explicit approval for that exact action.
- Do not reuse the legacy app name, data directory, port, process name, icon, package name, or Git history.
- Development data belongs in `.local-data/` and must remain ignored by Git.
- Use only synthetic or clearly redistributable content under `samples/public/`.
- Preserve the four data layers: course evidence, original learner reflection, provisional learner understanding, and AI comparison notes. AI output must never overwrite evidence or original material.
- Treat legacy migration as a separate, opt-in, read-only import. Back up first, import into a new data store, verify, and retain rollback.

## Development discipline

- Read `PROJECT_STATUS.md` and `docs/development-plan.md` before starting substantial work.
- Keep changes small and testable. Commit important milestones and create a rollback tag before architecture or data-format migrations.
- Update `PROJECT_STATUS.md` when a milestone, decision, blocker, or next step materially changes.
- Do not claim macOS or Linux support until those platforms have been packaged and tested.
- Do not bundle Whisper models, FFmpeg, Qt binaries, fonts, or other third-party assets until their redistribution terms and notices are documented.
- Installation must not require administrator rights by default and must not modify a user's system Python.
- Agent-assisted installation must use a verified release artifact, validate SHA-256, run only the documented smoke test, and avoid unrelated user files.

## Current publication state

Local `0.1.0a1` source-preview preparation only. MIT was approved by the user on
2026-08-31, but no remote repository, upload, push, or publication is
authorized. The source-preview license decision does not authorize a binary
release or third-party redistribution.
