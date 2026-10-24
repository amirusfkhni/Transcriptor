"""Command line interface.

    transcriptor-cli recording.mp3 interview.mp4 --model small --lang en
    transcriptor-cli ./podcasts -r --format srt
    transcriptor-cli                      # no arguments: interactive menu
"""

import argparse
import sys
import threading
from pathlib import Path

from . import __version__, core


def _ask(prompt, default=""):
    suffix = f" [{default}]" if default != "" else ""
    try:
        answer = input(f"{prompt}{suffix}: ").strip()
    except EOFError:
        answer = ""
    return answer or default


def _choose(title, choices, default_key):
    """choices: list of (key, description). Returns the chosen key."""
    print(f"\n{title}")
    keys = [k for k, _ in choices]
    default_idx = keys.index(default_key)
    for i, (key, desc) in enumerate(choices, 1):
        print(f"  {i}. {key:<8} - {desc}{'  (default)' if i - 1 == default_idx else ''}")
    raw = _ask("Choose a number", str(default_idx + 1))
    return keys[int(raw) - 1] if raw.isdigit() and 1 <= int(raw) <= len(keys) else default_key


def collect_files(paths, recursive):
    """Expand files and folders into a de-duplicated list of media files."""
    found, seen = [], set()
    for p in paths:
        p = Path(p)
        if p.is_dir():
            batch = (core.find_media_files_recursive(p, skip_transcribed=False)
                     if recursive else core.find_media_files(p))
        elif core.is_media(p):
            batch = [p]
        else:
            print(f"! Skipping {p}: not a supported media file", file=sys.stderr)
            continue
        for f in batch:
            if f.resolve() not in seen:
                seen.add(f.resolve())
                found.append(f)
    return found


class Console:
    """Prints batch events as plain lines (with an in-place percentage)."""

    def __init__(self, quiet=False):
        self.quiet = quiet
        self._last_pct = -1

    def _say(self, text):
        print(f"\r{text}\033[K" if sys.stdout.isatty() else text, flush=True)

    def __call__(self, kind, **d):
        if kind == "loading":
            self._say(f"Loading the '{d['model']}' model (first use downloads it)...")
        elif kind == "nothing":
            self._say("Nothing to do: every file already has a transcript.")
        elif kind == "fatal":
            self._say(f"! {d['message']}")
        elif kind == "file_start":
            self._say(f"[{d['index'] + 1}/{d['total']}] {d['name']}")
            self._last_pct = -1
        elif kind == "info":
            self._say(f"  language {d['language']} ({d['probability']:.0%}), "
                      f"length {core.format_duration(d['duration'])}")
        elif kind == "segment":
            if d["text"] and not self.quiet:
                self._say(f"  [{core.format_timestamp(d['start'])}] {d['text']}")
            pct = int(d["pct"])
            if sys.stdout.isatty() and pct != self._last_pct:
                self._last_pct = pct
                print(f"\r  {pct:3d}%", end="", flush=True)
        elif kind == "file_done":
            self._say(f"  saved {d['path']}")
        elif kind == "file_skipped":
            self._say(f"  skipped {d['media'].name}: {d['reason']}")
        elif kind == "file_error":
            self._say(f"  ! {d['name']}: {d['message']}")
        elif kind == "file_resume":
            self._say(f"  resuming at {core.format_clock(d['at'])} "
                      f"({d['count']} segments already saved)")
        elif kind == "file_note":
            self._say(f"  {d['text']}")
        elif kind == "device":
            where = "the graphics card" if d["device"].startswith("cuda") else "the processor"
            why = f" (GPU not usable: {d['note']})" if d["note"] else ""
            self._say(f"Using {where}{why}")
        elif kind == "file_partial":
            at = f", paused at {core.format_clock(d['resume_at'])}" if d.get("resume_at") else ""
            self._say(f"  kept {d['count']} segment(s) in {d['path']}{at}. Run again to continue.")
        elif kind == "done":
            state = "Stopped" if d["stopped"] else "Finished"
            self._say(f"\n{state}: {d['succeeded']} file(s) transcribed "
                      f"in {core.format_duration(d['elapsed'])}.")


def build_parser():
    p = argparse.ArgumentParser(
        prog="transcriptor-cli",
        description="Transcribe audio and video files offline with Whisper.")
    p.add_argument("paths", nargs="*", help="Files or folders (default: current folder).")
    p.add_argument("-r", "--recursive", action="store_true", help="Scan folders recursively.")
    p.add_argument("-m", "--model", choices=core.MODEL_NAMES, help="Model (default: medium).")
    p.add_argument("-f", "--format", choices=core.FORMAT_KEYS,
                   help="txt (default), time (timestamps) or srt.")
    p.add_argument("-l", "--lang", help="Language code such as en or fa. Omit to auto-detect.")
    p.add_argument("-o", "--out", type=Path, help="Output folder (default: next to each file).")
    p.add_argument("--overwrite", action="store_true", help="Redo files that already have a transcript.")
    p.add_argument("--skip-silence", action="store_true",
                   help="Skip silent parts: faster, but may drop quiet speech.")
    p.add_argument("-q", "--quiet", action="store_true", help="Don't print the live text.")
    p.add_argument("-V", "--version", action="version", version=f"transcriptor {__version__}")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    files = collect_files(args.paths or ["."], args.recursive)
    if not files:
        print("No supported media files found.", file=sys.stderr)
        return 1

    interactive = (not args.paths and not (args.model or args.format or args.lang)
                   and sys.stdin.isatty())
    model, fmt, lang = args.model or "medium", args.format or "txt", args.lang
    if interactive:
        print(f"Found {len(files)} media file(s) in the current folder.")
        model = _choose("Model:", core.MODELS, "medium")
        fmt = _choose("Output format:", [(k, d) for k, _, d in core.FORMATS], "txt")
        lang = _ask("\nLanguage code (e.g. en, fa) or blank to auto-detect") or None

    settings = core.Settings(model=model, format=fmt, language=lang, out_dir=args.out,
                             overwrite=args.overwrite, vad=args.skip_silence)
    stop = threading.Event()
    try:
        core.run_batch(settings, core.JobQueue(files), Console(args.quiet), stop)
    except KeyboardInterrupt:
        stop.set()
        print("\nInterrupted.")
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
