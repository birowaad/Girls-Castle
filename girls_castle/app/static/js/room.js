// Practice room: text chat by polling (works on any host), audio-only voice room on demand.
(function () {
  var root = document.getElementById("room");
  if (!root) return;
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var log = root.querySelector("[data-log]"), last = 0, manage = root.dataset.canManage === "true";
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; }
  var chat = root.querySelector("[data-chat]"), L = JSON.parse(chat.dataset.labels), runs = chat.dataset.runs === "true";
  var pinBox = chat.querySelector("[data-pinned]"), note = chat.querySelector("[data-chat-note]"), form = root.querySelector("[data-send]");
  var quickBox = chat.querySelector("[data-quick]"), pinned = null, quietIds = [];
  function send(url, body) {
    return fetch(url, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(body || {}) })
      .then(function (r) { if (!r.ok) { var e = new Error(r.status); e.status = r.status; throw e; } return r; });
  }
  function soon() { quiet = 0; clearTimeout(timer); poll(); }
  function say(text) { if (note) { note.textContent = text || ""; note.hidden = !text; } }
  function tool(row, name, act) {
    var b = el("button", "rc-tool", L[name]); b.type = "button"; b.dataset.tool = name;
    b.addEventListener("click", function () {
      b.disabled = true;
      Promise.resolve(act()).then(function () { say(""); soon(); }, function () { say(L.failed); }).then(function () { b.disabled = false; });
    });
    row.appendChild(b); return b;
  }
  // The stage above the call buttons: a shared screen (screen-lite.js) or a lesson (room-player.js), the same place for the
  // one who shares and for the others. It comes into view when something opens, unless she is writing.
  window.castleStage = function (name, on) {
    var stage = root.querySelector("[data-stage]"), part = stage.querySelector('[data-stage-part="' + name + '"]');
    if (part.hidden === !on) return;
    var at = document.activeElement, writing = at && at.matches("[data-send] input") && at.value, was = writing && at.getBoundingClientRect().top;
    part.hidden = !on;
    var any = !!stage.querySelector(".st-part:not([hidden])");
    stage.hidden = !any; root.querySelector("[data-v-panel]").classList.toggle("has-stage", any);
    if (writing) window.scrollBy({ top: at.getBoundingClientRect().top - was, behavior: "instant" });   // her line stays where it was
    else if (on) castleFront();
  };
  // The call, from its top edge, right under the site's bar: when she joins, opens her camera, or something is shown.
  window.castleFront = function () {
    var head = document.querySelector(".app-top, .site-header"), gap = root.querySelector("[data-v-panel]").getBoundingClientRect().top - (head ? head.offsetHeight : 0) - 8;
    if (Math.abs(gap) > 40) window.scrollBy({ top: gap, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  };
  document.addEventListener("castle:call-start", function () { castleFront(); });
  // What the host decided, on the page as it is now: the pinned comment, removed comments, members whose comments she stopped.
  function rules(d) {
    pinned = d.pinned; pinBox.hidden = !pinned;
    if (pinned) { pinBox.querySelector("[data-pin-who]").textContent = pinned.user + ":"; pinBox.querySelector("[data-pin-text]").textContent = pinned.body; }
    d.hidden.forEach(function (id) { var r = log.querySelector('[data-id="' + id + '"]'); if (r) r.remove(); });
    quietIds = d.quiet;
    log.querySelectorAll('[data-tool="pin"], [data-tool="quiet"]').forEach(function (b) {
      var row = b.closest("[data-id]"), on = b.dataset.tool === "pin" ? !!pinned && pinned.id === +row.dataset.id : quietIds.indexOf(+row.dataset.uid) !== -1;
      b.textContent = L[(on ? "un" : "") + b.dataset.tool]; b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    if (!form) return;
    var was = form.dataset.quiet === "1";
    if (d.me_quiet === was) return;
    form.dataset.quiet = d.me_quiet ? "1" : "";
    form.querySelectorAll("input, button").forEach(function (x) { x.disabled = d.me_quiet; });
    quickBox.hidden = d.me_quiet; say(d.me_quiet ? L.me_quiet : "");
    var reacts = root.querySelector("[data-v-react]");
    if (reacts) reacts.querySelectorAll("button").forEach(function (x) { x.disabled = d.me_quiet; });
  }
  function add(m) {
    var row = el("div", "post"); row.dataset.id = m.id; row.dataset.uid = m.uid;
    row.style.padding = "10px 12px"; row.style.alignSelf = m.mine ? "flex-end" : "flex-start"; row.style.maxWidth = "85%";
    if (m.mine) row.style.background = "var(--d-tint-2, #fbd9d1)";
    var meta = el("div", "post-meta", m.user + " · " + m.time);
    var body = el("div", null, m.body); body.setAttribute("dir", "auto"); body.style.whiteSpace = "pre-line";
    row.appendChild(meta); row.appendChild(body);
    if (manage || runs) {
      var tools = el("div", "rc-tools"); row.appendChild(tools);
      if (runs) tool(tools, "pin", function () { return send(chat.dataset.pin.replace("/0/", "/" + m.id + "/"), { on: !(pinned && pinned.id === m.id) }); });
      if (manage) tool(tools, "hide", function () { return send(root.dataset.hide.replace("/0/", "/" + m.id + "/")).then(function () { row.remove(); }); });
      if (runs && !m.mine && !m.host) tool(tools, "quiet", function () {
        var on = quietIds.indexOf(m.uid) === -1;
        if (on && !window.confirm(L.quiet_sure.replace("{name}", m.user))) return;
        return send(chat.dataset.quiet, { user: m.uid, on: on });
      });
    }
    log.appendChild(row);
  }
  // Adaptive polling to save data: every 3s while the chat is active, slowing to 10s when quiet,
  // 30s when the page is in the background, and backing off after network errors.
  var quiet = 0, errors = 0, timer = null, busy = false, first = true;
  function nextDelay() {
    if (errors) return Math.min(3000 * Math.pow(2, errors - 1), 30000);
    if (document.hidden) return 30000;
    return quiet < 5 ? 3000 : (quiet < 20 ? 6000 : 10000);
  }
  function schedule() { clearTimeout(timer); timer = setTimeout(poll, nextDelay()); }
  function poll() {
    if (busy || moving) return; busy = true;
    fetch(root.dataset.messages + "?after=" + last, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        errors = 0;
        var atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
        var news = first ? [] : d.messages.filter(function (m) { return !m.mine; });
        first = false;
        d.messages.forEach(function (m) { add(m); last = Math.max(last, m.id); });
        rules(d);
        if (news.length) document.dispatchEvent(new CustomEvent("castle:chat", { detail: { n: news.length, last: news[news.length - 1] } }));
        quiet = d.messages.length ? 0 : quiet + 1;
        if (d.messages.length && atBottom) log.scrollTop = log.scrollHeight;
        if (d.move) { move(d.move); return; }
        if (d.partner) partner(d.partner);
        extension(d.extend);
        if (d.wheel) { spin = d.wheel.id; document.dispatchEvent(new CustomEvent("castle:wheel", { detail: d.wheel })); }
        if (d.files) document.dispatchEvent(new CustomEvent("castle:files", { detail: { v: d.files } }));
        if (typeof d.left === "number") syncTimer(d.left, d.open);
      }).catch(function () { errors++; })
      .then(function () { busy = false; schedule(); });
  }
  // A tower challenge with many members: the server gives her a small room (app/tower_rooms.py). Her call goes on there.
  var moving = false;
  function move(url) {
    if (moving) return; moving = true;
    if (window.castleAway) castleAway.moveTo(url);
    if (window.castleKeep) castleKeep.open(url); else location.href = url;
  }
  // Partner call: a partner is missing. The server says what to show; the button moves her to another pair's room.
  var pBox = root.querySelector("[data-partner]"), pText = pBox && pBox.querySelector("[data-partner-text]"),
      pBtn = pBox && pBox.querySelector("button"), pBusy = false;
  function partner(p) {
    if (!pBox || pBusy) return;
    pBox.hidden = !p.text; pBtn.hidden = !p.can;
    if (pText.textContent !== p.text) pText.textContent = p.text;
  }
  if (pBox) pBox.addEventListener("submit", function (e) {
    e.preventDefault(); if (pBusy) return;
    pBusy = pBtn.disabled = true;
    fetch(pBox.action, { method: "POST", credentials: "same-origin", headers: { Accept: "application/json" }, body: new FormData(pBox) })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        pText.textContent = d.text;
        if (d.url) { if (window.castleKeep) castleKeep.open(d.url); else location.href = d.url; return; }
        pBusy = pBtn.disabled = false;
      }).catch(function () { pText.textContent = L.failed; pBusy = pBtn.disabled = false; });
  });
  // Partner call: "extend the call". Everyone in it has the button, and reads who added the minutes.
  var xBox = root.querySelector("[data-ext]"), xText = xBox && xBox.querySelector("[data-ext-text]"),
      xBtn = xBox && xBox.querySelector("[data-ext-btn]"), xExtra = 0, xBusy = false;
  function extension(x) {
    if (!xBox || xBusy) return;
    xBox.hidden = !x; if (!x) return;
    xExtra = x.extra; xBtn.hidden = !x.can;
    if (xText.textContent !== x.text) xText.textContent = x.text;
  }
  if (xBtn) xBtn.addEventListener("click", function () {
    if (xBusy) return;
    xBusy = xBtn.disabled = true;
    send(xBox.dataset.url, { extra: xExtra }).then(function (r) { return r.json(); })
      .then(function (d) { xBusy = false; extension(d.extend); syncTimer(d.left, d.open); },
            function () { xBusy = false; xText.textContent = L.failed; })
      .then(function () { xBtn.disabled = false; });
  });
  // Room timer: counts down on the phone itself (no extra network), corrected by each chat poll.
  // A gentle note 2 minutes before the end; at zero the server closes the room and the page reloads.
  var timerBox = root.querySelector("[data-timer]"), timerText = root.querySelector("[data-timer-text]");
  var warnBox = root.querySelector("[data-timer-warn]"), endAt = null, warned = false, ended = false, endTimer = null;
  function fmt(s) { var m = Math.floor(s / 60), r = s % 60; return m + ":" + (r < 10 ? "0" : "") + r; }
  function tick() {
    if (endAt === null || ended) return;
    var left = Math.max(0, Math.round((endAt - Date.now()) / 1000));
    if (timerBox) { timerBox.hidden = left > 3600; timerText.textContent = fmt(left); timerBox.classList.toggle("is-soon", left <= 120); }
    if (xBox) { var xl = xBox.querySelector("[data-ext-left]"); xl.textContent = fmt(left); xl.parentNode.classList.toggle("is-soon", left <= 120); }
    var extend = root.querySelector("[data-extend]");     // "+5 min" appears in the last 10 minutes
    if (extend) extend.hidden = left > 600 || left === 0;
    if (left > 120 && warned) { warned = false; warnBox.hidden = true; }       // she added minutes
    if (left <= 120 && left > 0 && !warned && warnBox) { warned = true; warnBox.textContent = root.dataset.warn; warnBox.hidden = false; }
    if (left === 0) { ended = true; if (warnBox) { warnBox.textContent = root.dataset.ended; warnBox.hidden = false; warnBox.classList.add("is-end"); }
      soon();       // someone may have added minutes that this page has not heard of yet: syncTimer goes on then
      endTimer = setTimeout(function () {
        // not while she is reading another page over the room, or has a recording to save (room-keep.js, room-record.js)
        if (document.dispatchEvent(new CustomEvent("castle:room-reload", { cancelable: true }))) location.reload();
      }, 4000); }
  }
  function syncTimer(left, open) {
    if (!timerBox) return;
    if (!open) left = 0;
    if (ended && left > 0) { ended = warned = false; clearTimeout(endTimer); if (warnBox) { warnBox.hidden = true; warnBox.classList.remove("is-end"); } }
    if (endAt === null) setInterval(tick, 1000);       // a partner call: the clock has just started
    endAt = Date.now() + left * 1000; tick();
  }
  if (root.dataset.left) { endAt = Date.now() + (+root.dataset.left) * 1000; tick(); setInterval(tick, 1000); }
  document.addEventListener("visibilitychange", function () { if (!document.hidden) { quiet = 0; clearTimeout(timer); poll(); } });
  window.addEventListener("online", function () { errors = 0; clearTimeout(timer); poll(); });
  document.addEventListener("castle:chat-poll", function () { clearTimeout(timer); poll(); });
  // In a call the voice poll says which comment is the newest, so it shows at once also when the chat was quiet.
  document.addEventListener("castle:call", function (e) { if (!first && !busy && e.detail.chat > last && e.detail.chat !== asked) { asked = e.detail.chat; soon(); } });
  // The question wheel turned (static/js/wheel.js): everyone in the call sees the question within a few seconds.
  document.addEventListener("castle:call", function (e) { if (!first && !busy && e.detail.spin > spin) { spin = e.detail.spin; soon(); } });
  var asked = 0, spin = 0;
  poll();
  function comment(body) {
    return send(root.dataset.messages, { body: body })
      .then(function () { say(""); soon(); setTimeout(function () { log.scrollTop = log.scrollHeight; }, 300); },
            function (e) { if (e.status === 403) soon(); else say(L.failed); throw e; });
  }
  var pinOff = chat.querySelector("[data-unpin]");
  if (pinOff) pinOff.addEventListener("click", function () {
    if (pinned) send(chat.dataset.pin.replace("/0/", "/" + pinned.id + "/"), { on: false }).then(soon, function () { say(L.failed); });
  });
  if (quickBox) quickBox.addEventListener("click", function (e) {
    var b = e.target.closest("button"); if (!b || b.disabled) return;
    b.disabled = true; setTimeout(function () { b.disabled = false; }, 3000);       // not the same words twice by a double tap
    comment(b.textContent).catch(function () {});
  });
  if (form) form.addEventListener("submit", function (e) {
    e.preventDefault();
    var input = form.querySelector("input"), body = input.value.trim();
    if (!body) return;
    input.value = "";
    comment(body).catch(function () { input.value = body; });  // keep the text so she can resend
  });
  var vb = root.querySelector("[data-voice]"), frame = root.querySelector("[data-voice-frame]");
  if (vb) vb.addEventListener("click", function () {
    if (!frame.hidden) { frame.innerHTML = ""; frame.hidden = true; return; }
    var f = document.createElement("iframe");
    f.src = vb.dataset.src; f.allow = "microphone; autoplay; display-capture";  // no camera permission requested
    f.title = vb.textContent; f.style.width = "100%"; f.style.height = "420px"; f.style.border = "0"; f.style.borderRadius = "16px";
    frame.appendChild(f); frame.hidden = false;
  });
})();
