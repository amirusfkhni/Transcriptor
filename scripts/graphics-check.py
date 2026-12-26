"""Check the graphics program with a real model (Tiny, 75 MB, downloaded once).

    python scripts/graphics-check.py          on the processor, then on the graphics chip if there is one
    python scripts/graphics-check.py --chip   fails unless a chip was found and gives the right answer

A software chip counts too: GGML_VK_VISIBLE_DEVICES=0 lets Mesa's llvmpipe stand in for a real one."""

import sys

from transcriptor import core, graphics

folder = core.locate_model("tiny") or core.download_model("tiny")
print(graphics.self_test(folder, "cpu"))
chip = graphics.chip()
if chip is None:
    sys.exit("No graphics chip was found" if "--chip" in sys.argv else 0)
try:
    print(graphics.self_test(folder, chip.number))
except graphics.GraphicsError as exc:
    print(f"{chip.name}: {exc}")
    sys.exit("--chip" in sys.argv)
