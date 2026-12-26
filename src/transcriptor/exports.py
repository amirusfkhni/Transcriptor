"""More ways to export a finished transcript, and reading transcripts made elsewhere.

Markdown, LRC (lyrics), ASS (styled subtitles), TSV (a spreadsheet), oTranscribe (.otr), ELAN
(.eaf, for linguists) and a self-contained web page that plays the recording. Each export takes
the transcript as it is shown, with the speakers' names.
"""

import base64
import contextlib
import csv
import html
import io
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List

from . import core, editing

# key -> (suffix, name, what it is for)
EXPORTS = [
    ("txt", ".txt", "Plain text", "Readable paragraphs"),
    ("docx", ".docx", "Word document", "To edit and share"),
    ("pdf", ".pdf", "PDF document", "To print or send"),
    ("md", ".md", "Markdown", "Notes apps such as Obsidian or Notion"),
    ("html", ".html", "Web page", "Opens in any browser; click a line to hear it"),
    ("srt", ".srt", "SRT subtitles", "For video players and editors"),
    ("vtt", ".vtt", "WebVTT subtitles", "For web video"),
    ("ass", ".ass", "ASS subtitles", "Styled subtitles, for Aegisub and video editors"),
    ("lrc", ".lrc", "LRC lyrics", "Lines that light up in music players"),
    ("time", ".timestamps.txt", "Text with timestamps", "Every line with its start and end"),
    ("tsv", ".tsv", "Spreadsheet (TSV)", "Opens in Excel or Google Sheets"),
    ("json", ".json", "JSON", "Every line and word, for programs"),
    ("qda", ".qda.txt", "MAXQDA, ATLAS.ti, f4", "To code an interview: each paragraph with its speaker and time"),
    ("otr", ".otr", "oTranscribe", "To keep correcting in oTranscribe"),
    ("eaf", ".eaf", "ELAN", "For linguistic annotation"),
]
SUFFIX = {k: s for k, s, _n, _d in EXPORTS}
NEEDS_TIMES = {"srt", "vtt", "ass", "lrc", "time", "tsv", "json", "qda", "otr", "eaf", "html"}
PAUSES = {"txt", "docx", "pdf", "md", "html", "qda"}          # can have the pauses written in (never subtitles)


def _labelled(segments, speakers, names):
    """(start, end, speaker name or "", text) per line."""
    return [(s, e, core.speaker_label(speakers[i], names) if speakers and i < len(speakers) else "", t)
            for i, (s, e, t) in enumerate(segments)]


def render(fmt: str, segments, words=None, speakers=None, meta: dict | None = None, media: Path | None = None,
           include_audio: bool = False, pauses: float = 0) -> str | bytes:
    """The transcript in *fmt* (one of EXPORTS). Word and PDF come back as bytes. *pauses*: write in the
    pauses of at least that many seconds, where the format is for reading (0: don't)."""
    if pauses and fmt in PAUSES:
        segments = editing.mark_pauses(segments, words, pauses)
    meta = dict(meta or {})
    names = core.speaker_names(meta)
    speakers = speakers if speakers and any(speakers) else None
    if fmt in core.FORMAT_KEYS:
        if fmt in core.DOCUMENT_FORMATS:
            from . import documents
            timed = bool(segments) and all(s >= 0 for s, _, _ in segments)
            paras = (core.paragraphs(segments, speakers=speakers, names=names).split("\n\n") if timed
                     else [t for _, _, t in segments])
            return (documents.docx_bytes if fmt == "docx" else documents.pdf_bytes)(paras, meta)
        return core.render(segments, fmt, meta, words, speakers)
    rows = _labelled(segments, speakers, names)
    title = Path(meta.get("file") or "Transcript").stem
    if fmt == "md":
        return markdown(rows, title, meta)
    if fmt == "lrc":
        return "".join(f"[{_lrc(s)}]{(w + ': ') if w else ''}{t}\n" for s, _e, w, t in rows) + \
            (f"[{_lrc(rows[-1][1])}]\n" if rows else "")
    if fmt == "ass":
        return ass(segments, words, speakers, names, title)
    if fmt == "tsv":
        clean = lambda x: str(x).replace("\t", " ").replace("\n", " ")  # noqa: E731
        lines = ["start\tend\tspeaker\ttext"] + [f"{s:.2f}\t{e:.2f}\t{clean(w)}\t{clean(t)}" for s, e, w, t in rows]
        return "\n".join(lines) + "\n"
    if fmt == "qda":
        return qda(rows)
    if fmt == "otr":
        body = "".join(f'<p><span class="timestamp" data-timestamp="{s:.1f}">{core.format_clock(s)}</span> '
                       f'{html.escape((w + ": ") if w else "")}{html.escape(t)}</p>' for s, _e, w, t in rows)
        return json.dumps({"text": body, "media": media.name if media else meta.get("file", ""),
                           "media-time": 0.0}, ensure_ascii=False)
    if fmt == "eaf":
        return eaf(rows, media, meta)
    if fmt == "html":
        return page(rows, title, meta, media if include_audio else None)
    raise ValueError(f"Unknown format {fmt!r}")


