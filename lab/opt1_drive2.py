#!/usr/bin/env python3
"""Option 1 LAB, exact version (1 Dec). The lab radio (lab.liq) plays the radio line on the LEFT and the TV line on the RIGHT
of ONE recording (sink lab_cur), so the time between them is measured exactly.
Songs: normal songs paired with an exact WAV copy of themselves (the TV line must then be identical to the radio line: any
offset = the two players are NOT in lockstep), alternated with real paired videos (their soundtrack on the TV line).
Every few songs a panel action (skip / seek / cut) – the two players must stay in lockstep after it.
Log: /root/tvh/opt1/exact.log"""
import os; os.environ["OMP_NUM_THREADS"] = "1"
import json, time, socket, random, sqlite3, hashlib, threading, subprocess, datetime, numpy as np
L = "/root/tvh/opt1/"; SR = 8000; env = dict(os.environ, XDG_RUNTIME_DIR="/run/hype"); ROOT = "/srv/hype"; FAKE = L + "fake/"
def log(s): open(L + "exact.log", "a").write(datetime.datetime.now().strftime("%H:%M:%S") + "  " + s + "\n")
c = sqlite3.connect("file:/srv/hype-data/library.db?mode=ro", uri=True, check_same_thread=False)
def item(path):
    r = c.execute("SELECT path, artist, title, COALESCE(cue_start,0), cue_mix, cue_end, duration, lufs FROM items WHERE path=?", (path,)).fetchone()
    return dict(zip(["path", "artist", "title", "cs", "cm", "ce", "dur", "lufs"], r))
key = lambda p: hashlib.sha1(p.encode()).hexdigest()[:16]
paired = [r[0] for r in c.execute("SELECT path FROM items WHERE mode='pair' AND problem IS NULL").fetchall() if os.path.exists("/srv/hype-data/pairtv/%s.wav" % key(r[0]))]
normal = [r[0] for r in c.execute("SELECT path FROM items WHERE section='music' AND mode='audio' AND problem IS NULL AND lufs IS NOT NULL AND path LIKE '%.mp3' AND cue_start > 0.2 AND duration < 260 ORDER BY random() LIMIT " + os.environ.get("NSONGS", "14")).fetchall()]
os.makedirs(FAKE, exist_ok=True)
for p in normal:      # the exact copy: the same song decoded to float WAV at 48 kHz (what the TV files of option 1 are)
    f = FAKE + key(p) + ".wav"
    if not os.path.exists(f):
        subprocess.run(["nice", "-n", "19", "ffmpeg", "-v", "error", "-y", "-threads", "1", "-i", os.path.join(ROOT, p), "-ar", "48000", "-c:a", "pcm_f32le", f])
log("start: %d paired songs, %d normal songs with an exact copy" % (len(paired), len(normal)))
def ann(it, f):
    cs = it["cs"]; ce = it["ce"] or it["dur"]; cm = it["cm"] if it["cm"] and it["cm"] > cs else ce
    cross = max(0.3, min(1.5, max(ce, it["dur"] or ce) - cm)); gain = 0.0 if it["lufs"] is None else max(-12., min(12., -14.0 - it["lufs"]))
    q = lambda v: str(v or "").replace('"', "'").replace("\\", "/")
    return ('annotate:liq_cue_in="%.2f",liq_cue_out="%.2f",liq_cross_duration="%.2f",liq_amplify="%.2f dB",hype_fade="%.2f",hype_curve="1",'
            'artist="%s",title="%s",hype_path="%s",hype_id="lab":%s') % (cs, cm + cross, cross, gain, cross, q(it["artist"]), q(it["title"]), q(it["path"]), f)
def telnet(cmd):
    s = socket.create_connection(("127.0.0.1", 1399), timeout=5); s.sendall((cmd + "\nquit\n").encode()); d = b""
    while True:
        b = s.recv(4096)
        if not b: break
        d += b
    return d.decode(errors="ignore")
state = {"n": 0, "plays": {}}
def push_next():
    state["n"] += 1
    if state["n"] % 3 == 0: p = random.choice(paired); tv = "/srv/hype-data/pairtv/%s.wav" % key(p); kind = "PAIR"
    else: p = random.choice(normal); tv = FAKE + key(p) + ".wav"; kind = "copy"
    it = item(p); telnet("pair.push %s|%s" % (ann(it, os.path.join(ROOT, p)), ann(it, tv)))
    state["plays"][p] = kind
def poll():
    last = None; n = 0
    while True:
        try:
            rid = next((x for x in telnet("request.on_air").split() if x.isdigit()), None)
            if rid and rid != last:
                md = telnet("request.metadata %s" % rid)
                hp = next((l.split("=", 1)[1].strip().strip('"') for l in md.splitlines() if l.startswith("hype_path=")), None)
                if hp:
                    last = rid; n += 1; state["now"] = (hp, time.time()); log("ON AIR %-4s %s" % (state["plays"].get(hp, "?"), os.path.basename(hp)[:50]))
                    if len([x for x in telnet("q.queue").split() if x.isdigit()]) < 2: push_next()
                    if n % 4 == 0:      # a panel action 40 s into this song: the players must stay together
                        act = random.choice(["seek", "skip", "cut"])
                        def do(a=act):
                            time.sleep(40)
                            r = telnet("radio.seek 15" if a == "seek" else "radio." + a); log("ACTION %s (%s)" % (a, r.strip().splitlines()[0] if r.strip() else ""))
                        threading.Thread(target=do, daemon=True).start()
        except Exception as e: log("poll err %s" % e)
        time.sleep(0.5)
time.sleep(3); push_next(); push_next(); threading.Thread(target=poll, daemon=True).start()
# the recording: radio LEFT, TV RIGHT
p = subprocess.Popen(["parec", "-d", "lab_cur.monitor", "--raw", "--format=s16le", "--rate=%d" % SR, "--channels=2", "--latency-msec=50"], stdout=subprocess.PIPE, env=env)
buf = []; z = [0, 0]; t_start = time.time(); t_last = time.time()
while True:
    b = p.stdout.read(SR // 100 * 4)
    if not b: break
    x = np.frombuffer(b, dtype=np.int16).reshape(-1, 2); buf.append(x)
    if len(buf) > 1000: buf.pop(0)
    for ch in (0, 1):
        if np.max(np.abs(x[:, ch])) == 0: z[ch] += 1
        else:
            if 1 <= z[ch] <= 50 and time.time() - t_start > 30: log("%s  HOLE %d ms" % ("RADIO" if ch == 0 else "TV", z[ch] * 10))
            z[ch] = 0
    if time.time() - t_last > 15 and "now" in state:
        t_last = time.time(); hp, _t = state["now"]; kind = state["plays"].get(hp, "?")
        a = np.concatenate(buf[-500:]).astype(np.float32); l, r = a[:, 0] - a[:, 0].mean(), a[:, 1] - a[:, 1].mean()
        if kind == "copy" and np.std(l) > 50 and np.std(r) > 50:
            n = 1 << int(np.ceil(np.log2(2 * len(l)))); cc = np.fft.irfft(np.fft.rfft(r, n) * np.conj(np.fft.rfft(l, n)), n)
            cc = np.concatenate([cc[-800:], cc[:801]]); k = int(np.argmax(cc)) - 800
            corr = float(cc.max() / (np.linalg.norm(l) * np.linalg.norm(r) + 1e-9))
            log("copy  TV vs radio %+6.1f ms (match %.2f)  %s" % (k / SR * 1000, corr, os.path.basename(hp)[:40]))
