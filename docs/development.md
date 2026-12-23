# Development

[← Back to the README](../README.md)

## Run from source

Requires Python 3.10 or newer.

```bash
git clone https://github.com/amirusfkhni/Transcriptor.git
cd Transcriptor
pip install -e .
transcriptor            # the desktop app
transcriptor-cli -h     # the command-line tool
```

On Windows you can also double-click **Run Transcriptor.bat**. For the on-this-computer assistant, run
`scripts\llama-wheel.ps1` once (it needs the Visual Studio C++ Build Tools): it builds llama.cpp for every AVX2
processor, rather than the ready-made wheels, which target the processor they were built on.

## Tests

```bash
pip install -e ".[dev]"
ruff check src tests
pytest
```

The tests are fast and offline: a fake engine stands in for Whisper, a local server stands in for Hugging Face,
and small scripts stand in for the video-link helper. The GUI tests run on Qt's offscreen platform. On GitHub,
CI also checks the Settings layout with real Windows fonts, the taskbar and audio calls, and a real transcription
with the built `.exe`.

## Build the Windows app

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
```

This installs the build tools, runs the tests, builds `dist\Transcriptor\Transcriptor.exe`, checks that it starts,
and packs the portable zip and (if [Inno Setup 6](https://jrsoftware.org/isdl.php) is installed) the installer.
Add `-SelfTest` to also run a real transcription with the built app: it downloads the Tiny model and the speaker
models and writes every output format.

## Releasing

1. Update the version in `src/transcriptor/__init__.py`, add a section to `CHANGELOG.md`, and merge to `main`.
2. On GitHub open **Actions → CI → Run workflow**, choose `main`, tick **Publish a release** and run it.
   Pushing a tag such as `v1.2.0` does the same.
3. CI builds and tests everything on Windows, creates the tag and publishes the release with the installer, the
   portable zip and checksums, with notes taken from the changelog.

## Project layout

```
src/transcriptor/
  core.py         the engine: models and downloads, queue, cleanup, subtitles, writers (no GUI code)
  live.py         text while recording        recording.py   recording, marks and recovery
  online.py       transcribing with OpenAI, Gemini or Groq
  assistant.py    summaries, questions and translation, here or online
  library.py      search by meaning and questions across the Library
  speakers.py     speaker labels (sherpa-onnx)
  documents.py    Word and PDF                exports.py     every other export format
  video.py        clips and subtitled videos  links.py       audio from video links (yt-dlp)
  history.py      what is in the Library      config.py      saved preferences
  cli.py          the command-line tool
  gui/            the PySide6 interface: main window, queue, Library, review and player, recording,
                  settings, theme and widgets
tests/            pytest suite
scripts/          build script, PyInstaller spec, icon and screenshot generators
installer/        Inno Setup script for the Windows installer
licenses/         the licences of everything the download contains
```

See [CONTRIBUTING.md](../CONTRIBUTING.md) for guidelines.
