"""Audience details for History → Audience (like AzuraCast's statistics, but for the radio AND the TV, without doubles of
what Hype Live already reports: best / worst songs and listeners by hour stay in Hype Live).

Every 15 s the engine hands over who is listening / watching right now. From that this module keeps SESSIONS: one device
(internet address + player) from the moment it starts until it is gone for 90 s. A finished session is stored as one row:
radio / TV, stream, device type, app, country, city, start, length. The internet address itself is never stored (only a
daily code, to count different devices); it only lives in memory while the session runs.
Country / city: DB-IP Lite (CC BY 4.0), a local file, refreshed once a month – nothing is asked from outside per listener."""
import os, re, time, json, sqlite3, hashlib, threading, gzip, urllib.request, logging

log = logging.getLogger("hype")
DB = "/srv/hype-data/stats.db"
GEO = "/srv/hype-data/geo/dbip-city-lite.mmdb"
LIVE_FILE = "/var/lib/hype/aud_live.json"
STREAM_LOG = "/var/log/nginx/stream.access.log"
GAP = 90            # a device not seen for this long: its session has ended
KEEP_DAYS = 400
TVQ = {"v0": "TV 720p", "v1": "TV 1080p", "v2": "TV 480p", "v3": "TV 360p"}   # ladder.sh var_stream_map order
LOCK = threading.Lock()
LIVES = {}          # station ('' = Hype Radio, else a theme channel id) -> {(kind, key) -> session}
# 20 Nov: per station. Every theme channel has its own audience file (stats_<id>.db) and its own running sessions; which one a
# call is about = CHF() – the engine points it at its "which channel is this request / job for" (Hype Radio when empty).
CHF = lambda: ""
SKIP = lambda ip: False     # 4 Dec: the engine sets it – Gianno's own addresses are no audience (stats_exclude.json)
def _st():
    st = CHF() or ""
    return st if re.fullmatch(r"[a-z0-9_]{1,24}", st) else ""
def _db_path(): st = _st(); return DB if not st else "/srv/hype-data/stats_%s.db" % st
def _live_file(): st = _st(); return LIVE_FILE if not st else LIVE_FILE.replace(".json", "_%s.json" % st)
def _live(st=None):
    st = _st() if st is None else st
    if st not in LIVES:
        LIVES[st] = {}
        try:
            for k, v in json.load(open(_live_file())):
                if time.time() - v["last"] <= GAP: LIVES[st][tuple(k)] = v
        except Exception: pass
    return LIVES[st]

# 15 Dec: only REAL listeners / viewers count – a device that stayed at least a minute, and no scanner / link checker.
# (Since the TV is in a public IPTV list, hundreds of checkers and zappers open it for a few seconds; they are left out of
#  the reports, the "now" numbers, the peaks and the songs' audience.)
MIN_REAL = 60
BOT_APP = re.compile(r"scanner|validator|health|checker|corpus|mediapartners|titlereader|urlsearcher|discovery|orchestrator|epg-|crawler|probe", re.I)
def is_real(length, app):
    return length >= MIN_REAL and not BOT_APP.search(app or "")
def settled(kind, keys, st=""):
    """The devices among `keys` ("ip|ua") whose running session is a real one: there 1 minute or longer, not a scanner."""
    now = time.time()
    with LOCK: L = _live(st); ss = {k: L.get((kind, k)) for k in keys}
    return {k for k, s in ss.items() if s and is_real(now - s["start"], s.get("app"))}
_geo = {"r": None, "m": 0}


def db():
    c = sqlite3.connect(_db_path(), timeout=10)
    c.execute("""CREATE TABLE IF NOT EXISTS sessions(kind TEXT, start REAL, end REAL, stream TEXT, dev TEXT, app TEXT,
                 os TEXT, cc TEXT, city TEXT, dk TEXT)""")
    c.execute("CREATE INDEX IF NOT EXISTS s_end ON sessions(end)")
    # one row per song play: listeners (radio) / viewers (tv) when listeners started to hear it and when it ended;
    # src "h" = Hype Studio's own numbers, "a" = AzuraCast (imported from Hype Live, before the switch)
    c.execute("""CREATE TABLE IF NOT EXISTS plays(t REAL PRIMARY KEY, end REAL, artist TEXT, title TEXT, path TEXT,
                 r0 REAL, r1 REAL, v0 REAL, v1 REAL, fire INT, src TEXT)""")
    # the audience every 5 minutes (average + peak), for the day graph and the weekday x hour heatmap
    c.execute("CREATE TABLE IF NOT EXISTS aud5(t INTEGER PRIMARY KEY, r REAL, tv REAL, rmax REAL, tvmax REAL, src TEXT)")
    return c


