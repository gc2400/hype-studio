#!/usr/bin/env python3
"""Option 1 (30 Nov, v4: plain float WAV – exact seeking to the cue; WavPack in Matroska started up to ~0.17 s off; v3 – two players in lockstep): per paired song the video's own soundtrack as a STEREO file on the song's
own timeline (same length as the song file, lined up to the sample), for the radio's TV player. The radio player keeps
playing the song file itself. (The 6-channel idea of v1/v2 could not work: Liquidsoap cannot decode normal stereo songs in a
6-channel chain.)"""

import hashlib, json, os, sqlite3, subprocess, sys, time

ROOT = "/srv/hype"; DB = "/srv/hype-data/library.db"; OUT = "/srv/hype-data/pairtv"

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
    key = hashlib.sha1(song.encode()).hexdigest()[:16]; out = os.path.join(OUT, key + ".wav"); meta = os.path.join(OUT, key + ".json")
    want = {"v": 4, "song": song, "clip": clip, "src": src, "scue": scue or 0, "ccue": ccue or 0, "gain": round(gain, 2),
            "smtime": os.path.getmtime(sf), "cmtime": os.path.getmtime(src)}
    try: have = json.load(open(meta))
    except Exception: have = None
    if have == want and os.path.exists(out): return "up to date"
    D = dur(sf)
    b = ("[1:a]aresample=48000,atrim=start=%.3f,asetpts=PTS-STARTPTS" % sh) if sh >= 0 else ("[1:a]aresample=48000,adelay=%d:all=1" % round(-sh * 1000))
    fc = "%s,aformat=channel_layouts=stereo,volume=%.2fdB,apad=whole_dur=%.3f,atrim=end=%.3f[o]" % (b, gain, D, D)
    tmp = out + ".tmp.wav"
    p = subprocess.run(["nice", "-n", "19", "ffmpeg", "-nostdin", "-v", "error", "-y", "-threads", "1", "-i", sf, "-i", src, "-filter_complex", fc,
                        "-map", "[o]", "-map_metadata", "0", "-c:a", "pcm_f32le", tmp], capture_output=True, text=True, timeout=1800)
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
