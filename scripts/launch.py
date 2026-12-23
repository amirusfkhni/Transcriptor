"""PyInstaller entry point (the installed app uses the `transcriptor` script instead)."""

import multiprocessing

# A library may ask Python to start a helper process, and in a packaged app that means starting this
# program again. This turns such a start into the helper instead of a second Transcriptor, which on
# a Mac would never close and keep the first one from quitting. It must come before anything else.
multiprocessing.freeze_support()

from transcriptor.gui.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