# ---------------- country / city ----------------
def geo(ip):
    """(country code, city) for an internet address, or ("", "")."""
    if not ip or ip.startswith(("127.", "10.", "192.168.", "::1")): return "", ""
    try:
        m = os.path.getmtime(GEO)
        if _geo["r"] is None or m != _geo["m"]:
            import maxminddb
            _geo["r"] = maxminddb.open_database(GEO); _geo["m"] = m
        x = _geo["r"].get(ip) or {}
        return (x.get("country") or {}).get("iso_code", ""), ((x.get("city") or {}).get("names") or {}).get("en", "")
    except Exception:
        return "", ""


def geo_refresh():
    """Once a month: the newest DB-IP Lite city file (free, ~130 MB) – downloaded next to the old one, then swapped."""
    try:
        if os.path.exists(GEO) and time.time() - os.path.getmtime(GEO) < 32 * 86400: return
        url = time.strftime("https://download.db-ip.com/free/dbip-city-lite-%Y-%m.mmdb.gz")
        tmp = GEO + ".tmp"
        # 18 Dec: since 17 Dec db-ip.com refuses Python's own name (HTTP 403) – a normal browser name gets the file
        rq = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) HypeStudio/1.0"})
        with urllib.request.urlopen(rq, timeout=120) as r, open(tmp, "wb") as f:
            f.write(gzip.decompress(r.read()))
        os.replace(tmp, GEO); log.info("country file updated (%s)", url.rsplit("/", 1)[-1])
    except Exception as e:
        log.warning("country file: %s", e)


# ---------------- device / app from the player name ----------------
def device(ua):
    """(device type, app) from a user agent."""
    u = ua or ""; l = u.lower()
    if re.search(r"smart-?tv|tizen|webos|web0s|bravia|aftb|aftm|aftt|afts|fire tv|appletv|apple tv|tvos|roku|android tv|googletv|crkey|hbbtv|kodi|playstation|xbox", l):
        dev = "TV / box"
    elif re.search(r"alexa|echo|sonos|bose|google-home|googlespeaker|denon|heos", l): dev = "Smart speaker"
    elif re.search(r"carplay|android auto|tesla", l): dev = "Car"
    elif "ipad" in l or ("android" in l and "mobile" not in l and "mozilla" in l): dev = "Tablet"
    elif re.search(r"iphone|ipod|mobile|android|cfnetwork|dalvik|exoplayer|okhttp", l): dev = "Phone"
    elif re.search(r"windows|macintosh|mac os x|x11|linux|cros", l) and "mozilla" in l: dev = "Computer"
    elif re.search(r"vlc|lavf|ffmpeg|foobar|winamp|itunes|musicbee|mpv|gstreamer|streamer|nsplayer|libmpv", l): dev = "Player / IPTV"
    else: dev = "Other"
    for pat, name in ((r"samsungbrowser", "Samsung Internet"), (r"edg/|edge/", "Edge"), (r"opr/|opera", "Opera"), (r"firefox|fxios", "Firefox"),
                      (r"crios|chrome/", "Chrome"), (r"applecoremedia|appletv", "Apple player (iPhone / iPad / TV)"),
                      (r"version/.*safari|mobile/.*safari", "Safari"), (r"exoplayer|dalvik|okhttp|stagefright", "Android app"),
                      (r"vlc", "VLC"), (r"kodi", "Kodi"), (r"lavf|ffmpeg", "FFmpeg (IPTV / restream)"), (r"alexa|echo", "Alexa"),
                      (r"sonos", "Sonos"), (r"tunein", "TuneIn"), (r"radiogarden|radio garden", "Radio Garden"), (r"itunes", "iTunes"),
                      (r"winamp", "Winamp"), (r"foobar", "foobar2000")):
        if re.search(pat, l): return dev, name
    first = re.split(r"[/ (;]", u.strip())[0] if u.strip() else ""
    return dev, (first[:40] or "Unknown")


