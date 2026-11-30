#!/bin/sh
# the studio's Mixcast mix (WebRTC → MediaMTX "studio") into Liquidsoap (harbor "studio"); waits while the studio is offline
PW=$(python3 -c 'import json;print(json.load(open("/etc/hype/live.json"))["harbor_pw"])')
while true; do
  # only start ffmpeg when the studio is really sending (a light check every second instead of a failing ffmpeg every 2 s)
  # (30 Nov: the paths LIST, not paths/get/studio – asking for a path that isn't there wrote "path not found" in MediaMTX's
  #  log every second all day, burying real problems)
  curl -sf -m 2 http://127.0.0.1:9997/v3/paths/list 2>/dev/null | jq -e '.items[] | select(.name == "studio" and .ready)' >/dev/null 2>&1 || { sleep 1; continue; }
  # which station you go LIVE on (Hype Radio 8005, a theme station its own port – the Broadcast page's station choice)
  PORT=$(cat /run/hype/studio_port 2>/dev/null | tr -cd 0-9); [ -n "$PORT" ] || PORT=8005
  ffmpeg -hide_banner -loglevel error -nostdin -rtsp_transport tcp -fflags nobuffer -flags low_delay -probesize 32768 -analyzeduration 0 \
    -i rtsp://127.0.0.1:8554/studio -vn -ac 2 -ar 48000 -c:a flac -compression_level 2 -f ogg -content_type application/ogg \
    "icecast://source:$PW@127.0.0.1:$PORT/studio" 2>/dev/null
  sleep 2
done
