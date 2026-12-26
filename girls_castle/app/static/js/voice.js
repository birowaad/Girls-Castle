// Built-in voice room: WebRTC voice with optional small cameras, tuned for slow and unstable mobile networks.
// - Opus voice at ~24 kbit/s with forward error correction (survives packet loss) and silence suppression (DTX).
// - The server only relays the handshake; audio goes phone-to-phone or through a TURN relay.
// - Reconnects by itself after a network drop (also after the phone slept or the tab was in the background),
//   rebuilds a single connection that stays broken, and picks the microphone up again if the phone took it away
//   (an incoming phone call, a Bluetooth headset switching off).
// - Raised hands, the camera lock and the small interface other room scripts use (window.castleCall: room-record.js,
//   room-keep.js) are here too.
// - The host, trainers and staff run the microphones: they close one or all, and allow a member to talk. A microphone
//   they closed is switched off here, stays off until they allow it, and the others' browsers do not play it either,
//   so it works the same phone to phone and through the media server.
// - Cameras are off until she presses the button, small on purpose (320x240, ~12 frames/s), and are sent only to
//   members who want to see them. Each poll tells the server "my camera is on" and "I want to see video".
(function () {
  var box = document.querySelector("[data-voicebox]");
  if (!box) return;
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var base = box.dataset.base, L = JSON.parse(box.dataset.labels);
  var btnJoin = box.querySelector("[data-v-join]"), btnMute = box.querySelector("[data-v-mute]"),
      btnLeave = box.querySelector("[data-v-leave]"), btnSound = box.querySelector("[data-v-sound]"),
      status = box.querySelector("[data-v-status]"), list = box.querySelector("[data-v-list]"),
      meter = box.querySelector("[data-v-meter] span"), timeBox = box.querySelector("[data-v-time]");

  var me = null, sid = null, ice = [], bitrate = 24000, stream = null, muted = false, active = false;
  var peers = {};           // user id -> {pc, sid, name, muted, audio, polite, queue, candOut, timer, state}
  var lastSignal = 0, pollTimer = null, failures = 0, meterTimer = null, audioCtx = null;
  var mode = "mesh";                    // "sfu" = through the media server, "mesh" = phone to phone
  var pubPC = null, subPC = null, chain = Promise.resolve(), midStream = {}, rejoining = false, maxPeers = 8;
  var lastOk = 0;                       // time of the last answered poll
  var GAP_MS = 17000;                   // the server forgets a member after 20 s without a poll: rejoin before that bites
  var POLL_MS = 15000;                  // a poll without an answer for this long is dropped and sent again
  var micHeld = false;                  // the phone silenced the microphone (iPhone in the background, a phone call)
  var retryJoin = null;                 // while rejoining: try at once instead of waiting
  var STUCK_MS = 20000;                 // a phone-to-phone connection not working for this long is rebuilt from scratch
  var MIC = { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 };

  // cameras
  var btnCam = box.querySelector("[data-v-cam]"), btnView = box.querySelector("[data-v-view]"),
      tiles = box.querySelector("[data-v-tiles]"), camNote = box.querySelector("[data-v-camnote]");
  var CAM = { width: { ideal: 320 }, height: { ideal: 240 }, frameRate: { ideal: 12, max: 15 }, facingMode: "user" };
  var camTrack = null, camOk = false, maxCams = 0, videoBitrate = 150000, myTile = null;
  var btnLock = box.querySelector("[data-v-camlock]"), btnHand = box.querySelector("[data-v-hand]"),
      btnLockAll = box.querySelector("[data-v-lockall]"), hostBar = box.querySelector("[data-v-host]");
  var manage = box.dataset.manage === "true", hand = 0, handBusy = 0, last = null, extra = [];   // last = newest poll answer
  var camLocked = false;                                      // her own lock, remembered on this device
  try { camLocked = localStorage.getItem("gc-cam-lock") === "1"; } catch (e) {}
  function camAllowed() { return !camLocked && !(last && last.cam_allowed === false); }
  function emit(name, detail, cancelable) {
    return document.dispatchEvent(new CustomEvent(name, { detail: detail || {}, cancelable: !!cancelable }));
  }
  // microphones: blocked = the host closed hers
  var mics = box.dataset.mics === "true", blocked = false, micSending = 0, micSentAt = 0,
      micNote = box.querySelector("[data-v-micnote]"), btnMuteAll = box.querySelector("[data-v-muteall]"),
      btnOpenAll = box.querySelector("[data-v-openall]"), icons = box.querySelector("[data-v-icons]"), drawn = "";
  var camTr = null, camPending = null, camBusy = false;       // media-server mode: her camera's place in pubPC
  var UPLOAD_MAX = 400000;                                    // phone-to-phone: all copies of her camera together
  var link = navigator.connection || {};
  var viewOn = !(link.saveData || /2g|3g/.test(link.effectiveType || ""));   // slow network: voice only until she asks

  function say(text, isError) { status.textContent = text; status.className = "v-status muted" + (isError ? " v-error" : ""); }
  // The round buttons keep their picture: only the words change (the picture follows aria-pressed, css/room.css).
  function label(btn, text) { (btn.querySelector("[data-l]") || btn).textContent = text; }
  function layout(on) {
    ["lobby", "head", "bar"].forEach(function (k) { box.querySelector("[data-v-" + k + "]").hidden = k === "lobby" ? on : !on; });
    box.classList.toggle("is-live", on);
  }
  function post(path, body, keepalive) {
    return fetch(base + path, { method: "POST", credentials: "same-origin", keepalive: !!keepalive,
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(body || {}) });
  }

  // --- low-bandwidth audio: mono Opus with FEC + DTX + capped bitrate
  function tuneSdp(sdp) {
    var m = sdp.match(/a=rtpmap:(\d+) opus\/48000/i);
    if (!m) return sdp;
    var pt = m[1], extra = "useinbandfec=1;usedtx=1;stereo=0;maxaveragebitrate=" + bitrate;
    var re = new RegExp("a=fmtp:" + pt + " ([^\\r\\n]*)");
    if (re.test(sdp)) return sdp.replace(re, function (_, p) { return "a=fmtp:" + pt + " " + p.replace(/;?(useinbandfec|usedtx|stereo|maxaveragebitrate)=[^;]*/g, "") + ";" + extra; });
    return sdp.replace(m[0], m[0] + "\r\na=fmtp:" + pt + " " + extra);
  }
  function capSender(pc) {
    pc.getSenders().forEach(function (s) {
      if (!s.track || s.track.kind !== "audio" || !s.getParameters) return;
      var p = s.getParameters(); if (!p.encodings || !p.encodings.length) p.encodings = [{}];
      p.encodings[0].maxBitrate = bitrate;
      s.setParameters(p).catch(function () {});
    });
  }

  function send(peer, kind, payload) {
    return post("/signal", { sid: sid, to: peer.id, to_sid: peer.sid, kind: kind, payload: JSON.stringify(payload) })
      .catch(function () {});
  }

  // Screen readers hear who joins or leaves the call (aria-live, see a11y.js).
  var known = null;
  function announcePeers() {
    if (!active) { known = null; return; }
    var now = {};
    Object.keys(peers).forEach(function (id) { now[id] = peers[id].name; });
    if (known && window.castleAnnounce) {
      var msgs = [];
      Object.keys(now).forEach(function (id) { if (!known[id]) msgs.push(L.peer_joined.replace("{name}", now[id])); });
      Object.keys(known).forEach(function (id) { if (!now[id]) msgs.push(L.peer_left.replace("{name}", known[id])); });
      if (msgs.length) castleAnnounce(msgs.join(". "));
    }
    known = now;
  }

  // One member in the circle: her initial, her name and what she needs to know about the connection.
  function person(li, name, state, isMuted, off, net) {
    var n = document.createElement("span"), s = document.createElement("small");
    li.dataset.i = (name || "?").trim().charAt(0).toUpperCase();
    li.classList.toggle("is-muted", !!isMuted);
    li.appendChild(icons.content.querySelector(off ? ".is-off" : isMuted ? ".is-shut" : ".is-open").cloneNode(true));
    n.className = "v-name"; n.dir = "auto"; n.textContent = name; li.appendChild(n);
    if (net != null) li.appendChild(bars(net));
    if (state) { s.className = "v-state"; s.textContent = state; li.appendChild(s); }
  }

  function render() {
    announcePeers(); announceHands(); renderCams();
    Object.keys(peers).forEach(function (id) { hush(peers[id]); });
    var n = Object.keys(peers).length;
    if (active) say(n ? L.in_call.replace("{n}", n + 1) : L.alone);
    // Rebuilt only when something in it changed, so a button never disappears under a finger.
    var now = JSON.stringify([active, muted, blocked, hand, Object.keys(peers).map(function (id) {
      var p = peers[id]; return [id, p.name, p.state, p.muted, p.off, p.host, p.cam, p.hand, shownNet(p.net)];
    }), shownNet(myNet())]);
    if (now === drawn) return;
    drawn = now;
    // keep the keyboard on the button it was on
    var at = list.contains(document.activeElement) ? document.activeElement.dataset : {},
        focused = at.hand ? '[data-hand="' + at.hand + '"]' : at.mic ? '[data-mic="' + at.mic + '"]' : null;
    list.innerHTML = "";
    var mine = document.createElement("li"), queue = handQueue();
    mine.className = "v-peer v-ok";
    person(mine, L.you, blocked ? L.mic_off : muted ? L.muted : L.mic_open, muted, blocked, myNet());
    handBadge(mine, "me", queue);
    list.appendChild(mine);
    Object.keys(peers).sort(function (a, b) { return (peers[a].hand || Infinity) - (peers[b].hand || Infinity) || a - b; }).forEach(function (id) {
      var p = peers[id], li = document.createElement("li");
      var st = p.state === "failed" ? L.weak : L.connecting, mic = p.off ? L.mic_off : p.muted ? L.muted : L.mic_open;
      li.className = "v-peer " + (p.state === "connected" ? "v-ok" : "v-wait");
      person(li, p.name, (p.state === "connected" ? "" : st + " · ") + mic + (p.cam ? " · " + L.cam_on : ""), p.muted, p.off, p.net);
      handBadge(li, id, queue);
      if (mics && !p.host) micButton(li, p);
      list.appendChild(li);
    });
    if (focused) { var again = list.querySelector(focused); if (again) again.focus(); }
    if (btnOpenAll) btnOpenAll.disabled = !(last && last.mics_locked) && !Object.keys(peers).some(function (id) { return peers[id].off; });
  }

  // ------------------------------------------------------------------ quick reactions, and new comments, over the call
  var reactBar = box.querySelector("[data-v-react]"), floats = box.querySelector("[data-v-float]"), seenReact = {};
  function float(cls, big, who, text) {
    var f = document.createElement("span"), n = document.createElement("b");
    f.className = cls; f.dir = "auto";
    if (big) { var e = document.createElement("i"); e.textContent = big; f.appendChild(e); }
    n.textContent = who; f.appendChild(n);
    if (text) f.appendChild(document.createTextNode(" " + (text.length > 90 ? text.slice(0, 90) + "…" : text)));
    f.style.setProperty("--x", big ? Math.round(Math.random() * 60 - 30) + "%" : "0%");
    floats.appendChild(f);
    while (floats.children.length > 6) floats.firstChild.remove();
    setTimeout(function () { f.classList.add("is-out"); }, 4000);
    setTimeout(function () { f.remove(); }, 4600);
  }
  function showReact(code, who, mine) {
    var b = reactBar.querySelector('[data-react="' + code + '"]');
    if (!b) return;
    float("v-pop", b.textContent, who);
    emit("castle:react", { emoji: b.textContent, name: who });
    if (!mine && window.castleAnnounce) castleAnnounce(L.react_by.replace("{name}", who).replace("{what}", b.title));
  }
  function readReacts(list) {
    list.forEach(function (info) {
      var r = info.react;
      if (r && r[1] > (seenReact[info.id] || 0)) { seenReact[info.id] = r[1]; showReact(r[0], info.name); }
    });
  }
  // The 😊 button opens the row of reactions right above the call buttons; it stays open until she closes it.
  var btnReacts = box.querySelector("[data-v-reacts]");
  function openReacts(on) { reactBar.hidden = !on; btnReacts.setAttribute("aria-expanded", on ? "true" : "false"); }
  btnReacts.addEventListener("click", function () { openReacts(reactBar.hidden); });
  reactBar.addEventListener("keydown", function (e) { if (e.key === "Escape") { openReacts(false); btnReacts.focus(); } });
  reactBar.addEventListener("click", function (e) {
    var b = e.target.closest("button");
    if (!b || !active || reactBar.classList.contains("is-wait")) return;
    reactBar.classList.add("is-wait");                     // one at a time: a short rest between two
    setTimeout(function () { reactBar.classList.remove("is-wait"); }, 1200);
    post("/react", { sid: sid, e: b.dataset.react }).then(function (r) {
      if (r.ok) showReact(b.dataset.react, L.you, true);
      else if (r.status === 403) document.dispatchEvent(new CustomEvent("castle:chat-poll"));      // the chat says why
    }).catch(function () {});
  });
  document.addEventListener("castle:chat", function (e) {
    if (active && e.detail.last) float("v-say", "", e.detail.last.user + ":", e.detail.last.body);
  });

  // ------------------------------------------------------------------ how good each connection is
  // Each browser measures its own connection (delay, lost packets, unsteady arrival, and how long the server takes to
  // answer) and sends one number, 0-100, with the poll. Everyone sees three bars; whoever runs the room, and she
  // herself, also sees the number.
  var net = null, netTimer = null, netOld = {}, pollMs = 0, weakFor = 0, netQuiet = false, netBox = box.querySelector("[data-v-netnote]"),
      netCam = box.querySelector("[data-n-cam]"), netView = box.querySelector("[data-n-view]"), NET_MS = 4000;
  function level(n) { return n >= 70 ? "good" : n >= 40 ? "fair" : "weak"; }
  function myNet() { return failures ? 10 : net; }                 // the server does not answer: she is nearly offline
  function shownNet(n) { return n == null ? null : mics ? Math.round(n / 5) * 5 : level(n); }
  function bars(n) {
    var w = document.createElement("span"), i = document.createElement("span"), l = level(n), pct = Math.round(n / 5) * 5 + "%";
    w.className = "v-net is-" + l; w.title = L["net_" + l] + (mics ? " " + pct : "");
    i.className = "v-bars"; i.setAttribute("aria-hidden", "true");
    for (var k = 0; k < 3; k++) i.appendChild(document.createElement("i"));
    w.appendChild(i);
    if (mics) { var t = document.createElement("bdi"); t.textContent = pct; t.setAttribute("aria-hidden", "true"); w.appendChild(t); }
    var r = document.createElement("span"); r.className = "sr-only"; r.textContent = w.title; w.appendChild(r);
    return w;
  }
  // One connection since the last look: a score, or null when too little was sent to judge.
  function score(key, pc) {
    return pc.getStats().then(function (all) {
      var rtt = null, got = 0, lost = 0, jitter = 0, far = 0;
      all.forEach(function (r) {
        if (r.type === "candidate-pair" && r.state === "succeeded" && r.nominated && r.currentRoundTripTime != null) rtt = r.currentRoundTripTime * 1000;
        if (r.type === "inbound-rtp" && r.kind === "audio") { got += r.packetsReceived || 0; lost += r.packetsLost || 0; jitter = Math.max(jitter, (r.jitter || 0) * 1000); }
        if (r.type === "remote-inbound-rtp" && r.kind === "audio") far = Math.max(far, r.fractionLost || 0);
      });
      if (rtt === null) return null;
      var old = netOld[key], dg = 0, dl = 0;
      if (!old || old.pc !== pc || got < old.got) old = netOld[key] = { pc: pc, got: got, lost: lost, share: 0 };
      dg = got - old.got; dl = Math.max(0, lost - old.lost);
      // silence sends almost nothing: wait until there are enough packets to speak of a share
      if (dg + dl >= 40) { old.share = dl / (dg + dl); old.got = got; old.lost = lost; }
      return 100 - Math.min(70, Math.max(old.share, far) * 400) - Math.min(40, Math.max(0, rtt - 150) / 10) - Math.min(20, Math.max(0, jitter - 30) / 2);
    }).catch(function () { return null; });
  }
  function measure() {
    if (!active) return;
    var pcs = mode === "sfu" ? [["pub", pubPC], ["sub", subPC]] : Object.keys(peers).map(function (id) { return [id, peers[id].pc]; });
    Promise.all(pcs.filter(function (x) { return x[1] && x[1].connectionState === "connected"; }).map(function (x) { return score(x[0], x[1]); }))
      .then(function (list) {
        if (!active) return;
        list = list.filter(function (x) { return x !== null; });
        // Phone to phone, one bad connection may be the other member's: her own is at least as good as her best one.
        // Through the media server both are hers, so the worse one counts.
        var now = list.length ? Math[mode === "sfu" ? "min" : "max"].apply(null, list) : pollMs ? 100 : null;
        if (now === null) return;
        now = Math.max(5, now - Math.min(40, Math.max(0, pollMs - 800) / 50));
        net = Math.round(net === null ? now : (net + now) / 2);
        weakFor = myNet() < 40 ? weakFor + 1 : 0;
        if (net >= 70) netQuiet = false;
        netNote(); render();
      });
  }
  // A kind word to her alone, once it has been weak for a while, with what helps right now.
  function netNote() {
    var others = Object.keys(peers).some(function (id) { return peers[id].cam; });
    netCam.hidden = !camTrack; netView.hidden = !(others && viewOn);
    if (weakFor >= 3 && !netQuiet) netBox.hidden = false;
    else if (net === null || net >= 55) netBox.hidden = true;
  }
  netBox.querySelector("[data-n-ok]").addEventListener("click", function () { netQuiet = true; netBox.hidden = true; });
  netCam.addEventListener("click", function () { if (camTrack) camStop(); netNote(); });
  netView.addEventListener("click", function () { if (viewOn) btnView.click(); netNote(); });
  function netStart() { netStop(); netTimer = setInterval(measure, NET_MS); }
  function netStop() { clearInterval(netTimer); net = null; netOld = {}; pollMs = 0; weakFor = 0; netQuiet = false; netBox.hidden = true; }

  // ------------------------------------------------------------------ microphones run by the host
  function hush(p) { if (p.audio) p.audio.muted = !!p.off; }
  function micButton(li, p) {
    var b = document.createElement("button");
    b.type = "button"; b.dataset.mic = p.id; b.className = "v-mic-btn" + (p.off ? " is-allow" : "");
    b.textContent = p.off ? L.mic_allow : L.mic_close;
    b.setAttribute("aria-label", (p.off ? L.mic_allow_t : L.mic_close_t).replace("{name}", p.name));
    b.addEventListener("click", function () {
      var allow = !!p.off;
      setMics({ user: p.id, allow: allow }, function () { p.off = !allow; if (allow) p.hand = 0; else p.muted = true; });
    });
    li.appendChild(b);
  }
  function setMics(body, apply) {
    micSending++;
    var said = body.user ? "" : body.allow ? L.mics_done_on : L.mics_done_off;
    return post("/mics", body).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      apply(); camSay(""); if (said && window.castleAnnounce) castleAnnounce(said, true);
    }).catch(function () { camSay(L.mics_failed); })
      .then(function () { micSending--; micSentAt = Date.now(); render(); if (active) poll(); });
  }
  function setAll(allow) {
    btnMuteAll.disabled = btnOpenAll.disabled = true;
    setMics({ allow: allow }, function () {
      if (last) last.mics_locked = !allow;
      Object.keys(peers).forEach(function (id) { var p = peers[id]; if (!p.host) { p.off = !allow; if (!allow) p.muted = true; } });
    }).then(function () { btnMuteAll.disabled = false; drawn = ""; render(); });
  }
  function micSay(text, loud) {
    micNote.textContent = text || ""; micNote.hidden = !text;
    if (loud && text && window.castleAnnounce) castleAnnounce(text, true);
  }
  function setMuted(want) {
    muted = want;
    if (stream) stream.getAudioTracks().forEach(function (t) { t.enabled = !muted; });
    micLabel();
  }
  function micLabel() {
    label(btnMute, blocked ? L.mic_off_btn : muted ? L.unmute : L.mute);
    btnMute.setAttribute("aria-pressed", muted ? "true" : "false");
  }
  // The host's decision about her own microphone. turn = she had raised her hand and the host gave her the word:
  // then it opens by itself. Otherwise she opens it when she is ready.
  function micRule(ok, turn) {
    if (blocked === !ok) return;
    blocked = !ok;
    if (blocked) setMuted(true); else if (turn) setMuted(false); else micLabel();
    handLabel();
    micSay(blocked ? L.mic_off_note : turn ? L.mic_turn_note : L.mic_ok_note, true);
  }

  // ------------------------------------------------------------------ raised hands (first raised speaks first)
  function handQueue() {
    var q = Object.keys(peers).filter(function (id) { return peers[id].hand; }).map(function (id) { return { id: id, at: peers[id].hand }; });
    if (hand) q.push({ id: "me", at: hand });
    return q.sort(function (a, b) { return a.at - b.at; }).map(function (x) { return x.id; });
  }
  function handBadge(li, id, queue) {
    var n = queue.indexOf(id) + 1;
    if (!n) return;
    li.classList.add("v-hand");
    var can = manage && id !== "me", b = document.createElement(can ? "button" : "span");
    b.className = "v-hand-badge"; b.textContent = "✋ " + n;
    if (can) {
      b.type = "button"; b.dataset.hand = id; b.title = L.hand_lower.replace("{name}", peers[id].name);
      b.setAttribute("aria-label", b.title);
      b.addEventListener("click", function () { peers[id].hand = 0; post("/hand", { sid: sid, user: +id, up: false }).catch(function () {}); render(); });
    } else b.setAttribute("aria-label", L.hand_n.replace("{n}", n));
    li.appendChild(b);
  }
  var knownHands = {};
  function announceHands() {
    var now = {};
    Object.keys(peers).forEach(function (id) {
      if (!peers[id].hand) return;
      now[id] = true;
      if (!knownHands[id] && active && window.castleAnnounce) castleAnnounce(L.hand_up.replace("{name}", peers[id].name), manage);
    });
    knownHands = now;
  }
  function handText() { return hand ? L.hand_down : blocked ? L.hand_ask : L.hand_raise; }
  function handLabel() {
    label(btnHand, handText());
    btnHand.setAttribute("aria-pressed", hand ? "true" : "false");
  }
  function setHand(up) {
    if (!active) return;
    hand = up ? Date.now() : 0; handLabel(); render();
    var turn = ++handBusy;                 // answers to polls sent before this click are out of date
    post("/hand", { sid: sid, up: up }).then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (d && turn === handBusy) { hand = d.hand; handLabel(); } }).catch(function () {})
      .then(function () { if (turn === handBusy) handBusy = 0; render(); });
  }

  function closePeer(id) {
    var p = peers[id]; if (!p) return;
    clearTimeout(p.timer);
    try { p.pc.close(); } catch (e) {}
    if (p.audio) p.audio.remove();
    dropTile(p);
    delete peers[id];
  }

  // ------------------------------------------------------------------ cameras
  // VP8 / H.264 only: every phone has them, and the handshake stays short.
  function preferCodecs(tr) {
    try {
      var c = RTCRtpReceiver.getCapabilities("video").codecs.filter(function (x) { return /\/(vp8|h264|rtx)$/i.test(x.mimeType); });
      if (c.length) tr.setCodecPreferences(c);
    } catch (e) {}
  }
  function capVideo(sender, max) {
    if (!sender.track || !sender.getParameters) return;
    var p = sender.getParameters(); if (!p.encodings || !p.encodings.length) return;
    if (p.encodings[0].maxBitrate === max) return;
    p.encodings[0].maxBitrate = max; p.encodings[0].maxFramerate = 15; p.degradationPreference = "maintain-resolution";
    sender.setParameters(p).catch(function () {});
  }
  // Phone to phone: her camera goes only to the members who want video, and the copies share UPLOAD_MAX.
  function meshCam() {
    var on = camOk && camTrack, n = 0;
    Object.keys(peers).forEach(function (id) { if (peers[id].view) n++; });
    var max = Math.max(60000, Math.min(videoBitrate, Math.round(UPLOAD_MAX / Math.max(n, 1))));
    Object.keys(peers).forEach(function (id) {
      var p = peers[id]; if (!p.vtr) return;
      var want = on && p.view ? camTrack : null, s = p.vtr.sender;
      if (s.track !== want) s.replaceTrack(want).then(function () { capVideo(s, max); }).catch(function () {});
      else capVideo(s, max);
    });
  }
  function tile(name, stream, mirror) {
    var f = document.createElement("figure"), v = document.createElement("video"), c = document.createElement("figcaption");
    f.className = "v-tile" + (mirror ? " v-me" : "");
    v.muted = true; v.autoplay = true; v.playsInline = true; v.setAttribute("muted", ""); v.setAttribute("playsinline", "");
    v.srcObject = stream; c.textContent = name; c.dir = "auto";
    f.appendChild(v); f.appendChild(c); tiles.appendChild(f);
    v.play().catch(function () {});
    return f;
  }
  function dropTile(p) { if (p.tile) { p.tile.querySelector("video").srcObject = null; p.tile.remove(); p.tile = null; } }
  function renderCams() {
    var others = 0, shown = 0;
    Object.keys(peers).forEach(function (id) {
      var p = peers[id], st = p.cam && viewOn ? videoOf(p) : null;
      if (p.cam) others++;
      if (!st) { dropTile(p); return; }
      if (p.tile && p.tile.querySelector("video").srcObject !== st) dropTile(p);
      if (!p.tile) p.tile = tile(p.name, st);
      shown++;
    });
    var opened = camTrack && !myTile;
    if (opened) myTile = tile(L.you, new MediaStream([camTrack]), true);
    if (!camTrack && myTile) { dropTile({ tile: myTile }); myTile = null; }
    tiles.hidden = !(shown || myTile);
    if (opened && window.castleFront) castleFront();        // she sees herself and the buttons at once (room.js)
    btnView.hidden = !active || !others;
    btnView.textContent = viewOn ? L.view_off : L.view_on.replace("{n}", others);
    btnView.setAttribute("aria-pressed", viewOn ? "true" : "false");
  }
  function videoOf(p) { return mode === "sfu" ? (p.vmid != null ? videoMid(p) : null) : p.vstream; }
  function videoMid(p) {
    if (p.vstream || !subPC) return p.vstream;
    var tr = subPC.getTransceivers().filter(function (t) { return t.mid === p.vmid; })[0];
    if (tr) p.vstream = new MediaStream([tr.receiver.track]);
    return p.vstream;
  }
  function camLabel() {
    label(btnCam, camTrack ? L.cam_stop : L.cam_start);
    btnCam.setAttribute("aria-pressed", camTrack ? "true" : "false");
    btnCam.disabled = !camAllowed();
    btnLock.hidden = btnCam.hidden;
    label(btnLock, camLocked ? L.camlock_off : L.camlock_on);
    btnLock.setAttribute("aria-pressed", camLocked ? "true" : "false");
    var all = !!(last && last.cams_locked);
    btnLockAll.hidden = btnCam.hidden;
    label(btnLockAll, all ? L.lockall_off : L.lockall_on);
    btnLockAll.setAttribute("aria-pressed", all ? "true" : "false");
  }
  function camSay(text) { camNote.textContent = text || ""; camNote.hidden = !text; }
  function camStart() {
    if (!camAllowed()) return;
    btnCam.disabled = true; camSay("");
    navigator.mediaDevices.getUserMedia({ video: CAM, audio: false }).then(function (s) {
      btnCam.disabled = false;
      if (!active || !camAllowed()) { s.getTracks().forEach(function (t) { t.stop(); }); return; }
      camTrack = s.getVideoTracks()[0];
      camTrack.addEventListener("ended", function () { if (camTrack === this) camStop(); });   // another app took it
      camLabel(); render(); poll();          // the server says whether there is room for one more camera
    }, function (e) {
      btnCam.disabled = false;
      var n = e && e.name;
      camSay(n === "NotFoundError" ? L.cam_none : n === "NotReadableError" || n === "AbortError" ? L.cam_busy : L.cam_denied);
    });
  }
  function camStop(message) {
    if (camTrack) { var t = camTrack; camTrack = null; t.stop(); }
    camOk = false; camLabel(); camSay(message); syncCam(); renderCams();
    if (active) poll();
  }
  function syncCam() { if (mode === "sfu") sfuCam(); else meshCam(); }

  function makePeer(info) {
    var pc = new RTCPeerConnection({ iceServers: ice, bundlePolicy: "max-bundle" });
    var p = { id: info.id, sid: info.sid, name: info.name, muted: info.muted, off: info.off, host: info.host, net: info.net,
              cam: info.cam, view: info.view, hand: info.hand, pc: pc,
              initiator: me < info.id, queue: [], candOut: [], state: "new", since: Date.now(), resetAt: info.resetAt || 0 };
    peers[info.id] = p;
    stream.getAudioTracks().forEach(function (t) { pc.addTrack(t, stream); });
    // An empty place for video from the start: turning a camera on later needs no new handshake.
    if (p.initiator && maxCams) { p.vtr = pc.addTransceiver("video", { direction: "sendrecv" }); preferCodecs(p.vtr); }
    pc.onicecandidate = function (e) {
      if (!e.candidate) return;
      p.candOut.push(e.candidate.toJSON ? e.candidate.toJSON() : e.candidate);
      if (!p.flush) p.flush = setTimeout(function () {  // batch candidates: fewer requests on slow networks
        var c = p.candOut; p.candOut = []; p.flush = null; send(p, "ice", c);
      }, 250);
    };
    pc.ontrack = function (e) {
      if (e.track.kind === "video") { p.vstream = new MediaStream([e.track]); render(); return; }
      if (!p.audio) {
        p.audio = document.createElement("audio");
        p.audio.autoplay = true; p.audio.setAttribute("playsinline", "");
        box.appendChild(p.audio);
      }
      hush(p);
      p.audio.srcObject = e.streams[0] || new MediaStream([e.track]);
      p.audio.play().catch(function () { btnSound.hidden = false; });  // iPhone may need one more tap
    };
    pc.onconnectionstatechange = function () {
      var s = pc.connectionState;
      p.state = s === "connected" ? "connected" : (s === "failed" ? "failed" : p.state === "connected" && s === "disconnected" ? "connecting" : p.state);
      if (s === "connected") { capSender(pc); p.since = 0; meshCam(); }      // since = when it stopped working (0 = working)
      else if (!p.since) p.since = Date.now();
      clearTimeout(p.timer);
      if ((s === "failed" || s === "disconnected") && p.initiator) {
        p.timer = setTimeout(function () { offer(p, true); }, s === "failed" ? 500 : 4000);  // repair the path
      }
      render();
    };
    if (p.initiator) offer(p, false);
    return p;
  }

  function offer(p, restart) {
    if (!peers[p.id] || p.pc.signalingState === "closed") return;
    p.pc.createOffer(restart ? { iceRestart: true } : {}).then(function (o) {
      o = { type: o.type, sdp: tuneSdp(o.sdp) };
      return p.pc.setLocalDescription(o).then(function () { return send(p, "offer", o); });
    }).catch(function () {});
  }

  function onSignal(s) {
    var p = peers[s.from], data;
    try { data = JSON.parse(s.payload); } catch (e) { return; }
    if (s.kind === "bye") { closePeer(s.from); render(); return; }
    if (!p || p.sid !== s.sid) return;  // from an old session of that member
    if (s.kind === "reset") {           // the other side asks to start this connection again from zero
      var fresh = rebuild(p);
      if (!fresh.initiator) send(fresh, "reset", {});   // ...and the initiator answers with a fresh offer
      render(); return;
    }
    var pc = p.pc;
    if (s.kind === "offer") {
      if (pc.signalingState !== "stable" && p.initiator) return;  // simultaneous offers: initiator's offer wins
      var ready = pc.signalingState !== "stable" ? pc.setLocalDescription({ type: "rollback" }) : Promise.resolve();
      ready.then(function () { return pc.setRemoteDescription(data); })
        .then(function () {
          flushQueue(p);
          if (!p.vtr && maxCams) {        // take the video place the other side offered
            p.vtr = pc.getTransceivers().filter(function (t) { return t.receiver.track.kind === "video"; })[0] || null;
            if (p.vtr) p.vtr.direction = "sendrecv";
          }
          return pc.createAnswer();
        })
        .then(function (a) { a = { type: a.type, sdp: tuneSdp(a.sdp) }; return pc.setLocalDescription(a).then(function () { send(p, "answer", a); }); })
        .catch(function () {});
    } else if (s.kind === "answer") {
      if (pc.signalingState === "have-local-offer") pc.setRemoteDescription(data).then(function () { flushQueue(p); }).catch(function () {});
    } else if (s.kind === "ice") {
      (Array.isArray(data) ? data : [data]).forEach(function (c) {
        if (pc.remoteDescription) pc.addIceCandidate(c).catch(function () {}); else p.queue.push(c);
      });
    }
  }
  // A connection that keeps failing (after the ICE restarts above) is closed and made again, on both sides:
  // a fresh connection also gets fresh relay (TURN) credentials and a new path.
  function rebuild(p) {
    var info = { id: p.id, sid: p.sid, name: p.name, muted: p.muted, off: p.off, host: p.host, net: p.net, cam: p.cam, view: p.view, hand: p.hand, resetAt: Date.now() };
    closePeer(p.id);
    return makePeer(info);
  }
  function checkStuck() {
    var now = Date.now();
    Object.keys(peers).forEach(function (id) {
      var p = peers[id];
      if (!p.pc || !p.since || p.state === "connected" || now - p.since < STUCK_MS || now - p.resetAt < STUCK_MS) return;
      p.resetAt = now;
      if (p.initiator) send(p, "reset", {});          // she rebuilds, then asks us to offer again
      else send(rebuild(p), "reset", {});
    });
  }
  function flushQueue(p) { var q = p.queue; p.queue = []; q.forEach(function (c) { p.pc.addIceCandidate(c).catch(function () {}); }); }

  function schedule() {
    clearTimeout(pollTimer);
    if (!active) return;
    var settling = Object.keys(peers).some(function (id) { return peers[id].state !== "connected"; });
    var delay = failures ? Math.min(2000 * failures, 10000) : (settling ? 1000 : (document.hidden ? 4000 : 2500));
    pollTimer = setTimeout(poll, delay);
  }

  function poll() {
    if (!active || rejoining) return;
    clearTimeout(pollTimer);
    // a request that hangs (the network changed while the phone slept) must not hold the call: give up and ask again
    var abort = window.AbortController ? new AbortController() : null, giveUp = abort && setTimeout(function () { abort.abort(); }, POLL_MS);
    var sentAt = Date.now(), askedSid = sid, askedCam = camTrack, askedHand = handBusy;
    fetch(base + "/poll?sid=" + sid + "&after=" + lastSignal + "&muted=" + (muted || micHeld ? 1 : 0) +
          "&cam=" + (camTrack ? 1 : 0) + "&view=" + (viewOn && maxCams ? 1 : 0) + (net === null ? "" : "&net=" + net) +
          extra.map(function (f) { return f(); }).join(""), { credentials: "same-origin", signal: abort ? abort.signal : undefined })
      .then(function (r) {
        if (askedSid !== sid || rejoining) return null;   // an older request, from before she rejoined
        if (r.status === 403) { stop(L.closed); return null; }
        if (r.status === 409) {
          // "replaced" = she opened the call in another tab or phone (that one carries on).
          // Otherwise the server forgot this connection (long drop, phone asleep): join again by herself.
          return r.json().catch(function () { return {}; }).then(function (d) {
            if (d && d.error === "replaced") stop(L.replaced); else rejoin();
            return null;
          });
        }
        if (!r.ok) throw new Error(r.status);
        return r.json();
      })
      .then(function (d) {
        if (!d || !active) return;
        if (failures) { failures = 0; }
        var gap = lastOk && sentAt - lastOk > GAP_MS;
        lastOk = Date.now();
        pollMs = pollMs ? (pollMs + lastOk - sentAt) / 2 : lastOk - sentAt;
        // After a long silence the others have already dropped her and will connect to her again from zero, so
        // the old connections on this side cannot recover: start over with a new session (everyone rebuilds).
        if (gap && Object.keys(peers).length) { rejoin(); return; }
        showTalk(d.talk_seconds || 0, d.peers.length);
        readReacts(d.peers);
        var wasAllowed = !last || last.cam_allowed !== false;
        // An answer from before the host's last press on a microphone button would undo it on her screen for a moment.
        if (micSending || sentAt < micSentAt) {
          if (last) d.mics_locked = last.mics_locked;
          d.peers.forEach(function (info) { var p = peers[info.id]; if (p) { info.off = p.off; info.muted = info.muted || p.off; } });
        }
        last = d;
        micRule(d.mic_allowed !== false, !!hand && !d.hand && !askedHand && !handBusy);
        if (!askedHand && !handBusy) { hand = d.hand; handLabel(); }
        camLabel();
        if (!d.cam_allowed && wasAllowed) { if (camTrack) camStop(L.cams_locked); else camSay(L.cams_locked); }
        else if (d.cam_allowed && !wasAllowed) camSay("");
        if (camTrack && askedCam === camTrack) {
          if (d.cam) camOk = true; else { camStop(L.cam_full.replace("{n}", maxCams)); }
        }
        if (mode === "sfu") { sfuSync(d.peers); sfuCam(); render(); return; }
        var seen = {};
        d.peers.forEach(function (info) {
          seen[info.id] = true;
          var p = peers[info.id];
          if (p && p.sid !== info.sid) { closePeer(info.id); p = null; }  // she rejoined: start fresh
          if (!p) makePeer(info); else { p.muted = info.muted; p.off = info.off; p.host = info.host; p.net = info.net; p.cam = info.cam; p.view = info.view; p.hand = info.hand; }
        });
        Object.keys(peers).forEach(function (id) { if (!seen[id]) closePeer(id); });
        d.signals.forEach(function (s) { lastSignal = Math.max(lastSignal, s.id); onSignal(s); });
        checkStuck(); meshCam();
        render();
      })
      .then(function () { if (active && last) emit("castle:call", last); })
      .catch(function () { if (active && !rejoining) { failures++; render(); say(L.reconnecting, true); } })
      .then(function () { clearTimeout(giveUp); if (!rejoining) schedule(); });
  }

  // Her practice time in this session, earlier visits included (counted on the server while someone else is here; added to her profile).
  function showTalk(sec, others) {
    if (!timeBox) return;
    var m = Math.floor(sec / 60), h = Math.floor(m / 60);
    var txt = (h ? h + ":" + ("0" + (m % 60)).slice(-2) : m + ":" + ("0" + (sec % 60)).slice(-2));
    timeBox.textContent = others || sec ? (others ? L.talk_time : L.talk_paused).replace("{time}", txt) : L.talk_wait;
    timeBox.hidden = false;
  }

  function startMeter() {
    try {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      if (audioCtx.state === "suspended" && audioCtx.resume) audioCtx.resume().catch(function () {});
      var an = audioCtx.createAnalyser(); an.fftSize = 256;
      audioCtx.createMediaStreamSource(stream).connect(an);
      var buf = new Uint8Array(an.fftSize);
      meterTimer = setInterval(function () {
        an.getByteTimeDomainData(buf);
        var peak = 0; for (var i = 0; i < buf.length; i++) peak = Math.max(peak, Math.abs(buf[i] - 128));
        var level = muted ? 0 : Math.min(100, peak * 1.6);
        meter.style.width = level + "%";
        btnMute.style.setProperty("--lvl", level / 100);        // the soft ring around the microphone button
      }, 200);
    } catch (e) {}
  }

  function join() {
    if (!window.RTCPeerConnection || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      say(L.unsupported, true); return;
    }
    emit("castle:mic-wanted");                // the microphone test lets go of it first
    btnJoin.disabled = true; say(L.mic_ask);
    getMic()
      .then(function (s) {
        stream = s; watchTrack(s.getAudioTracks()[0]); say(L.joining);
        return post("/join", {}).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); });
      })
      .then(function (res) {
        if (!res) return;
        if (!res.ok) { stopTracks(); btnJoin.disabled = false; say(res.d && res.d.error === "full" ? L.full.replace(/\d+/, res.d.max || "") : L.error, true); return; }
        var d = res.d;
        me = d.me; sid = d.sid; ice = d.ice; bitrate = d.bitrate || bitrate; active = true; failures = 0; lastSignal = 0; lastOk = Date.now();
        mode = d.mode || "mesh"; maxPeers = d.max || maxPeers;
        maxCams = d.max_cams || 0; videoBitrate = d.video_bitrate || videoBitrate; btnCam.hidden = !maxCams; camLabel();
        last = null; hand = 0; btnHand.hidden = false; handLabel(); hostBar.hidden = !manage; camLabel();
        micRule(d.mic_allowed !== false, false);      // before anything is sent: the room may be muted
        emit("castle:call-start");
        btnJoin.hidden = true; btnMute.hidden = false; btnLeave.hidden = false; layout(true); box.querySelector("[data-v-meter]").hidden = false;
        startMeter(); netStart(); render();
        if (mode === "sfu") return sfuStart(d.peers).then(schedule, function () { rejoin(); });
        d.peers.forEach(makePeer);
        schedule();
      })
      .catch(function (e) {
        stopTracks(); btnJoin.disabled = false;
        say(micError(e), true);
        if (e && e.name) emit("castle:mic-error", { error: e });     // mic-check.js opens the steps for her browser
      });
  }

  // Microphone with echo cancellation, noise suppression and automatic volume. Some phones refuse one of these
  // settings: then ask again for a plain microphone instead of failing.
  function getMic() {
    return navigator.mediaDevices.getUserMedia({ audio: MIC, video: false }).catch(function (e) {
      if (e && (e.name === "OverconstrainedError" || e.name === "TypeError")) return navigator.mediaDevices.getUserMedia({ audio: true, video: false });
      throw e;
    });
  }
  function micError(e) {
    var n = e && e.name;
    if (n === "NotAllowedError" || n === "SecurityError") return L.mic_denied;
    if (n === "NotFoundError") return L.no_mic;
    if (n === "NotReadableError" || n === "AbortError") return L.mic_busy || L.error;   // another app (a phone or WhatsApp call) holds it
    return L.error;
  }
  // The phone can take the microphone away mid-call (an incoming call, a headset switching off): the track ends
  // and she would go silent without knowing. Take the microphone again and put it into every connection.
  function watchTrack(t) {
    micHeld = false;
    if (!t) return;
    t.addEventListener("ended", function () { if (active) setTimeout(reacquire, 800); });
    // The phone can also silence it without ending it. Then the others see her as muted, and when she is back
    // and it does not open by itself, it is taken again (micBack).
    var held = function () {
      if (!active || !stream || stream.getAudioTracks()[0] !== t) return;
      micHeld = t.muted; emit("castle:mic-held", { held: micHeld });
      if (micHeld && !document.hidden) setTimeout(micBack, 3000);
      poll();
    };
    t.addEventListener("mute", held); t.addEventListener("unmute", held);
  }
  function micBack() {
    if (!active || document.hidden || !stream) return;
    var t = stream.getAudioTracks()[0];
    if (!t || t.readyState === "ended" || (micHeld && t.muted)) reacquire();
  }
  var taking = false;
  function reacquire() {
    if (!active || taking) return;
    taking = true;
    getMic().then(function (s) {
      taking = false;
      if (!active) { s.getTracks().forEach(function (t) { t.stop(); }); return; }
      var old = stream, t = s.getAudioTracks()[0];
      stream = s; t.enabled = !muted; watchTrack(t);
      var pcs = mode === "sfu" ? [pubPC] : Object.keys(peers).map(function (id) { return peers[id].pc; });
      pcs.forEach(function (pc) {
        if (!pc) return;
        pc.getSenders().forEach(function (snd) {
          if (snd.track && snd.track.kind === "audio") snd.replaceTrack(t).catch(function () {});
        });
      });
      if (old) old.getTracks().forEach(function (x) { x.stop(); });
      clearInterval(meterTimer); if (audioCtx) { audioCtx.close().catch(function () {}); audioCtx = null; }
      startMeter(); render(); emit("castle:mic-held", { held: false });
    }, function (e) { taking = false; if (!active) return; say(micError(e), true); emit("castle:mic-error", { error: e }); setTimeout(reacquire, 4000); });
  }

  function stopTracks() { if (stream) stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; }

  function stop(message, quiet) {
    if (!active && !quiet) return;
    var wasActive = active; active = false; hand = 0; last = null; btnHand.hidden = true; hostBar.hidden = true; rejoining = false; retryJoin = null; clearTimeout(pollTimer);
    if (camTrack) camStop();
    camSay(""); btnCam.hidden = true; camOk = false; camLabel();
    if (wasActive) emit("castle:call-end", { replaced: message === L.replaced });
    if (mode === "sfu") sfuTeardown();
    Object.keys(peers).forEach(function (id) { send(peers[id], "bye", {}); closePeer(id); });
    if (wasActive && sid) post("/leave", { sid: sid }, true)
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || active) return;
        // She left (or the room closed): open the end-of-session screen with her minutes and new total.
        // Not when the call moved to another tab of hers (that tab carries on).
        // A script that still holds something of hers (an unsaved recording, a page open over the room) shows the link instead.
        if (d.summary_url && message !== L.replaced && emit("castle:call-summary", { url: d.summary_url, text: d.text }, true)) { location.href = d.summary_url; return; }
        if (d.text && timeBox) { timeBox.textContent = d.text; timeBox.hidden = false; }
      })
      .catch(function () {});
    stopTracks(); clearInterval(meterTimer); if (audioCtx) { audioCtx.close().catch(function () {}); audioCtx = null; }
    btnJoin.hidden = false; btnJoin.disabled = false; btnMute.hidden = true; btnLeave.hidden = true; btnSound.hidden = true;
    box.querySelector("[data-v-meter]").hidden = true;
    if (timeBox) timeBox.hidden = true;
    openReacts(false); netStop(); muted = blocked = false; micLabel(); micSay(""); layout(false); list.innerHTML = ""; drawn = ""; sid = null; renderCams();
    say(message || L.left);
  }


  // ------------------------------------------------------------------ media-server (SFU) mode
  // Each member sends her voice ONCE to the media server and receives the others from it, so data use and
  // battery stay the same whether 3 or 40 women are in the room. All traffic goes over the server's network,
  // which also works on mobile networks that block phone-to-phone connections.
  function sfuPost(path, body) {
    return post("/sfu/" + path, body).then(function (r) {
      if (!r.ok) throw new Error("sfu " + path + " " + r.status);
      return r.json();
    });
  }
  function waitIce(pc, ms) {
    if (pc.iceGatheringState === "complete") return Promise.resolve();
    return new Promise(function (ok) {
      var t = setTimeout(ok, ms);
      pc.addEventListener("icegatheringstatechange", function () { if (pc.iceGatheringState === "complete") { clearTimeout(t); ok(); } });
    });
  }
  function watch(pc) {
    var timer = null;
    pc.addEventListener("connectionstatechange", function () {
      var st = pc.connectionState;
      clearTimeout(timer);
      if (st === "failed") rejoin();
      else if (st === "disconnected") { say(L.reconnecting, true); timer = setTimeout(function () { if (pc.connectionState !== "connected") rejoin(); }, 6000); }
      else if (st === "connected") render();
    });
  }
  function sfuStart(peerList) {
    pubPC = new RTCPeerConnection({ iceServers: ice, bundlePolicy: "max-bundle" });
    subPC = new RTCPeerConnection({ iceServers: ice, bundlePolicy: "max-bundle" });
    watch(pubPC); watch(subPC);
    subPC.ontrack = function (e) {
      var mid = e.transceiver && e.transceiver.mid;
      // A stream of its own for each voice: a media server may put several members' tracks into one stream, and then
      // silencing one member (or leaving her out of a recording) would not hold.
      if (mid != null) { midStream[mid] = new MediaStream([e.track]); attachMids(); }
    };
    var tr = pubPC.addTransceiver(stream.getAudioTracks()[0], { direction: "sendonly", streams: [stream] });
    return pubPC.createOffer()
      .then(function (o) { return pubPC.setLocalDescription({ type: "offer", sdp: tuneSdp(o.sdp) }); })
      .then(function () { return waitIce(pubPC, 1500); })
      .then(function () { return sfuPost("push", { sid: sid, sdp: pubPC.localDescription.sdp, mid: tr.mid }); })
      .then(function (r) { return pubPC.setRemoteDescription(r.sessionDescription); })
      .then(function () { capSender(pubPC); sfuSync(peerList); render(); });
  }
  function attachMids() {
    Object.keys(peers).forEach(function (id) {
      var p = peers[id];
      if (p.mid == null || !midStream[p.mid]) return;
      if (!p.audio) {
        p.audio = document.createElement("audio"); p.audio.autoplay = true; p.audio.setAttribute("playsinline", "");
        box.appendChild(p.audio); hush(p);
      }
      if (p.audio.srcObject !== midStream[p.mid]) {
        p.audio.srcObject = midStream[p.mid];
        p.audio.play().catch(function () { btnSound.hidden = false; });
      }
      p.state = "connected";
    });
    render();
  }
  function queue(fn) { chain = chain.then(fn).catch(function () { failures++; }); return chain; }
  function sfuSync(list) {
    if (!subPC) return;
    var want = [], cams = [], seen = {};
    list.forEach(function (info) {
      seen[info.id] = true;
      var p = peers[info.id];
      if (p && p.sid !== info.sid) { sfuDrop(info.id); p = null; }       // she rejoined: new track
      if (!p) { p = peers[info.id] = { id: info.id, sid: info.sid, name: info.name, state: "new", mid: null, vmid: null }; }
      p.muted = info.muted; p.off = info.off; p.host = info.host; p.net = info.net; p.name = info.name; p.cam = info.cam; p.hand = info.hand;
      if (info.pub && p.mid == null && !p.pulling) { p.pulling = true; p.state = "connecting"; want.push(info.id); }
      // her camera is received only while this member wants to see video
      if (viewOn && info.cam && info.cam_pub && p.vmid == null && !p.vpulling) { p.vpulling = true; cams.push(info.id); }
      if (!viewOn && p.vmid != null) dropVideo(p);
    });
    Object.keys(peers).forEach(function (id) { if (!seen[id]) sfuDrop(id); });
    if (want.length || cams.length) queue(function () { return sfuPull(want, cams); });
  }
  function dropVideo(p) {
    var mid = p.vmid; p.vmid = null; p.vstream = null; delete midStream[mid]; dropTile(p);
    if (active) queue(function () { return sfuPost("close", { sid: sid, mids: [mid] }); });
  }
  // Her camera to the media server: published once, then switched on and off without a new handshake.
  function sfuCam() {
    if (!pubPC) return;
    var want = camOk && camTrack ? camTrack : null;
    if (camTr) {
      var s = camTr.sender;
      if (s.track !== want) s.replaceTrack(want).then(function () { capVideo(s, videoBitrate); }).catch(function () {});
      return;
    }
    if (!want || camBusy) return;
    camBusy = true;
    var pc = pubPC, tr = camPending;
    if (tr) tr.sender.replaceTrack(want).catch(function () {});
    else { tr = camPending = pc.addTransceiver(want, { direction: "sendonly" }); preferCodecs(tr); }
    queue(function () {
      return pc.createOffer()
        .then(function (o) { return pc.setLocalDescription({ type: "offer", sdp: tuneSdp(o.sdp) }); })
        .then(function () { return sfuPost("push", { sid: sid, sdp: pc.localDescription.sdp, mid: tr.mid, kind: "cam" }); })
        .then(function (r) { return pc.setRemoteDescription(r.sessionDescription); })
        .then(function () { if (pc !== pubPC) return; camBusy = false; camTr = tr; capVideo(tr.sender, videoBitrate); sfuCam(); })
        .catch(function () {               // tried again with the next poll
          if (pc !== pubPC) return;
          camBusy = false;
          if (pc.signalingState === "have-local-offer") return pc.setLocalDescription({ type: "rollback" }).catch(function () {});
        });
    });
  }
  function sfuPull(ids, cams) {
    var settle = function () {
      ids.forEach(function (id) { if (peers[id]) peers[id].pulling = false; });
      cams.forEach(function (id) { if (peers[id]) peers[id].vpulling = false; });
    };
    return sfuPost("pull", { sid: sid, users: ids, cams: cams }).then(function (r) {
      settle();
      if (!r.sessionDescription) return;
      (r.tracks || []).forEach(function (t) {
        var who = r.map && r.map[t.trackName];
        if (who && peers[who.id] && peers[who.id].sid === who.sid && t.mid != null && !t.errorCode) peers[who.id][who.cam ? "vmid" : "mid"] = String(t.mid);
      });
      return subPC.setRemoteDescription(r.sessionDescription)
        .then(function () { return subPC.createAnswer(); })
        .then(function (a) { return subPC.setLocalDescription(a); })
        .then(function () { if (r.requiresImmediateRenegotiation) return sfuPost("renegotiate", { sid: sid, sdp: subPC.localDescription.sdp }); })
        .then(attachMids);
    }, function (e) { settle(); throw e; });
  }
  function sfuDrop(id) {
    var p = peers[id]; if (!p) return;
    if (p.audio) p.audio.remove();
    if (p.vmid != null) dropVideo(p); else dropTile(p);
    if (p.mid != null && active) { var mid = p.mid; queue(function () { return sfuPost("close", { sid: sid, mids: [mid] }); }); delete midStream[mid]; }
    delete peers[id];
  }
  function sfuTeardown() {
    [pubPC, subPC].forEach(function (pc) { if (pc) { try { pc.close(); } catch (e) {} } });
    pubPC = subPC = null; midStream = {}; chain = Promise.resolve();
    camTr = camPending = null; camBusy = false;
    Object.keys(peers).forEach(function (id) { if (peers[id].audio) peers[id].audio.remove(); dropTile(peers[id]); delete peers[id]; });
  }
  // Network dropped or the connection failed: join again from scratch, keeping the microphone.
  // Works for both modes: a new session id makes every other member start a fresh connection to her too.
  function rejoin() {
    if (!active || rejoining) return;
    rejoining = true; camOk = false; say(L.reconnecting, true); clearTimeout(pollTimer);
    var attempt = 0, wait = null;
    var tryAgain = function () {
      retryJoin = null;
      if (!active) { rejoining = false; return; }
      if (mode === "sfu") sfuTeardown();
      else Object.keys(peers).forEach(function (id) { closePeer(id); });
      post("/join", {}).then(function (r) {
          if (r.status === 403) throw { status: 403 };   // the room closed meanwhile
          return r.json().then(function (d) { if (!r.ok) throw d; return d; });
        })
        .then(function (d) {
          if (!active) return;
          sid = d.sid; ice = d.ice; mode = d.mode || mode; lastOk = Date.now();
          micRule(d.mic_allowed !== false, false);
          if (mode === "sfu") return sfuStart(d.peers);
          d.peers.forEach(makePeer);
        })
        .then(function () { rejoining = false; failures = 0; render(); schedule(); })
        .catch(function (d) {
          if (d && d.error === "full") { rejoining = false; stop(L.full.replace(/\d+/, d.max || "")); return; }
          if (d && d.status === 403) { rejoining = false; stop(L.closed); return; }
          attempt++; wait = setTimeout(tryAgain, Math.min(2000 * attempt, 15000));
          retryJoin = function () { clearTimeout(wait); tryAgain(); };
        });
    };
    tryAgain();
  }

  btnJoin.addEventListener("click", join);
  btnLeave.addEventListener("click", function () { stop(); });
  btnMute.addEventListener("click", function () {
    if (blocked) { micSay(L.mic_off_note, true); return; }     // only the host can open it: how to ask her
    setMuted(!muted); micSay("");
    if (window.castleAnnounce) castleAnnounce(muted ? L.you_muted : L.you_unmuted, true);
    render();
  });
  btnCam.addEventListener("click", function () { if (camTrack) camStop(); else camStart(); });
  btnLock.addEventListener("click", function () {
    camLocked = !camLocked;
    try { localStorage.setItem("gc-cam-lock", camLocked ? "1" : "0"); } catch (e) {}
    if (camLocked && camTrack) camStop();
    camLabel(); camSay(camLocked ? L.camlock_note : "");
  });
  btnLockAll.addEventListener("click", function () {
    var want = !(last && last.cams_locked);
    btnLockAll.disabled = true;
    post("/cams", { locked: want }).then(function (r) { if (r.ok && last) { last.cams_locked = want; camLabel(); } })
      .catch(function () {}).then(function () { btnLockAll.disabled = false; });
  });
  if (mics) {
    btnMuteAll.addEventListener("click", function () { setAll(false); });
    btnOpenAll.addEventListener("click", function () { setAll(true); });
  }
  btnHand.addEventListener("click", function () { setHand(!hand); });
  btnView.addEventListener("click", function () { viewOn = !viewOn; render(); poll(); });
  btnSound.addEventListener("click", function () {
    Object.keys(peers).forEach(function (id) { if (peers[id].audio) peers[id].audio.play().catch(function () {}); });
    btnSound.hidden = true;
  });
  // Coming back online after a drop: poll at once instead of waiting for the back-off.
  window.addEventListener("online", function () {
    if (!active) return;
    failures = 0;
    if (retryJoin) { retryJoin(); return; }
    if (mode === "sfu" && pubPC && pubPC.connectionState !== "connected") rejoin(); else poll();
  });
  // Back to the page after the phone slept or another app was open: check at once (and rejoin if needed).
  document.addEventListener("visibilitychange", function () {
    if (!active || document.hidden) return;
    failures = 0;
    if (retryJoin) retryJoin(); else poll();
    setTimeout(micBack, 1500);
    if (audioCtx && audioCtx.state !== "running" && audioCtx.resume) audioCtx.resume().catch(function () {});
    Object.keys(peers).forEach(function (id) { var a = peers[id].audio; if (a && a.paused) a.play().catch(function () { btnSound.hidden = false; }); });
  });
  window.addEventListener("pagehide", function () { if (active && sid) post("/leave", { sid: sid }, true); });

  window.castleCall = {
    active: function () { return active; },
    post: post, poll: poll, labels: L, manage: manage,
    query: extra,                         // functions whose text is added to every poll ("&rec=...")
    mic: function () { return stream; },  // changes when the microphone is taken again
    muted: function () { return muted; },
    blocked: function () { return blocked; },      // the host closed her microphone
    hand: function () { return hand; }, handText: handText,
    // the others in the call, with the voice stream each one is heard from
    peers: function () {
      return Object.keys(peers).map(function (id) {
        var p = peers[id]; return { id: +id, name: p.name, muted: p.muted, hand: p.hand, voice: p.audio && !p.off ? p.audio.srcObject : null };
      });
    }
  };
})();
