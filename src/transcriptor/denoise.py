"""Background noise reduction before transcribing: a steady hum, a fan, hiss or room noise.

Spectral gating, as in the well-known noisereduce method: the noise is measured per frequency from
the quietest moments of the recording, then each moment keeps what rises above it. Done in blocks,
so memory use stays small however long the recording is. Only numpy is needed.
"""

import numpy as np

N_FFT, HOP = 512, 128                    # 32 ms windows at 16 kHz
BLOCK = 16000 * 30                       # thirty seconds at a time


def _stft(x, window):
    frames = 1 + (len(x) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(frames)[:, None]
    return np.fft.rfft(x[idx] * window, axis=1)


def _istft(spec, window, length):
    frames = (np.fft.irfft(spec, n=N_FFT, axis=1) * window).astype(np.float32)
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(len(frames))[:, None]
    size = max(length + N_FFT, int(idx.max()) + 1)
    out = np.zeros(size, dtype=np.float32)
    norm = np.zeros(size, dtype=np.float32)
    np.add.at(out, idx, frames)
    np.add.at(norm, idx, np.broadcast_to(window ** 2, frames.shape))
    norm[norm < 1e-8] = 1.0
    return (out / norm)[:length]


def _smooth(g: np.ndarray, n: int) -> np.ndarray:
    """A running mean of *n* frames along time."""
    c = np.cumsum(np.pad(g, ((n // 2 + 1, n // 2), (0, 0)), mode="edge"), axis=0)
    return ((c[n:] - c[:-n]) / n).astype(np.float32)


def noise_profile(audio: np.ndarray, window) -> np.ndarray:
    """The noise floor per frequency: the quiet tenth of the recording, sampled across it."""
    picks = []
    step = max(len(audio) // 40, N_FFT * 4)
    for start in range(0, max(len(audio) - N_FFT, 1), step):
        piece = audio[start:start + N_FFT * 64]
        if len(piece) > N_FFT:
            picks.append(np.abs(_stft(piece, window)))
    if not picks:
        return np.zeros(N_FFT // 2 + 1, dtype=np.float32)
    mags = np.concatenate(picks)
    return np.percentile(mags, 10, axis=0).astype(np.float32)


def reduce_noise(audio: np.ndarray, strength: float = 0.85) -> np.ndarray:
    """*audio* (mono float32) with steady background noise turned down."""
    audio = np.asarray(audio, dtype=np.float32)
    if len(audio) < N_FFT * 8:
        return audio
    window = np.hanning(N_FFT).astype(np.float32)
    floor = noise_profile(audio, window) * 1.6                  # a margin above the measured noise
    out = np.empty_like(audio)
    pad = N_FFT
    for start in range(0, len(audio), BLOCK):
        a, b = max(0, start - pad), min(len(audio), start + BLOCK + pad)
        piece = audio[a:b]
        if len(piece) <= N_FFT:
            out[start:start + BLOCK] = audio[start:start + BLOCK]
            continue
        spec = _stft(np.pad(piece, (0, N_FFT)), window)
        mag = np.abs(spec)
        gain = np.clip((mag - floor) / np.maximum(mag, 1e-9), 0.0, 1.0)
        gain = _smooth(gain, 5)                                  # over time: no "musical" noise
        gain = 1.0 - strength * (1.0 - gain)
        clean = _istft(spec * gain, window, len(piece))
        out[start:min(start + BLOCK, len(audio))] = clean[start - a:start - a + min(BLOCK, len(audio) - start)]
    return out
