"""Who spoke when: speaker labels with sherpa-onnx.

Two small models (about 35 MB together) are downloaded the first time speaker labels are used:
one finds where speech by one voice starts and stops, the other tells voices apart. Everything
then runs offline, like the transcription itself.
"""

import os
import tarfile
import threading
from pathlib import Path
from typing import Callable, List, Tuple

from . import core

_RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
SEGMENTATION = (_RELEASES + "speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
                "segmentation.onnx", "24615ee884c897d9d2ba09bb4d30da6bb1b15e685065962db5b02e76e4996488", 6_960_000)
EMBEDDING = (_RELEASES + "speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
             "embedding.onnx", "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b", 28_300_000)
DOWNLOAD_MB = 35
COUNTS = (0, 2, 3, 4, 5, 6)              # 0 = work it out

Turn = Tuple[float, float, int]          # (start, end, speaker number from 0)


def available() -> bool:
    """Is the speaker-labelling library installed?"""
    try:
        import sherpa_onnx  # noqa: F401
        return True
    except ImportError:
        return False


def models_dir() -> Path:
    return core.app_data_dir() / "speakers"


def models_ready() -> bool:
    return all((models_dir() / name).is_file() for _, name, _, _ in (SEGMENTATION, EMBEDDING))


def ensure_models(progress: Callable[[int, int], None] | None = None,
                  cancel: threading.Event | None = None) -> Path:
    """Download whichever of the two models is missing. *progress*(bytes done, bytes total)."""
    folder = models_dir()
    folder.mkdir(parents=True, exist_ok=True)
    todo = [m for m in (SEGMENTATION, EMBEDDING) if not (folder / m[1]).is_file()]
    total = sum(m[3] for m in todo)
    done = 0
    for url, name, digest, _size in todo:
        part = folder / (name + ".part")
        try:
            with core._open(url, timeout=60) as r, open(part, "wb") as f:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise core.DownloadCancelled("Cancelled")
                    block = r.read(256 * 1024)
                    if not block:
                        break
                    f.write(block)
                    done += len(block)
                    if progress:
                        progress(min(done, total), total)
            if core.sha256_of(part, cancel) != digest:
                raise OSError("cut off or damaged")
            if url.endswith(".tar.bz2"):                  # the segmentation model comes packed
                with tarfile.open(part, "r:bz2") as tar:
                    member = next(m for m in tar.getmembers() if m.name.endswith("/model.onnx"))
                    with tar.extractfile(member) as src, open(folder / (name + ".tmp"), "wb") as dst:
                        dst.write(src.read())
                os.replace(folder / (name + ".tmp"), folder / name)
                part.unlink()
            else:
                os.replace(part, folder / name)
        except core.DownloadCancelled:
            part.unlink(missing_ok=True)
            raise
        except (OSError, tarfile.TarError, StopIteration) as exc:
            part.unlink(missing_ok=True)
            raise RuntimeError(f"Could not download the speaker models ({DOWNLOAD_MB} MB). Check your "
                               "internet connection and try again.") from exc
    return folder


def diarize(audio, count: int = 0, progress: Callable[[float], None] | None = None,
            cancel: threading.Event | None = None) -> List[Turn]:
    """Find who speaks when in 16 kHz mono *audio*. *count*: how many people, 0 = work it out."""
    import sherpa_onnx
    folder = models_dir()
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(folder / SEGMENTATION[1])),
            num_threads=core.auto_threads()),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(folder / EMBEDDING[1]), num_threads=core.auto_threads()),
        clustering=sherpa_onnx.FastClusteringConfig(num_clusters=count if count > 0 else -1, threshold=0.6),
        min_duration_on=0.3, min_duration_off=0.5)
    if not config.validate():
        raise RuntimeError("The speaker models are damaged. Delete the 'speakers' folder and try again.")
    sd = sherpa_onnx.OfflineSpeakerDiarization(config)

    def report(done, total):
        if progress and total:
            progress(done / total)
        return 1 if cancel is not None and cancel.is_set() else 0      # non-zero stops it

    result = sd.process(audio, callback=report).sort_by_start_time()
    return [(r.start, r.end, r.speaker) for r in result]


