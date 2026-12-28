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
processor, rather than the ready-made wheels, which target the processor they were built on. On a Mac, run
`scripts/llama-wheel.sh` instead (it needs the Xcode command line tools: `xcode-select --install`): Metal on Apple
Silicon, AVX2 on Intel.

*Run on: Graphics chip* needs a small program, `build/transcriptor-graphics`, made by `scripts\graphics.ps1` (Windows,
with the [Vulkan SDK](https://vulkan.lunarg.com)) or `scripts/graphics.sh` (Apple Silicon, or Linux for testing). Its
source is in `installer/graphics`; `scripts/graphics-check.py` compares its answers with the processor's. The app runs
without it from source, but the downloads can't be built without it.

*Telegram TinyASR* needs `build/transcriptor-tiny`, made on every system by

```bash
python scripts/build-tiny.py --check
```

with git and [Rust](https://rustup.rs) installed (on Windows also the Visual Studio C++ Build Tools). It fetches a
pinned version of [TinyASR](https://github.com/dkaraush/tinyasr), builds it with the small program in `installer/tiny`,
and lets it write down a well-known recording (`--check`, 35 MB to download). Both are under the GPL, version 3 or
later, unlike the rest of the app: that is why it is a program of its own, which the app talks to through a pipe, and
why `build/TinyASR-source.zip`, its complete source, goes into every download. To move to a newer TinyASR, change
`COMMIT` in the script and delete `build/tinyasr` and `build/transcriptor-tiny`.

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

## Build the Mac app

On a Mac with macOS 14 or later, Python 3.10+ and Apple's command line tools (`xcode-select --install`):

```bash
scripts/build-macos.sh --self-test
```

This installs the build tools, runs the tests, builds `dist/Transcriptor.app`, checks that it starts, runs a real
transcription with it (`--self-test`), and packs `dist/Transcriptor-<version>-mac-apple-silicon.dmg` (or
`…-mac-intel.dmg`: each Mac builds for its own kind of processor). The app's icon is `assets/icon.icns`, made by
`scripts/make_icon.py`. `installer/macos` holds the look of the disk image and the small Swift program that records the
Mac's own sound.

### Signing and notarizing the Mac app

Without a certificate the app is signed *ad hoc*: it runs, but people who download it must allow it once in
*System Settings → Privacy & Security*. With an [Apple Developer](https://developer.apple.com/programs/) account
($99 a year), CI signs it with the hardened runtime and has Apple notarize it, so it opens like any other app. Add
these repository secrets (*Settings → Secrets and variables → Actions*) and the next build does the rest:

| Secret | What it is |
| --- | --- |
| `MACOS_CERTIFICATE` | Your *Developer ID Application* certificate and its private key, exported from Keychain Access as a `.p12` file, then base64-encoded: `base64 -i certificate.p12 \| pbcopy` |
| `MACOS_CERTIFICATE_PASSWORD` | The password you gave the `.p12` file when exporting it |
| `APPLE_ID` | The Apple ID email of the developer account |
| `APPLE_TEAM_ID` | Your 10-character Team ID, from [developer.apple.com/account](https://developer.apple.com/account) |
| `APPLE_APP_PASSWORD` | An app-specific password for that Apple ID, made at [account.apple.com](https://account.apple.com) |

Locally, set `TRANSCRIPTOR_CODESIGN_IDENTITY` (and `APPLE_ID`, `APPLE_TEAM_ID`, `APPLE_APP_PASSWORD` to notarize)
before running `scripts/build-macos.sh`. Once the app is notarized, drop the "Open Anyway" steps from the README and
the user guide.

## Releasing

1. Update the version in `src/transcriptor/__init__.py`, add a section to `CHANGELOG.md`, and merge to `main`.
2. On GitHub open **Actions → CI → Run workflow**, choose `main`, tick **Publish a release** and run it.
   Pushing a tag such as `v1.2.0` does the same.
3. CI builds and tests everything on Windows and on both kinds of Mac, creates the tag and publishes the release
   with the installer, the portable zip, the two Mac disk images and checksums, with notes taken from the changelog.

## Project layout

```
src/transcriptor/
  core.py         the engine: models and downloads, queue, cleanup, subtitles, writers (no GUI code)
  graphics.py     the listening half of Whisper on the graphics chip
  telegram.py     Telegram's TinyASR: its language files, and the program that runs it (installer/tiny)
  pair.py         two models for one transcript: lining them up and judging the differences
  live.py         text while recording        recording.py   recording, marks and recovery
  online.py       transcribing with OpenAI, Gemini or Groq
  assistant.py    summaries, questions and translation, here or online
  library.py      search by meaning and questions across the Library
  speakers.py     speaker labels (sherpa-onnx)
  voices.py       remembered voices: voiceprints and whose voice it is
  documents.py    Word and PDF                exports.py     every other export format
  video.py        clips and subtitled videos  links.py       audio from video links (yt-dlp)
  history.py      what is in the Library      config.py      saved preferences
  calls.py        which programs use the microphone, and when that is a call
  desktop.py      the shortcut heard everywhere, and typing into other programs (Windows and macOS)
  dictation.py    from the shortcut to text
  cli.py          the command-line tool
  gui/            the PySide6 interface: main window, queue, Library, review and player, recording,
                  settings, theme and widgets
tests/            pytest suite
scripts/          build script, PyInstaller spec, icon and screenshot generators; desktop-check.py tries the
                  shortcut and typing on a real Windows or Mac desktop
installer/        Inno Setup script for the Windows installer, the Mac, graphics and TinyASR helpers
licenses/         the licences of everything the download contains
```

See [CONTRIBUTING.md](../CONTRIBUTING.md) for guidelines.
