#!/usr/bin/env python3
"""Hype Studio library indexer.
Scans /srv/hype (music, clips, jingles, ads), reads tags/duration/loudness, finds cue points,
pairs an audio song with a clip of the same name automatically, and writes a SQLite library + JSON/CSV reports."""
import os, re, sys, json, time, sqlite3, subprocess, difflib, csv, unicodedata
ROOT = os.environ.get("HYPE_ROOT", "/srv/hype")
DB = os.environ.get("HYPE_DB", "/srv/hype-data/library.db")
WEB = os.environ.get("HYPE_WEB", "/var/www/studio")
AUDIO_EXT = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".wma"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".m4v", ".webm", ".avi", ".mpg", ".mpeg", ".ts"}
SECTIONS = ("music", "clips", "jingles", "ads")
# Theme channels (Hype Latina, Hype Ambiente …) have their own library roots next to Hype Radio's: music-latina/, jingles-latina/ …
# Their songs are section music / jingles with station "latina" and the folder LATINA/<…> (so they never mix with Hype Radio's folders).
STATION_RE = __import__("re").compile(r"^(music|jingles)-([a-z][a-z0-9]{1,19})$")
def sections():
    out = list(SECTIONS)
    try: out += sorted(d for d in os.listdir(ROOT) if STATION_RE.match(d) and os.path.isdir(os.path.join(ROOT, d)))
    except OSError: pass
    return out
def split_path(rel):
    """path -> (section, folder, genre, station)."""
    parts = rel.split("/"); m = STATION_RE.match(parts[0]); inner = parts[1:-1]
    if m:
        sec, st = m.group(1), m.group(2)
        return sec, "/".join([st.upper()] + inner), (inner[0] if inner else st.upper()), st
    return parts[0], "/".join(inner), (inner[0] if inner else ""), ""

def db():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    c = sqlite3.connect(DB, timeout=30)
    try: c.execute("PRAGMA journal_mode=WAL")       # the engine reads while we write (WAL is kept in the file)
    except sqlite3.OperationalError as e: print("WAL:", e, flush=True)
    c.execute("""CREATE TABLE IF NOT EXISTS items(
      path TEXT PRIMARY KEY, section TEXT, folder TEXT, filename TEXT, size INT, mtime REAL,
      artist TEXT, title TEXT, duration REAL, has_video INT, has_audio INT, width INT, height INT,
      lufs REAL, peak REAL, cue_start REAL, cue_intro REAL, cue_mix REAL, cue_end REAL,
      mode TEXT, clip_path TEXT, clip_suggest TEXT, clip_score REAL,
      problem TEXT, indexed_at REAL, cues_edited INT DEFAULT 0, mode_set_by_user INT DEFAULT 0)""")
    cols = [r[1] for r in c.execute("PRAGMA table_info(items)")]
    if "tv_path" not in cols: c.execute("ALTER TABLE items ADD COLUMN tv_path TEXT")
    if "fp" not in cols: c.execute("ALTER TABLE items ADD COLUMN fp TEXT")
    if "genre" not in cols: c.execute("ALTER TABLE items ADD COLUMN genre TEXT")
    if "kf" not in cols: c.execute("ALTER TABLE items ADD COLUMN kf TEXT")
    if "station" not in cols: c.execute("ALTER TABLE items ADD COLUMN station TEXT DEFAULT ''")   # '' = Hype Radio, else a theme channel
    if "lmap" not in cols: c.execute("ALTER TABLE items ADD COLUMN lmap TEXT")   # loudness map: the loudest moment of every 0.5 s (for the AGC intro lift)
    if "align" not in cols: c.execute("ALTER TABLE items ADD COLUMN align TEXT")   # clip only: where its song starts in the video, found by comparing the sound
    if "fine" not in cols: c.execute("ALTER TABLE items ADD COLUMN fine TEXT")
    if "lead" not in cols: c.execute("ALTER TABLE items ADD COLUMN lead REAL")   # seconds of (near) digital silence at the very start of the file   # the same loudness measure every 0.1 s, for the first and last seconds (exact mix moments)
    if "added_at" not in cols:   # when the file first arrived (for "recently uploaded")
        c.execute("ALTER TABLE items ADD COLUMN added_at REAL"); c.execute("UPDATE items SET added_at=MIN(COALESCE(mtime, indexed_at), COALESCE(indexed_at, mtime))")
    if "cue_check" not in cols: c.execute("ALTER TABLE items ADD COLUMN cue_check INT DEFAULT 0")   # replaced by a file of another length while your own cue points were kept: check them
    c.execute("CREATE INDEX IF NOT EXISTS items_fp ON items(fp)")
    return c

def run(cmd, timeout=600):
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout)   # (ffmpeg may print non-UTF-8 names/tags)