def qda(rows) -> str:
    """The f4 layout, which programs for qualitative analysis read with its times: one paragraph per
    turn, the speaker first and the time it ends last, as in "Ana: Good morning. #00:00:04-2#"."""
    turns = []
    for s, e, who, t in rows:
        if turns and turns[-1][0] == who and s - turns[-1][1] < 2 and e - turns[-1][3] < 60:
            turns[-1][1] = e
            turns[-1][2].append(t)
        else:
            turns.append([who, e, [t], s])
    out = []
    for who, end, texts, _start in turns:
        tenths = int(round(max(end, 0) * 10))
        stamp = f"#{tenths // 36000:02d}:{tenths // 600 % 60:02d}:{tenths // 10 % 60:02d}-{tenths % 10}#"
        out.append(f"{who + ': ' if who else ''}{' '.join(texts)} {stamp}")
    return "\n\n".join(out) + "\n"


def _lrc(seconds: float) -> str:
    return core.format_timestamp(seconds)


def markdown(rows, title, meta) -> str:
    out = [f"# {title}", ""]
    bits = [core.LANGUAGE_NAMES.get(meta.get("language", ""), "").split(" (")[0],
            core.format_duration(meta["duration"]) if meta.get("duration") else ""]
    if any(bits):
        out += ["*" + "  ·  ".join(b for b in bits if b) + "*", ""]
    moments = [(m["at"], ": ".join(filter(None, (m.get("label"), m["note"]))) or "Marked") for m in editing.marks_of(meta)]
    prev = None
    for s, _e, who, t in rows:
        stamp = f"**[{core.format_clock(s)}]** " if s >= 0 else ""
        lead = f"**{who}:** " if who and who != prev else ""
        out.append(f"{stamp}{lead}{t}")
        out.append("")
        for at, note in moments:
            if s <= at < (s + 0.001 if _e < 0 else _e):
                out += [f"> 🚩 {core.format_clock(at)} {note}", ""]
        prev = who or prev
    return "\n".join(out).rstrip() + "\n"


