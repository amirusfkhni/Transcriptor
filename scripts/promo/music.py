"""The promo film's soundtrack: an original, calm, modern piece made from scratch (no samples).

96 BPM in C major. Bars start on beat 2 so every scene cut in the film lands on a downbeat.
"""

import numpy as np

RATE = 48000
DEBUG = False
BPM = 96
BEAT = 60 / BPM
BAR0 = 2                       # beats before the first full bar (a soft pickup under the logo)

# Four-bar loop: Cmaj9 | Am9 | Fmaj9 | Gsus4 → G
CHORDS = [
    [48, 55, 59, 62, 64],      # C  G  B  D  E
    [45, 52, 55, 59, 60],      # A  E  G  B  C
    [41, 48, 52, 55, 57],      # F  C  E  G  A
    [43, 50, 55, 60, 62],      # G  D  G  C  D  (sus4)
]
ARP = [                        # bell arpeggio, an octave and a bit above
    [72, 76, 79, 83, 79, 76, 74, 76],
    [69, 72, 76, 79, 76, 72, 71, 72],
    [65, 69, 72, 76, 72, 69, 67, 69],
    [67, 72, 74, 79, 74, 71, 74, 79],
]


def hz(note):
    return 440.0 * 2 ** ((note - 69) / 12)


def env_adsr(n, a, d, s, r, sustain_len):
    """Attack, decay, sustain level, release (seconds); sustain_len is how long the note is held."""
    t = np.arange(n) / RATE
    e = np.where(t < a, t / max(a, 1e-6),
                 np.where(t < a + d, 1 - (1 - s) * (t - a) / max(d, 1e-6), s))
    after = t - sustain_len
    e = np.where(after > 0, e * np.exp(-after / max(r, 1e-6)), e)
    return e


def lowpass(x, cutoff):
    """One-pole low-pass, run forwards and backwards for a gentle 12 dB slope with no phase shift."""
    from scipy.signal import filtfilt
    a = np.exp(-2 * np.pi * cutoff / RATE)
    return filtfilt([1 - a], [1, -a], x, axis=0)


def highpass(x, cutoff):
    return x - lowpass(x, cutoff)


class Mix:
    def __init__(self, seconds):
        self.n = int(seconds * RATE)
        self.bus = {k: np.zeros((self.n, 2)) for k in ("pad", "arp", "bass", "drums", "fx")}

    def add(self, bus, at, mono, pan=0.0, gain=1.0):
        i = int(at * RATE)
        if i >= self.n:
            return
        mono = mono[: self.n - i] * gain
        left, right = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
        self.bus[bus][i:i + len(mono), 0] += mono * left
        self.bus[bus][i:i + len(mono), 1] += mono * right


def pad_note(freq, length, rng, release=0.9):
    n = int((length + max(1.6, release * 5)) * RATE)
    t = np.arange(n) / RATE
    out = np.zeros(n)
    for detune in (-0.0045, 0.0, 0.0052):
        f = freq * (1 + detune)
        phase = rng.uniform(0, 2 * np.pi)
        for h in range(1, 7):
            out += np.sin(2 * np.pi * f * h * t + phase * h) / h ** 1.6
    out *= env_adsr(n, 0.45, 0.6, 0.75, release, length)
    return out / 6


def bell(freq, length=1.2, decay=0.42):
    n = int((length + 0.6) * RATE)
    t = np.arange(n) / RATE
    tone = (np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * freq * 2 * t) * np.exp(-t / 0.18)
            + 0.12 * np.sin(2 * np.pi * freq * 3.01 * t) * np.exp(-t / 0.08))
    return tone * np.exp(-t / decay) * np.minimum(t / 0.004, 1)


def bass_note(freq, length, release=0.12):
    n = int((length + max(0.3, release * 5)) * RATE)
    t = np.arange(n) / RATE
    tone = np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(2 * np.pi * freq * 2 * t)
    return tone * env_adsr(n, 0.01, 0.25, 0.7, release, length)


def kick():
    n = int(0.45 * RATE)
    t = np.arange(n) / RATE
    f = 44 + 90 * np.exp(-t / 0.035)
    phase = 2 * np.pi * np.cumsum(f) / RATE
    return np.sin(phase) * np.exp(-t / 0.17) * np.minimum(t / 0.002, 1)


