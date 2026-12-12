"""Isolated local SenseVoice worker. stdin/stdout carry one JSON line per job."""

from __future__ import annotations

import argparse
import json
import sys
import time
import wave


def memory_usage():
    """Measure the inference interpreter, not a Windows venv launcher."""
    if sys.platform != 'win32':
        return {}
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in (
                'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage', 'QuotaNonPagedPoolUsage',
                'PagefileUsage', 'PeakPagefileUsage')]
    kernel = ctypes.WinDLL('kernel32')
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.WinDLL('psapi')
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return {}
    return {'working_MiB': round(counters.WorkingSetSize / 1048576, 1),
            'peak_MiB': round(counters.PeakWorkingSetSize / 1048576, 1)}


def audio_chunks(stream, np):
    """Bound encoder inputs to 25 seconds, preferring quiet cuts after 15s."""
    rate = stream.getframerate()
    if stream.getnchannels() != 1 or stream.getsampwidth() != 2 or stream.getcomptype() != 'NONE':
        raise ValueError('audio_format')
    if rate < 8000 or rate > 96000:
        raise ValueError('audio_rate')
    while stream.tell() < stream.getnframes():
        start = stream.tell()
        samples = np.frombuffer(stream.readframes(rate * 25), dtype='<i2').astype(np.float32) / 32768.0
        if not len(samples):
            break
        if stream.tell() < stream.getnframes():
            hop = max(1, rate // 10)
            candidates = range(rate * 15, len(samples) - hop + 1, hop)
            cut = min(candidates, key=lambda i: float(np.mean(samples[i:i + hop] ** 2))) + hop // 2
            samples = samples[:cut]
            stream.setpos(start + cut)
        yield rate, samples


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', required=True)
    parser.add_argument('--tokens', required=True)
    parser.add_argument('--threads', type=int, default=4)
    args = parser.parse_args()
    # Imports and native initialization stay out of the player's UI process.
    import numpy as np
    import sherpa_onnx

    if sherpa_onnx.__version__ != '1.13.8':
        raise RuntimeError('runtime_version')
    started = time.monotonic()
    recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=args.model, tokens=args.tokens, num_threads=args.threads,
        use_itn=True, language='zh', provider='cpu', debug=False,
    )
    load_seconds = time.monotonic() - started
    for line in sys.stdin:
        try:
            request = json.loads(line)
            started = time.monotonic()
            texts = []
            chunks = 0
            with wave.open(request['audio'], 'rb') as wav:
                duration = wav.getnframes() / wav.getframerate()
                for rate, samples in audio_chunks(wav, np):
                    chunks += 1
                    if np.max(np.abs(samples), initial=0) <= 1 / 32768:
                        continue
                    stream = recognizer.create_stream()
                    stream.accept_waveform(rate, samples)
                    recognizer.decode_stream(stream)
                    texts.append(stream.result.text.strip())
            response = {
                'ok': True, 'text': '\n'.join(t for t in texts if t), 'language': 'zh',
                'decode_seconds': time.monotonic() - started,
                'load_seconds': load_seconds, 'audio_seconds': duration, 'chunks': chunks,
                **memory_usage(),
            }
            load_seconds = 0.0
        except Exception:
            # Neither paths nor audio content may enter persisted diagnostics.
            response = {'ok': False, 'error': 'SenseVoice could not decode this PCM WAV'}
        print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
