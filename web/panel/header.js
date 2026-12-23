/* Hype Studio – one header for every page. Computer: logo · AUTO/MANUAL · modes · radio/tv · clock ……… pages (right).
   Phone: logo · radio/tv · clock · ☰ (pages) / second row: the buttons. Keys: Alt+1 … Alt+8 */
(function () {
  const CHENG = (() => { try { const c = localStorage.getItem('hypeCh') || 'main'; return c !== 'main' && (localStorage.getItem('hypeChEng') || '').split(',').includes(c); } catch (e) { return false; } })();   // a theme station on Hype Radio's engine
  const P = [[(() => { try { return (localStorage.getItem('hypeCh') || 'main') !== 'main' && !CHENG; } catch (e) { return false; } })() ? '/panel/channel.html' : '/panel/', 'Panel', 'onair'], ['/panel/library.html', 'Library', 'library'], ['/panel/plan.html', 'Planning', 'plan'], ['/panel/voice.html', 'Voice', 'voice'],
             ['/panel/history.html', 'Reports', 'history'], ['/panel/studio.html', 'Broadcast', 'studio'], ['/panel/hypelive.html', 'Hype Live', 'hypelive'], ['/panel/settings.html', 'Settings', 'settings']];      // (14 Dec: Status is a tab in the dots window)
  // ---- the channel you work on: Hype Radio ("main") or a theme channel (Hype Ambiente, Hype Latina …) ----
  // Planning, Library (playlists), Reports (history / rights) and Settings → Sound then use that channel's own data: every /api call
  // for those paths gets ?ch=<id> (the engine ignores it everywhere else). Panel = the channel's own page (channel.html).
  let CH = 'main'; try { CH = localStorage.getItem('hypeCh') || 'main'; } catch (e) {}
  if (CH !== 'main') { document.documentElement.dataset.station = CH; const tc = document.querySelector('meta[name=theme-color]'); if (tc) tc.content = CH === 'latina' ? '#1A0714' : CH === 'ambiente' ? '#041230' : tc.content; }
  const CH_PATHS = /^\/(playlists|playlist|folders|padbanks|pads|listener_pads|library|clocks|shows|schedule|events|preview_hour|history|history\.csv|rights\.csv|rights_check|week|weekreport|level|audstats|aud24|audsongs|audtime|settings)$|^\/plan\//;
  // a theme station on Hype Radio's engine: EVERY call goes to its own engine (/api/ch/<id>/…), exactly like Hype Radio's panel –
  // except what is about the whole studio (channels, streams, listeners, alarm, Hype Live, version)
  const MAIN_ONLY = /^\/(channels|streams|hl_needs|audience|guard|live|version|lib_show|me|login|logout|users|upload|wave|preview|cover|ch|tv|lower|pvclip|screenrules|cmd\/(?:scene|autoscene|live_layer|element|cam_layout|scene_groups|lower|tv_follow|tv_blocks|media_play|media_stop|media_delete|media_vol|stream_play|stream_save|stream_delete|stream_test|slideshow_new|slideshow_delete)|media)(\/|$)/;   // (+ the TV: there is one TV, Hype Radio's engine runs it)
  if (CH !== 'main' && CHENG && !window.__chFetch) {
    window.__chFetch = true; const F = window.fetch.bind(window); window.__mainFetch = F;
    window.fetch = (u, o) => { try { if (typeof u === 'string' && u.includes('api/')) { const x = new URL(u, location.href), pth = x.pathname.replace(/^\/api/, '');
      if (x.pathname.startsWith('/api/') && !MAIN_ONLY.test(pth)) u = '/api/ch/' + CH + pth + x.search; } } catch (e) {} return F(u, o); };
  }
  if (CH !== 'main' && !window.__chFetch) {
    window.__chFetch = true; const F = window.fetch.bind(window);
    window.fetch = (u, o) => { try { if (typeof u === 'string' && u.includes('api/')) { const x = new URL(u, location.href), pth = x.pathname.replace(/^\/api/, '');
      if (CH_PATHS.test(pth) && !x.searchParams.has('ch')) { x.searchParams.set('ch', CH); u = x.pathname + x.search; } } } catch (e) {} return F(u, o); };
  }
  const f0 = location.pathname.split('/').pop().replace('.html', '') || 'index';
  if (CH !== 'main' && !CHENG && f0 === 'index' && location.pathname.startsWith('/panel')) { location.replace('/panel/channel.html'); return; }
  if (CH !== 'main' && CHENG && f0 === 'channel') { location.replace('/panel/'); return; }
  if (CHENG) document.documentElement.classList.add('ch-eng');
  if (CH === 'main' && f0 === 'channel') { location.replace('/panel/'); return; }
  const f = f0;
  const cur = !location.pathname.startsWith('/panel') ? 'status' : f === 'index' || f === 'channel' ? 'onair' : f === 'help' ? 'settings' : f, home = cur === 'onair' && f !== 'channel';
  const hSkew = () => { try { return +localStorage.getItem('hypeSkew') || 0; } catch (e) { return 0; } };   // server-time offset kept between pages, so the clock never restarts
  const hNow = () => new Date(Date.now() - hSkew() * 1000).toTimeString().slice(0, 8);
  const A = home ? 'bAuto' : 'hAuto', M = home ? 'bManual' : 'hManual';     // On Air binds its own buttons
  const st = document.createElement('style');
  st.textContent = `
html{scrollbar-gutter:stable}
#hhead{position:sticky;top:0;z-index:60;background:#061423;box-sizing:border-box;width:100%;padding:10px 16px;display:flex;flex-wrap:wrap;align-items:center;gap:14px;font-family:Inter,system-ui,sans-serif;color:#F2F6FA;border-bottom:1px solid #102A42}
#hhead .hb{display:flex;align-items:center;gap:10px;flex:none;position:relative}#hhead .hb img{width:40px;height:40px}
#hhead .chsw #chLogo{width:40px;height:40px;border-radius:50%;flex:none;transition:transform .15s}#hhead .chsw:hover #chLogo{transform:scale(1.06)}
#hhead .chsw{padding:3px 10px 3px 3px!important;border-radius:999px!important;gap:10px!important}
#hhead .chmenu .cml{width:28px;height:28px;border-radius:50%;flex:none}#hhead .chmenu button{gap:10px!important;padding:7px 10px!important}
#hhead .chsw{display:inline-flex;align-items:center;gap:8px;cursor:pointer;border:1px solid transparent;background:transparent;color:#F2F6FA;border-radius:10px;padding:4px 8px;font:900 17px Inter,system-ui,sans-serif;white-space:nowrap}
#hhead .chsw:hover,#hhead .chsw[aria-expanded=true]{background:#0F2B44;border-color:#23496B}#hhead .chsw .cd{width:10px;height:10px;border-radius:50%;flex:none}#hhead .cd.lg{width:24px!important;height:24px!important}#hhead .chsw .car{font-size:11px;color:#A9BCCD}
#hhead [hidden]{display:none!important}#hhead .chmenu{position:absolute;top:calc(100% + 6px);left:0;z-index:90;min-width:250px;background:#0B2236;border:1px solid #23496B;border-radius:14px;padding:6px;box-shadow:0 18px 40px rgba(0,0,0,.5);display:flex;flex-direction:column;gap:2px}
#hhead .chmenu button{display:flex;align-items:center;gap:10px;width:100%;text-align:left;border:0;background:transparent;color:#F2F6FA;font:700 14px Inter,system-ui,sans-serif;padding:10px;border-radius:10px;cursor:pointer}
#hhead .chmenu button:hover{background:#0F2B44}#hhead .chmenu button.cur{background:#143049}#hhead .chmenu .cd{width:10px;height:10px;border-radius:50%;flex:none}#hhead .chmenu small{margin-left:auto;color:#7F96AB;font-weight:700;font-size:11px}
#hhead.ch-theme:not(.ch-engh) .hctl,#hhead.ch-engh .modes[role=tablist],#hhead.ch-theme #hLive,#hhead.ch-theme #hRec,#hhead.ch-theme:not(.ch-engh) .hnav a[data-k=voice],#hhead.ch-theme .hnav a[data-k=studio],#hhead.ch-theme .hnav a[data-k=hypelive]{display:none!important}
/* station skins = the website's colours (Hype Latina / Hype Ambiente): calm, dark – the accent shows which channel you're on */
html[data-station=latina]{--bg:#0F0A0C;--card:#1D1518;--card2:#261B1F;--deep:#170F12;--line:#3A252C;--line2:#4A3038;--mut:#C9B8BD;--soft:#DCCDD1;--b:#FFB23F;--b2:#FF6A2B;--c:#FFB23F}
html[data-station=ambiente]{--bg:#070D1A;--card:#0F1A30;--card2:#15233F;--deep:#0B1426;--line:#23395F;--line2:#2D4774;--mut:#A9C6E6;--soft:#C9DBEF;--b:#4FC3F0;--b2:#1E5BC6;--c:#4FC3F0}
html[data-station] body{min-height:100vh}
html[data-station=latina] #hhead{background:#170F12;border-bottom:1px solid #3A252C}html[data-station=latina] #hhead .chmenu,html[data-station=latina] #hhead .hpop{background:#1D1518;border-color:#3A252C}
html[data-station=ambiente] #hhead{background:#0B1426;border-bottom:1px solid #23395F}html[data-station=ambiente] #hhead .chmenu,html[data-station=ambiente] #hhead .hpop{background:#0F1A30;border-color:#23395F}
html[data-station=latina] .btn.on,html[data-station=latina] .tab.on{background:#FFB23F;border-color:#FFB23F;color:#0F0A0C}
html[data-station=ambiente] .btn.on,html[data-station=ambiente] .tab.on{background:#4FC3F0;border-color:#4FC3F0;color:#070D1A}
html[data-station=latina] .lab{color:#FFB23F}html[data-station=ambiente] .lab{color:#4FC3F0}
html[data-station=latina] .dprog i{background:linear-gradient(90deg,#FF8A2B,#FF6A2B,#D9147A,#8A0D4D)}html[data-station=ambiente] .dprog i{background:linear-gradient(90deg,#4FC3F0,#1E5BC6)}
html[data-station] .card.hi{border-color:var(--line2)}
#hchbar{display:flex;align-items:center;gap:10px;justify-content:center;font:800 12px Inter,system-ui,sans-serif;letter-spacing:.06em;text-transform:uppercase;padding:6px 12px;color:#061423}
#hhead .show{font-size:17px;font-weight:900;white-space:nowrap}
#hhead .hctl{display:flex;align-items:center;gap:6px;flex:none}
#hhead .btn{cursor:pointer;border-radius:10px;border:1px solid #23496B;background:#0F2B44;color:#F2F6FA;font:700 11px Inter,system-ui,sans-serif;min-height:32px;padding:0 10px}
#hhead .btn{transition:background .12s,border-color .12s,color .12s;display:inline-flex;align-items:center;justify-content:center;gap:6px;height:32px;line-height:1;letter-spacing:.02em;margin:0;box-shadow:none;text-decoration:none;white-space:nowrap;box-sizing:border-box}   /* the same header on every page (pages style .btn differently) */
#hhead .modes .btn{height:28px;min-height:28px;border:0}
#hhead .btn:hover{border-color:#05A9C6;background:#143049}
#hhead .btn.on{background:#05A9C6;border-color:#05A9C6;color:#061423}#hhead .btn.on:hover{background:#18BEDA}
#hhead .modes{display:inline-flex;gap:2px;background:#071A2B;border:1px solid #23496B;border-radius:12px;padding:3px;margin:0}
#hhead .modes .btn{border:0;background:transparent;color:#A9BCCD;min-height:28px;white-space:nowrap}
#hhead .modes .btn:hover{background:#0F2B44;color:#fff}#hhead .modes .btn.on:hover{background:#FFE95C;color:#061423}#hhead .modes .btn.on{background:#FFE000;color:#061423}#hhead .modes .btn{font:800 12px Inter,system-ui,sans-serif;border-radius:9px;padding:0 10px}
#hhead .modes .btn[data-mode=live].on{background:#FF4D5E;color:#fff}
#hhead .hst{display:flex;align-items:center;gap:8px;flex:none;position:relative}
#hhead .hdots{display:inline-flex;align-items:center;gap:6px;border:1px solid transparent;background:transparent;border-radius:999px;padding:7px 8px;cursor:pointer}
#hhead .hdots:hover,#hhead .hdots[aria-expanded=true]{background:#0F2B44;border-color:#23496B}
#hhead .hrec{display:inline-flex;align-items:center;gap:6px;border:1px solid #23496B;background:#0F2B44;color:#F2F6FA;border-radius:10px;padding:0 10px;height:32px;cursor:pointer;font:700 11px Inter,system-ui,sans-serif;letter-spacing:.04em;transition:background .12s,border-color .12s}
#hhead .hrec:hover{border-color:#FF4D5E;background:#2A1420}#hhead .hrec.on:hover{background:#FF6676}
#hhead .hrec i{width:9px;height:9px;border-radius:50%;background:#FF4D5E}
#hhead .hrec.on{background:#FF4D5E;border-color:#FF4D5E;color:#fff}#hhead .hrec.on i{background:#fff;animation:hrecp 1.2s infinite}
#hhead .hrec.ask{background:#3A0E18;border-color:#FF4D5E}
#hhead .hlive{display:inline-flex;align-items:center;gap:6px;border:1px solid #FF4D5E;background:transparent;color:#FF8A97;border-radius:10px;padding:0 11px;height:32px;cursor:pointer;font:800 11px Inter,system-ui,sans-serif;letter-spacing:.06em;white-space:nowrap}
#hhead .hlive:hover{background:#2A1420;color:#fff}#hhead .hlive.ask{background:#FFE000;border-color:#FFE000;color:#061423}
#hhead .hlive.on{background:#FF4D5E;color:#fff}#hhead .hlive.on:hover{background:#FF6676}#hhead .hlive.on.ask{background:#FFE000;border-color:#FFE000;color:#061423}
#hhead .hlive.nag{animation:hnag 1s ease-in-out infinite}@keyframes hnag{50%{background:#FF4D5E;color:#fff}}
#hNotLive{position:fixed;top:0;left:0;right:0;z-index:120;background:#C8102E;color:#fff;font:700 15px Inter,system-ui,sans-serif;padding:10px 16px;display:flex;gap:12px;align-items:center;justify-content:center;flex-wrap:wrap;box-shadow:0 4px 18px rgba(0,0,0,.4)}
#hNotLive button{border:0;border-radius:9px;padding:8px 14px;font:800 13px Inter,system-ui,sans-serif;cursor:pointer}#hNotLive .go{background:#fff;color:#C8102E}#hNotLive .no{background:rgba(255,255,255,.18);color:#fff}
#hhead .hlive.off{opacity:.45;cursor:not-allowed}#hhead .hlive.off:hover{background:transparent;color:#FF8A97}
#hhead .hlive .t{font:700 12px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
#hhead #hRecT:empty,#hhead #hLiveT:empty,#hhead .hrec b:empty{display:none}   /* no time shown = no empty space on the right */
#hhead #hRecT{font:700 12px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
@keyframes hrecp{50%{opacity:.25}}
#hhead .hpop{position:absolute;top:calc(100% + 8px);left:var(--dl,0px);width:330px;max-width:calc(100vw - 24px);background:#0B2236;border:1px solid #23496B;border-radius:14px;box-shadow:0 18px 40px rgba(0,0,0,.45);padding:12px;z-index:70;font-size:13px}
#hhead .hpop h4{margin:10px 0 6px;font-size:11px;letter-spacing:.12em;color:#A9BCCD;text-transform:uppercase}#hhead .hpop h4:first-child{margin-top:0}
#hhead .hpop .r{display:flex;justify-content:space-between;gap:10px;padding:5px 0;border-bottom:1px solid #17344F}#hhead .hpop .r:last-child{border-bottom:0}
#hhead .hpop .r span{color:#A9BCCD}#hhead .hpop .r b{text-align:right;font-weight:700}
#hhead .hpop .ok{color:#3DDC97}#hhead .hpop .bad{color:#FF4D5E}#hhead .hpop .big{font:800 20px ui-monospace,Menlo,Consolas,monospace;color:#FFE000}
#hhead .hpop .note{color:#7F96AB;font-size:11px;margin-top:8px}
/* 14 Dec header: dots with a small name (wide screens), a divider before LOG · INBOX; the layout tabs (ON AIR / DJ / LIVE) blue – AUTO / MANUAL stays yellow;
   REC calm dark red with its time */
@media (min-width:1181px){#hhead .hlive,#hhead .hrec{height:36px;box-sizing:border-box}}   /* 14 Dec: buttons, mode groups and menu all 36 px high */
#hhead .hrec:not(.on):not(.ask){background:#071A2B}   /* 14 Dec: REC idle = the same dark fill as the button groups (a lighter box looked bigger) */
#hhead .hdsep{width:1px;height:20px;background:#23496B;margin:0 3px;align-self:center}
@media (min-width:1500px){#hhead .hdots{padding:4px 12px 15px!important;position:relative;gap:12px!important}#hhead .hdots .chip[data-lb]{position:relative;overflow:visible}
  #hhead .hdots .chip[data-lb]::after{content:attr(data-lb);position:absolute;top:calc(100% + 1px);left:50%;transform:translateX(-50%);font:800 8px/10px Inter,system-ui,sans-serif;letter-spacing:.04em;color:#7F96AB;white-space:nowrap;text-shadow:none;background:none}}
#hhead .modes[role=tablist] .btn.on,#hhead .modes[role=tablist] .btn[data-mode=live].on{background:#05A9C6;color:#061423}#hhead .modes[role=tablist] .btn.on:hover{background:#2BC0DA;color:#061423}
#hhead .hrec.on{background:#3A1219;border-color:#FF4D5E;color:#FF8A95}#hhead .hrec.on i{background:#FF4D5E}#hhead .hrec.on:hover{background:#4A1824}
#hhead .hlive.on{box-shadow:0 0 12px rgba(255,77,94,.55)}
#hhead #hHealth .hstl{color:#05A9C6;font-weight:700;text-decoration:none}#hhead #hHealth .hstl:hover{text-decoration:underline}
#hStPop .hstgo{display:block;text-align:center;margin-top:10px;background:#05A9C6;color:#061423;border-radius:8px;padding:8px;font:800 12px Inter,system-ui,sans-serif;text-decoration:none}
#hInPop{max-height:min(60vh,460px);overflow-y:auto}#hInPop .m{display:grid;grid-template-columns:26px minmax(0,1fr) auto;gap:8px;align-items:center;padding:7px 0;border-bottom:1px solid #17344F}#hInPop .m.seen{opacity:.55}#hInPop .ico{font-style:normal;font-size:16px;text-align:center}#hInPop b{font-size:13px}#hInPop em{font-style:normal;color:#05A9C6;font-size:11px;font-weight:700}#hInPop .tx{display:block;color:#C9D3DF;font-size:12px;white-space:normal}#hInPop small{display:block;color:#7F96AB;font-size:11px}#hInPop .hinok,#hInPop .hinall{background:#0F2B44;border:1px solid #23496B;color:#A9BCCD;border-radius:8px;min-height:28px;padding:0 10px;font:700 12px Inter,system-ui,sans-serif;cursor:pointer}#hInPop .hinok:hover,#hInPop .hinall:hover{background:#143049;color:#fff}#hInPop .r span{font:700 12px Inter,system-ui,sans-serif}
#hhead #stIn{display:inline-block;width:18px;height:18px;padding:0;border-radius:50%;font-size:0;border:0;margin:0;background:#FFE001;box-shadow:0 0 6px rgba(255,224,0,.5)}#hhead #stIn[data-n]{width:auto;min-width:18px;padding:0 5px;border-radius:9px;font:800 11px/18px Inter,system-ui,sans-serif;color:#061423;text-align:center;box-sizing:border-box}   /* (#FFE001: stays yellow on Hype Latina / Ambiente too – the station skin repaints #FFE000) */
#hhead .hpop .hptiles{display:flex;flex-direction:column;gap:6px;margin-bottom:4px}      /* 14 Dec: one row per station (and TV) */
#hhead .hpop .hpt{position:relative;background:#071A2B;border:1px solid #17344F;border-radius:10px;padding:8px 12px 8px 14px;overflow:hidden;cursor:default;display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:12px;align-items:center}
#hhead .hpop .hpt>i{position:absolute;left:0;top:0;bottom:0;width:3px}
#hhead .hpop .hpn{display:flex;align-items:center;gap:5px;font-size:11.5px;font-weight:800;color:#D3DEE8;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#hhead .hpop .hpl{font-size:8px;margin-right:5px;vertical-align:1px;color:#7F96AB}
#hhead .hpop .hpv small{display:block;font:700 9.5px Inter,system-ui,sans-serif;letter-spacing:.06em;color:#7F96AB;margin-top:3px;text-transform:uppercase}
#hhead .hpop .hpd{width:7px;height:7px;border-radius:50%;flex:none;background:#55697D}#hhead .hpop .hpd.ok{background:#3DDC97}#hhead .hpop .hpd.bad{background:#FF4D5E}
#hhead .hpop .hpv{grid-column:2;grid-row:1/span 3;font:800 24px/1 ui-monospace,Menlo,Consolas,monospace;color:#FFE000;text-align:right;min-width:36px}
#hhead .hpop .hps{grid-column:1;font-size:11.5px;line-height:1.3;color:#B9C9D8;margin:2px 0 1px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#hhead .hpop .hpn,#hhead .hpop .hpp{grid-column:1}#hhead .hpop .hpp{font-size:10.5px;color:#7F96AB;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#hhead .hpop .big.sm{font-size:14px}#hhead .hpop .warn{color:#FFB547}
#hhead .hpop .hlc{display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end}#hhead .hpop .hlc i{font-style:normal;font-size:12px;cursor:default}#hhead .hpop .hlc i.ok{color:#3DDC97}#hhead .hpop .hlc i.warn{color:#FFB547}
#hhead #stRadio,#hhead #stTv{display:inline-block;width:18px;height:18px;padding:0;border-radius:50%;font-size:0;background:#55697D;border:0;margin:0}
#hhead #stRadio[data-n],#hhead #stTv[data-n],#hhead #stLog[data-n]{width:auto;min-width:18px;height:18px;padding:0 5px;border-radius:9px;font:800 11px/18px Inter,system-ui,sans-serif;color:#061423;text-align:center;box-sizing:border-box}
#hhead #stRadio.bad[data-n],#hhead #stTv.bad[data-n],#hhead #stLog.bad[data-n]{color:#fff}
#hhead .stch{display:inline-block;min-width:18px;height:18px;padding:0 5px;border-radius:9px;font:800 11px/18px Inter,system-ui,sans-serif;color:#fff;text-align:center;box-sizing:border-box;margin:0}
#hhead .stch.off{background:#55697D!important;box-shadow:none!important;color:transparent;width:18px;padding:0}#hhead .stch.bad{background:#FF4D5E!important;color:#fff}
#hhead #stLog{display:inline-block;width:18px;height:18px;padding:0;border-radius:50%;font-size:0;border:0;margin:0;background:#3DDC97;box-shadow:0 0 6px rgba(61,220,151,.5)}
#hhead #stLog.warn{background:#FFB547;box-shadow:0 0 6px rgba(255,181,71,.6)}#hhead #stLog.bad{background:#FF4D5E;box-shadow:0 0 6px rgba(255,77,94,.6)}
#hhead #hBox{width:400px;max-height:72vh;overflow:auto}
#hhead .htabs{display:flex;gap:3px;background:#071A2B;border-radius:10px;padding:3px;margin-bottom:10px}
#hhead .htabs button{flex:1;border:0;background:transparent;color:#A9BCCD;border-radius:8px;min-height:28px;font:700 12px Inter,system-ui,sans-serif;cursor:pointer}
#hhead .htabs button.on{background:#05A9C6;color:#061423}#hhead .htabs button:hover:not(.on){background:#143049;color:#fff}
#hhead #hLogPop .m{display:flex;gap:9px;align-items:flex-start;padding:7px 0;border-bottom:1px solid #17344F}#hhead #hLogPop .m:last-child{border-bottom:0}
#hhead #hLogPop .m i{width:9px;height:9px;border-radius:50%;margin-top:5px;flex:none}
#hhead #hLogPop .m small{display:block;color:#7F96AB;font-size:11px;margin-top:1px}
#hhead #stRadio.idle{background:#F5B83D;box-shadow:0 0 6px rgba(245,184,61,.5)}#hhead #stRadio.idle[data-n]{color:#061423}
#hhead #stRadio.ok,#hhead #stTv.ok{background:#3DDC97;box-shadow:0 0 6px rgba(61,220,151,.5)}#hhead #stRadio.bad,#hhead #stTv.bad{background:#FF4D5E;box-shadow:0 0 6px rgba(255,77,94,.5)}
#hhead #stClock{order:5;display:none;align-items:center;gap:5px;max-width:200px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font:700 12px Inter,system-ui,sans-serif;color:#C9D7E3;background:#0F2B44;border:1px solid #23496B;border-radius:999px;padding:4px 10px;text-decoration:none}
#hhead #stClock:hover{border-color:#05A9C6;color:#fff}
#hhead .hst #clock{order:0;margin:0 6px 0 0}#hhead .hst>.hdots{order:1}
#hhead #clock{font:800 20px Inter,system-ui,sans-serif;font-variant-numeric:tabular-nums;letter-spacing:.2px;color:#FFE000;margin-left:4px}   /* 14 Dec: the clock left of the dots */
#hhead .sp{flex:1}
#hhead .hb{order:1}#hhead .hst{order:2}#hhead .hctl{order:3}#hhead .hact{order:4;display:flex;align-items:center;gap:8px;flex:none}#hhead .sp{order:5}#hhead .hnav{order:6}#hhead .menu{order:7}
#hhead .hnav{display:flex;align-items:center;gap:2px;padding:0;border-radius:12px;background:transparent;border:1px solid transparent;flex:none}
#hhead .hnav a{font:700 13px/1 Inter,system-ui,sans-serif;color:#C9D7E3;text-decoration:none;padding:9px 11px;border-radius:9px;white-space:nowrap}
#hhead .hnav a:hover{background:#0F2B44;color:#fff}#hhead .hnav a.cur{background:#FFE000;color:#061423;font-weight:800}
#hhead .hnav a.out{padding:9px 10px;color:#7F96AB}#hhead .hnav a.out .lo{display:none}
@media (min-width:1181px){#hhead .hnav a,#hhead .hnav a.out{padding-top:11.5px;padding-bottom:11.5px}}
#hhead a:focus-visible,#hhead .btn:focus-visible,#hhead .menu:focus-visible{outline:2px solid #05A9C6;outline-offset:1px}
#hhead .menu{display:none;cursor:pointer;border:1px solid #23496B;background:#0F2B44;color:#F2F6FA;border-radius:10px;width:44px;height:40px;font-size:20px;line-height:1}
@media (max-width:1180px){#hhead .hnav a{padding:9px 9px;font-size:12px}#hhead .show{display:none}}
@media (min-width:901px){   /* 30 Nov: a laptop-wide window kept GO LIVE / REC / menu on a second row – a bit tighter so it fits on one. 5 Dec: on every width (was only up to 1320 px), so the header is the same size on every page and window */
#hhead{gap:8px;padding:8px 12px}#hhead #clock{font-size:17px}#hhead .hdots{padding:6px 5px;gap:5px}
#hhead .modes .btn{padding:0 7px;font-size:11px}#hhead .hlive,#hhead .hrec{padding:0 8px}#hhead .chsw{font-size:15px}#hhead .chsw #chLogo{width:34px;height:34px}}
@media (max-width:1180px){#hhead .chsw{font-size:14px;padding:4px 6px}}@media (max-width:600px){#hhead #chName{display:none}#hhead .chmenu{min-width:220px}
  #hhead .chsw{padding:2px!important}#hhead .chsw .car{display:none}#hhead .chsw #chLogo{width:32px;height:32px}
  #hhead #stRadio,#hhead #stTv{width:16px;height:16px}
  #hhead #stRadio[data-n],#hhead #stTv[data-n],#hhead #stLog[data-n],#hhead #stIn[data-n],#hhead .stch{min-width:16px;height:16px;padding:0 4px;font-size:10px;line-height:16px}
  #hhead .stch.off{width:16px;padding:0}#hhead .hdots{gap:3px!important;padding:4px 4px!important}
  #hhead #clock{font-size:14px!important}#hhead .hact{gap:3px!important}#hhead .menu{width:32px!important}}
@media (max-width:900px){
  #hhead{flex-wrap:wrap;gap:8px;padding:8px 12px}
  #hhead .hb{order:1}#hhead .hst{order:2}#hhead .hact{order:2}#hhead .sp{order:3}#hhead .menu{display:block;order:4}
  #hhead .hctl{order:5;width:100%;justify-content:space-between}
  #hhead .hctl{gap:6px;flex-wrap:nowrap}
  #hhead .hctl > .btn{flex:1 1 0;min-height:38px;height:38px;font-size:12px;padding:0 6px;display:inline-flex;align-items:center;justify-content:center;text-align:center;margin:0}
  #hhead .modes{flex:1.5 1 0;display:flex;height:38px;box-sizing:border-box}#hhead .modes .btn{flex:1 1 0;min-height:0;height:100%;font-size:11px;padding:0 4px;display:inline-flex;align-items:center;justify-content:center;margin:0}
  #hhead .hnav a.out .lo{display:inline}
  #hhead .hnav{order:6;display:none;width:100%;flex-direction:column;align-items:stretch;padding:6px}
  #hhead.open .hnav{display:flex}#hhead .hnav a{padding:13px 12px;font-size:15px}#hhead .hnav .sep{display:none}
  #hhead #clock{font-size:18px}
  #hhead .hrec{padding:0 9px}
  #hhead .hpop{position:fixed;top:64px;left:12px;right:12px;width:auto}
}
@media (max-width:600px){
  #hhead{gap:6px;padding:6px 8px}
  #hhead .hb img{width:30px;height:30px}
  #hhead .hst{gap:2px}#hhead .hdots{padding:5px 4px;gap:4px}
  #hhead #clock{font-size:15px;margin:0 2px 0 0}
  #hhead .hact{gap:4px}#hhead .hlive{height:30px;padding:0 7px;font-size:10px;letter-spacing:.02em}#hhead .hrec{height:30px;padding:0 7px;font-size:10px}
  #hhead .hlive .t,#hhead .hrec #hRecT{font-size:10px}
  #hhead .menu{width:36px;height:32px;font-size:17px}
  #hhead .sp{display:none}#hhead .menu{margin-left:auto}
  #hhead .hctl{gap:5px}#hhead .modes{height:34px}#hhead .modes .btn{font-size:10.5px}
  #hhead .hpop{position:fixed;top:64px;left:12px;right:12px;width:auto}
}
#hhead .hnav .sep{width:1px;height:20px;background:#1E3A56;margin:0 3px}
/* wider than a phone, but the page links don't fit on the line any more: the ☰ menu, like on a phone (a drop-down on the right) */
#hhead.compact .menu{display:block}
#hhead.compact .hnav{display:none;position:absolute;top:calc(100% + 6px);right:12px;flex-direction:column;align-items:stretch;padding:6px;min-width:230px;z-index:80;background:#0B2236;border-color:#23496B;box-shadow:0 18px 40px rgba(0,0,0,.45)}
#hhead.compact.open .hnav{display:flex}
#hhead.compact .hnav a{padding:12px;font-size:14px}#hhead.compact .hnav .sep{display:none}#hhead.compact .hnav a.out .lo{display:inline}`;
  document.head.appendChild(st);
  const h = document.getElementById('hhead'); if (!h) return;
  const hT = (el, v) => { if (el && el.textContent !== v) el.textContent = v; };      // (29 Nov: only touch the page when the text changes)
  document.body.insertBefore(h, document.body.firstChild);
  h.innerHTML = `<div class="hb"><button class="chsw" id="chSw" aria-haspopup="menu" aria-expanded="false" title="Switch station"><img id="chLogo" src="${(() => { try { const c = localStorage.getItem('hypeCh') || 'main'; return c === 'main' ? '/panel/logo.png' : '/panel/ch-' + c + '.png'; } catch (e) { return '/panel/logo.png'; } })()}" alt=""><span id="chName">${(() => { try { const c = localStorage.getItem('hypeCh') || 'main'; return c === 'main' ? 'Hype Radio' : 'Hype ' + c.charAt(0).toUpperCase() + c.slice(1); } catch (e) { return 'Hype Radio'; } })()}</span><span class="car">▾</span></button><div class="show" id="show" hidden>Hype Studio</div><div class="chmenu" id="chMenu" role="menu" hidden></div></div>
    <div class="hctl"><span class="modes" role="group" aria-label="Programming"><button class="btn sm" id="${A}">AUTO</button><button class="btn sm" id="${M}">MANUAL</button></span>
      <span class="modes" role="tablist" aria-label="Mode"><button class="btn sm" data-mode="onair">ON AIR</button><button class="btn sm" data-mode="dj">DJ</button><button class="btn sm" data-mode="live">LIVE</button></span></div>
    <div class="hst"><button class="hdots" id="hDots" aria-haspopup="dialog" aria-expanded="false" title="Streams, listeners and viewers"><span class="chip" id="stRadio" data-lb="RADIO">● RADIO</span><span class="chip" id="stTv" data-lb="TV">● TV</span><span id="stChs" style="display:contents"></span><span class="hdsep" aria-hidden="true"></span><span class="chip" id="stIn" data-lb="INBOX" title="Inbox: what listeners sent">●</span><span class="chip" id="stLog" data-lb="LOG">● LOG</span></button><a class="chip" id="stClock" href="/panel/plan.html" title="The hour plan that plays now – click: Planning">–</a><span id="clock">${hNow()}</span>
      <div class="hpop" id="hBox" role="dialog" aria-label="Status and log" hidden><div class="htabs" role="tablist"><button data-ht="s" role="tab">Streams</button><button data-ht="i" role="tab">Inbox</button><button data-ht="l" role="tab">Log</button></div><div id="hPop"></div><div id="hHealth" hidden></div><div id="hLogPop" hidden></div><div id="hInPop" hidden></div></div></div>
    <div class="hact">
      <button class="hlive" id="hLive" title="GO LIVE: your studio mix goes on air (click twice)"><b>GO LIVE</b><span class="t" id="hLiveT"></span></button>
      <button class="hrec" id="hRec" title="Record the TV output (Library → Recordings)"><i></i><b>REC</b><span id="hRecT"></span></button>
    </div>
    <span class="sp"></span>
    <button class="menu" id="hMenu" aria-label="Pages" aria-expanded="false">☰</button>
    <nav class="hnav" aria-label="Pages">${P.map(([u, t, k], i) => `<a href="${u}" data-k="${k}" class="${k === cur ? 'cur' : ''}" ${k === cur ? 'aria-current="page"' : ''} title="${t} (Alt+${i + 1})">${t}</a>`).join('')}<span class="sep"></span><a class="out" href="/logout" title="Log out" aria-label="Log out"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-3px"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="M16 17l5-5-5-5"/><path d="M21 12H9"/></svg><span class="lo"> Log out</span></a></nav>`;
  // page changes: show the header exactly as it was (dots, numbers, AUTO/MANUAL, mode, GO LIVE, REC) until fresh data comes in
  const SNAP = () => [['A', h.querySelector('#' + A)], ['M', h.querySelector('#' + M)], ...[...h.querySelectorAll('.modes [data-mode]')].map(b => ['m_' + b.dataset.mode, b]),
    ...['stRadio', 'stTv', 'stChs', 'stLog', 'hLive', 'hLiveT', 'hRec', 'hRecT'].map(i => [i, h.querySelector('#' + i)])].filter(x => x[1]);
  try { const o = JSON.parse(sessionStorage.getItem('hypeHdr') || 'null'); if (o) SNAP().forEach(([k, el]) => { const v = o[k]; if (v) { el.className = v[0]; el.innerHTML = v[1]; } }); } catch (e) {}
  const snapSave = () => { try { const o = {}; SNAP().forEach(([k, el]) => { o[k] = [el.className, el.innerHTML]; }); sessionStorage.setItem('hypeHdr', JSON.stringify(o)); } catch (e) {} };
  setInterval(snapSave, 1000); addEventListener('pagehide', snapSave);
  // a theme channel: what only Hype Radio has goes away (AUTO/MANUAL, ON AIR/DJ/LIVE, GO LIVE, REC, the radio / TV dots, Voice, Broadcast, Hype Live)
  if (CH !== 'main') h.classList.add('ch-theme');
  if (CH !== 'main' && CHENG) h.classList.add('ch-engh');     // a station on Hype Radio's engine: AUTO / MANUAL like Hype Radio (its own programming)
  // station skin, part 2: Hype Radio's own colours written into the page styles (dark blues, cyan, yellow) -> the station's,
  // on every page, so nothing stays "Hype Radio blue" on Hype Latina / Hype Ambiente (the website's station colours)
  const SKIN = {
    latina: {'#071a2b': '#170F12', '#0f2b44': '#261B1F', '#0b2236': '#1D1518', '#17344f': '#3A252C', '#23496b': '#4A3038', '#05a9c6': '#FFB23F',
             '#062f38': '#2A1A1F', '#061423': '#0F0A0C', '#ffe000': '#FFB23F', '#2b2500': '#3A2510', '#04121f': '#0F0A0C', '#0a1e30': '#1D1518', '#143049': '#2E1C22'},
    ambiente: {'#071a2b': '#0B1426', '#0f2b44': '#15233F', '#0b2236': '#0F1A30', '#17344f': '#23395F', '#23496b': '#2D4774', '#05a9c6': '#4FC3F0',
               '#062f38': '#0E2A44', '#061423': '#070D1A', '#04121f': '#070D1A', '#0a1e30': '#0F1A30', '#ffe000': '#4FC3F0', '#2b2500': '#0E2A44', '#143049': '#17284A'}};
  function skinSheets() {
    const m0 = SKIN[CH]; if (!m0) return;
    const map = {};      // the browser gives colours back as rgb(…), not as written: match both
    for (const [h, to] of Object.entries(m0)) { map[h] = to; const n = parseInt(h.slice(1), 16); map[`rgb(${n >> 16}, ${(n >> 8) & 255}, ${n & 255})`] = to; }
    const esc_ = x => x.replace(/[()]/g, '\\$&');
    const re = new RegExp(Object.keys(map).map(esc_).join('|'), 'gi');
    for (const sh of document.styleSheets) {
      let rules; try { rules = sh.cssRules; } catch (e) { continue; }       // (other sites' sheets, e.g. fonts: not readable)
      (function walk(rs) { for (const r of rs) {
        if (r.cssRules) walk(r.cssRules);
        if (!r.style || r.dataset_skinned) continue;
        for (let i = 0; i < r.style.length; i++) { const k = r.style[i], v = r.style.getPropertyValue(k);
          if (v && re.test(v)) { re.lastIndex = 0; r.style.setProperty(k, v.replace(re, m => map[m.toLowerCase()]), r.style.getPropertyPriority(k)); } re.lastIndex = 0; }
      } })(rules);
    }
  }
  if (SKIN[CH]) { skinSheets(); document.addEventListener('DOMContentLoaded', skinSheets); window.addEventListener('load', skinSheets); setTimeout(skinSheets, 1500); }
  // ---- channel switch ----
  const chSw = h.querySelector('#chSw'), chMenu = h.querySelector('#chMenu'); let CHS = [{id: 'main', name: 'Hype Radio', color: '#05A9C6', enabled: true, running: true}];
  function chPaint() {
    const c = CHS.find(x => x.id === CH) || CHS[0];
    const lg = c.id === 'main' ? '/panel/logo.png' : (c.logo || '/panel/logo.png'); if (!h.querySelector('#chLogo').src.endsWith(lg)) h.querySelector('#chLogo').src = lg;
    h.querySelector('#chName').textContent = c.name;
    chMenu.innerHTML = CHS.map(x => `<button role="menuitemradio" aria-checked="${x.id === CH}" class="${x.id === CH ? 'cur' : ''}" data-ch="${x.id}"><img class="cml" src="${x.id === 'main' ? '/panel/logo.png' : (x.logo || '/panel/logo.png')}" alt="">${x.name}<small>${x.id === 'main' ? 'main' : x.down ? 'service off' : !x.enabled ? 'off' : x.running ? 'on air' : 'starting'}</small></button>`).join('');
    chMenu.querySelectorAll('[data-ch]').forEach(b => b.onclick = () => {
      const to = b.dataset.ch; try { localStorage.setItem('hypeCh', to); } catch (e) {}
      const page = location.pathname.split('/').pop() || 'index.html';
      const eng = to !== 'main' && !!(CHS.find(x => x.id === to) || {}).engine;
      location.href = ((to === 'main' || eng) && page === 'channel.html') ? '/panel/' : (to !== 'main' && !eng && (page === '' || page === 'index.html' || location.pathname === '/panel/')) ? '/panel/channel.html' : location.pathname + location.search; });
  }
  chSw.onclick = e => { e.stopPropagation(); const o = chMenu.hidden; chMenu.hidden = !o; chSw.setAttribute('aria-expanded', o); };

  document.addEventListener('click', e => { if (!chMenu.hidden && !chMenu.contains(e.target)) { chMenu.hidden = true; chSw.setAttribute('aria-expanded', false); } });
  const chLoad = () => fetch('/api/channels', {cache: 'no-store'}).then(r => r.ok ? r.json() : null).then(d => { if (d && d.channels) { CHS = [CHS[0], ...d.channels]; if (!CHS.some(x => x.id === CH)) { CH = 'main'; try { localStorage.setItem('hypeCh', 'main'); } catch (e) {} }
    const eng = d.channels.filter(x => x.engine).map(x => x.id).join(','); let was = ''; try { was = localStorage.getItem('hypeChEng') || ''; localStorage.setItem('hypeChEng', eng); } catch (e) {}
    if (eng !== was && CH !== 'main' && eng.split(',').includes(CH) !== was.split(',').includes(CH)) { location.reload(); return; }      // the station moved to / from Hype Radio's engine
    chPaint(); } }).catch(() => {});
  chPaint(); chLoad(); setInterval(() => { if (!document.hidden) chLoad(); }, 30000);
  window.HYPE_CH = () => CH;
  h.querySelector('#hMenu').onclick = () => { const o = h.classList.toggle('open'); h.querySelector('#hMenu').setAttribute('aria-expanded', o); };
  // do the page links fit next to the rest? if not (they would wrap to a second line): the ☰ menu
  const nav = h.querySelector('.hnav'), hb = h.querySelector('.hb');
  function fitNav() {
    if (window.innerWidth <= 900) { h.classList.remove('compact'); return; }      // phone layout has its own menu
    const was = h.classList.contains('compact'); h.classList.remove('compact');
    const wraps = [nav, h.querySelector('.hst'), h.querySelector('.hctl'), h.querySelector('.hact')].some(x => x && x.offsetTop > hb.offsetTop + hb.offsetHeight / 2);   // anything on a 2nd line: pages into the ☰ menu
    h.classList.toggle('compact', wraps); if (!wraps && was) h.classList.remove('open');
  }
  let fitT; window.addEventListener('resize', () => { clearTimeout(fitT); fitT = setTimeout(fitNav, 80); });
  fitNav(); setTimeout(fitNav, 300); document.fonts && document.fonts.ready.then(fitNav);
  document.addEventListener('click', e => { if (h.classList.contains('compact') && h.classList.contains('open') && !h.contains(e.target)) { h.classList.remove('open'); h.querySelector('#hMenu').setAttribute('aria-expanded', false); } });
  // radio / tv dots: the meaning on hover (the classes are set by On Air or by this script)
  new MutationObserver(() => { const r = h.querySelector('#stRadio'), t = h.querySelector('#stTv');
    r.title = 'Radio: ' + (r.classList.contains('bad') ? 'problem / stopped' : r.classList.contains('idle') ? 'stopped by you (STOP)' : 'on air') + (r.dataset.n ? ' · ' + r.textContent + ' listening now' : ''); t.title = 'TV: ' + (t.classList.contains('bad') ? 'problem' : 'on air') + (t.dataset.n ? ' · ' + t.textContent + ' watching now' : ''); })
    .observe(h.querySelector('.hst'), {attributes: true, subtree: true, attributeFilter: ['class']});
  // ---- status window on the dots ----
  const pop = h.querySelector('#hPop'), dots = h.querySelector('#hDots');
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const yes = (v, a, b) => v ? '<b class="ok">● ' + a + '</b>' : '<b class="bad">● ' + b + '</b>';
  function popRender(d) {
    const r = d.radio || {}, t = d.tv || {}, p = d.public || {}, sv = d.server || {}, g = d.guard || {}, o = d.own || {};
    // listening now: one tile per station (status dot · listeners now · peak today); details on hover
    // 23 Dec (Gianno): "title – artist" (the song name first); the data is "artist – title" (a jingle has no artist)
    const song = x => { const s_ = String(x || '').replace(/^\s*–\s*/, '').replace(/\s*–\s*$/, ''), i = s_.indexOf(' – ');
      return i > 0 ? s_.slice(i + 3) + ' – ' + s_.slice(0, i) : s_; };
    const pkT = t => t ? ' at ' + new Date(t * 1000).toLocaleTimeString('nl-NL', {hour: '2-digit', minute: '2-digit'}) : '';
    let peakT = null;
    const tile = (name, color, state, now, peak, tip, extra, playing, pt) => (peakT = pt, 0) ||  `<div class="hpt" title="${esc(tip)}"><i style="background:${color}"></i>
      <div class="hpn"><span class="hpd ${state}"></span>${esc(name)}</div><div class="hpv">${now ?? '–'}<small>${name === 'TV' ? 'watching' : 'listening'}</small></div><div class="hps">${playing ? '<b class="hpl">▶</b>' + esc(playing) : '<span style="opacity:.5">–</span>'}</div><div class="hpp">peak ${peak ?? '–'}${pkT(peakT)}${extra || ''}</div></div>`;
    const tiles = [tile('Hype Radio', '#05A9C6', r.on_air && r.ok ? 'ok' : 'bad', o.current, o.peak_today,
        `Playout ${r.on_air ? 'on air' : 'stopped'} · stream ${r.ok ? 'live' : 'down'} (MP3 ${r.kbps || '–'}k) · MP3 ${o.mp3 ?? '–'} / HLS ${o.hls ?? '–'}`,
        p.ok && p.listeners ? ` · +${p.listeners} Streamerr` : '', r.on_air ? song(r.song) : '', o.peak_time)]
      .concat((d.channels || []).map(c => { const q = c.own || {}, st = !c.enabled ? 'off' : (c.running && c.stream && c.hls) ? 'ok' : 'bad';
        return tile(c.name, c.color, st, c.enabled ? q.current : '–', c.enabled ? q.peak_today : '–',
          !c.enabled ? 'Switched off' : `${c.sim ? 'Live from Hype Radio' : c.running ? 'On air' : 'NOT running'} · stream ${c.stream ? 'live' : 'down'}${c.hls ? '' : ' · HLS down'} · MP3 ${q.mp3 ?? '–'} / HLS ${q.hls ?? '–'}${c.now ? ' · now: ' + c.now : ''}`, '', c.enabled ? song(c.now) : '', c.enabled ? q.peak_time : null); }));
    const dot = (ok, warn) => `<b class="${ok ? 'ok' : warn ? 'warn' : 'bad'}">●</b>`;
    const hl = [['sync', g.sync && g.sync.active, 'Sync: one call a minute + ⚡ poke'],
                ['ping', g.tick && g.tick.ok === true, 'Clock ping every minute' + (g.tick && g.tick.ok === false ? ' – failing ' + (g.tick.fails || 0) + '×: ' + (g.tick.error || '') : '')],
                ['media', g.media_link && g.media_link.ok && g.media_link.age < 120, 'Media link' + (g.media_link && g.media_link.ok ? ': ' + g.media_link.n + ' listener photos/videos' : ': ' + ((g.media_link && g.media_link.error) || 'not connected'))],
                ['alarm', g.heartbeat && g.heartbeat.ok, 'Alarm link' + (g.heartbeat && g.heartbeat.ok ? ' connected' : ': ' + ((g.heartbeat && g.heartbeat.answer) || 'off'))]];
    const probs = (g.problems || []).map(x => esc(x.text)).join(' · ');
    const last = (g.events || []).filter(e => e.level !== 'ok')[0];
    const tvSt = !t.obs ? 'bad' : t.seg_age == null ? 'bad' : t.seg_age < 8 ? 'ok' : 'bad', tvTxt = !t.obs ? 'OBS not streaming' : t.seg_age == null ? 'no pieces' : t.seg_age < 8 ? 'live' : 'late ' + t.seg_age + ' s';
    // 17 Dec: restreamers (servers copying the TV to their own platform) are not counted as viewers – shown here apart
    const rsLine = L => !L || !L.length ? '' : `<div class="hpp" title="${esc(L.map(x => x.host + ' · ' + (x.ua || '?') + ' · since ' + new Date(x.since * 1000).toLocaleString('nl-NL', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}) + (x.known ? ' · 1080p only' : ' · NEW')).join('\n'))}">${L.length} restreamer${L.length > 1 ? 's' : ''}</div>`;
    const tvTile = `<div class="hpt" title="TV stream: ${esc(tvTxt)}"><i style="background:#FFE000"></i><div class="hpn"><span class="hpd ${tvSt}"></span>TV · ${esc(tvTxt)}</div><div class="hpv">${t.viewers ?? '–'}<small>watching</small></div><div class="hps">${t.scene ? 'Scene: ' + esc(t.scene) : '<span style="opacity:.5">–</span>'}</div><div class="hpp">peak ${(d.own_tv || {}).peak_today ?? '–'}${pkT((d.own_tv || {}).peak_time)}</div>${rsLine((d.own_tv || {}).restreamers)}</div>`;
    pop.innerHTML = `<h4>Radio</h4><div class="hptiles">${tiles.join('')}</div><h4>TV</h4><div class="hptiles">${tvTile}</div>`;
    // 14 Dec: Status + Log together – the health on top of the log (problems in red / orange), the full Status page one click away
    const sOk = (ok, name) => `<i class="${ok ? 'ok' : 'bad'}" title="${esc(name)}: ${ok ? 'live' : 'DOWN'}">● ${esc(name.replace(/^Hype /, ''))}</i>`;
    const strs = [sOk(r.on_air && r.ok, 'Radio'), sOk(tvSt === 'ok', 'TV')].concat((d.channels || []).filter(c => c.enabled).map(c => sOk(c.running && c.stream && c.hls, c.name)));
    h.querySelector('#hHealth').innerHTML = `
      <div class="r"><span>Streams</span><b class="hlc">${strs.join('')}</b></div>
      <div class="r"><span>Self-repair</span>${!g.fresh ? '<b class="bad">● not running</b>' : probs ? '<b class="bad">● ' + probs + '</b>' : '<b class="ok">● all OK</b>'}</div>
      <div class="r"><span>Hype Live</span><b class="hlc">${hl.map(([k, ok, tip]) => `<i class="${ok ? 'ok' : 'warn'}" title="${esc(tip)}">● ${k}</i>`).join('')}</b></div>
      <div class="r"><span>Server</span><b class="${sv.cpus && sv.load > sv.cpus ? 'warn' : ''}">load ${sv.load ?? '–'} / ${sv.cpus ?? '–'} · ${sv.disk_free_gb ?? '–'} GB free</b></div>
      ${sv.reboot ? `<div class="r"><span>Reboot</span><b class="warn">● needed since ${new Date(sv.reboot.since * 1000).toLocaleDateString('en-GB', {day: 'numeric', month: 'short'})}</b></div>` : ''}
      <div class="r"><span>Status page</span><a class="hstl" href="/">Open Status →</a></div>
      <h4 style="margin-top:10px">Log</h4>`;
  }
  let popT = null;
  // "Needs you" from Hype Live (messages / photos / voices / videos / forms waiting) as a badge on the Hype Live link
  (function needs() {
    const go = () => fetch('/api/hl_needs').then(r => r.json()).then(d => {
      const n = (d.needs && d.needs.total) || 0, fresh = Date.now() / 1000 - (d.t || 0) < 300;
      document.querySelectorAll('a[href="/panel/hypelive.html"]').forEach(a => {
        let b = a.querySelector('.hlneeds');
        if (!b) { b = document.createElement('b'); b.className = 'hlneeds'; b.style.cssText = 'margin-left:6px;background:#FF4D5E;color:#fff;border-radius:9px;padding:0 6px;font:800 10px/16px Inter,system-ui,sans-serif;display:inline-block;min-width:16px;text-align:center'; a.appendChild(b); }
        b.textContent = n; b.style.display = n > 0 && fresh ? 'inline-block' : 'none';   // (hidden alone loses against the inline display)
        const k = d.needs || {}; b.title = `Waiting in Hype Live: ${k.messages || 0} messages · ${k.photos || 0} photos · ${k.voices || 0} voices · ${k.videos || 0} videos · ${k.forms || 0} forms`;
      });
    }).catch(() => {});
    setTimeout(go, 1500); setInterval(() => { if (!document.hidden) go(); }, 30000);
  })();
  function popLoad() { fetch('/api/streams').then(r => r.json()).then(d => { popRender(d); dotsPaint(d); return d; }).then(() => {}).catch(() => { pop.innerHTML = '<div class="r"><span>Status</span><b class="bad">● no answer</b></div>'; }); }
  const box = h.querySelector('#hBox'); let TAB = 's';
  function boxTab(t) { TAB = t; h.querySelectorAll('[data-ht]').forEach(b => { b.classList.toggle('on', b.dataset.ht === t); b.setAttribute('aria-selected', b.dataset.ht === t); });
    pop.hidden = t !== 's'; lp.hidden = t !== 'l'; ip.hidden = t !== 'i'; h.querySelector('#hHealth').hidden = t !== 'l'; clearInterval(popT);
    if (t === 's' || t === 'l') { popLoad(); popT = setInterval(popLoad, t === 's' ? 3000 : 10000); if (t === 'l') logSeenNow(); } else { inRender(); inLoad(); } }
  function popOpen(o, t) {
    { const hs = h.querySelector('.hst'); hs.style.setProperty('--dl', dots.offsetLeft + 'px'); } /* the window opens under the dots (the clock is left of them) */ box.hidden = !o; dots.setAttribute('aria-expanded', o); clearInterval(popT); if (o) boxTab(t || TAB); }
  h.querySelectorAll('[data-ht]').forEach(b => b.onclick = e => { e.stopPropagation(); boxTab(b.dataset.ht); });
  // a click on the dots: the log when something new happened there, else the streams
  dots.onclick = e => { e.stopPropagation(); const t = e.target.closest('#stIn') ? 'i' : e.target.closest('#stLog') ? 'l' : e.target.closest('#stRadio,#stTv,.stch') ? 's' : (h.querySelector('#stLog').dataset.n ? 'l' : 's');   // the 3rd dot opens the Log
    if (!box.hidden && TAB === t) return popOpen(false); popOpen(true, t); };
  document.addEventListener('click', e => { if (!box.hidden && !box.contains(e.target)) popOpen(false); });
  addEventListener('keydown', e => { if (e.key === 'Escape' && !box.hidden) { popOpen(false); dots.focus(); } });
  // ---- LOG: what Studio did (the guard's repairs + problems) and this page's messages – the dot is orange / red when
  //      something new happened since you last looked ----
  const lp = h.querySelector('#hLogPop'), LOG = []; let logSeen = 0;
  try { logSeen = +localStorage.getItem('hypeLogSeen') || 0; } catch (e) {}
  const LC = {bad: '#FF4D5E', alarm: '#FF4D5E', warn: '#FFB547', repair: '#FFB547', ok: '#3DDC97', info: '#05A9C6'};
  const lesc = t => String(t).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  function logDot() {
    const nw = LOG.filter(m => m.t > logSeen && m.src === 'guard'), now = LOG.some(m => m.now);
    const d = h.querySelector('#stLog'); d.className = 'chip ' + (now || nw.some(m => m.lvl === 'bad' || m.lvl === 'alarm') ? 'bad' : nw.some(m => m.lvl === 'repair' || m.lvl === 'warn') ? 'warn' : '');
    if (nw.length) { d.dataset.n = 1; d.textContent = nw.length > 99 ? '99+' : nw.length; } else { delete d.dataset.n; d.textContent = '● LOG'; }
    d.title = 'Log' + (now ? ' – a problem right now' : nw.length ? ' – ' + nw.length + ' new' : ' – all quiet');
  }
  function logRender() {
    if (lp.hidden) return;
    lp.innerHTML = (LOG.map(m => `<div class="m"><i style="background:${LC[m.lvl] || '#05A9C6'}"></i><div>${lesc(m.text)}<small>${new Date(m.t * 1000).toLocaleString('nl-NL', {weekday: 'short', hour: '2-digit', minute: '2-digit'})} · ${m.src === 'guard' ? 'Studio guard' : 'this page'}${m.now ? ' · going on now' : ''}</small></div></div>`).join('') || '<div class="note">Nothing yet.</div>') +
      '<div class="note">Repairs and problems from the Studio guard, plus warnings on this page.</div>';
  }
  function logLoad() {
    fetch('/api/guard').then(r => r.json()).then(g => {
      for (let i = LOG.length - 1; i >= 0; i--) if (LOG[i].src === 'guard') LOG.splice(i, 1);
      (g.events || []).forEach(e => LOG.push({t: e.t, text: e.text, lvl: e.level, src: 'guard'}));
      (g.problems || []).forEach(p => LOG.push({t: p.since, text: p.text, lvl: 'bad', src: 'guard', now: true}));
      LOG.sort((a, b) => b.t - a.t); logDot(); logRender();
    }).catch(() => {});
  }
  // this page's own messages (toasts) go into the log too
  const wrapToast = () => { if (typeof window.toast !== 'function' || window.toast._log) return; const t0 = window.toast;
    window.toast = function (t, err) { const r = t0.apply(this, arguments); if (!err) return r; LOG.unshift({t: Date.now() / 1000, text: String(t), lvl: err ? 'warn' : 'info', src: 'page'}); if (LOG.length > 120) LOG.length = 120; logRender(); return r; };
    window.toast._log = true; };
  setTimeout(wrapToast, 500); setTimeout(wrapToast, 3000);
  function logSeenNow() { logSeen = Date.now() / 1000; try { localStorage.setItem('hypeLogSeen', logSeen); } catch (e) {} logRender(); logDot(); logLoad(); }
  logLoad(); setInterval(logLoad, 30000);
  // ---- INBOX (14 Dec): everything listeners sent – messages, 🔥, new listeners (Hype Live) + voices / photos / videos in Studio.
  //      The dot shows how many are new; ✓ = handled (also in Hype Live). "Seen" is shared with the panel's inbox. ----
  const ip = h.querySelector('#hInPop'); let INB = {items: [], done: []}, INL = [];
  const inSeenGet = () => { try { return JSON.parse(localStorage.getItem('hypeInSeen') || '{}'); } catch (e) { return {}; } };
  const inSeenSet = o => { try { const k = Object.keys(o); if (k.length > 400) k.slice(0, k.length - 400).forEach(x => delete o[x]); localStorage.setItem('hypeInSeen', JSON.stringify(o)); } catch (e) {} };
  function inList() {
    const done = new Set(INB.done || []), st = {latina: 'Latina', ambiente: 'Ambiente'};
    const loc = INL.map(x => ({key: x.kind + ':' + x.id, kind: x.kind, t: x.received, who: x.name + (x.city ? ' · ' + x.city : ''), text: x.caption || ''}));
    const hl = (INB.items || []).filter(i => !(['photo', 'video', 'voice'].includes(i.type) && (i.studio || i.status === 'approved'))).map(i => {
      const song = i.song ? (i.song.artist ? i.song.artist + ' – ' : '') + (i.song.title || '') : '';
      return {key: 'hl:' + i.id, id: i.id, kind: i.type, t: i.received, done: done.has(i.id), bday: i.bday, st: st[i.station] || '',
        who: i.type === 'vote' ? '×' + (i.count || 1) + ' · ' + song : i.type === 'user' ? (i.via === 'app' ? 'Android app, new phone' : 'Hype MVPs: ' + (i.name || '')) : (i.name || 'someone') + (i.city ? ' · ' + i.city : ''),
        text: (i.type === 'request' ? song : i.text || '') + (['photo', 'video', 'voice'].includes(i.type) ? ' · waiting for approval in Hype Live' : '')}; });
    return loc.concat(hl).sort((a, b) => (b.t || 0) - (a.t || 0)).slice(0, 60);
  }
  const inNew = (i, S) => !i.done && !S[i.key];
  function inDot() {
    const S = inSeenGet(), n = inList().filter(i => inNew(i, S)).length, d = h.querySelector('#stIn');
    d.className = 'chip'; if (n) { d.dataset.n = 1; d.textContent = n > 99 ? '99+' : n; } else { delete d.dataset.n; d.textContent = '●'; } d.title = 'Inbox' + (n ? ' – ' + n + ' new' : ' – nothing new');
  }
  const IC = {voice: '🎤', photo: '📷', video: '🎬', message: '💬', request: '🎵', vote: '🔥', user: '👤'}, WH = {voice: 'Voice', photo: 'Photo', video: 'Video', message: 'Message', request: 'Request', vote: '🔥 votes', user: 'New listener'};
  const ago = t => { const s = Math.max(0, Date.now() / 1000 - (t || 0)); return s < 60 ? 'just now' : s < 3600 ? Math.floor(s / 60) + ' min ago' : s < 86400 ? Math.floor(s / 3600) + ' h ago' : Math.floor(s / 86400) + ' d ago'; };
  function inRender() {
    if (ip.hidden) return; const S = inSeenGet(), L = inList();
    ip.innerHTML = (L.length ? `<div class="r" style="border:0;padding:0 0 6px"><span>${L.filter(i => inNew(i, S)).length} new</span><button class="hinall" type="button">ALL SEEN</button></div>` : '') +
      (L.map(i => `<div class="m ${inNew(i, S) ? '' : 'seen'}" data-k="${lesc(i.key)}"><i class="ico">${i.bday ? '🎂' : IC[i.kind] || '•'}</i><div><b>${lesc(i.bday ? 'Birthday' : WH[i.kind] || i.kind)} · ${lesc(i.who)}</b>${i.st ? ' <em>' + i.st + '</em>' : ''}${i.text ? '<span class="tx">' + lesc(i.text) + '</span>' : ''}<small>${ago(i.t)}</small></div>${inNew(i, S) ? '<button type="button" class="hinok" title="Handled' + (i.id ? ' – also in Hype Live' : '') + '">✓</button>' : ''}</div>`).join('')
       || '<div class="note">Nothing from listeners in the last 48 hours.</div>') + '<div class="note">Play voices, photos and videos from the panel (LIVE: Inbox, or Media → Listeners).</div>';
    const done = keys => { const S2 = inSeenGet(), ids = []; keys.forEach(k => { S2[k] = 1; const it = L.find(x => x.key === k); if (it && it.id && !it.done) ids.push(it.id); }); inSeenSet(S2);
      if (ids.length) { INB.done = (INB.done || []).concat(ids); fetch('/api/cmd/inbox_done', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ids})}).catch(() => {}); }
      inRender(); inDot(); };
    ip.querySelectorAll('.hinok').forEach(b => b.onclick = e => { e.stopPropagation(); done([b.closest('[data-k]').dataset.k]); });
    const all = ip.querySelector('.hinall'); if (all) all.onclick = e => { e.stopPropagation(); done(L.filter(i => inNew(i, inSeenGet())).map(i => i.key)); };
  }
  function inLoad() {
    Promise.all([fetch('/api/inbox', {cache: 'no-store'}).then(r => r.ok ? r.json() : null).catch(() => null), fetch('/api/listener_pads', {cache: 'no-store'}).then(r => r.ok ? r.json() : null).catch(() => null)])
      .then(([a, b]) => { if (a && a.items) INB = a; if (b && b.items) INL = b.items; inDot(); inRender(); });
  }
  inLoad(); setInterval(() => { if (!document.hidden) inLoad(); }, 20000);
  addEventListener('storage', e => { if (e.key === 'hypeInSeen') { inDot(); inRender(); } });
  // radio listeners and TV viewers right now, in the radio and TV dots
  function audLoad() { fetch('/api/audience').then(r => r.json()).then(d => {
    const put = (id, n, what) => { const el = h.querySelector(id); if (n == null) return; el.dataset.n = 1; el.textContent = n; el.dataset.what = what; };
    put('#stRadio', d.radio && d.radio.current, 'listeners'); put('#stTv', d.tv && d.tv.current, 'viewers');
    h.querySelector('#stRadio').title = 'Radio: ' + (d.radio ? d.radio.current + ' listening now' : '–'); h.querySelector('#stTv').title = 'TV: ' + (d.tv ? d.tv.current + ' watching now' : '–');
  }).catch(() => {}); }
  // the theme channels (Hype Latina, Hype Ambiente …): a dot each, in the station colour, with its listeners right now (MP3 + app / website);
  // grey = switched off, red = switched on but its radio engine is not running
  function chDots() { fetch('/api/channels', {cache: 'no-store'}).then(r => r.ok ? r.json() : null).then(d => { if (!d || !d.channels) return;
    const box_ = h.querySelector('#stChs');
    const html = d.channels.map(c => { const L_ = c.listeners || {}, n = L_.current ?? ((L_.mp3 || 0) + (L_.hls || 0)), st = !c.enabled ? 'off' : (!c.running || c.down) ? 'bad' : '';
      return `<span class="chip stch ${st}" data-ch="${c.id}" data-lb="${String(c.id).slice(0, 3).toUpperCase()}" style="background:${c.color};box-shadow:0 0 6px ${c.color}80" title="${c.name}: ${!c.enabled ? 'off' : st ? 'not running' : n + ' listening now'}">${c.enabled && !st ? n : st === 'bad' ? '!' : ''}</span>`; }).join('');
    if (box_.dataset.h !== html) { box_.dataset.h = html; box_.innerHTML = html; snapSave(); } }).catch(() => {}); }
  // the dots show exactly the window's numbers (the same /api/streams data): Hype Radio = its listeners now, each station its own
  function dotsPaint(d) {
    if (!d) return;
    const o = d.own || {}; if (o.current != null) { const el = h.querySelector('#stRadio'); el.dataset.n = 1; el.textContent = o.current; el.dataset.what = 'listeners'; el.title = 'Radio: ' + o.current + ' listening now'; }
    const t_ = d.own_tv || {}; if (t_.current != null) { const el = h.querySelector('#stTv'); el.dataset.n = 1; el.textContent = t_.current; el.dataset.what = 'viewers'; el.title = 'TV: ' + t_.current + ' watching now'; }
    if (!d.channels || !d.channels.length) return;
    const box_ = h.querySelector('#stChs');
    const html = d.channels.map(c => { const q = c.own || {}, n = q.current ?? 0, st = !c.enabled ? 'off' : !c.running ? 'bad' : '';
      return `<span class="chip stch ${st}" data-ch="${c.id}" data-lb="${String(c.id).slice(0, 3).toUpperCase()}" style="background:${c.color};box-shadow:0 0 6px ${c.color}80" title="${c.name}: ${!c.enabled ? 'off' : st ? 'not running' : n + ' listening now'}">${c.enabled && !st ? n : st === 'bad' ? '!' : ''}</span>`; }).join('');
    if (box_.dataset.h !== html) { box_.dataset.h = html; box_.innerHTML = html; snapSave(); }
  }
  function dotsLoad() { if (!box.hidden) return;      // (the open window loads the same data every 5 s and paints the dots too)
    fetch('/api/streams', {cache: 'no-store'}).then(r => r.ok ? r.json() : null).then(dotsPaint).catch(() => {}); }
  chDots(); setTimeout(dotsLoad, 300); setInterval(() => { if (!document.hidden) dotsLoad(); }, 3000);
  audLoad();      // (first paint; after that dotsLoad keeps the dots on the window's numbers)
  document.addEventListener('visibilitychange', () => { if (!document.hidden) dotsLoad(); });
  // ---- REC: start at once, stop with a second click (so it never stops by accident) ----
  const rb = h.querySelector('#hRec'); let REC = null, recAsk = 0;
  const fmtT = s => { s = Math.max(0, Math.floor(s)); const hh = Math.floor(s / 3600), mm = Math.floor(s % 3600 / 60), ss = s % 60; return (hh ? hh + ':' + String(mm).padStart(2, '0') : mm) + ':' + String(ss).padStart(2, '0'); };
  function recPaint() {
    const on = !!(REC && REC.since); rb.classList.toggle('on', on); rb.classList.toggle('ask', !on && false);
    if (recAsk && Date.now() < recAsk) { rb.classList.add('ask'); hT(rb.querySelector('b'), 'STOP?'); }
    else { rb.classList.remove('ask'); hT(rb.querySelector('b'), 'REC'); recAsk = 0; }      // 14 Dec: REC + its time (calm dark red, never like ON AIR)   // recording: the red button with only its time (keeps the header the same width)
    hT(h.querySelector('#hRecT'), on ? fmtT(Date.now() / 1000 - REC.since) : '');
    rb.title = on ? 'Recording since ' + new Date(REC.since * 1000).toTimeString().slice(0, 5) + ' – click twice to stop' : 'Record the TV output (Library → Recordings)';
  }
  function recLoad() { fetch('/api/live').then(r => r.json()).then(d => { REC = d.rec; LVH = d; recPaint(); livePaint(); }).catch(() => {}); }
  // ---- GO LIVE / END LIVE: always a second click (going live or ending by accident would be worse than one extra click) ----
  const lb = h.querySelector('#hLive'); let LVH = null, liveAsk = 0;
  const hTip = t => { if (typeof window.toast === 'function') return window.toast(t, 1);      // the page's own message, else a small one here
    let d = document.getElementById('hTipBox'); if (!d) { d = document.createElement('div'); d.id = 'hTipBox'; d.setAttribute('role', 'status');
      d.style.cssText = 'position:fixed;bottom:16px;left:50%;transform:translateX(-50%);background:#0F2B44;border:1px solid #23496B;color:#F2F6FA;padding:10px 16px;border-radius:12px;font:600 13px Inter,system-ui,sans-serif;z-index:99'; document.body.appendChild(d); }
    d.textContent = t; d.hidden = false; clearTimeout(hTip.t); hTip.t = setTimeout(() => { d.hidden = true; }, 3500); };
  function livePaint() {
    const on = !!(LVH && LVH.live), ask = liveAsk && Date.now() < liveAsk; if (!ask) liveAsk = 0;
    window.HYPE_LIVE = on; document.body.classList.toggle('onlive', on);      // (cue.js: CUE buttons + previews on the cue output)
    lb.classList.toggle('on', on); lb.classList.toggle('ask', !!ask); lb.classList.toggle('off', !on && !(LVH && LVH.studio_online));
    hT(lb.querySelector('b'), ask ? (on ? 'END LIVE?' : 'GO LIVE?') : (on ? '● ON AIR' : 'GO LIVE'));      // 14 Dec: live = a solid red ● ON AIR + the time
    hT(h.querySelector('#hLiveT'), on && LVH.live_since && !ask ? fmtT(Date.now() / 1000 - LVH.live_since) : '');
    notLive(on);
    lb.title = on ? 'You are LIVE – click twice to END LIVE (back to the automation)' : (LVH && !LVH.studio_online ? 'The studio is not connected – connect it on Broadcast first' : 'GO LIVE: your studio mix goes on air (click twice)');
  }
  // 5 Dec (an interview was done without GO LIVE – nothing on air, nothing recorded): your studio AND a guest are connected
  // for 45 s while you are not LIVE -> a red bar on every panel page + GO LIVE blinks + the tab title says so. "I'm testing"
  // hides it until the guests change (or 20 min).
  let nlSince = 0, nlMute = null; const nlTitle = document.title;
  function notLive(on) {
    const gs = Object.entries((LVH && LVH.guests) || {}).filter(([, g]) => g.online).map(([k]) => k).sort().join(','), now = Date.now();
    const cond = !on && LVH && LVH.studio_online && gs;
    if (!cond) nlSince = 0; else if (!nlSince) nlSince = now;
    if (nlMute && (nlMute.gs !== gs || now > nlMute.until)) nlMute = null;
    const show = !!(cond && now - nlSince > 45000 && !nlMute);
    let bar = document.getElementById('hNotLive');
    if (show && !bar) {
      bar = document.createElement('div'); bar.id = 'hNotLive'; bar.setAttribute('role', 'alert');
      bar.innerHTML = '<span>● You are NOT LIVE – your studio and a guest are connected, but nothing goes on air or is recorded.</span><button class="go">GO LIVE now</button><button class="no">I\'m testing</button>';
      bar.querySelector('.go').onclick = () => fetch('/api/live/on', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).then(r => r.json()).then(d => { LVH = d; REC = d.rec; livePaint(); recPaint(); if (window.hypeLiveChanged) hypeLiveChanged(d); });
      bar.querySelector('.no').onclick = () => { nlMute = {gs, until: Date.now() + 20 * 60000}; livePaint(); };
      document.body.appendChild(bar);
    }
    if (!show && bar) bar.remove();
    lb.classList.toggle('nag', show); document.title = show ? '● NOT LIVE – ' + nlTitle : nlTitle;
  }
  lb.onclick = () => {
    if (!(LVH && LVH.live) && !(LVH && LVH.studio_online)) { liveAsk = 0; hTip('Connect the studio first (Broadcast) – then you can go live'); return; }   // never live without the studio
    if (!(liveAsk && Date.now() < liveAsk)) { liveAsk = Date.now() + 3000; livePaint(); return; }
    const on = !!(LVH && LVH.live); liveAsk = 0;
    fetch('/api/live/' + (on ? 'off' : 'on'), {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).then(r => r.json()).then(d => { LVH = d; REC = d.rec; livePaint(); recPaint(); if (window.hypeLiveChanged) hypeLiveChanged(d); }).catch(() => {});
  };
  setInterval(livePaint, 1000);
  rb.onclick = () => {
    const on = !!(REC && REC.since);
    if (on && !(recAsk && Date.now() < recAsk)) { recAsk = Date.now() + 3000; recPaint(); return; }
    recAsk = 0;
    fetch('/api/live/' + (on ? 'rec_stop' : 'rec_start'), {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).then(r => r.json()).then(d => { REC = d.rec; recPaint(); }).catch(() => {});
  };
  // On Air and Broadcast already poll /api/live: they hand REC over (window.hypeRec), so no second poll here
  window.hypeRec = (rec, d) => { REC = rec; recPaint(); if (d) { LVH = d; livePaint(); } };
  recLoad(); if (!home && cur !== 'studio') setInterval(recLoad, 5000); setInterval(recPaint, 1000);
  addEventListener('keydown', e => { if (e.altKey && !e.ctrlKey && e.key >= '1' && e.key <= '9') { e.preventDefault(); location.href = P[+e.key - 1][0]; } });
  setInterval(() => { hT(h.querySelector('#clock'), hNow()); }, 250);
  if (home) return;                                                    // On Air updates all of this itself
  const q = s => h.querySelector(s); let S = null, skew = 0;
  const api = (p, body) => fetch('/api/' + p, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}).then(r => r.json());
  let MODE = 'onair'; try { MODE = localStorage.getItem('hypeMode') || 'onair'; } catch (e) {}
  function paint() {
    if (!S) return;
    q('#' + A).classList.toggle('on', !!S.auto); q('#' + M).classList.toggle('on', !S.auto);
    q('#stRadio').className = 'chip ' + (S.stopped ? (S.auto ? 'bad' : 'idle') : 'ok');   // 4 Dec: a STOP you pressed (MANUAL) = amber, not red
    q('#stTv').className = 'chip ' + (S.scene ? 'ok' : 'bad');      // (5 Dec: was swallowed by the comment above – the TV dot stayed grey on the other pages)
    q('#stClock').textContent = '◷ ' + (S.clock || 'no hour plan');
    const m = S.dj && S.dj.on ? 'dj' : MODE;
    h.querySelectorAll('.modes [data-mode]').forEach(b => b.classList.toggle('on', b.dataset.mode === m));
  }
  let stFails = 0;     // (red only after 3 missed answers in a row – see On Air)
  function load() { api('state').then(d => { stFails = 0; S = d; skew = Date.now() / 1000 - d.server_time; try { localStorage.setItem('hypeSkew', skew); } catch (e) {} try { paint(); } catch (e) { console.error('header: paint failed', e); } }).catch(() => { if (++stFails >= 3) { q('#stRadio').className = 'chip bad'; q('#stRadio').title = 'No answer from Studio (network?) – the radio itself may be fine'; } }); }
  load(); setInterval(load, 4000);
  // a new Hype Studio version was installed: offer a reload (never reloads by itself while you are working)
  let ver = null;
  const verCheck = () => fetch('/api/version', {cache: 'no-store'}).then(r => r.ok ? r.json() : null).then(d => {
    if (!d || !d.v) return; if (ver === null) { ver = d.v; return; }
    if (d.v !== ver && !document.getElementById('hUpd')) {
      const b = document.createElement('button'); b.id = 'hUpd'; b.textContent = '↻ Hype Studio was updated – click to reload';
      b.style.cssText = 'position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:9999;background:#FFE000;color:#061423;border:0;border-radius:12px;padding:11px 18px;font:800 14px Inter,system-ui,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.45);cursor:pointer';
      b.onclick = () => location.reload(); document.body.appendChild(b);
    } }).catch(() => {});
  verCheck(); setInterval(verCheck, 60000);
  q('#' + A).onclick = () => api('cmd/auto', {on: true}).then(load);
  q('#' + M).onclick = () => api('cmd/auto', {on: false}).then(load);
  h.querySelectorAll('.modes [data-mode]').forEach(b => b.onclick = () => {
    const m = b.dataset.mode, wasDj = S && S.dj && S.dj.on;
    try { localStorage.setItem('hypeMode', m); } catch (e) {}
    const go = () => { location.href = '/panel/'; };
    if (m === 'dj' && !wasDj) api('cmd/dj', {on: true}).then(go, go); else if (m !== 'dj' && wasDj) api('cmd/dj', {on: false}).then(go, go); else go();
  });
})();
