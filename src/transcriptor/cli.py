"""Command line interface.

    transcriptor-cli recording.mp3 interview.mp4 --model small --lang en
    transcriptor-cli ./podcasts -r --format srt,vtt,txt
    transcriptor-cli lecture.mp4 --translate --prompt "Fourier, Nyquist"
    transcriptor-cli ./calls --name "{date} {name}"   # name the transcripts
    transcriptor-cli interview.m4a --speakers --people 2 -f docx
    transcriptor-cli lecture.mp4 --summary --translate-to fa -f srt   # summary and Persian subtitles too
    transcriptor-cli --models             # which models are downloaded
    transcriptor-cli --download turbo     # fetch a model ahead of time
    transcriptor-cli                      # no arguments: interactive menu
"""

import argparse
import sys
import threading
from pathlib import Path

from . import __version__, core, graphics, online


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
            self._say(f"Loading the {core.model_label(d['model'])} model...")
        elif kind == "checking":
            self._say(f"Checking the {core.model_label(d['model'])} model...")
        elif kind == "download":
            mb, total = d["done"] / 1048576, d["total"] / 1048576
            if sys.stdout.isatty():
                print(f"\r  downloading the model: {mb:,.0f} of about {total:,.0f} MB", end="", flush=True)
        elif kind == "nothing":
            self._say("Nothing to do: every file already has a transcript.")
        elif kind in ("fatal", "no_model"):
            self._say(f"! {d['message']}")
        elif kind == "file_start":
            self._say(f"[{d['index'] + 1}/{d['total']}] {d['name']}")
            self._last_pct = -1
        elif kind == "info":
            sure = f" ({d['probability']:.0%})" if d.get("probability") is not None else ""
            self._say(f"  language {d['language'] or 'not reported'}{sure}, "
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
        elif kind == "device" and d["device"].startswith("online/"):
            _, service, model = d["device"].split("/", 2)
            self._say(f"Transcribing online with {online.name_of(service)} ({model}); the audio is uploaded.")
        elif kind == "online_progress":
            stage, part = d["stage"], f" part {d['part']} of {d['parts']}" if d.get("parts", 0) > 1 else ""
            text = {"reading": "reading the recording", "uploading": f"uploading{part}",
                    "working": f"{online.name_of(d['service'])} is transcribing{part}",
                    "writing": f"{online.name_of(d['service'])} is transcribing{part}",
                    "waiting": f"trying again in {d.get('seconds', 0)} s"}.get(stage)
            if text and sys.stdout.isatty():
                print(f"\r  {d['pct']:3.0f}%  {text}\033[K", end="", flush=True)
        elif kind == "online_failed":
            self._say(f"! {d['message']}\n  Progress is kept: run again without --online to finish on this computer.")
        elif kind == "device":
            kind, _, chip = d["device"].partition("/")
            where = {"cuda": "the graphics card", "graphics": f"the graphics chip ({chip})"}.get(kind, "the processor")
            why = f" (GPU not usable: {d['note']})" if d["note"] and kind != "graphics" else ""
            self._say(d["note"] if d["note"] in graphics.NOTES else f"Using {where}{why}")
        elif kind == "file_partial":
            at = f", paused at {core.format_clock(d['resume_at'])}" if d.get("resume_at") else ""
            self._say(f"  kept {d['count']} segment(s) in {d['path']}{at}. Run again to continue.")
        elif kind == "done":
            state = "Stopped" if d["stopped"] else "Finished"
            self._say(f"\n{state}: {d['succeeded']} file(s) transcribed "
                      f"in {core.format_duration(d['elapsed'])}.")


def _formats(text):
    """'-f srt,vtt' (or a repeated -f) -> ['srt', 'vtt']"""
    chosen = [f.strip().lower() for f in text.split(",") if f.strip()]
    bad = [f for f in chosen if f not in core.FORMAT_KEYS]
    if bad:
        raise argparse.ArgumentTypeError(f"unknown format {bad[0]!r} (choose from {', '.join(core.FORMAT_KEYS)})")
    return chosen


def build_parser():
    p = argparse.ArgumentParser(
        prog="transcriptor-cli",
        description="Transcribe audio and video files offline with Whisper.")
    p.add_argument("paths", nargs="*", help="Files or folders (default: current folder).")
    p.add_argument("-r", "--recursive", action="store_true", help="Scan folders recursively.")
    p.add_argument("-m", "--model", choices=core.MODEL_NAMES, help="Model (default: turbo; translation uses large).")
    p.add_argument("-f", "--format", type=_formats, action="extend", metavar="FORMATS",
                   help="txt (default), docx (Word), pdf, time (timestamps), srt, vtt or json. "
                        "Several at once: -f txt,docx")
    p.add_argument("-l", "--lang", help="Language code such as en or fa. Omit to auto-detect.")
    p.add_argument("-o", "--out", type=Path, help="Output folder (default: next to each file).")
    p.add_argument("-n", "--name", default="{name}", metavar="PATTERN",
                   help='Transcript file name: {name}, {date}, {time} and {model} are filled in, '
                        'e.g. "{date} {name}" (default: the recording\'s name).')
    p.add_argument("--translate", action="store_true", help="Translate the speech into English.")
    p.add_argument("--online", choices=list(online.SERVICES), metavar="SERVICE",
                   help="Transcribe with your own online account instead of on this computer: openai, gemini "
                        "or groq. The audio is uploaded to that service. The key is read from OPENAI_API_KEY, "
                        "GEMINI_API_KEY or GROQ_API_KEY, or the one saved in the app.")
    p.add_argument("--online-model", default="", metavar="MODEL",
                   help="The online service's model (default: whisper-1, gemini-flash-latest, whisper-large-v3-turbo).")
    p.add_argument("--prompt", default="", help="Names or terms that help recognition.")
    p.add_argument("--quality", choices=list(core.QUALITY), default="balanced",
                   help="Search width: fast, balanced (default) or accurate.")
    p.add_argument("--two-models", action="store_true",
                   help="Let Telegram's model listen too, follow the better one where they differ, and mark those words.")
    p.add_argument("--speakers", action="store_true", help="Label who is talking: Speaker 1, Speaker 2...")
    p.add_argument("--people", type=int, default=0, metavar="N",
                   help="With --speakers: how many people speak (default: work it out).")
    p.add_argument("--known-voices", action="store_true",
                   help="Like --speakers, and suggest the names of people whose voice is remembered in the app. "
                        "A suggested name ends in a question mark.")
    p.add_argument("--general-model", action="store_true",
                   help="With a language that has a better model (Japanese, Persian, Hindi...): use the chosen model anyway.")
    p.add_argument("--denoise", action="store_true",
                   help="Turn down steady background noise (hum, fan, hiss) before transcribing.")
    p.add_argument("--keep-all", action="store_true",
                   help="Keep everything Whisper writes, even lines it may have made up over silence.")
    p.add_argument("--device", choices=core.DEVICES, default="auto",
                   help="auto (default: the NVIDIA graphics card if it works), cpu, cuda or graphics "
                        "(experimental: Intel, AMD or Apple graphics).")
    p.add_argument("--threads", type=int, default=0, help="CPU threads (default: automatic).")
    p.add_argument("--models-dir", type=Path, help="Where models are stored.")
    p.add_argument("--overwrite", action="store_true", help="Redo files that already have a transcript.")
    p.add_argument("--skip-silence", action="store_true",
                   help="Skip silent parts: faster, but may drop quiet speech.")
    p.add_argument("--summary", action="store_true",
                   help='Also write a summary with key points, action items and chapters ("<name> summary.md"), '
                        "made on this computer.")
    p.add_argument("--translate-to", metavar="LANG",
                   help='Also translate each transcript into LANG (e.g. fa, es), saved as "<name> (Language)" '
                        "in the same formats, on this computer.")
    p.add_argument("--summary-model", choices=["standard", "better"], default="better",
                   help="The assistant model for --summary: better (default, 2.5 GB) or standard (1.1 GB).")
    p.add_argument("-q", "--quiet", action="store_true", help="Don't print the live text.")
    p.add_argument("--models", action="store_true", help="List the models and whether they are downloaded.")
    p.add_argument("--download", choices=core.MODEL_NAMES, metavar="MODEL",
                   help="Download a model now, so it is ready to use offline.")
    p.add_argument("-V", "--version", action="version", version=f"transcriptor {__version__}")
    return p


def list_models(models_dir):
    print(f"Models folder: {models_dir or core.default_models_dir()}\n")
    for name, desc in core.MODELS:
        state = "downloaded" if core.model_on_disk(name, models_dir) else f"{core.model_size_mb(name):,} MB"
        print(f"  {core.model_label(name):<8} {state:<12} {desc}")
    return 0


def download(name, models_dir, language=None):
    def show(done, total):
        print(f"\r  {done / 1048576:,.0f} of about {total / 1048576:,.0f} MB", end="", flush=True)
    print(f"Downloading the {core.model_label(name)} model...")
    try:
        path = core.download_model(name, models_dir, progress=show, language=language)
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again to continue the download.")
        return 130
    except RuntimeError as exc:
        print(f"\n! {exc}", file=sys.stderr)
        return 1
    print(f"\nReady: {path}")
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):              # an old console, or a file, may not know every letter
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    if args.models:
        return list_models(args.models_dir)
    if args.download:
        return download(args.download, args.models_dir, args.lang)
    files = collect_files(args.paths or ["."], args.recursive)
    if not files:
        print("No supported media files found.", file=sys.stderr)
        return 1

    interactive = (not args.paths and not (args.model or args.format or args.lang)
                   and sys.stdin.isatty())
    model, formats, lang = args.model or "turbo", list(dict.fromkeys(args.format or ["txt"])), args.lang
    if interactive:
        print(f"Found {len(files)} media file(s) in the current folder.")
        model = _choose("Model:", core.MODELS, "turbo")
        formats = [_choose("Output format:", [(k, d) for k, _, d in core.FORMATS], "txt")]
        lang = _ask("\nLanguage code (e.g. en, fa) or blank to auto-detect") or None

    if not args.general_model and not args.translate:
        model, _ = core.models_for(model, args.two_models, "transcribe", lang, special=True)
    settings = core.Settings(model=model, second=args.two_models, formats=tuple(formats), language=lang, out_dir=args.out,
                             overwrite=args.overwrite, vad=args.skip_silence,
                             task="translate" if args.translate else "transcribe", prompt=args.prompt,
                             quality=args.quality, device=args.device, threads=max(args.threads, 0),
                             models_dir=args.models_dir, name_pattern=args.name, guard=not args.keep_all, denoise=args.denoise,
                             speakers=max(args.people, 0) if args.speakers or args.known_voices else -1,
                             voices=args.known_voices,
                             online=args.online or "", online_model=args.online_model)
    if args.translate_to and args.translate_to not in core.LANGUAGE_NAMES:
        print(f"! Unknown language code {args.translate_to!r}", file=sys.stderr)
        return 2
    if args.summary or args.translate_to:
        settings.keep_review = True
    stop = threading.Event()
    console, finished, failed = Console(args.quiet), [], []

    def emit(kind, **d):
        if kind == "file_done":
            finished.append((d["media"], d.get("paths") or [d["path"]]))
        elif kind in ("file_error", "fatal", "online_failed"):
            failed.append(kind)
        console(kind, **d)
    try:
        core.run_batch(settings, core.JobQueue(files), emit, stop)
        for media, paths in finished:
            assist(media, paths, args, formats)
    except KeyboardInterrupt:
        stop.set()
        print("\nInterrupted.")
        return 130
    return 1 if failed else 0


