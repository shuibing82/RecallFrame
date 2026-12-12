from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from recallframe.application.transcription import (
    TranscriptionService, discover_local_transcription_service,
    save_transcription_engine, selected_transcription_engine,
)
from recallframe.storage import RecallFrameStore
from recallframe.transcription import CancellationToken, TranscriptionCancelled
from recallframe.transcription.sensevoice import SenseVoiceAdapter, discover_sensevoice_adapter

FAKE = r'''
import json,os,sys,time
from pathlib import Path
model=Path(sys.argv[sys.argv.index('--model')+1])
for line in sys.stdin:
    request=json.loads(line)
    model.with_suffix('.started').write_text(str(os.getpid()))
    mode=model.read_text()
    if mode=='sleep': time.sleep(30)
    if mode=='exit': raise SystemExit(7)
    if mode=='bad':
        print('bad JSON',flush=True)
        continue
    print(json.dumps({'ok':True,'text':'合成中文成功','chunks':1,'decode_seconds':0.01}),flush=True)
'''


class SenseVoiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.script = self.root / 'fake.py'
        self.script.write_text(FAKE, encoding='utf-8')
        self.model = self.root / 'model.onnx'
        self.model.write_text('success')
        self.tokens = self.root / 'tokens.txt'
        self.tokens.write_text('synthetic')
        self.audio = self.root / 'audio.wav'
        self.audio.write_bytes(b'unchanged synthetic input')
        self.adapters = []

    def tearDown(self):
        for adapter in self.adapters:
            adapter.close()
        self.temp.cleanup()

    def adapter(self, **kwargs):
        adapter = SenseVoiceAdapter([sys.executable, '-X', 'utf8', '-u', self.script],
                                   self.model, self.tokens, verified_files=kwargs.pop('verified_files', {}), **kwargs)
        self.adapters.append(adapter)
        return adapter

    def test_repeated_jobs_reuse_worker_and_preserve_audio(self):
        adapter = self.adapter()
        original = self.audio.read_bytes()
        first = adapter.transcribe(self.audio, CancellationToken())
        process = adapter._process
        second = adapter.transcribe(self.audio, CancellationToken())
        self.assertIs(adapter._process, process)
        self.assertEqual(first.raw_transcript, '合成中文成功')
        self.assertEqual(second.result_format, 'sensevoice_json_v1')
        self.assertEqual(self.audio.read_bytes(), original)
        adapter.close()
        self.assertIsNotNone(process.poll())

    def test_cancel_kills_worker_then_next_job_recovers(self):
        self.model.write_text('sleep')
        adapter = self.adapter()
        token = CancellationToken()
        errors = []
        def work():
            try:
                adapter.transcribe(self.audio, token)
            except Exception as error:
                errors.append(error)
        thread = threading.Thread(target=work)
        thread.start()
        deadline = time.monotonic() + 5
        while not self.model.with_suffix('.started').exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(self.model.with_suffix('.started').exists())
        process = adapter._process
        token.cancel()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertIsInstance(errors[0], TranscriptionCancelled)
        self.assertIsNotNone(process.poll())
        self.model.write_text('success')
        self.assertEqual(adapter.transcribe(self.audio, CancellationToken()).raw_transcript, '合成中文成功')
        self.assertIsNot(adapter._process, process)

    def test_dead_worker_and_malformed_output_do_not_leak_paths_and_can_retry(self):
        adapter = self.adapter()
        for mode in ('exit', 'bad'):
            self.model.write_text(mode)
            with self.assertRaises(RuntimeError) as caught:
                adapter.transcribe(self.audio, CancellationToken())
            self.assertNotIn(str(self.root), str(caught.exception))
            self.assertIsNone(adapter._process)
        self.model.write_text('success')
        self.assertEqual(adapter.transcribe(self.audio, CancellationToken()).raw_transcript, '合成中文成功')

    def test_changed_model_is_reverified_before_reusing_worker(self):
        sha = hashlib.sha256(self.model.read_bytes()).hexdigest()
        adapter = self.adapter(verified_files={self.model: sha})
        adapter.transcribe(self.audio, CancellationToken())
        process = adapter._process
        self.model.write_text('tampered model')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            adapter.transcribe(self.audio, CancellationToken())
        self.assertIsNotNone(process.poll())

    def test_timeout_kills_worker(self):
        self.model.write_text('sleep')
        adapter = self.adapter(timeout_seconds=0.15)
        with self.assertRaises(TimeoutError):
            adapter.transcribe(self.audio, CancellationToken())
        self.assertIsNone(adapter._process)

    def test_service_shutdown_releases_idle_resident_worker(self):
        store = RecallFrameStore(self.root / 'store')
        store.initialize()
        adapter = self.adapter()
        adapter.transcribe(self.audio, CancellationToken())
        process = adapter._process
        service = TranscriptionService(store, adapter)
        service.begin_shutdown()
        self.assertTrue(service.finish_shutdown())
        self.assertIsNotNone(process.poll())
        self.assertTrue(service.finish_shutdown())

    def test_explicit_selection_persists_and_missing_engine_never_silently_falls_back(self):
        self.assertEqual(selected_transcription_engine(self.root), 'whisper')
        save_transcription_engine(self.root, 'sensevoice')
        self.assertEqual(selected_transcription_engine(self.root), 'sensevoice')
        store = RecallFrameStore(self.root / 'store')
        store.initialize()
        with patch('recallframe.application.transcription.discover_whisper_cpp_adapter') as whisper:
            self.assertIsNone(discover_local_transcription_service(store, self.root))
            whisper.assert_not_called()
        save_transcription_engine(self.root, 'whisper')
        self.assertEqual(selected_transcription_engine(self.root), 'whisper')
        with self.assertRaises(ValueError):
            save_transcription_engine(self.root, 'invalid')

    def test_manifest_rejects_escape_paths_and_incomplete_installation(self):
        manifest = self.root / 'sensevoice-trial/runtime-manifest.json'
        manifest.parent.mkdir()
        manifest.write_text(json.dumps({'version': '1.13.8',
            'model': 'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17',
            'sha256': {'../outside': '0' * 64}}))
        self.assertIsNone(discover_sensevoice_adapter(self.root))


if __name__ == '__main__':
    unittest.main()
