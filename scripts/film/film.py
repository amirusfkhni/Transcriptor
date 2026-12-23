"""Draws the film from the pictures shoot.py took and puts the music under it.

    python scripts/film/film.py PLATES SCORE.wav OUT.mp4 [--workers 4]       the film, 3840 x 2160, 60 frames a second
    python scripts/film/film.py PLATES - FOLDER --stills 5 12.5 ...           single frames, 1920 x 1080
"""

import argparse
import json
import math
import subprocess
import sys
from collections import OrderedDict
from pathlib import Path

import numpy as np
import skia
import soundfile as sf
import uharfbuzz as hb
from timeline import BEAT, END, VOICES

W, H, FPS = 1920, 1080, 60
WIN_W, WIN_H, BARH = 1120, 740, 34
ROOT = Path(__file__).resolve().parents[2]
FONTS = Path("/usr/share/fonts/opentype/inter")
INK, SOFT = (17, 19, 24), (104, 110, 122)
BLUE, VIOLET = (59, 130, 246), (124, 77, 255)


# -- time -------------------------------------------------------------------------------------- #
def clamp(x, a=0.0, b=1.0):
    return min(max(x, a), b)


def part(t, start, length):
    return clamp((t - start) / length)


def smooth(x):                                   # starts and stops without a jolt
    return x * x * x * (x * (6 * x - 15) + 10)


def out(x):                                      # arrives quickly, settles slowly
    return 1 - (1 - x) ** 4


def swing(x):                                    # a small overshoot
    return 1 + 2.2 * (x - 1) ** 3 + 1.2 * (x - 1) ** 2 if x < 1 else 1.0


def mix(a, b, k):
    return a + (b - a) * k


def rgb(c, alpha=1.0):
    return skia.Color(int(c[0]), int(c[1]), int(c[2]), int(round(255 * clamp(alpha))))


def blend(a, b, k):
    return tuple(mix(x, y, k) for x, y in zip(a, b, strict=True))


# -- the camera: (window x, window y, scale) shown in the middle of the picture ------------------ #
REST = (560, 262, 1.2)                          # the window under a headline
WHOLE = (560, 387, 1.27)
CAMERA = [  # (start, how long, where, drift of the scale per second)
    (0, .01, REST, 0),
    (12.75, 1.15, WHOLE, .004), (14.0, 1.7, (650, 262, 1.72), .006), (19.55, 1.4, REST, .002),
    (24.55, 1.0, (560, 400, 1.5), .006), (25.85, 1.5, (470, 212, 2.25), -.004), (29.6, 3.6, WHOLE, .002),
    (34.85, 1.2, REST, 0),
    (38.85, 1.35, (800, 262, 1.95), .008), (44.5, 1.1, (850, 232, 2.35), .006), (47.1, 1.1, (830, 240, 1.95), .004),
    (48.3, 1.2, REST, 0),
    (52.05, 1.4, (806, 405, 1.72), .006), (56.3, 1.5, REST, 0),
    (59.2, 1.3, (620, 575, 1.62), .008), (62.65, 1.4, (572, 262, 1.66), .006), (67.35, 1.4, (800, 285, 1.9), .008),
    (70.45, 1.2, REST, 0),
    (74.1, 1.5, (806, 330, 1.68), .008), (76.0, 1.3, (560, 322, 1.1), .003),
    (79.9, 1.6, (560, 262, 1.16), 0), (80.9, 5.8, (560, 300, 1.0), 0)]


def camera(t):
    x, y, z = CAMERA[0][2]
    for start, length, (tx, ty, tz), drift in CAMERA:
        if t <= start:
            break
        k = smooth(part(t, start, length))
        tz *= math.exp(drift * (t - start))
        x, y, z = mix(x, tx, k), mix(y, ty, k), math.exp(mix(math.log(z), math.log(tz), k))
    return x, y, z


# -- what the window shows ------------------------------------------------------------------------ #
HEARD = None
SCROLL = (53.3, 2.6)                             # the summary glides up