def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\.(mp4|mov|mkv|m4v|webm|avi|mp3|m4a|wav|flac|aac|ogg)$", "", s)
    s = re.sub(r"[\(\[][^\)\]]*(official|video|oficial|clip|lyric|audio|visualizer|hd|4k|explicit|clean|remaster)[^\)\]]*[\)\]]", " ", s)
    s = re.sub(r"\b(official|music|video|oficial|videoclip|lyrics?|hd|4k|explicit|ft|feat|featuring|x)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())

def split_name(fn):
    base = os.path.splitext(fn)[0]
    base = re.sub(r"\s+[–—]\s+", " - ", base)     # 8 Dec: a long dash between artist and title counts too (Night Nurse kept its old tag title)
    # track numbers like "01. ", "03 - ", "07_" or "01 " – but never a name that starts with digits (50 Cent, 2Pac, 539, 21 Savage)
    base = re.sub(r"^(?:\d{1,3}\s*[._-]\s*|0\d\s+)(?=.+ - )", "", base)
    if " - " in base:
        a, t = base.split(" - ", 1)
        return a.strip(), t.strip()
    return "", base.strip()

JUNK = (r"official|video|vídeo|oficial|clip|videoclip|lyrics?|letra|audio|visuali[sz]er|hd|hq|4k|uhd|explicit|clean|dirty|radio edit|"
        r"prod\.?|prod by|produced by|dir\.?|directed by|shot by|music video|performance video|live session")
def tidy_name(fn):
    """Gianno's format: 'Artist x Artist x Featured - Title (Remix)': YouTube / download extras out, every artist (also ft. after
    the title) in front, separated with ' x '. Unsure (no ' - ') -> unchanged."""
    base, ext = os.path.splitext(fn)
    b = re.sub(r"\s+", " ", base.replace("_", " ")).strip()
    b = re.split(r"\s+(?:\||//|¦)\s+", b)[0]
    feats = []
    def br(m):
        inner = m.group(1).strip()
        mf = re.match(r"(?i)(?:feat\.?|ft\.?|featuring|with)\s+(.+)", inner)
        if mf: feats.append(mf.group(1)); return ""
        if re.search(r"(?i)\b(" + JUNK + r")\b", inner) or not inner: return ""
        return " " + m.group(0).strip()
    b = re.sub(r"\s*[\(\[]([^\)\]]*)[\)\]]", br, b).strip()
    if " - " not in b: return fn
    a, t = b.split(" - ", 1)
    m = re.search(r"(?i)\s+(?:feat\.?|ft\.?|featuring)\s+(.+?)(\s+[\(\[].*)?$", t)
    if m: feats.append(m.group(1)); t = t[:m.start()] + (m.group(2) or "")
    m = re.search(r"(?i)\s+(?:feat\.?|ft\.?|featuring|with)\s+(.+)$", a)
    if m: feats.insert(0, m.group(1)); a = a[:m.start()]
    t = re.sub(r"(?i)\s*\b(official\s+(music\s+)?video|video\s+oficial|official\s+audio|lyric\s+video|music\s+video)\b\s*$", "", t).strip(" -–")
    names, seen = [], set()
    for part in [a] + feats:
        for n in re.split(r"\s*,\s*|\s+&\s+|\s+[xX]\s+|\s+×\s+", part):
            n = n.strip(" -–")
            if n and n.lower() not in seen: seen.add(n.lower()); names.append(n)
    if not names or not t: return fn
    out = " x ".join(names) + " - " + re.sub(r"\s+", " ", t).strip()
    return re.sub(r'[/\\:*?"<>|]', "", out)[:180] + ext

def clean_title(t):
    t = re.sub(r"\s*[\(\[][^\)\]]*(official|video|oficial|clip|lyric|audio|visualizer|hd|4k)[^\)\]]*[\)\]]", "", t, flags=re.I)
    return t.strip() or t

def probe(path):
    r = run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path], 120)
    if r.returncode != 0:
        return None
    return json.loads(r.stdout)

def loudness_and_cues(path, duration):
    """EBU R128 integrated loudness + momentary curve -> cue points."""
    r = run(["nice", "-n", "15", "ffmpeg", "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0",
             "-af", "ebur128=peak=true:framelog=info", "-f", "null", "-"], max(900, int((duration or 0) * 0.5)))
    txt = r.stderr
    mom = []
    for m in re.finditer(r"t:\s*([\d.]+)\s+TARGET:[^M]*M:\s*(-?[\d.]+|-inf)", txt):
        v = m.group(2)
        mom.append((float(m.group(1)), -120.0 if v == "-inf" else float(v)))
    I = re.findall(r"I:\s*(-?[\d.]+) LUFS", txt)
    P = re.findall(r"Peak:\s*(-?[\d.]+|-inf) dBFS", txt)
    lufs = float(I[-1]) if I else None
    peak = None if not P or P[-1] == "-inf" else float(P[-1])
    cue_start = cue_end = cue_mix = None
    if mom and lufs is not None:
        loud = [t for t, v in mom if v > -45]
        if loud:
            cue_start = max(0.0, round(loud[0] - 0.4 - 0.1, 2))   # momentary window is 400 ms
            cue_end = round(min(duration or loud[-1], loud[-1] + 0.1), 2)
        # mix point: last moment the music is still near its normal level (integrated - 8 dB)
        strong = [t for t, v in mom if v > lufs - 8]
        if strong:
            mp = strong[-1]
            if cue_end and cue_end - mp > 20:   # long outro / spoken end: cap at 12 s before end
                mp = cue_end - 12
            cue_mix = round(max(cue_start or 0, mp), 2)
    return lufs, peak, cue_start, cue_mix, cue_end, loud_map(mom), fine_map(mom, cue_start, duration)

def fine_map(mom, cs=0.0, dur=None, t_off=0.0):
    """The momentary loudness every 0.1 s (whole dB) for the start (up to START + 25 s) and the last 30 s:
    {"h": [values from 0 s], "t0": start of the tail, "t": [values from t0]}. Value i = the 400 ms up to t0 + i/10."""
    if not mom: return None
    last = mom[-1][0] + t_off; dur = dur or last
    hend = min(dur, (cs or 0) + 25.0); t0 = round(max(0.0, dur - 30.0), 1)
    h = [-60] * (int(hend * 10) + 1); t = [-60] * (int((dur - t0) * 10) + 2)
    for tt, v in mom:
        tt += t_off; v = max(-60, int(round(v)))
        i = int(round(tt * 10))
        if i < len(h): h[i] = v
        j = int(round((tt - t0) * 10))
        if 0 <= j < len(t): t[j] = v
    return json.dumps({"h": h, "t0": t0, "t": t}, separators=(",", ":"))

def momentary(path, start, dur):
    r = run(["nice", "-n", "19", "ionice", "-c3", "ffmpeg", "-hide_banner", "-nostats", "-threads", "1", "-ss", str(start), "-t", str(dur), "-i", path, "-map", "0:a:0",
             "-af", "ebur128=framelog=info", "-f", "null", "-"], 120)
    return [(float(m.group(1)), -120.0 if m.group(2) == "-inf" else float(m.group(2)))
            for m in re.finditer(r"t:\s*([\d.]+)\s+TARGET:[^M]*M:\s*(-?[\d.]+|-inf)", r.stderr)]

def make_fine(c, budget=12.0):
    """Files measured before the 0.1 s map existed: read only their first and last seconds again (a fraction of a second each)."""
    t_end = time.time() + budget
    for p_, d_, cs in c.execute("""SELECT path, duration, COALESCE(cue_start, 0) FROM items WHERE section IN ('music','jingles','ads')
                                   AND problem IS NULL AND has_audio=1 AND duration > 1 AND fine IS NULL ORDER BY added_at DESC LIMIT 400""").fetchall():
        if time.time() > t_end: break
        f_ = os.path.join(ROOT, p_)
        try:
            hend = min(d_, cs + 25.0); t0 = max(0.0, d_ - 30.0)
            if t0 <= hend: mom = momentary(f_, 0, d_ + 1)
            else: mom = momentary(f_, 0, hend + 0.5) + [(t + t0, v) for t, v in momentary(f_, t0, d_ - t0 + 1)]
            fm = fine_map(mom, cs, d_)
        except Exception as e: print("fine:", p_, e, flush=True); fm = None
        c.execute("UPDATE items SET fine=? WHERE path=?", (fm or "-", p_)); c.commit()
        time.sleep(0.5)    # gently: the on-air sound and the TV encoders always come first

