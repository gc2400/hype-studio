#!/usr/bin/env python3
"""Paired-video check (1 Dec): records the TV program (what viewers get) around the next paired song – from ~25 s before it
starts until ~35 s after it ends – and tells where the TV sound is in each song, second by second. A smooth handover = the
position runs on 1:1; a jump forward = sound skipped, back = sound repeated. Also: holes in the sound.
Output: /root/tvh/paircap/report.txt"""
import os; os.environ["OMP_NUM_THREADS"] = "1"
import json, time, sqlite3, subprocess, urllib.request, numpy as np
D = "/root/tvh/paircap/"; os.makedirs(D, exist_ok=True); SR = 8000; ROOT = "/srv/hype/"
def st(): return json.load(urllib.request.urlopen("http://127.0.0.1:8090/state", timeout=5))
def log(s): open(D + "report.txt", "a").write(s + "\n")
c = sqlite3.connect("file:/srv/hype-data/library.db?mode=ro", uri=True)
# 1. wait until the paired song is next and the current song has < 25 s to go
while True:
    d = st(); n = d["now"]; up = d.get("upcoming") or []
    nxt = next((x for x in up if x.get("mode") not in ("jingle",)), None) if up else None
    if up and up[0].get("mode") == "pair":
        left = (n.get("duration") or 0) - (time.time() - n["started"]) - (n.get("cue_start") or 0)
        if left < 25: break
    time.sleep(2)
pair = up[0]; prev = n
log("%s  recording: %s  ->  %s" % (time.strftime("%H:%M:%S"), prev.get("title"), pair.get("title")))
t_rec = time.time()
rec = subprocess.Popen(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", "rtmp://127.0.0.1/live/program", "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", D + "prog.raw"])
# 2. keep going until 35 s after the song AFTER the pair started
songs = [prev]; seen = {prev.get("path")}
while True:
    time.sleep(1)
    try: d = st(); n = d["now"]
    except Exception: continue
    if n.get("path") and n["path"] not in seen: seen.add(n["path"]); songs.append(n)
    if len(songs) >= 3 and time.time() - songs[-1]["started"] > 35: break
    if time.time() - t_rec > 900: break
rec.terminate(); rec.wait()
json.dump({"t_rec": t_rec, "songs": songs}, open(D + "meta.json", "w"), default=str)
a = np.fromfile(D + "prog.raw", dtype=np.int16).astype(np.float32)
log("recorded %.0f s; songs: %s" % (len(a) / SR, " | ".join("%s (%s) at %+.1f s" % (s.get("title"), s.get("mode"), s["started"] - t_rec) for s in songs)))
# 3. holes: 10 ms blocks of digital silence
z = 0; holes = []
for i in range(0, len(a) - 80, 80):
    if np.max(np.abs(a[i:i + 80])) < 2: z += 1
    else:
        if 2 <= z <= 100: holes.append((i / SR, z * 10))
        z = 0
log("holes: %s" % (", ".join("%.1f s (%d ms)" % h for h in holes) or "none"))
# 4. where is the TV sound, per second, in each song's audio (and in the paired clip's own sound)
def pcm(f, ss, t):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", "%.3f" % max(0, ss), "-i", f, "-t", str(t), "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"], capture_output=True)
    return np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32)
srcs = []
for s in songs:
    srcs.append((s.get("title")[:22], ROOT + s["path"], s))
    if s.get("mode") == "pair":
        cp = c.execute("SELECT clip_path FROM items WHERE path=?", (s["path"],)).fetchone()
        if cp and cp[0]: srcs.append((s.get("title")[:16] + " CLIP", os.path.join(ROOT, cp[0]), s))
cache = {}
for name, f, s in srcs:
    cache[name] = (0.0, pcm(f, 0, 900), s)
def xcorr(x, seg):
    n_ = 1 << int(np.ceil(np.log2(len(x) + len(seg))))
    cc = np.fft.irfft(np.fft.rfft(x, n_) * np.conj(np.fft.rfft(seg, n_)), n_)[: len(x) - len(seg) + 1]
    k = int(np.argmax(cc)); e = np.sqrt(np.sum(x[k:k + len(seg)] ** 2)) + 1e-9
    return k, float(cc[k] / (np.linalg.norm(seg) * e))
# song time of each source at recording time w:  pos = w + off[name]  (songs: from the engine's start; the clip: measured)
off = {}
for name, (_, x, s) in cache.items():
    off[name] = (s.get("cue_start") or 0) - (s["started"] - t_rec)
    if name.endswith("CLIP"):
        w = s["started"] - t_rec + 40; seg = a[int(w * SR): int((w + 4) * SR)]; seg = seg - seg.mean()
        k, m = xcorr(x, seg); off[name] = k / SR - w; log("clip offset found (match %.2f)" % m)
log("\n  rec s | best match: source @ position (match)   [jump = position change minus time passed]")
last = None
for w in np.arange(0, len(a) / SR - 1.0, 0.5):
    seg = a[int(w * SR): int((w + 1.0) * SR)]; seg = seg - seg.mean()
    if np.std(seg) < 30: log("%7.1f | quiet" % w); continue
    best = None
    for name, (_, x, s_) in cache.items():
        e0 = w + off[name] - 8
        if e0 + 16 < 0: continue
        lo = int(max(0, e0) * SR); xx = x[lo: lo + 17 * SR]
        if len(xx) < len(seg): continue
        k, m = xcorr(xx, seg)
        if best is None or m > best[2]: best = (name, lo / SR + k / SR, m)
    if best is None: log("%7.1f | no source" % w); continue
    j = ""
    if last and best[0] == last[0] and best[2] > 0.5 and last[2] > 0.5:
        dj = (best[1] - last[1]) - (w - last[3])
        if abs(dj) > 0.03: j = "  JUMP %+.0f ms" % (dj * 1000)
    if last and best[0] != last[0]: j = "  <- switched source"
    log("%7.1f | %-28s @ %7.2f s (%.2f)%s" % (w, best[0], best[1], best[2], j))
    last = (best[0], best[1], best[2], w)
log("done %s" % time.strftime("%H:%M:%S"))