def _ass_time(seconds: float) -> str:
    cs = int(round(max(seconds, 0) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ass(segments, words, speakers, names, title) -> str:
    head = ("[Script Info]\nTitle: " + title + "\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n"
            "WrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Arial,64,&H00FFFFFF,&H000000FF,&H00000000,&H7F000000,0,0,0,0,100,100,0,0,1,3,1,"
            "2,80,80,60,1\n\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    cues = []
    if speakers:
        for who, segs, ws in core._speaker_turns(segments, words, speakers):
            for s, e, t in core.subtitle_cues(segs, ws if any(ws) else None):
                cues.append((s, e, core.speaker_label(who, names), t))
    else:
        cues = [(s, e, "", t) for s, e, t in core.subtitle_cues(segments, words)]
    lines = [f"Dialogue: 0,{_ass_time(s)},{_ass_time(e)},Default,{who},0,0,0,,"
             + t.replace("\n", "\\N").replace("{", "(").replace("}", ")") for s, e, who, t in cues]
    return head + "\n".join(lines) + "\n"


def eaf(rows, media, meta) -> str:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    slots, anns, tiers = [], {}, {}
    for i, (s, e, who, t) in enumerate(rows):
        a, b = f"ts{2 * i + 1}", f"ts{2 * i + 2}"
        slots.append(f'<TIME_SLOT TIME_SLOT_ID="{a}" TIME_VALUE="{int(max(s, 0) * 1000)}"/>')
        slots.append(f'<TIME_SLOT TIME_SLOT_ID="{b}" TIME_VALUE="{int(max(e, s, 0) * 1000)}"/>')
        tier = who or "Transcript"
        tiers.setdefault(tier, []).append(
            f'<ANNOTATION><ALIGNABLE_ANNOTATION ANNOTATION_ID="a{i + 1}" TIME_SLOT_REF1="{a}" '
            f'TIME_SLOT_REF2="{b}"><ANNOTATION_VALUE>{html.escape(core.printable(t))}</ANNOTATION_VALUE>'
            f'</ALIGNABLE_ANNOTATION></ANNOTATION>')
    del anns
    url = media.resolve().as_uri() if media else ""
    lang = meta.get("language") or "und"
    tier_xml = "".join(f'<TIER LINGUISTIC_TYPE_REF="default-lt" TIER_ID="{html.escape(name)}">{"".join(items)}</TIER>'
                       for name, items in tiers.items())
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<ANNOTATION_DOCUMENT AUTHOR="Transcriptor" DATE="{stamp}" FORMAT="3.0" VERSION="3.0" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xsi:noNamespaceSchemaLocation="http://www.mpi.nl/tools/elan/EAFv3.0.xsd">'
            f'<HEADER MEDIA_FILE="" TIME_UNITS="milliseconds">'
            + (f'<MEDIA_DESCRIPTOR MEDIA_URL="{html.escape(url)}"/>' if url else "") +
            f'</HEADER><TIME_ORDER>{"".join(slots)}</TIME_ORDER>{tier_xml}'
            f'<LINGUISTIC_TYPE GRAPHIC_REFERENCES="false" LINGUISTIC_TYPE_ID="default-lt" TIME_ALIGNABLE="true"/>'
            f'<LANGUAGE LANG_ID="{html.escape(lang)}"/></ANNOTATION_DOCUMENT>\n')


_PAGE = """<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ --bg:#fafafa; --card:#fff; --text:#1a1a1a; --muted:#6b6b6b; --accent:#0067c0; --soft:#e6f0fa; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#1c1c1c; --card:#262626; --text:#f2f2f2; --muted:#a0a0a0;
  --accent:#60aef0; --soft:#24384c; }} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--text); font:17px/1.6 "Segoe UI",-apple-system,system-ui,sans-serif; }}
main {{ max-width:780px; margin:0 auto; padding:28px 16px 120px; }}
h1 {{ font-size:1.5em; margin:0 0 2px; }} .sub {{ color:var(--muted); margin-bottom:24px; }}
p {{ margin:0; padding:8px 12px; border-radius:8px; display:flex; gap:14px; }}
p.on {{ background:var(--soft); }}
.t {{ color:var(--accent); font-size:.85em; min-width:58px; text-align:right; padding-top:2px; cursor:pointer;
  font-variant-numeric:tabular-nums; flex:none; }}
.w {{ color:var(--muted); font-weight:600; }}
p[dir=rtl] .t {{ text-align:left; }}
audio {{ position:fixed; left:0; right:0; bottom:0; width:100%; background:var(--card);
  border-top:1px solid rgba(128,128,128,.25); padding:10px 16px; }}
footer {{ color:var(--muted); font-size:.8em; margin-top:30px; }}
</style></head><body><main>
<h1>{title}</h1><div class="sub">{sub}</div>
{lines}
<footer>Made with Transcriptor</footer></main>
{audio}
<script>
const a=document.querySelector("audio"), ps=[...document.querySelectorAll("p[data-s]")];
document.querySelectorAll(".t").forEach(t=>t.onclick=()=>{{ if(a){{ a.currentTime=+t.parentNode.dataset.s; a.play(); }} }});
if(a) a.ontimeupdate=()=>{{ let on=null; for(const p of ps) if(+p.dataset.s<=a.currentTime+0.05) on=p;
  ps.forEach(p=>p.classList.toggle("on",p===on)); }};
</script></body></html>
"""


def page(rows, title, meta, media: Path | None) -> str:
    from . import documents
    lang = meta.get("language") or ""
    rtl = documents.is_rtl(" ".join(t for *_x, t in rows[:50]), lang or None)
    bits = [core.LANGUAGE_NAMES.get(lang, "").split(" (")[0],
            core.format_duration(meta["duration"]) if meta.get("duration") else "",
            time.strftime("%d %B %Y").lstrip("0")]
    lines, prev = [], None
    for s, _e, who, t in rows:
        lead = f'<span class="w">{html.escape(who)}:</span> ' if who and who != prev else ""
        stamp = f'<span class="t">{core.format_clock(s)}</span>' if s >= 0 else ""
        lines.append(f'<p data-s="{max(s, 0):.2f}"{" dir=rtl" if rtl else ""}>{stamp}<span>{lead}'
                     f"{html.escape(t)}</span></p>")
        prev = who or prev
    audio = ""
    if media is not None:
        data = base64.b64encode(_compact_audio(media)).decode("ascii")
        audio = f'<audio controls preload="metadata" src="data:audio/mp4;base64,{data}"></audio>'
    return _PAGE.format(lang=html.escape(lang or "en"), title=html.escape(title),
                        sub=html.escape("  ·  ".join(b for b in bits if b)), lines="\n".join(lines), audio=audio)


def _compact_audio(media: Path) -> bytes:
    """The recording as a small mono AAC file, to travel inside a web page."""
    import tempfile

    import av
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "audio.m4a"
        with av.open(str(media)) as src, av.open(str(out), "w", format="ipod") as dst:
            stream = src.streams.audio[0]
            enc = dst.add_stream("aac", rate=22050, layout="mono")
            enc.bit_rate = 48000
            resampler = av.AudioResampler(format="fltp", layout="mono", rate=22050)
            for frame in src.decode(stream):
                frame.pts = None
                for f in resampler.resample(frame):
                    for packet in enc.encode(f):
                        dst.mux(packet)
            for f in resampler.resample(None):
                for packet in enc.encode(f):
                    dst.mux(packet)
            for packet in enc.encode(None):
                dst.mux(packet)
        return out.read_bytes()


def write(fmt: str, path: Path, segments, words=None, speakers=None, meta=None, media=None,
          include_audio: bool = False, pauses: float = 0) -> Path:
    return put(path, render(fmt, segments, words, speakers, meta, media, include_audio, pauses))


def put(path: Path, data: str | bytes) -> Path:
    tmp = path.with_name(path.name + ".tmp")
    if isinstance(data, bytes):
        tmp.write_bytes(data)
    else:
        tmp.write_text(data, encoding="utf-8")
    tmp.replace(path)
    return path


# --------------------------------------------------------------------------- #
# Quotes: the marked and highlighted passages, grouped by label
# --------------------------------------------------------------------------- #
QUOTE_FORMATS = {".docx": "Word document", ".csv": "Spreadsheet", ".md": "Markdown"}


@dataclass
class Quote:
    text: str
    who: str
    at: float
    label: str = ""
    note: str = ""
    recording: str = ""


def quotes_of(segments, speakers, meta, recording: str = "") -> List[Quote]:
    """What was said at each mark of a transcript."""
    marks = editing.marks_of(meta)
    if not marks or not segments:
        return []
    rows, starts, out = _labelled(segments, speakers, core.speaker_names(meta)), [s for s, _e, _t in segments], []
    for m in marks:
        lines = [rows[i] for i in editing.marked_lines(m, starts)]
        people = list(dict.fromkeys(who for _s, _e, who, _t in lines if who))
        turns = []
        for _s, _e, who, text in lines:
            if turns and turns[-1][0] == who:
                turns[-1][1] += " " + text
            else:
                turns.append([who, text])
        text = " ".join(f"{who}: {t}" if who and len(people) > 1 else t for who, t in turns)
        out.append(Quote(text, ", ".join(people), m["at"], m.get("label", ""), m["note"], recording))
    return out


def quotes_from(entries) -> List[Quote]:
    """The quotes of several recordings in the Library, in the order they were made."""
    out, seen = [], set()
    for e in sorted(entries, key=lambda e: e.finished):
        media = core._norm_path(e.media)
        if media in seen:
            continue
        seen.add(media)
        for path in (core.review_path(e.media_path), *(p for p in e.output_paths if p.suffix == ".json")):
            with contextlib.suppress(OSError):                # reading the times of every word is slow: look first
                if re.search(rb'"moments":\s*\[\s*\{', path.read_bytes()):
                    found = core.load_review(e.media_path, e.output_paths) or core.load_transcript(e.output_paths)
                    out += quotes_of(found.segments, found.speakers, found.meta, e.media_path.stem) if found else []
                    break
    return out


def by_label(quotes) -> list:
    """[(label, its quotes)], in alphabetical order, the quotes without a label last."""
    groups: dict = {}
    for q in quotes:
        groups.setdefault(q.label, []).append(q)
    return sorted(groups.items(), key=lambda g: (not g[0], g[0].casefold()))


def _source(q: Quote, several: bool) -> str:
    return "  ·  ".join(x for x in (q.who, q.recording if several else "", core.format_clock(q.at)) if x)


def sheet(rows) -> bytes:
    """A CSV file that Excel opens as it should: in UTF-8, and with no text taken for a formula."""
    out = io.StringIO()
    csv.writer(out).writerows([["'" + c if c[:1] in ("=", "+", "-", "@") else c for c in map(str, row)] for row in rows])
    return out.getvalue().encode("utf-8-sig")


def write_quotes(path: Path, quotes: List[Quote], title: str, language: str = "") -> Path:
    """Save *quotes* as Word, CSV or Markdown, by the file's ending."""
    several = len({q.recording for q in quotes}) > 1
    groups = [(label or "No label", found) for label, found in by_label(quotes)]
    kind = path.suffix.lower()
    if kind == ".csv":
        return put(path, sheet([["Label", "Quote", "Speaker", "Time", "Note", "Recording"]] + [
            [q.label, q.text, q.who, core.format_clock(q.at), q.note, q.recording] for _l, found in groups for q in found]))
    if kind == ".md":
        lines = [f"# {title}", ""]
        for label, found in groups:
            lines += [f"## {label} ({len(found)})", ""]
            for q in found:
                lines += [f"> {q.text}", ">", f"> {_source(q, several)}", ""] + ([q.note, ""] if q.note else [])
        return put(path, "\n".join(lines).rstrip() + "\n")
    from . import documents
    paras = []
    for label, found in groups:
        paras.append(("Heading1", f"{label} ({len(found)})"))
        for q in found:
            paras += [("Quote", f"“{q.text}”"), ("Source", _source(q, several))]
            if q.note:
                paras.append(("QuoteNote", q.note))
    return put(path, documents.docx_bytes(paras, {"file": title + ".x", "language": language}))


# --------------------------------------------------------------------------- #
# Reading transcripts made elsewhere (to convert them)
# --------------------------------------------------------------------------- #
OPENABLE = "*.srt *.vtt *.json *.txt *.docx *.ass *.ssa *.lrc *.tsv *.otr"


def read(path: Path) -> core.Transcript | None:
    """A transcript or subtitle file from anywhere, as a Transcript (None if it can't be read)."""
    path = Path(path)
    suffix = path.suffix.lower()
    try:
        if suffix in (".ass", ".ssa"):
            cues = []
            for m in re.finditer(r"^Dialogue:\s*[^,]*,([^,]+),([^,]+),[^,]*,[^,]*,[^,]*,[^,]*,[^,]*,[^,]*,(.*)$",
                                 path.read_text(encoding="utf-8-sig"), re.M):
                text = re.sub(r"\{[^}]*\}", "", m.group(3)).replace("\\N", " ").replace("\\n", " ").strip()
                if text:
                    cues.append((core._parse_clock(m.group(1)), core._parse_clock(m.group(2)), text))
            return core.Transcript(cues) if cues else None
        if suffix == ".lrc":
            stamps = [(core._parse_clock(m.group(1)), m.group(2).strip())
                      for m in re.finditer(r"^\[(\d+:\d+(?:\.\d+)?)\](.*)$", path.read_text(encoding="utf-8-sig"), re.M)]
            cues = [(s, stamps[i + 1][0] if i + 1 < len(stamps) else s + 4, t) for i, (s, t) in enumerate(stamps) if t]
            return core.Transcript(cues) if cues else None
        if suffix == ".tsv":
            cues = []
            for line in path.read_text(encoding="utf-8-sig").splitlines()[1:]:
                parts = line.split("\t")
                if len(parts) >= 3:
                    cues.append((float(parts[0]), float(parts[1]), parts[-1].strip()))
            return core.Transcript(cues) if cues else None
        if suffix == ".otr":
            body = json.loads(path.read_text(encoding="utf-8-sig")).get("text", "")
            parts = re.split(r'<span class="timestamp" data-timestamp="([\d.]+)">[^<]*</span>', body)
            cues = []
            for i in range(1, len(parts) - 1, 2):
                text = html.unescape(re.sub(r"<[^>]+>", " ", parts[i + 1])).strip()
                if text:
                    cues.append([float(parts[i]), -1.0, " ".join(text.split())])
            for i, c in enumerate(cues):
                c[1] = cues[i + 1][0] if i + 1 < len(cues) else c[0] + 4
            return core.Transcript([tuple(c) for c in cues]) if cues else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    found = core.load_transcript([path])
    if found and suffix == ".vtt":                          # speaker tags such as <v Ana>
        found.segments = [(s, e, re.sub(r"<[^>]+>", "", t).strip()) for s, e, t in found.segments]
    return found


def segments_of(found: core.Transcript) -> List[core.Segment]:
    return found.segments
