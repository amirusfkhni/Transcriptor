"""The four spoken lines of the film, said by synthetic voices (Kokoro, Apache 2.0).

    python scripts/film/say.py KOKORO_FOLDER OUTDIR
"""

import sys
from pathlib import Path

import numpy as np
import sherpa_onnx
import soundfile as sf

LINES = [("open", 3, .92, "The best ideas are spoken out loud."),
         ("lecture", 26, .95, "Photosynthesis happens in two stages. First, light is turned into energy. "
                              "Then the plant uses that energy to make sugar."),
         ("maya", 2, .95, "My grandfather kept an old camera in the attic, and one summer I tried it."),
         ("board", 21, .95, "Then we agree. We sign the lease, starting in January.")]


def main():
    k, out = Path(sys.argv[1]), Path(sys.argv[2])
    voice = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
        kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
            model=str(k / "model.onnx"), voices=str(k / "voices.bin"), tokens=str(k / "tokens.txt"),
            lexicon=str(k / "lexicon-us-en.txt"), data_dir=str(k / "espeak-ng-data")), num_threads=3)))
    for name, speaker, speed, text in LINES:
        said = voice.generate(text, sid=speaker, speed=speed)
        sf.write(out / f"{name}.wav", np.array(said.samples, dtype=np.float32), said.sample_rate)


if __name__ == "__main__":
    main()
