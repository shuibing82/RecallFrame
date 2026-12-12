"""Exercise the real player with explicit synthetic speech and generated video.

Run with --audio <synthetic.wav> --output <fresh local directory>. No existing
player data, private media, or microphone is accessed in automatic mode.
--interactive instead opens the isolated player for the user's microphone trial.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace
import wave

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication, QLabel
from recallframe.application import CaptureComposerService, PlaybackService, VideoLibraryService
from recallframe.application.transcription import discover_local_transcription_service
from recallframe.media.pyside6_audio_preview import PySide6AudioPreview
from recallframe.media.pyside6_backend import PySide6PlaybackBackend
from recallframe.media.pyside6_recorder import PySide6AudioRecorder
from recallframe.storage import RecallFrameStore
from recallframe.ui.manual_player import ManualTrialWindow
from recallframe.ui.transcription_menu import add_transcription_menu


class SyntheticRecorder(QObject):
    state_changed = Signal(str)
    duration_changed = Signal(int)
    level_changed = Signal(float)
    input_devices_changed = Signal()
    error_occurred = Signal(str)
    selected_input_id = b'synthetic'
    is_recording = False

    def __init__(self, audio):
        super().__init__()
        self.audio = audio
        self.destination = None

    def input_devices(self):
        return (SimpleNamespace(device_id=b'synthetic', description='合成语音测试', is_default=True),)

    def availability_error(self):
        return None

    def select_input(self, device_id):
        pass

    def start(self, path):
        self.destination = path
        self.is_recording = True
        self.state_changed.emit('recording')
        self.level_changed.emit(-15.0)

    def stop(self):
        if not self.is_recording:
            return
        shutil.copyfile(self.audio, self.destination)
        with wave.open(str(self.audio)) as wav:
            self.duration_changed.emit(round(1000 * wav.getnframes() / wav.getframerate()))
        self.is_recording = False
        self.state_changed.emit('stopped')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audio', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--interactive', action='store_true')
    args = parser.parse_args()
    root = args.output.resolve()
    if root.exists():
        raise RuntimeError('Use a fresh output directory; existing data will not be opened')
    root.mkdir(parents=True)
    audio = args.audio.resolve()
    video = root / 'synthetic-demo.mp4'
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
        'testsrc2=size=640x360:rate=30:duration=60', '-c:v', 'libx264',
        '-pix_fmt', 'yuv420p', str(video),
    ], check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(True)
    store = RecallFrameStore(root / 'store')
    store.initialize()
    library = VideoLibraryService(store)
    registered = library.register_local_video('SenseVoice 合成测试画面', video)
    capture = CaptureComposerService(store)
    backend = PySide6PlaybackBackend()
    playback = PlaybackService(library, backend)
    recorder = PySide6AudioRecorder() if args.interactive else SyntheticRecorder(audio)
    preview = PySide6AudioPreview()
    local_root = Path(__file__).resolve().parents[1] / '.local-data'
    transcription = discover_local_transcription_service(store, local_root, engine='sensevoice')
    if transcription is None:
        raise RuntimeError('SenseVoice installation is missing')
    window = ManualTrialWindow(library, playback, backend, capture, recorder, preview, transcription)
    window.setWindowTitle('忆帧 · SenseVoice 语音试用（独立测试）')
    add_transcription_menu(window, store, local_root)
    hint = QLabel('测试画面已准备好。点击“记录想法”开始说话，再点击停止即可转写。')
    window.statusBar().addWidget(hint)
    window.show()
    report = {'synthetic_only': not args.interactive, 'ok': False}
    phase = 'loading'
    started = time.monotonic()
    ticks = []
    frames = []
    decode_start = None
    attempt_id = None
    frame_baseline = 0

    def frame_seen(frame):
        if frame.isValid():
            frames.append(time.monotonic())
    window.video.videoSink().videoFrameChanged.connect(frame_seen)

    def step():
        nonlocal phase, decode_start, attempt_id, frame_baseline
        try:
            now = time.monotonic()
            if phase == 'loading' and backend.has_decoded_frame():
                backend.pause()
                if args.interactive:
                    timer.stop()
                    (root / 'ready.json').write_text(json.dumps({
                        'ready': True, 'engine': 'sensevoice.sherpa_onnx',
                        'record_button_enabled': window.lock_point_button.isEnabled(),
                        'microphone_recording': recorder.is_recording,
                    }), encoding='utf-8')
                    return
                window.lock_point_button.click()
                if not recorder.is_recording:
                    raise AssertionError('Record Thought did not start synthetic capture')
                window.record_button.click()
                attempt_id = window._composer_saved_record_id
                if not attempt_id:
                    raise AssertionError('Stop did not save the record')
                decode_start = now
                frame_baseline = len(frames)
                window.play_pause_button.click()
                phase = 'transcribing'
            elif phase == 'transcribing':
                ticks.append(now)
                attempts = transcription.attempts(attempt_id)
                if attempts and not attempts[-1].is_active:
                    latest = attempts[-1]
                    if latest.status != 'succeeded':
                        raise AssertionError(f'Transcription status: {latest.status}')
                    record = capture.record(registered.course_id, attempt_id)
                    assert latest.raw_transcript, 'Machine transcript is empty'
                    assert record.raw_transcript is None, 'Original reflection was overwritten'
                    assert hashlib.sha256(record.audio_path.read_bytes()).digest() == hashlib.sha256(audio.read_bytes()).digest()
                    assert record.frame_path.is_file()
                    report.update(ok=True, transcript=latest.raw_transcript,
                                  adapter=latest.adapter_id, ui_total_seconds=round(now-decode_start,3),
                                  ui_ticks=len(ticks), frames_during_transcription=len(frames)-frame_baseline,
                                  max_tick_gap_ms=round(max((b-a for a,b in zip(ticks,ticks[1:])),default=0)*1000,1),
                                  original_audio_unchanged=True, frame_saved=True)
                    assert len(ticks) >= 2 and report['frames_during_transcription'] > 0
                    assert report['max_tick_gap_ms'] < 500
                    phase = 'settling'
                    QTimer.singleShot(800, finish)
            if now - started > 45:
                raise TimeoutError('Synthetic GUI smoke timed out')
        except Exception as error:
            report.update(ok=False, error=f'{type(error).__name__}: {error}')
            finish()

    def finish():
        timer.stop()
        if report['ok']:
            text = report['transcript'][:12]
            report['transcript_visible'] = any(text in label.text() for label in window.findChildren(QLabel) if label.isVisible())
            report['ok'] = report['transcript_visible']
        window.grab().save(str(root / 'player.png'))
        (root / 'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False),flush=True)
        window.close()

    timer = QTimer()
    timer.setInterval(20)
    timer.timeout.connect(step)
    window._open_selected()
    backend.play()
    timer.start()
    app.exec()
    transcription.shutdown()
    return 0 if args.interactive or report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