def plates():
    p = [(0, "start", 0), (11.75, "start-hover", .22), (12.5, "queued", .3)]
    for n in range(13):
        p.append((13.85 + n * .54, f"run{n:02d}", .16 if n else .22))
    p += [(22.5, "before-record", .45), (25.75, "rec00", .3)]
    p += [(VOICES["lecture"] + w[1], f"rec{k:02d}", .1) for k, w in enumerate(HEARD["lecture"], 1)]
    p += [(35.75, "rec-end", .3), (37.4, "library", .4), (38.8, "maya", .25)]
    p += [(VOICES["maya"] + w[1], f"play{k:02d}", .09) for k, w in enumerate(HEARD["maya"])]
    p += [(44.4, "play-end", .15), (45.05, "edit-sel", .1)]
    p += [(45.62 + k * .125, f"edit{k + 1}", .05) for k in range(5)]
    p += [(46.95, "edited", .22), (48.17, "saved", .3), (50.15, "summary", .45)]
    p += [(SCROLL[0] + SCROLL[1], "summary-end", 0), (57.5, "ask", .45)]
    p += [(59.95 + k * .048 + .012 * math.sin(k * 5.1), f"ask-t{k:02d}", .03) for k in range(1, 44)]
    p += [(62.55, "ask-search", .12), (63.2, "ask-found", .25)]
    p += [(64.0 + k * .078, f"ask-a{k:02d}", .08) for k in range(1, 29)]
    p += [(67.36, "moment00", .3)]
    p += [(VOICES["board"] + w[1], f"moment{k:02d}", .09) for k, w in enumerate(HEARD["board"]) if k]
    p += [(72.45, "translation", .45), (79.95, "final-light", .4)]
    return p


# -- words ------------------------------------------------------------------------------------------ #
HEADLINES = [  # (in, out, text)
    (10.05, 12.65, "Drop in a recording."), (20.6, 22.3, "It understands 100 languages."),
    (22.75, 24.4, "Or just press Record."), (35.7, 37.15, "Every word, as it’s said."),
    (37.5, 38.8, "Click a word to hear it."), (49.0, 50.2, "Fix it as you listen."),
    (50.6, 52.15, "The long meeting, made short."), (57.65, 59.15, "Ask all your recordings."),
    (71.25, 72.4, "It finds the very moment."), (72.75, 74.1, "Read it in your language."),
    (76.35, 79.8, "Then take it anywhere."), (82.4, 84.55, "It all stays on your computer."),
    (84.85, 87.0, "No account. No subscription. No time limits.")]
CHIPS = [  # (text, colour, x, y)
    ("Word", (43, 87, 154), 186, 470), ("PDF", (196, 43, 28), 1734, 420), ("Subtitles", (0, 120, 160), 190, 640),
    ("Web page", (180, 95, 6), 1728, 590), ("Excel", (16, 124, 65), 196, 810), ("MAXQDA, ATLAS.ti", (110, 60, 180), 1700, 760)]


class Type:
    """Text as shapes, so that it glides instead of jumping from pixel to pixel."""

    def __init__(self):
        self.faces, self.lines = {}, {}

    def face(self, name):
        if name not in self.faces:
            path = str(FONTS / f"{name}.otf")
            self.faces[name] = (skia.Font(skia.Typeface.MakeFromFile(path), 100), hb.Font(hb.Face(hb.Blob.from_file_path(path))))
        return self.faces[name]

    def words(self, text, name, size, track=0.0):
        """[(x, path)] for each word, and the whole width."""
        key = (text, name, size, track)
        if key in self.lines:
            return self.lines[key]
        font, shaper = self.face(name)
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(shaper, buf, {"kern": True, "liga": True, "calt": True})
        unit, x, words, at = size / shaper.face.upem, 0.0, [], None
        path = skia.Path()
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions, strict=True):
            if text[info.cluster] == " ":
                if at is not None:
                    words.append((at, path))
                path, at = skia.Path(), None
            else:
                at = x if at is None else at
                shape = font.getPath(info.codepoint)
                if shape is not None:
                    m = skia.Matrix()
                    m.setScale(size / 100, size / 100)
                    m.postTranslate(x - at + pos.x_offset * unit, 0)
                    path.addPath(shape, m)
            x += pos.x_advance * unit + track * size
        if at is not None:
            words.append((at, path))
        self.lines[key] = (words, x - track * size)
        return self.lines[key]