# ---------------- who is there now ----------------
def hls_now(is_player, window=45):
    """{(kind, "ip|ua"): stream} from the last `window` s of the stream log: radio HLS pieces and TV pieces (with quality)."""
    out = {}; now = time.time()
    try:
        with open(STREAM_LOG, "rb") as f:
            f.seek(0, 2); n = f.tell(); f.seek(max(0, n - 3_000_000)); lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError: return out
    for ln in reversed(lines):
        m = re.match(r'(\S+) \S+ \S+ \[([^\]]+)\] "GET (\S+)', ln)
        if not m: continue
        try: t = time.mktime(time.strptime(m.group(2).split()[0], "%d/%b/%Y:%H:%M:%S"))
        except ValueError: continue
        if now - t > window: break
        p = m.group(3); ua = re.findall(r'"([^"]*)"', ln); ua = ua[-1] if ua else ""
        if not p.endswith(".ts") or not is_player(ua) or SKIP(m.group(1)): continue
        k = m.group(1) + "|" + ua
        st = _st()
        if st:                                                     # a theme channel: only its own HLS pieces (/ch/<id>/c….ts)
            if p.startswith("/ch/%s/c" % st): out.setdefault(("radio", k), ("Radio HLS (app / website)", t))
            continue
        if p.startswith("/tv/"):
            q = p.split("/")[2] if p.count("/") >= 3 else ""
            out.setdefault(("tv", k), (TVQ.get(q, "TV"), t))       # newest line first: the quality it plays NOW + when
        elif re.match(r"^/r\d+\.ts", p):
            out.setdefault(("radio", k), ("Radio HLS (iPhone / website)", t))
    return out


def update(mp3_keys, is_player):
    """Called every 15 s by the engine with the MP3 listeners ("ip|ua" or "connN|ua"). Starts / ends sessions."""
    now = time.time(); seen = hls_now(is_player); LIVE = _live(); LIVE_FILE_ = _live_file()
    for k in mp3_keys or ():
        seen[("radio", k)] = ("Radio MP3", now)
    ended = []
    with LOCK:
        for sk, (stream, seen_t) in seen.items():
            s = LIVE.get(sk); seen_t = min(now, seen_t)     # HLS: the time of its newest piece (not "now": it may have stopped 40 s ago)
            if s and now - s["last"] <= GAP:
                s["last"] = max(s["last"], seen_t); s["stream"] = stream
            else:
                if s: ended.append(s)
                ip, _, ua = sk[1].partition("|")
                dev, app = device(ua); cc, city = geo("" if ip.startswith("conn") else ip)
                LIVE[sk] = {"kind": sk[0], "start": seen_t, "last": seen_t, "stream": stream, "dev": dev, "app": app, "cc": cc, "city": city,
                            "dk": hashlib.sha1((time.strftime("%Y-%m-%d") + sk[1]).encode()).hexdigest()[:12]}
        for sk in [k for k, s in LIVE.items() if now - s["last"] > GAP]:
            ended.append(LIVE.pop(sk))
        try:
            with open(LIVE_FILE_ + ".tmp", "w") as f: json.dump([[list(k), v] for k, v in LIVE.items()], f)
            os.chmod(LIVE_FILE_ + ".tmp", 0o600); os.replace(LIVE_FILE_ + ".tmp", LIVE_FILE_)
        except Exception: pass
    if ended:
        c = db()
        c.executemany("INSERT INTO sessions VALUES(?,?,?,?,?,?,?,?,?,?)",
                      [(s["kind"], s["start"], s["last"], s["stream"], s["dev"], s["app"], "", s["cc"], s["city"], s["dk"]) for s in ended])
        c.commit(); c.close()