def lead_silence(path):
    """Seconds of silence (under -60 dBFS) at the very start of the file - sample-exact (the 0.4 s loudness window can't see it)."""
    r = run(["nice", "-n", "19", "ionice", "-c3", "ffmpeg", "-hide_banner", "-nostats", "-threads", "1", "-t", "12", "-i", path, "-map", "0:a:0",
             "-af", "silencedetect=n=-60dB:d=0.02", "-f", "null", "-"], 60)
    st = re.search(r"silence_start:\s*(-?[\d.]+)", r.stderr); en = re.search(r"silence_end:\s*([\d.]+)", r.stderr)
    if st and float(st.group(1)) <= 0.01: return round(float(en.group(1)), 3) if en else 12.0
    return 0.0

def make_lead(c, budget=15.0):
    """Every song / jingle: START never before its first sound. 26 Nov: Sade starts with 0.49 s of digital silence and its START
    was 0.0 (the automatic START sits 0.5 s before the first loudness reading) - with the old song just faded out that was a
    hole on air (~0.1-0.2 s of silence on TV at many song changes). Only silence is skipped, START only ever moves LATER, also your own
    (a START you set after an intro is already past the silence, so it stays); the video's timing follows START, so sync stays."""
    t_end = time.time() + budget
    for p_, cs, cm in c.execute("""SELECT path, COALESCE(cue_start, 0), cue_mix FROM items WHERE section IN ('music','jingles','ads')
                                    AND problem IS NULL AND has_audio=1 AND duration > 1 AND lead IS NULL ORDER BY added_at DESC LIMIT 400""").fetchall():
        if time.time() > t_end: break
        try: ld = lead_silence(os.path.join(ROOT, p_))
        except Exception as e: print("lead:", p_, e, flush=True); ld = 0.0
        c.execute("UPDATE items SET lead=? WHERE path=?", (ld, p_))
        new = round(ld - 0.02, 2)
        if ld < 12 and new > cs + 0.03 and (cm is None or new < cm - 2):
            c.execute("UPDATE items SET cue_start=? WHERE path=?", (new, p_)); print("START after the silence: %s %.2f -> %.2f" % (p_, cs, new), flush=True)
        c.commit()
        time.sleep(0.2)    # gently

def loud_map(mom):
    """The loudest momentary level of every 0.5 s of the file, as whole dB ("-24,-23,...")."""
    if not mom: return None
    out = [-60] * (int(mom[-1][0] * 2) + 1)
    for t, v in mom:
        i = int(t * 2); out[i] = max(out[i], max(-60, int(round(v))))
    return ",".join(map(str, out))

def make_lmaps(c, n=15):
    """Songs indexed before the loudness map existed: measure a few per round (low priority)."""
    for p_, d_ in c.execute("""SELECT path, duration FROM items WHERE section IN ('music','jingles','ads') AND problem IS NULL AND has_audio=1
                               AND lmap IS NULL ORDER BY added_at DESC LIMIT ?""", (n,)).fetchall():
        try: lm = loudness_and_cues(os.path.join(ROOT, p_), d_)[5]
        except Exception as e: print("lmap:", p_, e, flush=True); lm = None
        c.execute("UPDATE items SET lmap=? WHERE path=?", (lm or "-", p_)); c.commit()

def fingerprint(path, size):
    """Same song = same fingerprint, whatever its name or folder (size + first and last MB)."""
    import hashlib
    h = hashlib.sha1(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(1 << 20))
        if size > (2 << 20): f.seek(-(1 << 20), 2); h.update(f.read(1 << 20))
    return h.hexdigest()

def follow_move(c, rel, fp):
    """A file with this fingerprint was indexed under another path that no longer exists:
    it was moved or renamed -> keep its cue points, TV mode, clip link and play history."""
    for (old,) in c.execute("SELECT path FROM items WHERE fp=? AND path<>?", (fp, rel)).fetchall():
        if not os.path.exists(os.path.join(ROOT, old)):
            c.execute("DELETE FROM items WHERE path=?", (rel,))
            c.execute("UPDATE items SET path=? WHERE path=?", (rel, old))
            # renamed (e.g. by FTP): the shown artist / title follow the new file name, as with a new file ("Artist - Title" wins)
            fa, ft = split_name(os.path.basename(rel)); sec = rel.split("/")[0]
            if fa:
                c.execute("UPDATE items SET artist=?, title=? WHERE path=?", (fa, clean_title(ft), rel))
                # it had no artist before: now it has one -> the "no artist" problem goes and it plays again (22 Nov: STACEY x RAEY – Keda)
                c.execute("""UPDATE items SET problem=NULL, mode=COALESCE(mode, CASE WHEN has_video=1 THEN 'clip' ELSE 'audio' END)
                             WHERE path=? AND problem LIKE 'no artist%' AND section='music'""", (rel,))
            elif sec != "music": c.execute("UPDATE items SET artist='', title=? WHERE path=?", (clean_title(ft or os.path.splitext(os.path.basename(rel))[0]), rel))
            c.execute("UPDATE items SET clip_path=? WHERE clip_path=?", (rel, old))
            c.execute("UPDATE items SET clip_suggest=? WHERE clip_suggest=?", (rel, old))
            try: c.execute("UPDATE asrun SET path=? WHERE path=?", (rel, old))
            except sqlite3.OperationalError: pass
            # the theme channels' own databases follow the move too (their play history = their rotation, pads, playlists …)
            import glob
            for f_ in glob.glob("/srv/hype-data/chan_*.db"):
                try:
                    cc = sqlite3.connect(f_, timeout=30)
                    for sql in ("UPDATE asrun SET path=? WHERE path=?", "UPDATE pad_items SET path=? WHERE path=?", "UPDATE events SET ref=? WHERE ref=?",
                                "UPDATE playlist_sources SET ref=? WHERE kind='song' AND ref=?", "UPDATE clock_slots SET ref=? WHERE kind IN ('song','file','jingle','id') AND ref=?"):
                        try: cc.execute(sql, (rel, old))
                        except sqlite3.OperationalError: pass
                    cc.commit(); cc.close()
                except sqlite3.Error as e: print("move in", f_, e, flush=True)
            print("moved:", old, "->", rel, flush=True)
            return True
    return False

