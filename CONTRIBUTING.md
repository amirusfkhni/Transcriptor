# Contributing

Thanks for your interest in Transcriptor! Bug reports, ideas and pull requests are all welcome.

## Setup

```bash
git clone https://github.com/amirusfkhni/Transcriptor.git
cd Transcriptor
python -m venv .venv && .venv\Scripts\activate
pip install -e ".[dev]"
```

## Before you open a pull request

```bash
ruff check src tests     # lint (use --fix for the easy ones)
pytest                   # fake engine and a local fake model server: fast, offline
```

To try a change in the real Windows app, build it with `scripts\build.ps1` (see the README). CI builds every
push the same way and runs a real transcription with the finished `.exe`; the installer and portable zip are
attached to each CI run as artifacts.

Please add or update tests for behaviour changes. `src/transcriptor/core.py` has no GUI dependency, so engine
changes are easy to test headlessly.

## Guidelines

- Keep the engine (`core.py`) free of GUI imports, and the GUI free of transcription logic.
- All colours come from `gui/theme.py`; don't hard-code colours in widgets.
- UI changes: attach a screenshot (light and dark) to the pull request. `python scripts/screenshots.py`
  regenerates the README images.
- One focused change per pull request, with a short description of *why*.

## Releasing

1. Update the version in `src/transcriptor/__init__.py` and add a section to `CHANGELOG.md`, and merge to `main`.
2. On GitHub open **Actions → CI → Run workflow**, choose `main`, tick **Publish a release** and run it.
   (Pushing a tag such as `v1.2.0` does the same.)
3. CI builds and tests everything, creates the tag and publishes the release with the installer, the portable
   zip and checksums, with notes taken from the changelog.

## Reporting bugs

Please use the bug report form. It asks for your Windows version, the model and settings you used, and the
contents of `error.log` / `transcriptor.log` (*Settings → Open the settings and log folder*).
