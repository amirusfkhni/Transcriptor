"""Regression tests for: a missing CUDA library crashing every file, and a false
"file changed" message when an old progress file was found."""

import json
import threading
from types import SimpleNamespace

from transcriptor import core

FOUR = [(0.0, 3.0, "A one."), (3.0, 6.0, "B two."), (6.0, 9.0, "C three."), (9.0, 12.0, "D four.")]
ALL = "A one. B two. C three. D four."


def collect(events):
    return lambda kind, **d: events.append((kind, d))


def kinds(events):
    return [k for k, _ in events]


# --------------------------------------------------------------------------- #
# GPU problems must fall back to the CPU, not fail the file
# --------------------------------------------------------------------------- #
def test_gpu_error_detection():
    assert core.looks_like_gpu_error(RuntimeError("Library cublas64_12.dll is not found or cannot be loaded"))
    assert core.looks_like_gpu_error(RuntimeError("CUDA failed with error out of memory"))
    assert not core.looks_like_gpu_error(RuntimeError("Invalid data found when processing input"))


class GpuThatBreaks:
    """Starts on a 'GPU' that raises the exact error from the bug report on first use."""

    def __init__(self, fail_after=0):
        self.device, self.gpu_note, self.on_gpu = "cuda/float16", "", True
        self.fail_after, self.starts = fail_after, []

    def load(self, name, **options):
        pass

    def use_cpu(self):
        self.device, self.on_gpu = "cpu/int8", False

    def transcribe(self, media, language, vad, start=0.0, **options):
        self.starts.append(start)
        segs = [SimpleNamespace(start=s, end=e, text=t) for s, e, t in FOUR if s >= start]
        info = SimpleNamespace(duration=12.0, language="en", language_probability=0.99)
        on_gpu = self.on_gpu

        def gen():
            for i, seg in enumerate(segs):
                if on_gpu and i == self.fail_after:
                    raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
                yield seg
        return gen(), info


def test_missing_cuda_library_falls_back_to_cpu_and_finishes(media_dir):
    media, events, eng = media_dir / "a.mp3", [], GpuThatBreaks(fail_after=0)
    core.run_batch(core.Settings(), core.JobQueue([media]), collect(events), threading.Event(), eng)
    assert "file_error" not in kinds(events)                       # no more "cublas" failure
    assert kinds(events).count("file_done") == 1
    assert core.output_path(media, None, "txt").read_text().strip() == ALL
    note = next(d for k, d in events if k == "device" and d["device"].startswith("cpu"))
    assert "cublas" in note["note"]                                # the user is told why


def test_gpu_failure_midway_resumes_on_cpu_without_repeating_text(media_dir):
    media, events, eng = media_dir / "a.mp3", [], GpuThatBreaks(fail_after=2)
    core.run_batch(core.Settings(), core.JobQueue([media]), collect(events), threading.Event(), eng)
    assert kinds(events).count("file_done") == 1 and "file_error" not in kinds(events)
    assert eng.starts == [0.0, 6.0]                                # CPU continued at the 6 s mark
    assert core.output_path(media, None, "txt").read_text().strip() == ALL


def test_gpu_fallback_applies_to_every_following_file(media_dir):
    files, events, eng = [media_dir / "a.mp3", media_dir / "b.wav"], [], GpuThatBreaks()
    core.run_batch(core.Settings(), core.JobQueue(files), collect(events), threading.Event(), eng)
    assert kinds(events).count("file_done") == 2 and "file_error" not in kinds(events)
    assert not eng.on_gpu


def test_ordinary_errors_are_still_reported(media_dir, fake_engine):
    events = []
    core.run_batch(core.Settings(), core.JobQueue([media_dir / "a.mp3"]), collect(events),
                   threading.Event(), fake_engine(fail_on={"a.mp3"}))
    assert "file_error" in kinds(events)


def test_engine_falls_back_when_gpu_probe_fails(monkeypatch):
    eng = core.Engine()
    created = []

    def fake_create(model_path, device, compute, threads=0):
        created.append(device)
        return SimpleNamespace(device=device)

    def failing_probe(model):
        raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")

    monkeypatch.setattr(eng, "_gpu_present", lambda: True)
    monkeypatch.setattr(eng, "_resolve", lambda *a: "/models/x")
    monkeypatch.setattr(eng, "_create", fake_create)
    monkeypatch.setattr(eng, "_probe", failing_probe)
    eng.load("turbo")
    assert created == ["cuda", "cpu"] and eng.device == "cpu/int8"
    assert "cublas" in eng.gpu_note


def test_engine_keeps_a_working_gpu(monkeypatch):
    eng = core.Engine()
    monkeypatch.setattr(eng, "_gpu_present", lambda: True)
    monkeypatch.setattr(eng, "_resolve", lambda *a: "/models/x")
    monkeypatch.setattr(eng, "_create", lambda *a: SimpleNamespace())
    monkeypatch.setattr(eng, "_probe", lambda m: None)
    eng.load("small")
    assert eng.device == "cuda/float16" and eng.gpu_note == ""


# --------------------------------------------------------------------------- #
# Saved progress must not produce a false "file changed" message
# --------------------------------------------------------------------------- #
def write_sidecar(media, segments, size=None, mtime=1.0):
    head = {"v": 1, "duration": 12.0, "size": media.stat().st_size if size is None else size, "mtime": mtime}
    lines = [json.dumps(head)] + [json.dumps(list(s)) for s in segments]
    core.resume_path(media, None).write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_empty_progress_file_is_discarded_quietly(media_dir, fake_engine):
    media, events = media_dir / "a.mp3", []
    write_sidecar(media, [])                                      # header only: nothing to resume
    assert core.read_resume(media)[0] == "empty"
    core.run_batch(core.Settings(), core.JobQueue([media]), collect(events), threading.Event(),
                   fake_engine(segments=FOUR, duration=12.0))
    assert "file_note" not in kinds(events)                       # no scary / wrong message
    assert core.output_path(media, None, "txt").read_text().strip() == ALL


def test_touched_timestamp_does_not_count_as_a_change(media_dir):
    """OneDrive and friends rewrite modified times without changing the recording."""
    media = media_dir / "a.mp3"
    write_sidecar(media, FOUR[:2], mtime=12345.0)                  # a very different timestamp
    status, resume = core.read_resume(media)
    assert status == "ok" and resume.at == 6.0


def test_different_size_still_counts_as_a_changed_file(media_dir):
    media = media_dir / "a.mp3"
    write_sidecar(media, FOUR[:2], size=media.stat().st_size + 500)
    assert core.read_resume(media)[0] == "stale"


def test_missing_progress_file_is_simply_none(media_dir):
    assert core.read_resume(media_dir / "a.mp3") == ("none", None)


def test_resume_point_past_the_end_restarts_with_a_note(media_dir, fake_engine):
    media, events = media_dir / "a.mp3", []
    write_sidecar(media, [(0.0, 3.0, "old"), (3.0, 500.0, "bogus")])   # recording is only 12 s long
    eng = fake_engine(segments=FOUR, duration=12.0)
    core.run_batch(core.Settings(), core.JobQueue([media]), collect(events), threading.Event(), eng)
    assert "file_note" in kinds(events) and "file_resume" not in kinds(events)
    assert core.output_path(media, None, "txt").read_text().strip() == ALL
