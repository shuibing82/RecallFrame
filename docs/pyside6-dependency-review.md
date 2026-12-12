# PySide6 dependency review — source-preview boundary

Reviewed: 2026-08-31

## Decision for this milestone

- Use the community PySide6 wheel only in a developer-controlled virtual
  environment for the Windows source-preview trial.
- The `playback` optional dependency is pinned to the tested PySide6/Qt 6.11.2
  for `0.1.0a1`. Pinning makes the source trial reproducible; it does not make
  the wheel part of this repository or complete binary redistribution review.
- Do not package or redistribute PySide6, Qt, FFmpeg, codecs, or plugins in the
  source-preview milestone. A final artifact inventory, license texts, notices,
  and clean-machine test remain mandatory before packaging.
- The local Windows trial now also exercises Qt Multimedia microphone capture.
  `QMediaDevices` enumerates inputs and `QAudioSource` captures the selected
  device as 48 kHz, 16-bit, mono PCM without adding a new dependency. Human
  acceptance confirmed good nearby Wireless Microphone output; the built-in
  Realtek array was much quieter at its tested distance. This is a device/input
  condition, not a packaging or cross-machine compatibility claim.

## Official findings

- Qt for Python follows Qt's dual-license model: Community Edition is offered
  under LGPLv3/GPLv3 and a Commercial Edition is available. A distributable
  application must choose and comply with one applicable route.
- Qt 6.11 officially supports Windows 10 version 1809 or later and Windows 11
  on x86-64. Qt states that 6.12 will be the last Qt release supporting Windows
  10, so the Windows 10 strategy must be revisited before a final version pin.
- Qt for Python requires Python 3.10 or newer and recommends a virtual
  environment. Its pip wheels include Qt binaries, so a separate system Qt
  installation is not needed for development.
- Qt Multimedia uses its FFmpeg backend by default on Windows. Qt's binary
  distributions dynamically use FFmpeg libraries and deployment tools normally
  deploy those libraries. Codec behavior can differ by platform, so target
  media still needs real Windows testing.
- Qt's native Windows Media Foundation backend is deprecated as of Qt 6.10;
  RecallFrame must not depend on that backend as its long-term fallback.

## Official sources

- https://doc.qt.io/qtforpython-6/commercial/index.html
- https://doc.qt.io/qt-6/licensing.html
- https://doc.qt.io/qtforpython-6/gettingstarted.html
- https://doc.qt.io/qtforpython-6/overviews/qtdoc-supported-platforms.html
- https://doc.qt.io/qt-6/qtmultimedia-index.html
- https://doc.qt.io/qt-6/qtmultimedia-building-from-source.html

This is a technical inventory, not legal advice. `THIRD_PARTY_NOTICES.md`
records the source-only boundary. Final binary compliance and artifact-matched
notices remain a separate release gate.
