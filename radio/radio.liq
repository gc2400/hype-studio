# Hype Studio – radio engine (phase 2 · sound settings)
settings.init.allow_root.set(true)
settings.server.telnet.set(true)
settings.server.telnet.bind_addr.set("127.0.0.1")
settings.server.telnet.port.set(1234)
settings.log.file.set(true)
settings.log.file.path.set("/var/log/hype/liquidsoap.log")
settings.log.stdout.set(false)
settings.clock.log_delay.set(1.)        # every time the clock falls behind ("We must catchup …") is logged: a hiccup gets an exact time
settings.server.log.level.set(4)        # (4 = above the log level 3: hidden) no "New client / disconnected" line for every telnet poll (thousands per hour on a busy disk)
settings.frame.audio.samplerate.set(48000)
settings.harbor.bind_addrs.set(["127.0.0.1"])

let json.parse (conf : {icecast_source : string}) = file.contents("/etc/hype/engine.json")
let json.parse (live : {harbor_pw : string}) = file.contents("/etc/hype/live.json")

# --- sound settings: changed live from the panel (Settings → Sound), kept in /var/lib/hype/sound.json ---
snd_drive    = interactive.float("snd_drive", min=0., max=10., description="Loudness (drive into the limiter, dB)", 5.)
snd_bass     = interactive.float("snd_bass", min=0., max=8., description="Bass warmth (dB)", 3.)
snd_bass_f   = interactive.float("snd_bass_f", min=50., max=160., description="Bass frequency (Hz)", 85.)
snd_treble   = interactive.float("snd_treble", min=-4., max=4., description="Treble (dB, minus = warmer)", -0.5)
snd_ratio    = interactive.float("snd_ratio", min=1., max=6., description="Compression ratio", 2.)
snd_thresh   = interactive.float("snd_thresh", min=-30., max=0., description="Compression threshold (dB)", -16.)
snd_attack   = interactive.float("snd_attack", min=1., max=100., description="Compression attack (ms)", 30.)
snd_release  = interactive.float("snd_release", min=50., max=1000., description="Compression release (ms)", 220.)
snd_ceiling  = interactive.float("snd_ceiling", min=-3., max=-0.1, description="Ceiling (dB)", -1.5)
snd_comp     = interactive.float("snd_comp", min=0., max=1., description="Compressor on (1) / off (0) – the limiter always stays on", 1.)
snd_monob    = interactive.float("snd_monob", min=0., max=1., description="Mono bass below 120 Hz on (1) / off (0)", 0.)
snd_mid      = interactive.float("snd_mid", min=-4., max=3., description="Upper mids 3.5 kHz (dB, minus = less harsh)", 0.)
snd_lowmid   = interactive.float("snd_lowmid", min=-4., max=2., description="Low mids 300 Hz (dB, minus = less muddy / boxy)", 0.)
snd_hpf      = interactive.float("snd_hpf", min=20., max=40., description="Rumble cut (Hz): everything below is filtered out", 25.)
# --- master_me (Settings → Sound → master_me): the open-source streaming processor, a second choice next to Classic (snd_punch 0.5) ---
mm_target    = interactive.float("mm_target", min=-20., max=-8., description="master_me target loudness (LUFS)", -12.)
mm_comp      = interactive.float("mm_comp", min=0., max=100., description="master_me compressor strength (%)", 25.)
mm_mb        = interactive.float("mm_mb", min=0., max=100., description="master_me multiband strength (%)", 25.)
mm_lim       = interactive.float("mm_lim", min=0., max=100., description="master_me limiter strength (%)", 70.)
mm_lev       = interactive.float("mm_lev", min=0.0, max=100.0, description="master_me Leveler speed (%)", 20.0)
mm_kc_th     = interactive.float("mm_kc_th", min=-12.0, max=6.0, description="master_me Compressor starts at (dB)", -4.0)
mm_kc_att    = interactive.float("mm_kc_att", min=1.0, max=100.0, description="master_me Compressor attack (ms)", 20.0)
mm_kc_rel    = interactive.float("mm_kc_rel", min=20.0, max=1000.0, description="master_me Compressor release (ms)", 200.0)
mm_lo_str    = interactive.float("mm_lo_str", min=0.0, max=100.0, description="master_me Bass strength (%)", 25.0)
mm_lo_f      = interactive.float("mm_lo_f", min=30.0, max=250.0, description="master_me Bass up to (Hz)", 60.0)
mm_lo_th     = interactive.float("mm_lo_th", min=-12.0, max=12.0, description="master_me Bass starts at (dB)", -3.0)
mm_lo_att    = interactive.float("mm_lo_att", min=1.0, max=100.0, description="master_me Bass attack (ms)", 15.0)
mm_lo_rel    = interactive.float("mm_lo_rel", min=20.0, max=1000.0, description="master_me Bass release (ms)", 150.0)
mm_hi_str    = interactive.float("mm_hi_str", min=0.0, max=100.0, description="master_me Treble strength (%)", 25.0)
mm_hi_f      = interactive.float("mm_hi_f", min=5000.0, max=12000.0, description="master_me Treble from (Hz)", 8000.0)
mm_hi_th     = interactive.float("mm_hi_th", min=-12.0, max=12.0, description="master_me Treble starts at (dB)", -12.0)
mm_hi_att    = interactive.float("mm_hi_att", min=1.0, max=100.0, description="master_me Treble attack (ms)", 8.0)
mm_hi_rel    = interactive.float("mm_hi_rel", min=10.0, max=1000.0, description="master_me Treble release (ms)", 30.0)
mm_lim_att   = interactive.float("mm_lim_att", min=0.5, max=20.0, description="master_me Limiter attack (ms)", 3.0)
mm_lim_rel   = interactive.float("mm_lim_rel", min=10.0, max=400.0, description="master_me Limiter release (ms)", 40.0)
# --- faders (panel): music, pads + sweepers, the studio while LIVE (1.0 = 0 dB) ---
vol_music  = interactive.float("vol_music", min=0., max=1.6, description="Music fader", 1.)
vol_pads   = interactive.float("vol_pads", min=0., max=1.6, description="Pads fader", 1.)
vol_studio = interactive.float("vol_studio", min=0., max=1.6, description="Studio fader", 1.)

