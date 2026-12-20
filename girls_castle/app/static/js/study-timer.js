// Tower 2 self-study timer (app/study.py). Counts only ACTIVE seconds: the page must be visible and she must have
// touched, typed or scrolled in the last few minutes (a playing video or a focused video frame also counts).
// Nothing is sent while it runs; one small request when she presses "I finished", or a beacon if she leaves.
(function () {
  var box = document.getElementById("study-timer");
  if (!box) return;
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var q = function (s) { return box.querySelector(s); };
  var go = q("[data-go]"), stop = q("[data-stop]"), run = q("[data-run]"), clock = q("[data-clock]"),
      state = q("[data-state]"), idleBox = q("[data-idle-box]"), msg = q("[data-msg]"), left = q("[data-left]");
  var idleMs = (parseInt(box.dataset.idle, 10) || 5) * 60000;
  var finishUrl = null, active = 0, lastTouch = Date.now(), timer = null, idle = false, sent = false;

  function touch() { lastTouch = Date.now(); }
  ["pointerdown", "keydown", "scroll", "touchstart", "mousemove"].forEach(function (ev) {
    window.addEventListener(ev, touch, { passive: true });
  });
  function mediaPlaying() {
    var m = document.querySelectorAll("video, audio");
    for (var i = 0; i < m.length; i++) if (!m[i].paused && !m[i].ended) return true;
    var a = document.activeElement;      // a YouTube frame takes the focus while she watches
    return !!(a && a.tagName === "IFRAME");
  }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function show() {
    var m = Math.floor(active / 60), s = active % 60;
    clock.textContent = (m >= 60 ? Math.floor(m / 60) + ":" + pad(m % 60) : pad(m)) + ":" + pad(s);
  }
  function tick() {
    if (idle) return;
    if (document.visibilityState !== "visible") { state.textContent = q("[data-paused-label]").textContent; return; }
    if (mediaPlaying()) touch();
    if (Date.now() - lastTouch > idleMs) { idle = true; idleBox.hidden = false; return; }
    state.textContent = q("[data-running-label]").textContent;
    active += 1; show();
  }
  function say(text) { msg.textContent = text; msg.hidden = false; }

  go.addEventListener("click", function () {
    go.disabled = true; msg.hidden = true;
    fetch(box.dataset.start, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: "{}" })
      .then(function (r) { if (!r.ok) throw r; return r.json(); })
      .then(function (d) {
        finishUrl = d.finish; active = 0; sent = false; idle = false; touch(); show();
        run.hidden = false; stop.hidden = false; go.hidden = true; idleBox.hidden = true;
        timer = setInterval(tick, 1000);
      })
      .catch(function () { go.disabled = false; say(box.dataset.msgError); });
  });
  q("[data-resume]").addEventListener("click", function () { idle = false; idleBox.hidden = true; touch(); });

  function done(d) {
    var text = box.dataset["msg" + ({ ok: "Added", short: "Short", cap: "Cap", closed: "Closed" }[d.reason] || "Closed")];
    if (d.reason === "cap" && d.minutes) text = box.dataset.msgAdded + " " + text;
    say(text.replace("{n}", d.minutes).replace("{t}", d.course_total_label || ""));
    if (left && typeof d.today_left === "number") left.textContent = left.textContent.replace(/\d+/, d.today_left);
    run.hidden = true; stop.hidden = true; go.hidden = false; go.disabled = false;
  }
  stop.addEventListener("click", function () {
    if (!finishUrl) return;
    clearInterval(timer); stop.disabled = true;
    fetch(finishUrl, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify({ seconds: active }) })
      .then(function (r) { if (!r.ok) throw r; return r.json(); })
      .then(function (d) { sent = true; finishUrl = null; stop.disabled = false; done(d); })
      .catch(function () { stop.disabled = false; timer = setInterval(tick, 1000); say(box.dataset.msgError); });
  });
  // she leaves the page with the timer running: send what she studied (the server applies the same rules)
  window.addEventListener("pagehide", function () {
    if (!finishUrl || sent || !navigator.sendBeacon) return;
    var f = new FormData(); f.append("csrf_token", csrf); f.append("seconds", active);
    navigator.sendBeacon(finishUrl, f); sent = true;
  });
})();
