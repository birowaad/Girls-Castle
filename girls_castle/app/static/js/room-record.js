// Session recording in a practice room (needs voice.js). Voices only, never the cameras.
// - The room's host, a trainer or staff records, in her own browser: the file never goes to the server, she saves it
//   on her device. Small on purpose (~14 MB an hour).
// - Everyone in the call sees who is recording. A member's voice is put in the file only after she agrees, and she can
//   change her mind at any moment. While a member who did not agree is speaking, the recorder's own microphone is
//   silenced in the file, so the voice does not slip in through her loudspeaker.
(function () {
  var box = document.querySelector("[data-voicebox]"), call = window.castleCall;
  if (!box || !call) return;
  var L = call.labels, $ = function (s) { return box.querySelector(s); };
  var btn = $("[data-r-toggle]"), note = $("[data-r-note]"), ask = $("[data-r-ask]"), askText = $("[data-r-text]"),
      yesBtn = $("[data-r-yes]"), noBtn = $("[data-r-no]"), result = $("[data-r-result]"), wait = $("[data-r-wait]"), summary = $("[data-r-summary]"),
      sheet = document.querySelector("[data-r-sheet]"), S = function (s) { return sheet.querySelector(s); };   // the sheet: managers only
  var LOUD = 6, HOLD_MS = 700;           // level (of 128) that counts as speaking; how long the microphone stays out after it

  // ------------------------------------------------------------------ every member: who is recording, and her answer
  var answered = {}, agreed = null, shown = null;     // recording id -> true/false; agreed = the id sent with every poll
  call.query.push(function () { return (want ? "&rec=" + want : "") + (agreed ? "&rec_yes=" + agreed : ""); });
  function renderAsk(rec) {
    var other = rec && !rec.mine ? rec : null;
    ask.hidden = !other;
    if (!other) { agreed = null; shown = null; return; }
    var a = answered[other.id];
    askText.textContent = (a === undefined ? L.rec_ask : a ? L.rec_in : L.rec_out).replace("{name}", other.who);
    yesBtn.hidden = a === true; noBtn.hidden = a === false;
    yesBtn.textContent = a === undefined ? L.rec_yes : L.rec_yes_now; noBtn.textContent = a === undefined ? L.rec_no : L.rec_no_now;
    if (shown !== other.id) { shown = other.id; if (window.castleAnnounce) castleAnnounce(askText.textContent, true); }
  }
  function answer(yes) {
    if (!shown) return;
    answered[shown] = yes; agreed = yes ? shown : null;
    renderAsk({ id: shown, who: lastWho }); call.poll();
  }
  var lastWho = "";
  yesBtn.addEventListener("click", function () { answer(true); });
  noBtn.addEventListener("click", function () { answer(false); });

  // ------------------------------------------------------------------ the recorder
  var want = null, rec = null, ctx = null, out = null, micGain = null, nodes = {}, guards = {}, chunks = [], startedAt = 0,
      yes = [], timer = null, quietUntil = 0, saved = true, url = null, next = null;   // next: what she was doing when we asked her to save
  function pending() { return !!rec || !saved; }
  function say(text, bad) { note.textContent = text || ""; note.hidden = !text; note.className = "muted" + (bad ? " v-error" : ""); }
  function label() {
    if (!btn) return;                    // only the host, trainers and staff have the button
    btn.querySelector("[data-l]").textContent = want ? L.rec_stop : L.rec_start;
    btn.setAttribute("aria-pressed", want ? "true" : "false");
    btn.classList.toggle("is-rec", !!want);
  }
  function mime() {
    var list = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"];
    return list.filter(function (m) { return MediaRecorder.isTypeSupported(m); })[0] || "";
  }
  function start() {
    if (!saved) { openSheet(); return; }              // the last one first: a new recording would replace it
    clear();
    var b = new Uint8Array(8); crypto.getRandomValues(b);
    want = Array.prototype.map.call(b, function (x) { return ("0" + x.toString(16)).slice(-2); }).join("");
    // made inside the tap, or a phone keeps it silent
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === "suspended") ctx.resume().catch(function () {});
    label(); say(L.rec_starting); call.poll();
  }
  function begin() {
    out = ctx.createMediaStreamDestination(); micGain = ctx.createGain(); micGain.connect(out);
    chunks = []; nodes = {}; guards = {}; quietUntil = 0;
    try {
      rec = new MediaRecorder(out.stream, { mimeType: mime(), audioBitsPerSecond: 32000 });
    } catch (e) { want = null; label(); closeAudio(); say(L.rec_failed, true); return; }
    rec.ondataavailable = function (e) { if (e.data && e.data.size) chunks.push(e.data); };
    rec.onstop = finished;
    rec.start(5000); startedAt = Date.now(); mix(); tick();
    timer = setInterval(tick, 100);
  }
  function connect(key, stream, target) {
    var n = nodes[key];
    if (n && n.stream === stream) return;
    disconnect(key);
    if (!stream || !stream.getAudioTracks().length) return;
    n = nodes[key] = { stream: stream, src: ctx.createMediaStreamSource(stream) };
    n.src.connect(target);
  }
  function disconnect(key) { if (nodes[key]) { nodes[key].src.disconnect(); delete nodes[key]; } }
  // Only voices that agreed go in. A connection that was made again has a new stream: it is swapped here.
  function mix() {
    if (!rec) return;
    connect("me", call.mic(), micGain);
    var here = {};
    call.peers().forEach(function (p) {
      here[p.id] = true;
      if (yes.indexOf(p.id) !== -1) { connect(p.id, p.voice, out); unguard(p.id); }
      else { disconnect(p.id); guard(p.id, p.voice); }
    });
    Object.keys(nodes).forEach(function (k) { if (k !== "me" && !here[k]) disconnect(k); });
    Object.keys(guards).forEach(function (k) { if (!here[k]) unguard(k); });
  }
  function guard(id, stream) {
    if (guards[id] && guards[id].stream === stream) return;
    unguard(id);
    if (!stream || !stream.getAudioTracks().length) return;
    var an = ctx.createAnalyser(), src = ctx.createMediaStreamSource(stream);
    an.fftSize = 512; src.connect(an);
    guards[id] = { stream: stream, src: src, an: an, buf: new Uint8Array(512) };
  }
  function unguard(id) { if (guards[id]) { guards[id].src.disconnect(); delete guards[id]; } }
  var shownSec = -1;
  function tick() {
    if (!rec) return;
    var now = Date.now();
    Object.keys(guards).forEach(function (id) {
      var g = guards[id], peak = 0;
      g.an.getByteTimeDomainData(g.buf);
      for (var i = 0; i < g.buf.length; i++) peak = Math.max(peak, Math.abs(g.buf[i] - 128));
      if (peak > LOUD) quietUntil = now + HOLD_MS;
    });
    micGain.gain.value = now < quietUntil ? 0 : 1;
    var s = Math.floor((now - startedAt) / 1000);
    if (s === shownSec) return;
    shownSec = s; mix();
    say("● " + L.rec_on.replace("{time}", Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2))
      .replace("{n}", yes.length + 1).replace("{all}", call.peers().length + 1));
  }
  function closeAudio() { if (ctx) ctx.close().catch(function () {}); ctx = out = micGain = null; nodes = {}; guards = {}; }
  function stop() {
    want = null; yes = []; label();
    if (rec && rec.state !== "inactive") { saved = false; rec.stop(); } else { closeAudio(); say(""); }
  }
  function finished() {
    clearInterval(timer);
    var type = (rec.mimeType || "audio/webm").split(";")[0], blob = new Blob(chunks, { type: type });
    rec = null; chunks = []; shownSec = -1; closeAudio();
    if (!blob.size) { saved = true; say(L.rec_failed, true); next = null; return; }
    if (url) URL.revokeObjectURL(url);
    url = URL.createObjectURL(blob);
    var d = new Date(startedAt), day = d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2);
    S("[data-r-save]").href = url; S("[data-r-audio]").src = url;
    S("[data-r-save]").download = (box.dataset.title || "session").replace(/[\\/:*?"<>|]+/g, " ").trim().slice(0, 60) + " " + day +
      (type === "audio/mp4" ? ".m4a" : type === "audio/ogg" ? ".ogg" : ".webm");
    say(""); openSheet();
  }
  function clear() {
    if (url) { var p = S("[data-r-audio]"); p.removeAttribute("src"); p.load(); URL.revokeObjectURL(url); url = null; }
    saved = true; result.hidden = true; say("");
  }
  // The window with the "save" button. It opens by itself when a recording ends, whatever ended it, and what is left
  // of it in the room (the gold strip under the buttons) stays until she saves or deletes.
  function drawSheet() {
    result.hidden = !url; result.classList.toggle("is-saved", saved);
    wait.textContent = saved ? L.rec_saved : L.rec_wait;
    S("[data-r-sheettext]").textContent = saved ? L.rec_saved : L.rec_ready;
    S("[data-r-save] [data-l]").textContent = saved ? L.rec_again : L.rec_save;
    S("[data-r-later]").textContent = !saved ? L.rec_later : next ? L.rec_go : L.rec_done;
    S("[data-r-drop]").hidden = saved;
  }
  function openSheet() {
    drawSheet();
    if (sheet.open) return;
    if (sheet.showModal) sheet.showModal(); else sheet.setAttribute("open", "");
  }
  function closeSheet() {
    S("[data-r-audio]").pause();
    if (sheet.close) sheet.close(); else sheet.removeAttribute("open");
  }
  function goOn() { var n = next; next = null; closeSheet(); if (n) n(); }
  // Leaving or closing the room, or signing out, with a recording not saved yet: end it, let her save, then go on.
  function hold(form) {
    if (!pending()) return false;
    next = function () { if (form.requestSubmit) form.requestSubmit(); else form.submit(); };
    if (rec) stop(); else openSheet();
    return true;
  }
  if (btn) setUp();
  function setUp() {
    if (!window.MediaRecorder || !(window.AudioContext || window.webkitAudioContext)) { btn.disabled = true; btn.title = L.rec_unsupported; }
    btn.addEventListener("click", function () { if (want) stop(); else start(); });
    document.addEventListener("castle:call-start", function () { btn.hidden = false; });
    $("[data-r-open]").addEventListener("click", openSheet);
    S("[data-r-save]").addEventListener("click", function () { saved = true; setTimeout(drawSheet, 0); });
    S("[data-r-later]").addEventListener("click", function () { if (!saved) next = null; goOn(); });
    S("[data-r-drop]").addEventListener("click", function () { if (window.confirm(L.rec_drop_sure)) { clear(); goOn(); } });
    sheet.addEventListener("cancel", function () { next = null; });         // Escape or the phone's Back: she stays
  }

  document.addEventListener("castle:call", function (e) {
    var r = e.detail.rec;
    lastWho = r ? r.who : "";
    renderAsk(r);
    if (!want) return;
    if (r && r.mine && r.id === want) { yes = r.yes || []; if (!rec) begin(); else mix(); }
    else if (r && !r.mine && !rec) { want = null; label(); closeAudio(); say(L.rec_busy.replace("{name}", r.who), true); }
  });
  document.addEventListener("castle:call-end", function () { renderAsk(null); if (want) stop(); });
  // Never leave the page by itself while a recording is not saved yet.
  document.addEventListener("castle:call-summary", function (e) {
    if (!pending()) return;
    e.preventDefault(); summary.href = e.detail.url; summary.hidden = false;
    if (!next) next = function () { location.href = e.detail.url; };
    if (sheet.open) drawSheet();
  });
  document.addEventListener("castle:room-reload", function (e) { if (pending()) e.preventDefault(); });
  window.addEventListener("beforeunload", function (e) { if (pending()) { e.preventDefault(); e.returnValue = ""; } });
  window.castleRecording = { pending: pending, hold: hold, asking: function () { return !ask.hidden && answered[shown] === undefined; } };
  label();
})();
