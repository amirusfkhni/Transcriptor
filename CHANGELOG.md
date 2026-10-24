# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/) and the project uses [Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-10-09

First public release.

### Added
- Desktop app built on Qt (PySide6) with a Windows 11 Fluent design, light / dark / system themes and a configurable accent colour.
- Live, editable queue: add, remove and drag-to-reorder files while transcription is running.
- Live transcript with right-to-left support for Persian, Arabic and Hebrew.
- Stop and resume: a stopped file continues from the exact timestamp where it left off, even after restarting the app (`.resume.jsonl` progress file, "Paused at" queue state, Resume button, "Restart from the beginning").
- Crash-safe output: every segment is flushed to a `.partial` file immediately.
- Three output formats (paragraph text, timestamps, SRT) with distinct file names.
- Recursive folder scan, drag-and-drop from Explorer, desktop notification on completion.
- Command-line interface (`transcriptor-cli`).
- Windows `.exe` build via PyInstaller and a GitHub Actions release workflow.

### Fixed
- A graphics card without the NVIDIA CUDA libraries (error `cublas64_12.dll is not found`) made every file fail. The GPU is now tested before use, and any GPU failure, even part-way through a file, switches to the CPU and carries on from the same point.
- A false "The file changed since it was paused" message for files that had no real saved progress, or whose timestamp was only touched by OneDrive. Only a real size change now counts.

### Changed
- Transcription now uses faster-whisper (int8 on CPU), several times faster than the reference Whisper implementation.
- "Skip silence" is off by default so that no speech is dropped.
