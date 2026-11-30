#!/usr/bin/env python3
"""Small copies of the cameras and guests for previews (30 Nov) – installed to /opt/hype by the updater.

The panel's camera slots and the guest previews on the Broadcast page played every camera / guest at full quality
(up to 1080p), so a laptop decoded 4-5 big live videos at once for small boxes. This makes a 640x360 picture-only copy of
each camera / guest / screen while it is live ("cam1" -> "cam1_lo"), (processor decode, a small x264 encode). On air and on TV nothing
changes: OBS keeps using the full streams. A copy stops when its source goes away."""
import json, os, re, subprocess, time, urllib.request, signal, sys

API = "http://127.0.0.1:9997/v3/paths/list"
WEBRTC = "http://127.0.0.1:9997/v3/webrtcsessions/list"
WATCH = {"preview", "return", "return2"}
last_watch = time.time()
SRC = re.compile(r"^(cam\d+|guest\d+|screen\d*)$")
running = {}      # path -> (Popen, started)
backoff = {}      # path -> earliest next try

def ffmpeg(path):
    cmd = ["nice", "-n", "10", "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
           # (30 Nov: no VA-API here – Chrome changes a camera's picture size while it adapts (270p -> 540p -> 720p), and at every
           #  change the VA-API filter chain failed ("Function not implemented"): the copy restarted every few seconds, and every
           #  restart asked the laptop for a fresh keyframe. Processor decode + a small x264 encode copes with size changes.)
           "-rtsp_transport", "tcp", "-fflags", "nobuffer", "-flags", "low_delay", "-threads", "2", "-i", f"rtsp://127.0.0.1:8554/{path}",
           "-an", "-vf", "fps=25,scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:-1:-1,format=yuv420p",
           "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-profile:v", "baseline", "-threads", "1",
           "-g", "50", "-b:v", "500k", "-maxrate", "500k", "-bufsize", "500k",
           "-f", "rtsp", "-rtsp_transport", "tcp", f"rtsp://127.0.0.1:8554/{path}_lo"]
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

def stop(path):
    p, _ = running.pop(path, (None, 0))
    if p and p.poll() is None:
        p.terminate()
        try: p.wait(5)
        except Exception: p.kill()

def on_exit(*_):
    for k in list(running): stop(k)
    sys.exit(0)
signal.signal(signal.SIGTERM, on_exit)

while True:
    try:
        items = json.load(urllib.request.urlopen(API, timeout=4)).get("items", [])
        live = {i["name"] for i in items if SRC.match(i["name"]) and i.get("ready") and any(t.lower().startswith(("h264", "vp8", "vp9", "av1", "h265")) for t in (i.get("tracks") or []))}
    except Exception as e:
        print("paths:", e, flush=True); time.sleep(5); continue
    # 30 Nov: only while someone watches – the panel's preview or the Broadcast page's music (a WebRTC reader of preview /
    # return / return2) or a small copy itself; then kept 90 s after the last one, so a page reload doesn't restart them
    try:
        ses = json.load(urllib.request.urlopen(WEBRTC, timeout=4)).get("items", [])
        if any(x.get("state") == "read" and (x.get("path") in WATCH or str(x.get("path", "")).endswith("_lo")) for x in ses): last_watch = time.time()
    except Exception: last_watch = time.time()          # (not known: keep them)
    if time.time() - last_watch > 90: live = set()
    for path in list(running):
        p, t0 = running[path]
        if path not in live: stop(path); print("stopped", path, flush=True)
        elif p.poll() is not None:
            err = (p.stderr.read() or "").strip().splitlines()[-1:] if p.stderr else []
            print("ended", path, err, flush=True); running.pop(path, None)
            backoff[path] = time.time() + (5 if time.time() - t0 > 60 else 30)
    for path in live:
        if path not in running and time.time() >= backoff.get(path, 0):
            running[path] = (ffmpeg(path), time.time()); print("started", path, "->", path + "_lo", flush=True)
    time.sleep(3)