def assist(media, paths, args, formats):
    """--summary and --translate-to, for one finished file."""
    from . import assistant
    found = core.load_review(media, paths) or core.load_transcript(paths)
    if not found or not found.segments:
        return
    language = found.meta.get("language")

    def show(text, frac):
        if sys.stdout.isatty():
            print(f"\r  {text}\033[K", end="", flush=True)
    try:
        if args.summary:
            writer = assistant.LocalWriter(args.summary_model, show)
            text = assistant.summarise(writer, found.segments, found.speakers or None, None, language, show,
                                       names=core.speaker_names(found.meta))
            out = Path(paths[0]).with_name(f"{core.output_stem(media, args.name)} summary.md")
            out.write_text(text + "\n", encoding="utf-8")
            print(f"\r  saved {out}\033[K" if sys.stdout.isatty() else f"  saved {out}")
        target = args.translate_to
        if target and language and target != language:
            sentences = assistant.join_sentences(found.segments, assistant.sentences(found.segments))
            lines = assistant.translate([t for _, _, t in sentences], language, target, None, show)
            name = core.LANGUAGE_NAMES[target].split(" (")[0]
            stem = f"{core.output_stem(media, args.name)} ({name})"
            outs = [core.output_path(media, args.out, f, stem) for f in formats]
            for o in outs:
                o.touch()
            translated = [(s, e, lines[i]) for i, (s, e, _) in enumerate(sentences)]
            for o in core.save_transcript(outs, translated, meta={"file": media.name, "language": target}):
                print(f"\r  saved {o}\033[K" if sys.stdout.isatty() else f"  saved {o}")
    except assistant.AssistantError as exc:
        print(f"\n  ! {exc}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
