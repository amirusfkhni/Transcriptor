"""The film's music, written for it and played by sampled instruments, with the four spoken lines.

    python scripts/film/music.py SAMPLES VOICES OUT.wav

SAMPLES holds `vsco` (VS Chamber Orchestra CE, public domain) and `piano` (Salamander Grand by Alexander Holm,
CC BY 3.0). The voices are synthetic.
"""

import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf
from pedalboard import Compressor, HighpassFilter, HighShelfFilter, LowpassFilter, LowShelfFilter, Pedalboard
from scipy.ndimage import minimum_filter1d, uniform_filter1d
from scipy.signal import fftconvolve, resample_poly
from timeline import BAR, BEAT, END, LENGTH, VOICES, bar

SR = 48000
N = int(END * SR)
ROOT = Path(sys.argv[1])
rng = np.random.default_rng(7)
KITS = {
    "violins": ("vsco/Strings/Violin Section/susVib/*_v1.wav", 1),
    "violas": ("vsco/Strings/Viola Section/susvib/*_v1_1.wav", 1),
    "cellos": ("vsco/Strings/Cello Section/susvib/*_v1_1.wav", 1),
    "vpizz": ("vsco/Strings/Violin Section/Pizz/*_v1_rr*.wav", 1),
    "pizz": ("vsco/Strings/Viola Section/pizz/*_v1_rr*.wav", 1),
    "bass": ("vsco/Strings/Solo Contrabass/Pizz/*_v1_rr*.wav", 1),
    "marimba": ("vsco/Percussion/Marimba/*.wav", 1),
    "glock": ("vsco/Percussion/Glock/*.wav", 1),
    "piano": ("piano/Samples/*v6.flac", 0), "piano_soft": ("piano/Samples/*v3.flac", 0),
}
NOTE = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}


def read(path) -> np.ndarray:
    a, rate = sf.read(str(path), dtype="float32", always_2d=True)
    if rate != SR:
        a = resample_poly(a, 160, 147) if rate == 44100 else resample_poly(a, SR, rate)
    a = a[:, :2] if a.shape[1] > 1 else np.repeat(a, 2, 1)
    loud = np.abs(a).max(1)
    at = int(np.argmax(loud > loud.max() * 0.02))
    return a[max(0, at - 96):].astype("float32")


def pitch(a: np.ndarray, name: str, octave: int) -> float:
    """The note played: the one in its name (VSCO counts octaves one lower), with its tuning measured."""
    import re
    m = re.search(r"_([A-G]#?)(\d)(?=[_v]|$)", "_" + name)
    note = NOTE[m[1]] + 12 * (int(m[2]) + 1 + octave)
    if not octave:
        return note
    x = a[int(0.12 * SR):int(0.12 * SR) + 32768].mean(1)
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x)), 1 << 19))
    freqs = np.fft.rfftfreq(1 << 19, 1 / SR)
    cents = np.arange(-45, 46, 1)
    score = [np.log1p(np.interp([440 * 2 ** ((note + c / 100 - 69) / 12) * k for k in (1, 2, 3, 4)], freqs, spec)).sum()
             for c in cents]
    return note + cents[int(np.argmax(score))] / 100


