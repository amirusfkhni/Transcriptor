#!/usr/bin/env bash
# Build build/transcriptor-graphics, the program that lets an ordinary graphics chip do the
# listening half of Whisper: with Metal on an Apple Silicon Mac, with Vulkan on Linux (used to
# test the Windows version's Vulkan code; Windows itself has scripts/graphics.ps1).
#
# Built from installer/graphics and a pinned version of ggml, the library inside whisper.cpp.
# Kept for next time: delete build/transcriptor-graphics to build it again.
# Needs CMake and git; on Linux also: libvulkan-dev glslc spirv-headers.
set -euo pipefail

COMMIT="96ec4d9823e9d0211944172da35f9f29134af990"       # whisper.cpp 1.9.6; also in graphics.ps1
cd "$(dirname "$0")/.."
PROGRAM="build/transcriptor-graphics"
SOURCE="build/whisper.cpp"
if [[ "$(uname -s)-$(uname -m)" == "Darwin-x86_64" ]]; then
    echo "Not for Intel Macs: Apple's graphics are only supported on Apple Silicon"
    exit 0
fi
if [[ -x "$PROGRAM" ]]; then echo "Already built: $PROGRAM"; exit 0; fi

echo "Building the graphics program (takes several minutes, once)"
mkdir -p "$SOURCE"
git -C "$SOURCE" init --quiet
git -C "$SOURCE" fetch --quiet --depth 1 https://github.com/ggml-org/whisper.cpp "$COMMIT"
git -C "$SOURCE" checkout --quiet --force "$COMMIT"
export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-14.0}"
cmake -S installer/graphics -B build/graphics -DCMAKE_BUILD_TYPE=Release -DGGML_DIR="$PWD/$SOURCE/ggml"
cmake --build build/graphics --target transcriptor-graphics --parallel "${JOBS:-3}"
strip -o "$PROGRAM" build/graphics/transcriptor-graphics
if [[ "$(uname -s)" == "Darwin" ]]; then codesign --force --sign - "$PROGRAM"; fi
"$PROGRAM" --list
echo "Built $PROGRAM ($(du -h "$PROGRAM" | cut -f1))"
