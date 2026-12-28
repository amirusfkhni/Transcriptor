"""Build build/transcriptor-tiny, the program that runs Telegram's TinyASR speech recognition.

    python scripts/build-tiny.py [--check [PROGRAM]]

Works the same on Windows, macOS and Linux; needs git and Rust (https://rustup.rs). It is made from
installer/tiny and a pinned version of TinyASR, and kept for next time: delete it to build it again.
Also writes build/TinyASR-source.zip: both are under the GPL, so their source travels with the app.

--check   Also let it, or the copy of it at PROGRAM, write down a well-known recording (downloads 35 MB, once).
"""

import argparse
import gzip
import json
import os
import shutil
import struct
import subprocess
import sys
import time
import urllib.request
import wave
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
REPO = "https://github.com/dkaraush/tinyasr"
COMMIT = "39021c5372df3d311c9968583c60331e03ab097b"
PARTS = ["/src/", "/include/", "/Cargo.toml", "/LICENSE", "/README.md"]      # not its 1.3 GB of models
SOURCE, HELPER = BUILD / "tinyasr", ROOT / "installer" / "tiny"
PROGRAM = BUILD / ("transcriptor-tiny" + (".exe" if sys.platform == "win32" else ""))
ARCHIVE = BUILD / "TinyASR-source.zip"
RECORDING = ("https://raw.githubusercontent.com/ggml-org/whisper.cpp/96ec4d9823e9d0211944172da35f9f29134af990/"
             "samples/jfk.wav")                                              # John F. Kennedy, 1961: public domain
NOTE = f"""The source of transcriptor-tiny, a program inside Transcriptor
(https://github.com/amirusfkhni/Transcriptor).

It contains TinyASR by Telegram ({REPO}, version {COMMIT}),
changed only by installer/tiny/word-scores.patch (already applied here), and is under the GNU General Public License, version 3 or later: see build/tinyasr/LICENSE.
To build it, install git and Rust, then run: python scripts/build-tiny.py
"""


def run(*command, **more):
    subprocess.run([str(c) for c in command], check=True, **more)


def fetch_source() -> None:
    def git(*args):
        run("git", "-C", SOURCE, "-c", "advice.detachedHead=false", *args)

    if not (SOURCE / ".git").exists():
        if (SOURCE / "Cargo.toml").exists():
            return                                                           # unpacked from the source archive
        SOURCE.mkdir(parents=True, exist_ok=True)
        git("init", "--quiet")
        git("remote", "add", "origin", REPO)
        git("config", "core.autocrlf", "false")
        git("sparse-checkout", "set", "--no-cone", *PARTS)
    for attempt in range(1, 5):
        try:
            git("fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", COMMIT)
            git("checkout", "--quiet", "--force", COMMIT)
            break
        except subprocess.CalledProcessError:
            if attempt == 4:
                raise
            time.sleep(5 * attempt)
    head = subprocess.run(["git", "-C", str(SOURCE), "rev-parse", "HEAD"], check=True, capture_output=True, text=True)
    if head.stdout.strip() != COMMIT:
        raise SystemExit(f"Unexpected version of TinyASR: {head.stdout.strip()}")
    git("apply", "--whitespace=nowarn", HELPER / "word-scores.patch")        # how sure it is of each word


def build() -> None:
    env = dict(os.environ, CARGO_TARGET_DIR=str(BUILD / "cargo"))
    if sys.platform == "darwin":
        env.setdefault("MACOSX_DEPLOYMENT_TARGET", "14.0")
    if sys.platform == "win32":                                              # nothing else to install beside it
        env["RUSTFLAGS"] = (env.get("RUSTFLAGS", "") + " -C target-feature=+crt-static").strip()
    run("cargo", "build", "--release", "--locked", cwd=HELPER, env=env)
    built = BUILD / "cargo" / "release" / PROGRAM.name
    if sys.platform == "win32" and b"vcruntime" in built.read_bytes().lower():
        raise SystemExit(f"{built} needs the Visual C++ runtime, which not every computer has")
    shutil.copy2(built, PROGRAM)
    if sys.platform == "darwin":
        run("codesign", "--force", "--sign", "-", PROGRAM)


