Future scripts will cover local development, privacy audits, release-manifest generation, checksums, packaging, and smoke tests. Scripts must be non-destructive by default and must not publish or upload artifacts.

`sensevoice_trial_smoke.py` runs the actual player with an explicitly supplied
synthetic WAV, a generated video and a fresh isolated store. It checks automatic
save/transcription, immutable audio/frame, visible text and UI/video progress.
`--interactive` instead opens that isolated player for the user's microphone
trial. See `docs/sensevoice-trial.md`; the script does not install dependencies.

`qt_media_smoke.py` plays one explicitly supplied synthetic or redistributable
media file through the provisional PySide6 adapter and prints observed Qt media
events as JSON. It never discovers or opens user media on its own.

`frame_capture_visible_acceptance.py` creates an isolated red/green/blue H.264
clip and temporary data root, shows the real Windows player, locks a green
decoded frame, moves playback to blue, saves a text reflection, and verifies the
green history thumbnail plus its storage relationships. It removes the entire
temporary trial directory when the visible hold period ends. The script uses a
system `ffmpeg` command only to generate synthetic test media; it does not bundle
or inspect FFmpeg, enumerate user media, or access a microphone.
