#!/usr/bin/env python3
"""Option 1 LAB driver + meter (30 Nov). Runs the lab radio (lab.liq, telnet 1399): pushes songs like the engine does –
paired songs as "song | its soundtrack on the song timeline", normal songs as "song | the same song" – and measures:
  RADIO line (lab_fx) vs the song file, TV line (lab_cur) vs the soundtrack (paired) or the song (normal): offset in ms,
  holes (pure silence 10-500 ms) on both lines, and the ID over the intro is not part of this lab.
Log: /root/tvh/opt1/result.log. Light: one thread, nice 19."""
import os; os.environ["OMP_NUM_THREADS"] = "1"
import json, time, socket, random, sqlite3, hashlib, threading, subprocess, datetime, http.server, numpy as np
L = "/root/tvh/opt1/"; SR = 8000; env = dict(os.environ, XDG_RUNTIME_DIR="/run/hype"); ROOT = "/srv/hype"
def log(s): open(L + "result.log", "a").write(datetime.datetime.now().strftime("%H:%M:%S") + "  " + s + "\n")
c = sqlite3.connect("file:/srv/hype-data/library.db?mode=ro", uri=True, check_same_thread=False)
def item(path):
    r = c.execute("SELECT path, artist, title, COALESCE(cue_start,0), cue_mix, cue_end, duration, lufs FROM items WHERE path=?", (path,)).fetchone()
    return dict(zip(["path", "artist", "title", "cs", "cm", "ce", "dur", "lufs"], r))
paired = [r[0] for r in c.execute("SELECT path FROM items WHERE mode='pair' AND problem IS NULL ORDER BY random()").fetchall()]
paired = [p for p in paired if os.path.exists("/srv/hype-data/pairtv/%s.wav" % hashlib.sha1(p.encode()).hexdigest()[:16])]
normal = [r[0] for r in c.execute("SELECT path FROM items WHERE section='music' AND mode='clip' AND problem IS NULL AND lufs IS NOT NULL ORDER BY random() LIMIT 60").fetchall()]
log("start: %d paired songs with a soundtrack file, %d normal songs" % (len(paired), len(normal)))
def ann(it, f):
    cs = it["cs"]; ce = it["ce"] or it["dur"]; cm = it["cm"] if it["cm"] and it["cm"] > cs else ce
    cross = max(0.3, min(5.0, 1.5, max(ce, it["dur"] or ce) - cm)); gain = 0.0 if it["lufs"] is None else max(-12., min(12., -14.0 - it["lufs"]))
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
state = {"plays": {}, "n": 0}
def push_next():
    state["n"] += 1
    p = paired[state["n"] % len(paired)] if state["n"] % 2 else random.choice(normal)       # every other song a paired video
    it = item(p); sf = os.path.join(ROOT, p)
    tvf = "/srv/hype-data/pairtv/%s.wav" % hashlib.sha1(p.encode()).hexdigest()[:16] if p in paired else sf
    r = telnet("pair.push %s|%s" % (ann(it, sf), ann(it, tvf)))
    state["plays"][p] = {"it": it, "tv": tvf, "pair": p in paired}
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
        if self.path == "/track" and d.get("hype_path"):
            st = state["plays"].get(d["hype_path"])
            if st: state["now"] = (d["hype_path"], time.time()); state["starts"] = state.get("starts", 0) + 1
            push_next()
    def log_message(self, *a): pass
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", 8099), H).serve_forever, daemon=True).start()
def pcm(f, ss, t):
    a = ["nice", "-n", "19", "ffmpeg", "-hide_banner", "-loglevel", "error", "-threads", "1", "-ss", "%.3f" % ss, "-i", f, "-t", str(t), "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    return np.frombuffer(subprocess.run(a, capture_output=True, timeout=60).stdout, dtype=np.int16).astype(np.float32)
def find(seg, song, w0):
    seg = seg - seg.mean(); n = 1 << int(np.ceil(np.log2(len(seg) + len(song))))
    cc = np.fft.irfft(np.fft.rfft(song, n) * np.conj(np.fft.rfft(seg, n)), n)[:len(song) - len(seg) + 1]
    c2 = np.concatenate([[0.], np.cumsum(song.astype(np.float64) ** 2)]); e = np.sqrt(np.maximum(c2[len(seg):] - c2[:-len(seg)], 1e-9)) * np.linalg.norm(seg)
    r = cc / e; k = int(np.argmax(r)); return w0 + k / SR, float(r[k])
RING = {}
def listen(name, sink):
    p = subprocess.Popen(["parec", "-d", sink + ".monitor", "--raw", "--format=s16le", "--rate=%d" % SR, "--channels=1", "--latency-msec=50"], stdout=subprocess.PIPE, env=env)
    w = SR // 100; z = 0; buf = []
    while True:
        b = p.stdout.read(w * 2)
        if not b: break
        x = np.frombuffer(b, dtype=np.int16); buf.append(x)
        if len(buf) > 700: buf.pop(0)
        RING[name] = (time.time(), list(buf))
        if np.max(np.abs(x)) == 0: z += 1
        else:
            if 1 <= z <= 50 and state.get("starts", 0) >= 1: log("%s  HOLE %d ms" % (name, z * 10))
            z = 0
for nm, sk in (("RADIO", "lab_fx"), ("TV", "lab_cur")): threading.Thread(target=listen, args=(nm, sk), daemon=True).start()
time.sleep(3); push_next(); push_next()
# (Liquidsoap's /track post did not arrive in the lab – poll what is on air instead)
def poll():
    last = None
    while True:
        try:
            r = telnet("request.on_air").split()
            rid = next((x for x in r if x.isdigit()), None)
            if rid and rid != last:
                md = telnet("request.metadata %s" % rid)
                hp = next((l.split("=", 1)[1].strip().strip('"') for l in md.splitlines() if l.startswith("hype_path=")), None)
                if hp and hp in state["plays"]:
                    last = rid; state["now"] = (hp, time.time()); state["starts"] = state.get("starts", 0) + 1
                    qn = telnet("q.queue").split(); 
                    if len([x for x in qn if x.isdigit()]) < 2: push_next()
        except Exception as e: log("poll err %s" % e)
        time.sleep(0.5)
threading.Thread(target=poll, daemon=True).start()
while True:
    time.sleep(45)
    try:
        if "now" not in state: continue
        p, t0 = state["now"]; st = state["plays"][p]; it = st["it"]
        (tr, br), (tt, bt) = RING["RADIO"], RING["TV"]
        el = min(tr, tt) - 4.5 - t0
        if el < 8: continue
        a_r = np.concatenate(br[-450:-50]).astype(np.float32); a_t = np.concatenate(bt[-450:-50]).astype(np.float32)   # the same 4 s on both lines
        w0 = max(0, it["cs"] + el - 5)
        pr, mr = find(a_r, pcm(os.path.join(ROOT, p), w0, 16), w0)
        pt, mt = find(a_t, pcm(st["tv"], w0, 16), w0)
        log("%-5s %-30s %3.0fs in | radio match %.2f, TV match %.2f | TV vs radio %+.0f ms" % ("PAIR" if st["pair"] else "song", (it["title"] or "")[:30], el, mr, mt, (pt - pr) * 1000))
    except Exception as e: log("err %s" % e)
