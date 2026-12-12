# Tests

Tests use temporary directories and synthetic fixtures. They must never read a
legacy player data directory or a user's course library. The optional PySide6
adapter and fullscreen UI tests are skipped when the provisional playback
dependency is absent.

Transcription tests use generated PCM WAV bytes, deterministic fake adapters,
and a fake child-process CLI. They cover 48-to-16 kHz conversion, process
cancellation, path-redacted failures, retry evidence, and local discovery;
they never download or invoke a real model and never contact a network service.
UI coverage also verifies that a saved voice record offers an explicit immediate
action, opens the matching history result, and remains disabled without a local
adapter; text-only records never offer transcription.

Run the complete storage, playback, capture, and transcription suite from the
repository root:

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) 'src')
python -m unittest discover -s tests -v
```
