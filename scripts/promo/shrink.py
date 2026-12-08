"""Make a lighter copy of the film for the README (GitHub accepts videos up to 10 MB there).

    python scripts/promo/shrink.py film.mp4 film-readme.mp4 [crf]

Keeps 1080p, halves the frame rate to 30 fps and compresses harder; the sound is re-encoded at 128 kb/s.
"""

import sys

import av


def shrink(src, dst, crf=26):
    inp = av.open(src)
    out = av.open(dst, "w")
    vin = inp.streams.video[0]
    v = out.add_stream("libx264", rate=30)
    v.width, v.height, v.pix_fmt = vin.width, vin.height, "yuv420p"
    v.options = {"crf": str(crf), "preset": "slow", "tune": "animation", "movflags": "+faststart"}
    a = out.add_stream("aac", rate=48000)
    a.bit_rate = 128000
    a.layout = "stereo"
    n = 0
    for frame in inp.decode(vin):
        if n % 2 == 0:
            img = av.VideoFrame.from_ndarray(frame.to_ndarray(format="rgb24"), format="rgb24")
            for packet in v.encode(img):
                out.mux(packet)
        n += 1
    for packet in v.encode():
        out.mux(packet)
    inp.close()
    inp = av.open(src)
    resampler = av.AudioResampler(format="fltp", layout="stereo", rate=48000)
    done = 0
    for frame in inp.decode(inp.streams.audio[0]):
        for f in resampler.resample(frame):
            f.pts = done
            done += f.samples
            for packet in a.encode(f):
                out.mux(packet)
    for packet in a.encode():
        out.mux(packet)
    out.close()


if __name__ == "__main__":
    shrink(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 26)
