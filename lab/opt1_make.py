#!/usr/bin/env python3
"""Option 1 (paired videos) – LAB copy of the real radio.liq (30 Nov).
Reads /etc/hype/radio.liq, writes /root/tvh/opt1/lab.liq: the SAME radio chain, plus a TV player that runs in lockstep with
the radio player (same crossfade, same gains), its own processing, and the live switches – so the TV line can carry a paired
video's own soundtrack while the radio plays the radio version. Lab only: other ports, lab sinks, no streams."""
import re, sys
src = sys.argv[1] if len(sys.argv) > 1 else "/etc/hype/radio.liq"
out = sys.argv[2] if len(sys.argv) > 2 else "/root/tvh/opt1/lab.liq"
t = open(src).read()

def sub(a, b, count=1):
    global t
    if a not in t: raise SystemExit("not found: %r" % a[:70])
    t = t.replace(a, b, count)

# ---- lab plumbing: nothing may touch the live radio ----
sub("settings.server.telnet.port.set(1234)", "settings.server.telnet.port.set(1399)")
sub('"/var/log/hype/liquidsoap.log"', '"/root/tvh/opt1/lab.log"')
t = t.replace('"http://127.0.0.1:8090/', '"http://127.0.0.1:8099/')
sub('input.harbor("studio", port=8005,', 'input.harbor("studio", port=8095,')
sub('input.harbor("ext", port=8006,', 'input.harbor("ext", port=8096,')
sub('interactive.persistent("/var/lib/hype/sound.json")', 'interactive.persistent("/root/tvh/opt1/sound.json")')

# ---- the TV player: a second queue, same cue handling ----
sub('''s = cue_cut(id="cue", cue_in_metadata="liq_cue_in", cue_out_metadata="liq_cue_out", on_cue_in=fun () -> (), on_cue_out=fun () -> (), q)''',
'''s = cue_cut(id="cue", cue_in_metadata="liq_cue_in", cue_out_metadata="liq_cue_out", on_cue_in=fun () -> (), on_cue_out=fun () -> (), q)
# OPTION 1: the TV player – gets the same song as q at the same moment, or for a paired video its own soundtrack, lined up
# to the song's timeline (same length, same cues). It runs in lockstep with q: same crossfade, same gains.
qt = request.queue(id="qt")
st = cue_cut(id="cuet", cue_in_metadata="liq_cue_in", cue_out_metadata="liq_cue_out", on_cue_in=fun () -> (), on_cue_out=fun () -> (), qt)''')
# the mix: one per player (cut_next is read once per change – each player gets its own copy of the switch)
sub("cut_next = ref(false)", "cut_next = ref(false)\ncut_next_t = ref(false)")
i = t.index("def mix(a, b) =")
j = t.index("\nend\n", i) + len("\nend\n")
mix = t[i:j]
mix_t = mix.replace("def mix(a, b) =", "def mix_t(a, b) =").replace("cut_next()", "cut_next_t()").replace("cut_next :=", "cut_next_t :=")
t = t[:j] + mix_t + t[j:]
sub('s = metadata.deduplicate(cross(duration=3., override_duration="liq_cross_duration", mix, s))',
    's = metadata.deduplicate(cross(duration=3., override_duration="liq_cross_duration", mix, s))\nst = cross(duration=3., override_duration="liq_cross_duration", mix_t, st)')
sub('s = amplify(override="liq_amplify", 1., s)', 's = amplify(override="liq_amplify", 1., s)\nst = amplify(override="liq_amplify", 1., st)')
sub('s = amplify(override=null(), {vol_music() * min(duck_lvl(), pd()) * agc_g()}, s)',
    's = amplify(override=null(), {vol_music() * min(duck_lvl(), pd()) * agc_g()}, s)\nst = amplify(override=null(), {vol_music() * min(duck_lvl(), pd()) * agc_g()}, st)')
