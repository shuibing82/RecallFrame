"""Hash-verified CPU SenseVoice adapter with a cancellable resident worker."""

from __future__ import annotations

import hashlib
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Sequence

from .contracts import AdapterDescriptor, CancellationToken, TranscriptionOutput

SENSEVOICE_VERSION = '1.13.8'
SENSEVOICE_MODEL = 'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17'


class SenseVoiceAdapter:
    def __init__(self, command: Sequence[str | Path], model: Path, tokens: Path,
                 *, verified_files: dict[Path, str], threads: int = 4,
                 timeout_seconds: float = 300):
        if not command or threads < 1 or timeout_seconds <= 0:
            raise ValueError('invalid SenseVoice worker configuration')
        self._command = [str(x) for x in command]
        self._model, self._tokens = Path(model), Path(tokens)
        self._verified_files = dict(verified_files)
        self._signatures = None
        self._threads = threads
        self._timeout = timeout_seconds
        self._lock = threading.Lock()
        self._process = None
        self._reader = None
        self._responses = None

    @property
    def descriptor(self):
        return AdapterDescriptor(
            'sensevoice.sherpa_onnx', SENSEVOICE_VERSION,
            f'{SENSEVOICE_MODEL}@sha256:{self._verified_files.get(self._model, "unverified")}',
            {'language': 'zh', 'threads': self._threads, 'device': 'cpu',
             'quantization': 'int8', 'use_itn': True, 'max_chunk_seconds': 25,
             'result_format': 'sensevoice_json_v1'},
        )

    def _verify(self, cancellation):
        try:
            signatures = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in self._verified_files}
        except OSError:
            raise FileNotFoundError('SenseVoice local components are missing') from None
        if signatures == self._signatures:
            return
        self._stop()
        for path, expected in self._verified_files.items():
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    cancellation.raise_if_cancelled()
                    digest.update(chunk)
            if digest.hexdigest() != expected:
                raise ValueError('SenseVoice component failed its SHA-256 check')
        self._signatures = signatures

    def _start(self):
        if self._process is not None and self._process.poll() is None:
            return
        self._stop()
        try:
            process = subprocess.Popen(
                [*self._command, '--model', str(self._model), '--tokens', str(self._tokens),
                 '--threads', str(self._threads)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding='utf-8', bufsize=1,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except OSError:
            raise RuntimeError('SenseVoice worker could not start') from None
        responses = queue.Queue()

        def read():
            try:
                for line in process.stdout:
                    responses.put(line)
            finally:
                responses.put(None)

        self._process, self._responses = process, responses
        self._reader = threading.Thread(target=read, daemon=True, name='sensevoice-response')
        self._reader.start()

    def transcribe(self, audio_path: Path, cancellation: CancellationToken) -> TranscriptionOutput:
        with self._lock:
            cancellation.raise_if_cancelled()
            self._verify(cancellation)
            self._start()
            deadline = time.monotonic() + self._timeout
            try:
                self._process.stdin.write(json.dumps({'audio': str(Path(audio_path).resolve())}) + '\n')
                self._process.stdin.flush()
                while True:
                    cancellation.raise_if_cancelled()
                    if time.monotonic() >= deadline:
                        raise TimeoutError('SenseVoice transcription timed out')
                    try:
                        line = self._responses.get(timeout=0.05)
                    except queue.Empty:
                        continue
                    if line is None:
                        raise RuntimeError('SenseVoice worker exited before returning a result')
                    try:
                        response = json.loads(line)
                    except (ValueError, TypeError):
                        raise RuntimeError('SenseVoice returned invalid JSON') from None
                    if not isinstance(response, dict) or response.get('ok') is not True or not isinstance(response.get('text'), str):
                        raise RuntimeError('SenseVoice could not decode this PCM WAV')
                    cancellation.raise_if_cancelled()
                    return TranscriptionOutput(
                        response['text'], 'zh', 'sensevoice_json_v1',
                        {key: response[key] for key in ('load_seconds', 'decode_seconds', 'audio_seconds', 'chunks', 'working_MiB', 'peak_MiB') if key in response},
                    )
            except BrokenPipeError:
                self._stop()
                raise RuntimeError('SenseVoice worker communication failed') from None
            except BaseException:
                self._stop()
                raise

    def _stop(self):
        process, self._process = self._process, None
        if process is not None:
            if process.poll() is None:
                if os.name == 'nt':
                    # A Windows venv launcher may own the real interpreter child.
                    # Terminate only this adapter's process tree, never by name.
                    subprocess.run(
                        ['taskkill.exe', '/PID', str(process.pid), '/T', '/F'],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                else:
                    process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
            if self._reader is not None:
                self._reader.join(timeout=2)
            process.stdin.close()
            process.stdout.close()
        self._reader, self._responses = None, None

    def close(self):
        with self._lock:
            self._stop()


def discover_sensevoice_adapter(local_root: Path) -> SenseVoiceAdapter | None:
    """Read only our explicit installation manifest; never discover user media."""
    root = Path(local_root).resolve()
    manifest_path = root / 'sensevoice-trial' / 'runtime-manifest.json'
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest['version'] != SENSEVOICE_VERSION or manifest['model'] != SENSEVOICE_MODEL:
            return None
        verified = {}
        for relative, digest in manifest['sha256'].items():
            path = (root / relative).resolve()
            path.relative_to(root)
            if len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest) or not path.is_file():
                return None
            verified[path] = digest
        runtime = root / 'runtime' / 'sensevoice' / 'Scripts' / 'python.exe'
        model = root / 'models' / 'sensevoice' / SENSEVOICE_MODEL / 'model.int8.onnx'
        tokens = model.parent / 'tokens.txt'
        if not {runtime, model, tokens}.issubset(verified):
            return None
        return SenseVoiceAdapter(
            [runtime, '-I', '-X', 'utf8', '-u', Path(__file__).with_name('sensevoice_worker.py')],
            model, tokens, verified_files=verified,
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