def clap(rng):
    n = int(0.25 * RATE)
    t = np.arange(n) / RATE
    noise = highpass(rng.standard_normal(n), 900)
    noise = lowpass(noise, 5000)
    e = np.exp(-t / 0.06) + 0.6 * np.exp(-np.maximum(t - 0.012, 0) / 0.04) * (t > 0.012)
    return noise * e * 0.5


def hat(rng, open_=False):
    n = int((0.18 if open_ else 0.05) * RATE)
    t = np.arange(n) / RATE
    noise = highpass(rng.standard_normal(n), 7000)
    return noise * np.exp(-t / (0.06 if open_ else 0.012)) * 0.35


def tick():
    """A soft mouse click."""
    n = int(0.03 * RATE)
    t = np.arange(n) / RATE
    return (np.sin(2 * np.pi * 2600 * t) * np.exp(-t / 0.004) + 0.5 * np.sin(2 * np.pi * 1300 * t)
            * np.exp(-t / 0.007))


def riser(rng, seconds):
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    noise = rng.standard_normal(n)
    out = np.zeros(n)
    steps = 24
    for k in range(steps):                          # sweep a band upward in steps, crossfaded
        a, b = k * n // steps, (k + 1) * n // steps
        cut = 300 * (12000 / 300) ** (k / steps)
        seg = lowpass(noise[a:b], cut)
        out[a:b] = seg
    return out * (t / seconds) ** 2.2 * 0.35


def reverb(x, seconds=2.2, rng=None):
    from scipy.signal import fftconvolve
    rng = rng or np.random.default_rng(7)
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    ir = rng.standard_normal((n, 2)) * np.exp(-t / (seconds / 5))[:, None]
    ir = lowpass(ir, 6000)
    ir[: int(0.012 * RATE)] = 0                    # a little pre-delay
    ir /= np.sqrt((ir ** 2).sum(axis=0))
    return np.stack([fftconvolve(x[:, c], ir[:, c])[: len(x)] for c in range(2)], axis=1)


