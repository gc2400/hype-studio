"""Hype Studio – phase 4: live from the studio, cameras, guests, recording and restream.
Used by the engine (engine.py). Media goes through MediaMTX (WebRTC in, RTSP/RTMP inside the server)."""
import os, re, json, time, secrets, threading, subprocess, logging, urllib.request

log = logging.getLogger("live")
LIVE_CONF = "/etc/hype/live.json"            # studio key + harbor password (600)
GUESTS = "/var/lib/hype/guests.json"          # guest links (read by the login service for MediaMTX)
STATE = "/var/lib/hype/live_state.json"       # camera slots, recording/restream choices
RESTREAM = "/etc/hype/restream.json"          # destinations with stream keys (600)
REC_DIR = "/srv/hype/music/RECORDINGS"   # in the library (Library → Recordings, its own folder next to MIXES): watch again, schedule like a mix
REC_STATE = "/var/lib/hype/rec_state.json"     # the recording that is running (survives an engine restart)
PROGRAM = "rtmp://127.0.0.1:1935/live/program"
RADIO = "http://127.0.0.1:8000/rec.ogg"     # the on-air sound, lossless (internal; was MP3 256k until 15 Dec) – recordings are made from it
SOURCES = ["cam1", "cam2", "cam3", "screen"] + [f"guest{i}" for i in range(1, 7)]
CAMS = ("CAM 1", "CAM 2", "CAM 3", "CAM 4")
FEED_JB = 200                                # ms, steady WebRTC playout delay in the OBS inputs
FEED = "http://127.0.0.1:8097/feed.html"     # web/obs/feed.html: one live input for an OBS browser source

def load(p, d):
    try: return json.load(open(p))
    except Exception: return d

def save(p, d, mode=0o644):
    os.makedirs(os.path.dirname(p), exist_ok=True); t = p + ".tmp"
    with open(os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "w") as f: json.dump(d, f, indent=1)
    os.replace(t, p)

def conf():
    c = load(LIVE_CONF, {})
    if not c.get("studio_key"):
        c = {"studio_key": secrets.token_urlsafe(18), "harbor_pw": secrets.token_urlsafe(18)}; save(LIVE_CONF, c, 0o600)
    return c

