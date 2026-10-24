"""PyInstaller entry point (the installed app uses the `transcriptor` script instead)."""

from transcriptor.gui.app import main

if __name__ == "__main__":
    raise SystemExit(main())
