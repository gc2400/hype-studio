"""Show highlights (6 Dec 2026) – installed to /opt/hype by the updater.

After a live show, Studio suggests short moments from the show's TV recording (Library → Recordings → Highlights) and
renders each one, on request, as an upright Reels / TikTok / Shorts clip (1080 x 1920) with template B "Bold type"
(the design chat's renderer + assets in /srv/hype-data/highlight-template/).

Where the moments come from:
  - a premiere: a song from NEW that played during the show (a music video -> "wide")
  - a guest talking: the engine's guest lip-sync measurements (only made while a guest talks)
  - the camera on screen: the scene log (/var/lib/hype/scene_log.jsonl, from 6 Dec on)
  - the loudest / liveliest 15 s of the show (energy peaks in the recording's sound)
Everything per recording in /srv/hype-data/highlights/<recording name>/: moments.json + the rendered clips.
Rendering runs one at a time in the background, capped (2 CPU cores, nice): the radio and TV never notice it.
"""
import os, re, json, time, uuid, sqlite3, threading, subprocess, logging, collections

log = logging.getLogger("highlights")
REC_DIR = "/srv/hype/music/RECORDINGS"
OUT_DIR = "/srv/hype-data/highlights"
TPL = "/srv/hype-data/highlight-template/hype_highlight.py"
SCENE_LOG = "/var/lib/hype/scene_log.jsonl"
GUESTS = "/var/lib/hype/guests.json"
LIB = "/srv/hype-data/library.db"
CAM_SCENES = re.compile(r"^(CAM |VID |M \d)")
QUEUE = collections.deque(); BUSY = {"id": None}; LOCK = threading.Lock()


def safe_name(n):
    n = os.path.basename(n or "")
    return n if re.fullmatch(r"[0-9A-Za-z _.\-()&'+]+\.mp4", n) and os.path.isfile(os.path.join(REC_DIR, n)) else None

def rec_dir(rec):
    d = os.path.join(OUT_DIR, os.path.splitext(rec)[0]); os.makedirs(d, exist_ok=True); return d

def load(rec):
    try: return json.load(open(os.path.join(rec_dir(rec), "moments.json")))
    except Exception: return {"moments": [], "found": None}

def save(rec, d):
    p = os.path.join(rec_dir(rec), "moments.json"); tmp = p + ".tmp"
    json.dump(d, open(tmp, "w")); os.replace(tmp, p)

def probe_dur(f):
    try: return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f],
                                     capture_output=True, text=True, timeout=30).stdout.strip())
    except Exception: return 0.0

def show_of(rec):
    m = re.match(r"\d{4}-\d{2}-\d{2} \d{4} (.+)\.mp4$", rec)
    return (m.group(1).replace("_", " ") if m else "Hype Radio").replace(" LIVE", "").strip()

def recordings():
    """The TV recordings (mp4), newest first, with how many moments / clips each has."""
    out = []
    try: names = sorted((n for n in os.listdir(REC_DIR) if n.endswith(".mp4")), reverse=True)
    except OSError: names = []
    for n in names[:40]:
        d = load(n); ms = d.get("moments") or []
        out.append({"rec": n, "show": show_of(n), "size": os.path.getsize(os.path.join(REC_DIR, n)), "found": d.get("found"),
                    "moments": len(ms), "clips": sum(1 for m in ms if m.get("clip"))})
    return out

