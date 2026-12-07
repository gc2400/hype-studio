#!/usr/bin/env python3
"""TV sync check for one music video (6 Dec): the TV program vs the song's own files.
Run by the engine as a separate, low-priority process (numpy work never blocks the engine):
    python3 synccorr.py '{"song": "/srv/hype/...mp4", "tv": "/srv/hype-data/tv/x.mkv", "pos": 23.4}'
pos = where the engine thinks the song is (seconds in the file) at the moment the capture starts.
Prints one JSON line: {"ms": picture minus sound in ms (> 0: picture ahead = sound behind), "ok": confident, ...}"""
import sys, json, time, subprocess, os
import numpy as np
SR = 8000; TMP = "/tmp/synccorr_prog.mkv"; PROGRAM = "rtmp://127.0.0.1/live/program"

def pcm(f, ss, t):
    a = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", "%.3f" % ss, "-i", f, "-t", str(t), "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    return np.frombuffer(subprocess.run(a, capture_output=True, timeout=30).stdout, dtype=np.int16).astype(np.float32)

def frames(f, ss, t, fps, w=96, h=54, fit=None):
    # only the middle of the picture (7 Dec): the TV's overlays – show name, clock, logo, the scrolling ticker at the bottom –
    # made whole-frame matches fail (42 songs "not measurable" in one evening); the music video fills the frame, so the
    # same crop of the TV copy is the same part of the video
    a = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", "%.3f" % ss, "-i", f, "-t", str(t), "-vf",
         "fps=%s,%scrop=iw*0.62:ih*0.56:iw*0.19:ih*0.2,scale=%d:%d,format=gray" % (fps, (fit + ",") if fit else "", w, h), "-f", "rawvideo", "-"]
    b = np.frombuffer(subprocess.run(a, capture_output=True, timeout=30).stdout, dtype=np.uint8)
    n = len(b) // (w * h)
    if not n: return np.zeros((0, w * h), np.float32)
    x = b[:n * w * h].reshape(n, w * h).astype(np.float32)
    x = x - x.mean(axis=1, keepdims=True); s = np.linalg.norm(x, axis=1, keepdims=True) + 1e-6
    return x / s

FIT = None
def fit_of(tv):
    """The part of the 16:9 TV picture that the video fills (a 4:3 or 3:2 video gets bars at the sides, a wider one top + bottom)."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,sample_aspect_ratio", "-of", "json", tv], capture_output=True, text=True, timeout=20)
        st = json.loads(r.stdout)["streams"][0]; ar = st["width"] / st["height"]
        sar = st.get("sample_aspect_ratio") or "1:1"
        if ":" in sar and sar not in ("0:1", "1:1"): a_, b_ = sar.split(":"); ar *= float(a_) / float(b_)
    except Exception: return None
    if abs(ar - 16 / 9) < 0.02: return None
    return ("crop=ih*%.5f:ih:(iw-ih*%.5f)/2:0" % (ar, ar)) if ar < 16 / 9 else ("crop=iw:iw/%.5f:0:(ih-iw/%.5f)/2" % (ar, ar))

def window(song, tv, E, off):
    """One 3-s window of the capture starting at `off` s; E = the song's position at the capture's start (engine clock)."""
    seg = pcm(TMP, off, 3.0)
    if len(seg) < SR * 2: return None
    seg = seg - seg.mean(); w0 = max(0.0, E + off - 4.0); ref = pcm(song, w0, 11.0)
    if len(ref) < len(seg): return None
    cc = np.correlate(ref, seg, mode="valid"); k = int(np.argmax(cc)); apos = w0 + k / SR
    a = float(cc[k] / (np.linalg.norm(seg) * np.linalg.norm(ref[k:k + len(seg)]) + 1e-9))
    P = frames(TMP, off, 2.0, 25, fit=FIT); T0 = max(0.0, apos - 1.5); T = frames(tv, T0, 4.0, 100)
    if not len(P) or not len(T): return None
    best = None
    for o in np.arange(-1.0, 1.0001, 0.01):
        idx = [int(round((apos + i / 25 + o - T0) * 100)) for i in range(len(P))]
        if min(idx) < 0 or max(idx) >= len(T): continue
        v = float(np.mean(np.sum(P * T[idx], axis=1)))
        if best is None or v > best[0]: best = (v, o)
    if not best: return None
    return {"ms": round(best[1] * 1000), "a": round(a, 2), "p": round(best[0], 2), "snd": round((apos - (E + off)) * 1000)}

def main():
    global FIT
    d = json.loads(sys.argv[1]); t_cap = time.time(); FIT = fit_of(d["tv"])
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", PROGRAM, "-t", "7", "-c", "copy", TMP], timeout=40)
    E = float(d["pos"])      # (the engine gives the position for the moment it starts this process: ffmpeg starts ~0.1 s later, within the search window)
    w = [window(d["song"], d["tv"], E, off) for off in (1.5, 3.8)]
    w = [x for x in w if x]
    good = [x for x in w if x["a"] >= 0.5 and x["p"] >= 0.8]
    ok = len(good) == 2 and abs(good[0]["ms"] - good[1]["ms"]) <= 50
    ms = round(sum(x["ms"] for x in good) / len(good)) if good else None
    try: os.unlink(TMP)
    except Exception: pass
    print(json.dumps({"ms": ms, "ok": ok, "w": w, "fit": FIT, "took": round(time.time() - t_cap, 1)}))

if __name__ == "__main__":
    main()
