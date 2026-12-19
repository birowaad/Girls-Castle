// Built-in voice room: audio only, peer-to-peer WebRTC, tuned for slow and unstable mobile networks.
// - Opus voice at ~24 kbit/s with forward error correction (survives packet loss) and silence suppression (DTX).
// - The server only relays the handshake; audio goes phone-to-phone or through a TURN relay.
// - Reconnects by itself after a network drop (also after the phone slept or the tab was in the background),
//   rebuilds a single connection that stays broken, and picks the microphone up again if the phone took it away
//   (an incoming phone call, a Bluetooth headset switching off). Nothing is recorded.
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
  var STUCK_MS = 20000;                 // a phone-to-phone connection not working for this long is rebuilt from scratch
  var MIC = { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 };

  function say(text, isError) { status.textContent = text; status.className = "muted" + (isError ? " v-error" : ""); }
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
      if (!s.track || !s.getParameters) return;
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

  function render() {
    announcePeers();
    list.innerHTML = "";
    var mine = document.createElement("li");
    mine.className = "v-peer v-ok";
    mine.textContent = L.you + (muted ? " · " + L.muted : "");
    list.appendChild(mine);
    Object.keys(peers).forEach(function (id) {
      var p = peers[id], li = document.createElement("li");
      var st = p.state === "connected" ? L.connected : (p.state === "failed" ? L.weak : L.connecting);
      li.className = "v-peer " + (p.state === "connected" ? "v-ok" : "v-wait");
      li.textContent = p.name + " · " + st + (p.muted ? " · " + L.muted : "");
      list.appendChild(li);
    });
    var n = Object.keys(peers).length;
    if (active) say(n ? L.in_call.replace("{n}", n + 1) : L.alone);
  }

  function closePeer(id) {
    var p = peers[id]; if (!p) return;
    clearTimeout(p.timer);
    try { p.pc.close(); } catch (e) {}
    if (p.audio) p.audio.remove();
    delete peers[id];
  }

  function makePeer(info) {
    var pc = new RTCPeerConnection({ iceServers: ice, bundlePolicy: "max-bundle" });
    var p = { id: info.id, sid: info.sid, name: info.name, muted: info.muted, pc: pc,
              initiator: me < info.id, queue: [], candOut: [], state: "new", since: Date.now(), resetAt: info.resetAt || 0 };
    peers[info.id] = p;
    stream.getAudioTracks().forEach(function (t) { pc.addTrack(t, stream); });
    pc.onicecandidate = function (e) {
      if (!e.candidate) return;
      p.candOut.push(e.candidate.toJSON ? e.candidate.toJSON() : e.candidate);
      if (!p.flush) p.flush = setTimeout(function () {  // batch candidates: fewer requests on slow networks
        var c = p.candOut; p.candOut = []; p.flush = null; send(p, "ice", c);
      }, 250);
    };
    pc.ontrack = function (e) {
      if (!p.audio) {
        p.audio = document.createElement("audio");
        p.audio.autoplay = true; p.audio.setAttribute("playsinline", "");
        box.appendChild(p.audio);
      }
      p.audio.srcObject = e.streams[0] || new MediaStream([e.track]);
      p.audio.play().catch(function () { btnSound.hidden = false; });  // iPhone may need one more tap
    };
    pc.onconnectionstatechange = function () {
      var s = pc.connectionState;
      p.state = s === "connected" ? "connected" : (s === "failed" ? "failed" : p.state === "connected" && s === "disconnected" ? "connecting" : p.state);
      if (s === "connected") { capSender(pc); p.since = 0; }      // since = when it stopped working (0 = working)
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
        .then(function () { flushQueue(p); return pc.createAnswer(); })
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
    var info = { id: p.id, sid: p.sid, name: p.name, muted: p.muted, resetAt: Date.now() };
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
    var sentAt = Date.now(), askedSid = sid;
    fetch(base + "/poll?sid=" + sid + "&after=" + lastSignal + "&muted=" + (muted ? 1 : 0), { credentials: "same-origin" })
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
        // After a long silence the others have already dropped her and will connect to her again from zero, so
        // the old connections on this side cannot recover: start over with a new session (everyone rebuilds).
        if (gap && Object.keys(peers).length) { rejoin(); return; }
        showTalk(d.talk_seconds || 0, d.peers.length);
        if (mode === "sfu") { sfuSync(d.peers); render(); return; }
        var seen = {};
        d.peers.forEach(function (info) {
          seen[info.id] = true;
          var p = peers[info.id];
          if (p && p.sid !== info.sid) { closePeer(info.id); p = null; }  // she rejoined: start fresh
          if (!p) makePeer(info); else p.muted = info.muted;
        });
        Object.keys(peers).forEach(function (id) { if (!seen[id]) closePeer(id); });
        d.signals.forEach(function (s) { lastSignal = Math.max(lastSignal, s.id); onSignal(s); });
        checkStuck();
        render();
      })
      .catch(function () { failures++; say(L.reconnecting, true); })
      .then(schedule);
  }

  // Her practice time in this call (counted on the server while someone else is here; added to her profile).
  function showTalk(sec, others) {
    if (!timeBox) return;
    var m = Math.floor(sec / 60), h = Math.floor(m / 60);
    var txt = (h ? h + ":" + ("0" + (m % 60)).slice(-2) : m + ":" + ("0" + (sec % 60)).slice(-2));
    timeBox.textContent = others ? L.talk_time.replace("{time}", txt) : L.talk_wait;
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
        meter.style.width = (muted ? 0 : Math.min(100, peak * 1.6)) + "%";
      }, 200);
    } catch (e) {}
  }

  function join() {
    if (!window.RTCPeerConnection || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      say(L.unsupported, true); return;
    }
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
        btnJoin.hidden = true; btnMute.hidden = false; btnLeave.hidden = false; box.querySelector("[data-v-meter]").hidden = false;
        startMeter(); render();
        if (mode === "sfu") return sfuStart(d.peers).then(schedule, function () { rejoin(); });
        d.peers.forEach(makePeer);
        schedule();
      })
      .catch(function (e) {
        stopTracks(); btnJoin.disabled = false;
        say(micError(e), true);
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
    if (t) t.addEventListener("ended", function () { if (active) setTimeout(reacquire, 800); });
  }
  function reacquire() {
    if (!active) return;
    getMic().then(function (s) {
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
      startMeter(); render();
    }, function (e) { say(micError(e), true); setTimeout(reacquire, 4000); });
  }

  function stopTracks() { if (stream) stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; }

  function stop(message, quiet) {
    if (!active && !quiet) return;
    var wasActive = active; active = false; rejoining = false; clearTimeout(pollTimer);
    if (mode === "sfu") sfuTeardown();
    Object.keys(peers).forEach(function (id) { send(peers[id], "bye", {}); closePeer(id); });
    if (wasActive && sid) post("/leave", { sid: sid }, true)
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || active) return;
        // She left (or the room closed): open the end-of-session screen with her minutes and new total.
        // Not when the call moved to another tab of hers (that tab carries on).
        if (d.summary_url && message !== L.replaced) { location.href = d.summary_url; return; }
        if (d.text && timeBox) { timeBox.textContent = d.text; timeBox.hidden = false; }
      })
      .catch(function () {});
    stopTracks(); clearInterval(meterTimer); if (audioCtx) { audioCtx.close().catch(function () {}); audioCtx = null; }
    btnJoin.hidden = false; btnJoin.disabled = false; btnMute.hidden = true; btnLeave.hidden = true; btnSound.hidden = true;
    box.querySelector("[data-v-meter]").hidden = true;
    if (timeBox) timeBox.hidden = true;
    muted = false; btnMute.textContent = L.mute; list.innerHTML = ""; sid = null;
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
      if (mid != null) { midStream[mid] = e.streams[0] || new MediaStream([e.track]); attachMids(); }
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
        box.appendChild(p.audio);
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
    var want = [], seen = {};
    list.forEach(function (info) {
      seen[info.id] = true;
      var p = peers[info.id];
      if (p && p.sid !== info.sid) { sfuDrop(info.id); p = null; }       // she rejoined: new track
      if (!p) { p = peers[info.id] = { id: info.id, sid: info.sid, name: info.name, muted: info.muted, state: "new", mid: null }; }
      p.muted = info.muted; p.name = info.name;
      if (info.pub && p.mid == null && !p.pulling) { p.pulling = true; p.state = "connecting"; want.push(info.id); }
    });
    Object.keys(peers).forEach(function (id) { if (!seen[id]) sfuDrop(id); });
    if (want.length) queue(function () { return sfuPull(want); });
  }
  function sfuPull(ids) {
    return sfuPost("pull", { sid: sid, users: ids }).then(function (r) {
      ids.forEach(function (id) { if (peers[id]) peers[id].pulling = false; });
      if (!r.sessionDescription) return;
      (r.tracks || []).forEach(function (t) {
        var who = r.map && r.map[t.trackName];
        if (who && peers[who.id] && peers[who.id].sid === who.sid && t.mid != null && !t.errorCode) peers[who.id].mid = String(t.mid);
      });
      return subPC.setRemoteDescription(r.sessionDescription)
        .then(function () { return subPC.createAnswer(); })
        .then(function (a) { return subPC.setLocalDescription(a); })
        .then(function () { if (r.requiresImmediateRenegotiation) return sfuPost("renegotiate", { sid: sid, sdp: subPC.localDescription.sdp }); })
        .then(attachMids);
    }, function (e) { ids.forEach(function (id) { if (peers[id]) peers[id].pulling = false; }); throw e; });
  }
  function sfuDrop(id) {
    var p = peers[id]; if (!p) return;
    if (p.audio) p.audio.remove();
    if (p.mid != null && active) { var mid = p.mid; queue(function () { return sfuPost("close", { sid: sid, mids: [mid] }); }); delete midStream[mid]; }
    delete peers[id];
  }
  function sfuTeardown() {
    [pubPC, subPC].forEach(function (pc) { if (pc) { try { pc.close(); } catch (e) {} } });
    pubPC = subPC = null; midStream = {}; chain = Promise.resolve();
    Object.keys(peers).forEach(function (id) { if (peers[id].audio) peers[id].audio.remove(); delete peers[id]; });
  }
  // Network dropped or the connection failed: join again from scratch, keeping the microphone.
  // Works for both modes: a new session id makes every other member start a fresh connection to her too.
  function rejoin() {
    if (!active || rejoining) return;
    rejoining = true; say(L.reconnecting, true); clearTimeout(pollTimer);
    var attempt = 0;
    var tryAgain = function () {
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
          if (mode === "sfu") return sfuStart(d.peers);
          d.peers.forEach(makePeer);
        })
        .then(function () { rejoining = false; failures = 0; render(); schedule(); })
        .catch(function (d) {
          if (d && d.error === "full") { rejoining = false; stop(L.full.replace(/\d+/, d.max || "")); return; }
          if (d && d.status === 403) { rejoining = false; stop(L.closed); return; }
          attempt++; setTimeout(tryAgain, Math.min(2000 * attempt, 15000));
        });
    };
    tryAgain();
  }

  btnJoin.addEventListener("click", join);
  btnLeave.addEventListener("click", function () { stop(); });
  btnMute.addEventListener("click", function () {
    muted = !muted;
    if (stream) stream.getAudioTracks().forEach(function (t) { t.enabled = !muted; });
    btnMute.textContent = muted ? L.unmute : L.mute;
    btnMute.setAttribute("aria-pressed", muted ? "true" : "false");
    if (window.castleAnnounce) castleAnnounce(muted ? L.you_muted : L.you_unmuted, true);
    render();
  });
  btnSound.addEventListener("click", function () {
    Object.keys(peers).forEach(function (id) { if (peers[id].audio) peers[id].audio.play().catch(function () {}); });
    btnSound.hidden = true;
  });
  // Coming back online after a drop: poll at once instead of waiting for the back-off.
  window.addEventListener("online", function () {
    if (!active) return;
    failures = 0;
    if (mode === "sfu" && pubPC && pubPC.connectionState !== "connected") rejoin(); else poll();
  });
  // Back to the page after the phone slept or another app was open: check at once (and rejoin if needed).
  document.addEventListener("visibilitychange", function () {
    if (!active || document.hidden) return;
    failures = 0; poll();
    Object.keys(peers).forEach(function (id) { var a = peers[id].audio; if (a && a.paused) a.play().catch(function () { btnSound.hidden = false; }); });
  });
  window.addEventListener("pagehide", function () { if (active && sid) post("/leave", { sid: sid }, true); });
})();