# a listener hears the radio / sees the TV this long after it goes on air (player buffers): MP3 ~4 s, HLS pieces of 2 s ~15 s
LAG = {"Radio MP3": 4.0}
def heard(kind, t0, t1):
    """The sessions (radio / tv) as (start, end) on the ON-AIR clock: when the moments they heard went on air."""
    c = db(); rows = c.execute("SELECT start, end, stream, app FROM sessions WHERE kind=? AND end >= ? AND start <= ?", (kind, t0 - 120, t1 + 120)).fetchall(); c.close()
    with LOCK: rows += [(v["start"], v["last"], v["stream"], v.get("app")) for v in _live().values() if v["kind"] == kind and v["last"] >= t0 - 120]
    out = []
    for st, en, stream, app in rows:
        if not is_real(en - st + 15, app): continue           # 15 Dec: only real listeners / viewers
        lag = LAG.get(stream, 15.0); out.append((st - lag, en - lag))
    return out
def count_at(sess, x):
    return sum(1 for a, b in sess if a <= x <= b)

def load_live():
    """After an engine restart: the sessions that were running go on (if they were seen in the last 90 s)."""
    try:
        _live()
    except Exception: pass


def clean():
    c = db(); c.execute("DELETE FROM sessions WHERE end < ?", (time.time() - KEEP_DAYS * 86400,)); c.commit(); c.close()


# ---------------- the report ----------------
BUCKETS = [(30, "under 30 s"), (60, "30 s – 1 min"), (300, "1 – 5 min"), (600, "5 – 10 min"), (1800, "10 – 30 min"),
           (3600, "30 min – 1 h"), (7200, "1 – 2 h"), (10 ** 9, "over 2 h")]


def report(days=1, kind="", t0=None, t1=None):
    """Sessions of the last `days` days (1 = today since 00:00) or of your own period t0 … t1, radio / tv / both.
    Running sessions count too (when the period reaches now)."""
    now = time.time()
    if t0 is None:
        if days <= 1:
            lt = time.localtime(now); t0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
        else: t0 = now - days * 86400
    t1 = min(t1 or now, now)
    c = db()
    rows = c.execute("SELECT kind, start, end, stream, dev, app, cc, city, dk FROM sessions WHERE end >= ? AND start < ?", (t0, t1)).fetchall(); c.close()
    with LOCK: live = [dict(v) for v in _live().values()] if t1 >= now - 60 else []
    rows = [dict(zip(("kind", "start", "end", "stream", "dev", "app", "cc", "city", "dk"), r)) for r in rows]
    rows += [dict(s, end=s["last"], live=True) for s in live]
    if kind in ("radio", "tv"): rows = [r for r in rows if r["kind"] == kind]
    skipped = {kd: sum(1 for r in rows if r["kind"] == kd and not is_real(r["end"] - r["start"] + 15, r["app"])) for kd in ("radio", "tv")}
    rows = [r for r in rows if is_real(r["end"] - r["start"] + 15, r["app"])]        # 15 Dec: only real ones (1 min+, no scanners)
    for r in rows: r["dur"] = max(0.0, min(r["end"], t1) - max(r["start"], t0)) + 15      # seen every 15 s: count the last interval too

    def group(key):
        g = {}
        for r in rows:
            k = r[key] or "?"
            x = g.setdefault(k, {"name": k, "sessions": 0, "devices": set(), "hours": 0.0})
            x["sessions"] += 1; x["devices"].add(r["dk"]); x["hours"] += r["dur"] / 3600
        out = sorted(({"name": x["name"], "sessions": x["sessions"], "devices": len(x["devices"]), "hours": round(x["hours"], 2)} for x in g.values()),
                     key=lambda x: -x["hours"])
        return out

    tot = {}
    for kd in ("radio", "tv"):
        rs = [r for r in rows if r["kind"] == kd]
        real = [r for r in rs if r["dur"] >= 60]        # a "visit" = stayed at least a minute (skips quick taps / bots)
        tot[kd] = {"devices": len({r["dk"] for r in rs}), "sessions": len(rs), "hours": round(sum(r["dur"] for r in rs) / 3600, 1),
                   "avg_min": round(sum(r["dur"] for r in real) / len(real) / 60, 1) if real else 0,
                   "now": sum(1 for r in rs if r.get("live")), "skipped": skipped[kd]}
    buckets = [{"name": n, "sessions": 0} for _, n in BUCKETS]
    for r in rows:
        for i, (lim, _) in enumerate(BUCKETS):
            if r["dur"] < lim: buckets[i]["sessions"] += 1; break
    cities = {}
    for r in rows:
        if r["city"]: cities.setdefault(r["cc"], {}).setdefault(r["city"], 0); cities[r["cc"]][r["city"]] += 1
    ctry = group("cc")
    for x in ctry: x["cities"] = sorted(cities.get(x["name"], {}).items(), key=lambda kv: -kv[1])[:5]
    nowl = sorted(({"kind": s["kind"], "stream": s["stream"], "dev": s["dev"], "app": s["app"], "cc": s["cc"], "city": s["city"],
                    "since": int(s["start"])} for s in live if (not kind or s["kind"] == kind) and is_real(now - s["start"], s.get("app"))), key=lambda s: s["since"])
    return {"from": int(t0), "totals": tot, "now": nowl, "length": buckets, "devices": group("dev"), "apps": group("app"),
            "countries": ctry, "streams": group("stream")}


