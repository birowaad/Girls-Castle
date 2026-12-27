// Watch a lesson together (app/practice/player.py). Every phone loads the video from its own source; the room only
// shares "which lesson, playing or paused, at which second", which arrives with the small poll of screen-lite.js.
// - Leader (whoever started it): her play / pause / jump is sent to the room.
// - The others: nothing loads until they press "Watch with the group"; then they follow the leader. On a slow network
//   the video is not dragged forward by force: a "Catch up" button appears when she falls behind.
(function () {
  var box = document.querySelector("[data-player]");
  if (!box) return;
  var base = box.dataset.base, L = JSON.parse(box.dataset.labels || "{}");
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content;
  // the video and its buttons are on the stage above the call buttons (castleStage in room.js); this panel holds the form
  var room = document.getElementById("room"), $ = function (s) { return room.querySelector(s); };
  var says = room.querySelectorAll("[data-p-status]"), stage = $("[data-p-stage]"), btnJoin = $("[data-p-join]"),
      btnSync = $("[data-p-sync]"), btnStop = $("[data-p-stop]"), form = $("[data-p-form]");
  var SEEK_GAP = 2.5, LATE_GAP = 6;
  var cur = null, got = 0, media = null, applied = 0, serial = 0;   // cur = last state, got = when it arrived
  var sending = false, dirty = false, eventTimer = null;

  function say(text, bad) { says.forEach(function (p) { p.textContent = text || ""; p.className = "muted" + (bad ? " v-error" : ""); }); }
  function post(path, body) {
    return fetch(base + path, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(body || {}) });
  }
  function refresh() { document.dispatchEvent(new CustomEvent("castle:room-poll")); }
  function expected() { return cur.pos + (cur.playing ? (Date.now() - got) / 1000 : 0); }

  // ---------- the two kinds of player, behind one small interface ----------
  function htmlPlayer(s, ready, changed) {
    var v = document.createElement(s.media === "audio" ? "audio" : "video");
    v.controls = true; v.preload = "metadata"; v.playsInline = true; v.setAttribute("controlsList", "nodownload");
    v.src = s.src; stage.appendChild(v);
    if (box.dataset.wm && s.media === "video") {
      var wm = document.createElement("span"); wm.className = "wm"; wm.textContent = box.dataset.wm;
      wm.setAttribute("aria-hidden", "true"); wm.style.top = "10%"; wm.style.insetInlineStart = "6%"; stage.appendChild(wm);
    }
    v.addEventListener("contextmenu", function (e) { e.preventDefault(); });
    v.addEventListener("loadedmetadata", ready, { once: true });
    v.addEventListener("error", function () { say(L.failed, true); });
    ["play", "pause", "seeked"].forEach(function (n) { v.addEventListener(n, changed); });
    return { time: function () { return v.currentTime; }, length: function () { return v.duration || 0; },
      playing: function () { return !v.paused && !v.ended; }, seek: function (t) { v.currentTime = t; },
      play: function () { var p = v.play(); if (p) p.catch(function () { say(L.tap_play); }); }, pause: function () { v.pause(); },
      destroy: function () { v.pause(); v.removeAttribute("src"); v.load(); } };
  }
  function withYouTube(fn, fail) {
    if (window.YT && window.YT.Player) return fn();
    (window.__ytWait = window.__ytWait || []).push(fn);
    if (document.querySelector("script[data-yt-api]")) return;
    window.onYouTubeIframeAPIReady = function () { window.__ytWait.splice(0).forEach(function (f) { f(); }); };
    var sc = document.createElement("script"); sc.src = "https://www.youtube.com/iframe_api"; sc.dataset.ytApi = "1";
    sc.onerror = function () { sc.remove(); window.__ytWait = []; fail(); };
    document.head.appendChild(sc);
  }
  function youtubePlayer(s, ready, changed) {
    var p = null, dead = false, ok = false, holder = document.createElement("div");
    stage.appendChild(holder);
    withYouTube(function () {
      if (dead) return;
      p = new YT.Player(holder, { videoId: s.src, width: "100%", height: "100%", host: "https://www.youtube-nocookie.com",
        playerVars: { rel: 0, modestbranding: 1, playsinline: 1 },
        events: { onReady: function () { ok = true; ready(); }, onError: function () { say(L.failed, true); },
          onStateChange: function (e) { if (e.data === 0 || e.data === 1 || e.data === 2) changed(); } } });
    }, function () { say(L.failed, true); });
    return { time: function () { return ok ? p.getCurrentTime() || 0 : 0; }, length: function () { return ok ? p.getDuration() || 0 : 0; },
      playing: function () { return ok && (p.getPlayerState() === 1 || p.getPlayerState() === 3); },
      seek: function (t) { if (ok) p.seekTo(t, true); }, play: function () { if (ok) p.playVideo(); },
      pause: function () { if (ok) p.pauseVideo(); }, destroy: function () { dead = true; try { if (p) p.destroy(); } catch (e) {} } };
  }

  // ---------- following ----------
  function follow(force) {
    if (!media || !media.ready) return;
    var t = expected(), len = media.length();
    if (len && t >= len - 0.5) { if (!cur.playing) media.pause(); btnSync.hidden = true; return; }   // it reached the end
    if (force || Math.abs(media.time() - t) > SEEK_GAP) media.seek(t);
    if (cur.playing) { if (!media.playing()) media.play(); } else if (media.playing()) media.pause();
    btnSync.hidden = true;
  }
  // ---------- leading ----------
  function changed() {
    if (!cur || !cur.mine || !media || !media.ready) return;
    clearTimeout(eventTimer); eventTimer = setTimeout(sendState, 250);   // a jump fires several events: send once
  }
  function sendState() {
    if (!cur || !cur.mine || !media) return;
    if (sending) { dirty = true; return; }
    sending = true; dirty = false;
    var body = { v: cur.v, playing: media.playing(), pos: Math.round(media.time() * 10) / 10 }, mine = serial;
    post("/control", body).then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      if (d && cur && mine === serial) { cur.v = applied = d.v; cur.playing = body.playing; cur.pos = body.pos; got = Date.now(); }
    }).catch(function () {}).then(function () { sending = false; if (dirty) sendState(); });
  }
  // Her own network paused the video, or she moved a paused YouTube video: bring the room back in line.
  setInterval(function () {
    if (!cur || !media || !media.ready) return;
    var len = media.length(), gap = Math.abs(media.time() - expected());
    if (len && expected() >= len) gap = 0;
    if (cur.mine) { if (gap > SEEK_GAP && !sending) sendState(); }
    else btnSync.hidden = !(gap > LATE_GAP || media.playing() !== cur.playing) || (len && expected() >= len);
  }, 5000);

  function join() {
    if (!cur || media) return;
    btnJoin.hidden = true; stage.hidden = false; stage.classList.toggle("is-audio", cur.media === "audio"); say(L.loading);
    var mine = serial;
    media = (cur.media === "yt" ? youtubePlayer : htmlPlayer)(cur, function () {
      if (mine !== serial || !media) return;
      media.ready = true; describe(); applied = cur.v; follow(true);
    }, changed);
  }
  function clear() {
    serial++; clearTimeout(eventTimer); dirty = false;
    if (media) media.destroy();
    media = null; stage.innerHTML = ""; stage.hidden = true; btnJoin.hidden = true; btnSync.hidden = true; btnStop.hidden = true;
  }
  function describe() {
    say((cur.mine ? L.leading : L.showing).replace("{name}", cur.who || "").replace("{title}", cur.title || ""));
  }
  function update(s, joinNow) {
    if (!s || !s.on) { if (cur) { clear(); cur = null; say(L.none); castleStage("player", false); } return; }
    if (cur && s.v < cur.v) return;                         // an older answer that arrived late
    if (sending && s.mine && cur && s.src === cur.src) return;   // the leader's own change is on its way
    var fresh = !cur || cur.src !== s.src || cur.mine !== s.mine;
    if (fresh) clear();
    cur = s; got = Date.now();
    btnStop.hidden = !(s.mine || box.dataset.manage === "true");
    if (fresh) { describe(); if (joinNow) join(); else btnJoin.hidden = false; castleStage("player", true); return; }
    if (!s.mine && media && s.v !== applied) { applied = s.v; follow(); }
  }
  document.addEventListener("castle:room-state", function (e) { update(e.detail.player); });
  btnJoin.addEventListener("click", join);
  btnSync.addEventListener("click", function () { follow(true); });
  btnStop.addEventListener("click", function () {
    post("/stop").then(function (r) { if (r.ok) update(null); refresh(); }).catch(function () { say(L.error, true); });
  });
  if (form) form.addEventListener("submit", function (e) {
    e.preventDefault();
    var pick = form.querySelector("select"), url = form.querySelector("input[type=url]"), body = {};
    if (url.value.trim()) body.url = url.value.trim();
    else if (pick && pick.value) body.lesson_id = +pick.value;
    else { say(L.choose, true); return; }
    var btn = form.querySelector("button"); btn.disabled = true;
    post("", body).then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) {
        if (!res.ok) { say(res.d.error === "bad_link" ? L.bad_link : L.error, true); return; }
        clear(); cur = null; form.reset(); update(res.d.player, true); refresh();
      }).catch(function () { say(L.error, true); }).then(function () { btn.disabled = false; });
  });
})();
