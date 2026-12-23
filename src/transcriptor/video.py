"""A copy of a video with its subtitles burned in, so they show in any player and on any site.

Each subtitle is drawn once as an image (by Qt, which shapes every script and right-to-left
text) and laid over the frames it belongs to; the video is encoded as H.264 and the sound as AAC,
in an MP4 that plays everywhere.
"""

import bisect
import sys
import threading
from fractions import Fraction
from pathlib import Path
from typing import Callable

from . import core
from .i18n import tr


class VideoError(RuntimeError):
    """Something went wrong, with a message meant for people."""


def has_video(media: Path) -> bool:
    try:
        import av
        with av.open(str(media)) as c:
            return any(s.type == "video" and (s.frames or 0) != 1 and s.codec_context.width for s in c.streams.video)
    except Exception:
        return False


def subtitle_cues(segments, words=None, speakers=None, names=None):
    """The subtitles, each change of speaker opening with their name."""
    if speakers and any(speakers):
        cues = []
        for who, segs, ws in core._speaker_turns(segments, words, speakers):
            for k, (s, e, t) in enumerate(core.subtitle_cues(segs, ws if any(ws) else None)):
                name = core.speaker_label(who, names)
                cues.append((s, e, f"{name}: {t}" if name and k == 0 else t))
        return cues
    return core.subtitle_cues(segments, words)


