# whisper.cpp local-engine review

Reviewed: 2026-08-29

## Decision

RecallFrame's first concrete local transcription adapter uses the CPU x64 build
of `whisper.cpp` 1.9.2 with OpenAI's multilingual `small` model in ggml format.
The engine runs as a child process behind `TranscriptionService`; it is not a
library imported by the UI and it does not expose a local HTTP port.

The model and runtime are development-machine components under Git-ignored
`.local-data/`. They are not project source, are not attributed to RecallFrame,
and must not be committed or uploaded with the repository.

## Provenance recorded for the local installation

- Release: <https://github.com/ggml-org/whisper.cpp/releases/tag/v1.9.2>
- Windows archive: `whisper-bin-x64.zip`, 8,194,445 bytes
- Published archive SHA-256:
  `49dcc16de826f20bd53d44f947a1ae49dfa81f86cad67a64d80820cb192d674a`
- Extracted `whisper-cli.exe` SHA-256:
  `95e3c0b0e778ad9499eb0125f97c1dcf437dd9eb4ea77050b043574f93c2631d`
- Official model list:
  <https://github.com/ggml-org/whisper.cpp/blob/master/models/README.md>
- `ggml-small.bin`: 487,601,967 bytes; official SHA-1
  `55356645c2b361a969dfd0ef2c5a50d530afd8d5`; local SHA-256
  `1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b`

The executable and model SHA-256 are checked before first use and checked again
if their size or modification time changes. The adapter never downloads or
updates either component.

The extracted executable has no Windows Authenticode signature. Development
trust therefore rests on the official GitHub release URL plus its published
archive digest and the recorded extracted-file hash. That is not yet a signed
release-installation story and must not be presented as one.

## License boundary

`whisper.cpp` is MIT-licensed:
<https://github.com/ggml-org/whisper.cpp/blob/master/LICENSE>. OpenAI states
that the Whisper code and model weights are MIT-licensed:
<https://github.com/openai/whisper>. This records component provenance; it does
not select RecallFrame's own license or complete a redistribution audit.

## Execution and cancellation

Each attempt starts `whisper-cli.exe` with CPU-only execution, Chinese language
selection, JSON output, and no shell. RecallFrame converts the immutable source
WAV to a temporary 16 kHz, 16-bit, mono PCM derivative when required. Only the
temporary derivative and CLI output are removed; original audio is unchanged.

Cancellation terminates the child process and escalates to kill only if it does
not stop promptly. This avoids relying on the upstream in-process abort callback,
whose mid-computation responsiveness has an open limitation:
<https://github.com/ggml-org/whisper.cpp/issues/3718>. Diagnostics redact model,
runtime, audio, and temporary absolute paths before the application service can
persist a failure message.

## Verification and remaining gaps

Automated tests use a fake CLI process and synthetic WAV files. A local smoke
test with Windows-generated Chinese speech proved that the official engine can
produce JSON and that process cancellation cleans up promptly. It did not prove
natural-speech accuracy: the synthetic result omitted punctuation and
misrecognized the product name.

One user-approved 18.57-second natural-Chinese note then completed in a fresh
isolated data root. The attempt succeeded in about 4.5 seconds and the UI showed
the immutable result in history. Meaning was mostly preserved, but the product
name and `主动学习` were misrecognized and punctuation was absent. This is one
workflow acceptance data point, not evidence that `small` is accurate enough.

A later six-record isolated batch added ordinary speech, project terminology,
numbers/English, faster speech, mild room noise, and lifecycle-oriented speech.
The five quality notes completed in 3.27–4.41 seconds. After punctuation/spacing
normalization and traditional-to-simplified mapping, their character error rates
were 0.0%, 21.7%, 7.5%, 7.9%, and 3.2% (7.5% weighted). Project/course terms were
the weakest case. Peak `whisper-cli` working set was 771.8–779.1 MiB, so the
engine is fast on this machine but not lightweight. All original WAV/frame
hashes matched and temporary conversion files were removed.

Three attempts to capture real UI cancellation/close timing did not produce a
cancelled state: the 24.6-second note finished in 4.3–4.8 seconds before the UI
action took effect. This does not disprove cancellation, which remains covered by
automated lifecycle tests and the direct real-process smoke test, but it is not a
visible cancellation acceptance.

Before release or default model recommendations:

- expand user-approved natural Chinese testing across accents, longer notes,
  stronger noise, and broader course terms;
- retain human correction because `small` is only accepted as a draft engine;
- replace the Python 3.12 `audioop` resampler before Python 3.13 support;
- design model/runtime deletion and installer behavior;
- include all required third-party notices and decide whether components are
  downloaded on demand or redistributed.

Rollback tags: `recallframe-before-whisper-cpp-adapter` and
`recallframe-before-immediate-transcription-action`.
