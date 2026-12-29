#!/usr/bin/env python3
"""Hype Studio guard – watches radio + TV around the clock, repairs what it can by itself, and reports to Hype Live.

Every 5 s it checks:
  radio   – Liquidsoap answers + the on-air level (silence = peak under -50 dB)
  engine  – the playout engine answers (/api/state)
  tv      – OBS is streaming and the TV stream (HLS) keeps getting new pieces
  stream  – the radio mount on Icecast exists
Repairs (each part at most 3 times per 30 minutes, then it only alarms):
  silence 25 s           → restart the engine (it queues the music again)
  still silent 60 s      → restart the radio (the engine restarts with it)
  Liquidsoap not answering 20 s → restart the radio
  engine not answering 30 s     → restart the engine
  OBS not streaming 20 s        → start streaming; OBS not answering 60 s → restart OBS
  no new TV pieces 20 s         → restart the TV ladder
  TV picture black 90 s / frozen 2 min (not LIVE) → restart OBS (the radio is not touched)
  TV without sound 60 s (the radio plays, not LIVE) → reconnect the sound: restart the radio when it no longer sends to the
                                  audio bus, else OBS (4 Nov: after the audio bus restarted, OBS stayed connected to nothing)
Every 60 s a heartbeat goes to Hype Live (when a key is set): https://www.hyperadio.nl/?hype_studio=KEY (JSON).
Pause (deploys): touch /run/hype/guard_pause  (ignored when older than 15 min).
Status for the panel: /var/lib/hype/guard.json · settings: /var/lib/hype/guard_conf.json
"""
import json, os, re, socket, subprocess, time, urllib.request, logging, collections, sys
sys.path.insert(0, "/opt/hype")
import chancfg

STATUS = "/var/lib/hype/guard.json"
CONF = "/var/lib/hype/guard_conf.json"
PAUSE = "/run/hype/guard_pause"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("guard")
logging.getLogger("obsws_python").setLevel(logging.WARNING)   # (it logs the password on every connect)

DEFAULT = {"hl_url": "https://www.hyperadio.nl/", "hl_key": "", "heartbeat": True, "repair": True}
HL_SYNC, HL_KNOWN, HL_ACKS = "/var/lib/hype/hl_sync.json", "/var/lib/hype/hl_known.json", "/var/lib/hype/hl_acks.json"
HL_POKE, HL_SCHED, HL_WANT = "/var/lib/hype/hl_poke", "/var/lib/hype/hl_schedule_version", "/var/lib/hype/hl_want_covers.json"

def hl_key(c, kind="write"):
    """Hype Live 2.40 has a read key (r…) and a write key (w…); the write key also reads. The old single key keeps
    working until Gianno switches it off in Hype Live."""
    if kind == "read": return c.get("hl_key_read") or c.get("hl_key_write") or c.get("hl_key") or ""
    return c.get("hl_key_write") or c.get("hl_key") or ""

def conf():
    try: return dict(DEFAULT, **json.load(open(CONF)))
    except Exception: return dict(DEFAULT)

def telnet(cmd, timeout=3, port=1234):
    s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    try:
        s.sendall((cmd + "\nquit\n").encode()); buf = b""
        while b"END" not in buf and b"Bye" not in buf:
            b_ = s.recv(4096)
            if not b_: break
            buf += b_
        return buf.decode("utf-8", "replace").split("\r\n")[0].strip()
    finally: s.close()

def http_json(url, timeout=4):
    return json.loads(urllib.request.urlopen(url, timeout=timeout).read())

_OBS = {"cl": None}
def obs_streaming():
    """(streaming?, client) – one connection, made again when it breaks."""
    import obsws_python as obs
    for _ in range(2):
        try:
            if _OBS["cl"] is None:
                c = json.load(open("/etc/hype/engine.json"))
                _OBS["cl"] = obs.ReqClient(host="127.0.0.1", port=4455, password=c["obs_password"], timeout=4)
            return bool(_OBS["cl"].get_stream_status().output_active), _OBS["cl"]
        except Exception:
            _OBS["cl"] = None
    return None, None

