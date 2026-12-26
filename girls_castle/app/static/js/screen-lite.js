// Light screen sharing for slow networks (app/practice/screen.py).
// Sharer: picks a screen / window, every few seconds the page draws it at most 960 px wide, compares a tiny
// 32x18 grey copy with the last one and sends a JPEG only when something changed (+ a keep-alive every 15 s).
// The picture opens on the stage above the call buttons (castleStage in room.js). The sharer sees there exactly what she sent.
// Viewers: ask for the version number every few seconds and download the picture only when it is new.
(function () {
  var box = document.querySelector("[data-screen]");
  if (!box) return;
  var base = box.dataset.base, L = JSON.parse(box.dataset.labels || "{}");
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content;
  var room = document.getElementById("room"), $ = function (s) { return room.querySelector(s); };
  var startBtn = $("[data-s-start]"), stopBtn = $("[data-s-stop]"), pauseBtn = $("[data-s-pause]");
  var says = room.querySelectorAll("[data-s-status]"), toggle = $("[data-s-toggle]"), view = $("[data-s-view]"), stats = $("[data-s-stats]");
  var MAX_W = 960, QUALITY = 0.55, KEEPALIVE = 15000;
  var sample = 3000, stream = null, video = null, timer = null, paused = false, lastSig = null, lastSend = 0;
  var shownV = 0, sentBytes = 0, sentN = 0, gotBytes = 0, sharing = false, stoppedAt = 0, other = "";

  function say(text) { says.forEach(function (p) { if (p.textContent !== (text || "")) p.textContent = text || ""; }); }
  function show(blob) {
    var old = view.src;
    view.onload = function () { if (sharing || live) castleStage("screen", true); };   // once the picture has its size
    view.src = URL.createObjectURL(blob); view.hidden = false;
    if (old && old.indexOf("blob:") === 0) URL.revokeObjectURL(old);
  }
  function hide() { castleStage("screen", false); view.hidden = true; shownV = 0; }
  function buttons() {
    startBtn.hidden = sharing || !can; stopBtn.hidden = pauseBtn.hidden = !sharing;
    if (!toggle) return;                 // the round button in the call row; the row itself shows only during the call
    toggle.hidden = !can; toggle.setAttribute("aria-pressed", sharing ? "true" : "false");
    toggle.querySelector("[data-l]").textContent = sharing ? L.stop : L.start;
  }
  function kb(n) { return Math.round(n / 1024) + " KB"; }

  var can = !!(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia);
  if (!can) stats.textContent = L.unsupported || "";      // iPhone / iPad and older browsers: can watch, cannot share
  buttons();

  // ---------- sharer ----------
  function signature(src, w, h) {
    var c = document.createElement("canvas"); c.width = 32; c.height = 18;
    var g = c.getContext("2d"); g.drawImage(src, 0, 0, w, h, 0, 0, 32, 18);
    var d = g.getImageData(0, 0, 32, 18).data, out = new Uint8Array(32 * 18);
    for (var i = 0, j = 0; i < d.length; i += 4, j++) out[j] = (d[i] * 3 + d[i + 1] * 6 + d[i + 2]) / 10;
    return out;
  }
  function changed(a, b) {
    if (!a || !b) return true;
    var n = 0;
    for (var i = 0; i < a.length; i++) if (Math.abs(a[i] - b[i]) > 10) n++;
    return n > 2;              // a blinking cursor alone does not count
  }
  function post(body) {
    return fetch(base, { method: "POST", credentials: "same-origin", body: body,
      headers: { "Content-Type": "image/jpeg", "X-CSRFToken": csrf } });
  }
  function tick() {
    if (!video || paused || !video.videoWidth) return;
    var w = video.videoWidth, h = video.videoHeight, sig = signature(video, w, h), now = Date.now();
    if (!changed(sig, lastSig)) {
      if (now - lastSend > KEEPALIVE) { lastSend = now; post(new Blob([])).catch(function () {}); }
      return;
    }
    var scale = Math.min(1, MAX_W / w), c = document.createElement("canvas");
    c.width = Math.round(w * scale); c.height = Math.round(h * scale);
    c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
    c.toBlob(function (blob) {
      if (!blob || !sharing) return;
      show(blob);
      lastSig = sig; lastSend = Date.now();
      post(blob).then(function (r) {
        if (r.status === 409) { r.json().then(function (d) { say((L.busy || "").replace("{name}", d.who || "")); }); stop(true); hide(); return; }
        if (!r.ok) { say(L.error); return; }
        sentBytes += blob.size; sentN++;
        stats.textContent = (L.sent || "").replace("{n}", sentN).replace("{kb}", kb(sentBytes));
      }).catch(function () { say(L.error); });
    }, "image/jpeg", QUALITY);
  }
  function start() {
    if (other) { say((L.busy || "").replace("{name}", other)); return; }
    navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 1, width: { max: 1920 } }, audio: false })
      .then(function (s) {
        stream = s; video = document.createElement("video"); video.muted = true; video.playsInline = true;
        video.srcObject = s; video.play();
        s.getVideoTracks()[0].addEventListener("ended", function () { stop(); });
        sharing = true; paused = false; lastSig = null; sentBytes = 0; sentN = 0;
        pauseBtn.setAttribute("aria-pressed", "false"); pauseBtn.textContent = L.pause;
        buttons(); say(L.sharing);
        timer = setInterval(tick, sample); setTimeout(tick, 600);
      }).catch(function () { say(L.none); });
  }
  function stop(silent) {
    if (timer) clearInterval(timer); timer = null;
    if (stream) stream.getTracks().forEach(function (t) { t.stop(); });
    stream = null; video = null; sharing = false; stoppedAt = Date.now();
    buttons();
    if (!silent) { hide(); fetch(base + "/stop", { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf } }).catch(function () {}); say(L.none); }
  }
  startBtn.addEventListener("click", start);
  stopBtn.addEventListener("click", function () { stop(); });
  if (toggle) toggle.addEventListener("click", function () { if (sharing) stop(); else start(); });
  pauseBtn.addEventListener("click", function () {
    paused = !paused; pauseBtn.setAttribute("aria-pressed", paused ? "true" : "false");
    pauseBtn.textContent = paused ? L.resume : L.pause; say(paused ? L.paused : L.sharing);
  });
  window.addEventListener("pagehide", function () {
    if (!sharing || !navigator.sendBeacon) return;
    var f = new FormData(); f.append("csrf_token", csrf || ""); navigator.sendBeacon(base + "/stop", f);
  });

  // ---------- viewers (and the sharer sees her own status) ----------
  // Every 3 s while a screen or a lesson is on, every 5 s while nothing is.
  var pollTimer = null, live = false;
  function poll() {
    clearTimeout(pollTimer);
    if (!document.hidden) ask();   // nothing downloads while the tab is in the background
    pollTimer = setTimeout(poll, live ? 3000 : 5000);
  }
  function ask() {
    fetch(base + "/state", { credentials: "same-origin" }).then(function (r) {
      if (!r.ok) throw new Error(r.status); return r.json();
    }).then(function (d) {
      sample = (d.sample || 3) * 1000;
      live = !!(d.on || (d.player && d.player.on));
      document.dispatchEvent(new CustomEvent("castle:room-state", { detail: d }));   // the lesson player (room-player.js)
      var was = other || !view.hidden;
      other = d.on && !d.mine ? d.who || " " : "";
      if (!d.on) { if (!sharing) { if (was) say(L.none); hide(); } return; }
      // Her own share: this page already shows it. On her other device she watches it like everyone else.
      if (d.mine && (sharing || Date.now() - stoppedAt < 6000)) return;
      if (sharing) stop(true);        // someone else took over
      say(d.mine ? L.mine : (L.viewing || "").replace("{name}", d.who || ""));
      if (d.v !== shownV) {
        var want = d.v;
        fetch(base + ".jpg?v=" + want, { credentials: "same-origin" }).then(function (r) {
          if (!r.ok) throw new Error(r.status); return r.blob();
        }).then(function (b) {
          gotBytes += b.size; stats.textContent = (L.got || "{kb}").replace("{kb}", kb(gotBytes));
          if (sharing || !live) return;
          show(b); shownV = want;
        }).catch(function () {});
      }
    }).catch(function () {});
  }
  document.addEventListener("castle:room-poll", poll);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) poll(); });
  poll();
})();