def compose(total_seconds, clicks=(), breakdown=(30, 42), drums_from=6, hats_from=14, end_at=78,
            whooshes=(), fade_out=1.2):
    """*clicks* are times of mouse clicks (seconds). Beats for sections are counted from 0."""
    rng = np.random.default_rng(2026)
    mix = Mix(total_seconds)
    total_beats = int(total_seconds / BEAT)

    def chord_at(beat):
        return max(0, (beat - BAR0)) // 4 % 4 if beat >= BAR0 else 3

    # Pad: one chord per bar; the pickup holds the G.
    mix.add("pad", 0, sum(pad_note(hz(nn), BAR0 * BEAT, rng) for nn in CHORDS[3][1:]), gain=0.18)
    for bar_start in range(BAR0, total_beats, 4):
        last = bar_start >= end_at
        length = (5 if last else 4) * BEAT
        idx = 0 if last else chord_at(bar_start)
        notes = CHORDS[idx]
        tone = sum(pad_note(hz(nn), length, rng, release=1.9 if last else 0.9) for nn in notes[1:])
        quiet = bar_start < drums_from or breakdown[0] <= bar_start < breakdown[1]
        g = 0.22 if quiet else 0.3
        mix.add("pad", bar_start * BEAT, tone, pan=-0.15, gain=g)
        mix.add("pad", bar_start * BEAT + 0.01, tone, pan=0.15, gain=g * 0.85)
        if last:
            break

    # Bells: from the logo on, every eighth note; sparse in the intro and the quiet section.
    for e in range(0, total_beats * 2):
        beat = e / 2
        if beat >= end_at:
            break
        quiet = beat < drums_from or breakdown[0] <= beat < breakdown[1]
        if quiet and e % 2:
            continue
        idx = chord_at(int(beat))
        note = ARP[idx][e % 8]
        gain = 0.3 if quiet else 0.26
        mix.add("arp", beat * BEAT, bell(hz(note)), pan=0.35 if e % 2 else -0.35, gain=gain)
    # The last chord on the end card: rolled slowly upward, left to ring, then two quiet echoes.
    for i, nn in enumerate([60, 67, 72, 76, 79, 83]):
        mix.add("arp", end_at * BEAT + i * 0.085, bell(hz(nn), 5.0, decay=1.5), pan=(i - 2.5) * 0.16,
                gain=0.16 if nn > 60 else 0.12)
    for beats, nn, g in ((2, 79, 0.1), (3.5, 76, 0.07), (5, 72, 0.05)):
        mix.add("arp", (end_at + beats) * BEAT, bell(hz(nn), 3.0, decay=1.1), pan=0.3 if nn != 76 else -0.3,
                gain=g)

    # Bass: root on 1, fifth-ish push on the "and" of 3.
    for bar_start in range(BAR0, int(end_at), 4):
        if bar_start < drums_from:
            continue
        root = CHORDS[chord_at(bar_start)][0] - 12
        held = breakdown[0] <= bar_start < breakdown[1]
        mix.add("bass", bar_start * BEAT, bass_note(hz(root), (4 if held else 2.4) * BEAT), gain=0.26)
        if not held:
            mix.add("bass", (bar_start + 2.5) * BEAT, bass_note(hz(root), 1.2 * BEAT), gain=0.2)
    mix.add("bass", end_at * BEAT, bass_note(hz(36), 4 * BEAT, release=1.4), gain=0.25)

    # Drums.
    k, c = kick(), clap(rng)
    kick_times = []
    for b in range(int(drums_from), int(end_at)):
        if breakdown[0] <= b < breakdown[1]:
            continue
        kick_times.append(b * BEAT)
        mix.add("drums", b * BEAT, k, gain=0.55)
        breath = b >= end_at - 2
        if b >= hats_from and (b - BAR0) % 2 == 1 and not breath:
            mix.add("drums", b * BEAT, c, gain=0.45)
        if b >= hats_from and not breath:
            mix.add("drums", (b + 0.5) * BEAT, hat(rng), pan=0.25, gain=0.6)
            if (b - BAR0) % 4 == 3:
                mix.add("drums", (b + 0.75) * BEAT, hat(rng), pan=0.3, gain=0.35)
    mix.add("drums", end_at * BEAT, k, gain=0.5)
    kick_times.append(end_at * BEAT)

    # Risers into the logo drop and out of the quiet section.
    for target, length, g in ((drums_from, 2.4 * BEAT, 0.6), (breakdown[1], 3.6 * BEAT, 0.6),
                              (end_at, 3.0 * BEAT, 0.42)):
        r = riser(rng, length)
        mix.add("fx", target * BEAT - length, r, gain=g)
    for w in whooshes:                      # a soft swell under a visual change
        r = riser(rng, 1.3)
        mix.add("fx", w - 1.0, r, gain=0.2)
    for at in clicks:
        mix.add("fx", at, tick(), gain=0.22)

    # Sidechain: the pad and bells breathe with the kick.
    duck = np.ones(mix.n)
    for kt in kick_times:
        i = int(kt * RATE)
        n = min(int(0.3 * RATE), mix.n - i)
        if n > 0:
            duck[i:i + n] *= 1 - 0.45 * np.exp(-np.arange(n) / RATE / 0.09)
    for bus in ("pad", "arp"):
        mix.bus[bus] *= duck[:, None]

    if DEBUG:
        for name, b in mix.bus.items():
            print(name, round(20 * np.log10(np.sqrt((b ** 2).mean()) + 1e-9), 1))
    pad = lowpass(mix.bus["pad"], 2600)
    dry = pad * 0.8 + mix.bus["arp"] + lowpass(mix.bus["bass"], 400) + mix.bus["drums"] + mix.bus["fx"]
    wet = reverb(pad * 0.5 + mix.bus["arp"] * 0.9 + mix.bus["drums"] * 0.15 + mix.bus["fx"] * 0.4)
    out = dry + 0.35 * wet
    out = highpass(out, 30)
    fade = int(fade_out * RATE)
    out[-fade:] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, fade)))[:, None]   # an even fade to silence
    out[: int(0.02 * RATE)] *= np.linspace(0, 1, int(0.02 * RATE))[:, None]
    out /= np.abs(out).max()
    out = np.tanh(out * 1.6) / np.tanh(1.6)      # gentle glue
    out *= 10 ** (-1.0 / 20) / np.abs(out).max()
    return out.astype(np.float32)


if __name__ == "__main__":
    import sys
    import wave
    DEBUG = True
    audio = compose(56.25, clicks=[9.6, 27.0])
    path = sys.argv[1] if len(sys.argv) > 1 else "promo-music.wav"
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((audio * 32767).astype("<i2").tobytes())
    print("wrote", path)