def mtx_paths():
    """Which streams are on MediaMTX right now (ready = someone is sending)."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:9997/v3/paths/list", timeout=2) as r:
            return {p["name"]: {"ready": p.get("ready", False), "tracks": p.get("tracks", []), "readers": len(p.get("readers", []))}
                    for p in json.loads(r.read()).get("items", [])}
    except Exception: return {}

class Proc:
    """An ffmpeg that keeps running (restarts after a drop) until stopped."""
    def __init__(self, name, args, restart=True):
        self.name, self.args, self.restart, self.p, self.stop_ = name, args, restart, None, False
        self.started = time.time(); self.err = ""
        threading.Thread(target=self.run, daemon=True).start()
    def run(self):
        while not self.stop_:
            try:
                self.t_run = time.time()
                self.p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"] + self.args, stderr=subprocess.PIPE, text=True)
                _, err = self.p.communicate(); self.err = (err or "").strip()[-300:]
            except Exception as e: self.err = str(e)
            if self.stop_ or not self.restart: break
            log.warning("%s stopped (%s) – restarting in 3 s", self.name, self.err[-120:]); time.sleep(3)
    def stop(self):
        self.stop_ = True
        try:
            if self.p and self.p.poll() is None:
                self.p.stdin and self.p.stdin.close(); self.p.terminate(); self.p.wait(8)
        except Exception:
            try: self.p.kill()
            except Exception: pass
    def alive(self): return bool(self.p and self.p.poll() is None)
    def healthy(self):
        """Running for 5+ s without a drop (a wrong stream key fails and restarts within seconds)."""
        return self.alive() and time.time() - getattr(self, "t_run", time.time()) > 5

def feed(cam):
    """OBS input of a camera slot ("CAM 1" is the scene, "Cam 1 feed" the stream)."""
    return cam.replace("CAM", "Cam") + " feed"

def safe_name(t):
    return re.sub(r"[^A-Za-z0-9 _-]+", "", t or "").strip().replace(" ", "_")[:60] or "show"

class Live:
    def __init__(self, liq, tv, show_title):
        self.liq, self.tv, self.show_title = liq, tv, show_title
        conf(); self.st = load(STATE, {"cams": {"CAM 1": "cam1", "CAM 2": "cam2", "CAM 3": "guest1", "CAM 4": "guest2"}, "auto_record": True, "lip_sync": 0})
        self.st["cams"].setdefault("CAM 4", "guest2"); self.st.setdefault("lip_sync", 0)
        self.drops = 0; self.air = "automation"; self._off_t = None; self._drop = None; self._back_t = None
        self.song_scene = lambda: "Hype Screen"      # (the engine gives the scene of the song that plays now)
        threading.Thread(target=self.watch_air, daemon=True).start()
        self.gmeas = {}; self.gnet = {}; self._gn_prev = {}
        threading.Thread(target=self.watch_guests, daemon=True).start()
        self.rec = None; self.rest = {}; self.live_since = None
        self.rec_restore()
        self.live = self.liq_live()
        self.on_audio = None          # the engine: called when the music routing (Split / single) or LIVE changes
        self.apply_audio()
        if self.live:       # the engine restarted during LIVE: restreams ran inside it, start them again
            self.live_since = time.time()
            for k, d in self.dests().items():
                if d.get("with_live"):
                    try: self.restream(k, True)
                    except Exception as e: log.warning("restream %s: %s", k, e)
        for k in list(self.st.get("rest_manual") or []):     # 31 Dec: a restream started by hand (without LIVE) runs on after an engine restart
            if k in self.dests() and k not in self.rest:
                try: self.restream(k, True, manual=True); log.info("restream %s: on again after the restart", k)
                except Exception as e: log.warning("restream %s: %s", k, e)
    # ---------- which station you go LIVE on (Broadcast → station): Hype Radio (None) or a theme station ----------
    # The studio mix goes into THAT station's radio engine (its own harbor port), its music comes back to the Mixcast
    # ("return-<id>"), its LIVE switch is used; Hype Radio keeps playing its own programme. The TV follows the station
    # (a TV block) with the normal camera scenes. Only one LIVE at a time: you can only change it while not LIVE.
    liq_for = None          # (the engine: station id -> its radio engine's telnet)
    port_for = None         # (the engine: station id -> its studio input port)
    on_target = None        # (the engine: the return feed / TV follow the new station)
    name_for = None         # (the engine: station id -> its name, for the recording's file name)
    def target(self):
        t = self.st.get("target")
        return t if t and self.liq_for else None
    def tl(self):
        """The radio engine you are LIVE on (Hype Radio's or the station's)."""
        t = self.target()
        if t:
            try: return self.liq_for(t)
            except Exception as e: log.warning("LIVE station %s: %s", t, e)
        return self.liq
    def set_target(self, t):
        t = t or None
        if self.live: raise ValueError("You are LIVE – END LIVE first, then choose another station")
        if t and self.port_for and not self.port_for(t): raise ValueError("That station cannot go live (not on Hype Radio's engine / switched off)")
        self.st["target"] = t; save(STATE, self.st)
        port = self.port_for(t) if (t and self.port_for) else 8005
        try:
            os.makedirs("/run/hype", exist_ok=True)
            with open("/run/hype/studio_port", "w") as f_: f_.write(str(port))
            subprocess.run(["systemctl", "restart", "hype-studio-in"], timeout=20)     # the studio mix now goes to that station
        except Exception as e: log.warning("studio input → %s: %s", port, e)
        if self.on_target:
            try: self.on_target(t)
            except Exception as e: log.warning("LIVE station (engine): %s", e)
        log.info("LIVE station: %s", t or "Hype Radio")
    # ---------- LIVE on/off ----------
    def liq_live(self):
        try: return self.tl().cmd("var.get live_on").split()[0] == "true"
        except Exception: return False
    def watch_air(self):
        """What is really on air (Liquidsoap): your studio mix, or the automation. Counts drop-outs while LIVE."""
        while True:
            try:
                a = (self.tl().cmd("live.source") or "").split()[0]
                if self.live and self.air == "studio" and a != "studio": self.drops += 1; log.warning("LIVE: studio signal dropped – automation on air")
                if self.live and self.air != "studio" and a == "studio" and self.drops: log.info("LIVE: studio signal back")
                self.air = a
                # the TV's sound follows what is really on air: your internet drops -> the radio plays the automation, and the TV
                # takes the radio's sound too (else the TV would be silent); the studio is back -> your mix again
                eff = bool(self.live and a == "studio")
                if eff: self._off_t = None
                elif self.live and getattr(self, "_off_t", None) is None: self._off_t = time.time()
                if eff != bool(self.tv.live) and (eff or not self.live or time.time() - (self._off_t or 0) >= 1.0):
                    self.tv.live = eff; self.tv.route_audio(force=True)
                self.drop_scene(a)
            except Exception: pass
            time.sleep(0.5)
            try: self.black_tick()
            except Exception as e: log.warning("cam black: %s", e)
            try: self.guest_sweep()
            except Exception as e: log.warning("guest sweep: %s", e)
    DROP_S, BACK_S = 8.0, 3.0
    def drop_scene(self, a):
        """Your studio is gone for 8 s while LIVE (a real drop-out, not a hiccup): the TV goes to the automatic scenes
        (music video / Hype Screen, following the songs), so viewers don't look at "waiting for signal". When your studio
        has been back for 3 s: the scene you had. If you choose a scene yourself in the meantime, that one stays."""
        now = time.time(); d = getattr(self, "_drop", None)
        if self.live and a != "studio":
            self._back_t = None
            if not d and self._off_t and now - self._off_t >= self.DROP_S:
                if self.tv.auto: self._drop = {"scene": None}; return       # already on the automatic scenes: nothing to do
                self._drop = {"scene": self.tv.scene}
                self.tv.auto = True; self.tv.scene = None
                try: self.tv.set_scene(self.song_scene())
                except Exception as e: log.warning("drop-out scene: %s", e)
                self._drop["set"] = self.tv.scene
                log.warning("LIVE: studio gone %d s – TV on the automatic scenes until you are back", int(now - self._off_t))
            return
        if not d: return
        if self.live and a == "studio":
            if getattr(self, "_back_t", None) is None: self._back_t = now
            if now - self._back_t < self.BACK_S: return
        self._drop = None; self._back_t = None
        if self.live and d.get("scene") and self.tv.auto:      # (you picked a scene yourself meanwhile: tv.auto is off -> leave it)
            self.tv.auto = False
            try: self.tv.set_scene(d["scene"]); log.info("LIVE: studio back – TV back to %s", d["scene"])
            except Exception as e: log.warning("back scene: %s", e)
    def black_tick(self):
        """Behind every camera there is a black box: a portrait phone camera shows upright on black (never stretched).
        It is only shown while that camera is sending - otherwise the CAM slate behind it shows, as before."""
        now = time.time()
        if now - getattr(self, "_bk_t", 0) < 3: return
        self._bk_t = now
        paths = mtx_paths()
        with self.tv.olock:
            cl = self.tv.client()
            scl = cl.get_scene_list().scenes; names = tuple(x["sceneName"] for x in scl)
            if now - getattr(self, "_bk_map_t", 0) > 120 or not getattr(self, "_bk_map", None) or names != getattr(self, "_bk_names", None):
                m = []; self._bk_names = names    # scenes added/renamed: look again right away (a new scene never shows a black window)
                for sc in scl:
                    items = sorted(cl.get_scene_item_list(sc["sceneName"]).scene_items, key=lambda i: i["sceneItemIndex"])
                    for k, it in enumerate(items):
                        if it["sourceName"] == "Cam black" and k + 1 < len(items) and items[k + 1]["sourceName"].endswith(" feed"):
                            m.append((sc["sceneName"], it["sceneItemId"], items[k + 1]["sourceName"].replace("Cam", "CAM").replace(" feed", "")))
                self._bk_map, self._bk_map_t, self._bk_on = m, now, {}
            for scene, iid, cam in self._bk_map:
                src = self.st["cams"].get(cam); on = bool(src and paths.get(src, {}).get("ready"))
                if self._bk_on.get((scene, iid)) != on:
                    cl.set_scene_item_enabled(scene, iid, on); self._bk_on[(scene, iid)] = on
    def split(self):
        """Split (Broadcast page): AUX 1 and AUX 2 are two decks on two outputs of the laptop – only while LIVE."""
        return bool(self.live and self.st.get("audio_split"))
    def apply_audio(self):
        try:
            self.tl().cmd(f"var.set split_on = {'true' if self.split() else 'false'}")
            self.tl().cmd(f"var.set pads_to2 = {'true' if self.st.get('pads_to') == '2' else 'false'}")
        except Exception as e: log.warning("audio routing: %s", e)
        if self.on_audio:
            try: self.on_audio()
            except Exception as e: log.warning("audio routing (engine): %s", e)
    def set_live(self, on):
        self.tl().cmd(f"var.set live_on = {'true' if on else 'false'}"); self.live = on
        self.live_since = time.time() if on else None; self.drops = 0
        self.tv.live = on; self.tv.route_audio(force=True)      # TV sound while LIVE: your studio mix only (in sync with the cameras)
        if on and self.st.get("auto_record", True) and not self.rec: self.start_rec("live")
        if not on and self.rec and self.rec.get("why") == "live": self.stop_rec()
        for k, d in self.dests().items():
            if d.get("with_live"): self.restream(k, on)
        log.info("LIVE %s", "ON" if on else "OFF")
        self.apply_audio()
        try:      # for the weekly recap (live hours + which shows were live)
            with open("/var/lib/hype/live_log.jsonl", "a") as f_: f_.write(json.dumps({"t": time.time(), "on": bool(on), "show": self.show_title()}) + "\n")
        except Exception as e: log.warning("live log: %s", e)
    # ---------- guests ----------
    def guests(self):
        return load(GUESTS, {"guests": {}}).get("guests", {})
    def guest_add(self, name, slot=None, hours=12, mode="video"):
        g = self.guests()
        slot = slot or next((s for s in SOURCES if s.startswith("guest") and s not in g), None)
        if not slot: raise ValueError("all 6 guest places are taken – remove one first")
        g[slot] = {"name": (name or "Guest").strip()[:60], "token": secrets.token_urlsafe(16), "exp": time.time() + hours * 3600, "created": time.time(),
                   "mode": "audio" if mode == "audio" else "video"}
        save(GUESTS, {"guests": g}, 0o600); return slot, g[slot]
    def new_studio_key(self):
        """A new secret studio key (Settings → Live). Running connections keep going; pages pick the new key up when they reconnect."""
        c = conf(); c["studio_key"] = secrets.token_urlsafe(18); save(LIVE_CONF, c, 0o600); log.info("new studio key made")
    def guest_sweep(self):
        """Every minute: a guest whose link has expired is disconnected (MediaMTX only checks a link when a connection starts)."""
        now = time.time()
        if now - getattr(self, "_gs_t", 0) < 60: return
        self._gs_t = now; done = getattr(self, "_gs_done", set())
        for slot, info in self.guests().items():
            if info.get("exp", now + 1) < now and (slot, info.get("token")) not in done:
                self.kick(slot); done.add((slot, info.get("token"))); log.info("guest link of %s expired – disconnected", info.get("name"))
        self._gs_done = done
    def guest_remove(self, slot):
        g = self.guests(); g.pop(slot, None); save(GUESTS, {"guests": g}, 0o600)
        self.kick(slot)
    def kick(self, slot):
        """MediaMTX only checks a link when a connection starts: a removed guest is disconnected here (their camera/mic in their slot)."""
        try:
            items = json.loads(urllib.request.urlopen("http://127.0.0.1:9997/v3/webrtcsessions/list", timeout=3).read()).get("items", [])
            for it in items:
                if it.get("path") == slot and it.get("state") == "publish":
                    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:9997/v3/webrtcsessions/kick/{it['id']}", method="POST"), timeout=3)
        except Exception as e: log.warning("kick %s: %s", slot, e)
    def guest_vol(self, slot, vol):
        """Per-guest level 0–2 (200 % = +6 dB boost) – the Broadcast page plays each guest at this level to the Mixcast."""
        g = self.guests()
        if slot not in g: raise ValueError("no such guest")
        g[slot]["vol"] = max(0.0, min(2.0, vol)); save(GUESTS, {"guests": g}, 0o600)
    def guest_mute(self, slot, on):
        """Mute a guest on the Mixcast (their VOL stays as it was – unmute brings it back)."""
        g = self.guests()
        if slot not in g: raise ValueError("no such guest")
        g[slot]["muted"] = bool(on); save(GUESTS, {"guests": g}, 0o600)
    def guest_by_token(self, token):
        for slot, info in self.guests().items():
            if token and info.get("token") == token and info.get("exp", 0) > time.time(): return slot, info
        return None, None
    # ---------- camera slots (OBS CAM 1/2/3 read a stream from MediaMTX) ----------
    def set_cam(self, cam, src):
        if cam not in CAMS or src not in SOURCES: raise ValueError("unknown camera or source")
        prev = self.st["cams"].get(cam)
        for c_, s_ in list(self.st["cams"].items()):      # it was in another CAM already: that CAM gets this CAM's old source (a swap)
            if c_ != cam and s_ == src: self.st["cams"][c_] = prev
        self.st["cams"][cam] = src; save(STATE, self.st); self.apply_cams()
    def apply_cams(self):
        """The OBS inputs are browser sources that play WebRTC straight from MediaMTX (the VDO.Ninja way: ~0.2-0.4 s, steady).
        Cameras / guests: picture only. Studio audio: sound only. A page is only reloaded when its address really changes."""
        with self.tv.olock:
            try:
                cl = self.tv.client()
                # jb: the same steady playout delay for every camera, guest and the studio sound (28 Nov) – relative lip sync unchanged
                want = {feed(cam): FEED + f"?path={src}&audio=0&jb={FEED_JB}" for cam, src in self.st["cams"].items()}
                want["Studio audio"] = FEED + f"?path=studio&audio=1&video=0&jb={FEED_JB}"
                for name, url in want.items():
                    try: cur = cl.get_input_settings(name).input_settings.get("url")
                    except Exception as e: log.warning("input %s: %s", name, e); continue
                    if cur != url:
                        cl.set_input_settings(name, {"url": url, "is_local_file": False, "reroute_audio": True, **({"shutdown": False} if name == "Studio audio" else {}),
                                                     "restart_when_active": False, "fps_custom": True, "fps": 25}, True)
                for cam in self.st["cams"]: self.cam_delay(cl, feed(cam))
                self.sync_audio(cl)
            except Exception as e: log.warning("cams: %s", e); self.tv.cl = None
    # ---------- guests: lip sync (measured) + connection ----------
    def studio_loop_ms(self):
        """How long the radio's sound takes to come back in the studio mix (measured, median of the last 3 – 5 Dec: was 5, too
        slow to follow a change), else a default."""
        m = (getattr(self, "loop_ms", None) or [])[-3:]
        return int(sorted(m)[len(m) // 2]) if m else 650      # (5 Dec: 650 – the Studio page's music buffer is 450 ms now, was 200)
    def guest_sync_ms(self, slot):
        """The measured delay of this guest's voice in the studio mix (median of the last good measurements), else the default."""
        m = self.gmeas.get(slot) or []
        return int(sorted(m)[len(m) // 2]) if m else 300
    def watch_guests(self):
        """Every 5 s: each guest's connection (packets lost on the way to the server, bitrate) from MediaMTX.
        Every ~20 s, while the studio and a guest are connected: measure that guest's lip sync (guestsync.py) and put the
        guest's picture right (only when it changed by more than 25 ms: every change is a small jump in the picture)."""
        n = 0; turn = 0
        while True:
            time.sleep(5); n += 1
            try:
                with urllib.request.urlopen("http://127.0.0.1:9997/v3/webrtcsessions/list", timeout=2) as r: ses = json.loads(r.read()).get("items", [])
                now = time.time(); seen = set()
                for x in ses:
                    p = x.get("path", "")
                    if x.get("state") != "publish" or not re.fullmatch(r"guest\d+", p): continue
                    seen.add(p); got, lost, b = x.get("rtpPacketsReceived", 0), x.get("rtpPacketsLost", 0), x.get("bytesReceived", 0)
                    pr = self._gn_prev.get(p)
                    if pr and pr["id"] == x.get("id") and now > pr["t"]:
                        dg, dl = got - pr["got"], lost - pr["lost"]
                        loss = 100.0 * dl / max(1, dg + dl); kbps = (b - pr["b"]) * 8 / 1000 / (now - pr["t"])
                        g = self.gnet.get(p, {})
                        self.gnet[p] = {"loss": round(loss, 1), "kbps": int(kbps), "t": now, "worst": max(loss, g.get("worst", 0) * 0.9)}
                        if loss >= 2: log.warning("guest %s connection: %.1f %% packets lost, %d kbps", p, loss, kbps)
                    self._gn_prev[p] = {"id": x.get("id"), "got": got, "lost": lost, "b": b, "t": now}
                for p in list(self.gnet):
                    if p not in seen: self.gnet.pop(p, None); self._gn_prev.pop(p, None)
                for p in list(self.gmeas):
                    if p not in seen: self.gmeas.pop(p, None)      # the guest left: a next guest in this slot is measured fresh
            except Exception: pass
            if n % 4: continue
            try:
                paths = mtx_paths()
                if not paths.get("studio", {}).get("ready"): continue
                slots = sorted(s for s, v in paths.items() if re.fullmatch(r"guest\d+", s) and v.get("ready"))
                import guestsync
                rp = ("return-" + self.target()) if self.target() else "return"
                if paths.get(rp, {}).get("ready") and (not slots or turn % 2 == 1):      # (5 Dec: with guests every 2nd turn, was every 3rd)
                    # the studio loop (27 Nov: a media pad's video ran ahead of its sound while LIVE): the radio's sound goes
                    # server -> laptop -> Mixcast -> laptop -> server; a media video waits this long so picture and sound match
                    turn += 1
                    a_, b_ = guestsync.record(rp, "studio", 10.0)
                    if a_ is not None and b_ is not None and guestsync.level_db(a_) > -40 and guestsync.level_db(b_) > -45:
                        ms_, conf_ = guestsync.delay(a_, b_, max_ms=1500, min_ms=50)
                        if ms_ is not None and conf_ >= 8:
                            self.loop_ms = (getattr(self, "loop_ms", []) or [])[-4:] + [ms_]
                            log.info("studio loop measured: the radio's sound is back in the studio mix after %d ms (conf %.0f) -> media videos wait %d ms",
                                     ms_, conf_, self.studio_loop_ms())
                    continue
                if not slots: continue
                slot = slots[turn % len(slots)]; turn += 1
                ms, why = guestsync.measure(slot)
                if ms is None: continue
                hist = (self.gmeas.get(slot) or [])[-4:] + [ms]
                old = self.guest_sync_ms(slot) if self.gmeas.get(slot) else None
                self.gmeas[slot] = hist
                new = self.guest_sync_ms(slot)
                log.info("guest %s lip sync measured: voice %d ms after the picture (conf %.0f) -> using %d ms", slot, ms, why, new)
                if old is None or abs(new - old) > 25:
                    with self.tv.olock:
                        try:
                            cl = self.tv.client()
                            for cam, src in self.st["cams"].items():
                                if src == slot: self.cam_delay(cl, feed(cam))
                        except Exception: self.tv.cl = None
            except Exception as e: log.warning("guest sync: %s", e)
    def cam_delay(self, cl, cam):
        """Lip sync: < 0 = the picture waits (Render Delay, max 500 ms), > 0 = the sound waits (audio sync offset).
        Guests: their voice takes a longer road (guest → server → your laptop → Mixcast → your laptop → server) than their
        picture (guest → server → OBS), so a guest's picture also waits "guest_sync" ms."""
        ms = max(0, -int(self.st.get("lip_sync", 0)))
        src = next((v for k, v in self.st["cams"].items() if feed(k) == cam), "")
        if str(src).startswith("guest"): ms += self.guest_sync_ms(src) + int(self.st.get("guest_adj", 0)) + max(0, int(self.st.get("lip_sync", 0)))   # measured + your fine-tune (+ the studio sound's own wait)
        ms = max(0, min(500, ms))
        try: cl.set_source_filter_settings(cam, "Delay", {"delay_ms": ms})
        except Exception:
            try: cl.create_source_filter(cam, "Delay", "gpu_delay", {"delay_ms": ms})
            except Exception as e: log.warning("cam delay %s: %s", cam, e)
    def sync_audio(self, cl):
        try: cl.set_input_audio_sync_offset("Studio audio", max(0, min(1500, int(self.st.get("lip_sync", 0)))))
        except Exception as e: log.warning("studio audio sync: %s", e)
    # ---------- recording ----------
    def start_rec(self, why="manual", name=None, what=None):
        """what: both (video .mp4 + radio .mp3) | audio | video. Each file is written by its own systemd unit (hype-rec-*),
        outside the engine: an engine restart (update) never stops a recording."""
        if self.rec and self.rec_alive(): return
        self.rec = None
        what = what or self.st.get("rec_what", "both")     # Settings → Live: video + audio / video / audio
        os.makedirs(REC_DIR, exist_ok=True)
        try:
            import pwd, grp; os.chown(REC_DIR, pwd.getpwnam("upload").pw_uid, grp.getgrnam("hype").gr_gid); os.chmod(REC_DIR, 0o2775)
        except Exception: pass
        t = self.target()          # LIVE on a theme station: its sound (its own 256k internal mount) and its name on the file
        tn = (self.name_for(t) if (t and self.name_for) else None) or t
        base = os.path.join(REC_DIR, time.strftime("%Y-%m-%d %H%M ") + safe_name(name or (tn + " live" if t else self.show_title())))
        radio = "http://127.0.0.1:8000/%s-rec.ogg" % t if t else RADIO        # (a station's internal mount is lossless since 15 Dec)
        jobs = []
        if what in ("both", "video"):
            jobs.append(("hype-rec-video", "mp4", ["-i", PROGRAM, "-c", "copy", "-f", "mp4", "-movflags", "+frag_keyframe+empty_moov+default_base_moof"]))
        if what in ("both", "audio"):
            jobs.append(("hype-rec-audio", "mp3", ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_at_eof", "1", "-reconnect_delay_max", "2",
                                                   "-i", radio, "-c:a", "libmp3lame", "-b:a", "256k", "-ar", "44100", "-f", "mp3"]))
        # if the input stops (radio or OBS restarted) ffmpeg ends: the loop goes on in "<name> part2", part3 … – never cut off.
        # RuntimeMaxSec: a forgotten recording stops by itself after 8 hours.
        loop = ('B="$1"; X="$2"; shift 2; n=1; while :; do f="$B.$X"; [ $n -gt 1 ] && f="$B part$n.$X"; '
                '/usr/bin/ffmpeg -hide_banner -loglevel error -nostdin -y "$@" "$f"; [ -s "$f" ] && n=$((n+1)); sleep 2; done')
        units = []
        for unit, ext, args in jobs:
            subprocess.run(["systemctl", "stop", unit], capture_output=True); subprocess.run(["systemctl", "reset-failed", unit], capture_output=True)
            r = subprocess.run(["systemd-run", "--unit=" + unit, "--collect", "--quiet", "-p", "Nice=5", "-p", "RuntimeMaxSec=8h",
                                "/bin/sh", "-c", loop, "rec", base, ext] + args, capture_output=True, text=True)
            if r.returncode == 0: units.append(unit)
            else: log.warning("recording %s: %s", unit, r.stderr.strip()[-200:])
        self.rec = {"why": why, "start": time.time(), "file": os.path.basename(base), "units": units}
        save(REC_STATE, self.rec); log.info("recording %s", base)
    def rec_alive(self):
        if not self.rec: return False
        try: return all(subprocess.run(["systemctl", "is-active", "--quiet", u]).returncode == 0 for u in self.rec.get("units", [])) and bool(self.rec.get("units"))
        except Exception: return False
    def rec_restore(self):
        """After an engine restart: a recording that is still running is picked up again."""
        r = load(REC_STATE, None)
        if r and r.get("units"):
            self.rec = r
            if not self.rec_alive(): self.rec = None; save(REC_STATE, {})
            else: log.info("recording still running: %s", r.get("file"))
    def stop_rec(self):
        if not self.rec: return
        for u in self.rec.get("units", []): subprocess.run(["systemctl", "stop", u], capture_output=True)
        log.info("recording stopped: %s", self.rec["file"]); base = os.path.join(REC_DIR, self.rec["file"]); self.rec = None; save(REC_STATE, {})
        self.rec_finish(base)
    def rec_finish(self, base):
        """The video is recorded as a fragmented MP4 (a crash or power cut still leaves a playable file), but a browser then has
        to read through the whole file before it can play or jump (27 Nov: a 6.8 GB show took minutes to open in the library).
        After the recording: the same video and sound copied into a normal MP4 with its index at the front (no re-encoding,
        about a minute, idle disk / 1 core), then put in place; the library row gets the new size so it isn't indexed again
        (the TV copy stays valid: the content is the same)."""
        py = ("import sqlite3,os,sys; f=sys.argv[1]; st=os.stat(f); p=os.path.relpath(f,'/srv/hype'); "
              "c=sqlite3.connect('/srv/hype-data/library.db',timeout=30); c.execute('UPDATE items SET size=?, mtime=? WHERE path=?',(st.st_size,st.st_mtime,p)); c.commit()")
        sh = ('sleep 5; for f in "$1".mp4 "$1 part"*.mp4; do [ -s "$f" ] || continue; t="/srv/hype-data/tmp/rec_finish_$$.mp4"; mkdir -p /srv/hype-data/tmp; '
              'if ffmpeg -hide_banner -loglevel error -nostdin -y -i "$f" -map 0 -c copy -movflags +faststart "$t" && [ -s "$t" ]; then '
              'chown --reference="$f" "$t"; chmod --reference="$f" "$t"; touch -r "$f" "$t"; mv -f "$t" "$f" && python3 -c "$2" "$f"; '
              'else rm -f "$t"; fi; done')
        try:
            subprocess.run(["systemctl", "reset-failed", "hype-rec-finish"], capture_output=True)
            subprocess.run(["systemd-run", "--unit=hype-rec-finish", "--collect", "--quiet", "-p", "CPUQuota=100%", "-p", "IOWeight=10",
                            "nice", "-n", "19", "ionice", "-c3", "/bin/sh", "-c", sh, "fin", base, py], capture_output=True, timeout=10)
        except Exception as e: log.warning("recording finish: %s", e)
    # ---------- restream ----------
    def dests(self):
        return load(RESTREAM, {"dests": {}}).get("dests", {})
    def save_dests(self, dests):
        clean = {}
        for k, d in (dests or {}).items():
            k = re.sub(r"[^a-z0-9_-]", "", k.lower())[:20] or secrets.token_hex(3)
            old = self.dests().get(k, {})
            key = d.get("key") if d.get("key") and "•" not in d.get("key") else old.get("key", "")
            clean[k] = {"name": (d.get("name") or k)[:40], "url": (d.get("url") or "").strip(), "key": key, "with_live": bool(d.get("with_live"))}
        save(RESTREAM, {"dests": clean}, 0o600)
    def restream(self, k, on, manual=False):
        d = self.dests().get(k)
        if manual:      # remember the ones you switch by hand (the button), so they come back after an engine restart
            m = set(self.st.get("rest_manual") or [])
            (m.add if on else m.discard)(k); self.st["rest_manual"] = sorted(m); save(STATE, self.st)
        if on and d and d.get("url"):
            if k in self.rest and self.rest[k].alive(): return
            target = d["url"].rstrip("/") + ("/" + d["key"] if d.get("key") else "")
            self.rest[k] = Proc("restream " + d["name"], ["-i", PROGRAM, "-c", "copy", "-f", "flv", target]); log.info("restream ON: %s", d["name"])
        elif not on and k in self.rest:
            self.rest.pop(k).stop(); log.info("restream OFF: %s", d["name"] if d else k)
    # ---------- status for the panel ----------
    def status(self):
        paths = mtx_paths(); g = self.guests(); c = conf()
        def on(p): return bool(paths.get(p, {}).get("ready"))
        return {
            "live": self.live, "live_since": self.live_since, "studio_online": on("studio"), "return_online": on("return-" + self.target() if self.target() else "return"),
            "target": self.target(), "return_path": ("return-" + self.target()) if self.target() else "return",
            "sources": {s: {"online": on(s), "name": (g.get(s) or {}).get("name") if s.startswith("guest") else {"cam1": "Studio cam 1", "cam2": "Studio cam 2", "cam3": "Studio cam 3", "screen": "Screen share"}[s]} for s in SOURCES},
            "cams": self.st["cams"], "lip_sync": self.st.get("lip_sync", 0), "guest_adj": self.st.get("guest_adj", 0), "guest_sync": {s: self.guest_sync_ms(s) for s in self.gmeas}, "guest_net": {s: {k: v for k, v in d.items() if k != "t"} for s, d in self.gnet.items()}, "air": self.air, "drops": self.drops, "audio_split": bool(self.st.get("audio_split")), "pads_to": self.st.get("pads_to", "1"), "return2_online": on("return2"), "auto_record": self.st.get("auto_record", True), "rec_what": self.st.get("rec_what", "both"),
            "guests": {s: {"name": i["name"], "token": i["token"], "exp": i["exp"], "online": on(s), "vol": i.get("vol", 1.0), "muted": bool(i.get("muted")), "mode": i.get("mode", "video")} for s, i in g.items()},
            "rec": {"since": self.rec["start"], "file": self.rec["file"], "ok": self.rec_alive()} if self.rec else None,
            "restream": {k: {"name": d["name"], "on": k in self.rest and not self.rest[k].stop_, "ok": k in self.rest and self.rest[k].healthy(),
                             "err": ((self.rest[k].err.replace(d["key"], "•••") if d.get("key") else self.rest[k].err)[-160:] if k in self.rest and not self.rest[k].healthy() else ""),   # (never the stream key)
                             "with_live": d.get("with_live"), "url": d["url"], "key": ("•" * 8) if d.get("key") else ""} for k, d in self.dests().items()},
            "studio_key": c["studio_key"]}
    def settings(self, d):
        if "auto_record" in d: self.st["auto_record"] = bool(d["auto_record"])
        if d.get("rec_what") in ("both", "video", "audio"): self.st["rec_what"] = d["rec_what"]
        if "audio_split" in d or "pads_to" in d:
            if "audio_split" in d: self.st["audio_split"] = bool(d["audio_split"])
            if d.get("pads_to") in ("1", "2"): self.st["pads_to"] = d["pads_to"]
            save(STATE, self.st); self.apply_audio()
            log.info("music routing: %s, pads + media with AUX %s", "SPLIT" if self.st.get("audio_split") else "single studio mix", self.st.get("pads_to", "1"))
        if "lip_sync" in d or "guest_adj" in d:
            if "lip_sync" in d: self.st["lip_sync"] = max(-500, min(1500, int(d["lip_sync"])))
            if "guest_adj" in d: self.st["guest_adj"] = max(-200, min(200, int(d["guest_adj"])))
            with self.tv.olock:
                try:
                    cl = self.tv.client()
                    for cam in CAMS: self.cam_delay(cl, feed(cam))
                    self.sync_audio(cl)
                except Exception: self.tv.cl = None
        save(STATE, self.st)
        if "dests" in d: self.save_dests(d["dests"])