class Film:
    def __init__(self, folder: Path, scale: float):
        global HEARD
        self.folder, self.scale, self.type, self.cache = folder, scale, Type(), OrderedDict()
        HEARD = json.loads((folder.parent / "words.json").read_text())
        self.pts, self.size = {}, {}
        for f in folder.glob("plates-*.json"):
            d = json.loads(f.read_text())
            self.pts[f.stem[7:]] = d["pts"]
        self.plates = plates()
        a, rate = sf.read(str(folder.parent.parent / "tts/open.wav"), dtype="float32")
        n = rate // 100
        level = np.sqrt((a[: len(a) // n * n].reshape(-1, n) ** 2).mean(1))
        level = np.convolve(level, np.hanning(9) / np.hanning(9).sum(), "same")
        self.level = level / level.max()
        self.surface = skia.Surface(int(W * scale), int(H * scale))
        self.icon = self.icon_shapes()
        r = np.random.default_rng(3).integers(0, 256, (256, 256), dtype="uint8")
        self.grain = skia.Image.fromarray(np.dstack([r, r, r, np.full_like(r, 255)]), colorType=skia.kRGBA_8888_ColorType)
        self.clicks()

    # -- pictures ------------------------------------------------------------------------------ #
    def image(self, name):
        if name not in self.cache:
            if len(self.cache) > 7:
                self.cache.popitem(last=False)
            img = skia.Image.open(str(self.folder / f"{name}.png")).convert(
                colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kPremul_AlphaType)
            self.cache[name] = img.withDefaultMipmaps()
        self.cache.move_to_end(name)
        return self.cache[name]

    def draw_image(self, c, name, rect, alpha=1.0):
        c.drawImageRect(self.image(name), rect, skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear),
                        skia.Paint(Alphaf=clamp(alpha), AntiAlias=True))

    # -- the pointer --------------------------------------------------------------------------- #
    def clicks(self):
        s, r, v, a = self.pts["start_page"], self.pts["record"], self.pts["review"], self.pts["summary"]
        dx, dy = (WIN_W - r["dialog_size"][0]) / 2, (WIN_H - r["dialog_size"][1]) / 2 - 10
        self.dialog_at = (dx, dy)
        go = (r["go"][0] + dx, r["go"][1] + dy)
        my = (v["word grandfather"][0] - 57, v["word grandfather"][1])
        # (leaves, arrives, x, y): in the window, below its title bar; the first of a group appears there
        self.moves = [
            [(11.0, None, 1330, 640), (11.05, 12.35, 470, 330), (12.8, 13.6, *s["run"]), (14.1, 15.2, 1180, 760)],
            [(23.0, None, 330, 470), (23.15, 24.25, *s["record_btn"]), (24.75, 25.5, *go), (26.0, 27.0, 900, 760)],
            [(37.5, None, 520, 420), (37.65, 38.6, *v["row Interview with Maya.mp3"]), (39.0, 39.85, *my),
             (40.4, 41.3, 700, 330), (44.3, 44.95, *v["word addict"]), (45.4, 46.0, 985, 285), (47.2, 47.95, *v["save"]),
             (48.4, 49.4, 1010, 300)],
            [(61.3, None, 880, 560), (61.5, 62.35, *a["ask_btn"]), (62.8, 63.8, 640, 330),
             (66.3, 67.15, a["moment"][0], a["moment"][1]), (67.7, 68.7, 720, 420)]]
        self.gone = [(15.0, .5), (26.6, .5), (49.3, .5), (68.4, .5)]
        self.pressed = [(13.75, s["run_r"]), (24.375, s["record_btn_r"]), (25.625, None), (38.75, None), (40.0, None),
                        (44.92, None), (45.08, None), (48.125, v["save_r"]), (62.5, a["ask_btn_r"]), (67.3, None)]

    def pointer(self, t):
        for group, (gone, fade) in zip(self.moves, self.gone, strict=True):
            t0 = group[0][0]
            if not t0 <= t <= gone + fade:
                continue
            x, y = group[0][2:]
            for leave, arrive, tx, ty in group[1:]:
                k = smooth(part(t, leave, arrive - leave))
                if k > 0:
                    bend = math.sin(math.pi * k) * 0.05
                    x, y = mix(x, tx, k) - (ty - y) * bend, mix(y, ty, k) + (tx - x) * bend
            return x, y, out(part(t, t0, .4)) * (1 - part(t, gone, fade))
        return None

    # -- drawing ------------------------------------------------------------------------------- #
    def text(self, c, text, x, y, size, color, name="InterDisplay-SemiBold", track=-0.018, alpha=1.0, center=True):
        words, width = self.type.words(text, name, size, track)
        x -= width / 2 if center else 0
        for at, path in words:
            c.save()
            c.translate(x + at, y)
            c.drawPath(path, skia.Paint(AntiAlias=True, Color=rgb(color, alpha)))
            c.restore()
        return width

    def reveal(self, c, t, start, end, text, y, size, color, name="InterDisplay-SemiBold", step=.07):
        """Words rise into place one after the other and leave together."""
        if not start <= t < end + .45:
            return
        words, width = self.type.words(text, name, size, -0.022)
        gone = smooth(part(t, end, .42))
        for i, (at, path) in enumerate(words):
            k = part(t, start + i * step, .8)
            if k <= 0:
                continue
            a = min(1.0, k * 2.6) * (1 - gone)
            c.save()
            c.translate(W / 2 - width / 2 + at, y + (1 - out(k)) * size * .42 - gone * size * .22)
            paint = skia.Paint(AntiAlias=True, Color=rgb(color, a))
            soft = (1 - out(min(1, k * 1.5))) * 9 + gone * 5
            if soft > .25:
                paint.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, soft))
            c.drawPath(path, paint)
            c.restore()

    def background(self, c, t, dark):
        top, low = blend((251, 252, 254), (13, 14, 20), dark), blend((236, 240, 248), (7, 8, 12), dark)
        c.drawPaint(skia.Paint(Dither=True, Shader=skia.GradientShader.MakeLinear(
            [(0, 0), (0, H)], [rgb(top), rgb(low)])))
        for color, x, y, r, a, speed in ((BLUE, 420, 300, 900, .13, .11), (VIOLET, 1500, 760, 950, .11, .09),
                                         ((56, 189, 248), 1250, 60, 700, .07, .13)):
            cx, cy = x + 130 * math.sin(t * speed + x), y + 90 * math.cos(t * speed * 1.3 + y)
            a = a * (1 + .75 * dark)
            c.drawPaint(skia.Paint(Dither=True, Shader=skia.GradientShader.MakeRadial(
                (cx, cy), r, [rgb(color, a), rgb(color, a * .36), rgb(color, 0)], [0, .5, 1])))
        c.save()                                                       # a breath of grain keeps the gradients even
        c.scale(1 / self.scale, 1 / self.scale)
        c.drawPaint(skia.Paint(Alphaf=.012, Shader=self.grain.makeShader(
            skia.TileMode.kRepeat, skia.TileMode.kRepeat, skia.SamplingOptions())))
        c.restore()

    def shadow(self, c, rect, radius, strength, spread=1.0):
        c.save()
        c.clipRRect(skia.RRect.MakeRectXY(rect, radius, radius), skia.ClipOp.kDifference, True)
        for dy, sigma, a in ((26, 38, .17), (6, 9, .10)):
            r = rect.makeOffset(0, dy * spread)
            c.drawRRect(skia.RRect.MakeRectXY(r, radius, radius), skia.Paint(
                AntiAlias=True, Color=rgb((18, 28, 58), a * strength),
                MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, sigma * spread)))
        c.restore()

    def frame(self, c, dark):
        """The window's own title bar."""
        bar = blend((243, 245, 247), (27, 28, 31), dark)
        c.drawRect(skia.Rect.MakeWH(WIN_W, BARH + 1), skia.Paint(Color=rgb(bar)))
        ink = blend((70, 74, 82), (190, 194, 202), dark)
        self.text(c, "Transcriptor", 14, 22, 12, ink, "Inter-Medium", 0, center=False)
        p = skia.Paint(AntiAlias=True, Color=rgb(ink), Style=skia.Paint.kStroke_Style, StrokeWidth=1)
        x, y = WIN_W - 24, 17
        c.drawLine(x - 4.5, y - 4.5, x + 4.5, y + 4.5, p)
        c.drawLine(x + 4.5, y - 4.5, x - 4.5, y + 4.5, p)
        c.drawRoundRect(skia.Rect.MakeXYWH(x - 50.5, y - 4.5, 9, 9), 1.5, 1.5, p)
        c.drawLine(x - 96.5, y + .5, x - 87.5, y + .5, p)

    def screen(self, c, t):
        """What the app shows, one state melting into the next."""
        i = max(n for n, p in enumerate(self.plates) if p[0] <= t)
        first = i
        while first and self.plates[first][2] and t - self.plates[first][0] < self.plates[first][2] and i - first < 4:
            first -= 1
        r = skia.Rect.MakeXYWH(0, BARH, WIN_W, WIN_H)
        for n in range(first, i + 1):
            start, name, fade = self.plates[n]
            a = 1.0 if n == first or not fade else smooth(part(t, start, fade))
            self.draw_image(c, name, r, a)
        if SCROLL[0] < t < sum(SCROLL):
            self.glide(c, smooth(part(t, *SCROLL)))

    def glide(self, c, k):
        """The summary between its two ends, joined into one page, so that it moves by less than a pixel."""
        travel, x, y, w, h = self.pts["summary"]["summary_scroll"][0], *self.pts["summary"]["summary_view_r"]
        view, up = skia.Rect.MakeXYWH(x, y + BARH, w, h), travel * k
        bar = 12                                                         # the scroll bar has its own way down
        c.drawRect(skia.Rect.MakeXYWH(x + w - bar, y + BARH, bar, h), skia.Paint(Color=skia.ColorWHITE))
        for name, left, wide, top, tall, dy in (
                ("summary", x, w - bar, y, h, -up), ("summary-end", x, w - bar, y + h - travel, travel, travel - up),
                ("summary", x + w - bar, bar, y, h, up * h / (h + travel))):
            c.save()
            c.clipRect(view, True)
            c.translate(0, dy)
            c.clipRect(skia.Rect.MakeXYWH(left, top + BARH, wide, tall), True)
            self.draw_image(c, name, skia.Rect.MakeXYWH(0, BARH, WIN_W, WIN_H), 1)
            c.restore()

    def window(self, c, t):
        rise = out(part(t, 9.45, 1.25))
        gone = smooth(part(t, 86.1, 1.35))
        a = min(1, part(t, 9.45, .55)) * (1 - gone)
        if a <= 0 or t > 87.6:
            return
        dark = smooth(part(t, 80.5, 2.6))
        x, y, z = camera(t)
        c.save()
        c.translate(W / 2, H / 2 + (1 - rise) * 260 + gone * 60)
        s = z * mix(.9, 1, rise) * mix(1, .93, gone)
        c.scale(s, s)
        c.translate(-x, -y)
        rect = skia.Rect.MakeWH(WIN_W, WIN_H + BARH)
        self.shadow(c, rect, 10, a * mix(1, 1.6, dark))
        clip = skia.RRect.MakeRectXY(rect, 10, 10)
        fading = a < 1
        if fading:
            c.saveLayerAlpha(rect.makeOutset(3, 3), int(255 * a))
        c.save()
        c.clipRRect(clip, True)
        self.frame(c, dark)
        self.screen(c, t)
        if dark > 0:
            self.draw_image(c, "final-dark", skia.Rect.MakeXYWH(0, BARH, WIN_W, WIN_H), dark)
        if t < 10.55:                                                    # the sign hasn't landed yet
            c.drawRect(skia.Rect.MakeXYWH(26, 13 + BARH, 40, 40), skia.Paint(Color=rgb((243, 244, 247))))
        self.press(c, t, False)
        self.dialogs(c, t)
        c.restore()
        c.drawRRect(clip, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=.8, Color=rgb(
            blend((20, 30, 60), (255, 255, 255), dark), .13)))
        if fading:
            c.restore()
        self.cards(c, t, s)
        self.cursor(c, t, s)
        c.restore()

    def press(self, c, t, dialog):
        for at, r in self.pressed:
            if r and not dialog and 0 <= t - at < .26:
                k = math.sin(math.pi * part(t, at - .02, .28))
                c.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(r[0], r[1] + BARH, r[2], r[3]), 6, 6),
                            skia.Paint(AntiAlias=True, Color=rgb((0, 0, 0), .16 * k)))

    def dialogs(self, c, t):
        for name, start, end, (w, h), (dx, dy) in (
                ("dialog", 24.45, 25.72, self.pts["record"]["dialog_size"], self.dialog_at),
                ("export", 76.3, 79.75, self.pts["translation"]["export_size"], ((WIN_W - 640) / 2, 82))):
            if not start <= t <= end + .3:
                continue
            k, gone = part(t, start, .42), smooth(part(t, end, .26))
            c.drawRect(skia.Rect.MakeWH(WIN_W, WIN_H + BARH), skia.Paint(Color=rgb((14, 18, 30), .26 * smooth(k) * (1 - gone))))
            c.save()
            c.translate(dx + w / 2, dy + BARH + h / 2)
            s = mix(.94, 1, out(k)) * mix(1, .97, gone)
            c.scale(s, s)
            c.translate(-w / 2, -h / 2)
            a = min(1, k * 2) * (1 - gone)
            r = skia.Rect.MakeWH(w, h)
            self.shadow(c, r, 10, a * 1.2, .8)
            c.save()
            c.clipRRect(skia.RRect.MakeRectXY(r, 10, 10), True)
            self.draw_image(c, name, r, a)
            if name == "dialog" and 0 <= t - 25.625 < .26:
                g = self.pts["record"]["go_r"]
                c.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(*g), 6, 6), skia.Paint(
                    AntiAlias=True, Color=rgb((0, 0, 0), .16 * math.sin(math.pi * part(t, 25.605, .28)))))
            c.restore()
            c.restore()

    def cards(self, c, t, s):
        """Four recordings carried in and let go."""
        if not 11.0 <= t <= 13.1:
            return
        from shoot_names import DROPPED
        colors = [(59, 130, 246), (124, 77, 255), (14, 165, 233), (236, 72, 153)]
        px, py, seen = self.pointer(t) or (470, 330, 1)
        for i in reversed(range(4)):
            fly = smooth(part(t, 12.42 + i * .05, .48))
            fan = out(part(t, 11.0 + i * .05, .8))
            x = mix(px + 30 + i * 13 * fan, 113, fly)
            y = mix(py + 26 + i * 40 * fan, 71 + i * 60, fly)
            a = seen * (1 - part(t, 12.74 + i * .05, .22))
            if a <= 0:
                continue
            c.save()
            c.translate(x, y + BARH)
            c.rotate(mix(-3 + i * 2.2, 0, fly))
            r = skia.Rect.MakeWH(mix(262, 300, fly), 50)
            self.shadow(c, r, 9, a * .75 * (1 - fly), .5)
            c.drawRRect(skia.RRect.MakeRectXY(r, 9, 9), skia.Paint(AntiAlias=True, Color=rgb((255, 255, 255), a)))
            c.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(9, 9, 32, 32), 7, 7),
                        skia.Paint(AntiAlias=True, Color=rgb(colors[i], a)))
            if DROPPED[i].endswith("mp4"):
                tri = skia.Path()
                tri.addPoly([(20.5, 18), (32, 25), (20.5, 32)], True)
                c.drawPath(tri, skia.Paint(AntiAlias=True, Color=rgb((255, 255, 255), a)))
            else:
                for k, hh in enumerate((6, 13, 18, 10, 5)):
                    c.drawRoundRect(skia.Rect.MakeXYWH(15.5 + k * 4.2, 25 - hh / 2, 2.2, hh), 1.1, 1.1,
                                    skia.Paint(AntiAlias=True, Color=rgb((255, 255, 255), a)))
            self.text(c, DROPPED[i], 51, 30, 13, INK, "Inter-Medium", 0, a, center=False)
            c.restore()

    def cursor(self, c, t, s):
        at = self.pointer(t)
        if not at:
            return
        x, y, a = at
        down = 0.0
        c.save()
        c.translate(x, y + BARH)
        for when, _ in self.pressed:
            down = max(down, math.sin(math.pi * part(t, when - .09, .24)))
            k = part(t, when, .5)
            if 0 < k < 1:
                c.drawCircle(0, 0, (6 + 20 * out(k)) * 1.3 / s, skia.Paint(
                    AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=2.2 / s, Color=rgb(BLUE, .5 * (1 - k) * a)))
        size = 1.55 / s * (1 - .14 * down)
        c.scale(size, size)
        p = skia.Path()
        p.addPoly([(0, 0), (0, 18.2), (4.3, 14.2), (7.2, 20.9), (10.1, 19.6), (7.3, 13.1), (13.1, 12.7)], True)
        c.save()
        c.translate(0, 1.6)
        c.drawPath(p, skia.Paint(AntiAlias=True, Color=rgb((0, 0, 0), .32 * a),
                                 MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 1.8)))
        c.restore()
        c.drawPath(p, skia.Paint(AntiAlias=True, Color=rgb((255, 255, 255), a), Style=skia.Paint.kStrokeAndFill_Style,
                                 StrokeWidth=2.3, StrokeJoin=skia.Paint.kRound_Join))
        c.drawPath(p, skia.Paint(AntiAlias=True, Color=rgb((20, 22, 28), a)))
        c.restore()

    # -- the name -------------------------------------------------------------------------------- #
    @staticmethod
    def icon_shapes():
        return [(52, 78, 44), (82, 58, 84), (112, 40, 120), (142, 62, 76), (172, 76, 48), (202, 90, 20)]

    def draw_icon(self, c, x, y, size, alpha=1.0, plate=1.0, lines=1.0, bars=1.0, glow=0.0):
        c.save()
        c.translate(x - size / 2, y - size / 2)
        c.scale(size / 256, size / 256)
        r = skia.Rect.MakeXYWH(8, 8, 240, 240)
        if glow:
            c.drawRRect(skia.RRect.MakeRectXY(r.makeOffset(0, 16), 56, 56), skia.Paint(
                AntiAlias=True, Color=rgb(blend(BLUE, VIOLET, .5), glow * alpha),
                MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 26)))
        if plate > 0:
            c.save()
            c.translate(128, 128)
            c.scale(mix(.55, 1, plate), mix(.55, 1, plate))
            c.translate(-128, -128)
            c.drawRRect(skia.RRect.MakeRectXY(r, 56, 56), skia.Paint(
                AntiAlias=True, Dither=True, Alphaf=clamp(alpha * plate * 1.6), Shader=skia.GradientShader.MakeLinear(
                    [(8, 8), (248, 248)], [rgb(BLUE, clamp(alpha * plate * 1.6)), rgb(VIOLET, clamp(alpha * plate * 1.6))])))
            c.restore()
        white = skia.Paint(AntiAlias=True, Color=rgb((255, 255, 255), alpha * bars))
        if bars > 0:
            for bx, by, bh in self.icon:
                c.drawRoundRect(skia.Rect.MakeXYWH(bx, by, 16, bh), 8, 8, white)
        for yy, w, a, late in ((172, 152, .95, 0), (196, 108, .7, .25)):
            k = out(clamp(lines * 1.25 - late))
            if k > 0:
                c.drawRoundRect(skia.Rect.MakeXYWH(52, yy, max(12, w * k), 12), 6, 6,
                                skia.Paint(AntiAlias=True, Color=rgb((255, 255, 255), a * alpha * min(1, k * 3))))
        c.restore()

    def opening(self, c, t):
        """A sentence is said; its sound becomes the app's sign."""
        if t > 10.9:
            return
        icon_x, icon_y, size = W / 2, 430.0, 250.0
        k = smooth(part(t, 3.75, 1.25))                                  # sound -> sign
        if t < 5.05:
            voice, count, mid = t - VOICES["open"], 61, 30
            for i in range(count):
                if 28 <= i < 34:
                    bx, by, bh = self.icon[i - 28]
                    end = (icon_x + (bx + 8 - 128) * size / 256, icon_y + (by + bh / 2 - 128) * size / 256, 16 * size / 256,
                           bh * size / 256)
                else:
                    end = (icon_x + (i - mid) * 3, icon_y, 0.0, 0.0)
                far = abs(i - mid) / mid
                n = (voice - far * .16) * 100
                loud = float(np.interp(n, np.arange(len(self.level)), self.level, 0, 0))
                shape = (1 - far ** 2) * (.55 + .45 * math.sin(i * 1.9 + t * 7.0) ** 2)
                idle = 7 + 5 * math.sin(t * 2.4 + i * .42) * (1 - far)
                born = out(part(t, .1 + far * .5, .7))
                now = (W / 2 + (i - mid) * 21, icon_y, 9 * born, (idle + 250 * loud * shape) * born)
                x, y, w, h = (mix(a, b, k) for a, b in zip(now, end, strict=True))
                if w > .4:
                    c1 = blend(BLUE, VIOLET, i / count)
                    white = smooth(part(t, 4.2, .5)) if 28 <= i < 34 else 0
                    c.drawRoundRect(skia.Rect.MakeXYWH(x - w / 2, y - max(h, w) / 2, w, max(h, w)), w / 2, w / 2, skia.Paint(
                        AntiAlias=True, Color=rgb(blend(c1, (255, 255, 255), white), 1)))
        plate = smooth(part(t, 4.05, .95))
        fly = smooth(part(t, 9.3, 1.25))
        if plate > 0:
            x, y, z = camera(t)
            s = z * mix(.9, 1, out(part(t, 9.45, 1.25)))
            tx, ty = W / 2 + (46 - x) * s, H / 2 + (33 + BARH - y) * s + (1 - out(part(t, 9.45, 1.25))) * 260
            up = smooth(part(t, 5.0, .9)) * 40
            x, y = mix(icon_x, tx, fly), mix(icon_y - up, ty, fly) - math.sin(math.pi * fly) * 30
            sz = mix(size, 33.5 * s, fly) * (1 + .035 * math.sin(math.pi * part(t, 4.95, .5)))
            if t >= 5.05:
                a = 1 - part(t, 10.55, .3)
                self.draw_icon(c, x, y, sz, a, 1, part(t, 5.0, .7), 1, .3 * (1 - fly))
        words = self.type.words("The best ideas are spoken out loud.", "InterDisplay-Medium", 58, -0.018)
        gone = smooth(part(t, 3.35, .5))
        for (at, path), said in zip(words[0], HEARD["open"], strict=True):
            kk = part(t, VOICES["open"] + said[1] - .06, .5)
            if kk <= 0 or gone >= 1:
                continue
            c.save()
            c.translate(W / 2 - words[1] / 2 + at, 790 + (1 - out(kk)) * 16 - gone * 12)
            c.drawPath(path, skia.Paint(AntiAlias=True, Color=rgb(INK, min(1, kk * 2) * (1 - gone))))
            c.restore()
        self.reveal(c, t, 5.05, 9.05, "Transcriptor", 668, 118, INK)
        self.reveal(c, t, 6.1, 9.1, "Turns what people say into words you can use.", 752, 40, SOFT, "Inter-Regular", .045)

    def ending(self, c, t):
        if t < 87.2:
            return
        k = part(t, 87.42, .95)
        if k > 0:
            size = 210 * mix(.72, 1, swing(k))
            self.draw_icon(c, W / 2, 372, size, min(1, k * 3), 1, part(t, 87.75, .7), 1, .5 * out(k))
        white, grey = (246, 247, 250), (168, 174, 188)
        self.reveal(c, t, 87.7, 99, "Transcriptor", 610, 112, white)
        self.reveal(c, t, 89.0, 99, "Free for Windows and Mac", 690, 42, grey, "Inter-Regular", .06)
        self.reveal(c, t, 90.1, 99, "github.com/amirusfkhni/Transcriptor", 800, 32, (122, 162, 255), "Inter-Medium", .06)

    def chips(self, c, t):
        for i, (text, color, x, y) in enumerate(CHIPS):
            start = 76.875 + i * BEAT / 2
            k, gone = part(t, start, .7), smooth(part(t, 79.55 + i * .03, .4))
            if k <= 0 or gone >= 1:
                continue
            width = self.type.words(text, "Inter-SemiBold", 28, 0)[1] + 92
            side = -1 if x < W / 2 else 1
            c.save()
            c.translate(x + side * (1 - out(k)) * 60, y + 5 * math.sin(t * 1.5 + i * 1.3) - gone * 14)
            s = mix(.8, 1, swing(k))
            c.scale(s, s)
            a = min(1, k * 2.4) * (1 - gone)
            r = skia.Rect.MakeXYWH(-width / 2, -34, width, 68)
            self.shadow(c, r, 34, a * .8, .6)
            c.drawRRect(skia.RRect.MakeRectXY(r, 34, 34), skia.Paint(AntiAlias=True, Color=rgb((255, 255, 255), a)))
            c.drawCircle(-width / 2 + 36, 0, 9, skia.Paint(AntiAlias=True, Color=rgb(color, a)))
            self.text(c, text, -width / 2 + 58, 10, 28, INK, "Inter-SemiBold", 0, a, center=False)
            c.restore()

    def draw(self, t):
        c = self.surface.getCanvas()
        c.save()
        c.scale(self.scale, self.scale)
        dark = smooth(part(t, 80.5, 2.6))
        self.background(c, t, dark)
        if t < 5.05 and part(t, 4.05, .95) > 0:                          # the sign's plate, behind the bars
            plate = smooth(part(t, 4.05, .95))
            self.draw_icon(c, W / 2, 430, 250, 1, plate, 0, 0, .3 * plate)
        self.window(c, t)
        self.chips(c, t)
        ink = blend(INK, (246, 247, 250), smooth(part(t, 80.6, 1.6)))
        for start, end, text in HEADLINES:
            self.reveal(c, t, start, end, text, 150, 76 if len(text) < 32 else 66, ink)
        self.opening(c, t)
        self.ending(c, t)
        black = max(1 - smooth(part(t, 0, .5)), smooth(part(t, END - 1.7, 1.5)))
        if black > 0:
            c.drawPaint(skia.Paint(Color=rgb((255, 255, 255) if t < 5 else (0, 0, 0), black)))
        c.restore()
        return self.surface

    def pixels(self, t):
        return self.draw(t).makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)


