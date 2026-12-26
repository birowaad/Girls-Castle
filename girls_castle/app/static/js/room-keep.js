// Keeps the call alive while she looks at other pages of the platform (needs voice.js).
// A normal link would unload this page and cut the call. So while she is in a call, a link opens its page in a frame
// that covers the room, the room page itself stays loaded underneath, and a small window shows the call: time,
// cameras, microphone, raised hand, "back to the session". The address bar, Back and Forward follow the frame.
(function () {
  var call = window.castleCall, room = document.getElementById("room"), mini = document.querySelector("[data-mini]");
  if (!call || !room || !mini) return;
  var roomUrl = location.pathname, roomTitle = document.title, frame = null, away = [], timer = null, unread = 0, leaving = false;
  var $ = function (s) { return mini.querySelector(s); };
  var note = $("[data-m-note]"), cams = $("[data-m-cams]"), mute = $("[data-m-mute]"), handB = $("[data-m-hand]"),
      leave = $("[data-m-leave]"), backB = $("[data-m-back]"), closeB = $("[data-m-close]"), done = $("[data-m-summary]"),
      time = $("[data-m-time]"), badge = $("[data-m-chat]");
  var reacted = "", pip = null, FILE = /\/(files?|session-file|live)\/\d+/;      // files and outside meetings still open in a tab of their own
  var ROOM = /^\/practice\/room\/\d+\/?$/, OUT = /^\/(auth\/(logout|login)|practice\/room\/\d+\/(leave|close))\/?$/;
  var L = JSON.parse(mini.dataset.labels);
  document.body.insertBefore(mini, document.body.firstChild);

  function holding() { return call.active() || !!(window.castleRecording && castleRecording.pending()); }
  function go(url) { leaving = true; location.href = url; }          // she is really moving: no "leave the page?" question
  function samePath(p) { return p.replace(/\/$/, "") === roomUrl.replace(/\/$/, ""); }

  // ------------------------------------------------------------------ the frame over the room
  function build() {
    if (frame) return;
    frame = document.createElement("iframe");
    frame.name = "castle-page"; frame.className = "room-page"; frame.title = L.page;
    frame.allow = "microphone; camera; autoplay; fullscreen; clipboard-write; web-share; display-capture";
    frame.addEventListener("load", loaded);
    document.body.insertBefore(frame, pip ? document.body.firstChild : mini.nextSibling);
    // the room underneath: still running, but out of reach of the keyboard and screen readers
    away = Array.prototype.filter.call(document.body.children, function (el) {
      return el !== frame && el !== mini && !el.inert && !el.matches("[data-r-sheet]") && !/^(SCRIPT|STYLE|LINK)$/.test(el.tagName) && el.id !== "gc-live" && el.id !== "gc-alert";
    });
    away.forEach(function (el) { el.inert = true; });
    document.documentElement.classList.add("has-room-page");
    mini.hidden = false; unread = 0; draw(); timer = setInterval(draw, 1000);
  }
  function open(url, push) {
    build();
    if (push) history.pushState({ roomPage: 1 }, "", url);
    // replace: the frame's first page is not a step of its own for the Back button
    frame.contentWindow.location.replace(url);
  }
  function back(push) {
    if (!frame) return;
    clearInterval(timer); frame.remove(); frame = null;
    away.forEach(function (el) { el.inert = false; }); away = [];
    document.documentElement.classList.remove("has-room-page");
    mini.hidden = !pip; cams.textContent = ""; document.title = roomTitle;
    if (push) history.pushState(holding() ? { roomTop: 1 } : null, "", roomUrl);
    var h = room.querySelector("h1"); if (h) { h.tabIndex = -1; h.focus(); }
  }
  function loaded() {
    if (!frame) return;
    var w = frame.contentWindow, path, href;
    try { path = w.location.pathname; href = w.location.href; if (href === "about:blank") return; }
    catch (e) { return; }                                          // another site: it does not allow frames anyway
    if (samePath(path)) { back(true); return; }
    if (ROOM.test(path) || /^\/auth\/login/.test(path)) { go(href); return; }   // another session, or signed out
    history.replaceState({ roomPage: 1 }, "", href);
    document.title = w.document.title;
    if (document.activeElement === document.body) frame.focus();
    watch(w);
  }
  window.addEventListener("popstate", function (e) {
    var page = e.state && e.state.roomPage;
    if (frame && !page) { back(false); guard(); }
    else if (!frame && page) { if (holding()) open(location.href, false); else location.reload(); }
    else if (!frame && holding() && !location.hash && !(e.state && e.state.roomTop)) open(before(), true);
  });
  // The phone's Back button on the room itself used to unload it and cut the call. A second history step for the room
  // catches it: Back then shows the page she came from, over the room, like any link.
  function guard() {
    if (holding() && !frame && !(history.state && history.state.roomTop)) history.pushState({ roomTop: 1 }, "", roomUrl);
  }
  function before() {
    try {
      var u = new URL(document.referrer);
      if (u.origin === location.origin && !ROOM.test(u.pathname) && !/^\/auth\//.test(u.pathname)) return u.href;
    } catch (e) {}
    return "/practice/";
  }
  document.addEventListener("castle:call-start", function () { leaving = false; guard(); });
  // Closing or refreshing the page during the call: the browser asks her first (computers and Android; iPhone never asks).
  window.addEventListener("beforeunload", function (e) { if (call.active() && !leaving) { e.preventDefault(); e.returnValue = ""; } });

  // ------------------------------------------------------------------ links and forms, in the room and in the frame
  // On window, after the page's own handlers: whatever they already handled (defaultPrevented) is left alone.
  function watch(w) {
    w.addEventListener("click", function (e) {
      if (e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      var a = e.target.closest && e.target.closest("a[href]");
      if (!a || !/^https?:$/.test(a.protocol) || a.hasAttribute("download")) return;
      var blank = a.target && a.target !== "_self";
      if (blank && (!holding() || a.origin !== location.origin || FILE.test(a.pathname))) return;
      if (a.origin !== location.origin) { if (holding()) { a.target = "_blank"; a.rel = "noopener"; } return; }
      if (a.hash && a.pathname === w.location.pathname && a.search === w.location.search) return;   // inside the same page
      if (!holding()) { if (w !== window) { e.preventDefault(); go(a.href); } return; }
      if (samePath(a.pathname)) { e.preventDefault(); back(true); return; }
      if (ROOM.test(a.pathname)) { e.preventDefault(); go(a.href); return; }  // moving to another session
      if (w === window) { e.preventDefault(); open(a.href, true); }
      else if (blank) { e.preventDefault(); w.location.href = a.href; }
    });
    w.addEventListener("submit", function (e) {
      var f = e.target;
      if (e.defaultPrevented || !holding() || f.method === "dialog" || (f.target && f.target !== "_self")) return;
      var path = new URL(f.action, w.location.href).pathname;
      if (OUT.test(path) && window.castleRecording && castleRecording.hold(f)) { e.preventDefault(); return; }   // save it first
      if (OUT.test(path)) { leaving = true; forget(); if (w !== window) f.target = "_top"; return; }
      if (w !== window) return;
      if (f.hasAttribute("data-live")) { e.preventDefault(); live(f); return; }
      build(); history.pushState({ roomPage: 1 }, "", location.href);
      f.target = frame.name; setTimeout(function () { f.removeAttribute("target"); }, 0);
    });
  }
  watch(window);

  // The host's own buttons (more minutes, breakout rooms) used to reload the room: update only their parts.
  function live(f) {
    var b = f.querySelector("button"); if (b) b.disabled = true;
    fetch(f.action, { method: "POST", credentials: "same-origin", body: new FormData(f) })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, "text/html"), msg = doc.querySelector(".flash");
        document.querySelectorAll("[data-part]").forEach(function (el) {
          var fresh = doc.querySelector('[data-part="' + el.dataset.part + '"]');
          if (fresh) el.replaceWith(document.importNode(fresh, true));
        });
        if (msg && window.castleAnnounce) castleAnnounce(msg.textContent.trim());
        document.dispatchEvent(new CustomEvent("castle:chat-poll"));     // brings the new time left
      }).catch(function () { if (b) b.disabled = false; });
  }

  // ------------------------------------------------------------------ the small window
  function draw() {
    if (!frame && !pip) return;
    var on = call.active(), t = room.querySelector("[data-timer]"), rec = window.castleRecording;
    var peers = on ? call.peers() : [], hands = peers.filter(function (p) { return p.hand; });
    time.textContent = on && t && !t.hidden ? room.querySelector("[data-timer-text]").textContent : "";
    note.textContent = on && reacted ? reacted :
      !on ? (rec && rec.pending() ? L.rec_save : L.ended)
      : rec && rec.asking() ? L.rec_ask
      : hands.length ? L.hand_up.replace("{name}", hands[0].name)
      : peers.length ? L.in_call.replace("{n}", peers.length + 1) : L.alone;
    mini.classList.toggle("is-ended", !on);
    [mute, handB, leave].forEach(function (b) { b.hidden = !on; });
    closeB.hidden = on || !!(rec && rec.pending());
    mute.querySelector("[data-l]").textContent = call.blocked() ? call.labels.mic_off_btn : call.muted() ? L.unmute : L.mute; mute.setAttribute("aria-pressed", call.muted() ? "true" : "false");
    handB.setAttribute("aria-pressed", call.hand() ? "true" : "false");
    handB.querySelector("[data-l]").textContent = call.handText();
    badge.hidden = !unread; badge.textContent = "💬 " + unread;
    // up to two of the others' cameras, from the streams the room already receives
    var src = on ? Array.prototype.slice.call(room.querySelectorAll(".v-tile:not(.v-me) video"), 0, 2) : [];
    while (cams.children.length > src.length) cams.lastChild.remove();
    src.forEach(function (v, i) {
      var c = cams.children[i];
      if (!c) { c = document.createElement("video"); c.muted = true; c.autoplay = true; c.playsInline = true; cams.appendChild(c); }
      if (c.srcObject !== v.srcObject) { c.srcObject = v.srcObject; c.play().catch(function () {}); }
    });
  }
  var press = function (sel) { return function () { var b = room.querySelector(sel); if (b) b.click(); draw(); }; };
  mute.addEventListener("click", press("[data-v-mute]"));
  handB.addEventListener("click", press("[data-v-hand]"));
  leave.addEventListener("click", press("[data-v-leave]"));
  backB.addEventListener("click", function () { if (pip) { window.focus(); pip.close(); } if (frame) back(true); });
  closeB.addEventListener("click", function () { if (pip) pip.close(); mini.hidden = true; });
  document.addEventListener("castle:call", draw);
  var reactedOff = null;          // someone's reaction, for a few seconds
  document.addEventListener("castle:react", function (e) {
    reacted = e.detail.emoji + " " + e.detail.name; draw();
    clearTimeout(reactedOff); reactedOff = setTimeout(function () { reacted = ""; draw(); }, 4000);
  });
  document.addEventListener("castle:chat", function (e) { if (frame) { unread += e.detail.n; draw(); } });
  // The call ended while she is on another page: do not pull her away from what she is doing there.
  document.addEventListener("castle:call-end", function () { draw(); forget(); });
  document.addEventListener("castle:call-summary", function (e) {
    if (!frame) return;
    e.preventDefault(); done.href = e.detail.url; done.hidden = false; draw();
  });
  document.addEventListener("castle:room-reload", function (e) { if (frame) e.preventDefault(); else leaving = true; });

  // ------------------------------------------------------------------ the same window above her other programs
  // Chrome and Edge on a computer only. By its button, or by itself when she moves to another tab (the browser asks us).
  var pipB = room.querySelector("[data-v-pip]"), canPip = "documentPictureInPicture" in window && window.top === window;
  function float() {
    if (!canPip || pip || !call.active()) return Promise.resolve();
    return documentPictureInPicture.requestWindow({ width: 300, height: 260 }).then(function (w) {
      pip = w; w.document.title = roomTitle;
      w.document.documentElement.lang = document.documentElement.lang; w.document.documentElement.dir = document.documentElement.dir;
      w.document.documentElement.className = ["a11y", "dark"].filter(function (c) { return document.documentElement.classList.contains(c); }).join(" ");
      document.querySelectorAll('link[rel="stylesheet"]').forEach(function (l) {
        var c = w.document.createElement("link"); c.rel = "stylesheet"; c.href = l.href; w.document.head.appendChild(c);
      });
      mini.style.transform = ""; mini.classList.add("is-pip"); mini.hidden = false; w.document.body.appendChild(mini);
      var beat = setInterval(draw, 1000); draw();
      w.addEventListener("pagehide", function () {
        clearInterval(beat); pip = null;
        mini.classList.remove("is-pip"); mini.hidden = !frame; document.body.insertBefore(mini, document.body.firstChild);
        draw();
      });
    });
  }
  if (canPip) {
    pipB.addEventListener("click", function () { if (pip) pip.close(); else float().catch(function () {}); });
    document.addEventListener("castle:call-start", function () { pipB.hidden = false; });
    document.addEventListener("castle:call-end", function () { pipB.hidden = true; if (pip && !frame) pip.close(); });
    try { navigator.mediaSession.setActionHandler("enterpictureinpicture", function () { float().catch(function () {}); }); } catch (e) {}
  }
  // A platform link opened from outside while the installed app is in a call (app.js): over the room, like any link.
  window.castleKeep = { open: function (url) {
    var u = new URL(url, location.href);
    if (!holding() || ROOM.test(u.pathname) && !samePath(u.pathname)) go(u.href);
    else if (samePath(u.pathname)) { if (frame) back(true); }
    else open(u.href, true);
  } };

  // drag it out of the way (mouse or finger, by its title bar)
  (function () {
    var bar = $("[data-m-bar]"), x = 0, y = 0, from = null;
    bar.addEventListener("pointerdown", function (e) {
      if (pip || e.target.closest("button, a")) return;
      from = { px: e.clientX - x, py: e.clientY - y, box: mini.getBoundingClientRect(), x: x, y: y };
      bar.setPointerCapture(e.pointerId);
    });
    bar.addEventListener("pointermove", function (e) {
      if (!from) return;
      var b = from.box, nx = e.clientX - from.px, ny = e.clientY - from.py;
      x = Math.min(Math.max(nx, from.x - b.left + 6), from.x + innerWidth - b.right - 6);
      y = Math.min(Math.max(ny, from.y - b.top + 6), from.y + innerHeight - b.bottom - 6);
      mini.style.transform = "translate(" + x + "px," + y + "px)";
    });
    ["pointerup", "pointercancel"].forEach(function (n) { bar.addEventListener(n, function () { from = null; }); });
    window.addEventListener("resize", function () { x = y = 0; mini.style.transform = ""; });
  })();

  // ------------------------------------------------------------------ if this page is closed or reloaded anyway
  // Every page then shows "Back to the session" for a few minutes (app.js).
  function remember(left) {
    try { localStorage.setItem("gc-room", JSON.stringify({ url: roomUrl, title: room.querySelector("h1").textContent, at: Date.now(), left: left })); } catch (e) {}
  }
  function forget() { try { localStorage.removeItem("gc-room"); } catch (e) {} }
  document.addEventListener("castle:call", function () { remember(false); });
  window.addEventListener("pagehide", function () { if (call.active() && !leaving) remember(true); });
})();
