#!/usr/bin/env python3
"""Option 1 (30 Nov), step 1: one 6-channel file per paired song – the radio version on FL/FR, the video's own soundtrack
on BL/BR (FC/LFE silent), aligned to the sample. The radio engine plays this ONE file: one crossfade mixes both, then the
radio line gets FL/FR and the TV line BL/BR, so OBS shows the video without its own sound (no OBS audio buffering, the ID
over the intro and the crossfade the same on radio and TV). Tested in the lab, rounds 4 + 5: within ±7 ms, 26 crossfades.

Song time t  <->  clip time t + (clip start cue - song start cue)  (the same rule the TV uses for paired songs today).
The soundtrack gets the loudness the TV gives it today, relative to the song (the radio's own gain applies to the whole file).
Stored as 32-bit float (WavPack, lossless): the soundtrack can be up to ~20 dB louder than the song file before the radio's
own gain brings it down – in 16-bit FLAC that clipped (30 Nov, Daddy Yankee +19 dB).
Files: /srv/hype-data/mt6/<sha1 of the song path>.mka + .json (what it was made from: remade when a cue or file changes).
Only measures / writes its own files – nothing on air changes. Run at low priority: nice 19, one thread."""
import hashlib, json, os, sqlite3, subprocess, sys, time

ROOT = "/srv/hype"; DB = "/srv/hype-data/library.db"; OUT = "/srv/hype-data/mt6"

def setting(c, key, default):
    try:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else default
    except Exception: return default

def dur(f):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f], capture_output=True, text=True, timeout=60).stdout)

def build(c, song, scue, slufs, clip, only=None):
    r = c.execute("SELECT cue_start, lufs, tv_path, COALESCE(tv_v, 1), mtime FROM items WHERE path=?", (clip,)).fetchone()
    if not r: return "no clip row"
    ccue, clufs, tvp, tvv, _ = r
    src = tvp if (tvp and tvv >= 3 and os.path.exists(tvp)) else os.path.join(ROOT, clip)     # the same file the TV plays today
    sf = os.path.join(ROOT, song)
    if not os.path.exists(sf) or not os.path.exists(src): return "file missing"
    off = float(setting(c, "tv_clip_offset", 3.0))
    gain = ((slufs or -14.0) - (clufs if clufs is not None else -14.0)) + off               # = what the TV adds today, minus the song's own gain
    sh = (ccue or 0) - (scue or 0)
    key = hashlib.sha1(song.encode()).hexdigest()[:16]; out = os.path.join(OUT, key + ".mka"); meta = os.path.join(OUT, key + ".json")
    want = {"v": 2, "song": song, "clip": clip, "src": src, "scue": scue or 0, "ccue": ccue or 0, "gain": round(gain, 2),
            "smtime": os.path.getmtime(sf), "cmtime": os.path.getmtime(src)}
    try: have = json.load(open(meta))
    except Exception: have = None
    if have == want and os.path.exists(out): return "up to date"
    D = dur(sf)
    b = ("[1:a]aresample=48000,atrim=start=%.3f,asetpts=PTS-STARTPTS" % sh) if sh >= 0 else ("[1:a]aresample=48000,adelay=%d:all=1" % round(-sh * 1000))
    fc = ("[0:a]aresample=48000,aformat=channel_layouts=stereo[a];%s,aformat=channel_layouts=stereo,volume=%.2fdB,apad=whole_dur=%.3f,atrim=end=%.3f[b];"
          "[a][b]amerge=inputs=2,pan=5.1|c0=c0|c1=c1|c2=0*c0|c3=0*c0|c4=c2|c5=c3[o]") % (b, gain, D, D)
    tmp = out + ".tmp.mka"
    p = subprocess.run(["nice", "-n", "19", "ffmpeg", "-nostdin", "-v", "error", "-y", "-threads", "1", "-i", sf, "-i", src, "-filter_complex", fc,
                        "-map", "[o]", "-map_metadata", "0", "-c:a", "wavpack", "-sample_fmt", "fltp", tmp], capture_output=True, text=True, timeout=1800)
    if p.returncode != 0: return "ffmpeg: " + (p.stderr.strip().splitlines() or ["?"])[-1][:200]
    os.replace(tmp, out); json.dump(want, open(meta, "w"))
    return "made (%.1f MB, soundtrack %+.1f dB, shift %+.2f s)" % (os.path.getsize(out) / 1e6, gain, sh)

def main():
    os.makedirs(OUT, exist_ok=True)
    c = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    rows = c.execute("""SELECT m.path, COALESCE(m.cue_start, 0), m.lufs, m.clip_path FROM items m JOIN items cl ON cl.path = m.clip_path
                        WHERE m.mode='pair' AND m.problem IS NULL AND cl.problem IS NULL ORDER BY m.added_at DESC""").fetchall()
    n = 0
    for song, scue, slufs, clip in rows:
        try: res = build(c, song, scue, slufs, clip)
        except Exception as e: res = "error %s" % e
        if res != "up to date": n += 1; print(time.strftime("%H:%M:%S"), os.path.basename(song)[:60], "-", res, flush=True)
    print("paired songs:", len(rows), "· changed:", n, flush=True)

if __name__ == "__main__":
    main()