def assign(segments, turns: List[Turn]) -> List[int]:
    """The speaker of each segment: whoever talks most during it. Speakers are numbered from 1
    in the order they first speak; 0 means nobody was found speaking then."""
    order: dict[int, int] = {}
    out = []
    for start, end, _ in segments:
        overlap: dict[int, float] = {}
        for t_start, t_end, who in turns:
            if t_end <= start:
                continue
            if t_start >= end:
                break
            overlap[who] = overlap.get(who, 0.0) + min(end, t_end) - max(start, t_start)
        if not overlap:                               # a gap: the nearest voice
            near = min(turns, key=lambda t: min(abs(t[0] - end), abs(t[1] - start)), default=None)
            who = near[2] if near else None
        else:
            who = max(overlap, key=overlap.get)
        if who is None:
            out.append(0)
            continue
        order.setdefault(who, len(order) + 1)
        out.append(order[who])
    return out


SHORTEST = 0.6                   # seconds: a shorter change of voice inside a line is more likely a mistake
_STOP = tuple(".?!…。？！؟")


def _voice(start: float, end: float, turns: List[Turn]) -> int | None:
    """Who talks most between *start* and *end*; None in a silence."""
    best, most = None, 0.0
    for t_start, t_end, who in turns:
        if t_start >= end:
            break
        shared = min(end, t_end) - max(start, t_start)
        if shared > most:
            best, most = who, shared
    return best


def _changes(words, turns: List[Turn]) -> List[int]:
    """Where in a line another person starts talking: the numbers of those words."""
    runs: list = []                                    # [first word, voice]
    for i, w in enumerate(words):
        who = _voice(w[0], w[1], turns)
        if who is not None and (not runs or runs[-1][1] != who):
            runs.append([i, who])
    if len(runs) < 2:
        return []
    runs[0][0] = 0
    solid: list = []
    for n, (first, who) in enumerate(runs):
        last = runs[n + 1][0] if n + 1 < len(runs) else len(words)
        if words[last - 1][1] - words[first][0] >= SHORTEST and (not solid or solid[-1][1] != who):
            solid.append([first, who])
    cuts = []
    for first, _ in solid[1:]:
        # Voices are timed to a few tenths of a second. A sentence ending right there is the better place.
        near = [i for i in (first, first - 1, first + 1, first - 2, first + 2)
                if 0 < i < len(words) and words[i - 1][2].rstrip().endswith(_STOP)]
        cut = near[0] if near else first
        if cut > (cuts[-1] if cuts else 0):
            cuts.append(cut)
    return cuts


def split_by_voice(segments, words, turns: List[Turn]):
    """Split the lines in which more than one person talks, where the voice changes.
    Lines without word timings stay whole. Returns (segments, words)."""
    out, timed = [], []
    for segment, ws in zip(segments, words or [None] * len(segments), strict=True):
        cuts = _changes(ws, turns) if ws and "".join(w[2] for w in ws).strip() == segment[2] else []
        edges = [0, *cuts, len(ws or ())]
        parts = [ws[a:b] for a, b in zip(edges, edges[1:], strict=False)] if cuts else []
        if not parts or not all("".join(w[2] for w in p).strip() for p in parts):
            out.append(segment)
            timed.append(ws)
            continue
        for n, part in enumerate(parts):
            out.append((segment[0] if n == 0 else part[0][0],
                        segment[1] if n == len(parts) - 1 else part[-1][1],
                        "".join(w[2] for w in part).strip()))
            timed.append(part)
    return out, timed


def speaker_name(n: int) -> str:
    return f"Speaker {n}" if n else ""
