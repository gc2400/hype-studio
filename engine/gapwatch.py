#!/usr/bin/env python3
"""Hype gap watch (diagnostic, 27 Nov; a permanent service since 1 Dec – hype-gapwatch): listens to the TV sound bus (hype_air.monitor) all day and logs every dropout
(pure digital silence 5-400 ms with sound right before and after), with the exact time and what was going on:
the load, the last radio-engine / station events in the 2 s before, and whether the radio stream (Icecast, before Pulse)
had the same gap. Log: /var/log/hype-gapwatch.log"""
import subprocess, array, math, time, os, threading, datetime, collections
SR, W = 48000, 240                       # 5 ms windows
LOG = "/var/log/hype-gapwatch.log"
def db(seg):
    ms = sum(x * x for x in seg) / max(1, len(seg))
    return 10 * math.log10(ms / 1073741824.0) if ms > 0 else -130.0
def log(msg):
    with open(LOG, "a") as f: f.write(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] + "  " + msg + "\n")

class Watch:
    """Streams s16le mono from cmd; calls on_gap(t_start, ms) for each dropout."""
    def __init__(self, name, cmd, env=None):
        self.name, self.cmd, self.env, self.gaps = name, cmd, env, collections.deque(maxlen=500)
    def run(self):
        while True:
            try:
                p = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=self.env)
                t0 = time.time(); n = 0; hist = collections.deque(maxlen=40); run = 0; gap_start = None
                while True:
                    b = p.stdout.read(W * 2)
                    if not b or len(b) < W * 2: break
                    a = array.array("h"); a.frombytes(b); e = db(a); t = t0 + n * W / SR; n += 1
                    if e < -100:
                        if run == 0: gap_start = t; before = max(hist) if hist else -130
                        run += 1
                    else:
                        if run and e > -45 and before > -45 and 1 <= run <= 80:
                            self.gaps.append((gap_start, run * 5)); self.on_gap(gap_start, run * 5)
                        run = 0
                    hist.append(e)
                p.kill()
            except Exception as ex: log(f"{self.name}: error {ex}")
            time.sleep(5)
    def on_gap(self, t, ms): pass

def recent_events(t):
    """Journal lines of the Hype services in the 3 s before the gap (song starts, file opens, scene switches)."""
    since = datetime.datetime.fromtimestamp(t - 3).strftime("%Y-%m-%d %H:%M:%S")
    until = datetime.datetime.fromtimestamp(t + 1).strftime("%Y-%m-%d %H:%M:%S")
    try:
        out = subprocess.run(["journalctl", "--since", since, "--until", until, "--no-pager", "-o", "short-precise",
                              "-u", "hype-radio", "-u", "hype-engine", "-u", "hype-engine@ambiente", "-u", "hype-engine@latina",
                              "-u", "hype-channels", "-u", "hype-obs", "-u", "hype-pulse", "-u", "hype-ladder", "-u", "hype-indexer"],
                             capture_output=True, text=True, timeout=10).stdout.splitlines()
        keep = [l[7:23] + " " + l.split(": ", 1)[-1][:110] for l in out if "path not found" not in l]
        return keep[-8:]
    except Exception: return []

air = Watch("TV bus", ["parec", "-d", "hype_air.monitor", "--format=s16le", "--rate=48000", "--channels=1", "--raw"],
            env=dict(os.environ, XDG_RUNTIME_DIR="/run/hype"))
mp3 = Watch("radio stream", ["ffmpeg", "-v", "quiet", "-user_agent", "HypeStudio-gapwatch", "-i", "http://127.0.0.1:8000/radio.mp3", "-ac", "1", "-ar", "48000", "-f", "s16le", "-"],
            env=dict(os.environ))
def on_air_gap(t, ms):
    def later():
        time.sleep(4)                                    # the stream is a bit behind: look for the same gap there
        same = [g for g in list(mp3.gaps) if abs(g[0] - t) < 4.0]
        la = os.getloadavg()[0]
        iow = open("/proc/pressure/io").read().split()[1] if os.path.exists("/proc/pressure/io") else "?"
        log(f"GAP {ms} ms on the TV sound bus | radio stream: {'SAME GAP' if same else 'no gap'} | load {la:.2f} | io {iow}")
        for l in recent_events(t): log("      " + l)
    threading.Thread(target=later, daemon=True).start()
air.on_gap = on_air_gap
def on_mp3_gap(t, ms):
    def later():
        time.sleep(4)
        if not [g for g in list(air.gaps) if abs(g[0] - t) < 4.0]:
            log(f"GAP {ms} ms on the radio stream only (not on the TV sound bus) | load {os.getloadavg()[0]:.2f}")
    threading.Thread(target=later, daemon=True).start()
mp3.on_gap = on_mp3_gap
# 28 Nov: also what viewers really hear - the TV program out of OBS (with paired videos that is the video own sound, not the bus)
prog = Watch("TV program", ["ffmpeg", "-v", "quiet", "-i", "rtmp://127.0.0.1/live/program", "-vn", "-ac", "1", "-ar", "48000", "-f", "s16le", "-"], env=dict(os.environ))
def on_prog_gap(t, ms):
    def later():
        time.sleep(4)
        bus = [g for g in list(air.gaps) if abs(g[0] - t) < 5.0]
        log(f"GAP {ms} ms in the TV PROGRAM (what viewers hear) | TV sound bus: {'same gap' if bus else 'clean'} | load {os.getloadavg()[0]:.2f}")
        for l in recent_events(t): log("      " + l)
    threading.Thread(target=later, daemon=True).start()
prog.on_gap = on_prog_gap
threading.Thread(target=prog.run, daemon=True).start()
log("gap watch started (TV bus + radio stream + TV program)")
threading.Thread(target=mp3.run, daemon=True).start()
air.run()
