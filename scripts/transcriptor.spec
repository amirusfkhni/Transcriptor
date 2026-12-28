# PyInstaller spec: builds dist/Transcriptor/Transcriptor.exe on Windows (a folder, which starts
# faster and triggers fewer antivirus false positives than a single-file build), and
# dist/Transcriptor.app on a Mac.
#
#   pyinstaller scripts/transcriptor.spec --noconfirm
#
# scripts/build.ps1 (Windows) and scripts/build-macos.sh (Mac) run this, test the result and wrap
# it in an installer and a zip, or a disk image.
#
# On a Mac, $TRANSCRIPTOR_CODESIGN_IDENTITY (a "Developer ID Application: ..." certificate in the
# keychain) signs every part of the app with the hardened runtime, ready to be notarized. Without
# it the app is signed ad hoc, which Apple Silicon needs to run it at all.

import os
import platform
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "src/transcriptor/__init__.py").read_text()).group(1)



def package_licences():
    """The licence texts of every Python package installed for the build, one folder each."""
    from importlib.metadata import distributions
    found = []
    for dist in distributions():
        for f in dist.files or []:
            if re.search(r"(licen[cs]e|copying|notice|authors)[^/\\]*$", str(f), re.I) and ".dist-info" in str(f) \
                    and not str(f).endswith(".py"):
                path = Path(dist.locate_file(f))
                if path.is_file():
                    found.append((str(path), f"licenses/packages/{dist.metadata['Name']}"))
    return found


datas, binaries, hiddenimports = [], [], []
# Packages with native libraries or data files that PyInstaller can't discover by itself.
for pkg in ("faster_whisper", "ctranslate2", "onnxruntime", "tokenizers", "av", "sherpa_onnx", "llama_cpp", "soundcard"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
datas += collect_data_files("certifi")
datas += [(str(ROOT / "src" / "transcriptor" / "locales"), "transcriptor/locales")]   # interface translations
datas += [(str(ROOT / "LICENSE"), "licenses")] + [(str(f), "licenses") for f in (ROOT / "licenses").iterdir()]
datas += package_licences()
datas = [d for d in datas if not d[0].lower().endswith(".lib")]            # for linking against, never loaded
binaries = [b for b in binaries if not b[0].lower().endswith(".lib")]
hiddenimports += collect_submodules("huggingface_hub")   # imported lazily by faster_whisper
hiddenimports += collect_submodules("keyring.backends")  # found by entry point, invisible to PyInstaller
hiddenimports += ["anthropic"]
if sys.platform == "darwin":                             # records the Mac's own sound (build-macos.sh compiles it)
    binaries += [(str(ROOT / "build" / "transcriptor-sound"), ".")]
MAC_INTEL = sys.platform == "darwin" and platform.machine() != "arm64"
if not MAC_INTEL:                                        # the graphics chip's helper (scripts/graphics.ps1 or .sh)
    helper = ROOT / "build" / ("transcriptor-graphics" + (".exe" if sys.platform == "win32" else ""))
    if not helper.is_file():
        raise SystemExit(f"{helper} is missing: run scripts/graphics.ps1 (Windows) or scripts/graphics.sh first")
    binaries += [(str(helper), ".")]
tiny = ROOT / "build" / ("transcriptor-tiny" + (".exe" if sys.platform == "win32" else ""))      # Telegram's TinyASR
tiny_source = ROOT / "build" / "TinyASR-source.zip"                                             # the GPL asks for it
if not (tiny.is_file() and tiny_source.is_file()):
    raise SystemExit(f"{tiny} or its source is missing: run scripts/build-tiny.py first")
binaries += [(str(tiny), ".")]
datas += [(str(tiny_source), "licenses")]
if sys.platform == "win32":
    hiddenimports += ["win32ctypes.core"]

# Things we never use; excluding them keeps the download smaller.
excludes = [
    "tkinter", "matplotlib", "PIL", "pytest", "IPython", "notebook", "setuptools", "pip",
    "torch", "torchvision", "torchaudio", "tensorflow", "scipy", "pandas",
    "numba", "llvmlite", "sympy", "sklearn", "hf_xet",            # models are fetched by core.download_model
    "onnxruntime.quantization", "onnxruntime.transformers", "onnxruntime.tools",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtPdf", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtSql", "PySide6.QtTest",
]
hiddenimports = [h for h in hiddenimports if not any(h == e or h.startswith(e + ".") for e in excludes)]

version_info = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)
    nums = tuple(int(x) for x in (re.findall(r"\d+", VERSION) + ["0"] * 4)[:4])
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "amirusfkhni"),
                StringStruct("FileDescription", "Transcriptor - offline speech-to-text"),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", "Transcriptor"),
                StringStruct("LegalCopyright", "MIT License"),
                StringStruct("OriginalFilename", "Transcriptor.exe"),
                StringStruct("ProductName", "Transcriptor"),
                StringStruct("ProductVersion", VERSION),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
        ],
    )

a = Analysis(
    [str(ROOT / "scripts" / "launch.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)
a.binaries = [b for b in a.binaries if Path(b[0]).name.lower() != "vulkan-1.dll"]   # belongs to the graphics driver
pyz = PYZ(a.pure)

MAC = sys.platform == "darwin"
identity = (os.environ.get("TRANSCRIPTOR_CODESIGN_IDENTITY") or None) if MAC else None

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Transcriptor",
    console=False,                       # no black console window
    icon=str(ROOT / "assets" / ("icon.icns" if MAC else "icon.ico")),
    version=version_info,
    upx=False,
    argv_emulation=False,                # files to open arrive as Qt FileOpen events (gui/app.py)
    codesign_identity=identity,
    entitlements_file=str(ROOT / "installer" / "macos" / "entitlements.plist") if identity else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Transcriptor",
)

if MAC:
    # What the Finder may offer to open with Transcriptor ("Open With") and what its Dock icon takes:
    # audio, video and folders of them. Rank "Alternate": it never takes over as the default app.
    # The second list is for kinds macOS has no name for (such as .mkv or .opus on some Macs).
    media_types = ["public.audio", "public.movie", "public.audiovisual-content", "public.folder"]
    extensions = re.search(r"SUPPORTED_EXTENSIONS = frozenset\(\{(.*?)\}\)",
                           (ROOT / "src/transcriptor/core.py").read_text(encoding="utf-8"), re.S).group(1)
    extensions = re.findall(r"'\.(\w+)'", extensions)
    app = BUNDLE(
        coll,
        name="Transcriptor.app",
        icon=str(ROOT / "assets" / "icon.icns"),
        bundle_identifier="io.github.amirusfkhni.transcriptor",
        version=VERSION,
        info_plist={
            "CFBundleName": "Transcriptor",
            "CFBundleDisplayName": "Transcriptor",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSMinimumSystemVersion": "14.0",
            "LSApplicationCategoryType": "public.app-category.productivity",
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,      # follows Light and Dark mode
            "NSHumanReadableCopyright": "MIT License",
            "NSMicrophoneUsageDescription": "Transcriptor uses the microphone when you press Record or your dictation shortcut. "
                                            "Recordings stay on this Mac.",
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "Audio and video",
                "CFBundleTypeRole": "Viewer",
                "LSHandlerRank": "Alternate",
                "LSItemContentTypes": media_types,
            }, {
                "CFBundleTypeName": "Recording",
                "CFBundleTypeRole": "Viewer",
                "LSHandlerRank": "Alternate",
                "CFBundleTypeExtensions": extensions,
            }],
        },
    )