def why_broken(path, size):
    """Tell what's wrong: an upload that stopped halfway is the usual cause (the MP4 index is missing)."""
    try:
        import struct
        with open(path, "rb") as f:
            pos, atoms = 0, []
            while pos + 8 <= size and len(atoms) < 50:
                f.seek(pos); hd = f.read(16)
                sz, typ = struct.unpack(">I4s", hd[:8]); typ = typ.decode("latin-1")
                if sz == 1: sz = struct.unpack(">Q", hd[8:16])[0]
                if sz < 8: break
                atoms.append(typ)
                if pos + sz > size:
                    return "upload not complete (%d of %d MB) – upload it again" % (size // 1000000, (pos + sz) // 1000000)
                pos += sz
            if atoms and "moov" not in atoms and atoms[0] == "ftyp": return "upload not complete (video index missing) – upload it again"
    except Exception: pass
    return "broken file (cannot be read) – upload it again or export it again"

def truncated(path, size):
    """An MP4 / M4A / MOV whose data part goes past the end of the file: the upload stopped halfway, but the index is at the
    front, so it still LOOKS fine (19 Nov: such a song ended at once on air – 11 s silence). None = complete."""
    if not path.lower().endswith((".mp4", ".m4a", ".m4v", ".mov")): return None
    try:
        import struct
        with open(path, "rb") as f:
            pos, n = 0, 0
            while pos + 8 <= size and n < 50:
                f.seek(pos); hd = f.read(16); n += 1
                sz = struct.unpack(">I", hd[:4])[0]
                if sz == 1: sz = struct.unpack(">Q", hd[8:16])[0]
                if sz == 0: break                      # "to the end of the file"
                if sz < 8: break
                if pos + sz > size: return "upload not complete (%d of %d MB) – upload it again" % (size // 1000000, (pos + sz) // 1000000)
                pos += sz
    except Exception: pass
    return None

def index_file(c, path, st):
    rel = os.path.relpath(path, ROOT)
    parts = rel.split(os.sep)
    section, folder, genre, station = split_path(rel.replace(os.sep, "/"))
    fn = parts[-1]
    ext = os.path.splitext(fn)[1].lower()
    row = dict(path=rel, section=section, folder=folder, filename=fn, size=st.st_size, mtime=st.st_mtime,
               artist="", title="", duration=None, has_video=0, has_audio=0, width=None, height=None,
               lufs=None, peak=None, lmap=None, fine=None, lead=None, cue_start=None, cue_intro=None, cue_mix=None, cue_end=None,
               mode=None, problem=None, indexed_at=time.time(), tv_path=None, genre=genre, cues_edited=0, align=None, station=station)
    fp = fingerprint(path, st.st_size); row["fp"] = fp
    if not c.execute("SELECT 1 FROM items WHERE path=?", (rel,)).fetchone() and follow_move(c, rel, fp):
        c.execute("UPDATE items SET section=?, folder=?, genre=?, filename=?, size=?, mtime=?, station=? WHERE path=?",
                  (section, folder, genre, fn, st.st_size, st.st_mtime, station, rel))
        return
    info = probe(path)
    if not info:
        row["problem"] = why_broken(path, st.st_size)
        stem = os.path.splitext(fn)[0]; ar, _, ti = stem.partition(" - ")
        row["artist"], row["title"] = (ar.strip(), ti.strip()) if ti else ("", stem)   # so you can see WHICH file
    else:
        fmt = info.get("format", {})
        tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
        try: row["duration"] = round(float(fmt.get("duration", 0)), 2)
        except: pass
        for s in info.get("streams", []):
            if s.get("codec_type") == "audio": row["has_audio"] = 1
            if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic"):
                row["has_video"] = 1; row["width"] = s.get("width"); row["height"] = s.get("height")
        fa, ft = split_name(fn)
        if fa:   # Gianno's file names ("Artist - Title") are cleaner than the tags: they win
            row["artist"], row["title"] = fa, clean_title(ft)
        elif section != "music":   # jingles/ads: the FILE NAME is the name (their tags are often copied from another jingle)
            row["artist"], row["title"] = "", clean_title(ft or os.path.splitext(fn)[0])
        else:
            row["artist"] = (tags.get("artist") or tags.get("album_artist") or "").strip()
            row["title"] = clean_title((tags.get("title") or ft or "").strip())
        tr = truncated(path, st.st_size)
        if tr: row["problem"] = tr
        elif not row["has_audio"] and not folder.upper().startswith("SHOW-INTROS"):   # show intros are picture-only on purpose
            row["problem"] = "no sound in this file"
        elif (row["duration"] or 0) < 1:
            row["problem"] = "too short / empty"
        elif section in ("music", "jingles", "ads") or (section == "clips"):
            lufs, peak, cs, cm, ce, lm, fm = loudness_and_cues(path, row["duration"])
            row.update(lufs=lufs, peak=peak, cue_start=cs, cue_mix=cm, cue_end=ce, lmap=lm, fine=fm)
            if section in ("music", "jingles", "ads"):          # automatic START exactly at the first sound (never in the silence before it)
                try: ld = lead_silence(path)
                except Exception: ld = 0.0
                row["lead"] = ld
                new_s = round(ld - 0.02, 2)
                if ld < 12 and new_s > (cs or 0) + 0.03 and (cm is None or new_s < cm - 2): row["cue_start"] = new_s
        if section == "music" and not row["artist"] and not re.match(r"(?:[A-Z0-9_-]+/)?(?:MIXES|RECORDINGS)(?:/|$)", folder.upper()):   # a mix / recording needs no artist (15 Dec: on every station – LATINA/MIXES/… too)
            row["problem"] = row["problem"] or "no artist (name the file 'Artist - Title')"
    if section == "music" and not row["problem"]:
        row["mode"] = "clip" if row["has_video"] else "audio"
    try: old = c.execute("SELECT cues_edited, mode_set_by_user, mode, clip_path, cue_start, cue_intro, cue_mix, cue_end, duration, COALESCE(tempo_pending, 0) FROM items WHERE path=?", (rel,)).fetchone()
    except sqlite3.OperationalError:     # (before the engine added the tempo columns)
        old = c.execute("SELECT cues_edited, mode_set_by_user, mode, clip_path, cue_start, cue_intro, cue_mix, cue_end, duration, 0 FROM items WHERE path=?", (rel,)).fetchone()
    check = False
    if old:
        if old[0] == 1:  # keep hand-edited cue points (2 = imported from CLOSE: re-applied below)
            row.update(cue_start=old[4], cue_intro=old[5], cue_mix=old[6], cue_end=old[7], cues_edited=1); row["lead"] = None   # your own START: the silence check runs on it later (make_lead)
            nd, od = row.get("duration") or 0, old[8] or 0
            if nd and od and abs(nd - od) > 1.0 and not old[9]:     # (not after Library → Tempo: the engine moved the cues itself)
                # replaced by a version of another length: your cue points are kept, but may now sit in the wrong place
                check = True
                if row["cue_end"] and row["cue_end"] > nd: row["cue_end"] = nd
                if row["cue_mix"] and row["cue_mix"] > (row["cue_end"] or nd): row["cue_mix"] = row["cue_end"] or nd
                if row["cue_start"] and row["cue_start"] >= (row["cue_mix"] or nd): row["cue_start"] = 0.0
                print("check cues (new length %.1f s, was %.1f s): %s" % (nd, od, rel), flush=True)

    cols = ",".join(row.keys()); qs = ",".join("?" * len(row))
    upd = ",".join(f"{k}=excluded.{k}" for k in row.keys())
    c.execute(f"INSERT INTO items({cols}) VALUES({qs}) ON CONFLICT(path) DO UPDATE SET {upd}", list(row.values()))
    c.execute("UPDATE items SET added_at=? WHERE path=? AND added_at IS NULL", (time.time(), rel))
    if check: c.execute("UPDATE items SET cue_check=1 WHERE path=?", (rel,))
    if old and old[9]:
        try: c.execute("UPDATE items SET tempo_pending=0 WHERE path=?", (rel,))
        except sqlite3.OperationalError: pass
    if not row["problem"] and row.get("cues_edited") != 1:   # use its CLOSE cue points if we have them
        try:
            sys.path.insert(0, "/opt/hype"); import close_import
            close_import.db(); close_import.apply(c, rel)
        except Exception as e: print("close cues:", e, flush=True)

SCAN_FAIL = {}     # path -> (size, mtime) of a file that made index_file fail (tried again when it changes / after a restart)
TVDIR = os.environ.get("HYPE_TV", "/srv/hype-data/tv")
TV_V = 3   # v2 = re-encoded with a keyframe every 0.5 s, so a clip can start (in sync) at any moment, also during a mix
           # v3 = + the video's own sound (copied as it is): a PAIRED video plays its own sound on TV and now starts exactly
           #      on its START cue too (the original files have a keyframe only every ~5 s: paired videos started up to 5 s late)
LONG = 12 * 60     # longer than this = a mixtape / long video
TV_FAIL = {}       # path -> time of the last failed TV copy (try again after 6 h, never block the other files)
def tv_encode(src, tmp, dur=0, audio=True):
    if dur and dur > LONG:     # mixtape: picture copied as it is (starts at its beginning, so the keyframe steps don't matter)
        return run(["nice", "-n", "19", "ionice", "-c3", "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-map", "0:v:0", "-an", "-sn", "-dn",
                    "-c:v", "copy", "-f", "matroska", tmp], 1800)
    # the TV copy of a new / replaced / faster song: a hard cap (27 Nov: with a tempo copy at the same time the IDs over the intro
    # stuttered on TV). 7 Dec: 3 cores was still too much with three stations on air (ID over Deed 2: 12 dropouts on the TV sound
    # bus while a TV copy ran) -> 1.5 cores, 2 threads, and only on cores 4 + 5 (CPUs 4,5,10,11): the radio engines keep theirs
    return run(["systemd-run", "--scope", "--quiet", "-p", "CPUQuota=150%", "-p", "AllowedCPUs=4,5,10,11", "-p", "IOWeight=10",
                "nice", "-n", "19", "ionice", "-c3", "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-map", "0:v:0", *(["-map", "0:a:0?", "-c:a", "copy"] if audio else ["-an"]), "-sn", "-dn",
                "-vf", "scale='min(1920,iw)':-2:flags=bicubic", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                "-force_key_frames", "expr:gte(t,n_forced*0.5)", "-sc_threshold", "0", "-threads", "2", "-f", "matroska", tmp], max(2400, int((dur or 0) * 5)))

def strip_tv_sound(c, n=25):
    """TV copies of videos that are NOT paired: picture only (sound removed, stream copy, seconds each). OBS decodes a muted clip's
    sound too, and a clip starting a bit late made OBS's audio buffering jump to 960 ms -> the TV's sound ~1 s behind the picture
    for every song until OBS restarted (16 + 18 Nov: BOTZ, X (EQUIS)). The paired ones keep their sound (it plays on TV)."""
    paired = {r[0] for r in c.execute("SELECT clip_path FROM items WHERE mode='pair' AND clip_path IS NOT NULL")}
    try: soon = json.load(open("/var/lib/hype/upcoming.json"))
    except Exception: soon = []
    rank = {p_: i for i, p_ in enumerate(soon)}
    rows = [r for r in c.execute("SELECT path, tv_path FROM items WHERE has_video=1 AND tv_v=3 AND tv_path<>''") if r[0] not in paired and os.path.exists(r[1])]
    for path, tv in sorted(rows, key=lambda r: rank.get(r[0], 9999))[:n]:
        tmp = tv + ".strip.mkv"
        r = run(["nice", "-n", "19", "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", tv, "-map", "0:v:0", "-c", "copy", "-an", "-f", "matroska", tmp], 300)
        if r.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) > 10000:
            os.replace(tmp, tv); c.execute("UPDATE items SET tv_v=2 WHERE path=?", (path,)); c.commit()      # (same picture + keyframes: kf stays)
        else:
            try: os.remove(tmp)
            except OSError: pass

def make_tv_copies(c, upgrades=3):
    """TV copy of every video with short keyframe steps (+ its own sound, for when it is paired). New videos first,
    then older copies are upgraded a few per scan - the songs coming up next on air first."""
    import hashlib
    os.makedirs(TVDIR, exist_ok=True)
    if "tv_v" not in [r[1] for r in c.execute("PRAGMA table_info(items)")]: c.execute("ALTER TABLE items ADD COLUMN tv_v INT DEFAULT 1"); c.commit()
    new = [r[0] for r in c.execute("SELECT path FROM items WHERE has_video=1 AND problem IS NULL AND (tv_path IS NULL OR tv_path='')")]
    try: soon = json.load(open("/var/lib/hype/upcoming.json"))
    except Exception: soon = []
    rank = {p_: i for i, p_ in enumerate(soon)}
    paired = {r[0] for r in c.execute("SELECT clip_path FROM items WHERE mode='pair' AND clip_path IS NOT NULL")}
    # a v2 copy is all a normal video needs (the TV plays the radio under it): only PAIRED videos are redone with their own sound
    old = [r[0] for r in c.execute("SELECT path, COALESCE(tv_v,1) FROM items WHERE has_video=1 AND problem IS NULL AND tv_path<>'' AND COALESCE(tv_v,1)<?", (TV_V,))
           if r[1] < 2 or r[0] in paired]
    old = sorted(old, key=lambda p_: (p_ not in paired, rank.get(p_, 9999)))[:upgrades + (5 if any(p_ in paired for p_ in old) else 0)]   # paired videos first
    t_end = time.time() + 150      # max ~2.5 min of TV copies per scan, so new uploads are never stuck behind a big batch
    for path in new + old:
        if time.time() > t_end: break
        if time.time() - TV_FAIL.get(path, 0) < 6 * 3600: continue
        out = os.path.join(TVDIR, hashlib.sha1(path.encode()).hexdigest()[:16] + ".mkv"); tmp = out + ".part.mkv"
        dur = (c.execute("SELECT duration FROM items WHERE path=?", (path,)).fetchone() or [0])[0] or 0
        try: r = tv_encode(os.path.join(ROOT, path), tmp, dur, audio=path in paired)     # own sound ONLY for paired videos (see strip_tv_sound)
        except subprocess.TimeoutExpired:
            print("tv copy too slow, later again:", path, flush=True); TV_FAIL[path] = time.time()
            try: os.remove(tmp)
            except OSError: pass
            continue
        if r.returncode != 0: TV_FAIL[path] = time.time()
        if r.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) > 10000:
            os.replace(tmp, out); c.execute("UPDATE items SET tv_path=?, tv_v=?, kf=NULL WHERE path=?", (out, TV_V if path in paired else 2, path)); c.commit()
        else:
            print("tv copy failed:", path, (r.stderr or "")[-200:], flush=True)
            try: os.remove(tmp)
            except OSError: pass