# --- music: the engine pushes one song ahead into this queue ---
q = request.queue(id="q")
s = cue_cut(id="cue", cue_in_metadata="liq_cue_in", cue_out_metadata="liq_cue_out", on_cue_in=fun () -> (), on_cue_out=fun () -> (), q)
mix_out = interactive.float("mix_out", min=0.1, max=6., description="Mixing: fade-out of the old song (s)", 1.5)
mix_in = interactive.float("mix_in", min=0., max=3., description="Mixing: fade-in of the new song (s, 0 = full volume at once)", 0.)
cut_next = ref(false)   # "play now" in the panel/DJ decks: the next change is a quick cut instead of a mix
def db_of(m) =
  float_of_string(default=0., string.replace(pattern="[^0-9.-]", fun (_) -> "", m["liq_amplify"]))
end
def mix(a, b) =
  # a = the end of the old song (from its MIX point), b = the start of the new song.
  # The new song starts at its own full volume at once; the old one fades out under it over the whole overlap.
  # Two Liquidsoap 2.2 quirks handled here: the old tail arrives with the NEW song gain (liq_amplify) -> corrected,
  # and fade.out does nothing on the buffered tail -> our own ramp on the tail clock.
  sa = a.source
  comp = lin_of_dB(db_of(a.metadata) - db_of(b.metadata))
  d = if cut_next() then 0.25 else max(0.1, float_of_string(default=1.5, a.metadata["liq_cross_duration"])) end
  fin = if cut_next() then 0.05 else max(0.02, mix_in()) end
  # how long the old item fades: songs = the whole overlap; jingles = Settings (0 = plays out at full volume to its END)
  f = if cut_next() then 0.25 else float_of_string(default=d, a.metadata["hype_fade"]) end
  cut_next0 = cut_next()
  cut_next := false
  cv = a.metadata["hype_curve"] == "1"
  t0 = ref(-1.)
  # voice tracking: a link that starts over the END of this song (hype_tail): the song goes low under the voice in 0.6 s,
  # stays there and fades out over the last 1.5 s of the overlap
  td = float_of_string(default=1., a.metadata["hype_tail"])
  def g() =
    t = time()
    if t0() < 0. then t0 := t end
    e = t - t0()
    if td < 1. then
      lv = if e < 0.6 then 1. - (1. - td) * e / 0.6 else td end
      fo = if e > d - 1.5 then max(0., (d - e) / 1.5) else 1. end
      comp * lv * fo
    elsif f <= 0. then comp
    elsif cv and f > 1. then
      # songs (26 Nov): the old song drops to half (-6 dB) in the first 0.5 s, then fades out slowly over the rest -
      # the new song (at full at once) takes over clearly, no louder bump when the old one still has energy at MIX
      if e < 0.5 then comp * (1. - 0.5 * e / 0.5) else comp * 0.5 * max(0., 1. - (e - 0.5) / (f - 0.5)) end
    else comp * max(0., 1. - e / f) end
  end
  # a voice link that talks over the next song's intro (voice tracking, hype_duck): the song stays low under the voice and
  # comes up to full in the last 1.2 s of the overlap (the voice ends at the end of the overlap)
  dk = float_of_string(default=1., a.metadata["hype_duck"])
  t1 = ref(-1.)
  def gb() =
    t = time()
    if t1() < 0. then t1 := t end
    k = (t - t1()) - (d - 1.2)
    if dk >= 1. or k >= 1.2 then 1. elsif k <= 0. then dk else dk + (1. - dk) * k / 1.2 end
  end
  # 5 Dec: own fade-in for the new song. Liquidsoap's fade.in holds the volume at 0 until its first frame has passed,
  # which cut 60-90 ms off the start of ~1 in 4 songs. mix_in 0 (Settings) = full volume at once, no fade.
  tf = ref(-1.)
  def gi() =
    t = time()
    if tf() < 0. then tf := t end
    if mix_in() <= 0. or cut_next0 then 1. else min(1., (t - tf() + 0.04) / fin) end
  end
  add(normalize=false, [amplify(override=null(), fun () -> gb() * gi(), b.source), amplify(override=null(), g, sa)])
