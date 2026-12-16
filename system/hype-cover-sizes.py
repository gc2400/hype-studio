#!/usr/bin/env python3
"""Small versions of the song covers for the website (16 Dec 2026, asked by the website chat).

/srv/hype-data/covers/<id>.jpg (full size, 30-650 KB) -> /srv/hype-data/covers/s/<w>/<id>.webp + .jpg for w = 160, 320, 512.
nginx sends one of these for /cover/<id>.jpg?w=<n> (WebP when the browser accepts it), else the full cover.
A size is made again when its original is newer (a cover fixed in Hype Live keeps its id), and removed when the original is gone.
Runs from hype-cover-sizes.timer (low priority, capped)."""
import os, re, sys, time
from PIL import Image

SRC = "/srv/hype-data/covers"; OUT = os.path.join(SRC, "s"); SIZES = (160, 320, 512)
ID = re.compile(r"^[0-9a-f]{16}\.jpg$")

def make(src, cid, mt):
    im = None
    for w in SIZES:
        d = os.path.join(OUT, str(w)); os.makedirs(d, exist_ok=True)
        for ext in ("webp", "jpg"):
            dst = os.path.join(d, "%s.%s" % (cid, ext))
            try:
                if os.path.getmtime(dst) >= mt: continue
            except OSError: pass
            if im is None:
                im = Image.open(src); im.draft("RGB", (512, 512)); im = im.convert("RGB")   # draft: the JPEG is decoded at a smaller scale (fast)
            sm = im
            if im.width > w: sm = im.resize((w, max(1, round(im.height * w / im.width))), Image.LANCZOS)
            tmp = dst + ".tmp"
            if ext == "webp": sm.save(tmp, "WEBP", quality=80, method=4)
            else: sm.save(tmp, "JPEG", quality=80, progressive=True)
            os.replace(tmp, dst); os.utime(dst, (mt, mt))   # same time as the original: redone only when the original changes
    return im is not None

def main():
    made = 0; t0 = time.time(); ids = set()
    for n in os.listdir(SRC):
        if not ID.match(n): continue
        cid = n[:-4]; ids.add(cid); src = os.path.join(SRC, n)
        try:
            if make(src, cid, os.path.getmtime(src)): made += 1
        except Exception as e: print("cover %s: %s" % (cid, e), file=sys.stderr)
    gone = 0
    for w in SIZES:
        d = os.path.join(OUT, str(w))
        if not os.path.isdir(d): continue
        for n in os.listdir(d):
            if n.endswith(".tmp") or n.rsplit(".", 1)[0] not in ids:
                try: os.remove(os.path.join(d, n)); gone += 1
                except OSError: pass
    if made or gone: print("covers: %d made, %d old removed, %d total, %.0f s" % (made, gone, len(ids), time.time() - t0))

if __name__ == "__main__": main()