def make_keyframes(c):
    """Keyframe times of every TV copy: the engine starts a clip exactly on a keyframe, so picture and radio stay in sync."""
    for path, tv in c.execute("SELECT path, tv_path FROM items WHERE tv_path IS NOT NULL AND tv_path<>'' AND (kf IS NULL OR kf='[]')").fetchall():
        if not os.path.exists(tv): continue
        r = run(["nice", "-n", "15", "ffprobe", "-v", "error", "-select_streams", "v:0", "-skip_frame", "nokey",
                 "-show_entries", "frame=pts_time", "-of", "csv=p=0", tv], 900)
        kf = sorted({round(float(x), 3) for x in re.findall(r"\d+\.\d+|\d+", r.stdout)})
        c.execute("UPDATE items SET kf=? WHERE path=?", (json.dumps(kf), path)); c.commit()

def suggest_pairs(c):
    """Automatic pairing: an audio-only song plays its clip on TV when /clips has a clip with the same name
    (artist + title; case, accents, "official video" etc. don't matter; word order neither). No manual choices."""
    keys = {}
    for p_, f_, a_, t_ in c.execute("SELECT path, filename, artist, title FROM items WHERE section='clips' AND problem IS NULL AND has_video=1"):
        for k in {norm((a_ + " " + t_) if a_ else os.path.splitext(f_)[0]), norm(os.path.splitext(f_)[0])}:
            if k:
                keys.setdefault(k, p_); keys.setdefault(" ".join(sorted(k.split())), p_)
    for path, artist, title, filename, m_, cp_, cs_, csc_, msu_ in c.execute("""SELECT path, artist, title, filename, mode, clip_path, clip_suggest, clip_score,
                                     mode_set_by_user FROM items WHERE section='music' AND has_video=0 AND problem IS NULL""").fetchall():
        k = norm(artist + " " + title) if artist else norm(os.path.splitext(filename)[0])
        clip = keys.get(k) or keys.get(" ".join(sorted(k.split())))
        if (m_, cp_, cs_, csc_, msu_ or 0) == ("pair" if clip else "audio", clip, None, None, 0): continue   # unchanged: no write (every 30 s)
        c.execute("UPDATE items SET mode=?, clip_path=?, clip_suggest=NULL, clip_score=NULL, mode_set_by_user=0 WHERE path=?",
                  ("pair" if clip else "audio", clip, path))