end
s = metadata.deduplicate(cross(duration=3., override_duration="liq_cross_duration", mix, s))   # cross() so OUR mix is used
agc_g = interactive.float("agc_g", min=0.3, max=3., description="AGC gain on the music (set by the engine 5x/s)", 1.)
snd_agc = interactive.float("snd_agc", min=0., max=1., description="AGC strength: 0 off, 0.4 light, 0.7 normal, 1 strong", 0.7)
duck_lvl = interactive.float("duck_lvl", min=0., max=1., description="music level under ducked pads / sweepers (the engine glides it)", 1.)
s = amplify(override="liq_amplify", 1., s)   # song gain AFTER the mix: the new song gain starts at the mix, so the old tail gets compensated in mix()
# ID / voice over the intro (26 Nov): the song starts already dipped from its first sound (hype_iduck = level), so its first
# second is never loud before the ID; after hype_ihold s it comes back up in 0.4 s - by then the engine's duck (duck_lvl,
# glided down when the ID starts) has taken over: min() of the two, so they never dip twice
pd_lvl = ref(1.)
pd_t0 = ref(0.)
pd_hold = ref(0.)
def pd_meta(m) =
  if m["hype_iduck"] != "" then
    pd_lvl := float_of_string(default=1., m["hype_iduck"]); pd_hold := float_of_string(default=1.5, m["hype_ihold"]); pd_t0 := time()
  elsif m["hype_path"] != "" then pd_lvl := 1.
  end
end
s = source.on_metadata(s, pd_meta)
def pd() =
  if pd_lvl() >= 1. then 1.
  else
    e = time() - pd_t0()
    if e < pd_hold() then pd_lvl()
    elsif e < pd_hold() + 0.4 then pd_lvl() + (1. - pd_lvl()) * (e - pd_hold()) / 0.4
    else
      pd_lvl := 1.
      1.
    end
  end
end
s = amplify(override=null(), {vol_music() * min(duck_lvl(), pd()) * agc_g()}, s)   # override=null: do NOT apply the song gain (liq_amplify) a second time

def notify(m) =
  if m["hype_path"] != "" then
    data = json.stringify({hype_path = m["hype_path"], hype_id = m["hype_id"], artist = m["artist"], title = m["title"]})
    thread.run(fun () -> ignore(http.post(data=data, headers=[("Content-Type","application/json")], "http://127.0.0.1:8090/track")))
  end
end
s = source.on_metadata(s, notify)

# --- over: sweepers over a song intro / ducked pads – the music dips while they play ---
duck = ref(0.35)
overq = request.queue(id="over")
over = amplify(vol_pads, drop_metadata(amplify(override="liq_amplify", 1., overq)))
s = smooth_add(duration=0.4, p={duck()}, normal=s, special=over)   # (no longer used for ducking: the engine plays ducked pads/sweepers on the pads queue and dips duck_lvl)

# --- pads: jingles / FX played over the music without ducking ---
padq = request.queue(id="pads")
pads = amplify(vol_pads, drop_metadata(amplify(override="liq_amplify", 1., padq)))
# per-channel levels for the panel's mixer (peak over the last 100 ms, after each fader)
pads_pk = peak(duration=0.1, pads)
pads = pads_pk
mus_pk = peak(duration=0.1, s)
s = mus_pk
music = s

