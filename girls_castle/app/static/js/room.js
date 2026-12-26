// Practice room: text chat by polling (works on any host), audio-only voice room on demand.
(function () {
  var root = document.getElementById("room");
  if (!root) return;
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var log = root.querySelector("[data-log]"), last = 0, manage = root.dataset.canManage === "true";
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; }
  function add(m) {
    var row = el("div", "post");
    row.style.padding = "10px 12px"; row.style.alignSelf = m.mine ? "flex-end" : "flex-start"; row.style.maxWidth = "85%";
    if (m.mine) row.style.background = "var(--d-tint-2, #fbd9d1)";
    var meta = el("div", "post-meta", m.user + " · " + m.time);
    var body = el("div", null, m.body); body.setAttribute("dir", "auto"); body.style.whiteSpace = "pre-line";
    row.appendChild(meta); row.appendChild(body);
    if (manage) {
      var h = el("button", "btn btn-ghost", root.dataset.hideLabel); h.type = "button"; h.style.minHeight = "28px";
      h.addEventListener("click", function () {
        fetch(root.dataset.hide.replace("/0/", "/" + m.id + "/"), { method: "POST", headers: { "X-CSRFToken": csrf } }).then(function () { row.remove(); });
      });
      row.appendChild(h);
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
    if (busy) return; busy = true;
    fetch(root.dataset.messages + "?after=" + last, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        errors = 0;
        var atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
        var fresh = first ? 0 : d.messages.filter(function (m) { return !m.mine; }).length;
        first = false;
        d.messages.forEach(function (m) { add(m); last = Math.max(last, m.id); });
        if (fresh) document.dispatchEvent(new CustomEvent("castle:chat", { detail: { n: fresh } }));
        quiet = d.messages.length ? 0 : quiet + 1;
        if (d.messages.length && atBottom) log.scrollTop = log.scrollHeight;
        if (d.files) document.dispatchEvent(new CustomEvent("castle:files", { detail: { v: d.files } }));
        if (typeof d.left === "number") syncTimer(d.left, d.open);
      }).catch(function () { errors++; })
      .then(function () { busy = false; schedule(); });
  }
  // Room timer: counts down on the phone itself (no extra network), corrected by each chat poll.
  // A gentle note 2 minutes before the end; at zero the server closes the room and the page reloads.
  var timerBox = root.querySelector("[data-timer]"), timerText = root.querySelector("[data-timer-text]");
  var warnBox = root.querySelector("[data-timer-warn]"), endAt = null, warned = false, ended = false;
  function fmt(s) { var m = Math.floor(s / 60), r = s % 60; return m + ":" + (r < 10 ? "0" : "") + r; }
  function tick() {
    if (endAt === null || ended) return;
    var left = Math.max(0, Math.round((endAt - Date.now()) / 1000));
    if (timerBox) { timerBox.hidden = left > 3600; timerText.textContent = fmt(left); timerBox.classList.toggle("is-soon", left <= 120); }
    var extend = root.querySelector("[data-extend]");     // "+5 min" appears in the last 10 minutes
    if (extend) extend.hidden = left > 600 || left === 0;
    if (left > 120 && warned) { warned = false; warnBox.hidden = true; }       // she added minutes
    if (left <= 120 && left > 0 && !warned && warnBox) { warned = true; warnBox.textContent = root.dataset.warn; warnBox.hidden = false; }
    if (left === 0) { ended = true; if (warnBox) { warnBox.textContent = root.dataset.ended; warnBox.hidden = false; warnBox.classList.add("is-end"); }
      setTimeout(function () {
        // not while she is reading another page over the room, or has a recording to save (room-keep.js, room-record.js)
        if (document.dispatchEvent(new CustomEvent("castle:room-reload", { cancelable: true }))) location.reload();
      }, 4000); }
  }
  function syncTimer(left, open) {
    if (!root.dataset.left) return;
    if (!open) left = 0;
    endAt = Date.now() + left * 1000; tick();
  }
  if (root.dataset.left) { endAt = Date.now() + (+root.dataset.left) * 1000; tick(); setInterval(tick, 1000); }
  document.addEventListener("visibilitychange", function () { if (!document.hidden) { quiet = 0; clearTimeout(timer); poll(); } });
  window.addEventListener("online", function () { errors = 0; clearTimeout(timer); poll(); });
  document.addEventListener("castle:chat-poll", function () { clearTimeout(timer); poll(); });
  poll();
  var form = root.querySelector("[data-send]");
  if (form) form.addEventListener("submit", function (e) {
    e.preventDefault();
    var input = form.querySelector("input"), body = input.value.trim();
    if (!body) return;
    input.value = "";
    fetch(root.dataset.messages, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify({ body: body }) })
      .then(function (r) { if (!r.ok) throw new Error(r.status); quiet = 0; clearTimeout(timer); poll(); setTimeout(function () { log.scrollTop = log.scrollHeight; }, 300); })
      .catch(function () { input.value = body; });  // keep the text so she can resend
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