def obs_running(cl):
    """Is OBS really working (7 Dec)? It renders and sends frames (over 2 s: ≥ 80 % of the frames it should), and if a music video
    is on screen, its clip plays on (its position moves). False = stuck (or not answering) -> the frozen-picture restart stays."""
    if cl is None: return False
    try:
        s1 = cl.get_stats(); time.sleep(2.0); s2 = cl.get_stats()
        fps = float(getattr(s1, "active_fps", 0) or 25) or 25
        rend = s2.render_total_frames - s1.render_total_frames; outp = s2.output_total_frames - s1.output_total_frames
        if rend < 0.8 * fps * 2 or outp < 0.8 * fps * 2: return False
        scene = cl.get_current_program_scene().scene_name
        if scene == "Music video":
            on = [i["sourceName"] for i in cl.get_scene_item_list("Music video").scene_items
                  if i["sceneItemEnabled"] and i["sourceName"] in ("Clip A", "Clip B")]
            for n in on:
                st = cl.get_media_input_status(n)
                if st.media_state != "OBS_MEDIA_STATE_PLAYING": continue
                c1 = st.media_cursor or 0; time.sleep(1.0); c2 = cl.get_media_input_status(n).media_cursor or 0
                if c2 - c1 < 500: return False          # the clip does not move on: stuck
        return True
    except Exception: return False

def black_is_video(cl):
    """A black TV picture while a music video plays on (its clip moves, OBS makes all its frames) = a dark video, not a stuck OBS.
    Only for the Music video scene: a black Hype Screen or show is still a reason to restart."""
    if cl is None: return False
    try:
        if cl.get_current_program_scene().scene_name != "Music video": return False
        sc = cl.get_scene_item_list("Music video").scene_items
        if not any(i["sceneItemEnabled"] and i["sourceName"] in ("Clip A", "Clip B") and
                   cl.get_media_input_status(i["sourceName"]).media_state == "OBS_MEDIA_STATE_PLAYING" for i in sc): return False
        return obs_running(cl)
    except Exception: return False

def seg_age():
    d = "/dev/shm/hls/v0"
    try:
        t = max((os.path.getmtime(os.path.join(d, f)) for f in os.listdir(d) if f.endswith(".ts")), default=0)
        return round(time.time() - t, 1) if t else None
    except OSError: return None

def tv_sound_db():
    """Loudness of the newest piece of the TV stream (~2 s): what TV viewers hear right now. None = not measurable."""
    d = "/dev/shm/hls/vaudio" if os.path.isdir("/dev/shm/hls/vaudio") else "/dev/shm/hls/v0"    # the TV's own audio track
    try:
        f = max((os.path.join(d, x) for x in os.listdir(d) if x.endswith(".ts")), key=os.path.getmtime)
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", f, "-vn", "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=20)
        for line in r.stderr.splitlines():
            if "mean_volume:" in line: return float(line.split("mean_volume:")[1].split()[0])
    except Exception: pass
    return None

def tv_frame():
    """A small grey picture of the newest TV piece (360p quality): what viewers see right now. None = not readable."""
    d = "/dev/shm/hls/v3"
    try:
        f = max((os.path.join(d, x) for x in os.listdir(d) if x.endswith(".ts")), key=os.path.getmtime)
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", f, "-frames:v", "1", "-vf", "scale=160:90,format=gray",
                            "-f", "rawvideo", "-"], capture_output=True, timeout=20)
        return r.stdout if len(r.stdout) == 160 * 90 else None
    except Exception: return None

def changed_px(a, b):
    """How many pixels clearly differ between two pictures (video noise ignored)."""
    return sum(1 for x, y in zip(a, b) if abs(x - y) > 12)

def pulse_clients():
    """Who is connected to the audio bus: (Liquidsoap's outputs, OBS's captures)."""
    env = dict(os.environ, XDG_RUNTIME_DIR="/run/hype")
    def n(kind):
        try: return len([l for l in subprocess.run(["pactl", "list", "short", kind], capture_output=True, text=True, timeout=10, env=env).stdout.splitlines() if l.strip()])
        except Exception: return -1
    return n("sink-inputs"), n("source-outputs")

def systemctl(*a):
    return subprocess.run(["systemctl", *a], capture_output=True, text=True, timeout=60).returncode == 0

