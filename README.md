<div align="center">

<img src="assets/icon.png" width="96" alt="Transcriptor logo">

# Transcriptor

**Fast, private, offline speech-to-text for audio and video.**
Drop in recordings, get accurate transcripts and subtitles. Nothing ever leaves your computer.

[![Download](https://img.shields.io/github/v/release/amirusfkhni/Transcriptor?label=download&color=0067C0)](https://github.com/amirusfkhni/Transcriptor/releases/latest)
[![CI](https://github.com/amirusfkhni/Transcriptor/actions/workflows/ci.yml/badge.svg)](https://github.com/amirusfkhni/Transcriptor/actions/workflows/ci.yml)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D4.svg)](#download)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

<img src="docs/screenshot-light.png" width="860" alt="Transcriptor in light mode">

</div>

## Features

- **Accurate and fast.** Runs OpenAI's Whisper models through [faster-whisper](https://github.com/SYSTRAN/faster-whisper), several times faster than the reference implementation on an ordinary CPU, with the same accuracy. Uses an NVIDIA graphics card automatically when one is available.
- **Private by design.** Your recordings and transcripts never leave your computer. The only time Transcriptor goes online is to download a speech model, once.
- **A live queue.** Add, remove and **drag to reorder** files *while it is working*. The next file is always taken from the list as it is right now.
- **Stop and resume.** Press Stop whenever you like. **Resume** continues from the exact second it stopped, even after you close the app or restart the computer.
- **Nothing is lost.** Every sentence is written to disk the moment it is recognised. Stop, crash or power cut: the finished text is kept.
- **Five output formats, as many as you like at once:** readable paragraphs (`.txt`), text with timestamps, SRT and WebVTT subtitles, and JSON.
- **Your names, your folders.** Name transcripts with a pattern like `{date} {name}` or rename any single file, and save them next to the recordings or in a folder of your choice.
- **A history of everything you transcribed**, newest first and searchable, with one click to open a transcript or show it, or the original recording, in File Explorer.
- **Translate into English** from any language, and teach it **names and jargon** so they come out spelled right.
- **Around 100 languages**, auto-detected, with right-to-left display for Persian, Arabic and Hebrew.
- **Audio and video:** MP3, WAV, M4A, FLAC, OGG, OPUS, AAC, MP4, MKV, MOV, WEBM, AVI and more. No FFmpeg install needed.
- **Feels at home on Windows 11.** Fluent design, light / dark / system theme, your accent colour, drag-and-drop from Explorer, *Send to* and *Open with*.
- **Also a command-line tool** for scripts and batch jobs.

<div align="center">
<img src="docs/screenshot-history.png" width="425" alt="The History tab"> <img src="docs/screenshot-settings.png" width="425" alt="Settings panel">
<br><img src="docs/screenshot-dark.png" width="425" alt="Dark mode">
</div>

## Download

### **[⬇ Download Transcriptor for Windows](https://github.com/amirusfkhni/Transcriptor/releases/latest)**

On the Releases page, under *Assets*, pick one of:

| | |
| --- | --- |
| **`Transcriptor-x.y.z-setup.exe`** (recommended) | Installs in a few seconds, without administrator rights. Adds a Start menu entry and, if you like, a desktop icon plus *Send to* and *Open with* entries in File Explorer. Uninstall from *Settings → Apps*. |
| **`Transcriptor-x.y.z-portable.zip`** | No installation: unzip anywhere (a USB stick works) and run `Transcriptor.exe`. Settings and models stay in a `data` folder next to it. |

> The green **Code → Download ZIP** button gives you the source code only, not the app. Use the Releases link above.

The first time you use a model it is downloaded once, from 75 MB (Tiny) to 3 GB (Large). The app shows the
progress, and you can manage models any time under *Settings → Manage models*. Models you already have from
Transcriptor 1.0 or another faster-whisper app (in the shared Hugging Face folder,
`%USERPROFILE%\.cache\huggingface\hub`) are found and used without downloading them again.

### Updating

Download the new `setup.exe` and run it. It updates the installed app in place, and your **settings, history
and downloaded models are kept**: they live in your user folders, not in the app's folder (see
[where things are kept](#where-things-are-kept)). There is no need to uninstall first. Even uninstalling keeps
them, unless you tick the box that offers to remove them.

With the portable version, unzip the new version **over the old folder**: the `data` folder with your settings,
history and models is left as it is.

> **Windows may warn you, because the app is not code-signed yet.**
> - **SmartScreen** says "Windows protected your PC": click **More info → Run anyway**.
> - **Smart App Control** (on some new Windows 11 PCs) blocks unsigned apps with no "run anyway" button. Either
>   [run from source](#run-from-source), which uses your signed Python, or turn Smart App Control off in
>   *Windows Security → App & browser control*.
>
> Everything is open: this repository is the whole source, every release is built by the public
> [CI workflow](.github/workflows/ci.yml), and each release lists SHA-256 checksums.

## Using the app

1. **Add files**: click **Add files**, press `Ctrl+O`, drag files or folders onto the window, or right-click
   files in Explorer and choose *Send to → Transcriptor*.
2. Pick what you need in **Settings** (the pill at the top right shows the current choice).
3. Choose **where to save**: the folder button next to Start says *Next to originals* by default. Click it to pick
   another folder or one you used before, or to open the output folder.
4. Press **Start**. Text appears live. Double-click a finished file to open its transcript.

### Naming transcripts

By default a transcript gets the recording's name: `Interview.mp3` → `Interview.txt`. Two ways to change that:

- **For every file:** *Settings → Output → File name* takes a pattern. `{name}` is the recording's name, `{date}`
  today's date, `{time}` the time and `{model}` the model, so `{date} {name}` gives `2026-10-24 Interview.txt`.
  The example under the field updates as you type.
- **For one file:** right-click it in the queue and choose **Rename output…**. Before it is transcribed this sets
  the name it will be saved under; once it is done it renames the transcript on disk.

### History

The **History** tab next to Queue lists every file you have transcribed, newest first and grouped by day. Search
by name, and for any entry:

- **Open** the transcript (or double-click it),
- **Output folder**: show the transcript in File Explorer,
- **Original**: show the original recording in File Explorer.

Right-click for more: *Transcribe again*, *Rename transcript…* and *Remove from history*. A file whose transcript
was moved or deleted is marked as such.

Files finished in the current session stay in the queue with their *Done* status. They move to History once they
leave the queue: when you remove or clear them, or when the app is closed. Each entry is saved the moment the
file finishes, so the history is complete even if the app is closed unexpectedly. Clearing the history never
deletes any transcripts.

### Settings at a glance

| Setting | What it does |
| --- | --- |
| **Quality** | *Fast*, *Balanced* (default) or *Best*: the Small, Turbo or Large model. *Custom* picks the model and speed yourself. See [choosing a model](#choosing-a-model). |
| **Spoken language** | Auto-detect, or pick the language for slightly better results on short or noisy clips. |
| **Result** | *Same language*, or an *English translation* of speech in any language. |
| **Names and terms** | Words the recordings contain that Whisper may not know, like people, places and jargon. |
| **Remove made-up text** | Leaves out lines Whisper invents over silence or music, like "Thanks for watching". On by default. |
| **Save as** | Any combination of TXT, Timestamps, SRT, VTT and JSON. |
| **File name** | How transcripts are named, for example `{name}` (default) or `{date} {name}`. See [naming](#naming-transcripts). |
| **Save to** | Next to each recording (default), or one folder for everything. Also on the main screen. |
| **Run on** | *Automatic* uses an NVIDIA graphics card if it works, otherwise the processor. |
| **Processor threads** | How many CPU cores to use. Automatic is right for almost everyone. |
| **Skip silence** | Faster on recordings with long pauses, but may drop very quiet speech. Off by default. |
| **Keep the computer awake** | Stops Windows from sleeping in the middle of a long batch. |

### Stop and resume

Press **Stop** at any time. The file that was running shows **Paused at 12:34** in the queue, and the main button
becomes **Resume**. Press it and transcription picks up at that exact timestamp, keeping everything already done.

- It also works after closing the app: add the same file again and it is recognised as paused.
- Progress is saved next to the transcript as `<name>.resume.jsonl` (plus a readable `<name>.partial.*`). Both
  are removed automatically when the file finishes.
- Changed your mind? Right-click the file and choose **Restart from the beginning**.
- If the recording itself changed since the pause, Transcriptor notices and starts over.

### Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+O` / `Ctrl+Shift+O` / `Ctrl+Shift+S` | Add files / a folder / a folder with subfolders |
| `Ctrl+Enter` | Start / Stop |
| `Ctrl+↑` / `Ctrl+↓` | Move the selected files up / down |
| `Delete` | Remove the selected files |
| `Ctrl+H` | Switch between Queue and History |
| `Ctrl+F`, `F3` / `Shift+F3` | Find in the transcript, next / previous match |
| `Ctrl+=` / `Ctrl+-` / `Ctrl+0` (or `Ctrl`+wheel) | Larger / smaller / default transcript text |
| `Ctrl+,` | Settings |

### Choosing a model

| Model | Download | Speed | Accuracy | Good for |
| --- | --- | --- | --- | --- |
| **Tiny** | 75 MB | fastest | basic | quick drafts of clear speech |
| **Base** | 145 MB | very fast | fair | clear speech on a slow computer |
| **Small** | 484 MB | fast | decent | everyday use on a slow computer |
| **Medium** | 1.5 GB | moderate | good | a solid balance on older computers |
| **Turbo** | 1.6 GB | fast for its quality | near Large | **the default** (*Balanced*); translation uses Large instead |
| **Large** | 3.0 GB | slowest | best | difficult audio, strong accents, noise, translation |

### Graphics cards

With *Run on: Automatic*, Transcriptor tries an NVIDIA graphics card first and keeps it only if a quick test run
succeeds. That needs the CUDA 12 libraries (`cublas`, `cudnn`) and enough video memory for the model. If anything
is missing it quietly uses the processor and says so in the transcript pane, and if the card fails part-way
through a file it carries on from the same point on the processor.

## Command line

```bash
transcriptor-cli recording.mp3                            # one file
transcriptor-cli ./interviews -r --format srt,vtt        # a folder, recursively, as two kinds of subtitles
transcriptor-cli talk.mp4 --model turbo --lang en -o ./out
transcriptor-cli lecture.mp4 --translate --prompt "Fourier, Nyquist"
transcriptor-cli ./calls --name "{date} {name}"           # name the transcripts with a pattern
transcriptor-cli --models                                 # which models are downloaded, and where
transcriptor-cli --download large                         # get a model ready for offline use
transcriptor-cli                                          # no arguments: interactive menu
```

Run `transcriptor-cli --help` for every option.

## Run from source

Requires Python 3.10 or newer.

```bash
git clone https://github.com/amirusfkhni/Transcriptor.git
cd Transcriptor
pip install -e .
transcriptor            # the desktop app
transcriptor-cli -h     # the command-line tool
```

On Windows you can also just double-click **Run Transcriptor.bat**.

## Build the Windows app yourself

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
```

This installs the build tools, runs the tests, builds `dist\Transcriptor\Transcriptor.exe`, checks that it starts,
and packs the portable zip and (if [Inno Setup 6](https://jrsoftware.org/isdl.php) is installed) the installer.
Add `-SelfTest` to also run a real transcription with the built app.

Releases are published from GitHub (*Actions → CI → Run workflow → Publish a release*) or by pushing a tag such as
`v1.1.0`: the [CI workflow](.github/workflows/ci.yml) builds and tests everything on Windows and publishes it on the
Releases page.

## Where things are kept

| What | Installed app | Portable app |
| --- | --- | --- |
| Settings, history and logs | `%APPDATA%\Transcriptor` | `data\` next to the .exe |
| Speech models | `%LOCALAPPDATA%\Transcriptor\models` (changeable in *Manage models*); models already in `%USERPROFILE%\.cache\huggingface\hub` are used from there | `data\models\` |
| Transcripts | next to each recording, or the folder you chose | same |

The uninstaller offers to remove the models, settings and history too. Your transcripts are never touched.

## Troubleshooting

- **The model download fails.** Check your internet connection and any firewall or proxy. A dropped connection is
  retried automatically for about half a minute, and an interrupted download always continues where it stopped, so
  just press Start again. Every file is checked when it arrives; a damaged model is repaired automatically the next
  time it is used. Models come from [huggingface.co](https://huggingface.co).
- **Something went wrong.** Details are saved to `error.log` and `transcriptor.log` in the settings folder
  (*Settings → Open the settings and log folder*). Please attach them when you
  [report a problem](https://github.com/amirusfkhni/Transcriptor/issues/new/choose).

## Project layout

```
src/transcriptor/
  core.py        transcription engine: models and downloads, queue, writers (no GUI dependency)
  cli.py         command-line interface
  config.py      saved preferences
  history.py     the list of transcribed files (history.jsonl)
  gui/           PySide6 interface: theme, widgets, queue, history, transcript, settings, model manager
tests/           pytest suite (fake engine and a local fake model server: fast, offline)
scripts/         build script, PyInstaller spec, icon and screenshot generators
installer/       Inno Setup script for the Windows installer
```

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Acknowledgements

Built on [OpenAI Whisper](https://github.com/openai/whisper) models, [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
(CTranslate2) and [Qt for Python (PySide6)](https://doc.qt.io/qtforpython-6/). Transcriptor is an independent project and is not
affiliated with OpenAI.

## License

[MIT](LICENSE) © 2026 amirusfkhni
