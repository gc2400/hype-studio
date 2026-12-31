#!/usr/bin/env python3
"""Hype Studio planner: playlists, hour clocks and the week schedule.
- playlist  = folders / single songs / other playlists, with loop and shuffle; remembers where it stopped
- clock     = ordered slots: playlist|folder (amount, start), jingle folder, single song, ad break
- schedule  = week grid (day 0=Mon … 6=Sun, hour 0–23) -> clock"""
import os, re, json, time, random, sqlite3, logging
log = logging.getLogger("planner")

ROOT = "/srv/hype"
COLS = "path, artist, title, folder, mode, clip_path, duration, lufs, cue_start, cue_mix, cue_end, section, has_video"

# 14 Dec: a mix / recording folder on any station: Hype Radio's "MIXES/…" and a theme station's "LATINA/MIXES/…"
_MIXF = re.compile(r"(?:[A-Z0-9_-]+/)?(?:MIXES|RECORDINGS)(?:/|$)"); _MIXESF = re.compile(r"(?:[A-Z0-9_-]+/)?MIXES(?:/|$)")
def is_mixf(f): return bool(_MIXF.match((f or "").upper()))
def is_mixesf(f): return bool(_MIXESF.match((f or "").upper()))

def init(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS playlists(id INTEGER PRIMARY KEY, name TEXT UNIQUE, loop INT DEFAULT 1, shuffle INT DEFAULT 1, updated REAL);
    CREATE TABLE IF NOT EXISTS playlist_sources(playlist_id INT, pos INT, kind TEXT, ref TEXT);
    CREATE TABLE IF NOT EXISTS playlist_state(playlist_id INT PRIMARY KEY, ord TEXT, pos INT DEFAULT 0, rounds INT DEFAULT 0, updated REAL);
    CREATE TABLE IF NOT EXISTS clocks(id INTEGER PRIMARY KEY, name TEXT UNIQUE, color TEXT DEFAULT '#05A9C6', updated REAL);
    CREATE TABLE IF NOT EXISTS clock_slots(clock_id INT, pos INT, kind TEXT, ref TEXT, amount INT DEFAULT 1, start TEXT DEFAULT 'continue');
    CREATE TABLE IF NOT EXISTS schedule(day INT, hour INT, clock_id INT, show TEXT, PRIMARY KEY(day, hour));
    CREATE TABLE IF NOT EXISTS schedule_date(date TEXT, hour INT, clock_id INT, PRIMARY KEY(date, hour));
    CREATE TABLE IF NOT EXISTS clock_state(clock_id INT PRIMARY KEY, i INT, left_ INT, first INT, updated REAL);
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
    """)
    for tbl, col, typ in [("playlists", "chart", "INT DEFAULT 0"), ("playlists", "chart_num", "INT DEFAULT 1"), ("playlists", "chart_arrows", "INT DEFAULT 1"),
                          ("playlists", "chart_web", "INT DEFAULT 1"), ("playlists", "rotate", "INT DEFAULT 0"), ("playlists", "strict", "INT DEFAULT 0"), ("playlist_sources", "amount", "INT DEFAULT 1"), ("clocks", "resume", "INT DEFAULT 0"),
                          ("clocks", "special", "INT DEFAULT 0")]:
        if col not in [r[1] for r in c.execute(f"PRAGMA table_info({tbl})")]:
            c.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {typ}")
            if col == "chart": new_chart = True
    if locals().get("new_chart"):   # the Hype Top 10 becomes the first chart (after all columns exist: a new database has no 'strict' yet)
        c.execute("UPDATE playlists SET chart=1 WHERE name LIKE '%TOP%10%' AND COALESCE(strict,0)=1")
    c.commit()

def get_setting(c, key, default=None):
    try:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else default
    except Exception: return default

def set_setting(c, key, value):
    c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value))); c.commit()

# ---------------- smart picking + hitting the hour ----------------
VOICE_PICK = None   # set by the engine: a listener voice (✓ OK for air in Hype Live) for a "Listener voice" slot
CTX = {"at": None, "fit": None}     # set by the ClockRunner while it picks: planned start time, seconds left to the hour
_HIST = {"t": 0, "last": {}, "recent": {}}
_HISTS = {}
def history(c):
    """When each song last played (and its plays of the last 27 h), cached for 20 s – PER DATABASE: the theme channels run in
    one process, and each must judge "rested longest" by its OWN as-run (20 Nov: a shared cache made songs repeat)."""
    try: key = next((r[2] for r in c.execute("PRAGMA database_list") if r[1] == "main"), "") or ""
    except sqlite3.Error: key = ""
    H = _HISTS.setdefault(key, {"t": 0, "last": {}, "recent": {}})
    if time.time() - H["t"] > 20:
        try:
            last = dict(c.execute("SELECT path, MAX(started) FROM asrun GROUP BY path").fetchall()); rec = {}
            for p_, t_ in c.execute("SELECT path, started FROM asrun WHERE started > ?", (time.time() - 27 * 3600,)): rec.setdefault(p_, []).append(t_)
        except sqlite3.OperationalError: last, rec = {}, {}
        H.update(t=time.time(), last=last, recent=rec)
    if not key: _HIST.update(H)
    return H

def song_lens(c, paths):
    if not paths: return {}
    q = f"SELECT path, COALESCE(cue_mix, cue_end, duration, 180) - COALESCE(cue_start, 0) FROM items WHERE path IN ({','.join('?' * len(paths))})"
    return dict(c.execute(q, paths).fetchall())

def fit_score(length, fit):
    """Best: the song ends right at the hour or a few seconds after (the top-of-the-hour sweeper follows)."""
    return abs(length - fit) + (0 if length >= fit else 45)      # ending before :00 is avoided (the TOH never starts early)

NEW_GAP = 720          # new songs (never played yet) are spread: at most one per 12 min (~1 in 4 songs), in every folder (Gianno, 18 Nov)
NEW_PICKS = {}         # database -> {never-played song: the planned start it was given}
def take_smart(c, songs, ok, fit):
    """Smart pick: the song that rested longest (artist/title separation via ok), not the same song as yesterday around this time.
    A song that never played counts as 'rested longest', so new songs came all after each other: now at most one per NEW_GAP."""
    H = history(c); at = CTX.get("at") or time.time(); y0 = at - 86400
    # no song fits every rule (e.g. the artist rule in a small folder full of "X x Y" songs): relax only what the caller allows
    # (ok.fallback: the theme channels keep "not the same song within N hours / not already planned"), never everything at once
    cand = [p_ for p_ in songs if ok(p_)] or [p_ for p_ in songs if getattr(ok, "fallback", lambda _: True)(p_)] \
        or [p_ for p_ in songs if getattr(ok, "last_resort", lambda _: True)(p_)] or songs[:]
    # (7 Dec: the last step took ANY song of a small folder – Latina's LAT-POWER, 12 songs, ~4x an hour – and planned
    #  TREMENDO DESASTRE at 09:52 while it was already planned for 10:03. ok.last_resort: never one already planned or played
    #  in the last hour)
    # "a new song, then a familiar one" spaces out NEW UPLOADS on Hype Radio (months of history: never played = just uploaded).
    # A theme channel is new itself – almost everything has never played there – so this rule would replay songs every other
    # pick (21 Nov, Ambiente). There: no spacing, the folder is worked through, longest rested first.
    # 7 Dec: the stations now have weeks of history, so new uploads there are spaced the same way (Gianno: all the music added
    # to Latina / Ambiente came up next in the list)
    try: dbk = next((r[2] for r in c.execute("PRAGMA database_list") if r[1] == "main"), "") or ""
    except sqlite3.Error: dbk = ""
    NP = NEW_PICKS.setdefault(dbk, {})        # (per station's database: each station spaces its own new songs)
    if True:
        for p_ in [p_ for p_, t_ in NP.items() if H["last"].get(p_) or t_ < time.time() - 7200]: NP.pop(p_, None)
        if any(5 < abs(t_ - at) < NEW_GAP for t_ in NP.values()):      # (the same slot planned again = not "another" new song)
            old = [p_ for p_ in cand if H["last"].get(p_)]
            if old: cand = old                       # a new song played / is planned close by: a familiar one now
    pick = _take_smart(c, cand, H, at, y0, fit)
    if pick and not H["last"].get(pick): NP[pick] = at
    return pick
def _take_smart(c, cand, H, at, y0, fit):
    fresh = [p_ for p_ in cand if not any(abs(t_ - y0) < 1800 for t_ in H["recent"].get(p_, []))]
    cand = sorted(fresh or cand, key=lambda p_: H["last"].get(p_, 0))
    if fit:
        pool = cand[:max(6, len(cand) // 3)]; L = song_lens(c, pool)
        return min(pool, key=lambda p_: (fit_score(L.get(p_, 180), fit), H["last"].get(p_, 0)))
    return random.choice(cand[:3]) if cand else None

def resolve_file(c, name):
    """A file named in a playlist (e.g. from CLOSE), found by file name anywhere in the library (extension may differ)."""
    if not name: return None
    if "/" in name and c.execute("SELECT 1 FROM items WHERE path=? AND problem IS NULL", (name,)).fetchone(): return name
    fn = name.split("/")[-1].lower(); stem = os.path.splitext(fn)[0]
    r = c.execute("SELECT path FROM items WHERE lower(filename)=? AND problem IS NULL", (fn,)).fetchone() or \
        c.execute("SELECT path FROM items WHERE lower(filename) LIKE ? AND problem IS NULL ORDER BY section='music' DESC", (stem.replace("%", "") + ".%",)).fetchone()
    return r[0] if r else None

def folder_where(ref):
    """Folder match: the folder itself, its subfolders, and the same folder uploaded without its genre folder (AFRO/AFRO-POWER = AFRO-POWER)."""
    base = ref.split("/")[-1]; top = ref.split("/")[0]
    # 18 Dec (Gianno: Hype Latina played a Hype Radio mixtape): a mix folder is only ever itself – "LATINA/MIXES/Mixtapes" must not
    # also match Hype Radio's "MIXES/Mixtapes" through the loose "…/Mixtapes" rule below (nor the other way round)
    if is_mixf(ref): return "(folder=? OR folder LIKE ?)", (ref, ref + "/%")
    if "/" in ref and base.upper() != top.upper():
        return "(folder=? OR folder LIKE ? OR folder=? OR folder LIKE ?)", (ref, ref + "/%", base, "%/" + base)
    if "/" in ref: return "(folder=? OR folder LIKE ?)", (ref, ref + "/%")      # CHILL/CHILL: never the loose files in CHILL
    return "(folder=? OR folder LIKE ?)", (ref, ref + "/%")

# ---------------- artists (29 Dec, Gianno: specials – "only Ozuna", "Ozuna and Rauw Alejandro", "Ozuna vs Rauw Alejandro") ----------------
import unicodedata as _ud
def _fold(x): return "".join(ch for ch in _ud.normalize("NFD", (x or "").lower()) if _ud.category(ch) != "Mn").strip()
_ART_SPLIT = re.compile(r"\s+(?:x|ft\.?|feat\.?|featuring|vs\.?|&|en|y)\s+|,", re.I)
def artist_parts(a):
    """Each artist on its own, without accents: "Ozuna x Rauw Alejandro" -> ['ozuna', 'rauw alejandro']."""
    return [_fold(p) for p in _ART_SPLIT.split(a or "") if p and p.strip()]
_FEAT_T = re.compile(r"[\(\[]\s*(?:ft\.?|feat\.?|featuring|with)\s+([^\)\]]+)[\)\]]", re.I)
def artist_songs(c, name):
    """All playable songs by an artist: in the artist field ("Ozuna x Rauw Alejandro", "Wisin y Yandel") or featured in the
    title ("(feat. Ozuna)"); accents and capitals don't matter. No mixes, recordings or archive folders (_…)."""
    want = _fold(name)
    if not want: return []
    rx = re.compile(r"(^|[^a-z0-9])" + re.escape(want) + r"([^a-z0-9]|$)")
    out = []
    for p, a, t, f in c.execute("""SELECT path, artist, title, folder FROM items WHERE section='music' AND problem IS NULL AND mode IS NOT NULL
                                   ORDER BY artist COLLATE NOCASE, title COLLATE NOCASE"""):
        fu = (f or "").upper()
        if is_mixf(f) or fu.startswith("RECORDINGS") or any(x.startswith("_") for x in (f or "").split("/")): continue
        if rx.search(_fold(a)) or any(rx.search(_fold(m)) for m in _FEAT_T.findall(t or "")): out.append(p)
    return out
def api_artists(c, q="", limit=60):
    """Artists for the playlist picker: name + number of songs (the spelling used most)."""
    qn = _fold(q); cnt = {}; spell = {}
    for (a,) in c.execute("SELECT artist FROM items WHERE section='music' AND problem IS NULL AND mode IS NOT NULL AND artist<>''"):
        for raw in _ART_SPLIT.split(a or ""):
            raw = (raw or "").strip()
            if not raw: continue
            k = _fold(raw)
            if qn and qn not in k: continue
            cnt[k] = cnt.get(k, 0) + 1; spell.setdefault(k, {}); spell[k][raw] = spell[k].get(raw, 0) + 1
    top = sorted(cnt, key=lambda k: (-cnt[k], k))[:limit]
    return [dict(name=max(spell[k], key=spell[k].get), songs=cnt[k]) for k in top]
def artist_playlist_id(c, name):
    """An artist used as a playlist source behaves like a shuffled, looping playlist (hidden, named '@artist:<name>')."""
    pn = "@artist:" + _fold(name)
    r = c.execute("SELECT id FROM playlists WHERE name=?", (pn,)).fetchone()
    if r: return r[0]
    cur = c.execute("INSERT INTO playlists(name, loop, shuffle, updated) VALUES(?,1,1,?)", (pn, time.time()))
    c.execute("INSERT INTO playlist_sources(playlist_id, pos, kind, ref, amount) VALUES(?,?,?,?,?)", (cur.lastrowid, 0, "artist", name, 1)); c.commit()
    return cur.lastrowid

# ---------------- playlists ----------------
def playlist_songs(c, pid, seen=None):
    """All songs of a playlist in their natural order (folders sorted by artist/title)."""
    seen = seen or set()
    if pid in seen: return []          # no endless nesting
    seen.add(pid); out = []
    for kind, ref in c.execute("SELECT kind, ref FROM playlist_sources WHERE playlist_id=? ORDER BY pos", (pid,)).fetchall():
        if kind == "folder" and ref.startswith("jingles/"):     # a jingles folder (e.g. the New Music / Throwback sweepers): every file in it
            jf = ref[len("jingles/"):]
            out += [r[0] for r in c.execute("""SELECT path FROM items WHERE section='jingles' AND problem IS NULL AND (folder=? OR folder LIKE ?)
                                             ORDER BY filename COLLATE NOCASE""", (jf, jf + "/%")).fetchall()]
        elif kind == "folder":
            w, a = folder_where(ref)
            rows = c.execute(f"""SELECT path, folder FROM items WHERE section='music' AND problem IS NULL AND mode IS NOT NULL
                       AND {w} ORDER BY artist COLLATE NOCASE, title COLLATE NOCASE""", a).fetchall()
            sub = lambda f: (f or "").startswith(ref + "/")
            # an archive subfolder (_…-ARC) never plays; another subfolder (e.g. CLASSICS/CLASSICS/CLASSICS-LATIN for a theme station)
            # is simply part of its folder: its songs mix in with the others, as if they were loose in it (23 Nov)
            if "/" in ref: rows = [r for r in rows if not (sub(r[1]) and any(x.startswith("_") for x in r[1][len(ref) + 1:].split("/")))]
            if "/" not in ref and any(sub(f) for _, f in rows):     # a TOP folder with subfolders (CLASSICS): only the songs IN the subfolders
                rows = [r for r in rows if r[1] != ref]
            out += [r[0] for r in rows]
        elif kind == "file":
            p_ = resolve_file(c, ref)
            if p_: out.append(p_)
        elif kind == "song":
            if c.execute("SELECT 1 FROM items WHERE path=? AND problem IS NULL", (ref,)).fetchone(): out.append(ref)
        elif kind == "playlist":
            out += playlist_songs(c, int(ref), seen)
        elif kind == "artist":
            out += artist_songs(c, ref)
    seenp = set(); res = []
    for p in out:
        if p not in seenp: seenp.add(p); res.append(p)
    return res

def playlist_order(c, pid):
    """The current round's order (shuffled once per round if shuffle is on); new songs join, removed ones drop out."""
    r = c.execute("SELECT loop, shuffle FROM playlists WHERE id=?", (pid,)).fetchone()
    if not r: return [], 0, 0, False, False          # the playlist was deleted (a clock slot / event still names it): nothing to take
    loop, shuffle = r
    songs = playlist_songs(c, pid)
    st = c.execute("SELECT ord, pos, rounds FROM playlist_state WHERE playlist_id=?", (pid,)).fetchone()
    if st:
        o_ = json.loads(st[0]); o_ = o_ if isinstance(o_, list) else []
        ordl = [p for p in o_ if p in set(songs)]
        new = [p for p in songs if p not in set(ordl)]
        if shuffle: random.shuffle(new)
        ordl += new; pos = min(st[1], len(ordl)); rounds = st[2]
        if not shuffle and (c.execute("SELECT strict FROM playlists WHERE id=?", (pid,)).fetchone() or [0])[0]:
            ordl = songs[:]   # "play exactly as listed" (Top 10): always the playlist's own order, also right after you reorder it
    else:
        ordl = songs[:]; pos = 0; rounds = 0
        if shuffle: random.shuffle(ordl)
    return ordl, pos, rounds, bool(loop), bool(shuffle)

def write_state(c, pid, ordj, pos, rounds):
    """Every playlist position change goes through here. While the engine plans an item, CTX['touched'] collects the
    old rows, so a planned item that is dropped again (replan, new hour, restart) can give its songs back (restore_states)."""
    t = CTX.get("touched")
    if t is not None and pid not in t:
        r = c.execute("SELECT ord, pos, rounds, updated FROM playlist_state WHERE playlist_id=?", (pid,)).fetchone()
        t[pid] = list(r) if r else None
    c.execute("INSERT OR REPLACE INTO playlist_state VALUES(?,?,?,?,?)", (pid, ordj, pos, rounds, time.time()))

def restore_states(c, snap):
    """Put playlist positions back to before a planned item was taken (snap = {pid: old row or None})."""
    for pid, row in snap.items():
        if row is None: c.execute("DELETE FROM playlist_state WHERE playlist_id=?", (int(pid),))
        else: c.execute("INSERT OR REPLACE INTO playlist_state VALUES(?,?,?,?,?)", (int(pid), *row))
    c.commit()

def save_state(c, pid, ordl, pos, rounds):
    write_state(c, pid, json.dumps(ordl), pos, rounds)

def playlist_len(c, pid):
    """Items in one round: a rotation = the sum of its source amounts; otherwise its songs."""
    r = c.execute("SELECT rotate FROM playlists WHERE id=?", (pid,)).fetchone()
    if r and r[0]:
        return sum(max(1, a or 1) for (a,) in c.execute("SELECT amount FROM playlist_sources WHERE playlist_id=?", (pid,)))
    return len(playlist_songs(c, pid))

def take_rotate(c, pid, start, ok, depth):
    """Rotation (like CLOSE POWER = AFRO, LAT, CARIB, DUTCH): each turn takes the next source's amount, then the next source.
    Randomize = new source order every round. Empty sources are skipped."""
    srcs = c.execute("SELECT kind, ref, amount FROM playlist_sources WHERE playlist_id=? ORDER BY pos", (pid,)).fetchall()
    if not srcs: return None
    shuffle = c.execute("SELECT shuffle FROM playlists WHERE id=?", (pid,)).fetchone()[0]
    st = c.execute("SELECT ord, pos, rounds FROM playlist_state WHERE playlist_id=?", (pid,)).fetchone()
    try: d = json.loads(st[0]) if st else {}
    except Exception: d = {}
    order = d.get("order") if isinstance(d, dict) else None; k = d.get("k", 0) if isinstance(d, dict) else 0
    pos, rounds = (st[1], st[2]) if st else (0, 0)
    def new_order(prev=None):
        o = list(range(len(srcs)))
        if shuffle:
            random.shuffle(o)
            if prev and len(o) > 1:
                # the sources that came at the end of the last round go to the second half of the new one, so the
                # same source never comes back right away (A B C D | B A D C, never ... C D | D ...)
                h = len(o) // 2; late = set(prev[-h:]) if h else set()
                o = [x for x in o if x not in late] + [x for x in o if x in late]
        return o
    if not order or sorted(order) != list(range(len(srcs))): order = new_order(); pos = 0; k = 0
    if start == "start": order = new_order(); pos = 0; k = 0
    elif start == "random": pos = random.randrange(len(order)); k = 0
    path = None
    for _ in range(len(srcs) + 1):
        if pos >= len(order): pos = 0; k = 0; rounds += 1; order = new_order(order)
        kind, ref, amt = srcs[order[pos]]
        path = take_source(c, kind, ref, ok, depth)
        k += 1
        if k >= max(1, amt or 1) or not path: pos += 1; k = 0
        if path: break
    if pos >= len(order): pos = 0; k = 0; rounds += 1; order = new_order(order)
    write_state(c, pid, json.dumps({"order": order, "k": k}), pos, rounds)
    return path

def take_source(c, kind, ref, ok, depth=0):
    if kind == "folder": return take_from_playlist(c, folder_playlist_id(c, ref), "continue", ok, depth + 1)
    if kind == "playlist": return take_from_playlist(c, int(ref), "continue", ok, depth + 1) if depth < 6 else None
    if kind == "song": return ref if c.execute("SELECT 1 FROM items WHERE path=? AND problem IS NULL", (ref,)).fetchone() else None
    if kind == "file": return resolve_file(c, ref)
    if kind == "artist": return take_from_playlist(c, artist_playlist_id(c, ref), "continue", ok, depth + 1)
    return None

def take_from_playlist(c, pid, start, ok, depth=0):
    r = c.execute("SELECT rotate FROM playlists WHERE id=?", (pid,)).fetchone()
    if r and r[0]: return take_rotate(c, pid, start, ok, depth)
    return take_merged(c, pid, start, ok)

def take_merged(c, pid, start, ok):
    """Next song of a playlist. start: 'start' | 'continue' | 'random' (only for the first song of a slot).
    ok(path) -> bool checks separation; we look ahead up to 12 songs and swap the first one that fits."""
    ordl, pos, rounds, loop, shuffle = playlist_order(c, pid)
    if not ordl: return None
    fit = CTX.get("fit")
    strict = (c.execute("SELECT strict FROM playlists WHERE id=?", (pid,)).fetchone() or [0])[0]
    if shuffle and not strict and start != "start" and get_setting(c, "smart_pick", True):
        return take_smart(c, ordl, ok, fit)
    if start == "start": pos = 0; rounds += 1; ordl = reshuffle(ordl, shuffle) if shuffle else ordl
    elif start == "random": pos = random.randrange(len(ordl))
    if pos >= len(ordl):
        if not loop: save_state(c, pid, ordl, pos, rounds); return None
        pos = 0; rounds += 1
        if shuffle: ordl = reshuffle(ordl, True)
    pick = None
    # "Play exactly as listed" (e.g. HYPE TOP 10): never skip or move an item for the song/artist separation rules
    okk = [pos] if strict else [i for i in range(pos, min(len(ordl), pos + 12)) if ok(ordl[i])]
    if okk and fit and shuffle:
        L = song_lens(c, [ordl[i] for i in okk]); pick = min(okk, key=lambda i: fit_score(L.get(ordl[i], 180), fit))
    elif okk: pick = okk[0]
    if pick is None and not strict:      # (7 Dec) none of the next 12 fits: at least not one already planned / played in the last hour
        lr = getattr(ok, "last_resort", None)
        if lr: pick = next((i for i in range(pos, len(ordl)) if lr(ordl[i])), None)
    if pick is None: pick = pos
    if pick != pos: ordl[pos], ordl[pick] = ordl[pick], ordl[pos]
    path = ordl[pos]; save_state(c, pid, ordl, pos + 1, rounds)
    return path

def reshuffle(ordl, shuffle):
    """New round: shuffle again, but don't start with one of the last 3 songs of the previous round."""
    last = ordl[-3:]; new = ordl[:]; random.shuffle(new)
    for _ in range(5):
        if new[0] not in last: break
        random.shuffle(new)
    return new

def folder_playlist_id(c, folder):
    """A folder used directly in a clock behaves like a shuffled, looping playlist (hidden, named '@folder')."""
    name = "@" + folder
    r = c.execute("SELECT id FROM playlists WHERE name=?", (name,)).fetchone()
    if r: return r[0]
    cur = c.execute("INSERT INTO playlists(name, loop, shuffle, updated) VALUES(?,1,1,?)", (name, time.time()))
    c.execute("INSERT INTO playlist_sources(playlist_id, pos, kind, ref, amount) VALUES(?,?,?,?,?)", (cur.lastrowid, 0, "folder", folder, 1)); c.commit()
    return cur.lastrowid

# ---------------- clocks + schedule ----------------
def clock_for(c, t):
    lt = time.localtime(t)
    r = c.execute("SELECT clock_id FROM schedule WHERE day=? AND hour=?", (lt.tm_wday, lt.tm_hour)).fetchone()
    if r and r[0]: return r[0]
    r = c.execute("SELECT id FROM clocks ORDER BY id LIMIT 1").fetchone()
    return r[0] if r else None

def slots(c, cid):
    return c.execute("SELECT kind, ref, amount, start FROM clock_slots WHERE clock_id=? ORDER BY pos", (cid,)).fetchall()

class ClockRunner:
    """Walks through the clock of the time each planned item will start in.
    Hour clocks start at the top every hour; 'resume' clocks (CLOSE show clocks) go on where they left off."""
    def __init__(self, restore=None):
        self.key = None; self.st = {}; self.snap = None; self.jrun = 0; self.force_cid = None; self.skipped = []
        self.pos = None          # (run key, clock, slot, left, first) after the last item this runner gave out
        self.restore = restore   # the same, from the last item that really went on air (engine restart: go on from there)
        self.mix_key = None    # the clock run (hour/show) that already has its mixtape: one mix per run, the clock never goes round for a 2nd
    def _state(self, c, cid, resume):
        if cid not in self.st:
            r = c.execute("SELECT i, left_, first FROM clock_state WHERE clock_id=?", (cid,)).fetchone() if resume else None
            self.st[cid] = [r[0], r[1], bool(r[2])] if r else [0, 0, True]
        return self.st[cid]
    def next(self, c, at, ok, pick_jingle):
        key = runner_key(at, c)
        if self.force_cid and getattr(self, "force_until", 0) and at >= self.force_until: self.force_cid = None   # "run now" ends with the hour
        cid = self.force_cid or clock_for(c, at)
        if cid is None: return None
        r_ = c.execute("SELECT resume FROM clocks WHERE id=?", (cid,)).fetchone()
        resume = bool(r_ and r_[0])   # show clocks (like CLOSE) go on where they left off; hour clocks start at the top
        if key != self.key:
            self.key = key
            if not resume:
                rs, self.restore = self.restore, None
                n_sl = len(slots(c, cid))
                if rs and list(rs[0]) == list(key) and rs[1] == cid and 0 <= rs[2] <= n_sl:
                    self.st[cid] = [rs[2], rs[3], bool(rs[4])]     # same hour, same clock: on from where the radio was (not slot 1 again)
                else: self.st[cid] = [0, 0, True]
            elif cid in self.st and self.st[cid][1] >= 10**6: self.st[cid][1] = 0; self.st[cid][0] += 1   # a "fill" slot ends with the hour
        st = self._state(c, cid, resume)
        sl = slots(c, cid)
        if not sl: return None
        for _ in range(len(sl) * 3):
            if st[0] >= len(sl):
                if self.mix_key == key and not mix_only(c, cid): return None          # this hour already had its mix: no 2nd round (the engine fills with songs)
                st[0] = 0                                    # clock done: run it again
            kind, ref, amount, start = sl[st[0]]
            if st[1] == 0:
                if amount and amount >= 999: st[1] = 10**6      # fill until the hour / show ends
                elif amount and amount > 0: st[1] = amount
                elif kind == "playlist" and str(ref).isdigit(): st[1] = max(1, playlist_len(c, int(ref)))   # all = one round
                elif kind == "folder": st[1] = max(1, len(playlist_songs(c, folder_playlist_id(c, ref))))
                else: st[1] = 1
                st[2] = True
            path = None
            try: path = self._take(c, at, ok, pick_jingle, cid, st, key, kind, ref, start)
            except Exception as e: log.warning("clock %s slot %d (%s %s): %s – skipped", cid, st[0] + 1, kind, ref, e); path = None   # a broken slot never stops the radio
            if path == "_SKIP_": continue
            if not path: self.skipped = (self.skipped + [(kind, ref)])[-60:]
            if path and not c.execute("SELECT 1 FROM items WHERE path=? AND section='music'", (path,)).fetchone():
                if self.jrun >= 2: path = None                   # never more than 2 jingles in a row (e.g. music folders still empty)
            if path:
                self.jrun = 0 if c.execute("SELECT 1 FROM items WHERE path=? AND section='music'", (path,)).fetchone() else self.jrun + 1
                st[1] -= 1
                if st[1] <= 0 or kind in ("song", "file", "jingle", "id", "showjingle", "voice"): st[0] += 1; st[1] = 0
                self.snap = (cid, st[0], st[1], st[2]) if resume else None
                self.pos = (list(key), cid, st[0], st[1], st[2])
                self.last_slot = (kind, ref)          # (the hour preview's clock view: which row of the hour plan gave it)
                c.commit(); return path
            st[0] += 1; st[1] = 0                                # slot empty / playlist finished: next slot
        return None
    def _take(self, c, at, ok, pick_jingle, cid, st, key, kind, ref, start):
        """The item for one slot (None = nothing; "_SKIP_" = mixtape already played this hour: slot passed)."""
        path = None; self.fixed = False
        if kind in ("playlist", "folder"):
            pid = int(ref) if kind == "playlist" else folder_playlist_id(c, ref)
            left = (at // 3600 + 1) * 3600 - at
            try:                                       # a show that ends on the half hour (Top 10 → Fresh Out 20:30): aim for its end
                s_ = show_at(at, c)
                if s_:
                    lt_ = time.localtime(at); e_ = mins(s_["end"]) or 1440
                    end_ = time.mktime((lt_.tm_year, lt_.tm_mon, lt_.tm_mday, 0, 0, 0, 0, 0, -1)) + e_ * 60
                    if at < end_ < at + left: left = end_ - at
            except Exception: pass
            CTX.update(at=at, fit=left if get_setting(c, "hit_hour", True) and 45 <= left <= 330 else None)
            try: path = take_from_playlist(c, pid, start if st[2] else "continue", ok)
            finally: CTX.update(at=None, fit=None)
            if path and kind == "playlist":     # "play exactly as listed" / shuffle off (like the Top 10): you placed its jingles yourself
                r_ = c.execute("SELECT shuffle, strict FROM playlists WHERE id=?", (pid,)).fetchone()
                self.fixed = bool(r_ and (r_[1] or not r_[0])); self.fixed_pid = pid
        elif kind == "showjingle":                         # sweeper of the show on air (jingles/SHOWS/<show>), else the fallback folder
            s_ = show_at(at, c)
            path = (pick_jingle(c, show_folder(c, at, s_)) if s_ else None) or pick_jingle(c, ref or "SWEEPERS")
        elif kind == "song":
            path = ref
        elif kind == "file":
            path = resolve_file(c, ref)
        elif kind in ("jingle", "id"):
            path = pick_jingle(c, ref)
        elif kind == "voice":            # a listener voice; none that fits (per hour, sender, plays) = the slot is skipped
            path = VOICE_PICK(c, at) if VOICE_PICK else None
        elif kind == "adbreak":          # one sponsor spot per call; the slot's number = spots in this break
            brands = self.ad_brands if getattr(self, "ad_slot", None) == (cid, st[0]) else set()
            self.ad_slot = (cid, st[0]); self.ad_brands = brands
            pl = CTX.get("ad_planned") if CTX.get("ad_planned") is not None else {}
            got = pick_ads(c, at, 1, pl, brands)
            path = got[0] if got else None
            if path:
                r_b = c.execute("SELECT brand FROM ad_spots WHERE path=?", (path,)).fetchone()
                if r_b and r_b[0]: brands.add(r_b[0].strip().lower())
        st[2] = False
        if path and kind in ("playlist", "folder") and is_mixf((c.execute("SELECT folder FROM items WHERE path=?", (path,)).fetchone() or [""])[0]):
            if self.mix_key == key and not mix_only(c, cid): st[0] += 1; st[1] = 0; return "_SKIP_"   # only 1 mixtape per hour
            self.mix_key = key
        return path

def mix_only(c, cid):
    """31 Dec (Gianno: non-stop mixtapes for New Year): an hour plan whose music slots are ALL mix folders may play one mixtape
    after the other (no "1 mixtape per hour" – that rule is for hour plans that mix songs and a mixtape)."""
    refs = [(k, r) for k, r, _a, _s in slots(c, cid) if k in ("playlist", "folder")]
    if not refs: return False
    for k, r in refs:
        if k == "folder" and not is_mixf(r): return False
        if k == "playlist":
            if not str(r).isdigit(): return False
            src = c.execute("SELECT kind, ref FROM playlist_sources WHERE playlist_id=?", (int(r),)).fetchall()
            if not src: return False
            for k2, r2 in src:            # mix folders, or single mixtapes (a playlist in your own order)
                if k2 == "folder" and is_mixf(r2): continue
                if k2 in ("song", "file") and is_mixf((c.execute("SELECT folder FROM items WHERE path=?", (r2,)).fetchone() or [""])[0]): continue
                return False
    return True

def save_clock_state(c, cid, i, left, first):
    c.execute("INSERT OR REPLACE INTO clock_state VALUES(?,?,?,?,?)", (cid, i, left, int(bool(first)), time.time())); c.commit()

def default_setup(c):
    """First run: a test clock built from the folders that exist, scheduled on every hour."""
    if c.execute("SELECT COUNT(*) FROM clocks").fetchone()[0]: return
    folders = [r[0] for r in c.execute("SELECT DISTINCT folder FROM items WHERE section='music' AND folder<>'' ORDER BY folder")]
    cur = c.execute("INSERT INTO clocks(name, color, updated) VALUES('Test clock', '#05A9C6', ?)", (time.time(),)); cid = cur.lastrowid
    sl = [("id", "IDS", 1, "continue")]
    for i, f in enumerate(folders):
        sl.append(("folder", f, 2 if f.upper().startswith("CARIB") else 1, "continue"))
        if i % 3 == 2: sl.append(("jingle", "SWEEPERS", 1, "continue"))
    for i, s in enumerate(sl): c.execute("INSERT INTO clock_slots VALUES(?,?,?,?,?,?)", (cid, i, *s))
    for d in range(7):
        for h in range(24): c.execute("INSERT OR REPLACE INTO schedule VALUES(?,?,?,?)", (d, h, cid, ""))
    c.commit()

# ---------------- API helpers ----------------
def api_playlists(c):
    out = []
    for pid, name, loop, shuffle, rot, strict, ch, chn, cha, chw in c.execute("SELECT id, name, loop, shuffle, rotate, strict, COALESCE(chart,0), COALESCE(chart_num,1), COALESCE(chart_arrows,1), COALESCE(chart_web,1) FROM playlists WHERE name NOT LIKE '@%' ORDER BY name COLLATE NOCASE").fetchall():
        src = [dict(kind=k, ref=r, amount=a or 1) for k, r, a in c.execute("SELECT kind, ref, amount FROM playlist_sources WHERE playlist_id=? ORDER BY pos", (pid,)).fetchall()]
        for s_ in src:
            if s_["kind"] == "file": s_["found"] = bool(resolve_file(c, s_["ref"]))
        songs = playlist_songs(c, pid); st = c.execute("SELECT pos, rounds FROM playlist_state WHERE playlist_id=?", (pid,)).fetchone()
        out.append(dict(id=pid, name=name, loop=bool(loop), shuffle=bool(shuffle), rotate=bool(rot), strict=bool(strict), sources=src, count=len(songs), pos=st[0] if st else 0,
                        chart=bool(ch), chart_num=bool(chn), chart_arrows=bool(cha), chart_web=bool(chw),
                        chart_pos={p: n for p, n in chart_positions(c, pid)} if ch else None))
    return out

def chart_positions(c, pid):
    """A chart counts down: the first song in the list is the highest number, the last song is #1. Jingles get no number."""
    songs = [p for p in playlist_songs(c, pid) if re.match(r"music(-[a-z0-9]+)?/", p)]     # (a theme channel's music-latina/… too)
    return [(p, len(songs) - i) for i, p in enumerate(songs)]
def chart_key(artist, title):
    import unicodedata
    s = unicodedata.normalize("NFKD", ((artist or "") + "|" + (title or "")).lower())
    return re.sub(r"[^a-z0-9|]", "", "".join(ch for ch in s if not unicodedata.combining(ch)))
def chart_week(t=None):
    import datetime as D
    y, w, _ = D.date.fromtimestamp(t or time.time()).isocalendar(); return "%d-W%02d" % (y, w)
def chart_snapshot(c, pid, week=None):
    """This week's list of a chart (kept per week; the same week is overwritten) - the base for ▲ ▼ NEW RE next week."""
    c.execute("CREATE TABLE IF NOT EXISTS chart_weeks(pid INT, week TEXT, items TEXT, t REAL, PRIMARY KEY(pid, week))")
    items = []
    for p, n in chart_positions(c, pid):
        r = c.execute("SELECT artist, title FROM items WHERE path=?", (p,)).fetchone()
        items.append({"pos": n, "path": p, "key": chart_key(*(r or ("", os.path.basename(p))))})
    c.execute("INSERT OR REPLACE INTO chart_weeks VALUES(?,?,?,?)", (pid, week or chart_week(), json.dumps(items), time.time())); c.commit()
def chart_move(c, pid, path, pos, week=None):
    """Movement against the chart of an earlier week: ("up", n) / ("down", n) / ("same", 0) / ("new", 0) / ("re", 0); None = no earlier week yet."""
    c.execute("CREATE TABLE IF NOT EXISTS chart_weeks(pid INT, week TEXT, items TEXT, t REAL, PRIMARY KEY(pid, week))")
    rows = c.execute("SELECT items FROM chart_weeks WHERE pid=? AND week<? ORDER BY week DESC", (pid, week or chart_week())).fetchall()
    if not rows: return None
    r = c.execute("SELECT artist, title FROM items WHERE path=?", (path,)).fetchone(); k = chart_key(*(r or ("", os.path.basename(path))))
    def find(js):
        for x in json.loads(js):
            if x.get("path") == path or x.get("key") == k: return x["pos"]
        return None
    last = find(rows[0][0])
    if last is None: return ("re", 0) if any(find(x[0]) is not None for x in rows[1:]) else ("new", 0)
    return ("up", last - pos) if pos < last else ("down", pos - last) if pos > last else ("same", 0)

def api_save_playlist(c, d):
    name = (d.get("name") or "").strip()
    if not name or name.startswith("@"): raise ValueError("give the playlist a name")
    if d.get("id"):
        pid = int(d["id"]); c.execute("UPDATE playlists SET name=?, loop=?, shuffle=?, rotate=?, strict=?, updated=? WHERE id=?", (name, int(bool(d.get("loop"))), int(bool(d.get("shuffle"))), int(bool(d.get("rotate"))), int(bool(d.get("strict"))), time.time(), pid))
        if "chart" in d:   # a chart always plays exactly as listed, never shuffled
            ch = bool(d.get("chart"))
            c.execute("UPDATE playlists SET chart=?, chart_num=?, chart_arrows=?, chart_web=? WHERE id=?", (int(ch), int(bool(d.get("chart_num", True))), int(bool(d.get("chart_arrows", True))), int(bool(d.get("chart_web", True))), pid))
            if ch: c.execute("UPDATE playlists SET strict=1, shuffle=0, rotate=0 WHERE id=?", (pid,))
    else:
        pid = c.execute("INSERT INTO playlists(name, loop, shuffle, rotate, strict, updated) VALUES(?,?,?,?,?,?)", (name, int(bool(d.get("loop", True))), int(bool(d.get("shuffle", True))), int(bool(d.get("rotate"))), int(bool(d.get("strict"))), time.time())).lastrowid
    c.execute("DELETE FROM playlist_sources WHERE playlist_id=?", (pid,))
    for i, s in enumerate(d.get("sources", [])):
        c.execute("INSERT INTO playlist_sources(playlist_id, pos, kind, ref, amount) VALUES(?,?,?,?,?)", (pid, i, s["kind"], str(s["ref"]), max(1, int(s.get("amount") or 1))))
    c.commit(); return pid

def api_preview_playlist(c, pid):
    """What really plays next: a rotation shows its turns (which source), a randomized playlist with Smart pick shows the
    songs that rested longest first (that is how it picks), an ordered playlist shows its order + position."""
    rot = c.execute("SELECT rotate, shuffle FROM playlists WHERE id=?", (pid,)).fetchone()
    if rot and rot[0]:
        srcs = c.execute("SELECT kind, ref, amount FROM playlist_sources WHERE playlist_id=? ORDER BY pos", (pid,)).fetchall()
        st = c.execute("SELECT ord, pos, rounds FROM playlist_state WHERE playlist_id=?", (pid,)).fetchone()
        try: d = json.loads(st[0]) if st else {}
        except Exception: d = {}
        order = d.get("order") if isinstance(d, dict) and sorted(d.get("order") or []) == list(range(len(srcs))) else list(range(len(srcs)))
        pos = st[1] if st else 0; k = d.get("k", 0) if isinstance(d, dict) else 0
        name = lambda s: (s[1] if s[0] != "playlist" else ((c.execute("SELECT name FROM playlists WHERE id=?", (int(s[1]),)).fetchone() or ["?"])[0]))
        turns = []
        for i, o in enumerate(order):
            if i < pos: continue
            n = max(1, srcs[o][2] or 1) - (k if i == pos else 0)
            turns += [dict(path="", artist="", title="next from " + name(srcs[o]), folder="")] * max(0, n)
        return dict(count=len(turns), pos=0, rounds=st[2] if st else 0, rotation=True, random_next=bool(rot[1]), songs=turns)
    ordl, pos, rounds, loop, shuffle = playlist_order(c, pid)
    if shuffle and get_setting(c, "smart_pick", True):
        H = history(c); ordl = sorted(ordl, key=lambda p_: H["last"].get(p_, 0)); pos = 0
    rows = {r[0]: r for r in c.execute(f"SELECT path, artist, title, folder FROM items WHERE path IN ({','.join('?'*len(ordl[:200]))})", ordl[:200])} if ordl else {}
    return dict(count=len(ordl), pos=pos, rounds=rounds, smart=bool(shuffle and get_setting(c, "smart_pick", True)), songs=[dict(path=p, artist=rows[p][1], title=rows[p][2], folder=rows[p][3]) for p in ordl[:200] if p in rows])

def api_clocks(c):
    out = []
    for cid, name, color, resume, special in c.execute("SELECT id, name, color, resume, COALESCE(special, 0) FROM clocks ORDER BY name COLLATE NOCASE").fetchall():
        out.append(dict(id=cid, name=name, color=color, resume=bool(resume), special=bool(special), slots=[dict(kind=k, ref=r, amount=a, start=s) for k, r, a, s in slots(c, cid)]))
    return out

def api_save_clock(c, d):
    name = (d.get("name") or "").strip()
    if not name: raise ValueError("give the clock a name")
    if d.get("id"):
        cid = int(d["id"]); c.execute("UPDATE clocks SET name=?, color=?, resume=?, special=?, updated=? WHERE id=?", (name, d.get("color", "#05A9C6"), int(bool(d.get("resume"))), int(bool(d.get("special"))), time.time(), cid))
    else:
        cid = c.execute("INSERT INTO clocks(name, color, resume, special, updated) VALUES(?,?,?,?,?)", (name, d.get("color", "#05A9C6"), int(bool(d.get("resume"))), int(bool(d.get("special"))), time.time())).lastrowid
    c.execute("DELETE FROM clock_slots WHERE clock_id=?", (cid,))
    i = 0
    for s in d.get("slots", []):
        ref = str(s.get("ref", ""))
        if s.get("kind") == "playlist" and not (ref.isdigit() and c.execute("SELECT 1 FROM playlists WHERE id=?", (int(ref),)).fetchone()):
            log.warning("clock %s: playlist slot without a (known) playlist (%r) left out", name, ref); continue   # it could only fail on air
        c.execute("INSERT INTO clock_slots VALUES(?,?,?,?,?,?)", (cid, i, s["kind"], ref, int(s.get("amount") or 0), s.get("start", "continue"))); i += 1
    c.commit(); return cid

def api_schedule(c):
    return [dict(day=d, hour=h, clock_id=cid, show=sh) for d, h, cid, sh in c.execute("SELECT day, hour, clock_id, show FROM schedule")]

def api_set_schedule(c, d):
    for cell in d.get("cells", []):
        c.execute("INSERT OR REPLACE INTO schedule VALUES(?,?,?,?)", (int(cell["day"]), int(cell["hour"]), cell.get("clock_id"), cell.get("show", "")))
    c.commit()

def api_folders(c, where="1=1"):
    """where: which stations' songs (engine.station_sql) – Hype Radio sees its own, a theme channel its own + Hype Radio's."""
    music = [r[0] for r in c.execute("SELECT DISTINCT folder FROM items WHERE section='music' AND folder<>'' AND " + where + " ORDER BY folder")]
    all_levels = sorted({"/".join(f.split("/")[:i]) for f in music for i in range(1, len(f.split("/")) + 1)})
    jingles = [r[0] for r in c.execute("SELECT DISTINCT folder FROM items WHERE section='jingles' AND folder<>'' AND " + where + " ORDER BY folder")]
    counts = dict(c.execute("SELECT folder, COUNT(*) FROM items WHERE section='music' AND " + where + " GROUP BY folder").fetchall())
    cnt = {f: sum(n for k, n in counts.items() if k == f or k.startswith(f + "/")) for f in all_levels}
    return dict(music=all_levels, counts=cnt, jingles=jingles)

# ---------------- intro sweepers (sweeper over the start of a song, music ducked) ----------------
def init_overlays(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS overlay_rules(id INTEGER PRIMARY KEY, name TEXT, enabled INT DEFAULT 1,
        match_kind TEXT, match_ref TEXT, jingle_ref TEXT, every INT DEFAULT 1, offset REAL DEFAULT 0.5,
        duck REAL DEFAULT 0.35, min_gap INT DEFAULT 8, pos INT DEFAULT 0);
    """)
    cols = [r[1] for r in c.execute("PRAGMA table_info(items)")]
    for col, typ in [("overlay_path", "TEXT"), ("overlay_at", "REAL"), ("overlay_duck", "REAL"), ("overlay_mode", "TEXT")]:
        if col not in cols: c.execute(f"ALTER TABLE items ADD COLUMN {col} {typ}")
    c.commit()

def in_playlist(c, pid, path):
    return path in set(playlist_songs(c, int(pid)))

def rule_matches(c, rule, it):
    kind, ref = rule["match_kind"], rule["match_ref"] or ""
    f = it.get("folder") or ""
    if kind == "folder" and "*" in ref:                # wildcard: *CLASSICS* = every folder with CLASSICS in its name
        import fnmatch
        return fnmatch.fnmatch(f.upper(), ref.upper())
    if kind == "folder":
        base = ref.split("/")[-1]
        return f == ref or f.startswith(ref + "/") or ("/" in ref and (f == base or f.endswith("/" + base)))
    if kind == "playlist": return in_playlist(c, ref, it["path"])
    if kind == "song": return it.get("path") == ref
    if kind == "any": return True
    return False

def api_overlays(c):
    k = ["id", "name", "enabled", "match_kind", "match_ref", "jingle_ref", "every", "offset", "duck", "min_gap"]
    return [dict(zip(k, r)) for r in c.execute(f"SELECT {','.join(k)} FROM overlay_rules ORDER BY pos, id")]

def api_save_overlays(c, d):
    c.execute("DELETE FROM overlay_rules")
    for i, r in enumerate(d.get("rules", [])):
        c.execute("""INSERT INTO overlay_rules(name, enabled, match_kind, match_ref, jingle_ref, every, offset, duck, min_gap, pos)
                     VALUES(?,?,?,?,?,?,?,?,?,?)""", (r.get("name") or "", int(bool(r.get("enabled", True))), r["match_kind"], str(r.get("match_ref") or ""),
                     r["jingle_ref"], max(1, int(r.get("every") or 1)), float(r.get("offset") or 0), float(r.get("duck") or 0.35), int(r.get("min_gap") or 0), i))
    c.commit()

def resolve_jingle(c, ref, avoid=()):
    """ref = a jingle file (jingles/...), a jingles folder name, or #SHOW (sweepers of the show on air)."""
    if ref == "#SHOW":
        s_ = show_at(time.time(), c)
        r_ = resolve_jingle(c, show_folder(c, time.time(), s_), avoid) if s_ else None
        return r_ or resolve_jingle(c, "SWEEPERS", avoid)
    if re.match(r"jingles(-[a-z0-9]+)?/", ref):            # one jingle file (also a theme channel's jingles-latina/…)
        return ref if c.execute("SELECT 1 FROM items WHERE path=? AND problem IS NULL", (ref,)).fetchone() else None
    rows = [r[0] for r in c.execute("SELECT path FROM items WHERE section='jingles' AND problem IS NULL AND (folder=? OR folder LIKE ?)", (ref, ref + "/%"))]
    fresh = [p for p in rows if p not in avoid] or rows
    return random.choice(fresh) if fresh else None

def song_overlay_path(c, overlay_path):
    """Per-song sweeper; a CLOSE path (D:\\...\\NUMBER 1.MP3) is found by file name in /jingles."""
    if not overlay_path: return None
    if overlay_path.startswith("jingles/"): return overlay_path
    fn = re.split(r"[\\\\/]", overlay_path)[-1].lower()
    r = c.execute("SELECT path FROM items WHERE section='jingles' AND lower(filename)=?", (fn,)).fetchone()
    return r[0] if r else None

# ---------------- shows (from hyperadio.nl) + fixed times ----------------
WEEK = []   # [{day 0=Mon, start "HH:MM", end "HH:MM", title}] – filled by the engine from the website
_SWEEK = {}
def station_of(c):
    """'' = Hype Radio, else the theme channel whose database this is (chan_<id>.db)."""
    try:
        f = next((r[2] for r in c.execute("PRAGMA database_list") if r[1] == "main"), "") or ""
        m = re.search(r"chan_([a-z0-9_]+)\.db$", f)
        return m.group(1) if m else ""
    except Exception: return ""
def week_of(c):
    """The show schedule: Hype Radio's (from hyperadio.nl), or a theme channel's own (website: Shows → Station schedules,
    /var/lib/hype/week_<id>.json, written by the engine every hour). [] = no shows: its non-stop hour plan plays."""
    sid = station_of(c)
    if not sid: return WEEK
    f = "/var/lib/hype/week_%s.json" % sid
    try:
        m = os.path.getmtime(f)
        if _SWEEK.get(sid, (None,))[0] != m: _SWEEK[sid] = (m, json.load(open(f)))
        return _SWEEK[sid][1]
    except Exception: return []

def init_shows(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS show_clocks(title TEXT PRIMARY KEY, clock_id INT);
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, name TEXT, enabled INT DEFAULT 1, days TEXT DEFAULT '0123456',
        at TEXT, kind TEXT, ref TEXT, amount INT DEFAULT 1, hard INT DEFAULT 0, pos INT DEFAULT 0);
    CREATE TABLE IF NOT EXISTS events_done(event_id INT, day TEXT, PRIMARY KEY(event_id, day));
    """); c.commit()

def mins(hhmm):
    h, m = hhmm.split(":"); return int(h) * 60 + int(m)

def show_folder(c, t, s_):
    """The jingles folder of the show on air: SHOWS/<show>. When the clock of that hour is a WEEKEND clock (e.g. NON-STOP
    WEEKEND) and a folder "SHOWS/<show> Weekend" has jingles, that one (its own IDs and sweepers)."""
    base = "SHOWS/" + s_["title"]
    try:
        cid = clock_for(c, t); r = c.execute("SELECT name FROM clocks WHERE id=?", (cid,)).fetchone() if cid else None
        if r and "WEEKEND" in (r[0] or "").upper() and c.execute("SELECT 1 FROM items WHERE section='jingles' AND problem IS NULL AND folder=?", (base + " Weekend",)).fetchone():
            return base + " Weekend"
    except Exception: pass
    return base

SPECIALS = []   # one-off changes for one date (Hype Live → 📅 Programming → ⭐ Specials): [{date, from, to, title}] – set by the engine
def special_at(t):
    """The special on air at time t -> {day, start, end, title, special, t0, t1} or None. A special that ends after midnight
    continues into the next day; to 00:00 = midnight."""
    for sp in SPECIALS:
        try:
            d0 = time.mktime(time.strptime(sp["date"] + " " + sp["from"], "%Y-%m-%d %H:%M"))
            d1 = time.mktime(time.strptime(sp["date"] + " " + sp["to"], "%Y-%m-%d %H:%M"))
            if d1 <= d0: d1 += 86400
            if d0 <= t < d1 and (sp.get("title") or "").strip():
                return {"day": time.localtime(t).tm_wday, "start": sp["from"], "end": sp["to"], "title": sp["title"].strip(), "special": True, "t0": d0, "t1": d1}
        except (KeyError, ValueError, TypeError): continue
    return None

def show_at(t, c=None):
    """The website show on air at time t (handles 23:00–00:00 style ends); a special for that date wins.
    c = a theme channel's database: no Hype Radio shows there."""
    wk = WEEK
    if c is not None:
        wk = week_of(c)
        if wk is not WEEK: wk = wk or []            # a theme channel: only its own shows (Hype Radio's specials are not its)
    if wk is WEEK:
        sp = special_at(t)
        if sp: return sp
    lt = time.localtime(t); m = lt.tm_hour * 60 + lt.tm_min
    for s in wk:
        if s["day"] != lt.tm_wday: continue
        a, b = mins(s["start"]), mins(s["end"]) or 1440
        if b <= a: b = 1440
        if a <= m < b: return s
    return None

_old_clock_for = clock_for
def _nm(x): return re.sub(r"[^a-z0-9]", "", (x or "").lower())
def follow_show(c, s, cid):
    """15 Dec (Gianno: "it must follow automatically"): the hour grid follows the programming.
    A grid hour plan that belongs to ANOTHER show (its name holds that show's name, e.g. "Ora Kayente" or "20:00 REWIND RADIO (Thu)")
    is replaced by the hour plan of the show on air (named like it). Hour plans named after no show ("17:00 WEEKEND (Sat)",
    "NON-STOP WEEKEND", "AFTERNOON") and the show's own variants ("17:00 TRAFFIC JAMZ (Thu, Fri)") stay as the grid has them."""
    cur = _nm(s["title"])
    names = {i: _nm(n) for i, n in c.execute("SELECT id, name FROM clocks")}
    g = names.get(cid, "")
    if not cur or not g or cur in g: return cid
    others = {_nm(x["title"]) for x in week_of(c) if _nm(x["title"]) != cur}
    if not any(o and len(o) >= 4 and o in g for o in others): return cid
    own = [i for i, n in names.items() if n == cur] or sorted((i for i, n in names.items() if cur in n), key=lambda i: len(names[i]))
    return own[0] if own else cid

def clock_for(c, t):
    """0) a SPECIAL hour plan in the grid (29 Dec: "Ozuna Hour" – wins over the website programme), 1) the clock chosen for
    the website show at that time, 2) the hour grid (following the programming), 3) the first clock."""
    try:
        g_ = _old_clock_for(c, t)
        if g_ and (c.execute("SELECT COALESCE(special, 0) FROM clocks WHERE id=?", (g_,)).fetchone() or [0])[0]: return g_
    except Exception as e: log.warning("special clock: %s", e)
    s = show_at(t, c)
    if s:
        r = c.execute("SELECT clock_id FROM show_clocks WHERE title=?", (s["title"],)).fetchone()
        if r and r[0] and c.execute("SELECT 1 FROM clocks WHERE id=?", (r[0],)).fetchone(): return r[0]
    cid = _old_clock_for(c, t)
    if s and cid:
        try: cid = follow_show(c, s, cid)
        except Exception as e: log.warning("follow_show: %s", e)
    return cid

def repeated_hour(t):
    """True in the 2nd run of the hour that repeats when the clocks go back (e.g. the 2nd 02:00-03:00)."""
    a, b = time.localtime(t), time.localtime(t - 3600)
    return a.tm_hour == b.tm_hour and a.tm_yday == b.tm_yday

def runner_key(t, c=None):
    """A new clock run starts every hour and at every show change (e.g. 20:30). (The repeated hour when the clocks go back counts as its own hour.)"""
    lt = time.localtime(t); s = show_at(t, c)
    return (lt.tm_yday, lt.tm_hour + (100 if repeated_hour(t) else 0), s["title"] if s else None, s["start"] if s else None)

def api_shows(c):
    sc = dict(c.execute("SELECT title, clock_id FROM show_clocks").fetchall())
    titles = []
    for s in week_of(c):
        if s["title"] not in titles: titles.append(s["title"])
    days = "Mon Tue Wed Thu Fri Sat Sun".split()
    out = []
    for t in titles:
        when = [f'{days[s["day"]]} {s["start"]}–{s["end"]}' for s in week_of(c) if s["title"] == t]
        out.append(dict(title=t, clock_id=sc.get(t), when=when))
    return dict(shows=out, week=week_of(c))

def api_save_show_clocks(c, d):
    for title, cid in d.get("map", {}).items():
        c.execute("INSERT OR REPLACE INTO show_clocks VALUES(?,?)", (title, int(cid) if cid else None))
    c.commit()

def api_events(c):
    k = ["id", "name", "enabled", "days", "at", "kind", "ref", "amount", "hard"]
    return [dict(zip(k, r)) for r in c.execute(f"SELECT {','.join(k)} FROM events ORDER BY at, pos")]

def api_save_events(c, d):
    keep = []
    for i, e in enumerate(d.get("events", [])):
        at = (e.get("at") or "").strip()
        if not re.match(r"^(\d{1,2}|\*):\d{2}$", at): raise ValueError("time must be like 20:30 (or *:00 = every hour)")
        vals = (e.get("name") or "", int(bool(e.get("enabled", True))), e.get("days") or "0123456", at if at.startswith("*") else at.zfill(5), e["kind"], str(e.get("ref") or ""), (int(e["amount"]) if e.get("amount") is not None and str(e.get("amount")) != "" else 1), int(bool(e.get("hard"))), i)
        if e.get("id"):
            c.execute("UPDATE events SET name=?, enabled=?, days=?, at=?, kind=?, ref=?, amount=?, hard=?, pos=? WHERE id=?", vals + (int(e["id"]),)); keep.append(int(e["id"]))
        else:
            keep.append(c.execute("INSERT INTO events(name, enabled, days, at, kind, ref, amount, hard, pos) VALUES(?,?,?,?,?,?,?,?,?)", vals).lastrowid)
    if keep: c.execute(f"DELETE FROM events WHERE id NOT IN ({','.join('?'*len(keep))})", keep)
    else: c.execute("DELETE FROM events")
    c.commit()

def due_events(c, now, window_end):
    """Enabled events of today whose time falls between now-10 min and window_end, not done today.
    A fixed-time event of tomorrow (e.g. 00:00) is seen from late tonight, so it starts exactly at its time.
    (The hour that repeats when the clocks go back has its own key "… 02 b": its hourly events run again.)"""
    lt = time.localtime(now); day = time.strftime("%Y-%m-%d", lt)
    out = []
    H0 = int(now // 3600) * 3600       # hourly events: counted in real hours, so the repeated hour when the clocks go back gets its own run
    for e in api_events(c):
        if not e["enabled"]: continue
        hh, m = e["at"].split(":"); m = int(m)
        if hh == "*": ts = [H0 + m * 60, H0 + 3600 + m * 60]
        else: ts = [time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + d, int(hh), m, 0, 0, 0, -1)) for d in (0, 1)]   # (+ tomorrow: a 00:00 event is seen from 23:xx)
        for t in ts:
            tl = time.localtime(t)
            if str(tl.tm_wday) not in e["days"]: continue
            key = time.strftime("%Y-%m-%d %H", tl) + (" b" if repeated_hour(t) else "") if hh == "*" else time.strftime("%Y-%m-%d", tl)
            if now - 600 <= t <= window_end and not c.execute("SELECT 1 FROM events_done WHERE event_id=? AND day=?", (e["id"], key)).fetchone():
                out.append(dict(e, t=t, day=key))
    return out


# ---------------- hour preview (a dry run on a copy of the library) ----------------
def slot_label(c, sl, row):
    """The name of the hour-plan row an item came from (the clock view's colours + counts)."""
    if not sl: return "Fixed time"
    kind, ref = sl
    if kind == "playlist":
        n_ = c.execute("SELECT name FROM playlists WHERE id=?", (int(ref),)).fetchone() if str(ref).isdigit() else None
        return n_[0] if n_ else "Playlist"
    if kind == "folder": return str(ref).split("/")[-1] or "Folder"
    if kind == "adbreak": return "Ad break"
    if kind == "id": return "Station ID"
    if kind == "voice": return "Listener voice"
    if kind == "song": return "One song"
    if kind in ("jingle", "showjingle"): return (str(ref).split("/")[-1] if ref else "Jingles") + (" (show)" if kind == "showjingle" else "")
    return kind
def preview_hour(c, day=None, hour=None, clock=None, at=None):
    """What an hour will sound like + warnings. Runs on an in-memory copy, so nothing on air changes. at = an exact hour (voice tracking)."""
    try: return _preview_hour(c, day, hour, clock, at)
    finally: CTX["preview"] = False
def _preview_hour(c, day=None, hour=None, clock=None, at=None):
    mem = sqlite3.connect(":memory:"); c.backup(mem)
    try:                                   # a theme channel's database: the songs come from the attached library (chancfg)
        import chancfg; chancfg.attach_like(c, mem)
    except ImportError: pass
    now = time.time(); start = (int(now) // 3600 + 1) * 3600
    if at: start = int(at)
    elif day is not None and hour is not None:
        t = (int(now) // 3600) * 3600
        for _ in range(24 * 8):
            lt = time.localtime(t)
            if lt.tm_wday == day and lt.tm_hour == hour and t >= now - 3600: start = t; break
            t += 3600
    r = ClockRunner(); r.force_cid = clock; CTX["preview"] = True
    cid = clock or clock_for(mem, start)
    cname = (mem.execute("SELECT name FROM clocks WHERE id=?", (cid,)).fetchone() or ["no clock"])[0]
    recent, arts = [], []
    def akey(a):
        o = [x.strip().lower() for x in re.split(r"\s+(?:x|ft\.?|feat\.?|featuring|vs\.?|&|en|,)\s+|,", a or "", flags=re.I) if x.strip()]
        return [x for x in o if x not in ("club hype", "hype radio", "hype radio tv", "hype")] or o
    HELD = [set()]
    def ok(p_):
        if p_ in recent[-40:] or p_ in HELD[0]: return False
        a = mem.execute("SELECT artist FROM items WHERE path=?", (p_,)).fetchone()
        return not (a and set(akey(a[0])) & set(arts[-12:]))
    def pj(c_, folder):
        rows = [x[0] for x in c_.execute("SELECT path FROM items WHERE section IN ('jingles','ads') AND problem IS NULL AND (folder=? OR folder LIKE ? OR ?='ADS')", (folder, folder + "/%", folder))]
        rows = [x for x in rows if x not in recent[-20:]] or rows
        return random.choice(rows) if rows else None
    t = start; items = []; warn = []
    # fixed times of this hour (top of the hour, Top 10 …) – they play after the song that is on air then
    lt0 = time.localtime(start); evs = []
    for e in api_events(mem):
        if not e["enabled"] or str(lt0.tm_wday) not in e["days"]: continue
        hh, mm = e["at"].split(":")
        if hh == "*" or int(hh) == lt0.tm_hour: evs.append((start + int(mm) * 60, e))
    evs.sort(key=lambda x: x[0]); queue = []
    while t < start + 3600 and len(items) < 60:
        while evs and evs[0][0] <= t + 1:
            et, e = evs.pop(0)
            # 18 Dec: like the engine – a soft liner (not :00) is dropped when a mix played over its time or a jingle was just before it
            if not e["hard"] and not str(e["at"]).endswith(":00") and (queue or (items and (items[-1]["section"] == "jingles" or is_mixf(items[-1]["folder"])))): continue
            if e["kind"] == "jingle": queue += [resolve_jingle(mem, e["ref"])]
            elif e["kind"] == "song": queue += [e["ref"]]
            elif e["kind"] in ("playlist", "folder"):
                pid = int(e["ref"]) if e["kind"] == "playlist" else folder_playlist_id(mem, e["ref"])
                n_ = e["amount"] if e["amount"] and e["amount"] > 0 else len(playlist_songs(mem, pid))
                queue += [take_from_playlist(mem, pid, "start" if i == 0 else "continue", lambda x: True) for i in range(n_)]
            queue = [x for x in queue if x]
        HELD[0] = held_songs(mem, t)
        r.last_slot = None
        fixed_ = bool(queue)
        p_ = queue.pop(0) if queue else r.next(mem, t, ok, pj)
        if not p_: warn.append("Nothing to play from %s on – the clock's slots are empty." % time.strftime("%H:%M", time.localtime(t))); break
        row = mem.execute("SELECT artist, title, folder, section, COALESCE(cue_mix, cue_end, duration, 180) - COALESCE(cue_start, 0), has_video, mode FROM items WHERE path=?", (p_,)).fetchone()
        if not row: break
        ln = max(3.0, row[4] or 180); recent.append(p_); arts.extend(akey(row[0]))
        items.append(dict(t=t, path=p_, fixed=fixed_, artist=row[0], title=row[1], folder=row[2], section=row[3], length=round(ln), mode=row[6], cat=slot_label(mem, None if fixed_ else r.last_slot, row)))
        t += ln
    songs = sum(1 for x in items if x["section"] == "music"); jingles = len(items) - songs
    over = round(t - (start + 3600))
    miss = []
    for k, ref in r.skipped:
        lbl = {"folder": "folder " + ref, "file": "file " + ref, "song": "song " + ref}.get(k)
        if k == "playlist":
            n_ = mem.execute("SELECT name FROM playlists WHERE id=?", (int(ref),)).fetchone() if str(ref).isdigit() else None
            lbl = "playlist " + (n_[0] if n_ else str(ref))
        if k in ("jingle", "id", "showjingle"): lbl = "jingles " + (ref or "")
        if lbl and lbl not in miss: miss.append(lbl)
    if miss: warn.append("Empty, so skipped: " + ", ".join(miss[:8]) + (" …" if len(miss) > 8 else ""))
    if songs < 10: warn.append(f"Only {songs} songs in this hour.")
    if jingles > 8: warn.append(f"{jingles} jingles in one hour – a lot.")
    if over > 90: warn.append(f"The last song runs {over // 60}:{over % 60:02d} into the next hour.")
    return dict(start=start, clock=cname, items=items, songs=songs, jingles=jingles, over=over, warnings=warn,
                smart=bool(get_setting(c, "smart_pick", True)), hit_hour=bool(get_setting(c, "hit_hour", True)))


# ---------------- pad banks (Gianno's own pages of pads) ----------------
def init_pads(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS pad_banks(id INTEGER PRIMARY KEY, name TEXT, pos INT);
    CREATE TABLE IF NOT EXISTS pad_items(bank_id INT, pos INT, path TEXT, label TEXT, color TEXT);
    """); c.commit()
    if not c.execute("SELECT COUNT(*) FROM pad_banks").fetchone()[0]:   # first time: one bank per jingles folder
        for i, (f,) in enumerate(c.execute("SELECT DISTINCT folder FROM items WHERE section='jingles' AND problem IS NULL ORDER BY folder").fetchall()):
            bid = c.execute("INSERT INTO pad_banks(name, pos) VALUES(?,?)", (f.split('/')[-1], i)).lastrowid
            for j, (p_,) in enumerate(c.execute("SELECT path FROM items WHERE section='jingles' AND folder=? AND problem IS NULL ORDER BY title", (f,)).fetchall()):
                c.execute("INSERT INTO pad_items VALUES(?,?,?,?,?)", (bid, j, p_, None, None))
        c.commit()

def sync_folder_banks(c):
    """A pad bank named like a jingles folder (IDS, SWEEPERS, NEW MUSIC …) follows that folder: new files are added at
    the end, deleted ones leave. Your order and colours stay. (Other banks are yours alone.)"""
    folders = {r[0] for r in c.execute("SELECT DISTINCT folder FROM items WHERE section='jingles' AND problem IS NULL")}
    tops = folders | {f.split("/")[0] for f in folders}
    # a theme channel: a bank named like one of ITS jingles folders (IDs, Liners …) follows jingles-<id>/<that folder>
    sid = station_of(c); low = {f.lower(): f for f in tops}
    changed = False
    for bid, name0 in c.execute("SELECT id, name FROM pad_banks").fetchall():
        name = (low.get((sid.upper() + "/" + name0).lower()) if sid else None) or (name0 if name0 in tops else None)
        if not name: continue
        have = [r[0] for r in c.execute("SELECT path FROM pad_items WHERE bank_id=? ORDER BY pos, rowid", (bid,))]
        files = [r[0] for r in c.execute("""SELECT path FROM items WHERE section='jingles' AND problem IS NULL AND (folder=? OR folder LIKE ?)
                                            ORDER BY folder, title COLLATE NOCASE""", (name, name + "/%"))]
        # 11 Dec: gone = the file left the library (deleted / broken) – a pad you dropped in from ANOTHER folder stays;
        # new files go at the END; the pads you have keep their order (positions numbered 0, 1, 2 … again – equal positions
        # made the order jump when a pad was added)
        lib_ok = lambda p_: c.execute("SELECT 1 FROM items WHERE path=? AND problem IS NULL", (p_,)).fetchone() is not None
        gone = [p_ for p_ in have if p_ not in set(files) and not lib_ok(p_)]; new = [p_ for p_ in files if p_ not in set(have)]
        if not gone and not new: continue
        rows = [r for r in c.execute("SELECT path, label, color FROM pad_items WHERE bank_id=? ORDER BY pos, rowid", (bid,)).fetchall() if r[0] not in set(gone)]
        rows += [(p_, None, None) for p_ in new][:max(0, 64 - len(rows))]
        c.execute("DELETE FROM pad_items WHERE bank_id=?", (bid,))
        c.executemany("INSERT INTO pad_items VALUES(?,?,?,?,?)", [(bid, j, r[0], r[1], r[2]) for j, r in enumerate(rows)]); changed = True
    if changed: c.commit()

def api_padbanks(c):
    try: sync_folder_banks(c)
    except Exception: pass
    out = []
    for bid, name in c.execute("SELECT id, name FROM pad_banks ORDER BY pos, id").fetchall():
        items = []
        for p_, label, color in c.execute("SELECT path, label, color FROM pad_items WHERE bank_id=? ORDER BY pos, rowid", (bid,)).fetchall():
            r = c.execute("SELECT title, artist, duration, has_video, section, problem FROM items WHERE path=?", (p_,)).fetchone()
            items.append(dict(path=p_, label=label or (r[0] if r else p_.split('/')[-1]), color=color, duration=r[2] if r else None,
                              has_video=r[3] if r else 0, section=r[4] if r else None, missing=not r or bool(r[5])))
        out.append(dict(id=bid, name=name, items=items))
    return out

def api_save_padbanks(c, d):
    keep = []
    for i, b in enumerate(d.get("banks", [])):
        name = (b.get("name") or "").strip() or f"Bank {i + 1}"
        if b.get("id"): bid = int(b["id"]); c.execute("UPDATE pad_banks SET name=?, pos=? WHERE id=?", (name, i, bid))
        else: bid = c.execute("INSERT INTO pad_banks(name, pos) VALUES(?,?)", (name, i)).lastrowid
        keep.append(bid); c.execute("DELETE FROM pad_items WHERE bank_id=?", (bid,))
        for j, it in enumerate(b.get("items", [])[:64]):
            c.execute("INSERT INTO pad_items VALUES(?,?,?,?,?)", (bid, j, it["path"], it.get("label") or None, it.get("color") or None))
    if keep:
        q = ",".join("?" * len(keep))
        c.execute(f"DELETE FROM pad_items WHERE bank_id NOT IN ({q})", keep); c.execute(f"DELETE FROM pad_banks WHERE id NOT IN ({q})", keep)
    c.commit()

# ---------------- on-screen items (New Music, Throwback … images on TV when a song from a folder plays) ----------------
SCREEN_DIR = "/srv/hype/branding/screen"
# ---------------- sponsor spots / ad breaks ----------------
def init_ads(c):
    c.execute("""CREATE TABLE IF NOT EXISTS ad_spots(id INTEGER PRIMARY KEY, brand TEXT, path TEXT, start_day TEXT, end_day TEXT,
                 per_day INT DEFAULT 4, days TEXT DEFAULT '0123456', hours TEXT DEFAULT '', enabled INT DEFAULT 1, pos INT DEFAULT 0)"""); c.commit()

def ad_window(sp, t):
    """(start, end) of the hours this spot may play on the day of t ('' = 07:00–24:00; '16-18'; '22-2' over midnight)."""
    lt = time.localtime(t); day0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    m = re.match(r"^\s*(\d{1,2})\s*-\s*(\d{1,2})\s*$", sp.get("hours") or "")
    a, b = (int(m.group(1)), int(m.group(2))) if m else (7, 24)
    if b <= a: b += 24
    return day0 + a * 3600, day0 + b * 3600

HL_DEALS = []   # sponsor deals from Hype Live (?hype_studio_sponsors): set by the engine every 10 min, kept in /var/lib/hype/hl_sponsors.json
def deal_for(sp):
    """The Hype Live deal this spot belongs to (its brand matches the sponsor's name or spot names), or None."""
    b = (sp.get("brand") or "").strip().lower()
    if not b: return None
    for d in HL_DEALS:
        if b in [x.strip().lower() for x in (d.get("brands") or []) + [d.get("name") or ""]]: return d
    return None
def ad_windows(hours, t):
    """[(start, end)] of the day of t: '' = 07–24, '16-18', '07-12,16-23', '22-2' over midnight."""
    lt = time.localtime(t); day0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1)); out = []
    for part in (hours or "").split(","):
        m = re.match(r"^\s*(\d{1,2})\s*-\s*(\d{1,2})\s*$", part)
        if not m: continue
        a, b = int(m.group(1)), int(m.group(2))
        if b <= a: b += 24
        out.append((day0 + a * 3600, day0 + b * 3600))
    return out or [(day0 + 7 * 3600, day0 + 24 * 3600)]
def eff_spot(sp):
    """A spot with its Hype Live deal applied (dates, days, hours, per day, paused) – the deal wins over the row."""
    d = deal_for(sp)
    if not d: return dict(sp, deal=None)
    return dict(sp, deal=d, start_day=d.get("start") or "", end_day=d.get("end") or "", days=d.get("days") or "0123456",
                hours=d.get("hours") or "", per_day=int(d.get("spots_per_day") or 0), enabled=bool(sp["enabled"]) and not d.get("paused"))

def ad_spots(c):
    init_ads(c)
    k = ["id", "brand", "path", "start_day", "end_day", "per_day", "days", "hours", "enabled"]
    return [dict(zip(k, r)) for r in c.execute(f"SELECT {','.join(k)} FROM ad_spots ORDER BY pos, id")]

def ad_played_today(c, t=None):
    """Plays per spot file today (from the as-run log)."""
    lt = time.localtime(t or time.time()); day0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    return dict(c.execute("SELECT path, COUNT(*) FROM asrun WHERE started >= ? AND kind != 'music' GROUP BY path", (day0,)).fetchall())

def pick_ads(c, t, n, planned=None, avoid_brands=None):
    """The n spots that are most 'behind schedule' at time t (X per day spread over their hours), max. 1 per brand,
    never longer than the max. break length together. planned = {path: count} already in Up next (counted as played)."""
    planned = planned if planned is not None else {}; avoid_brands = set(avoid_brands or ())
    lt = time.localtime(t); today = time.strftime("%Y-%m-%d", lt)
    played = ad_played_today(c, t); max_len = float(get_setting(c, "ad_max_len", 150)); out = []; total = 0.0
    cand = []; spots = [eff_spot(s) for s in ad_spots(c)]; seen_deal = set()
    # a sponsor with a Hype Live deal: its X spots per day count for all its spot files together (the least played file goes)
    order = sorted(spots, key=lambda s: played.get(s["path"], 0) + planned.get(s["path"], 0))
    for sp in order:
        if not sp["enabled"] or not sp["path"]: continue
        if sp["start_day"] and today < sp["start_day"]: continue
        if sp["end_day"] and today > sp["end_day"]: continue
        if str(lt.tm_wday) not in (sp["days"] or "0123456"): continue
        wins = ad_windows(sp["hours"], t)
        if not any(a <= t < b for a, b in wins): continue
        dl = sp.get("deal")
        if dl:
            if dl.get("id") in seen_deal: continue
            seen_deal.add(dl.get("id"))
            files = [s["path"] for s in spots if s.get("deal") and s["deal"].get("id") == dl.get("id")]
            done = sum(played.get(p, 0) + planned.get(p, 0) for p in set(files))
        else: done = played.get(sp["path"], 0) + planned.get(sp["path"], 0)
        r = c.execute("SELECT COALESCE(cue_end, duration, 30) - COALESCE(cue_start, 0) FROM items WHERE path=? AND problem IS NULL", (sp["path"],)).fetchone()
        if not r: continue
        if done >= (sp["per_day"] or 0): continue
        tot = sum(b - a for a, b in wins); el = sum(max(0, min(t, b) - a) for a, b in wins)
        target = (sp["per_day"] or 0) * min(1.0, el / max(1.0, tot))
        cand.append((target - done + 0.5, sp, float(r[0] or 30)))
    for score, sp, ln in sorted(cand, key=lambda x: -x[0]):
        if len(out) >= n: break
        br = (sp["brand"] or "").strip().lower()
        if br and br in avoid_brands: continue
        if out and total + ln > max_len: continue
        out.append(sp["path"]); total += ln; avoid_brands.add(br); planned[sp["path"]] = planned.get(sp["path"], 0) + 1
    return out

def api_save_ads(c, d):
    init_ads(c); c.execute("DELETE FROM ad_spots")
    for i, s in enumerate(d.get("spots", [])):
        hrs = str(s.get("hours") or "").strip()
        if hrs and not re.match(r"^\d{1,2}\s*-\s*\d{1,2}$", hrs): raise ValueError("hours must be like 16-18 (or empty = 07–24)")
        for k in ("start_day", "end_day"):
            if s.get(k) and not re.match(r"^\d{4}-\d{2}-\d{2}$", str(s[k])): raise ValueError("dates must be like 2026-11-01")
        c.execute("INSERT INTO ad_spots(brand, path, start_day, end_day, per_day, days, hours, enabled, pos) VALUES(?,?,?,?,?,?,?,?,?)",
                  ((s.get("brand") or "").strip()[:60], s.get("path") or "", s.get("start_day") or "", s.get("end_day") or "", max(0, min(96, int(s.get("per_day") or 0))),
                   "".join(ch for ch in "0123456" if ch in str(s.get("days") if s.get("days") is not None else "0123456")), hrs, int(bool(s.get("enabled", True))), i))
    for k, lo, hi in (("ad_max_len", 15, 600), ("ad_max_spots", 1, 10)):
        if k in d: set_setting(c, k, max(lo, min(hi, float(d[k]))))
    c.commit()

def init_screen(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS screen_rules(id INTEGER PRIMARY KEY, name TEXT, enabled INT DEFAULT 1, trigger TEXT, ref TEXT,
        file TEXT, delay REAL DEFAULT 3, duration REAL DEFAULT 10, every INT DEFAULT 1, min_gap INT DEFAULT 0, where_ TEXT DEFAULT 'all', pos INT DEFAULT 0);
    """)
    cols = [r[1] for r in c.execute("PRAGMA table_info(screen_rules)")]
    if "days" not in cols: c.execute("ALTER TABLE screen_rules ADD COLUMN days TEXT DEFAULT '0123456'")
    if "hours" not in cols: c.execute("ALTER TABLE screen_rules ADD COLUMN hours TEXT DEFAULT ''")
    c.commit()

def rule_now(r, t=None):
    """Is an ON SCREEN rule allowed now? days = '0123456' (Mon = 0), hours = '' (all day) or '16-18' (from 16:00 to 18:00; '22-2' over midnight)."""
    lt = time.localtime(t or time.time())
    if str(lt.tm_wday) not in (r.get("days") or "0123456"): return False
    m = re.match(r"^\s*(\d{1,2})\s*-\s*(\d{1,2})\s*$", r.get("hours") or "")
    if not m: return True
    a, b = int(m.group(1)), int(m.group(2))
    return (a <= lt.tm_hour < b) if a < b else (lt.tm_hour >= a or lt.tm_hour < b)

def api_screen_rules(c):
    k = ["id", "name", "enabled", "trigger", "ref", "file", "delay", "duration", "every", "min_gap", "where_", "days", "hours"]
    return [dict(zip(k, r)) for r in c.execute(f"SELECT {','.join(k)} FROM screen_rules ORDER BY pos, id")]

def api_save_screen_rules(c, d):
    c.execute("DELETE FROM screen_rules")
    for i, r in enumerate(d.get("rules", [])):
        if r.get("trigger") == "time" and not re.match(r"^(\d{1,2}|\*):\d{2}$", str(r.get("ref") or "")): raise ValueError("time must be like 20:30 or *:15")
        hrs = str(r.get("hours") or "").strip()
        if hrs and not re.match(r"^\d{1,2}\s*-\s*\d{1,2}$", hrs): raise ValueError("hours must be like 16-18 (or empty = all day)")
        days = "".join(ch for ch in "0123456" if ch in str(r.get("days") if r.get("days") is not None else "0123456"))
        c.execute("""INSERT INTO screen_rules(name, enabled, trigger, ref, file, delay, duration, every, min_gap, where_, pos, days, hours) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (r.get("name") or "", int(bool(r.get("enabled", True))), r.get("trigger") or "folder", str(r.get("ref") or ""), r.get("file") or "",
                   float(r.get("delay") or 0), float(r.get("duration") or 0), max(1, int(r.get("every") or 1)), int(r.get("min_gap") or 0), r.get("where_") or "all", i,
                   days, hrs))
    c.commit()

def screen_files():
    os.makedirs(SCREEN_DIR, exist_ok=True)
    return sorted(f for f in os.listdir(SCREEN_DIR) if re.search(r"\.(png|jpe?g|gif|webp|webm|mp4|mov)$", f, re.I))


# ---------------- week view (Planning → Week) ----------------
def _folder_paths(c, ref):
    """The songs a folder slot can play (same rules as a playlist folder source), without creating anything."""
    w, a = folder_where(ref)
    rows = c.execute(f"""SELECT path, folder, mtime FROM items WHERE section='music' AND problem IS NULL AND mode IS NOT NULL AND {w}""", a).fetchall()
    if any((f or "").startswith(ref + "/") for _, f, _m in rows): rows = [r for r in rows if r[1] != ref]
    return rows

def _date_clock(c, t):
    """The clock chosen for this one date + hour (Planning → Week → "only this date"), else None."""
    try:
        lt = time.localtime(t)
        r = c.execute("SELECT clock_id FROM schedule_date WHERE date=? AND hour=?", (time.strftime("%Y-%m-%d", lt), lt.tm_hour)).fetchone()
        if r and r[0] and c.execute("SELECT 1 FROM clocks WHERE id=?", (r[0],)).fetchone(): return r[0]
    except sqlite3.OperationalError: pass
    return None

def _clock_of(c, t):
    """(clock id, 'date' | 'show' | 'grid') for time t – the same choice clock_for makes."""
    dc = _date_clock(c, t)
    if dc: return dc, "date"
    s = show_at(t, c)
    if s:
        r = c.execute("SELECT clock_id FROM show_clocks WHERE title=?", (s["title"],)).fetchone()
        if r and r[0] and c.execute("SELECT 1 FROM clocks WHERE id=?", (r[0],)).fetchone(): return r[0], "show"
    g = _old_clock_for(c, t)
    if s and g:
        f = follow_show(c, s, g)
        if f != g: return f, "show"          # the grid followed the programming (15 Dec)
    return g, "grid"

def api_week(c, w=0):
    """The week Mon–Sun (w = weeks from now): per hour the show and clock, the clocks' mix folders, fixed times,
    and warnings for the coming 7 days (empty playlists/folders, no new mix uploaded, …)."""
    now = time.time(); lt = time.localtime(now)
    mon = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday - lt.tm_wday + 7 * int(w), 0, 0, 0, 0, 0, -1))
    days = []
    for d in range(7):
        t0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday - lt.tm_wday + 7 * int(w) + d, 0, 0, 0, 0, 0, -1))
        hrs = []
        for h in range(24):
            t = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday - lt.tm_wday + 7 * int(w) + d, h, 0, 0, 0, 0, -1))
            cid, via = _clock_of(c, t)
            r = c.execute("SELECT clock_id FROM schedule WHERE day=? AND hour=?", (d, h)).fetchone()
            sc_ = None
            if s_ := show_at(t, c):
                r2 = c.execute("SELECT clock_id FROM show_clocks WHERE title=?", (s_["title"],)).fetchone(); sc_ = r2[0] if r2 else None
            h30 = None
            s30 = show_at(t + 1800, c)
            if s30 and s30["start"].endswith(":30") and int(s30["start"][:2]) == h:     # a show that starts on the half hour (Fresh Out 20:30)
                c30, v30 = _clock_of(c, t + 1800)
                r3 = c.execute("SELECT clock_id FROM show_clocks WHERE title=?", (s30["title"],)).fetchone()
                h30 = dict(clock_id=c30, via=v30, show=s30["title"], show_clock=r3[0] if r3 else None)
            hrs.append(dict(h=h, clock_id=cid, via=via, grid=r[0] if r else None, show_clock=sc_, h30=h30))
        days.append(dict(date=time.strftime("%Y-%m-%d", time.localtime(t0)), hours=hrs,
                         shows=[dict(start=s["start"], end=s["end"], title=s["title"]) for s in week_of(c) if s["day"] == d]))
    clocks = {}
    for cid, name, color in c.execute("SELECT id, name, color FROM clocks"):
        mix = [r for k, r, a in c.execute("SELECT kind, ref, amount FROM clock_slots WHERE clock_id=? ORDER BY pos", (cid,)) if k == "folder" and is_mixesf(r) and "/" in (r or "")]
        clocks[cid] = dict(id=cid, name=name, color=color, mix=mix[0] if mix else None)
    # ---- warnings for the next 7 days ----
    names = "Mon Tue Wed Thu Fri Sat Sun".split()
    pl_empty, fold_rows, warn, seen = {}, {}, [], {}
    def add(key, level, text, t, cid=None):
        if key in seen: seen[key]["n"] += 1; return
        lt_ = time.localtime(t)
        seen[key] = dict(level=level, text=text, day=lt_.tm_wday, hour=lt_.tm_hour, when=f"{names[lt_.tm_wday]} {lt_.tm_hour:02d}:00",
                         date=time.strftime("%Y-%m-%d", lt_), clock_id=cid, n=1); warn.append(seen[key])
    def frows(ref):
        if ref not in fold_rows: fold_rows[ref] = _folder_paths(c, ref)
        return fold_rows[ref]
    def plname(pid):
        r = c.execute("SELECT name FROM playlists WHERE id=?", (pid,)).fetchone(); return r[0] if r else f"#{pid}"
    H0 = (int(now) // 3600) * 3600
    for i in range(168):
        t = H0 + i * 3600; cid, _via = _clock_of(c, t)
        if not cid: add("noclock", "warn", "No hour plan – nothing to play.", t); continue
        if _via == "grid":
            lt_ = time.localtime(t); g_ = c.execute("SELECT clock_id FROM schedule WHERE day=? AND hour=?", (lt_.tm_wday, lt_.tm_hour)).fetchone()
            if not (g_ and g_[0] and c.execute("SELECT 1 FROM clocks WHERE id=?", (g_[0],)).fetchone()):
                add(("empty", lt_.tm_wday, lt_.tm_hour), "bad", f"No hour plan chosen for this hour – {clocks.get(cid, {}).get('name', 'the first plan')} plays instead. Click the hour and choose one.", t, cid)
        cn = clocks.get(cid, {}).get("name", f"#{cid}")
        for kind, ref, amount in c.execute("SELECT kind, ref, amount FROM clock_slots WHERE clock_id=? ORDER BY pos", (cid,)).fetchall():
            if kind == "playlist" and str(ref).isdigit():
                pid = int(ref)
                if pid not in pl_empty: pl_empty[pid] = not playlist_songs(c, pid)
                if pl_empty[pid]: add(("pl", cid, pid), "warn", f'Hour plan {cn}: playlist "{plname(pid)}" is empty – that slot is skipped.', t, cid)
            elif kind == "folder":
                rows = frows(ref); dated = is_mixesf(ref) and "/" in (ref or "") and "MIXTAPES" not in (ref or "").upper()
                if not rows:
                    if dated: add(("mix", ref, time.strftime("%Y-%m-%d", time.localtime(t))), "bad", f"No mix uploaded in {ref} – the rest of the hour plan plays instead.", t, cid)
                    else: add(("fold", cid, ref), "warn", f"Hour plan {cn}: folder {ref} is empty – that slot is skipped.", t, cid)
                elif dated:
                    newest = max((m or 0) for _p, _f, m in rows)
                    if newest < t - 6 * 86400:
                        last = c.execute(f"SELECT MAX(started) FROM asrun WHERE path IN ({','.join('?' * len(rows))})", [p for p, _f, _m in rows]).fetchone()[0]
                        if last and last > t - 8 * 86400:
                            add(("old", ref, time.strftime("%Y-%m-%d", time.localtime(t))), "warn",
                                f"{ref}: no new mix since last time (aired {time.strftime('%a %d %b', time.localtime(last))}) – the same mix plays again.", t, cid)
    for e in api_events(c):
        if not e["enabled"]: continue
        bad = (e["kind"] == "playlist" and str(e["ref"]).isdigit() and not playlist_songs(c, int(e["ref"]))) or \
              (e["kind"] == "jingle" and not resolve_jingle(c, e["ref"])) or \
              (e["kind"] == "song" and not c.execute("SELECT 1 FROM items WHERE path=? AND problem IS NULL", (e["ref"],)).fetchone()) or \
              (e["kind"] == "folder" and not frows(e["ref"]))
        if bad: add(("ev", e["id"]), "warn", f'Fixed time "{e["name"] or e["at"]}" ({e["at"]}): nothing to play – check it under Fixed times.', now)
    order = {"bad": 0, "warn": 1}
    warn.sort(key=lambda x: (order.get(x["level"], 2), x["date"], x["hour"]))
    evs = [dict(name=e["name"], at=e["at"], days=e["days"]) for e in api_events(c) if e["enabled"]]
    return dict(week=int(w), monday=time.strftime("%Y-%m-%d", time.localtime(mon)), days=days, clocks=list(clocks.values()),
                events=evs, warnings=warn[:30], show_clocks=dict(c.execute("SELECT title, clock_id FROM show_clocks WHERE clock_id IS NOT NULL").fetchall()))


_show_clock_for = clock_for
def clock_for(c, t):
    """0) a clock chosen for this one date + hour, then the show clock, the hour grid, the first clock."""
    return _date_clock(c, t) or _show_clock_for(c, t)

def api_set_schedule_date(c, d):
    """cells [{date: 'YYYY-MM-DD', hour, clock_id (None = back to the normal week)}]"""
    for cell in d.get("cells", []):
        dt = str(cell["date"])
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", dt): raise ValueError("bad date")
        if cell.get("clock_id"): c.execute("INSERT OR REPLACE INTO schedule_date VALUES(?,?,?)", (dt, int(cell["hour"]), int(cell["clock_id"])))
        else: c.execute("DELETE FROM schedule_date WHERE date=? AND hour=?", (dt, int(cell["hour"])))
    c.execute("DELETE FROM schedule_date WHERE date < ?", (time.strftime("%Y-%m-%d", time.localtime(time.time() - 14 * 86400)),))
    c.commit()


# ---------------- hold back the songs of a "play exactly as listed" playlist (Top 10) around the hour it plays ----------------
_HOLD = {}
def strict_runs(c, t0, t1):
    """Hour-plan runs starting between t0 and t1 that contain a 'play exactly as listed' playlist: [(start, music paths, seconds)]."""
    out = []; b = int(t0 // 1800) * 1800
    while b <= t1:
        if b % 3600 == 0 or runner_key(b) != runner_key(b - 1):
            cid = clock_for(c, b)
            for kind, ref, amount, start in (slots(c, cid) if cid else []):
                if kind != "playlist" or not str(ref).isdigit(): continue
                r = c.execute("SELECT strict FROM playlists WHERE id=?", (int(ref),)).fetchone()
                if not (r and r[0]): continue
                ps = playlist_songs(c, int(ref))
                music = {p_ for p_ in ps if c.execute("SELECT 1 FROM items WHERE path=? AND section='music'", (p_,)).fetchone()}
                out.append((b, music, sum(song_lens(c, ps).values())))
        b += 1800
    return out

def held_songs(c, at):
    """Songs that the normal rotation leaves alone at time 'at': from X min before such a playlist's hour until Y min after it ended
    (Settings → Rotation: 'Countdown songs held back')."""
    try:
        before = float(get_setting(c, "strict_hold_before", 60)) * 60; after = float(get_setting(c, "strict_hold_after", 60)) * 60
        if before <= 0 and after <= 0: return set()
        key = (int(at // 300), before, after)
        if key in _HOLD: return _HOLD[key]
        held = set()
        for b, music, dur in strict_runs(c, at - after - 7200, at + before):
            if b - before <= at <= b + dur + after: held |= music
        if len(_HOLD) > 200: _HOLD.clear()
        _HOLD[key] = held
        return held
    except Exception as e:
        log.warning("held songs: %s", e); return set()
