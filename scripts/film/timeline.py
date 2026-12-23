"""When everything in the film happens. The picture and the music are both made from this."""

BEAT = 0.625                       # 96 beats a minute
BAR = 4 * BEAT
END = 96.0


def bar(n: float) -> float:
    return n * BAR


SCENES = {"open": 0, "logo": 2, "drop": 4, "record": 9, "listen": 15, "summary": 20, "ask": 23, "anywhere": 29,
          "private": 32, "end": 35}                                   # in bars
VOICES = {"open": 0.95, "lecture": 27.1, "maya": 40.15, "board": 67.7}      # seconds
LENGTH = {"open": 1.9, "lecture": 8.5, "maya": 4.2, "board": 3.3}
