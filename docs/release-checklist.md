# Release checklist

No item in this checklist authorizes publication. Remote creation and upload require separate explicit user approval.

## Gate A — public source-preview repository

### Product claims

- [x] Candidate is labeled `0.1.0a1`/alpha and not stable `1.0`.
- [x] README files distinguish implemented source-preview behavior from roadmap
  archive restore, full data removal, migration, packaging, and installer work.
- [x] UI and documentation claim Windows 10/11 x64 only; no untested macOS or
  Linux support is claimed.
- [ ] One complete real teaching-video workflow passes: playback, several
  records, automatic transcription, correction, restart recovery, jump-back,
  and GPT analysis-folder round trip.

### Privacy and history

- [x] `git ls-files` contains no private media, databases, logs, models,
  secrets, absolute local paths, or unrelated business data.
- [x] All reachable baseline Git objects and commit metadata pass the bounded
  path, secret-pattern, prohibited-extension, large-blob, and identity scans in
  `docs/source-preview-audit.md`.
- [x] Commit metadata uses a GitHub `noreply` email rather than a private email.
- [x] GPT analysis folders omit absolute paths and original audio/full video;
  manifest tamper and traversal boundaries are covered by tests.
- [x] The source candidate contains no symlink, submodule, downloaded model,
  runtime binary, build output, or release artifact.

### Rights and metadata

- [x] MIT is explicitly approved by the user and present as `LICENSE`.
- [x] `pyproject.toml` declares SPDX `MIT`, includes legal files, uses alpha
  metadata, and pins the tested developer-installed PySide6 version.
- [x] `THIRD_PARTY_NOTICES.md` matches the source-only candidate and states that
  Qt, FFmpeg, `whisper.cpp`, models, fonts, third-party icons and third-party media are not
  bundled.
- [x] PySide6/Qt and Whisper engine/model provenance is recorded using official
  upstream sources.

### Documentation and owner review

- [x] English and Chinese README files match the source-preview scope.
- [x] Privacy, security, contributing, roadmap, changelog, agent installation,
  license-decision, and audit documents reflect the candidate.
- [ ] Local candidate and audit report are reviewed by the user.
- [ ] Exact GitHub owner, repository name, public/private visibility,
  description, default branch, and upload set are shown to the user.
- [ ] A private vulnerability-reporting route is configured for the future
  public repository.
- [ ] User explicitly approves remote creation and upload after that review.

## Gate B — portable ZIP or installer release

Gate A does not satisfy Gate B. A public source repository may exist without an
installable release, but it must not imply that ordinary users can install the
application.

### Product and installation

- [ ] Windows x64 clean-machine install and portable-build tests pass.
- [ ] Playback, recording, screenshot, transcription, jump-back, restart recovery, export, import, and deletion pass.
- [ ] New and legacy applications can coexist without shared paths, ports, locks, processes, or configuration.
- [ ] Installer requires no administrator rights by default.
- [ ] Checksums are generated and verified from the final artifacts.
- [ ] Agent installation stops safely on unsupported platforms and mismatches.

### Artifact rights and security

- [ ] Exact dependency and bundled-binary versions are recorded from the final
  artifacts.
- [ ] Qt/PySide, Whisper engine/model, FFmpeg/media components, fonts, icons,
  and sample assets are audited at artifact level.
- [ ] Distributed LGPL/GPL and third-party license texts and required notices
  are included and verified.
- [ ] `THIRD_PARTY_NOTICES` and SBOM match the actual release contents.
- [ ] Model/runtime install, update, verification, and deletion behavior pass.
- [ ] Code-signing and executable reputation strategy is approved.

### Binary documentation

- [ ] Beginner guide covers install, use, data location, export, deletion, and uninstall.
- [ ] Release notes clearly distinguish installer, portable build, and source archives.