def _caption(text: str, width: int, height: int, size_pct: float):
    """One subtitle as an RGBA image: white text with a dark outline, centred."""
    import numpy as np
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter

    font = QFont("Helvetica Neue" if sys.platform == "darwin" else "Segoe UI")
    font.setPixelSize(max(14, int(min(width, height) * size_pct)))
    font.setWeight(QFont.DemiBold)
    fm = QFontMetrics(font)
    box_w = int(width * 0.9)
    rect = fm.boundingRect(QRect(0, 0, box_w, height), Qt.AlignHCenter | Qt.TextWordWrap, text)
    pad = max(4, font.pixelSize() // 6)
    img = QImage(box_w + 2 * pad, rect.height() + 2 * pad, QImage.Format_RGBA8888)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setFont(font)
    area = QRect(pad, pad, box_w, rect.height())
    flags = Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap
    p.setPen(QColor(0, 0, 0, 230))
    o = max(2, font.pixelSize() // 14)
    for dx in range(-o, o + 1):
        for dy in range(-o, o + 1):
            if dx * dx + dy * dy <= o * o and (dx or dy):
                p.drawText(area.translated(dx, dy), flags, text)
    p.setPen(QColor(255, 255, 255))
    p.drawText(area, flags, text)
    p.end()
    arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(img.height(), img.bytesPerLine())
    return arr[:, :img.width() * 4].reshape(img.height(), img.width(), 4).copy()


def _quarter_turns(media: Path) -> int:
    """How many quarter turns (anticlockwise) players give this video's picture."""
    import av
    with av.open(str(media)) as c:
        frame = next(c.decode(video=0), None)
        return round((getattr(frame, "rotation", 0) or 0) / 90) % 4


def burn(media: Path, cues, out: Path, progress: Callable[[float], None] | None = None,
         cancel: threading.Event | None = None, size_pct: float = 0.055, audio: Path | None = None) -> Path:
    """Write *media* with *cues* [(start, end, text)] drawn on it into *out* (.mp4). The sound comes
    from *audio* when given (a video downloaded without it), otherwise from *media* itself."""
    import av
    import numpy as np

    try:
        src = av.open(str(media))
        snd = av.open(str(audio or media))
    except Exception as exc:
        raise VideoError(tr("The video couldn't be opened: {exc}").format(exc=exc)) from exc
    tmp = out.with_name(out.name + ".part.mp4")
    dst = None
    try:
        if not src.streams.video:
            raise VideoError(tr("This recording has no picture, so there is nothing to put subtitles on."))
        vin = src.streams.video[0]
        vin.thread_type = "AUTO"
        ain = snd.streams.audio[0] if snd.streams.audio else None
        turns = _quarter_turns(media)                          # a phone held upright: shown turned
        width, height = vin.codec_context.width // 2 * 2, vin.codec_context.height // 2 * 2
        full = (width, height)
        if turns % 2:
            width, height = height, width
        duration = float(src.duration / 1e6) if src.duration else max((e for _s, e, _t in cues), default=1.0)
        starts = [s for s, _e, _t in cues]
        images: dict = {}

        dst = av.open(str(tmp), "w", format="mp4")
        rate = vin.average_rate or vin.guessed_rate or Fraction(30, 1)
        vout = dst.add_stream("libx264", rate=rate)
        vout.width, vout.height, vout.pix_fmt = width, height, "yuv420p"
        vout.options = {"crf": "20", "preset": "veryfast"}
        vout.codec_context.time_base = vin.time_base or Fraction(1, 90000)
        aout = resampler = sound = None
        if ain is not None:
            aout = dst.add_stream("aac", rate=48000, layout="stereo")
            aout.bit_rate = 160000
            resampler = av.AudioResampler(format="fltp", layout="stereo", rate=48000)
            sound = snd.decode(ain)
        heard = 0.0                                            # how far the sound has been written

        def sound_until(t):
            nonlocal heard, sound
            while sound is not None and heard <= t:
                frame = next(sound, None)
                if frame is None:
                    sound = None
                    break
                heard = float(frame.time or heard) + frame.samples / (frame.sample_rate or 48000)
                frame.pts = None
                for f in resampler.resample(frame):
                    for packet in aout.encode(f):
                        dst.mux(packet)

        def upright(frame):
            rgb = frame.to_ndarray(format="rgb24", width=full[0], height=full[1])
            return np.ascontiguousarray(np.rot90(rgb, turns)) if turns else rgb

        last, end = -1.0, 0.0
        for frame in src.decode(vin):
            if cancel is not None and cancel.is_set():
                raise core.StopTranscription
            t = float(frame.time) if frame.time is not None else 0.0
            end = max(end, t + 1 / float(rate))
            sound_until(t)
            i = bisect.bisect_right(starts, t) - 1
            if 0 <= i < len(cues) and t < cues[i][1]:
                rgb = upright(frame)
                if i not in images:
                    images[i] = _caption(cues[i][2], width, height, size_pct)
                cap = images[i]
                h, w = cap.shape[:2]
                x = max(0, (width - w) // 2)
                y = max(0, height - h - int(height * 0.06))
                h, w = min(h, height - y), min(w, width - x)
                region = rgb[y:y + h, x:x + w].astype(np.float32)
                alpha = cap[:h, :w, 3:4].astype(np.float32) / 255.0
                rgb[y:y + h, x:x + w] = (region * (1 - alpha) + cap[:h, :w, :3] * alpha).astype(np.uint8)
                new = av.VideoFrame.from_ndarray(rgb, format="rgb24").reformat(format="yuv420p")
            elif turns:
                new = av.VideoFrame.from_ndarray(upright(frame), format="rgb24").reformat(format="yuv420p")
            else:
                new = frame.reformat(width=width, height=height, format="yuv420p")
            new.pts, new.time_base = frame.pts, frame.time_base
            for packet in vout.encode(new):
                dst.mux(packet)
            if progress and t - last >= 1.0:
                last = t
                progress(min(t / duration, 1.0) if duration else 0.0)
        for packet in vout.encode(None):
            dst.mux(packet)
        if aout is not None:
            sound_until(end - 0.05)                            # the sound stops with the picture
            for f in resampler.resample(None):
                for packet in aout.encode(f):
                    dst.mux(packet)
            for packet in aout.encode(None):
                dst.mux(packet)
        dst.close()
        dst = None
        tmp.replace(out)
        return out
    except (core.StopTranscription, VideoError):
        raise
    except Exception as exc:
        raise VideoError(tr("The subtitled video couldn't be made: {exc}").format(exc=exc)) from exc
    finally:
        for c in (dst, src, snd):
            try:
                if c is not None:
                    c.close()
            except Exception:
                pass
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
