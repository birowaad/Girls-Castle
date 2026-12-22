// Light screen sharing for slow networks (app/practice/screen.py).
// Sharer: picks a screen / window, every few seconds the page draws it at most 960 px wide, compares a tiny
// 32x18 grey copy with the last one and sends a JPEG only when something changed (+ a keep-alive every 15 s).
// Viewers: ask for the version number every few seconds and download the picture only when it is new.
(function () {
  var box = document.querySelector("[data-screen]");
  if (!box) return;
  var base = box.dataset.base, L = JSON.parse(box.dataset.labels || "{}");
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content;
  var $ = function (s) { return box.querySelector(s); };
  var startBtn = $("[data-s-start]"), stopBtn = $("[data-s-stop]"), pauseBtn = $("[data-s-pause]");
  var status = $("[data-s-status]"), view = $("[data-s-view]"), stats = $("[data-s-stats]");
  var MAX_W = 960, QUALITY = 0.55, KEEPALIVE = 15000;
  var sample = 3000, stream = null, video = null, timer = null, paused = false, lastSig = null, lastSend = 0;
  var shownV = 0, sentBytes = 0, sentN = 0, gotBytes = 0, sharing = false;

  function say(text) { status.textContent = text || ""; }
  function kb(n) { return Math.round(n / 1024) + " KB"; }

  if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
    startBtn.hidden = true;     // iPhone / iPad and older browsers: can watch, cannot share
    stats.textContent = L.unsupported || "";
  }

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
      if (!blob) return;
      lastSig = sig; lastSend = Date.now();
      post(blob).then(function (r) {
        if (r.status === 409) { r.json().then(function (d) { say((L.busy || "").replace("{name}", d.who || "")); }); stop(true); return; }
        if (!r.ok) { say(L.error); return; }
        sentBytes += blob.size; sentN++;
        stats.textContent = (L.sent || "").replace("{n}", sentN).replace("{kb}", kb(sentBytes));
      }).catch(function () { say(L.error); });
    }, "image/jpeg", QUALITY);
  }
  function start() {
    navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 1, width: { max: 1920 } }, audio: false })
      .then(function (s) {
        stream = s; video = document.createElement("video"); video.muted = true; video.playsInline = true;
        video.srcObject = s; video.play();
        s.getVideoTracks()[0].addEventListener("ended", function () { stop(); });
        sharing = true; paused = false; lastSig = null; sentBytes = 0; sentN = 0;
        startBtn.hidden = true; stopBtn.hidden = false; pauseBtn.hidden = false;
        say(L.sharing); view.hidden = true;
        timer = setInterval(tick, sample); setTimeout(tick, 600);
      }).catch(function () { say(L.none); });
  }
  function stop(silent) {
    if (timer) clearInterval(timer); timer = null;
    if (stream) stream.getTracks().forEach(function (t) { t.stop(); });
    stream = null; video = null; sharing = false;
    startBtn.hidden = !(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia);
    stopBtn.hidden = true; pauseBtn.hidden = true;
    if (!silent) { fetch(base + "/stop", { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf } }).catch(function () {}); say(L.none); }
  }
  startBtn.addEventListener("click", start);
  stopBtn.addEventListener("click", function () { stop(); });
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
      if (!d.on) { if (!sharing) { view.hidden = true; say(L.none); } shownV = 0; return; }
      if (d.mine) return;
      if (sharing) stop(true);        // someone else took over
      say((L.viewing || "").replace("{name}", d.who || ""));
      if (d.v !== shownV) {
        var want = d.v;
        fetch(base + ".jpg?v=" + want, { credentials: "same-origin" }).then(function (r) {
          if (!r.ok) throw new Error(r.status); return r.blob();
        }).then(function (b) {
          gotBytes += b.size; stats.textContent = (L.got || "{kb}").replace("{kb}", kb(gotBytes));
          var old = view.src; view.src = URL.createObjectURL(b); view.hidden = false; shownV = want;
          if (old && old.indexOf("blob:") === 0) URL.revokeObjectURL(old);
        }).catch(function () {});
      }
    }).catch(function () {});
  }
  document.addEventListener("castle:room-poll", poll);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) poll(); });
  poll();
})();