# the TV mix: the TV player + the same pads and decks, then its own processing, then the same live switches
sub("s = add(normalize=false, [s, pads, d1, d2])", "s = add(normalize=false, [s, pads, d1, d2])\ntvs = add(normalize=false, [st, pads, d1, d2])")
sub("prog = mksafe(process(meter=true, s))", "prog = mksafe(process(meter=true, s))\ntvprog = mksafe(process(tvs))")
sub("s = mksafe(s)\n", """s = mksafe(s)
# the TV line: the same live switches (the studio / an external stream replace the music on TV too)
tvl = switch(track_sensitive=false, transitions=[fun (a, b) -> add(normalize=false, [fade.in(duration=0.6, b), fade.out(duration=0.6, a)]), fun (a, b) -> add(normalize=false, [fade.in(duration=0.6, b), fade.out(duration=0.6, a)])],
           [({live_on()}, studio), ({true}, tvprog)])
tvl = switch(track_sensitive=false, transitions=[fun (a, b) -> add(normalize=false, [fade.in(duration=0.6, b), fade.out(duration=0.6, a)]), fun (a, b) -> add(normalize=false, [fade.in(duration=0.6, b), fade.out(duration=0.6, a)])],
           [({ext_on()}, ext), ({true}, tvl)])
tvl = mksafe(tvl)
""")
# panel commands act on both players; one command pushes a pair
sub('server.register(namespace="radio", "skip", fun (_) -> begin q.skip() "OK" end)',
    'server.register(namespace="radio", "skip", fun (_) -> begin q.skip() qt.skip() "OK" end)')
sub('server.register(namespace="radio", "seek", fun (v) -> string(q.seek(float_of_string(v))))',
    'server.register(namespace="radio", "seek", fun (v) -> begin ignore(qt.seek(float_of_string(v))) string(q.seek(float_of_string(v))) end)')
sub('server.register(namespace="radio", "cut", fun (_) -> begin cut_next := true q.skip() "OK" end)',
    'server.register(namespace="radio", "cut", fun (_) -> begin cut_next := true cut_next_t := true q.skip() qt.skip() "OK" end)')
sub('server.register(namespace="radio", "clear", fun (_) -> begin q.set_queue([]) "OK" end)',
    'server.register(namespace="radio", "clear", fun (_) -> begin q.set_queue([]) qt.set_queue([]) "OK" end)')
t = t.replace('server.register(namespace="radio", "skip"', '''# push a pair: "<radio uri>|<tv uri>" (the TV uri = the same song, or the paired video's soundtrack)
server.register(namespace="pair", "push", fun (v) -> begin
  p = string.split(separator="\\\\|", v)
  r = list.nth(default="", p, 0)
  tv = list.nth(default=r, p, 1)
  q.push(request.create(r))
  qt.push(request.create(tv))
  "OK"
end)
server.register(namespace="radio", "skip"''', 1)

# ---- outputs: lab sinks and dummies (the real ones stay untouched) ----
t = re.sub(r'output\.icecast\(%mp3\([^)]*\), host="127\.0\.0\.1", port=8000,\n  password=conf\.icecast_source, mount="rec\.mp3"[^\n]*\n', 'output.dummy(s)\n', t)
t = re.sub(r'output\.icecast\(%mp3\([^)]*\), host="127\.0\.0\.1", port=8000,\n  password=conf\.icecast_source, mount="radio\.mp3"[^\n]*\n[^\n]*\n', '', t)
sub('output.pulseaudio(device="hype_air", clock_safe=true, mksafe(amplify(override=null(), tv_vol, s)))',
    '# LAB: ONE recording with the radio line on the LEFT and the TV line on the RIGHT – so the time between them is exact\n'
    'labl = stereo.pan(pan=-1., audio_to_stereo(mean(s)))\n'
    'labr = stereo.pan(pan=1., audio_to_stereo(mean(tvl)))\n'
    'output.pulseaudio(device="lab_cur", clock_safe=true, mksafe(add(normalize=false, [labl, labr])))')
t = re.sub(r'output\.pulseaudio\(device="hype_fx"[^\n]*\n', 'output.dummy(fx)\n', t)
t = re.sub(r'output\.url\(url="rtsp://127\.0\.0\.1:8554/return",\n[^\n]*\n', 'output.dummy(ret)\n', t)
t = re.sub(r'output\.url\(url="rtsp://127\.0\.0\.1:8554/return2",\n[^\n]*\n', 'output.dummy(ret2)\n', t)
code = "\n".join(l.split("#")[0] for l in t.splitlines())          # without comments
for bad in ('device="hype_air"', 'device="hype_fx"', "rtsp://", "port=8000", "port.set(1234)", "port=8005", "port=8006", '"/var/lib/hype/sound.json"', "liquidsoap.log", "127.0.0.1:8090"):
    if bad in code: raise SystemExit("still live: " + bad)
open(out, "w").write("# LAB COPY of radio.liq with OPTION 1 – made by opt1_make.py – not on air\n" + t)
print("written", out, len(t.splitlines()), "lines")