@lru_cache(None)
def kit(name):
    glob, octave = KITS[name]
    out = []
    for path in sorted(ROOT.glob(glob)):
        a = read(path)
        out.append((pitch(a, path.stem, octave), a / (np.sqrt((a[:SR // 2] ** 2).mean()) + 1e-9) * 0.05))
    return out


@lru_cache(None)
def tone(name, midi, turn) -> np.ndarray:
    notes = kit(name)
    near = min(abs(p - midi) for p, _ in notes)
    close = [a for a in notes if abs(a[0] - midi) < near + 0.7]
    p, a = close[turn % len(close)]
    step = 2 ** ((midi - p) / 12)
    x = np.arange(0, len(a) - 1, step)
    i = x.astype(int)
    f = (x - i)[:, None].astype("float32")
    return a[i] * (1 - f) + a[i + 1] * f


class Track:
    def __init__(self, gain=1.0, pan=0.0, send=0.3):
        self.a, self.gain, self.pan, self.send, self.n = np.zeros((N, 2), "float32"), gain, pan, send, 0

    def add(self, at, sound, vel=1.0):
        i = int(round(at * SR))
        if i >= N:
            return
        s = sound[: N - i] * vel
        self.a[i:i + len(s)] += s

    def play(self, name, at, midi, length, vel=1.0, attack=0.004, release=0.25, human=0.006):
        self.n += 1
        s = tone(name, midi, self.n)
        n = min(len(s), int((length + release) * SR))
        s = s[:n].copy()
        up, down = int(attack * SR), min(int(release * SR), n)
        s[:up] *= np.sin(np.linspace(0, np.pi / 2, up))[:, None] ** 2
        s[n - down:] *= np.cos(np.linspace(0, np.pi / 2, down))[:, None] ** 2
        self.add(max(0, at + rng.normal(0, human)), s, vel * (1 + rng.normal(0, 0.05)))

    def out(self):
        left, right = np.cos((self.pan + 1) * np.pi / 4), np.sin((self.pan + 1) * np.pi / 4)
        return self.a * [left * 1.414 * self.gain, right * 1.414 * self.gain]


def kick(deep=1.0):
    t = np.arange(int(0.42 * SR)) / SR
    f = 46 + 62 * np.exp(-t * 34)
    x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 8.5) * np.minimum(1, t / 0.002)
    return np.repeat((x * deep)[:, None], 2, 1).astype("float32")


def shaker(length=0.09, bright=1.0):
    n = int(length * SR)
    x = rng.normal(0, 1, (n, 2))
    x = Pedalboard([HighpassFilter(6500), LowpassFilter(12500)])(x.T.astype("float32"), SR).T
    env = np.sin(np.linspace(0, np.pi, n)) ** 1.5
    return (x * env[:, None] * bright * 0.05).astype("float32")


def sub(midi, length):
    t = np.arange(int((length + 0.15) * SR)) / SR
    f = 440 * 2 ** ((midi - 69) / 12)
    env = np.minimum(1, t / 0.03) * np.minimum(1, np.maximum(0, (length + 0.15 - t) / 0.15))
    x = (np.sin(2 * np.pi * f * t) + 0.16 * np.sin(4 * np.pi * f * t)) * env
    return np.repeat(x[:, None], 2, 1).astype("float32")


# D major, one chord a bar: (bass, the chord's voices, the running figure's notes)
D = (38, (57, 62, 66), (62, 66, 69, 74, 76, 74, 69, 66))
BM = (35, (54, 62, 66), (59, 62, 66, 71, 73, 71, 66, 62))
G = (31, (55, 59, 66), (59, 62, 66, 71, 74, 71, 66, 62))
A = (33, (57, 61, 64), (61, 64, 69, 73, 76, 73, 69, 64))
EM = (28, (55, 59, 64), (59, 64, 67, 71, 74, 71, 67, 64))
DF = (30, (57, 62, 69), (62, 66, 69, 74, 78, 74, 69, 66))              # D over F#
CHORDS = [D, G,  D, G,  D, BM, G, A, G,  D, BM, G, A, BM, G,  D, G, BM, G, A,  G, DF, A,
          BM, G, D, A, G, A,  D, G, A,  BM, G, A,  D, D, D, D]
THEME = {  # the tune, in beats from the start of its bar: (beat, note, length)
    0: [(0, 78, 1.5), (1.5, 76, .5), (2, 74, 2)], 1: [(0, 73, 1), (1, 74, 1), (2, 69, 2)],
    2: [(0, 71, 1.5), (1.5, 73, .5), (2, 74, 2)], 3: [(0, 76, 3), (3, 73, 1)]}


def compose():
    t = {"piano": Track(3.0, -0.08, 0.32), "soft": Track(2.5, 0.05, 0.5), "violins": Track(0.55, -0.32, 0.5),
         "violas": Track(0.25, 0.18, 0.5), "cellos": Track(0.45, 0.36, 0.45), "pizz": Track(1.35, 0.3, 0.34),
         "vpizz": Track(1.1, -0.34, 0.34), "bass": Track(1.3, 0, 0.12), "sub": Track(0.085, 0, 0),
         "marimba": Track(1.2, 0.22, 0.36), "glock": Track(0.32, -0.2, 0.6), "kick": Track(0.42, 0, 0.05),
         "shaker": Track(1.1, 0.25, 0.12), "cym": Track(0.4, 0, 0.4)}
    beat = lambda b, x: bar(b) + x * BEAT                                               # noqa: E731

    def pad(b, vel, bars=1.0, high=False, who=("cellos", "violas")):
        root, voices, _ = CHORDS[b]
        n = bars * BAR
        if "cellos" in who:
            t["cellos"].play("cellos", bar(b) - 0.05, root + 12, n, vel, 0.45, 0.7, 0)
            t["cellos"].play("cellos", bar(b) - 0.05, voices[0], n, vel * 0.8, 0.5, 0.7, 0)
        if "violas" in who:
            for v in voices[1:]:
                t["violas"].play("violas", bar(b) - 0.05, v, n, vel * 0.8, 0.5, 0.7, 0)
        if high:
            t["violins"].play("violins", bar(b) - 0.05, voices[2] + 12, n, vel * 0.55, 0.6, 0.8, 0)

    def figure(b, vel, name="pizz", steps=range(8), up=0):
        notes = CHORDS[b][2]
        for i in steps:
            t[name].play(name, bar(b) + i * BEAT / 2, notes[i] + up, 0.5, vel * (1.0 if i % 4 == 0 else 0.72), human=0.004)

    def groove(b, vel, four=False, shake=True):
        for x in ((0, 1, 2, 3) if four else (0, 2, 2.5)):
            t["kick"].add(beat(b, x), kick(), vel * (0.6 if x == 2.5 else 1))
        if shake:
            for i in range(16):
                t["shaker"].add(beat(b, i / 4) + (0.012 if i % 2 else 0), shaker(0.07 + 0.03 * (i % 4 == 2)),
                                vel * (1.0 if i % 4 == 2 else 0.4))
        root = CHORDS[b][0] + (12 if CHORDS[b][0] < 33 else 0)
        for x, n in ((0, 1.4), (1.5, 0.45), (2, 1.8)):
            t["sub"].add(beat(b, x), sub(root, n * BEAT), vel)
            t["bass"].play("bass", beat(b, x), root, n * BEAT, vel * 0.8)

    def chords(b, vel, pattern=((0, 1.4), (1.5, 2.4))):
        root, voices, _ = CHORDS[b]
        for x, n in pattern:
            t["piano"].play("piano", beat(b, x), root + 12, n * BEAT, vel * 0.7, release=0.5)
            for k, v in enumerate(voices):
                t["piano"].play("piano", beat(b, x) + k * 0.006, v, n * BEAT, vel * 0.6, release=0.5)

    def tune(b, k, vel, name="soft", kind="piano_soft", up=0, legato=0.0):
        for x, n, ln in THEME[k]:
            t[name].play(kind, beat(b, x), n + up, ln * BEAT + legato, vel, 0.004 if "piano" in kind else 0.12,
                         0.9 if "piano" in kind else 0.45)

    def swell(to, kind="Short", vel=1.0):
        a = read(ROOT / f"vsco/Percussion/susCymb1-cresc-{kind}_v1.wav")
        env = np.convolve(np.abs(a).max(1), np.ones(2400) / 2400, "same")
        top = int(np.argmax(env))
        length = int(2.2 * SR)
        a = a[max(0, top - length):top + int(1.6 * SR)].copy()
        a[:min(length, top)] *= np.linspace(0, 1, min(length, top))[:, None] ** 2
        cut = min(length, top)
        a[cut:] *= np.exp(-np.arange(len(a) - cut) / SR * 2.6)[:, None]
        t["cym"].add(to - cut / SR, a / np.abs(a).max(), 0.5 * vel)

    def boom(at, vel=1.0):
        a = read(ROOT / "vsco/Percussion/BDrumNewhit_v3_rr1_Sum.wav")
        t["kick"].add(at, a / np.abs(a).max(), 0.8 * vel)

    # open: room for a voice, then the name
    t["cellos"].play("cellos", 0.0, 50, 2 * BAR, 0.5, 1.2, 0.9, 0)
    t["violas"].play("violas", 0.6, 57, 2 * BAR - 0.6, 0.35, 1.6, 0.9, 0)
    for x, n in ((0, 74), (5.5, 69), (6, 74), (6.5, 76), (7, 78)):
        t["soft"].play("piano_soft", x * BEAT, n, 3, 0.55 + x * 0.05, release=1.2)
    boom(bar(2), 0.6)
    for b, k in ((2, 0), (3, 1)):
        pad(b, 0.6, high=True)
        tune(b, k, 0.95)
        for n in (CHORDS[b][0] + 12, *CHORDS[b][1]):
            t["soft"].play("piano_soft", bar(b), n, BAR, 0.6, release=0.8)
    swell(bar(4))
    # drop: it starts to move
    for i, b in enumerate(range(4, 9)):
        figure(b, 0.62 + 0.05 * i)
        groove(b, 0.62 + 0.07 * min(i, 3), shake=i > 0)
        chords(b, 0.5)
        if i >= 2:
            pad(b, 0.42, high=i > 2)
            figure(b, 0.45, "vpizz", (0, 3, 6), 12)
    # record: a breath for the speaker
    for b in (9, 10):
        figure(b, 0.6)
        groove(b, 0.6 if b == 9 else 0.45)
        chords(b, 0.45)
        pad(b, 0.35)
    for b in (11, 12, 13):
        pad(b, 0.6)
        t["sub"].add(bar(b), sub(CHORDS[b][0] + (12 if CHORDS[b][0] < 33 else 0), BAR * 0.9), 0.6)
        for x, n in ((0, CHORDS[b][2][3]), (2, CHORDS[b][2][4])):
            t["soft"].play("piano_soft", beat(b, x), n, 2 * BEAT, 0.55, release=1.2)
    figure(14, 0.4, steps=(0, 2, 4, 5, 6, 7))
    pad(14, 0.6, high=True)
    swell(bar(15), vel=0.7)
    # listen
    figure(15, 0.6)
    figure(15, 0.6, "marimba", (0, 2, 4, 6))
    groove(15, 0.65)
    chords(15, 0.45)
    for b in (16, 17):
        pad(b, 0.55)
        for x in (0, 2):
            t["soft"].play("piano_soft", beat(b, x), CHORDS[b][2][3 + int(x > 0)], 2 * BEAT, 0.5, release=1.2)
    for b in (18, 19):
        figure(b, 0.65)
        figure(b, 0.6, "marimba", (0, 2, 4, 6))
        groove(b, 0.7)
        chords(b, 0.45)
        pad(b, 0.4)
    # summary: the strings take the tune
    for i, b in enumerate((20, 21, 22)):
        pad(b, 0.6)
        tune(b, (2, 0, 3)[i], 0.7, "violins", "violins", 0, 0.1)
        figure(b, 0.6)
        groove(b, 0.65, shake=i > 0)
        chords(b, 0.5)
    # ask
    for i, b in enumerate((23, 24, 25)):
        figure(b, 0.6, "marimba")
        figure(b, 0.5, steps=(0, 3, 6))
        groove(b, 0.55 + 0.06 * i)
        chords(b, 0.38)
        if i:
            pad(b, 0.38 + 0.08 * i, high=i > 1)
    figure(26, 0.5, "marimba", (0, 2, 4, 6))
    pad(26, 0.6)
    tune(26, 3, 0.5)
    for b in (27, 28):
        pad(b, 0.55, high=b == 28)
        for x in (0, 2):
            t["soft"].play("piano_soft", beat(b, x), CHORDS[b][2][3 + int(x > 0)], 2 * BEAT, 0.5, release=1.2)
    figure(28, 0.5, steps=(4, 5, 6, 7))
    swell(bar(29), vel=1.1)
    # anywhere: everyone
    boom(bar(29), 0.7)
    for i, b in enumerate((29, 30, 31)):
        pad(b, 0.68)
        tune(b, (0, 2, 3)[i], 0.85, "violins", "violins", 0, 0.1)
        tune(b, (0, 2, 3)[i], 0.7, "piano", "piano")
        tune(b, (0, 2, 3)[i], 0.8, "glock", "glock", 12)
        figure(b, 0.7)
        figure(b, 0.6, "marimba", (0, 2, 4, 6))
        groove(b, 0.8, four=True)
        chords(b, 0.55)
    # private: quiet and low
    boom(bar(32), 0.5)
    for i, b in enumerate((32, 33, 34)):
        pad(b, 0.68 + 0.04 * i, high=i > 0)
        t["sub"].add(bar(b), sub(CHORDS[b][0] + (12 if CHORDS[b][0] < 33 else 0), BAR * 0.95), 0.75)
        for x, n in ((0, 3), (1.5, 4), (3, 5)) if i < 2 else ((0, 3), (1, 4), (2, 3), (3, 4)):
            t["soft"].play("piano_soft", beat(b, x), CHORDS[b][2][n], 2 * BEAT, 0.62, release=1.4)
    swell(bar(35), "Median", 0.9)
    # end: home, and left to ring
    boom(bar(35), 0.8)
    for n, v in ((38, .8), (50, .7), (57, .6), (62, .6), (66, .6)):
        t["piano"].play("piano", bar(35) + (n - 38) * 0.0006, n, 7.5, 0.95 * v, release=1.0, human=0)
    tune(35, 0, 0.95, "soft", "piano_soft")
    for x, n in ((4, 73), (5, 74), (6, 81), (8, 74)):
        t["soft"].play("piano_soft", bar(35) + x * BEAT, n, 4, 0.75 - x * 0.03, release=1.5)
    t["sub"].add(bar(35), sub(38, 2.4) * np.linspace(1, 0, int(2.55 * SR))[:, None], 0.8)
    for name, n, v in (("cellos", 50, .75), ("cellos", 57, .55), ("violas", 62, .55), ("violas", 66, .5),
                       ("violins", 74, .42), ("violins", 78, .34)):
        t[name].play(name, bar(35) - 0.06, n, 3.6, v, 0.35, 3.4, 0)
    return t


def hall(seconds=2.6):
    """A smooth concert-hall echo: high notes fade sooner than low ones."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    out = np.zeros((n, 2), "float32")
    noise = rng.normal(0, 1, (n, 2)).astype("float32")
    for lo, hi, decay in ((120, 500, 2.4), (500, 2000, 2.0), (2000, 5000, 1.3), (5000, 9000, 0.7)):
        band = Pedalboard([HighpassFilter(lo), LowpassFilter(hi)])(noise.T, SR).T
        out += band * np.exp(-6.9 * t / decay)[:, None]
    out *= np.minimum(1, t / 0.03)[:, None]
    out = np.vstack([np.zeros((int(0.022 * SR), 2)), out])
    return (out / np.sqrt((out ** 2).sum(0).mean())).astype("float32")


def main():
    import pyloudnorm
    voices_dir, out = Path(sys.argv[2]), Path(sys.argv[3])
    tracks = compose()
    dry, wet = np.zeros((N, 2)), np.zeros((N, 2))
    for tr in tracks.values():
        o = tr.out()
        dry += o
        wet += o * tr.send
    ir = hall()
    room = np.stack([fftconvolve(wet[:, c], ir[:, c])[:N] for c in (0, 1)], 1)
    music = (dry + room * 0.75).astype("float32")
    music = Pedalboard([HighpassFilter(30), LowShelfFilter(180, -1.5), HighShelfFilter(7000, 2.0),
                        Compressor(-20, 1.8, 25, 220)])(music.T, SR).T
    meter = pyloudnorm.Meter(SR)
    music = music * 10 ** ((-17.0 - meter.integrated_loudness(music)) / 20)
    duck, speech = np.ones(N), np.zeros((N, 2), "float32")
    for name, at in VOICES.items():
        a, rate = sf.read(str(voices_dir / f"{name}.wav"), dtype="float32")
        a = resample_poly(a, SR, rate).astype("float32")
        a = Pedalboard([HighpassFilter(85), LowShelfFilter(220, -1.5), HighShelfFilter(5500, 1.5),
                        Compressor(-22, 2.2, 6, 120)])(a[None], SR)[0]
        a = a * 10 ** ((-17.5 - meter.integrated_loudness(np.pad(a, (0, SR)))) / 20)
        i = int(at * SR)
        small = fftconvolve(a, ir[:int(0.5 * SR)].mean(1) * np.exp(-np.arange(int(0.5 * SR)) / SR * 11))[:len(a) + SR // 3]
        speech[i:i + len(a)] += a[:, None]
        speech[i:i + len(small)] += small[:, None] * 0.05
        x = np.arange(N) / SR
        up, down = 0.45, 0.8
        gate = np.clip((x - (at - up)) / up, 0, 1) * np.clip((at + LENGTH[name] + down - x) / down, 0, 1)
        duck = np.minimum(duck, 1 - (1 - 10 ** (-8.5 / 20)) * (0.5 - 0.5 * np.cos(np.pi * gate)))
    t = np.arange(N) / SR
    fade = np.where(t > END - 2.6, np.cos(np.clip((t - (END - 2.6)) / 2.5, 0, 1) * np.pi / 2) ** 2, 1.0)
    mix = (music * (duck * fade)[:, None] + speech).astype("float32")
    mix = mix * 10 ** ((-14.5 - meter.integrated_loudness(mix)) / 20)
    over = np.minimum(1, 10 ** (-1.6 / 20) / np.maximum(np.abs(mix).max(1), 1e-6))         # a gentle, looking-ahead limiter
    hold = uniform_filter1d(minimum_filter1d(over, int(0.03 * SR)), int(0.03 * SR))
    print("limiter at most", round(20 * np.log10(hold.min()), 1), "dB; active", round(float((hold < 0.97).mean()) * 100, 1), "%")
    mix = (mix * hold[:, None]).astype("float32")
    peak = np.abs(resample_poly(mix, 4, 1)).max()
    mix *= min(1, 10 ** (-1.2 / 20) / peak)
    sf.write(str(out), mix, SR, subtype="PCM_24")
    if len(sys.argv) > 4:
        for k, tr in tracks.items():
            r = np.sqrt((tr.out() ** 2).mean(1))
            print(f"{k:9s}", " ".join(f"{20 * np.log10(np.sqrt((r[int(bar(b) * SR):int(bar(b + 1) * SR)] ** 2).mean()) + 1e-6):4.0f}"
                                      for b in range(38)))
        for k in KITS:
            print(k, sorted(round(p, 2) for p, _ in kit(k)))
    print("loudness", round(meter.integrated_loudness(mix), 1), "peak dB", round(20 * np.log10(peak), 2))
    print("bars     ", " ".join(f"{meter.integrated_loudness(mix[int(bar(b) * SR):int(bar(b + 1) * SR)]):4.0f}" for b in range(38)))


if __name__ == "__main__":
    main()