# --- the two DJ decks for LIVE (Broadcast page → "Split"): two players of their own, each plays one song to its END, no
#     automatic mixing (you mix on the Mixcast). The engine starts / fades / stops them. Not LIVE they are never used.
#     Split: deck 1 (AUX 1) on the return stream (Mixcast USB), deck 2 (AUX 2) on "return2" (laptop jack → Mixcast aux line);
#     pads + media follow the deck chosen there. Single studio mix: everything on "return", as before.
split_on = interactive.bool("split_on", false)
pads_to2 = interactive.bool("pads_to2", false)
deck_v1 = interactive.float("deck_v1", min=0., max=1., description="deck 1 level (the engine fades it)", 1.)
deck_v2 = interactive.float("deck_v2", min=0., max=1., description="deck 2 level (the engine fades it)", 1.)
def deck_notify(n, m) =
  if m["hype_path"] != "" then
    data = json.stringify({hype_path = m["hype_path"], hype_id = m["hype_id"], deck = n})
    thread.run(fun () -> ignore(http.post(data=data, headers=[("Content-Type","application/json")], "http://127.0.0.1:8090/deck_track")))
  end
end
d1q = request.queue(id="d1")
d1 = cue_cut(id="dcue1", cue_in_metadata="liq_cue_in", cue_out_metadata="liq_cue_out", on_cue_in=fun () -> (), on_cue_out=fun () -> (), d1q)
d1 = source.on_metadata(d1, fun (m) -> deck_notify("1", m))
d1 = amplify(override=null(), deck_v1, amplify(override="liq_amplify", 1., d1))
d1_pk = peak(duration=0.1, d1)
d1 = d1_pk
d2q = request.queue(id="d2")
d2 = cue_cut(id="dcue2", cue_in_metadata="liq_cue_in", cue_out_metadata="liq_cue_out", on_cue_in=fun () -> (), on_cue_out=fun () -> (), d2q)
d2 = source.on_metadata(d2, fun (m) -> deck_notify("2", m))
d2 = amplify(override=null(), deck_v2, amplify(override="liq_amplify", 1., d2))
d2_pk = peak(duration=0.1, d2)
d2 = d2_pk
def deck_stop(v) =
  if v == "2" then
    d2q.set_queue([])
    d2q.skip()
  else
    d1q.set_queue([])
    d1q.skip()
  end
  "OK"
end
server.register(namespace="deck", "stop", deck_stop)
on1 = fun () -> if split_on() and pads_to2() then 0. else 1. end
on2 = fun () -> if split_on() then 1. else 0. end
# on air (automation): the decks are in it too – while LIVE they only reach the air through your Mixcast, but when the
# studio signal drops, the listeners still hear the deck that plays
s = add(normalize=false, [s, pads, d1, d2])
# the automation UNPROCESSED for the studio's Mixcast (levelled per song + AGC, only a peak safety): during LIVE the Mixcast
# mix comes back and is processed once on the way to air - so the music is never compressed twice
ret = mksafe(ladspa.fastlookaheadlimiter(input_gain=0., limit=-1., release_time=0.08,
        add(normalize=false, [music, amplify(override=null(), on1, pads), d1, amplify(override=null(), {1. - on2()}, d2)])))
ret2 = mksafe(ladspa.fastlookaheadlimiter(input_gain=0., limit=-1., release_time=0.08,
        add(normalize=false, [amplify(override=null(), on2, d2), amplify(override=null(), {1. - on1()}, pads)])))