def tidy_on(c):
    try:
        r = c.execute("SELECT value FROM settings WHERE key='tidy_names'").fetchone()
        return True if not r else bool(json.loads(r[0]))
    except Exception: return True

def scan(full=False):
    c = db()
    seen = set(); n_new = 0
    for sec in sections():
        base = os.path.join(ROOT, sec)
        for dp, dn, fns in os.walk(base):
            for fn in fns:
                if fn.startswith("."): continue
                ext = os.path.splitext(fn)[1].lower()
                if ext not in AUDIO_EXT | VIDEO_EXT: continue
                p = os.path.join(dp, fn); rel = os.path.relpath(p, ROOT); seen.add(rel)
                try: st = os.stat(p)
                except FileNotFoundError: continue
                if time.time() - max(st.st_mtime, st.st_ctime) < 20 and rel not in FRESH: continue   # still uploading (FileZilla may keep the old file date: ctime shows the writing); a finished Library upload (FRESH) is complete
                if SCAN_FAIL.get(rel) == (st.st_size, st.st_mtime): continue      # failed before and unchanged: not again every 30 s
                try:
                    old = c.execute("SELECT size, mtime FROM items WHERE path=?", (rel,)).fetchone()
                    if old and not full and old[0] == st.st_size and abs(old[1] - st.st_mtime) < 1: continue
                    if not old and sec in ("music", "clips") and tidy_on(c):     # a new file: Gianno's name format first ("A x B - Title", no YouTube extras)
                        nn = tidy_name(fn)
                        if nn != fn and not os.path.exists(os.path.join(dp, nn)):
                            os.rename(p, os.path.join(dp, nn)); print("tidied:", repr(fn), "->", repr(nn), flush=True)
                            if rel in FRESH: FRESH.add(os.path.join(os.path.relpath(dp, ROOT), nn))      # (still complete under its new name)
                            try:
                                with open("/var/lib/hype/tidied.jsonl", "a") as f_: f_.write(json.dumps({"t": time.time(), "dir": os.path.relpath(dp, ROOT), "from": fn, "to": nn}) + "\n")
                            except Exception: pass
                            if rel in FRESH:                                       # 2 Dec: a finished upload is indexed under its new name right now
                                p = os.path.join(dp, nn); rel = os.path.relpath(p, ROOT); seen.add(rel); st = os.stat(p)
                            else: continue                                         # indexed under its new name on the next scan
                    index_file(c, p, st); n_new += 1; c.commit(); FRESH.discard(rel)
                except Exception as e:      # one bad file never stops the scan (and everything after it)
                    print("index error:", repr(rel), repr(e), flush=True); SCAN_FAIL[rel] = (st.st_size, st.st_mtime)
                    try:
                        c.rollback(); parts = rel.split(os.sep); sp_ = split_path(rel.replace(os.sep, "/"))
                        c.execute("""INSERT INTO items(path, section, folder, filename, size, mtime, problem, indexed_at, station) VALUES(?,?,?,?,?,?,?,?,?)
                                     ON CONFLICT(path) DO UPDATE SET size=excluded.size, mtime=excluded.mtime, problem=excluded.problem, indexed_at=excluded.indexed_at""",
                                  (rel, sp_[0], sp_[1], parts[-1], st.st_size, st.st_mtime, ("could not be read (%s) – upload it again" % str(e).encode("utf-8", "replace").decode())[:200], time.time(), sp_[3]))
                        c.commit()
                    except Exception as e2: print("index error (not stored):", repr(rel), repr(e2), flush=True); c.rollback()
    # fingerprints for rows indexed before fingerprints existed
    for (p_,) in c.execute("SELECT path FROM items WHERE fp IS NULL").fetchall():
        f_ = os.path.join(ROOT, p_)
        try:
            if os.path.exists(f_): c.execute("UPDATE items SET fp=? WHERE path=?", (fingerprint(f_, os.path.getsize(f_)), p_))
        except OSError as e: print("fingerprint:", p_, e, flush=True)
    gone = [r[0] for r in c.execute("SELECT path FROM items") if r[0] not in seen]
    for g in gone:
        if os.path.exists(os.path.join(ROOT, g)): continue     # renamed in the Library during this scan: it is there (just not seen yet)
        # copied to a new place and the old one deleted: hand the old row's data to the copy
        old = c.execute("SELECT fp, cues_edited, cue_start, cue_intro, cue_mix, cue_end, mode_set_by_user, mode, clip_path FROM items WHERE path=?", (g,)).fetchone()
        twin = c.execute("SELECT path FROM items WHERE fp=? AND path<>?", (old[0], g)).fetchone() if old and old[0] else None
        if twin:
            if old[1]: c.execute("UPDATE items SET cues_edited=1, cue_start=?, cue_intro=?, cue_mix=?, cue_end=? WHERE path=?", (old[2], old[3], old[4], old[5], twin[0]))
            if old[6]: c.execute("UPDATE items SET mode_set_by_user=1, mode=?, clip_path=? WHERE path=?", (old[7], old[8], twin[0]))
            c.execute("UPDATE items SET clip_path=? WHERE clip_path=?", (twin[0], g))
            c.execute("UPDATE items SET overlay_path=? WHERE overlay_path=?", (twin[0], g))          # a moved jingle: songs keep their intro sweeper
            ov = c.execute("SELECT overlay_mode, overlay_path FROM items WHERE path=?", (g,)).fetchone()
            if ov and ov[0]: c.execute("UPDATE items SET overlay_mode=?, overlay_path=? WHERE path=?", (ov[0], ov[1], twin[0]))   # a moved song keeps its own sweeper
            try: c.execute("UPDATE asrun SET path=? WHERE path=?", (twin[0], g))
            except sqlite3.OperationalError: pass
            print("merged:", g, "->", twin[0], flush=True)
        c.execute("DELETE FROM items WHERE path=?", (g,))
    # folder/genre always follow the path (e.g. after folders were moved into a genre folder)
    for p_, f_, g_, s_ in c.execute("SELECT path, folder, genre, COALESCE(station, '') FROM items").fetchall():
        _, nf, ng, ns = split_path(p_)
        if nf != f_ or (ng != (g_ or "")) or ns != s_:
            c.execute("UPDATE items SET folder=?, genre=?, station=? WHERE path=?", (nf, ng, ns, p_))
    suggest_pairs(c); c.commit()
    report(c)
    make_tv_copies(c)
    try: strip_tv_sound(c)
    except Exception as e: print("strip tv sound:", e, flush=True)
    make_keyframes(c)
    close_inbox(c)
    try: make_lmaps(c)
    except Exception as e: print("lmap error", e, flush=True)
    try:   # the Library bin: deleted files are kept 30 days, then really removed
        import shutil
        binp = "/srv/hype-data/deleted"
        for dname in (os.listdir(binp) if os.path.isdir(binp) else []):
            if re.match(r"\d{4}-\d{2}-\d{2}$", dname) and time.time() - time.mktime(time.strptime(dname, "%Y-%m-%d")) > 31 * 86400:
                shutil.rmtree(os.path.join(binp, dname), ignore_errors=True); print("bin emptied:", dname, flush=True)
    except Exception as e: print("bin:", e, flush=True)
    try: make_fine(c)
    except Exception as e: print("fine error", e, flush=True)
    try: make_lead(c)
    except Exception as e: print("lead error", e, flush=True)
    try: align_pairs(c)
    except Exception as e: print("align error", e, flush=True)
    return n_new, len(gone)

