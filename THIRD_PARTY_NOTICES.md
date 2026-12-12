# Third-party notices — source preview

Reviewed: 2026-08-31

This file describes components referenced by the RecallFrame `0.1.0a1` source
preview. The repository does not vendor or redistribute any third-party binary,
model, font, icon pack, media file, or installer.

## PySide6 and Qt

- Purpose: optional Windows desktop UI, audio capture, and multimedia playback.
- Tested and source-preview-pinned version: PySide6 6.11.2.
- Installed by the developer through the optional `playback` dependency; not
  bundled in this repository.
- PySide6/Qt for Python is offered under the LGPLv3/GPLv3 and commercial
  licensing routes. The installed wheel metadata for PySide6, Addons,
  Essentials, and shiboken6 reports
  `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`.
- Official licensing:
  <https://doc.qt.io/qtforpython-6/index.html>
- Qt for Python third-party licenses:
  <https://doc.qt.io/qtforpython-6/licenses.html>
- Qt licensing overview:
  <https://doc.qt.io/qt-6/licensing.html>

Qt wheels include Qt binaries, and Qt Multimedia normally uses an FFmpeg
backend on Windows. A future portable build or installer must inventory the
exact deployed Qt modules, FFmpeg libraries/codecs, plugins, and license texts.
This source-preview notice is not sufficient for binary redistribution.

## whisper.cpp

- Purpose: optional local command-line transcription engine used through a
  child-process adapter.
- Development version reviewed: 1.9.2 CPU x64.
- License: MIT.
- Upstream license: <https://github.com/ggml-org/whisper.cpp/blob/master/LICENSE>
- The executable is not bundled or downloaded by the repository. RecallFrame
  invokes it only after the developer has separately installed and configured
  the reviewed local runtime; that installation remains Git-ignored.

## OpenAI Whisper model weights

- Purpose: optional local speech-recognition model consumed by `whisper.cpp`.
- Development model reviewed: multilingual `small` in ggml format.
- OpenAI states that Whisper code and model weights are released under MIT:
  <https://github.com/openai/whisper>
- No model file is bundled or downloaded by this repository.

## SenseVoice local trial components (2026-10-14)

- Optional sherpa-onnx / sherpa-onnx-core 1.13.8 run SenseVoiceSmall INT8 on CPU
  in a separately installed local process. sherpa-onnx is Apache-2.0:
  <https://github.com/k2-fsa/sherpa-onnx/blob/master/LICENSE>.
- NumPy 2.5.4 is an isolated runtime dependency. Its upstream source uses BSD-3-Clause;
  Windows wheels include additional third-party notices:
  <https://github.com/numpy/numpy/blob/main/LICENSE.txt>.
- The selected converted model archive's LICENSE points to FunASR's licensing
  section: <https://github.com/modelscope/FunASR#license>. Model weights have
  separate terms; the toolkit's source license must not be assumed to cover them.
- All components remain Git-ignored local development files. Nothing is bundled
  or redistributed. Artifact URLs, versions, verified checksums and trial scope
  are recorded in `docs/sensevoice-trial.md`.

## FFmpeg and media codecs

RecallFrame source code does not include FFmpeg or codec binaries. The tested
PySide6/Qt Multimedia environment used Qt's FFmpeg backend, and one development
script can call an independently installed system `ffmpeg` only to create
synthetic test media. The applicable FFmpeg and codec obligations depend on the
exact future artifact and build configuration, so binary redistribution remains
`DATA_GAP` until that artifact exists and is audited.

## Python and setuptools

- RecallFrame requires Python 3.12 for the current source preview.
- setuptools 77.0.3 or newer is the declared build backend requirement so the
  package metadata can use the standardized SPDX `MIT` expression and include
  its legal files.
- Neither Python nor setuptools is bundled in this repository.

## Repository-owned and sample assets

The project icon is documented in [app-icon.md](docs/app-icon.md).
[Demo provenance](samples/public/README.md) covers project-created UI images and the silent MP4. No font files, third-party lesson footage or encoder binaries are included.