# --- broadcast processing: warm bass, light compression, loud but clean limiter ---
# Sound presets on ONE chain (switching chains is not possible here): snd_punch 0 = classic (the sliders), 1 = "Hype Punch":
# no rumble, punch at 100 Hz instead of deep sub, vocal presence + air, 3-band compression (the bass can't push the vocals down);
# the Loudness (drive) and Ceiling sliders work in both.
snd_punch = interactive.float("snd_punch", min=0., max=1., description="Sound chain: 0 = classic, 0.5 = classic multiband, 1 = Hype Punch", 0.)
# meters for Settings → Sound: how many dB the compressor and the limiter take off (on the automation chain)
dyn_pre = ref(fun () -> 0.)
dyn_mid = ref(fun () -> 0.)
dyn_post = ref(fun () -> 0.)
dyn_cg = ref(fun () -> 0.)
dyn_lg = ref(fun () -> 0.)
dyn_mm = ref(fun () -> (0., 0.))   # master_me: (compressor, limiter) dB, estimated from before / after the plugin
# 3-band compressor = Liquidsoap's compress.multiband, but its dry/wet mix no longer re-applies the song gain:
# the built-in one uses amplify() WITH the liq_amplify override, so every song's loudness correction was applied twice
def hype_multiband(~limit=true, ~wet=getter(1.), s, l)
  def band(low, band)
    high = if getter.is_constant(band.frequency) and getter.get(band.frequency) >= float_of_int(audio.samplerate()) / 2. then infinity else band.frequency end
    s = filter.iir.eq.low_high(low=low, high=high, s)
    s = compress(attack=band.attack, release=band.release, threshold=band.threshold, ratio=band.ratio, gain=band.gain, s)
    if limit then limiter(s) else s end
  end
  ls = list.mapi(fun (i, b) -> band(if i == 0 then 0. else list.nth(l,i-1).frequency end, b), l)
  c = add(normalize=false, ls)
  s = add(normalize=false, [amplify(override=null(), {1.-getter.get(wet)}, s), amplify(override=null(), wet, c)])
  if false then () else list.hd(l) end
  limiter(s)
