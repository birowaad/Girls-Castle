// Built-in voice room: audio only, peer-to-peer WebRTC, tuned for slow and unstable mobile networks.
// - Opus voice at ~24 kbit/s with forward error correction (survives packet loss) and silence suppression (DTX).
// - The server only relays the handshake; audio goes phone-to-phone or through a TURN relay.
// - Reconnects by itself after a network drop; nothing is recorded.
(function () {
  var box = document.querySelector("[data-voicebox]");
  if (!box) return;
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var base = box.dataset.base, L = JSON.parse(box.dataset.labels);
  var btnJoin = box.querySelector("[data-v-join]"), btnMute = box.querySelector("[data-v-mute]"),
      btnLeave = box.querySelector("[data-v-leave]"), btnSound = box.querySelector("[data-v-sound]"),
      status = box.querySelector("[data-v-status]"), list = box.querySelector("[data-v-list]"),
      meter = box.querySelector("[data-v-meter] span");

  var me = null, sid = null, ice = [], bitrate = 24000, stream = null, muted = false, active = false;
  var peers = {};           // user id -> {pc, sid, name, muted, audio, polite, queue, candOut, timer, state}
  var lastSignal = 0, pollTimer = null, failures = 0, meterTimer = null, audioCtx = null;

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

  function render() {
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
              initiator: me < info.id, queue: [], candOut: [], state: "new" };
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
      if (s === "connected") capSender(pc);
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
  function flushQueue(p) { var q = p.queue; p.queue = []; q.forEach(function (c) { p.pc.addIceCandidate(c).catch(function () {}); }); }

  function schedule() {
    clearTimeout(pollTimer);
    if (!active) return;
    var settling = Object.keys(peers).some(function (id) { return peers[id].state !== "connected"; });
    var delay = failures ? Math.min(2000 * failures, 10000) : (settling ? 1000 : (document.hidden ? 4000 : 2500));
    pollTimer = setTimeout(poll, delay);
  }

  function poll() {
    if (!active) return;
    fetch(base + "/poll?sid=" + sid + "&after=" + lastSignal + "&muted=" + (muted ? 1 : 0), { credentials: "same-origin" })
      .then(function (r) {
        if (r.status === 409 || r.status === 403) { stop(r.status === 409 ? L.replaced : L.closed); return null; }
        if (!r.ok) throw new Error(r.status);
        return r.json();
      })
      .then(function (d) {
        if (!d) return;
        if (failures) { failures = 0; }
        var seen = {};
        d.peers.forEach(function (info) {
          seen[info.id] = true;
          var p = peers[info.id];
          if (p && p.sid !== info.sid) { closePeer(info.id); p = null; }  // she rejoined: start fresh
          if (!p) makePeer(info); else p.muted = info.muted;
        });
        Object.keys(peers).forEach(function (id) { if (!seen[id]) closePeer(id); });
        d.signals.forEach(function (s) { lastSignal = Math.max(lastSignal, s.id); onSignal(s); });
        render();
      })
      .catch(function () { failures++; say(L.reconnecting, true); })
      .then(schedule);
  }

  function startMeter() {
    try {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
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
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 }, video: false })
      .then(function (s) {
        stream = s; say(L.joining);
        return post("/join", {}).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); });
      })
      .then(function (res) {
        if (!res) return;
        if (!res.ok) { stopTracks(); btnJoin.disabled = false; say(res.d && res.d.error === "full" ? L.full : L.error, true); return; }
        var d = res.d;
        me = d.me; sid = d.sid; ice = d.ice; bitrate = d.bitrate || bitrate; active = true; failures = 0; lastSignal = 0;
        btnJoin.hidden = true; btnMute.hidden = false; btnLeave.hidden = false; box.querySelector("[data-v-meter]").hidden = false;
        d.peers.forEach(makePeer);
        startMeter(); render(); schedule();
      })
      .catch(function (e) {
        stopTracks(); btnJoin.disabled = false;
        say(e && e.name === "NotAllowedError" ? L.mic_denied : (e && e.name === "NotFoundError" ? L.no_mic : L.error), true);
      });
  }

  function stopTracks() { if (stream) stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; }

  function stop(message, quiet) {
    if (!active && !quiet) return;
    var wasActive = active; active = false; clearTimeout(pollTimer);
    Object.keys(peers).forEach(function (id) { send(peers[id], "bye", {}); closePeer(id); });
    if (wasActive && sid) post("/leave", { sid: sid }, true).catch(function () {});
    stopTracks(); clearInterval(meterTimer); if (audioCtx) { audioCtx.close().catch(function () {}); audioCtx = null; }
    btnJoin.hidden = false; btnJoin.disabled = false; btnMute.hidden = true; btnLeave.hidden = true; btnSound.hidden = true;
    box.querySelector("[data-v-meter]").hidden = true;
    muted = false; btnMute.textContent = L.mute; list.innerHTML = ""; sid = null;
    say(message || L.left);
  }

  btnJoin.addEventListener("click", join);
  btnLeave.addEventListener("click", function () { stop(); });
  btnMute.addEventListener("click", function () {
    muted = !muted;
    if (stream) stream.getAudioTracks().forEach(function (t) { t.enabled = !muted; });
    btnMute.textContent = muted ? L.unmute : L.mute;
    btnMute.setAttribute("aria-pressed", muted ? "true" : "false");
    render();
  });
  btnSound.addEventListener("click", function () {
    Object.keys(peers).forEach(function (id) { if (peers[id].audio) peers[id].audio.play().catch(function () {}); });
    btnSound.hidden = true;
  });
  // Coming back online after a drop: poll at once instead of waiting for the back-off.
  window.addEventListener("online", function () { if (active) { failures = 0; poll(); } });
  window.addEventListener("pagehide", function () { if (active && sid) post("/leave", { sid: sid }, true); });
})();
