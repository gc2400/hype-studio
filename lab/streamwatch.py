#!/usr/bin/env python3
"""1 Dec: two measurements for 20 min, side by side with the song changes on Hype Radio.
A) the MP3 stream as a listener gets it (127.0.0.1:8000/radio.mp3): bytes per 100 ms -> pauses / bursts in the delivery
B) the AGC: gain (dB), lift and state every 0.5 s (engine /level)
Log: /root/tvh/streamwatch/log.txt"""
import time, json, threading, urllib.request, os
D = "/root/tvh/streamwatch/"; os.makedirs(D, exist_ok=True); END = time.time() + 1200
def log(s): open(D + "log.txt", "a").write(time.strftime("%H:%M:%S") + ("%.1f" % (time.time() % 1))[1:] + "  " + s + "\n")
def songs():
    last = None
    while time.time() < END:
        try:
            n = json.load(urllib.request.urlopen("http://127.0.0.1:8090/state", timeout=3))["now"]
            if n.get("started") != last: last = n.get("started"); log("SONG %s – %s (%s)" % (n.get("artist"), n.get("title"), n.get("mode")))
        except Exception: pass
        time.sleep(0.5)
def agc():
    prev = None
    while time.time() < END:
        try:
            l = json.load(urllib.request.urlopen("http://127.0.0.1:8090/level", timeout=3))
            cur = (l.get("agc"), l.get("agc_state"))
            if cur != prev: log("AGC %+.1f dB %s  (lufs %s)" % (l.get("agc") or 0, l.get("agc_state"), l.get("lufs"))); prev = cur
        except Exception: pass
        time.sleep(0.5)
threading.Thread(target=songs, daemon=True).start(); threading.Thread(target=agc, daemon=True).start()
rq = urllib.request.Request("http://127.0.0.1:8000/radio.mp3", headers={"User-Agent": "HypeStudio-streamwatch"})
r = urllib.request.urlopen(rq, timeout=10); t0 = time.time(); got = 0; win = time.time(); start = time.time()
while time.time() < END:
    b = r.read(512); got += len(b)
    now = time.time()
    if now - win >= 0.5:
        rate = got * 8 / (now - win) / 1000
        if now - start > 20 and (rate < 60 or rate > 260): log("STREAM %.0f kbit/s over %.1f s (128 normal)" % (rate, now - win))
        got = 0; win = now