end
def db_m(v) = if v < 0.00003 then -90. else dB_of_lin(v) end end
def process(~meter=false, ~light=false, x) =
  p = fun () -> snd_punch() > 0.75     # 1 = Hype Punch
  x = filter.iir.eq.high(frequency=snd_hpf, q=0.7, x)     # rumble cut (slider, 20–40 Hz)
  # mono bass: below 120 Hz left and right become the same (Linkwitz-Riley crossover) – off = the original signal, untouched
  # (only on the music + studio chains – the pads chain for the TV does not need it: saves CPU)
  x = if true then x else
    lo = filter.iir.eq.low(frequency=120., q=0.7071, filter.iir.eq.low(frequency=120., q=0.7071, mean(x)))   # the low end in mono (filtered as 1 channel = cheaper)
    hi = filter.iir.eq.high(frequency=120., q=0.7071, filter.iir.eq.high(frequency=120., q=0.7071, x))
    mbx = add(normalize=false, [audio_to_stereo(lo), hi])
    add(normalize=false, [amplify(override=null(), {if snd_monob() > 0.5 then 0. else 1. end}, x), amplify(override=null(), {if snd_monob() > 0.5 then 1. else 0. end}, mbx)])
  end
  x = filter.iir.eq.peak(frequency={if p() then 100. else snd_bass_f() end}, gain={if p() then 2. else snd_bass() end}, q=0.75, x)
  x = filter.iir.eq.peak(frequency=300., gain={if p() then 0. else snd_lowmid() end}, q=0.9, x)
  x = filter.iir.eq.peak(frequency=3500., gain={if p() then 1.5 else snd_mid() end}, q=0.9, x)
  x = filter.iir.eq.peak(frequency=9500., gain={if p() then 1. else snd_treble() end}, q=0.7, x)
  xeq = x      # after the EQ: Classic (below) or master_me
  con = fun () -> snd_comp() > 0.5     # compressor switch (Settings → Sound)
  mb = fun () -> false      # the old 3-band multiband is off for good (it had holes at 120 Hz and 4 kHz); 0.5 now = master_me
  r1 = rms(duration=0.3, x)
  x = r1
  cb = compress(attack=snd_attack, release=snd_release, threshold=snd_thresh, ratio={if mb() or not con() then 1. else snd_ratio() end}, knee=6., x)
  x = cb
  # (15 Dec: the old 3-band multiband is no longer built – it was off (wet 0) but still computed for every chain: 3 filters +
  #  3 compressors on every sample, for nothing. Sound unchanged.)
  # compressor off: about the same loudness as on (measured in the lab), so you compare the sound, not the volume
  x = amplify(override=null(), {if con() then 1. else if mb() then lin_of_dB(3.4) else lin_of_dB(-3.8) end end}, x)
  r2 = rms(duration=0.3, x)
  x = r2
  lm = limit(threshold={if p() then snd_ceiling() - 1. else snd_ceiling() end}, pre_gain=snd_drive, attack={if p() then 1. else 3. end}, release=120., x)
  x = lm   # punch is brighter: 1 dB more room so the MP3 never clips
  cs = compress(ratio=50., attack=0.5, release=60., knee=0., lookahead=4., threshold={snd_ceiling() - 0.3}, x)
  x = cs   # brick-wall safety stage (looks 4 ms ahead): no peak gets over the ceiling
  x = ladspa.fastlookaheadlimiter(input_gain=0., limit={snd_ceiling() - 0.2}, release_time=0.08, x)   # true look-ahead brickwall (swh-plugins): no peak ever goes over the ceiling
  r3 = rms(duration=0.3, x)
  if meter then
    dyn_pre := r1.rms
    dyn_mid := r2.rms
    dyn_post := r3.rms
    dyn_cg := cb.gain
    dyn_lg := fun () -> lm.gain() + cs.gain()
  end
  if light then r3 else      # the TV pads chain always uses Classic (saves CPU)
    # master_me gets r1 (after the EQ, measured): so the AGC's measurement also runs in master_me mode
    # (before: r1 sat only in the Classic branch, which is not computed then -> the AGC saw a frozen level and boosted)
    mi3 = rms(duration=3., r1)
    mi = peak(duration=0.3, mi3)
    # leveler max 5 dB (was 10): it has no look-ahead, so on a quiet intro it rose up to 10 dB and the beat drop came in
    # too loud, then sank again over seconds (14 Nov). Studio's own AGC + intro lift do the evening-out.
    mmx = ladspa.master_me(target={int_of_float(mm_target())}, leveler_speed={int_of_float(mm_lev())},
            kneecomp_strength={int_of_float(mm_comp())}, kneecomp_tar_thresh=mm_kc_th, kneecomp_attack=mm_kc_att, kneecomp_release=mm_kc_rel,
            low_strength={int_of_float(mm_lo_str())}, low_crossover=mm_lo_f, low_tar_thresh=mm_lo_th, low_attack=mm_lo_att, low_release=mm_lo_rel,
            high_strength={int_of_float(mm_hi_str())}, high_crossover=mm_hi_f, high_tar_thresh=mm_hi_th, high_attack=mm_hi_att, high_release=mm_hi_rel,
            limiter_strength={int_of_float(mm_lim())}, limiter_attack=mm_lim_att, limiter_release=mm_lim_rel,
            brickwall_ceiling={snd_ceiling() - 0.2}, eq_highpass_freq=snd_hpf,
            gate_bypass=true, dc_blocker=true, leveler_max=5., leveler_max__=5., leveler_brake_threshold=-20.,
            kneecomp_knee=6., kneecomp_link=60, low_knee=12., low_link=70, high_knee=12., high_link=30,
            makeup=1., limiter_tar_thresh=3., limiter_knee=3., brickwall_release=75., mi)
    mmx = ladspa.fastlookaheadlimiter(input_gain=0., limit={snd_ceiling() - 0.2}, release_time=0.08, mmx)   # the same last safety as Classic
    mo1 = rms(duration=0.3, mmx)
    mo3 = rms(duration=3., mo1)
    mmx = peak(duration=0.3, mo3)
    if meter then
      # meters (the plugin's own meters are not reachable from Liquidsoap), from before / after master_me:
      # compressor = how much the loud moments (0.3 s) are squeezed against the 3 s average
      # limiter    = how much the peaks are squeezed against the 0.3 s level
      dyn_mm := fun () -> begin
        ir = db_m(r1.rms()); il = db_m(mi3.rms()); ip = db_m(mi.peak())
        orr = db_m(mo1.rms()); ol = db_m(mo3.rms()); op = db_m(mmx.peak())
        (max(0., (ir - il) - (orr - ol)), max(0., (ip - ir) - (op - orr)))
      end
    end
    switch(track_sensitive=false, [({snd_punch() > 0.25}, mmx), ({true}, r3)])   # only the one in use is computed
  end
end
prog = mksafe(process(meter=true, s))

# --- LIVE from the studio: the Mixcast mix comes in here (browser → MediaMTX → ffmpeg → harbor) ---
live_on = interactive.bool("live_on", false)
studio = input.harbor("studio", port=8005, password=live.harbor_pw, buffer=1.5, max=6.)
studio = amplify(vol_studio, studio)
stu_pk = peak(duration=0.1, studio)
studio = stu_pk
studio = process(studio)   # the same sound + loudness as the music (was ~5 dB quieter)
# on air: the studio while LIVE is on and the studio is connected, else the automation (fades 0.6 s)
s = switch(track_sensitive=false, transitions=[fun (a, b) -> add(normalize=false, [fade.in(duration=0.6, b), fade.out(duration=0.6, a)]), fun (a, b) -> add(normalize=false, [fade.in(duration=0.6, b), fade.out(duration=0.6, a)])],
           [({live_on()}, studio), ({true}, prog)])