def ffmpeg(*args, **kw):
    import imageio_ffmpeg
    return [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", *map(str, args)]


def piece(folder, first, last, path):
    film = Film(folder, 2)
    cmd = ffmpeg("-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W * 2}x{H * 2}", "-r", FPS, "-i", "-", "-vf",
                 "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "medium",
                 "-crf", 16, "-x264-params", "keyint=120:open-gop=0", "-threads", 2, "-color_primaries", "bt709",
                 "-color_trc", "bt709", "-colorspace", "bt709", path)
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for n in range(first, last):
        p.stdin.write(film.pixels(n / FPS).tobytes())
    p.stdin.close()
    if p.wait():
        raise SystemExit("the encoder stopped")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("plates", type=Path)
    a.add_argument("score")
    a.add_argument("out", type=Path)
    a.add_argument("--stills", type=float, nargs="+")
    a.add_argument("--scale", type=float, default=1)
    a.add_argument("--workers", type=int, default=4)
    a.add_argument("--piece", type=int, nargs=2)
    o = a.parse_args()
    if o.stills:
        o.out.mkdir(parents=True, exist_ok=True)
        film = Film(o.plates, o.scale)
        for t in o.stills:
            film.draw(t).makeImageSnapshot().save(str(o.out / f"{t:06.2f}.png"), skia.kPNG)
        return
    if o.piece:
        piece(o.plates, *o.piece, o.out)
        return
    frames, size = int(END * FPS), 240
    todo = [(n, min(n + size, frames)) for n in range(0, frames, size)]
    parts = o.out.with_suffix("")
    parts.mkdir(parents=True, exist_ok=True)
    running = []
    for n, (first, last) in enumerate(todo):
        while len(running) >= o.workers:
            running[:] = [p for p in running if p.poll() is None]
            import time
            time.sleep(.2)
        target = parts / f"{n:03d}.mp4"
        if not target.exists():
            running.append(subprocess.Popen([sys.executable, __file__, str(o.plates), "-", str(target), "--piece",
                                             str(first), str(last)]))
    if any(p.wait() for p in running):
        raise SystemExit("a piece failed")
    (parts / "list.txt").write_text("".join(f"file '{n:03d}.mp4'\n" for n in range(len(todo))))
    subprocess.run(ffmpeg("-f", "concat", "-safe", 0, "-i", parts / "list.txt", "-i", o.score, "-map", "0:v", "-map", "1:a",
                          "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", o.out), check=True)


if __name__ == "__main__":
    main()
