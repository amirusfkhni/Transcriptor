<div align="center">

<img src="assets/icon.png" width="96" alt="Transcriptor logo">

# Transcriptor

**Turn recordings into text, on your own computer.**
Interviews, lectures, meetings, podcasts, videos: drop them in and get accurate transcripts and subtitles.
Nothing is uploaded, unless you choose to use your own online account.

[![Download](https://img.shields.io/github/v/release/amirusfkhni/Transcriptor?label=download&color=0067C0)](https://github.com/amirusfkhni/Transcriptor/releases/latest)
[![Platform: Windows and macOS](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011%20%7C%20macOS%2014%2B-0078D4.svg)](#download)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

<img src="docs/screenshot-review.png" width="860" alt="Checking an interview by ear in Transcriptor: the Library on the left, the transcript with speakers and the player on the right">

</div>

## What it does

- **Accurate transcripts in about 100 languages**, using OpenAI's Whisper speech models. It detects the language by
  itself, or translates any language into English.
- **Private.** Everything runs on your computer. It only goes online to download a model, once.
- **Or online, with your own account.** On a slow computer, let OpenAI, Google Gemini or Groq transcribe instead,
  with your own API key. It's off until you choose it, asks before the first upload, and you can keep any recording
  on your computer. If the service stops working mid-file, it finishes on your computer from where it stopped.
- **Record lectures, meetings and calls.** Press **Record** and watch the text appear as people speak. In an online
  call it records your microphone and the computer's sound, and tells *You* from *Others*. Everything stays on your
  computer, and a recording survives even if the app or the computer crashes.
- **Text, Word, PDF and subtitles.** Readable paragraphs, a Word or PDF document, SRT or WebVTT subtitles that are
  easy to read, timestamps or JSON. Pick as many as you like.
- **Who said what.** Optional speaker labels mark each person as Speaker 1, Speaker 2…
- **Check and correct by ear.** Click any word of a finished transcript to hear the recording from that moment,
  follow the highlighted words as it plays, fix what you hear, and save the correction into every file at once.
  Words the model wasn't sure of are underlined, so you know where to listen.
- **Editing tools.** Name the speakers, find and replace, remove filler words such as "um" and "uh", split and
  join lines or adjust their times, mark moments with a note, save any line as an audio clip, and check that the
  subtitles are easy to read. Everything can be undone.
- **Summaries, answers and translations.** A summary of any recording with its key points, decisions, action items
  and clickable chapters; ask questions about it ("what was decided about the budget?"); or translate the
  transcript into another language a whole sentence at a time, so it reads naturally, ready to save as subtitles.
  All of it runs on your computer, or, if you prefer, with your own Claude, ChatGPT, Gemini or Ollama account.
- **Every format, and a video with subtitles.** Export to Word, PDF, Markdown, subtitles (SRT, WebVTT, ASS, LRC),
  a spreadsheet, a web page that plays the recording, or a copy of a video with the subtitles burned in. Convert
  subtitle files made elsewhere, too.
- **A Library that remembers what was said.** Search every transcript for a word, and tag them to find them later.
- **Video links.** Paste a YouTube link (or one from most other video sites) and only the audio is fetched, or use
  the video's own subtitles when it has them.
- **Set it and forget it.** Queue as many files as you like, reorder them while it works, stop and resume where you
  left off, or let it watch a folder and transcribe new recordings as they arrive.
- **Clean results.** Lines Whisper sometimes makes up over silence ("Thanks for watching") are left out, and
  background noise can be turned down first.

<div align="center">
<img src="docs/screenshot-summary.png" width="425" alt="A summary with key points, decisions and clickable chapters"> <img src="docs/screenshot-translation.png" width="425" alt="A Spanish interview translated into English, side by side">
<img src="docs/screenshot-export.png" width="280" alt="The Export window with every format"> <img src="docs/screenshot-dark.png" width="425" alt="The queue while transcribing, in the dark theme">
</div>

## Download

### **[⬇ Download Transcriptor for Windows or Mac](https://github.com/amirusfkhni/Transcriptor/releases/latest)**

Under *Assets* on that page, pick one:

**Windows 10 and 11**

- **`Transcriptor-…-setup.exe`** (recommended): installs in seconds, no administrator rights needed.
- **`Transcriptor-…-portable.zip`**: no installation. Unzip anywhere and run `Transcriptor.exe`.

**macOS 14 Sonoma or later**

- **`Transcriptor-…-mac-apple-silicon.dmg`**: for Macs with an M1 chip or newer.
- **`Transcriptor-…-mac-intel.dmg`**: for Macs with an Intel processor.

  Not sure which? Apple menu → *About This Mac*: it shows *Chip* on Apple Silicon and *Processor* on Intel. Open the
  disk image and drag Transcriptor onto *Applications*.

To update, run the new installer, or drag the new Mac app over the old one: your settings, Library and downloaded
models are kept.

> **Windows may warn you** because the app isn't code-signed yet. If you see "Windows protected your PC", click
> **More info → Run anyway**. The full source is here and every release is built in the open by GitHub Actions.
>
> **On a Mac**, the first time you open it, macOS says it can't check Transcriptor for malicious software, because
> it isn't signed by Apple yet. Click **Done**, open **System Settings → Privacy & Security**, scroll down and click
> **Open Anyway**. You only do this once.

## Getting started

1. **Add recordings:** click **Add files**, drag files or folders onto the window, or paste a video link with `Ctrl+L`
   (`⌘L` on a Mac).
2. **Press Start.** The first time, the speech model is downloaded (1.6 GB for the recommended *Balanced* quality).
3. **Read along** as the text appears. Finished transcripts are saved next to each recording, or in the folder you
   choose with the button next to Start.
4. **Open a transcript from the Library** to check it: click any word to hear it, and double-click a line to correct it.

Everything else is in **Settings** (the button at the top right): quality, language, output formats, file names,
speaker labels, a watched folder, and the look of the app.

## Help

- **[User guide](docs/guide.md)**: every setting explained, plus keyboard shortcuts, models, graphics cards,
  where files are kept and troubleshooting.
- **[Command line](docs/command-line.md)**: transcribe from scripts and batch jobs.
- **[Run from source and build](docs/development.md)**: for developers.
- Something not working? When an error appears, press **Report this problem**: the error is already filled in.
  You can also use *Settings → Report a problem* at any time.

## Thanks

Built on [OpenAI Whisper](https://github.com/openai/whisper), [faster-whisper](https://github.com/SYSTRAN/faster-whisper),
[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), [llama.cpp](https://github.com/ggml-org/llama.cpp) with
[Qwen3](https://huggingface.co/Qwen), Meta's [NLLB-200](https://ai.meta.com/research/no-language-left-behind/)
translation model (CC BY-NC 4.0, downloaded only if you translate), [yt-dlp](https://github.com/yt-dlp/yt-dlp) and
[Qt for Python](https://doc.qt.io/qtforpython-6/). Transcriptor is an independent project, not affiliated with OpenAI.

[MIT License](LICENSE) © 2026 amirusfkhni