# --- a live stream from the 🔴 LIVE pads with its own sound ("Music off"): ffmpeg feeds it in here; it replaces the
#     automation, which waits meanwhile (not pulled). No stream sound (ended / dropped) -> the music again by itself (fades 0.6 s)
ext_on = interactive.bool("ext_on", false)
ext = input.harbor("ext", port=8006, password=live.harbor_pw, buffer=2., max=8.)
ext = process(ext)
s = switch(track_sensitive=false, transitions=[fun (a, b) -> add(normalize=false, [fade.in(duration=0.6, b), fade.out(duration=0.6, a)]), fun (a, b) -> add(normalize=false, [fade.in(duration=0.6, b), fade.out(duration=0.6, a)])],
           [({ext_on()}, ext), ({true}, s)])
s = mksafe(s)
# level meter for the panel (what goes on air): peak per channel over the last 80 ms, read with "radio.level"
lu = lufs(window=3., s)
s = peak.stereo(id="meter", duration=0.08, lu)
def db_(v) = if v < 0.00003 then -90. else dB_of_lin(v) end end
def meter_level(_) =
  let (l, r) = s.peak()
  fa = dyn_pre()
  a = db_(fa())
  fb = dyn_mid()
  b = db_(fb())
  fc = dyn_post()
  c = db_(fc())
  quiet = a < -45.
  fcg = dyn_cg()
  flg = dyn_lg()
  # classic: the compressor's own gain reduction; multiband: estimated from the level before / after (+ its make-up gain)
  fmm = dyn_mm()
  let (mc, ml) = fmm()
  mmode = snd_punch() > 0.25
  comp = if quiet then 0. elsif mmode then mc elsif snd_comp() < 0.5 then 0. else max(0., 0. - fcg()) end
  lim = if quiet then 0. elsif mmode then ml else max(0., 0. - flg()) end
  mus = max(mus_pk.peak(), max(d1_pk.peak(), d2_pk.peak()))
  "#{l} #{r} #{comp} #{lim} #{lu.lufs()} #{a} #{mus} #{pads_pk.peak()} #{stu_pk.peak()}"
end
server.register(namespace="radio", "level", meter_level)
# what is really on air (for the Broadcast page): your studio mix or the automation
server.register(namespace="live", "source", fun (_) -> if live_on() and source.is_ready(studio) then "studio" else "automation" end)

# --- TV: pads + intro sweepers on their own (used when the TV plays a clip's own sound) ---
fx = mksafe(process(light=true, add(normalize=false, [over, pads])))

interactive.persistent("/var/lib/hype/sound.json")

# --- panel commands (telnet) ---
server.register(namespace="radio", "skip", fun (_) -> begin q.skip() "OK" end)
# jump in the song on air (the panel's waveform, unlocked): v = seconds forward (negative = back); answers how far it really went
server.register(namespace="radio", "seek", fun (v) -> string(q.seek(float_of_string(v))))
server.register(namespace="radio", "cut", fun (_) -> begin cut_next := true q.skip() "OK" end)
server.register(namespace="radio", "clear", fun (_) -> begin q.set_queue([]) "OK" end)
server.register(namespace="pads", "stop", fun (_) -> begin padq.set_queue([]) padq.skip() overq.set_queue([]) overq.skip() "OK" end)
server.register(namespace="over", "duck", fun (v) -> begin duck := float_of_string(v) "OK" end)

# 15 Dec: lossless (FLAC in Ogg, 48 kHz) instead of MP3 256k: the web stream (radio HLS, AAC), recordings (MP3) and the stations'
# "join Hype Radio's live show" are made from the clean sound in ONE lossy step. Same number of Icecast mounts.
output.icecast(%ogg(%flac(samplerate=48000, channels=2, compression=2, bits_per_sample=16)), host="127.0.0.1", port=8000,
  password=conf.icecast_source, mount="rec.ogg", name="Hype Radio TV - internal", description="internal: lossless for the web stream, recordings and stations", public=false, s)
# the public radio stream (https://stream.hyperadio.nl/radio.mp3 via nginx): MP3 128 kbps, with song titles
output.icecast(%mp3(bitrate=128, samplerate=44100, stereo=true), host="127.0.0.1", port=8000,
  password=conf.icecast_source, mount="radio.mp3", name="Hype Radio TV", description="Hype your life!", genre="Afro · Latin · Caribbean · Dutch · Hip-hop",
  url="https://www.hyperadio.nl", public=false, s)