# ---------------- songs: gainers and losers ----------------
def add_plays(rows):
    """rows: (t, end, artist, title, path, r0, r1, v0, v1, fire, src)"""
    if not rows: return
    c = db(); c.executemany("INSERT OR IGNORE INTO plays VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows); c.commit(); c.close()


def add_aud5(rows):
    """rows: (t, r, tv, rmax, tvmax, src)"""
    if not rows: return
    c = db(); c.executemany("INSERT OR REPLACE INTO aud5 VALUES(?,?,?,?,?,?)", rows); c.commit(); c.close()


def own_since(table):
    """The first / last moment Hype Studio's own numbers cover in plays / aud5 (None, None when empty)."""
    c = db(); r = c.execute(f"SELECT MIN(t), MAX(t) FROM {table} WHERE src='h'").fetchone(); c.close()
    return r


def set_fire(items):
    """🔥 votes per play from Hype Live (sync): [{"t": play start, "n": votes}] – matched to the play that started within 30 s."""
    if not items: return
    c = db()
    for x in items:
        try: c.execute("UPDATE plays SET fire=? WHERE t BETWEEN ? AND ?", (int(x.get("n") or 0), float(x["t"]) - 30, float(x["t"]) + 30))
        except Exception: pass
    c.commit(); c.close()


def _lt(t): lt = time.localtime(t); return lt.tm_wday, lt.tm_hour


def _norms(c, t1, days=90):
    """The normal radio / TV change of a song per (source, weekday, hour), over the plays of the last 90 days before t1.
    A slot with few plays falls back to that hour on any day, then to the source's overall average."""
    # 31 Dec: TV only counts plays that were on TV (v0 / v1 NULL = another station had the TV: Hype Radio's songs in a station's
    # TV block, a station's songs outside it) – radio and TV each have their own number of plays
    acc = {}
    for t, r0, r1, v0, v1, src in c.execute("SELECT t, r0, r1, v0, v1, src FROM plays WHERE t >= ? AND t < ? AND r0 IS NOT NULL", (t1 - days * 86400, t1)):
        d, h = _lt(t); dr = (r1 or 0) - (r0 or 0); hv = v0 is not None and v1 is not None; dv = (v1 - v0) if hv else 0
        for k in ((src, d, h), (src, None, h), (src, None, None)):
            a = acc.setdefault(k, [0, 0.0, 0, 0.0]); a[0] += 1; a[1] += dr
            if hv: a[2] += 1; a[3] += dv
    def norm(src, d, h):
        r_ = v_ = None
        for k, need in (((src, d, h), 3), ((src, None, h), 3), ((src, None, None), 1)):
            a = acc.get(k)
            if r_ is None and a and a[0] >= need: r_ = a[1] / a[0]
            if v_ is None and a and a[2] >= need: v_ = a[3] / a[2]
        return r_ or 0.0, v_ or 0.0
    return norm


ART_SPLIT = re.compile(r"\s+(?:x|ft\.?|feat\.?|featuring|&|and|vs\.?|with)\s+|\s*,\s*", re.I)


def _plays(days, t0=None, t1=None):
    """Plays of the last `days` days, or of t0 … t1 (your own period); the normal is taken over the 90 days before the end."""
    now = time.time(); t1 = min(t1 or now, now); t0 = t0 if t0 is not None else now - days * 86400; c = db()
    rows = c.execute("SELECT t, end, artist, title, r0, r1, v0, v1, fire, src FROM plays WHERE t >= ? AND t < ? AND r0 IS NOT NULL ORDER BY t", (t0, t1)).fetchall()
    norm = _norms(c, t1); c.close(); out = []
    for t, end, ar, ti, r0, r1, v0, v1, fire, src in rows:
        d, h = _lt(t); nr, nv = norm(src, d, h)
        out.append({"t": t, "len": round((end or t) - t), "artist": ar or "", "title": ti or "", "src": src, "fire": fire,
                    "radio": round((r1 or 0) - (r0 or 0) - nr, 2), "tv": round(v1 - v0 - nv, 2) if v0 is not None and v1 is not None else None,
                    "r0": r0, "r1": r1, "v0": v0, "v1": v1})
    return out


def songs(days=30, by="song", t0=None, t1=None):
    """Gainers and losers: per song (or artist) the average radio / TV change against a normal song at that weekday + hour."""
    ps = _plays(days, t0, t1); g = {}
    for p in ps:
        keys = [p["artist"].strip()] if by != "artist" else [a.strip() for a in ART_SPLIT.split(p["artist"] or "") if a.strip()]
        for k0 in keys or [""]:
            k = (k0 + " – " + p["title"]) if by != "artist" else k0
            x = g.setdefault(k.lower(), {"name": k, "artist": p["artist"], "title": p["title"] if by != "artist" else "", "plays": 0, "radio": 0.0, "tv": 0.0, "tvn": 0, "fire": 0, "fired": 0, "last": 0})
            if p["t"] >= x["last"]:      # the newest play's spelling (imported AzuraCast plays are often ALL CAPS)
                x["name"] = k; x["artist"] = p["artist"]
                if by != "artist": x["title"] = p["title"]
            x["plays"] += 1; x["radio"] += p["radio"]; x["last"] = max(x["last"], p["t"])
            if p["tv"] is not None: x["tv"] += p["tv"]; x["tvn"] += 1
            if p["fire"] is not None: x["fire"] += p["fire"]; x["fired"] += 1
    out = []
    for k, x in g.items():
        if x["plays"] < 3: continue
        r, v = x["radio"] / x["plays"], (x["tv"] / x["tvn"] if x["tvn"] else 0.0); f = x["fire"] / x["fired"] if x["fired"] else None
        out.append({"key": k, "name": x["name"], "artist": x["artist"] if by != "artist" else x["name"], "title": x["title"], "plays": x["plays"], "radio": round(r, 2), "tv": round(v, 2), "fire": round(f, 1) if f is not None else None,
                    "score": round(r + v + 0.5 * (f or 0), 2), "last": int(x["last"])})
    out.sort(key=lambda x: -x["score"])
    return {"days": days, "by": by, "measured": len(ps), "listed": len(out), "best": out[:25], "worst": list(reversed(out[-25:])) if len(out) > 25 else list(reversed(out)),
            "since": int(ps[0]["t"]) if ps else None}


def scores(days=90):
    """17 Dec: every song's score for Library (key = "artist – title", lower case). Same sum as Gainers / Losers;
    songs with fewer than 3 plays come with their plays so Library can say "too few plays"."""
    g = {}
    for p in _plays(days):
        k = ((p["artist"] or "").strip() + " – " + (p["title"] or "").strip()).lower()
        x = g.setdefault(k, [0, 0.0, 0.0, 0.0, 0, 0])
        x[0] += 1; x[1] += p["radio"]
        if p["tv"] is not None: x[2] += p["tv"]; x[5] += 1
        if p["fire"] is not None: x[3] += p["fire"]; x[4] += 1
    out = {}
    for k, (n, r, v, f, nf, nv) in g.items():
        r, v = r / n, (v / nv if nv else 0.0); f = f / nf if nf else None
        out[k] = {"plays": n, "radio": round(r, 2), "tv": round(v, 2), "fire": round(f, 1) if f is not None else None, "score": round(r + v + 0.5 * (f or 0), 2)}
    return {"days": days, "songs": out}


def song_plays(key, days=90, by="song", t0=None, t1=None):
    key = (key or "").lower(); out = []
    for p in _plays(days, t0, t1):
        names = [(p["artist"].strip() + " – " + p["title"]).lower()] if by != "artist" else [a.strip().lower() for a in ART_SPLIT.split(p["artist"] or "")]
        if key in names: out.append(p)
    return list(reversed(out))


def plays_csv(days=90, t0=None, t1=None):
    import csv, io
    f = io.StringIO(); w = csv.writer(f)
    w.writerow(["date", "time", "artist", "title", "length_s", "radio_start", "radio_end", "radio_vs_normal", "tv_start", "tv_end", "tv_vs_normal", "fire", "source"])
    for p in _plays(days, t0, t1):
        w.writerow([time.strftime("%Y-%m-%d", time.localtime(p["t"])), time.strftime("%H:%M:%S", time.localtime(p["t"])), p["artist"], p["title"], p["len"],
                    p["r0"], p["r1"], p["radio"], p["v0"], p["v1"], p["tv"] if p["tv"] is not None else "", p["fire"] if p["fire"] is not None else "", "Hype Studio" if p["src"] == "h" else "AzuraCast"])
    return f.getvalue()


# ---------------- listeners by time ----------------
def bytime(view="today", f0=None, f1=None):
    """The day graph (5-min points + "normal for this weekday"), peaks, best hour, different devices, weekday x hour heatmap."""
    now = time.time(); lt = time.localtime(now); today0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    c = db()
    def day_points(d0):
        return {int((t - d0) // 300): (r, tv, rm, tm) for t, r, tv, rm, tm in c.execute("SELECT t, r, tv, rmax, tvmax FROM aud5 WHERE t >= ? AND t < ?", (d0, d0 + 86400))}
    def avg_points(days_list):
        acc = {}
        for d0 in days_list:
            for k, (r, tv, rm, tm) in day_points(d0).items():
                a = acc.setdefault(k, [0, 0.0, 0.0]); a[0] += 1; a[1] += r or 0; a[2] += tv or 0
        return {k: (a[1] / a[0], a[2] / a[0]) for k, a in acc.items()}
    if view in ("today", "yesterday"):
        d0 = today0 if view == "today" else today0 - 86400
        pts = day_points(d0); t0, t1 = d0, d0 + 86400
        normal = avg_points([d0 - 7 * 86400 * w for w in (1, 2, 3, 4)])
        series = [{"i": k, "r": round(v[0] or 0, 1), "tv": round(v[1] or 0, 1)} for k, v in sorted(pts.items())]
        peaks = {"r": max(((v[2] or 0, k) for k, v in pts.items()), default=(0, None)), "tv": max(((v[3] or 0, k) for k, v in pts.items()), default=(0, None))}
    else:
        if view == "own" and f0 is not None and f1 is not None:      # your own period: an average day over those days
            t0, t1 = f0, min(f1, today0 + 86400); days = [d for d in (t0 + 86400 * i for i in range(int((t1 - t0) // 86400) + 1)) if d < t1]
        else:
            n = 7 if view == "avg7" else 30; days = [today0 - 86400 * i for i in range(1, n + 1)]; t0, t1 = today0 - n * 86400, today0
        avg = avg_points(days); normal = {}
        series = [{"i": k, "r": round(v[0], 1), "tv": round(v[1], 1)} for k, v in sorted(avg.items())]
        rows = c.execute("SELECT t, rmax, tvmax FROM aud5 WHERE t >= ? AND t < ?", (t0, t1)).fetchall()
        peaks = {"r": max(((r or 0, t) for t, r, _ in rows), default=(0, None)), "tv": max(((tv or 0, t) for t, _, tv in rows), default=(0, None))}
    # heatmap + best hour: last 30 days (own period: those days)
    heat = [[[0, 0.0, 0.0] for _ in range(24)] for _ in range(7)]
    h0, h1 = (t0, t1) if view == "own" else (today0 - 30 * 86400, now + 1)
    for t, r, tv in c.execute("SELECT t, r, tv FROM aud5 WHERE t >= ? AND t < ?", (h0, h1)):
        d, h = _lt(t); x = heat[d][h]; x[0] += 1; x[1] += r or 0; x[2] += tv or 0
    hm = [[{"r": round(x[1] / x[0], 1) if x[0] else None, "tv": round(x[2] / x[0], 1) if x[0] else None,
            "rt": round((x[1] + x[2]) / x[0], 1) if x[0] else None} for x in row] for row in heat]
    hours = [[0, 0.0] for _ in range(24)]
    for d in range(7):
        for h in range(24):
            x = heat[d][h]
            if x[0]: hours[h][0] += x[0]; hours[h][1] += x[1] + x[2]
    best = max(range(24), key=lambda h: hours[h][1] / hours[h][0] if hours[h][0] else -1)
    dev = {k: n for k, n in c.execute("SELECT kind, COUNT(DISTINCT dk) FROM sessions WHERE end >= ? AND start < ? GROUP BY kind", (t0, t1))}
    c.close()
    with LOCK:
        for s in _live().values():
            if t1 > now - 60: dev.setdefault(s["kind"], 0)
    def pk(x):
        v, k = x
        if k is None: return {"n": 0, "at": None}
        at = (t0 + k * 300) if view in ("today", "yesterday") else k
        return {"n": round(v), "at": int(at)}
    avg_r = round(sum(p["r"] for p in series) / len(series), 1) if series else 0
    avg_tv = round(sum(p["tv"] for p in series) / len(series), 1) if series else 0
    return {"view": view, "from": int(t0), "series": series, "avg_r": avg_r, "avg_tv": avg_tv, "normal": [{"i": k, "r": round(v[0], 1), "tv": round(v[1], 1)} for k, v in sorted(normal.items())],
            "peak_r": pk(peaks["r"]), "peak_tv": pk(peaks["tv"]), "best_hour": best if hours[best][0] else None,
            "devices": {"radio": dev.get("radio", 0), "tv": dev.get("tv", 0)}, "heat": hm}


def last24(n=5, by="song", t0=None, t1=None):
    """The plays of the last 24 hours with the biggest raw gain / loss (radio + TV from start to end) – a quick look.
    14 Dec: t0 / t1 = another period (the Reports box: yesterday)."""
    c = db()
    if t0 is None: t0, t1 = time.time() - 86400, time.time() + 60
    rows = c.execute("SELECT t, artist, title, r0, r1, v0, v1 FROM plays WHERE t >= ? AND t < ? AND r0 IS NOT NULL", (t0, t1)).fetchall(); c.close()
    ps = [{"t": int(t), "artist": a or "", "title": ti or "", "r0": r0, "r1": r1, "v0": v0, "v1": v1,
           "ch": round(((r1 or 0) - (r0 or 0)) + (((v1 or 0) - (v0 or 0)) if v0 is not None and v1 is not None else 0))} for t, a, ti, r0, r1, v0, v1 in rows]
    if by == "artist":        # per artist: all their plays of the last 24 h added up
        g = {}
        for p in ps:
            for a in [x.strip() for x in ART_SPLIT.split(p["artist"]) if x.strip()] or [""]:
                x = g.setdefault(a.lower(), {"t": p["t"], "artist": a, "title": "", "r0": 0, "r1": 0, "v0": 0, "v1": 0, "ch": 0, "plays": 0})
                x["plays"] += 1; x["ch"] += p["ch"]; x["t"] = max(x["t"], p["t"])
                x["r0"] += p["r0"] or 0; x["r1"] += p["r1"] or 0; x["v0"] += p["v0"] or 0; x["v1"] += p["v1"] or 0
        ps = list(g.values())
    best = sorted([p for p in ps if p["ch"] > 0], key=lambda p: (-p["ch"], -p["t"]))[:n]
    worst = sorted([p for p in ps if p["ch"] < 0], key=lambda p: (p["ch"], -p["t"]))[:n]
    return {"best": best, "worst": worst, "plays": len(ps)}
