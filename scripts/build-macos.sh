#!/usr/bin/env bash
# Build Transcriptor for macOS: the app and a disk image to share it.
#
# Run from anywhere inside the repository, in a Python 3.10+ environment on a Mac:
#
#     scripts/build-macos.sh [--skip-tests] [--self-test]
#
# Output (in dist/):
#     Transcriptor.app                                 the app itself
#     Transcriptor-<version>-mac-apple-silicon.dmg     or ...-mac-intel.dmg, for the Mac it was built on
#
# --skip-tests   Don't run the test suite first.
# --self-test    Also run a real transcription with the built app (downloads the 75 MB "tiny"
#                model, so it needs an internet connection).
#
# Signing (optional). Without it the app is signed "ad hoc": it runs, but people who download it
# have to allow it once in System Settings > Privacy & Security. To sign and notarize instead:
#     TRANSCRIPTOR_CODESIGN_IDENTITY   "Developer ID Application: Your Name (TEAMID)", in the keychain
#     APPLE_ID, APPLE_TEAM_ID, APPLE_APP_PASSWORD
#                                      an Apple ID, its team and an app-specific password, to have
#                                      Apple notarize the disk image (all three, or none)
set -euo pipefail

SKIP_TESTS=0
SELF_TEST=0
for arg in "$@"; do
    case "$arg" in
        --skip-tests) SKIP_TESTS=1 ;;
        --self-test) SELF_TEST=1 ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done

cd "$(dirname "$0")/.."
ROOT="$(pwd)"
step() { printf '\n\033[36m==> %s\033[0m\n' "$1"; }
# Run a command, but stop it after $1 seconds: a GUI app that hangs (a dialog nobody can click on a
# build machine) must fail the build, not hold it for hours. macOS has no `timeout` command.
limit() {
    local seconds=$1; shift
    python - "$seconds" "$@" <<'PY'
import subprocess, sys
seconds, cmd = int(sys.argv[1]), sys.argv[2:]
try:
    sys.exit(subprocess.run(cmd, timeout=seconds).returncode)
except subprocess.TimeoutExpired:
    print(f"Timed out after {seconds} s: {' '.join(cmd)}", file=sys.stderr)
    sys.exit(124)
PY
}

VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' src/transcriptor/__init__.py)
case "$(uname -m)" in
    arm64) ARCH="apple-silicon" ;;
    x86_64) ARCH="intel" ;;
    *) echo "Unsupported Mac: $(uname -m)" >&2; exit 1 ;;
esac
echo "Building Transcriptor $VERSION for $ARCH Macs"
export MACOSX_DEPLOYMENT_TARGET=14.0

step "Installing build requirements"
python -m pip install --quiet --upgrade pip
scripts/llama-wheel.sh                    # llama.cpp: Metal on Apple Silicon, AVX2 on Intel
python -m pip install --quiet -e ".[dev]"

step "Compiling the helper that records the Mac's own sound"
mkdir -p build
swiftc -O -target "$(uname -m)-apple-macos14.0" installer/macos/system-sound.swift -o build/transcriptor-sound

step "Building the program for the graphics chip"
scripts/graphics.sh

step "Building the program for Telegram's TinyASR"
python scripts/build-tiny.py

if [[ $SKIP_TESTS == 0 ]]; then
    step "Running the tests"
    QT_QPA_PLATFORM=offscreen limit 1200 python -m pytest -q
fi

step "Building the app with PyInstaller"
python -m PyInstaller scripts/transcriptor.spec --noconfirm --clean --workpath build/pyinstaller
APP="$ROOT/dist/Transcriptor.app"
EXE="$APP/Contents/MacOS/Transcriptor"
codesign --verify --deep --strict "$APP"
codesign --verify --strict "$APP/Contents/Frameworks/transcriptor-tiny"
ls "$APP/Contents/Resources/licenses/TinyASR-source.zip" "$APP/Contents/Resources/licenses/TinyASR-GPL-3.0.txt" >/dev/null
echo "  $APP ($(du -sh "$APP" | cut -f1))"

step "Smoke test: start the app and close it again"
if ! limit 300 "$EXE" --smoke-test; then
    echo "Smoke test failed. See ~/Library/Application Support/Transcriptor/error.log" >&2
    exit 1
fi

if [[ $SELF_TEST == 1 ]]; then
    step "Does TinyASR inside the app hear what was said?"
    python scripts/build-tiny.py --check "$APP/Contents/Frameworks/transcriptor-tiny"

    step "Self-test: download the tiny model and transcribe a generated recording"
    REPORT="$ROOT/dist/self-test.txt"
    status=0
    limit 1500 "$EXE" --self-test --report "$REPORT" >/dev/null || status=$?
    [[ -f "$REPORT" ]] && cat "$REPORT"
    if [[ $status != 0 ]]; then echo "Self-test failed (exit code $status)" >&2; exit 1; fi
fi

step "Making the disk image"
DMG="$ROOT/dist/Transcriptor-$VERSION-mac-$ARCH.dmg"
rm -f "$DMG"
python -m pip install --quiet "dmgbuild==1.6.5"
for attempt in 1 2 3; do                    # macOS sometimes keeps the new disk busy ("Resource busy")
  python -m dmgbuild -s installer/macos/dmg.py -D app="$APP" "Transcriptor $VERSION" "$DMG" >/dev/null && break
  [ "$attempt" -lt 3 ] || exit 1
  rm -f "$DMG"
  sleep 20
done
hdiutil verify -quiet "$DMG"
echo "  $DMG ($(du -h "$DMG" | cut -f1))"

if [[ -n "${TRANSCRIPTOR_CODESIGN_IDENTITY:-}" ]]; then
    step "Signing the disk image"
    codesign --force --timestamp --sign "$TRANSCRIPTOR_CODESIGN_IDENTITY" "$DMG"
    if [[ -n "${APPLE_ID:-}" && -n "${APPLE_TEAM_ID:-}" && -n "${APPLE_APP_PASSWORD:-}" ]]; then
        step "Notarizing (Apple checks the app; usually a few minutes)"
        xcrun notarytool submit "$DMG" --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" \
            --password "$APPLE_APP_PASSWORD" --wait
        xcrun stapler staple "$DMG"
        spctl --assess --type open --context context:primary-signature --verbose "$DMG"
    fi
fi

step "Done"
ls -lh dist/*.dmg
