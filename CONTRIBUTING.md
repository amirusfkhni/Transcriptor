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
pytest                   # the suite uses a fake engine: fast, no model download
```

Please add or update tests for behaviour changes. `src/transcriptor/core.py` has no GUI dependency, so engine
changes are easy to test headlessly.

## Guidelines

- Keep the engine (`core.py`) free of GUI imports, and the GUI free of transcription logic.
- All colours come from `gui/theme.py`; don't hard-code colours in widgets.
- UI changes: attach a screenshot (light and dark) to the pull request. `python scripts/screenshots.py`
  regenerates the README images.
- One focused change per pull request, with a short description of *why*.

## Reporting bugs

Please include your Windows version, the model and format you used, and the contents of
`%APPDATA%\Transcriptor\error.log` if the app showed an error.