def pack_source() -> None:
    files = {f"build/tinyasr/{p.relative_to(SOURCE).as_posix()}": p for p in SOURCE.rglob("*")
             if p.is_file() and ".git" not in p.relative_to(SOURCE).parts}
    files |= {p.relative_to(ROOT).as_posix(): p for p in (HELPER / "Cargo.toml", HELPER / "Cargo.lock", HELPER / "word-scores.patch",
                                                          HELPER / "src" / "main.rs", Path(__file__).resolve())}
    with zipfile.ZipFile(ARCHIVE, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("README.txt", NOTE)
        for name, path in sorted(files.items()):
            z.write(path, name)


def talk(program: Path, blocks, request: bytes = b"") -> list:
    data = b"".join(struct.pack("<I", len(b)) + b for b in blocks) + request
    done = subprocess.run([str(program), "2"], input=data, capture_output=True, timeout=120)
    if done.returncode:
        raise SystemExit(f"{program} failed ({done.returncode}): {done.stderr.decode('utf-8', 'replace')}")
    return done.stdout.decode("utf-8").splitlines()


def download(url: str) -> bytes:
    kept = BUILD / "tiny-check" / url.rsplit("/", 1)[1]
    if not kept.exists():
        kept.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(1, 5):
            try:
                with urllib.request.urlopen(url, timeout=60) as r:
                    data = r.read()
                break
            except OSError:
                if attempt == 4:
                    raise
                time.sleep(5 * attempt)
        part = kept.with_suffix(".part")
        part.write_bytes(data)
        part.replace(kept)
    return kept.read_bytes()


def check(program: Path) -> None:
    models = f"https://raw.githubusercontent.com/dkaraush/tinyasr/{COMMIT}/models/"
    vad, lid, asr = (gzip.decompress(download(models + n))
                     for n in ("silero_vad.onnx.gz", "tinylid.bin.gz", "en-es-it-pt.tzf.gz"))
    download(RECORDING)
    with wave.open(str(BUILD / "tiny-check" / "jfk.wav")) as w:
        samples = struct.unpack(f"<{w.getnframes()}h", w.readframes(w.getnframes()))
    sound = struct.pack(f"<{len(samples)}f", *(s / 32768 for s in samples))
    began = time.monotonic()
    said = talk(program, [vad, lid, asr], f"language {len(samples)} en,es,it,pt\n".encode() + sound
                + f"text {len(samples)} en 4 -\n".encode() + sound)
    took = time.monotonic() - began
    words = [w for line in said if line.startswith("piece ") for w in json.loads(line[6:])]
    text = " ".join(w[3] for w in words)
    print(f"{said[1]}\n{text}\n({len(samples) / 16000:.0f} s of sound in {took:.2f} s, loading included)")
    if not said[1].startswith("language en ") or "what you can do for your country" not in text.lower() \
            or said[-1] != "done" or not all(0 <= a <= b <= 11.5 for a, b, *_ in words):
        raise SystemExit("That is not what was said")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", nargs="?", type=Path, const=PROGRAM, metavar="PROGRAM",
                        help="also let it (or this copy of it) write down a well-known recording")
    args = parser.parse_args()
    BUILD.mkdir(exist_ok=True)
    if PROGRAM.exists() and ARCHIVE.exists():
        print(f"Already built: {PROGRAM}")
    else:
        fetch_source()
        build()
        pack_source()
    if talk(PROGRAM, [b"", b"", b""]) != ["ready "]:
        raise SystemExit(f"{PROGRAM.name} doesn't answer as it should")
    print(f"{PROGRAM.name}: {PROGRAM.stat().st_size / 1024:.0f} KB, {ARCHIVE.name}: {ARCHIVE.stat().st_size / 1024:.0f} KB")
    if args.check:
        check(args.check.resolve())


if __name__ == "__main__":
    main()
