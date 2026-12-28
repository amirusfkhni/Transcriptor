# Third-party software in Transcriptor

Transcriptor's own source code is under the [MIT License](https://github.com/amirusfkhni/Transcriptor/blob/main/LICENSE).

The **Windows downloads** (the installer and the portable zip) also contain the software below, each under its own
licence. FFmpeg comes with the GPL-licensed video encoders x264 and x265, so **the downloads as a whole are distributed
under the GNU General Public License, version 3** ([GPL-3.0.txt](GPL-3.0.txt)). You may use, study, share and change
them freely. The complete source of Transcriptor, with the scripts that build the downloads, is at
<https://github.com/amirusfkhni/Transcriptor>; the source of every component is at the address beside it.

| Component | What it does | Licence | Source |
| --- | --- | --- | --- |
| Qt 6 and Qt for Python (PySide6, Shiboken) | The interface, media player and PDF export | LGPL-3.0 | <https://code.qt.io>, <https://download.qt.io/official_releases/QtForPython/> |
| FFmpeg | Reads and writes audio and video | LGPL-2.1 or later; GPL with the encoders below | <https://ffmpeg.org/download.html>, built by <https://github.com/PyAV-Org/pyav-ffmpeg> |
| x264, x265 | Write H.264 and H.265 video | GPL-2.0 or later | <https://code.videolan.org/videolan/x264>, <https://bitbucket.org/multicoreware/x265_git> |
| PyAV | FFmpeg for Python | BSD-3-Clause | <https://github.com/PyAV-Org/PyAV> |
| faster-whisper, CTranslate2 | Run the Whisper and translation models | MIT | <https://github.com/SYSTRAN/faster-whisper>, <https://github.com/OpenNMT/CTranslate2> |
| Silero VAD | Finds silence | MIT | <https://github.com/snakers4/silero-vad> |
| ONNX Runtime | Runs the voice and search models | MIT | <https://github.com/microsoft/onnxruntime> |
| sherpa-onnx | Speaker labels | Apache-2.0 | <https://github.com/k2-fsa/sherpa-onnx> |
| llama.cpp, llama-cpp-python | Run the assistant's models | MIT | <https://github.com/ggml-org/llama.cpp>, <https://github.com/abetlen/llama-cpp-python> |
| ggml, from whisper.cpp | Runs part of Whisper on the graphics chip | MIT ([whisper.cpp-MIT.txt](whisper.cpp-MIT.txt)) | <https://github.com/ggml-org/whisper.cpp> |
| TinyASR (Telegram), and `transcriptor-tiny`, which runs it | Telegram's speech recognition | GPL-3.0 or later ([TinyASR-GPL-3.0.txt](TinyASR-GPL-3.0.txt)) | `TinyASR-source.zip` beside this file; <https://github.com/dkaraush/tinyasr> |
| tokenizers, huggingface_hub | Model files and word pieces | Apache-2.0 | <https://github.com/huggingface> |
| SoundCard | Recording | BSD-3-Clause | <https://github.com/bastibe/SoundCard> |
| Python, NumPy and the other Python packages | | Their own licences, in the `packages` folder | <https://pypi.org> |

The Qt and FFmpeg libraries are separate DLL files in the app's `_internal` folder, so you can replace them with your
own builds.

## Downloaded only when you use them

These are not part of the download; Transcriptor fetches them from their makers the first time they are needed.

| Item | Licence |
| --- | --- |
| Whisper speech models (OpenAI, converted by Systran and others) | MIT |
| TinyASR language files (Telegram), trained mostly on [YODAS v3](https://huggingface.co/datasets/espnet/yodas3) (ESPnet, CC BY 3.0) | GPL-3.0 or later |
| NLLB-200 translation model (Meta) | **CC BY-NC 4.0: for non-commercial use only** |
| Qwen3 assistant models (Alibaba) | Apache-2.0 |
| multilingual-e5 search model (Microsoft) | MIT |
| Speaker models: pyannote segmentation 3.0, 3D-Speaker CAM++ | MIT, Apache-2.0 |
| yt-dlp, for video links | The Unlicense |