# ---------------- finding moments ----------------
def energy(f, dur):
    """1 value per second: the loudness of the recording's sound (dB), read at 8 kHz mono (fast)."""
    import numpy as np
    pcm = subprocess.run(["nice", "-n", "15", "ffmpeg", "-v", "error", "-i", f, "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                         capture_output=True, timeout=900).stdout
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
    n = len(x) // 8000
    if not n: return []
    r = np.sqrt((x[:n * 8000].reshape(n, 8000) ** 2).mean(1)) + 1e-9
    return list(20 * np.log10(r))

def find(rec):
    """Suggest moments for one recording (replaces earlier suggestions that were not rendered)."""
    f = os.path.join(REC_DIR, rec); dur = probe_dur(f)
    if dur < 60: return {"ok": False, "error": "this recording is too short"}
    t0 = os.path.getmtime(f) - dur          # when the recording started (it was written up to its end)
    show = show_of(rec); cands = []
    def add(at, case, kind, cap, sub="", song="", guest="", score=0.0, length=15.0):
        at = max(2.0, min(dur - length - 1, at))
        if any(abs(at - c["start"]) < 40 for c in cands): return
        cands.append({"id": uuid.uuid4().hex[:8], "start": round(at, 1), "dur": length, "case": case, "kind": kind, "show": show,
                      "cap": cap, "sub": sub, "song": song, "guest": guest, "score": score})
    # what played when (the as-run log)
    try:
        c = sqlite3.connect("file:%s?mode=ro" % LIB, uri=True)
        played = c.execute("SELECT started, artist, title, folder, mode, scene FROM asrun WHERE started BETWEEN ? AND ? ORDER BY started",
                           (t0 - 600, t0 + dur)).fetchall()
    except Exception: played = []
    def song_at(t):
        cur = None
        for p in played:
            if p[0] <= t: cur = p
            else: break
        return cur
    def song_txt(p): return "%s – %s" % (p[2], p[1]) if p and p[1] and p[2] else ""
    # the camera on screen (scene log, from 6 Dec on)
    scenes = []
    try:
        for ln in open(SCENE_LOG):
            d = json.loads(ln)
            if t0 - 3600 <= d["t"] <= t0 + dur: scenes.append((d["t"], d["scene"]))
    except Exception: pass
    def scene_at(t):
        cur = None
        for s_ in scenes:
            if s_[0] <= t: cur = s_[1]
            else: break
        return cur
    def case_at(rt):
        sc = scene_at(t0 + rt)
        if sc: return "cam" if CAM_SCENES.match(sc) and not sc.startswith(("VID", "M ")) else "wide"
        p = song_at(t0 + rt)
        return "wide" if p and (p[4] or "") in ("clip", "pair", "jingle-video") else "cam"
    # 1. premieres: new songs (folder NEW) that played during the show
    for p in played:
        rt = p[0] - t0
        if 0 < rt < dur - 30 and (p[3] or "").upper().startswith("NEW") and (p[4] or "") != "jingle":
            artist = (p[1] or "").split(" x ")[0].strip()
            add(rt + 25, "wide", "premiere", "New music from *%s*" % artist if artist else "New *music*", "Premiere on %s" % show, song_txt(p), score=3)
    # 2. a guest talking (the engine measures their lip sync only while they talk)
    try: gnames = {k: v.get("name") for k, v in json.load(open(GUESTS)).get("guests", {}).items()}
    except Exception: gnames = {}
    try:
        since = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)); until = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0 + dur))
        jl = subprocess.run(["journalctl", "-u", "hype-engine", "--since", since, "--until", until, "--no-pager", "-o", "cat"],
                            capture_output=True, text=True, timeout=30).stdout
        talks = collections.defaultdict(list)
        for ln in jl.splitlines():
            m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ guest (\S+) lip sync measured", ln)
            if m: talks[m.group(2)].append(time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")) - t0)
        for slot, ts in talks.items():
            nm = gnames.get(slot) or "our guest"
            for rt in ts[:3]: add(rt - 8, case_at(rt), "guest", "%s *live* in the studio" % nm, show, "", nm, score=2.5)
    except Exception as e: log.warning("highlights: guests: %s", e)
    # 3. the camera on screen for a while (host talking)
    for i, (t, sc) in enumerate(scenes):
        nxt = scenes[i + 1][0] if i + 1 < len(scenes) else t0 + dur
        if CAM_SCENES.match(sc) and sc.startswith("CAM") and nxt - t >= 20 and 0 < t - t0 < dur - 20:
            add(t - t0 + 3, "cam", "camera", "Live from the Hype *studio*", "Every week on %s" % show, score=1.5)
    # 4. the liveliest moments: loud and moving (energy peaks in 15 s windows)
    try:
        import numpy as np
        e = np.array(energy(f, dur))
        if len(e) > 60:
            w = 15; s = np.convolve(e, np.ones(w) / w, mode="valid"); v = np.array([e[i:i + w].std() for i in range(len(s))])
            sc_ = (s - s.mean()) / (s.std() + 1e-6) + 0.5 * (v - v.mean()) / (v.std() + 1e-6)
            picked = 0
            for i in np.argsort(-sc_):
                if picked >= 4: break
                rt = float(i)
                if any(abs(rt - c["start"]) < 90 for c in cands): continue
                p = song_at(t0 + rt + 7)
                add(rt, case_at(rt + 7), "peak", "%s *vibes*" % show, "Live on Hype Radio TV", song_txt(p) if case_at(rt + 7) == "wide" else "", score=1.0 + float(sc_[i]) / 10)
                picked += 1
    except Exception as e: log.warning("highlights: energy: %s", e)
    cands.sort(key=lambda c: c["start"])
    d = load(rec); keep = [m for m in d.get("moments", []) if m.get("clip")]       # rendered ones stay
    d = {"found": time.time(), "dur": dur, "t0": t0, "moments": keep + [c for c in cands if not any(abs(c["start"] - k["start"]) < 20 for k in keep)]}
    for m in d["moments"]: thumb(rec, m)
    save(rec, d)
    log.info("highlights: %d moments in %s", len(d["moments"]), rec)
    return {"ok": True, "moments": len(d["moments"])}

def thumb(rec, m):
    """A small picture of the moment (for the list)."""
    p = os.path.join(rec_dir(rec), "%s.jpg" % m["id"])
    if not os.path.exists(p):
        subprocess.run(["nice", "-n", "15", "ffmpeg", "-v", "error", "-y", "-ss", str(m["start"] + m["dur"] / 2), "-i", os.path.join(REC_DIR, rec),
                        "-frames:v", "1", "-vf", "scale=480:-2", p], capture_output=True, timeout=60)

# ---------------- editing + rendering ----------------
FIELDS = ("start", "dur", "case", "show", "cap", "sub", "song", "guest", "live")
def update(rec, mid, vals):
    d = load(rec); m = next((x for x in d["moments"] if x["id"] == mid), None)
    if not m: return {"ok": False, "error": "not found"}
    for k in FIELDS:
        if k not in vals: continue
        v = vals[k]
        if k in ("start", "dur"): v = round(max(0.0, float(v)), 1)
        if k == "dur": v = max(5.0, min(60.0, v))
        if k == "case" and v not in ("cam", "wide"): continue
        if k == "live": v = bool(v)
        if k in ("show", "cap", "sub", "song", "guest"): v = str(v)[:60]
        if k in ("start", "dur", "case") and m.get(k) != v:
            try: os.remove(os.path.join(rec_dir(rec), "%s.jpg" % mid))
            except OSError: pass
        m[k] = v
    m["edited"] = time.time(); thumb(rec, m); save(rec, d)
    return {"ok": True, "moment": m}

def delete(rec, mid):
    d = load(rec); d["moments"] = [x for x in d["moments"] if x["id"] != mid]; save(rec, d)
    for ext in (".jpg", ".mp4"):
        try: os.remove(os.path.join(rec_dir(rec), mid + ext))
        except OSError: pass
    return {"ok": True}

def render(rec, mid):
    with LOCK:
        if (rec, mid) not in QUEUE and BUSY["id"] != (rec, mid): QUEUE.append((rec, mid))
    d = load(rec)
    for m in d["moments"]:
        if m["id"] == mid: m["state"] = "queued"
    save(rec, d)
    return {"ok": True, "queued": len(QUEUE)}

def worker():
    while True:
        try:
            with LOCK: job = QUEUE.popleft() if QUEUE else None
            if not job: time.sleep(2); continue
            rec, mid = job; BUSY["id"] = job
            d = load(rec); m = next((x for x in d["moments"] if x["id"] == mid), None)
            if not m: continue
            m["state"] = "rendering"; save(rec, d)
            out = os.path.join(rec_dir(rec), mid + ".mp4"); tmp = out + ".part.mp4"
            cmd = ["systemd-run", "--scope", "-q", "-p", "CPUQuota=200%", "nice", "-n", "15", "python3", TPL, "--in", os.path.join(REC_DIR, rec),
                   "--start", str(m["start"]), "--dur", str(m["dur"]), "--case", m["case"], "--show", m.get("show") or "", "--cap", m.get("cap") or "",
                   "--sub", m.get("sub") or "", "--song", m.get("song") or "", "--guest", m.get("guest") or "", "--station", "radio",
                   "--live", "1" if m.get("live", True) else "0", "--out", tmp]
            t_ = time.time(); r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
            d = load(rec); m = next((x for x in d["moments"] if x["id"] == mid), None)
            if r.returncode == 0 and os.path.exists(tmp):
                os.replace(tmp, out)
                if m: m.update(state="done", clip=mid + ".mp4", rendered=time.time())
                log.info("highlights: clip %s/%s rendered in %d s", rec, mid, time.time() - t_)
            else:
                if m: m.update(state="error", error=(r.stderr or "")[-200:])
                log.warning("highlights: render %s/%s failed: %s", rec, mid, (r.stderr or "")[-300:])
            if m: save(rec, d)
        except Exception as e: log.warning("highlights worker: %s", e); time.sleep(5)
        finally: BUSY["id"] = None

def file_path(rec, f):
    """A clip or picture of a recording's highlights (only names it made itself)."""
    rec = safe_name(rec); f = os.path.basename(f or "")
    if not rec or not re.fullmatch(r"[0-9a-f]{8}\.(mp4|jpg)", f): return None
    p = os.path.join(OUT_DIR, os.path.splitext(rec)[0], f)
    return p if os.path.isfile(p) else None

def scene_logged(scene):
    """Called by the engine on every scene switch: the camera moments come from this log."""
    try:
        with open(SCENE_LOG, "a") as fh: fh.write(json.dumps({"t": round(time.time(), 2), "scene": scene}) + "\n")
    except Exception: pass

def start():
    threading.Thread(target=worker, daemon=True, name="highlights").start()
