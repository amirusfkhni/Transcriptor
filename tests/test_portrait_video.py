"""Videos filmed with the phone upright keep a landscape picture and a note to turn it."""

import struct

import pytest

from transcriptor import video

av = pytest.importorskip("av")


def test_an_upright_phone_video_stays_upright(tmp_path, qapp):
    import numpy as np
    src, out = tmp_path / "phone.mp4", tmp_path / "out.mp4"
    with av.open(str(src), "w") as c:
        s = c.add_stream("mpeg4", rate=10)
        s.width, s.height, s.pix_fmt = 320, 160, "yuv420p"
        picture = np.zeros((160, 320, 3), np.uint8)
        picture[:80, :80] = 255                                    # stored: top left
        for _ in range(10):
            c.mux(s.encode(av.VideoFrame.from_ndarray(picture, format="rgb24")))
        c.mux(s.encode(None))
    data = bytearray(src.read_bytes())
    at = data.index(b"tkhd") + 4 + 40                              # its matrix: turn a quarter clockwise
    data[at:at + 36] = struct.pack(">9i", 0, 0x10000, 0, -0x10000, 0, 0, 0, 0, 0x40000000)
    src.write_bytes(data)
    video.burn(src, [(0.0, 0.3, "Hi")], out)
    with av.open(str(out)) as c:
        frames = [f.to_ndarray(format="rgb24") for f in c.decode(video=0)]
    assert frames[-1].shape[:2] == (320, 160)
    assert frames[-1][20:60, 100:150].mean() > 200                 # shown: top right
    assert frames[-1][20:60, 10:60].mean() < 40 and frames[-1][260:300].mean() < 40
