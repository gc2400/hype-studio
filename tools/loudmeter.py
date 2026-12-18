#!/usr/bin/env python3
"""Hype loudness meter (18 Dec 2026) – the light replacement for /root/loudlog.py.

loudlog.py asked the players (Liquidsoap) over telnet every 2 s and is the likely cause of the two Liquidsoap crashes on
17 Dec. This one never talks to the players: it listens to the internal lossless streams on Icecast (rec.ogg,
ambiente-rec.ogg, latina-rec.ogg – not counted as listeners) like any listener and measures them with ffmpeg's EBU R128 meter.

Every minute, one line per station in /var/log/hype/loud.log:
  time  station  S=<short-term LUFS, average of the minute>  M=<momentary max>  pk=<sample peak max, dBFS>  hot=<% of 100 ms blocks peaking above -1 dBFS>
(No limiter figure: that number only exists inside the player.)
"""
import re, subprocess, threading, time, os, collections

MOUNTS = {"radio": "rec.ogg", "ambiente": "ambiente-rec.ogg", "latina": "latina-rec.ogg"}
LOG = "/var/log/hype/loud.log"
RX = re.compile(r"M:\s*(-?[\d.]+|-inf)\s+S:\s*(-?[\d.]+|-inf)")
PKX = re.compile(r"Peak_level=(-?[\d.]+|-inf)")      # astats per 100 ms (ebur128's own SPK is the max since the start)
lock = threading.Lock()


def num(x):
    try: return float(x)
    except ValueError: return -120.0


def meter(name, mount):
    while True:
        p = subprocess.Popen(["nice", "-n", "19", "ffmpeg", "-nostats", "-hide_banner", "-loglevel", "info",
                              "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "10",
                              "-i", "http://127.0.0.1:8000/" + mount, "-vn", "-af",
                              "ebur128,asetnsamples=n=4800,astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level,"
                              "ametadata=print:key=lavfi.astats.Overall.Peak_level", "-f", "null", "-"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
        minute, S, M, PK, hot, n = None, [], -120.0, -120.0, 0, 0
        np_ = 0
        for line in p.stderr:
            q = PKX.search(line)
            if q:
                pk = num(q.group(1)); PK = max(PK, pk); np_ += 1
                if pk > -1.0: hot += 1
                continue
            m = RX.search(line)
            if not m: continue
            now = time.strftime("%Y-%m-%d %H:%M")
            if minute and now != minute and n:
                s_ok = [x for x in S if x > -70]
                out = "%s %-8s S=%6.1f M=%6.1f pk=%5.1f hot=%4.1f%%\n" % (minute, name, sum(s_ok) / len(s_ok) if s_ok else -120.0, M, PK, 100.0 * hot / max(1, np_))
                with lock:
                    with open(LOG, "a") as f: f.write(out)
                S, M, PK, hot, n, np_ = [], -120.0, -120.0, 0, 0, 0
            minute = now
            mm, ss = num(m.group(1)), num(m.group(2)); S.append(ss); M = max(M, mm); n += 1
        p.wait(); time.sleep(10)       # the stream went away (a player restart): listen again


if __name__ == "__main__":
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    for k, v in MOUNTS.items(): threading.Thread(target=meter, args=(k, v), daemon=True).start()
    while True: time.sleep(3600)
