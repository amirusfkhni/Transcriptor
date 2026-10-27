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
                "segmentation.onnx", 6_000_000)
EMBEDDING = (_RELEASES + "speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
             "embedding.onnx", 25_000_000)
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
    return all((models_dir() / name).is_file() for _, name, _ in (SEGMENTATION, EMBEDDING))


def ensure_models(progress: Callable[[int, int], None] | None = None,
                  cancel: threading.Event | None = None) -> Path:
    """Download whichever of the two models is missing. *progress*(bytes done, bytes total)."""
    folder = models_dir()
    folder.mkdir(parents=True, exist_ok=True)
    todo = [m for m in (SEGMENTATION, EMBEDDING) if not (folder / m[1]).is_file()]
    total = sum(m[2] for m in todo)
    done = 0
    for url, name, smallest in todo:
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
                        progress(done, total)
            if part.stat().st_size < smallest:
                raise OSError("cut off")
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


def speaker_name(n: int) -> str:
    return f"Speaker {n}" if n else ""