ASR = 8000; AHOP = 80   # 10 ms frames
def onset_env(path, start, dur):
    """The rhythm of a piece of audio: how much louder every 10 ms gets (beats and hits stand out)."""
    import numpy as np
    r = subprocess.run(["nice", "-n", "15", "ffmpeg", "-v", "error", "-ss", str(max(0, start)), "-t", str(dur), "-i", path,
                        "-vn", "-ac", "1", "-ar", str(ASR), "-f", "s16le", "-"], capture_output=True, timeout=180)
    x = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768
    n = len(x) // AHOP
    if n < 100: return None
    e = np.log(np.sqrt((x[:n * AHOP].reshape(n, AHOP) ** 2).mean(1) + 1e-9) + 1e-4)
    on = np.maximum(0, np.diff(e, prepend=e[0]))
    return (on - on.mean()) / (on.std() + 1e-9)

def best_lag(a, b):
    import numpy as np
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    cc = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)[:len(b) - len(a) + 1] / len(a)
    i = int(np.argmax(cc)); rest = np.delete(cc, range(max(0, i - 50), min(len(cc), i + 50)))
    return i * AHOP / ASR, float((cc[i] - np.median(rest)) / (rest.std() + 1e-9))

def find_song_in_clip(song, song_dur, clip):
    """Where song time 0 is in the clip. Four 30 s pieces of the song are looked up in the clip's sound;
    returns (offset, how many pieces agree, how many were found)."""
    b = onset_env(clip, 0, 600)
    if b is None: return None, 0, 0
    offs = []
    for k in range(4):
        p = k * 30 + 5
        if song_dur and p + 30 > song_dur: break
        a = onset_env(song, p, 30)
        if a is None or len(b) <= len(a): break
        lag, z = best_lag(a, b)
        if z > 7: offs.append(lag - p)
    best = []
    for o in offs:
        g = [x for x in offs if abs(x - o) < 0.15]
        if len(g) > len(best): best = g
    if not best: return None, 0, len(offs)
    best.sort(); return best[len(best) // 2], len(best), len(offs)

def align_pairs(c, n=20):
    """Paired clips start exactly where their song starts: the clip's start cue = the moment in the video where
    the song's own start cue is. A clip start you set by hand is never touched. Changing the song's start cue later
    moves the clip start along with it (no new measuring needed)."""
    rows = c.execute("""SELECT m.path, COALESCE(m.cue_start, 0), m.duration, cl.path, cl.cue_start, cl.align FROM items m
                        JOIN items cl ON cl.path = m.clip_path WHERE m.mode='pair' AND m.problem IS NULL AND cl.problem IS NULL
                        AND COALESCE(cl.cues_edited, 0) <> 1 ORDER BY m.added_at DESC""").fetchall()
    done = set(); measured = 0
    for song, ms, sdur, clip, ccs, al in rows:
        if clip in done: continue
        done.add(clip)
        try: al = json.loads(al) if al else None
        except Exception: al = None
        if al and al.get("song") == song:
            if al.get("base") is not None:
                want = round(max(0.0, al["base"] + ms), 2)
                if ccs is None or abs(want - ccs) > 0.02: c.execute("UPDATE items SET cue_start=? WHERE path=?", (want, clip)); c.commit()
            continue
        if measured >= n: continue
        measured += 1
        try: base, agree, found = find_song_in_clip(os.path.join(ROOT, song), sdur, os.path.join(ROOT, clip))
        except Exception as e: print("align:", clip, e, flush=True); base, agree, found = None, 0, 0
        cur = ccs or 0
        sure = base is not None and (agree >= 3 or (agree == 2 and abs(base + ms - cur) < 3))
        info = {"song": song, "base": round(base, 3) if sure else None, "agree": agree, "found": found, "t": int(time.time())}
        if base is not None and not sure: info["guess"] = round(base + ms, 2)
        c.execute("UPDATE items SET align=? WHERE path=?", (json.dumps(info), clip))
        if sure: c.execute("UPDATE items SET cue_start=? WHERE path=?", (round(max(0.0, base + ms), 2), clip))
        c.commit()
        print("align:", clip, "->", round(base + ms, 2) if sure else "unsure", f"{agree}/{found}", flush=True)

CLOSE_SEEN = [0.0]
def close_inbox(c):
    """New CLOSE cue files (.close, or a .zip of them) dropped in /srv/hype/inbox: read them and give every song its CLOSE in/out."""
    inbox = os.path.join(ROOT, "inbox"); stamp = 0.0
    for dp, dn, fns in os.walk(inbox):
        for fn in fns:
            if fn.lower().endswith((".close", ".zip")): stamp = max(stamp, os.path.getmtime(os.path.join(dp, fn)))
    if stamp <= CLOSE_SEEN[0]: return
    CLOSE_SEEN[0] = stamp
    try:
        sys.path.insert(0, "/opt/hype"); import close_import
        cc = close_import.db(); n = close_import.collect(cc); res = close_import.apply(cc)
        print("CLOSE cues: %d files read, %d songs set" % (n, sum(1 for r in res if r[2].startswith("applied"))), flush=True)
    except Exception as e: print("close inbox:", e, flush=True)

def report(c):
    q = lambda s, *a: c.execute(s, a).fetchall()
    summary = {
      "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
      "music": q("SELECT COUNT(*) FROM items WHERE section='music'")[0][0],
      "clips": q("SELECT COUNT(*) FROM items WHERE section='clips'")[0][0],
      "jingles": q("SELECT COUNT(*) FROM items WHERE section='jingles'")[0][0],
      "ads": q("SELECT COUNT(*) FROM items WHERE section='ads'")[0][0],
      "modes": dict(q("SELECT COALESCE(mode,'-'), COUNT(*) FROM items WHERE section='music' GROUP BY mode")),
      "pair_suggestions": q("SELECT COUNT(*) FROM items WHERE clip_suggest IS NOT NULL AND clip_path IS NULL")[0][0],
      "problems": q("SELECT COUNT(*) FROM items WHERE problem IS NOT NULL")[0][0],
      "folders": dict(q("SELECT folder, COUNT(*) FROM items WHERE section='music' GROUP BY folder")),
      "avg_lufs": (lambda v: round(v, 1) if v is not None else None)(q("SELECT AVG(lufs) FROM items WHERE section='music' AND lufs IS NOT NULL")[0][0]),
      "no_cues": q("SELECT COUNT(*) FROM items WHERE section='music' AND problem IS NULL AND cue_mix IS NULL")[0][0],
    }
    os.makedirs(WEB, exist_ok=True)
    json.dump(summary, open(WEB + "/library-summary.json.tmp", "w")); os.replace(WEB + "/library-summary.json.tmp", WEB + "/library-summary.json")
    rows = q("""SELECT section, folder, filename, artist, title, ROUND(duration,1), CASE has_video WHEN 1 THEN 'yes' ELSE 'no' END,
                mode, ROUND(lufs,1), cue_start, cue_mix, cue_end, clip_suggest, ROUND(clip_score*100), problem
                FROM items ORDER BY section, folder, artist, title""")
    with open(WEB + "/library.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Section", "Folder", "File", "Artist", "Title", "Length (s)", "Has video", "Mode", "Loudness (LUFS)",
                    "Cue start", "Mix point", "Cue end", "Suggested clip", "Match %", "Problem", "Check"])
        for r in rows: w.writerow(list(r) + [""])

WAKE = "/run/hype/index_now"      # 2 Dec: the engine writes a finished Library upload here – indexed within ~1 s (was: up to ~1.5 min)
FRESH = set()                     # complete uploads: no 20 s "still uploading" wait
if __name__ == "__main__":
    if "--watch" in sys.argv:
        while True:
            try:
                if os.path.exists(WAKE):
                    try: FRESH.update(l.strip() for l in open(WAKE) if l.strip()); os.remove(WAKE)
                    except OSError: pass
                scan()
            except Exception as e: print("scan error", e, flush=True)
            for _ in range(30):                     # every 30 s, or at once when an upload finished
                if os.path.exists(WAKE): break
                time.sleep(1)
    else:
        print(scan("--full" in sys.argv))
