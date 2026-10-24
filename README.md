<div align="center">

<img src="assets/icon.png" width="96" alt="Transcriptor logo">

# Transcriptor

**Fast, private, offline speech-to-text for audio and video.**
Drop in recordings, get accurate transcripts and subtitles. Nothing ever leaves your computer.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4.svg)](#download)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](pyproject.toml)
[![CI](https://github.com/amirusfkhni/Transcriptor/actions/workflows/ci.yml/badge.svg)](https://github.com/amirusfkhni/Transcriptor/actions/workflows/ci.yml)

<img src="docs/screenshot-light.png" width="860" alt="Transcriptor in light mode">

</div>

## Features

- **Accurate and fast.** Runs OpenAI's Whisper models through [faster-whisper](https://github.com/SYSTRAN/faster-whisper), which is several times faster than the reference implementation on a normal CPU, with the same accuracy.
- **Completely offline.** After the one-time model download, no audio or text is sent anywhere.
- **A live queue.** Add, remove and **drag to reorder** files *while it is working*. The next file is always taken from the list as it is right now.
- **Stop and resume.** Press Stop whenever you like. Transcriptor remembers the exact file and timestamp, and **Resume** continues from there, even after you close the app or restart the computer.
- **Nothing is lost.** Every segment is written to disk the moment it is produced. Stop, crash or power cut: finished text is kept in a `.partial` file.
- **Many languages**, including right-aligned display for Persian, Arabic and Hebrew. Language is auto-detected or chosen manually.
- **Three output formats:** readable paragraphs (`.txt`), text with timestamps (`.timestamps.txt`) and subtitles (`.srt`).
- **Audio and video:** MP3, WAV, M4A, FLAC, OGG, OPUS, AAC, MP4, MKV, MOV, WEBM, AVI and more. No separate FFmpeg install needed.
- **Looks at home on Windows 11.** Fluent-style design, light / dark / system theme, your accent colour, drag-and-drop from Explorer.
- **Also a command-line tool** for scripting and batch jobs.

<div align="center">
<img src="docs/screenshot-dark.png" width="425" alt="Dark mode"> <img src="docs/screenshot-settings.png" width="425" alt="Settings panel">
</div>

## Download

Get the latest Windows build from the **[Releases page](https://github.com/amirusfkhni/Transcriptor/releases/latest)**:
download the `.zip`, extract it anywhere and run `Transcriptor.exe`.

> **Windows may warn about or block the app, because the executable is not code-signed.**
> - **SmartScreen** shows "Windows protected your PC": choose **More info → Run anyway**.
> - **Smart App Control** (on by default on some new Windows 11 installs) blocks unsigned apps outright, with no
>   "run anyway" option. In that case [run from source](#run-from-source) instead, which uses your signed Python
>   and needs no exemption, or turn Smart App Control off in *Windows Security → App & browser control*.
>
> Everything is open: this repository is the whole source, and the release is built by the public workflow in
> `.github/workflows/release.yml`.

Transcriptor runs on the CPU by default-safe settings and uses an NVIDIA graphics card only if it passes a quick
self-test (it needs the CUDA 12 libraries `cublas` and `cudnn`, and enough video memory for the model). If the GPU
can't be used, it silently switches to the CPU and tells you in the transcript pane.

The first time you pick a model it is downloaded once (from about 75 MB for `tiny` to about 3 GB for `large`)
and cached on your computer.

## Run from source

Requires Python 3.10 or newer.

```bash
git clone https://github.com/amirusfkhni/Transcriptor.git
cd Transcriptor
pip install -e .
transcriptor            # the desktop app
```

Or without installing: `pip install -r requirements.txt` then `python -m transcriptor` (with `src` on `PYTHONPATH`),
or just double-click **Run Transcriptor.bat** on Windows.

## Using the app

1. **Add files**: click **Add files**, press `Ctrl+O`, or drag files and folders onto the window.
2. Open **Settings** (top right) to pick the model, language and output format.
3. Press **Start**. Text appears live; each finished file is saved next to the original (or in the output folder you chose).

### Stop and resume

Press **Stop** at any time. The file that was running shows **Paused at 12:34** in the queue, and the main button
becomes **Resume**. Press it and transcription picks up at that exact timestamp, keeping everything already
transcribed. Nothing is repeated or lost.

- It also works after closing the app: add the same file again and it is recognised as paused.
- The progress is saved next to the transcript as `<name>.resume.jsonl` (plus a readable `<name>.partial.*`).
  Both are deleted automatically when the file finishes.
- Changed your mind? Right-click the file and choose **Restart from the beginning**.
- If the recording itself changed since the pause, Transcriptor notices and starts over.
- You can switch the output format between pausing and resuming; the final file uses the new one.
- Whisper analyses audio in 30-second windows, so after a resume the wording and line breaks just after the
  resume point can differ slightly from an uninterrupted run (everything before it is identical).

| Shortcut | Action |
| --- | --- |
| `Ctrl+O` | Add files |
| `Ctrl+Shift+O` | Add a folder |
| `Ctrl+Shift+S` | Add a folder and all its subfolders |
| `Ctrl+Enter` | Start / Stop |
| `Ctrl+↑` / `Ctrl+↓` | Move the selected files up / down |
| `Delete` | Remove the selected files |
| `Ctrl+,` | Settings |

### Choosing a model

| Model | Speed | Accuracy | Use it for |
| --- | --- | --- | --- |
| `tiny` / `base` | fastest | basic | quick drafts, clear speech |
| `small` | fast | decent | everyday use on a slow computer |
| `medium` | moderate | good | **default**, a good balance |
| `turbo` | moderate | near `large` | best value when you want high accuracy |
| `large` | slowest | best | difficult audio, accents, noise |

**Skip silence** (off by default) makes transcription faster by cutting silent stretches before recognition, but it
can occasionally drop very quiet speech. Leave it off when you must not lose anything.

## Command line

```bash
transcriptor-cli recording.mp3                        # one file
transcriptor-cli ./interviews -r --format srt         # a folder, recursively, as subtitles
transcriptor-cli talk.mp4 --model turbo --lang en -o ./out
transcriptor-cli                                      # no arguments: interactive menu
```

Run `transcriptor-cli --help` for every option.

## Build the Windows app yourself

```bash
pip install -e ".[dev]"
pyinstaller scripts/transcriptor.spec --noconfirm     # output: dist/Transcriptor/Transcriptor.exe
```

Pushing a tag such as `v1.0.0` builds and publishes the `.zip` automatically (see `.github/workflows/release.yml`).

## Project layout

```
src/transcriptor/
  core.py        transcription engine: models, queue, writers (no GUI dependency)
  cli.py         command-line interface
  config.py      saved preferences (%APPDATA%\Transcriptor)
  gui/           PySide6 interface: theme, widgets, queue, transcript view, main window
tests/           pytest suite (uses a fake engine, no model download needed)
scripts/         icon + screenshot generators, PyInstaller spec
```

Run the tests with `pytest`, and the linter with `ruff check src tests`.

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Acknowledgements

Built on [OpenAI Whisper](https://github.com/openai/whisper) models, [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
(CTranslate2) and [Qt for Python (PySide6)](https://doc.qt.io/qtforpython-6/). Transcriptor is an independent project and is not
affiliated with OpenAI.

## License

[MIT](LICENSE) © 2026 amirusfkhni