class Guard:
    def __init__(self):
        self.since = {}                    # problem id -> since (time)
        self.done = collections.defaultdict(list)   # part -> restart times
        self.events = collections.deque(maxlen=40)  # what happened (shown in the panel + sent to Hype Live)
        self.state = {}
        self.hb_t = 0; self.hb = {"ok": None, "t": 0, "answer": ""}
        self.tick_t = 0; self.tk = {"ok": None, "t": 0, "fails": 0, "error": ""}
        self.step = {}
    def check_restreamers(self):
        """17 Dec (Gianno): tell when a NEW restreamer starts copying the TV stream (the engine finds them: Hype Studio's own
        restreamers.json, masked addresses). The ones already there when this started are known – no message for them."""
        F, T = "/var/lib/hype/restreamers.json", "/var/lib/hype/restreamers_told.json"
        try: rs = json.load(open(F))
        except Exception: return
        try: told = set(json.load(open(T)))
        except Exception: told = None
        first = told is None; told = told or set()
        for h, x in rs.items():
            if h in told: continue
            told.add(h)
            if not first and not x.get("known"):
                self.event("warn", "New restreamer: %s (%s) is copying the TV stream nonstop – not counted as a viewer" % (x.get("host", "?"), x.get("ua") or "unknown player"))
        try:
            with open(T, "w") as f: json.dump(sorted(told), f)
        except OSError: pass
    def event(self, level, text):
        e = {"t": time.time(), "level": level, "text": text}; self.events.appendleft(e); log.info("%s: %s", level, text)
        try:       # kept for the week report (Hype Studio → History → Week report)
            with open("/var/lib/hype/guard_events.jsonl", "a") as f: f.write(json.dumps(e) + "\n")
        except OSError: pass
    def bad(self, pid, is_bad):
        if is_bad: self.since.setdefault(pid, time.time())
        else:
            # (the TV picture is checked every 30 s: one dark moment of a video or the Hype Screen = no message, 19 Nov)
            if pid in self.since and time.time() - self.since[pid] > (65 if pid == "tv_black" else 10): self.event("ok", PIDS.get(pid, pid) + " – fine again")
            self.since.pop(pid, None); self.step.pop(pid, None)
        return time.time() - self.since[pid] if is_bad else 0
    def may_restart(self, part):
        now = time.time(); self.done[part] = [t for t in self.done[part] if now - t < 1800]
        return len(self.done[part]) < 3
    def restart(self, part, unit, why):
        if not conf().get("repair", True): return self.event("warn", f"{why} – automatic repair is off")
        if not self.may_restart(part):
            if self.step.get(part + "_gaveup") is None:
                self.step[part + "_gaveup"] = 1; self.event("bad", f"{why} – restarted 3× in 30 min, stopped trying: needs you")
            return
        self.done[part].append(time.time()); self.event("repair", f"{why} → restarting {unit}")
        systemctl("restart", unit)

    def check(self):
        paused = os.path.exists(PAUSE) and time.time() - os.path.getmtime(PAUSE) < 900
        st = {"t": time.time(), "paused": paused}
        # --- engine ---
        eng = None
        try: eng = http_json("http://127.0.0.1:8090/state")
        except Exception: pass
        st["engine"] = bool(eng)
        stopped = bool(eng and eng.get("stopped")); live = bool(eng and eng.get("dj") and False)
        try: live = http_json("http://127.0.0.1:8090/live").get("air") == "studio"
        except Exception: pass
        st["stopped"] = stopped; st["live"] = live
        st["song"] = ((eng or {}).get("now") or {}).get("artist", "") + " – " + ((eng or {}).get("now") or {}).get("title", "") if eng and eng.get("now") else ""
        # --- radio ---
        level = None
        try:
            v = telnet("radio.level").split(); level = max(float(v[0]), float(v[1]))
            if level != level: level = 0.0      # NaN (broken audio in the chain) = silence: the normal silence repair runs
        except Exception: pass
        st["liq"] = level is not None; st["level"] = level
        silent = level is not None and level < 0.003 and not stopped
        st["silent_s"] = round(self.bad("silence", silent))
        # --- icecast ---
        try:
            ice = http_json("http://127.0.0.1:8000/status-json.xsl")["icestats"].get("source") or []
            ice = ice if isinstance(ice, list) else [ice]
            m = next((x for x in ice if str(x.get("listenurl", "")).endswith("/radio.mp3")), None)    # the public MP3 stream
            st["mount"] = bool(m); st["listeners"] = int(m.get("listeners", 0)) if m else 0
        except Exception: st["mount"] = False
        # --- tv ---
        obs_on, cl = None, None
        try: obs_on, cl = obs_streaming()
        except Exception: pass
        st["obs"] = obs_on; st["seg_age"] = seg_age()
        try:
            rt = max((os.path.getmtime(os.path.join("/dev/shm/radio-hls", f)) for f in os.listdir("/dev/shm/radio-hls") if f.endswith(".ts")), default=0)
            st["radio_hls_age"] = round(time.time() - rt, 1) if rt else None
        except OSError: st["radio_hls_age"] = None
        if paused:
            for k in list(self.since): self.since[k] = time.time()   # don't count problems during a deploy
            self.state = st; return
        # --- decisions ---
        t = self.bad("liq_down", level is None)
        if t > 20: self.restart("radio", "hype-radio", "Radio engine (Liquidsoap) not answering"); self.since["liq_down"] = time.time()
        t = self.bad("engine_down", not eng)
        if t > 30: self.restart("engine", "hype-engine", "Playout engine not answering"); self.since["engine_down"] = time.time()
        t = st["silent_s"]
        if silent and not live:
            if t > 25 and self.step.get("silence", 0) == 0:
                self.step["silence"] = 1; self.restart("engine", "hype-engine", "Silence on air for 25 s")
            elif t > 60 and self.step.get("silence", 0) == 1:
                self.step["silence"] = 2; self.restart("radio", "hype-radio", "Still silence on air after 60 s")
        elif silent and live and t > 30 and not self.step.get("silence_live"):
            self.step["silence_live"] = 1; self.event("bad", "Silence while LIVE from the studio (no automatic repair while live)")
        t = self.bad("obs_down", obs_on is None)
        if t > 60: self.restart("obs", "hype-obs", "OBS not answering"); self.since["obs_down"] = time.time()
        t = self.bad("obs_off", obs_on is False)
        if t > 20 and cl is not None and not self.step.get("obs_off"):
            self.step["obs_off"] = 1; self.event("repair", "OBS was not streaming → start streaming")
            try: cl.start_stream()
            except Exception as e: self.event("warn", f"start streaming failed: {e}")
        elif t > 60: self.restart("obs", "hype-obs", "OBS still not streaming"); self.since["obs_off"] = time.time()
        self.check_stations(st)
        if time.time() - getattr(self, "rs_t", 0) > 60: self.rs_t = time.time(); self.check_restreamers()
        if time.time() - getattr(self, "snd_t", 0) > 600:      # keep a last good copy of every sound settings file (hype-soundcheck.py)
            self.snd_t = time.time()
            try: subprocess.run(["python3", "/opt/hype/hype-soundcheck.py"] + sorted(__import__("glob").glob("/var/lib/hype/sound*.json")), timeout=20, capture_output=True)
            except Exception: pass
        sa = st["seg_age"]
        t = self.bad("hls_late", bool(obs_on) and (sa is None or sa > 20))
        if t > 20: self.restart("ladder", "hype-ladder", f"TV stream: no new pieces for {sa} s"); self.since["hls_late"] = time.time()
        # --- TV picture (every 30 s): black for 90 s, or not one pixel changing for 2 min (the clock, ticker, background
        #     and videos always move something) = OBS is stuck. While LIVE only the alarm (a camera may just be still).
        if time.time() - getattr(self, "_tvp_t", 0) >= 30:
            self._tvp_t = time.time(); fr = tv_frame(); snaps = getattr(self, "_tvp", [])
            if fr: snaps = [x for x in snaps if time.time() - x[0] < 150] + [(time.time(), fr)]
            self._tvp = snaps
            # black = the middle of the picture (logo / clock / show name at the sides left out) has hardly one bright pixel.
            # Not "dark on average": a dark or vertical music video (black bars) is not a black picture (16 Nov: 2 needless OBS restarts)
            self._tv_black = bool(fr) and sum(1 for y in range(90) for x in range(40, 130) if fr[y * 160 + x] > 40) < 40
            old = [x for x in snaps if time.time() - x[0] >= 115]
            self._tv_frozen = bool(fr) and len(snaps) >= 5 and bool(old) and all(changed_px(snaps[i][1], snaps[i + 1][1]) <= 40 for i in range(len(snaps) - 1))
        st["tv_black"] = getattr(self, "_tv_black", False); st["tv_frozen"] = getattr(self, "_tv_frozen", False)
        t = self.bad("tv_black", bool(obs_on) and st.get("tv_black", False))
        if t > 90 and not live:
            if black_is_video(cl):
                # 30 Dec 00:10 (also 26 Dec 13:34): OBS was restarted for nothing – GENTZ X RANDY X TSEAN – NO LOS is black for
                # 10–20 s at a time in its 2nd half, and all 4 checks (every 30 s) fell on black. OBS still makes frames and the
                # music video plays on -> a dark video, not a stuck OBS: no restart (noted once per 10 min)
                if time.time() - getattr(self, "_dark_note", 0) > 600:
                    self._dark_note = time.time(); self.event("warn", "TV picture black for 90 s, but OBS is running and the music video plays on (a dark video) – no restart")
            else:
                self.restart("obs", "hype-obs", "TV picture black for 90 s")
            self.since["tv_black"] = time.time()
        t = self.bad("tv_frozen", bool(obs_on) and st.get("tv_frozen", False))
        if t > 0 and not live:
            if obs_running(cl):
                # 7 Dec: 03:00 OBS was restarted for nothing – a "music video" that is one still picture for 7:50 (MI KE BO AWE live
                # cover): OBS was fine, the picture just did not move. OBS still makes frames and the video on screen still plays ->
                # a still picture, not a stuck OBS: no restart (noted once per 10 min)
                if time.time() - getattr(self, "_still_note", 0) > 600:
                    self._still_note = time.time(); self.event("warn", "TV picture still for 2 min, but OBS is running normally (a still picture in the video?) – no restart")
                self.since["tv_frozen"] = time.time(); self._tvp = []; self._tv_frozen = False
            else:
                self.restart("obs", "hype-obs", "TV picture frozen for 2 min"); self.since["tv_frozen"] = time.time(); self._tvp = []; self._tv_frozen = False
        # --- TV sound (every 30 s): the TV must sound like the radio – not while LIVE (then it is your studio mix)
        if time.time() - getattr(self, "_tvs_t", 0) >= 10:      # (was 30 s: a paired video without sound is now caught within ~10-20 s)
            self._tvs_t = time.time(); self._tvs = tv_sound_db()
        st["tv_db"] = getattr(self, "_tvs", None)
        tv_mute = st["tv_db"] is not None and st["tv_db"] < -70 and not silent and level is not None and not live and bool(obs_on)
        t = self.bad("tv_silent", tv_mute)
        if t >= 8 and not getattr(self, "_tvs_fb", False):
            # first: a paired video's own sound failed (18 Nov 21:59, Frsh – Je Bent Leuk: OBS kept restarting it) -> the TV takes
            # the radio's sound for this song. Only when that doesn't help: restart OBS after 60 s, as before.
            self._tvs_fb = True
            try:
                r_ = json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8090/cmd/tv_sound_radio", data=b"{}", headers={"Content-Type": "application/json"}), timeout=5).read())
                if r_.get("acted"): self.event("repair", "TV had no sound (the paired video's own sound) → TV takes the radio's sound for this song")
            except Exception as e: log.warning("tv sound fallback: %s", e)
        if not tv_mute: self._tvs_fb = False
        if t > 60:
            sinks, caps = pulse_clients()
            if 0 <= sinks < 2: self.restart("radio", "hype-radio", "TV has no sound: the radio no longer sends to the audio bus")
            else: self.restart("obs", "hype-obs", "TV has no sound" + (" (OBS not connected to the audio bus)" if caps == 0 else ""))
            self.since["tv_silent"] = time.time()
        # --- OBS's audio buffering (from its log): above 0.3 s the TV's sound runs that much behind the picture, for every song,
        #     until OBS restarts (16 + 18 Nov: 960 ms). Alarm; it is reset in the night window (04:00-05:00) by an OBS restart.
        if time.time() - getattr(self, "_abuf_t", 0) >= 30:
            self._abuf_t = time.time()
            try:
                since_ = int(float(subprocess.run(["systemctl", "show", "-p", "ActiveEnterTimestampMonotonic", "--value", "hype-obs"], capture_output=True, text=True, timeout=5).stdout.strip() or 0))
                if since_ != getattr(self, "_abuf_obs", None): self._abuf_obs = since_; self._abuf = 0      # OBS (re)started: buffer back to 0
                out_ = subprocess.run(["journalctl", "-u", "hype-obs", "--since", "-40s", "--no-pager", "-o", "cat"], capture_output=True, text=True, timeout=10).stdout
                for m_ in re.finditer(r"total audio buffering is now (\d+) milliseconds", out_): self._abuf = max(getattr(self, "_abuf", 0), int(m_.group(1)))
            except Exception: pass
        st["obs_abuf_ms"] = getattr(self, "_abuf", 0)
        # 8 Dec (Gianno): no alarm any more – the engine starts every music video that much later (av lag), so picture and sound
        # stay in step; only the TV stream runs ~1 s later. A note in the guard log, and the OBS reset in the night window stays.
        ab_ = bool(obs_on) and st["obs_abuf_ms"] > 300
        if ab_ and not getattr(self, "_ab_since", None):
            self._ab_since = time.time(); log.info("note: OBS audio buffering %d ms (the TV stream runs ~1 s later; picture + sound stay in step) – reset in the night window", st["obs_abuf_ms"])
        elif not ab_ and getattr(self, "_ab_since", None):
            self._ab_since = None; log.info("note: OBS audio buffering normal again")
        st["obs_abuf_since"] = getattr(self, "_ab_since", None)
        if ab_ and not live and 4 <= time.localtime().tm_hour < 5 and time.time() - getattr(self, "_ab_restart_t", 0) > 900:
            self.restart("obs", "hype-obs", "OBS audio buffering %d ms – reset in the night window" % st["obs_abuf_ms"]); self._ab_since = None
            # 16 Dec: once per night window – the old buffer value stayed until the next 30-s check, so OBS was restarted 3 × in 17 s
            self._ab_restart_t = time.time(); self._abuf = 0; self._abuf_t = time.time()
        # --- daily sync check (hype-synccheck, every night): TV picture vs sound on a few music videos – alarm only
        try:
            sc = json.load(open("/var/lib/hype/synccheck.json"))
            fresh = time.time() - sc.get("t", 0) < 30 * 3600
            st["av_sync_ms"] = sc.get("median_ms") if fresh else None
            off = fresh and sc.get("ok") is False
            # a measurement, not an outage: ONE warning in the log per nightly check, never a "problem" (24 Nov: it stayed a problem
            # all day, and Hype Live's off-air alarm mailed "Still: Hype Studio problems" every 30 min because the text has "TV" in it)
            if off and getattr(self, "_av_warned", None) != sc.get("t") and time.time() - sc.get("t", 0) < 3600:   # (only a NEW result: not again after a guard restart)
                self._av_warned = sc.get("t")
                self.event("warn", "TV picture %+d ms out of sync with the sound (nightly check, %d songs) – a measurement, no outage" % (sc["median_ms"], sc.get("good", 0)))
            self.since.pop("av_sync", None)
        except (OSError, ValueError): st["av_sync_ms"] = None
        # --- disks (1 Dec): the monthly disk check (hype-diskcheck, SMART + RAID) and the RAID state every round – ONE warning
        #     in Hype Live per new finding (the server's two old hard disks: a warning in time = a new disk before data is lost)
        try:
            dk = json.load(open("/var/lib/hype/diskcheck.json"))
            if dk.get("ok") is False and getattr(self, "_disk_warned", None) != dk.get("t") and time.time() - dk.get("t", 0) < 3600:
                self._disk_warned = dk.get("t")
                self.event("warn", "Disk check: %s – plan a disk swap with Hetzner (a measurement, no outage)" % "; ".join(dk.get("problems", []))[:300])
        except (OSError, ValueError): pass
        try:
            raid = re.findall(r"^(md\d+) : .*?\n.*?\[([U_]+)\]", open("/proc/mdstat").read(), re.M)
            bad_ = ",".join("%s[%s]" % r_ for r_ in raid if "_" in r_[1])
            st["raid_ok"] = not bad_
            if bad_ and getattr(self, "_raid_warned", None) != bad_:
                self.event("warn", "A server disk dropped out of the RAID (%s) – everything still runs on the other disk; ask Hetzner for a new disk" % bad_)
            self._raid_warned = bad_ or None
        except OSError: pass
        self.bad("mount", not st["mount"])
        ra = st.get("radio_hls_age")
        t = self.bad("radio_hls", ra is None or ra > 20)
        if t > 20: self.restart("radio_hls", "hype-radio-hls", f"Radio HLS stream: no new pieces for {ra} s"); self.since["radio_hls"] = time.time()
        self.state = st

    def check_stations(self, st):
        """The theme stations on Hype Radio's engine (Hype Latina, Hype Ambiente …): the same silence rules as Hype Radio,
        each station on its own – a repair only ever restarts THAT station (never Hype Radio, never the TV).
          silence (or broken sound) 25 s → restart its engine (hype-engine@<id>; it queues the music again)
          still silent 60 s / its radio engine not answering 20 s → restart its radio engine (hype-channels starts it again at once)
          its engine not answering 30 s → restart its engine"""
        out = {}
        try: chs = [x for x in chancfg.load() if x.get("enabled") and x.get("engine")]
        except Exception: chs = []
        for cfg in chs:
            cid, nm = cfg["id"], cfg["name"]
            for k, txt in (("silence", "Silence on air"), ("liq_down", "Radio engine not answering"), ("engine_down", "Playout engine not answering")):
                PIDS["%s_%s" % (k, cid)] = "%s: %s" % (nm, txt)
            eng = None
            try: eng = http_json("http://127.0.0.1:%d/state" % chancfg.engine_port(cid))
            except Exception: pass
            stopped = bool(eng and eng.get("stopped"))
            level = None
            try:
                v = telnet("radio.level", port=int(cfg["telnet"])).split(); level = max(float(v[0]), float(v[1]))
                if level != level: level = 0.0      # NaN = broken sound = silence
            except Exception: pass
            silent = level is not None and level < 0.003 and not stopped
            ts = self.bad("silence_" + cid, silent)
            out[cid] = {"engine": bool(eng), "liq": level is not None, "level": level, "silent_s": round(ts), "stopped": stopped}
            if os.path.exists(PAUSE) and time.time() - os.path.getmtime(PAUSE) < 900: continue
            part = "ch_" + cid; unit = "hype-engine@%s" % cid
            t = self.bad("liq_down_" + cid, level is None)
            if t > 20: self.restart_ch_radio(part, cid, nm + ": radio engine not answering"); self.since["liq_down_" + cid] = time.time()
            t = self.bad("engine_down_" + cid, not eng)
            if t > 30: self.restart(part, unit, nm + ": playout engine not answering"); self.since["engine_down_" + cid] = time.time()
            k = "silence_" + cid
            if silent and ts > 25 and self.step.get(k, 0) == 0:
                self.step[k] = 1; self.restart(part, unit, nm + ": silence on air for 25 s")
            elif silent and ts > 60 and self.step.get(k, 0) == 1:
                self.step[k] = 2; self.restart_ch_radio(part, cid, nm + ": still silence on air after 60 s")
        st["stations"] = out
    def restart_ch_radio(self, part, cid, why):
        """A theme station's radio engine runs under hype-channels: stop that one process (its own pid) – hype-channels
        starts it again within seconds (the station's engine queues the music again)."""
        if not conf().get("repair", True): return self.event("warn", f"{why} – automatic repair is off")
        if not self.may_restart(part):
            if self.step.get(part + "_gaveup") is None:
                self.step[part + "_gaveup"] = 1; self.event("bad", f"{why} – restarted 3× in 30 min, stopped trying: needs you")
            return
        try: pids = [int(x) for x in subprocess.run(["pgrep", "-f", "^liquidsoap /run/hype-ch/%s\\.liq$" % cid], capture_output=True, text=True, timeout=5).stdout.split()]
        except Exception: pids = []
        self.done[part].append(time.time()); self.event("repair", f"{why} → restarting its radio engine" + ("" if pids else " (not running – hype-channels starts it)"))
        for p_ in pids:
            try: os.kill(p_, 15)
            except OSError: pass
    def problems(self):
        out = []
        for pid, s in self.since.items():
            dur = time.time() - s
            if dur >= MIN_SHOW.get(pid, 15): out.append({"id": pid, "text": PIDS.get(pid, pid), "since": s, "level": "bad"})
        return out

    def write(self):
        d = dict(self.state, problems=self.problems(), events=list(self.events)[:20], heartbeat=self.hb, tick=self.tk, ok=not self.problems())
        tmp = STATUS + ".tmp"; json.dump(d, open(tmp, "w")); os.replace(tmp, STATUS)
        return d

    def tick(self, c):
        """Hype Live's clock: WordPress only runs its timed jobs when someone visits, so every minute we ping wp-cron
        (Hype Live 2.40). Three failures in a row = a warning row in Studio's health (no alarm push)."""
        if time.time() - self.tick_t < 60: return
        self.tick_t = time.time(); k = hl_key(c, "read")
        if not k: self.tk = {"ok": None, "t": 0, "fails": 0, "error": "no Hype Live key"}; return
        url = "https://www.hyperadio.nl/wp-cron.php?doing_wp_cron&hype_tick="       # the key travels in X-Hype-Key, never in a URL
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **kw): return None
        try:
            r = urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, headers={"User-Agent": "HypeStudio-Clock/1", "X-Hype-Key": k}), timeout=30)
            r.read(1000); self.tk = {"ok": True, "t": time.time(), "fails": 0, "error": ""}
        except Exception as e:
            f = self.tk.get("fails", 0) + 1; self.tk = {"ok": f < 3, "t": time.time(), "fails": f, "error": str(e)[:80]}
            if f == 3: log.warning("Hype Live clock ping failed 3x: %s", e)

    def heartbeat(self, d):
        c = conf()
        self.tick(c)
        if not c.get("heartbeat") or not hl_key(c): self.hb = {"ok": None, "t": 0, "answer": "no Hype Live key set"}; return
        poke = os.path.exists(HL_POKE)
        if poke and time.time() - self.hb_t < 3: return            # ⚡ poke from Hype Live: one extra sync, at most one per 3 s
        if not poke and time.time() - self.hb_t < 60: return
        if poke:
            try: os.remove(HL_POKE)
            except OSError: pass
        self.hb_t = time.time()
        body = {"v": 1, "source": "hype-studio", "t": int(time.time()), "ok": d["ok"],
                "radio": {"on_air": d.get("liq") and not d.get("stopped"), "silent_s": d.get("silent_s", 0), "song": d.get("song", ""), "stream": d.get("mount"), "listeners": d.get("listeners", 0), "live": d.get("live")},
                "tv": {"streaming": d.get("obs"), "seg_age": d.get("seg_age")},
                "problems": [{"id": p["id"], "text": p["text"], "since": int(p["since"])} for p in d["problems"]],
                "events": [{"t": int(e["t"]), "level": e["level"], "text": e["text"]} for e in d["events"][:10]]}
        try: sev = json.load(open("/var/lib/hype/screen_events.json"))
        except Exception: sev = []
        try:                                          # own streams: radio listeners + TV viewers (now, peak + unique today)
            au = http_json("http://127.0.0.1:8090/audience"); body["audience"] = {"radio": au["radio"], "tv": au["tv"]}
            body["radio"]["listeners"] = au["radio"]["current"]; body["tv"]["viewers"] = au["tv"]["current"]
        except Exception: pass
        try:                                          # the backup relay (Hype Studio's radio live to Streamerr): live / connecting / off / error
            rl = json.load(open("/run/hype/relay.json"))
            body["relay"] = {"state": rl.get("state", "off"), "host": rl.get("host", ""), "since": int(rl.get("since") or 0)}
        except Exception: body["relay"] = {"state": "off", "host": "", "since": 0}
        if sev: body["screen_events"] = sev[:200]     # PIP showings etc. (Hype Live logs the ones whose brand is a sponsor)
        # Hype Live 2.41 sync: the answer brings voice / media / sponsor changes (only what changed since "known") + acks for our pads
        try: known = json.load(open(HL_KNOWN))
        except Exception: known = {}
        try: acks = json.load(open(HL_ACKS))
        except Exception: acks = {}
        body["sync"] = 1; body["known"] = {k: known[k] for k in ("voice", "media", "sponsors") if k in known}
        body["ack"] = {k: list(acks.get(k) or [])[:100] for k in ("voice", "media") if acks.get(k)}
        try: body["want_covers"] = json.load(open(HL_WANT))[:15]      # covers for the next songs come back in the answer
        except Exception: pass
        url = c["hl_url"].rstrip("/") + "/?hype_studio="
        try:
            r = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "User-Agent": "HypeStudio-Guard/1", "X-Hype-Key": hl_key(c)})
            resp = urllib.request.urlopen(r, timeout=20)
            raw = resp.read(5_000_000).decode("utf-8", "replace").strip()
            sy = None
            if raw.startswith("{"):         # the sync answer (Hype Live 2.41+): handed to the engine, which makes the pads etc.
                try: sy = json.loads(raw)
                except ValueError: sy = None
            if sy is not None:
                a = ("OK ev=%s" % sy["ev"]) if sy.get("ev") is not None and sy.get("ok") else ("OK" if sy.get("ok") else "sync answer: not ok")
                sy["_t"] = time.time()
                tmp = HL_SYNC + ".tmp"; json.dump(sy, open(tmp, "w")); os.replace(tmp, HL_SYNC)
            else: a = raw[:200]
            sv = (resp.headers.get("X-Hype-Schedule") or str(((sy or {}).get("versions") or {}).get("schedule") or "")).strip()
            if sv:                          # the programming changed in Hype Live -> the engine re-reads the schedule at once
                try:
                    if open(HL_SCHED).read().strip() != sv:
                        raise FileNotFoundError
                except OSError:
                    with open(HL_SCHED + ".tmp", "w") as f_: f_.write(sv)
                    os.replace(HL_SCHED + ".tmp", HL_SCHED); log.info("Hype Live schedule version %s", sv)
            self.hb = {"ok": a.startswith("OK"), "t": time.time(), "answer": a[:80] if len(a) < 80 else "(Hype Live does not know this link yet – plugin update needed)"}
            if a.startswith("OK") and sev and "ev=" in a:   # Hype Live confirmed it stored them ("OK ev=N"): keep only what came in meanwhile
                try:
                    p_ = "/var/lib/hype/screen_events.json"; now_ev = json.load(open(p_))
                    tmp = p_ + ".guard.tmp"
                    with open(tmp, "w") as f_: json.dump(now_ev[len(sev[:200]):], f_)
                    os.replace(tmp, p_)   # atomic: the engine never reads half a file
                except Exception: pass
        except Exception as e:
            self.hb = {"ok": False, "t": time.time(), "answer": str(e)[:80]}

PIDS = {"silence": "Silence on air", "liq_down": "Radio engine not answering", "engine_down": "Playout engine not answering",
        "obs_down": "OBS not answering", "obs_off": "OBS not streaming", "hls_late": "TV stream stalled", "mount": "Radio stream (MP3) missing", "radio_hls": "Radio HLS stream stalled", "tv_silent": "TV has no sound", "av_buffer": "TV sound behind the picture (OBS audio buffering)", "tv_black": "TV picture black", "tv_frozen": "TV picture frozen", "av_sync": "TV picture out of sync with the sound (nightly check)"}
MIN_SHOW = {"av_sync": 0, "silence": 15, "mount": 30, "tv_silent": 45, "tv_black": 60}

if __name__ == "__main__":
    g = Guard(); g.event("ok", "guard started")
    while True:
        try:
            g.check(); d = g.write(); g.heartbeat(d)
        except Exception as e: log.warning("check: %s", e)
        time.sleep(5)