# the TV sound: Hype Radio at "tv_vol" (1; 0 while a theme station has the TV – a TV block, the engine crossfades it).
# Defined after interactive.persistent on purpose: never saved, so after a restart Hype Radio is always on the TV.
tv_vol = interactive.float("tv_vol", min=0., max=1., description="Hype Radio on the TV (0 during a TV block of a theme station)", 1.)
# TV sound: a 0.2 s cushion (buffer) between the radio and Pulse – at every new song the radio is a fraction late while it opens
# the file; the stream (Icecast) has its own buffer, but the line to OBS ran dry: ~0.1 s of silence on TV at each song change
# (measured 26 Nov before OBS, on hype_air.monitor). The engine starts the music videos 0.2 s later to match (TV_AUDIO_BUF).
# TV sound on its OWN clock behind the 0.2 s buffer (27 Nov): opening a video file stalls the radio engine 60-100 ms; on the
# engine's clock (clock_safe=false) that stall went straight to the TV sound as a hole. Now the sound bus reads the buffer at
# its own steady pace and the buffer absorbs the stall (the streams never had the hole: their own buffers).
# 29 Nov: the adaptive cushion was tried (21:36) and taken back – crackles on TV (Gianno). Was: 28 Nov: an ADAPTIVE cushion – on its own clock the line to OBS ran a hair faster than the radio, so the plain 0.2 s buffer ran
# dry every ~30 min (an 85-100 ms hole, regular as a clock in the gap watch). buffer.adaptative speeds up / slows down by a few
# hundredths of a percent (inaudible) so it never runs dry or full.
# 1 Dec – ONE CLOCK (tested on Latina 30 Nov: 0 holes in 3 h vs a hole every 20-30 min here): the radio runs on this output's
# clock, no cushion, so the TV line can't drift or run dry. The sound system itself holds 0.3 s (PULSE_LATENCY_MSEC=300 in
# hype-radio.service) to ride out the short stalls when a file opens. The engine starts the music videos 0.3 s later (TV_AUDIO_BUF).
# Back to the cushion: the line below with mksafe(buffer(buffer=0.2, max=2., ...)) and TV_AUDIO_BUF 0.20.
# 1 Dec 14:40 – METHOD B (clock lab 2: 0 holes and 0.0 ms drift vs 12 holes / 1.6 s drift): the one clock above only got a
# ~0.07 s Pulse buffer (PULSE_LATENCY_MSEC is not used by output.pulseaudio), too short for the file-open stalls. Now the TV
# sound goes through a pipe into pacat with a real 0.4 s buffer; the radio's clock does not sync on its own (sync="none"):
# the pipe blocking when pacat's buffer is full is what paces the whole radio. One clock, a real buffer, nothing to drift.
# The engine starts the music videos later to match (av_lag). Back: the output.pulseaudio line above (one clock).
tv_out = mksafe(amplify(override=null(), tv_vol, s))
clock.assign_new(id="tvline", sync="none", [tv_out])
output.external(id="hype_air", reopen_on_error=fun (_) -> null(1.), %wav(header=false, stereo=true, samplerate=48000, samplesize=16),
  "pacat --raw --format=s16le --rate=48000 --channels=2 --latency-msec=400 --client-name=hype_radio_tv -d hype_air", tv_out)
# FX line back on the engine's clock (28 Nov): on its own clock it broke up on TV during an ID over the intro of a paired-video
# song (the only time TV hears this line); the main TV line (hype_air) stays on its own clock
output.pulseaudio(device="hype_fx", clock_safe=false, mksafe(buffer(buffer=0.2, max=2., amplify(override=null(), tv_vol, fx))))   # (with tv_vol: during a station TV block its own FX line is heard, not Hype Radio's)
#   # (the same cushion: pads / IDs stay in step with the music)
# music + jingles for the studio (Mixcast USB fader) – always the automation (unprocessed), also while LIVE.
# Straight from Liquidsoap to MediaMTX "return" (Opus 256k): sample-exact timing. (Before: a Pulse capture, whose clock jitter
# made the studio's player speed up / slow down and hiccup.)
output.url(url="rtsp://127.0.0.1:8554/return",
  %ffmpeg(format="rtsp", rtsp_transport="tcp", %audio(codec="libopus", b="256k", samplerate=48000, channels=2, application="audio", frame_duration=20)), ret)
# deck 2 for the laptop's second output (Split, LIVE) – silent otherwise
output.url(url="rtsp://127.0.0.1:8554/return2",
  %ffmpeg(format="rtsp", rtsp_transport="tcp", %audio(codec="libopus", b="256k", samplerate=48000, channels=2, application="audio", frame_duration=20)), ret2)
