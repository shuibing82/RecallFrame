# SenseVoiceSmall INT8 local trial

Reviewed and tested: 2026-10-14. Scope: RecallFrame only; the legacy player is
untouched. Existing private courses, recordings, transcripts and databases were
not opened. The current trial selection is local, not a changed default for
every source-preview installation.

## Use and rollback

Restart the normal RecallFrame source-trial player to pick up the implementation.
The menu **语音转写 · SenseVoice** identifies the selected engine. Record Thought
and Stop retain the existing automatic save/transcribe workflow. The menu offers
**Whisper · 原有方案** for immediate rollback when no transcription is active;
selection is persisted for subsequent launches. Old machine results, recordings,
screenshots, and human revisions are preserved. No historical record is
automatically retranscribed. There is no storage migration.

Code rollback tag: `recallframe-before-sensevoice-trial` (`3dd724f`).
The baseline ignores the new engine preference and continues using Whisper.
Switch back through the menu before reverting if keeping both versions.
No model/runtime deletion is needed for rollback.

## Local components and provenance

- Engine: sherpa-onnx **1.13.8**, CPU, four threads, Chinese language, inverse
  text normalization enabled. The model is retained in an isolated child process
  between jobs. Cancellation terminates that process tree; retry reloads it.
  Closing the player or switching engine releases the resident process.
- Model: `sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17`.
- [Official model documentation](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html)
- [Official release artifact](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2)
- Archive SHA-256, checked against the GitHub release asset digest before extraction:
  `7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e`
- Model SHA-256:
  `c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51`
- Tokens SHA-256:
  `f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc`
- Windows CPython 3.12 wheels were obtained from official PyPI metadata, verified
  with their published SHA-256, and installed without network dependency
  resolution in a dedicated environment under `.local-data/runtime/sensevoice/`.
  The system Python and the player's existing environment were not changed.

| Wheel | SHA-256 |
|---|---|
| sherpa-onnx 1.13.8 cp312 win_amd64 | `566e49ad3fb2aa8ceb723a52f9809aa6c2ee0a5eb3b0946c3fd2374af807a5c6` |
| sherpa-onnx-core 1.13.8 win_amd64 | `5579e80196d516e6dae23c8f629292ce3142ab8869925d32b94612fd86f93733` |
| numpy 2.5.4 cp312 win_amd64 | `a7b1b6353e36a7e50de2973a38d705c88ee93adcf120673cee7f45a4a3fa223a` |

The local installation receipt is `.local-data/sensevoice-trial/installation.json`.
`runtime-manifest.json` beside it records 451 component hashes derived from the
verified installation. Discovery requires this explicit local manifest and does
not download anything. Hashes are checked before first work and again when a
component's size or modification time changes; changed components unload the
resident worker before re-verification. This is local-development integrity,
not a signed distribution mechanism.

The recorder's original mono 16-bit WAV is only read. Sherpa handles the supplied
sample rate. Long audio is processed in chunks of at most 25 seconds, selecting
the lowest-energy 100 ms window after 15 seconds as a cut. Samples are neither
overlapped nor discarded. This is bounded offline decoding, not streaming ASR;
continuous speech crossing a cut may still produce recognition errors.

## Measured results

Machine: Windows 11, Ryzen 7 7840HS, 32 GB installed RAM, Radeon 780M.
All samples were newly generated with the installed Windows Chinese TTS voice
at 48 kHz, 16-bit, mono. No microphone or private recording was used for these
measurements. Times include the adapter call; the first SenseVoice call includes
verification, process startup and model loading. Subsequent calls reuse the model.
Whisper uses the existing CPU small adapter with its original eight-thread setup.

| Synthetic speech | SenseVoice total | Existing Whisper total |
|---|---:|---:|
| 10.024 s, first call | 1.937 s | 3.485 s |
| 10.024 s, repeated call | 0.203 s | 2.812 s |
| 16.105 s, terminology and numbers | 0.344 s | 3.516 s |
| 37.385 s, two chunks | 0.812 s | 6.343 s |

The actual inference interpreter's working set was 355–408 MiB, peaking at
408 MiB across this run. Measuring only the Windows venv launcher is incorrect;
the final measurements are taken inside the interpreter. These are small-sample
observations, not guarantees for other audio or workloads.

SenseVoice emitted simplified Chinese with punctuation. It recognized the
ordinary and long synthetic sentences without lexical omissions in this sample,
but wrote `忆帧` as `一帧`. Whisper also missed the product name and omitted a
clause in the long sample. No aggregate accuracy score is claimed: synthesized
speech is not natural dictation, and script/number normalization affects scoring.

- Real engine cancellation during a 448-second synthetic fixture: **0.375 s**;
  next job succeeded. Resident-process shutdown: **0.282 s**.
- Real player smoke: synthetic recorder -> automatic save -> real SenseVoice ->
  visible thought-card text. Original WAV hash matched, frame remained saved,
  and the original reflection's text field was not overwritten.
- During the 3.141-second cold UI job, the event-loop probe observed 146 ticks,
  a maximum 125 ms gap, and 90 decoded video frames. This checks responsiveness
  under the synthetic workload; it is not a sustained dropped-frame benchmark.
- 159 automated tests pass, including worker reuse, cancellation and restart,
  invalid output, crashes, timeout, hash mismatch, cleanup, selection persistence,
  missing-engine behavior, and blocked switching while work is active.

Evidence: `.local-data/sensevoice-trial/benchmark.json`, `cancellation.json`,
`tests.log`, and `gui-check-03/result.json` plus `player.png`. The two earlier
GUI harness runs exposed harness assumptions (legacy transcript field and a
too-short wait for the existing 500 ms feed refresh); the final run verifies the
separate immutable result and waits for visible readback.

## Manual trial and remaining scope

`scripts/sensevoice_trial_smoke.py --audio <explicit-synthetic.wav> --output
<fresh-directory>` creates a synthetic clip and isolated store for the automatic
UI check. Add `--interactive` to open the real player and microphone controls for
the user; recording starts only on Record Thought. It refuses existing output
directories. The source requires the separately verified local engine components.

Actual human voice, microphone conditions, accents, specialized terms, and
continuous long dictation remain for user acceptance. No hotword rewriting,
automatic polishing, cloud upload, legacy-player integration, or public binary
release is included. The context-log connector returned UNAVAILABLE/404; this
checkpoint is saved locally and has not been synced to that external log.
