// Speaking-only placement test: she answers aloud, one step at a time. Microphone only, never the camera.
// The recordings are sent at the end and heard on our own server. Only when that service is down does the browser's own
// speech recognition run beside the recorder (on many phones the two cannot share the microphone).
(function () {
  var root = document.getElementById("placement");
  if (!root) return;
  var T = JSON.parse(root.dataset.tasks), L = JSON.parse(root.dataset.i18n), lang = root.dataset.lang;
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var $ = function (s) { return root.querySelector(s); };
  var SR = root.dataset.hears === "1" ? null : window.SpeechRecognition || window.webkitSpeechRecognition;
  var ti = 0, results = [], blobs = [];
  function fmt(s, o) { return s.replace(/\{(\w+)\}/g, function (_, k) { return o[k]; }); }
  function note(txt) { $("[data-mode]").textContent = txt || ""; }

  function show(step) {
    root.querySelectorAll("[data-step]").forEach(function (el) { el.hidden = el.dataset.step !== step; });
    window.scrollTo({ top: 0 });
  }

  // ---------- one step ----------
  function render() {
    var t = T[ti], repeat = t.type === "repeat", img = $("[data-t-img]");
    $("[data-t-count]").textContent = fmt(L.count, { n: ti + 1, total: T.length });
    $("[data-t-type]").textContent = L["t_" + t.type];
    $("[data-t-bar]").style.width = Math.round(ti / T.length * 100) + "%";
    img.hidden = !t.img;
    if (t.img) { img.src = t.img; img.alt = lang === "ar" ? t.alt_ar : t.alt_en; }
    $("[data-t-prompt]").hidden = repeat;                       // she repeats from hearing, not from reading
    $("[data-t-prompt]").textContent = t.prompt;
    $("[data-t-hint]").textContent = lang === "ar" ? t.ar : t.en;
    var st = $("[data-t-start]"); st.textContent = "";
    if (t.start) {
      st.appendChild(document.createTextNode(L.start_with + " "));
      var b = document.createElement("bdi"); b.dir = "ltr"; b.lang = "en"; b.textContent = t.start; st.appendChild(b);
    }
    $("[data-t-max]").textContent = fmt(L.upto, { n: t.max });
    $("[data-timer]").textContent = "0:00";
    $("[data-play] span").textContent = L.listen;
    $("[data-play]").hidden = false;
    $("[data-play]").className = "btn " + (repeat ? "btn-primary" : "btn-outline");
    $("[data-rec]").disabled = repeat;                          // first she listens
    label($("[data-rec]"), L.record);
    var pb = $("[data-playback]"); pb.pause(); pb.hidden = true; pb.removeAttribute("src");
    $("[data-transcript]").hidden = true; $("[data-transcript]").textContent = "";
    $("[data-next]").hidden = true; $("[data-skip]").hidden = false;
    note(repeat ? L.listen_then : !SR && root.dataset.hears !== "1" ? L.no_sr : "");
  }
  function label(btn, txt) { btn.querySelector("span").textContent = txt; }

  // ---------- the spoken prompt ----------
  var player = new Audio(); player.preload = "auto";
  function hush() { try { player.pause(); } catch (e) {} if (window.speechSynthesis) speechSynthesis.cancel(); }
  function heard() {                                            // she may answer now
    label($("[data-play]"), L.listen_again);
    if (T[ti].type === "repeat" && $("[data-rec]").disabled) { $("[data-rec]").disabled = false; note(""); $("[data-rec]").focus(); }
  }
  $("[data-play]").addEventListener("click", function () {
    if (recording) return;
    var t = T[ti], at = ti, failed = false;
    $("[data-playback]").pause(); hush();
    function other() {                                          // the file did not load: the phone's voice, or the text
      if (failed || at !== ti) return;
      failed = true;
      if (window.CastleVoice && window.speechSynthesis && speechSynthesis.getVoices().length) {
        window.CastleVoice.speak(t.prompt, { rate: .9, lang: "en-US", onend: function () { if (at === ti) heard(); } });
        setTimeout(function () { if (at === ti) heard(); }, 9000);
      } else { $("[data-t-prompt]").hidden = false; note(L.no_tts); $("[data-rec]").disabled = false; }
    }
    player.onended = function () { if (at === ti) heard(); };
    player.onerror = other;
    player.src = t.audio;
    var p = player.play();
    if (p && p.catch) p.catch(function (e) { if (e && e.name !== "AbortError") other(); });
  });

  // ---------- recording ----------
  var rec = null, sr = null, stream = null, chunks = [], t0 = 0, timer = null, before = "", now = "", recording = false, opening = false;
  var ctx = null, meter = null, loudest = 0;

  function watchLevel() {                                       // the moving bar tells her the microphone hears her
    loudest = -1;
    try {
      var AC = window.AudioContext || window.webkitAudioContext;
      ctx = ctx || new AC(); ctx.resume();
      var an = ctx.createAnalyser(), src = ctx.createMediaStreamSource(stream), buf = new Uint8Array(an.fftSize = 512);
      src.connect(an); $("[data-meter]").hidden = false;
      meter = setInterval(function () {
        if (ctx.state !== "running") return;
        an.getByteTimeDomainData(buf);
        var top = 0; for (var i = 0; i < buf.length; i++) top = Math.max(top, Math.abs(buf[i] - 128));
        loudest = Math.max(loudest, top);
        $("[data-meter] span").style.width = Math.min(100, Math.round(top * 1.6)) + "%";
      }, 90);
    } catch (e) { $("[data-meter]").hidden = true; }
  }
  function hearInBrowser() {                                    // it stops at every pause: start it again until she is done
    before = now = "";
    if (!SR) return;
    var box = $("[data-transcript]"); box.hidden = false; box.textContent = L.placeholder;
    var fails = 0;
    (function open() {
      var r = sr = new SR(), done = "", part = "";
      r.lang = "en-US"; r.continuous = true; r.interimResults = true;
      r.onresult = function (e) {
        done = part = ""; fails = 0;
        for (var k = 0; k < e.results.length; k++) { if (e.results[k].isFinal) done += e.results[k][0].transcript + " "; else part += e.results[k][0].transcript; }
        now = done + part;
        if (sr === r) box.textContent = (before + now).trim() || L.placeholder;
      };
      r.onerror = function (e) { if (e.error !== "no-speech") fails++; };
      r.onend = function () {
        if (sr !== r) return;
        before = (before + now).trim() + " "; now = "";
        if (recording && fails < 3) setTimeout(function () { if (recording && sr === r) open(); }, 150);
      };
      try { r.start(); } catch (e) {}
    })();
  }
  async function start() {
    if (opening) return;
    opening = true; hush(); $("[data-playback]").pause();
    if (!window.MediaRecorder || !navigator.mediaDevices) { note(L.no_recorder); opening = false; return; }
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false }); }
    catch (e) { note(L.no_mic); opening = false; return; }
    chunks = [];
    try {
      // ~32 kbit/s voice: the whole test is under 1 MB, so it can be sent on slow connections.
      try { rec = new MediaRecorder(stream, { audioBitsPerSecond: 32000 }); } catch (e1) { rec = new MediaRecorder(stream); }
      rec.ondataavailable = function (e) { if (e.data.size) chunks.push(e.data); };
      rec.onstop = finish;
      rec.start();
    } catch (e) { stream.getTracks().forEach(function (x) { x.stop(); }); note(L.no_recorder); opening = false; return; }
    recording = true; opening = false; t0 = Date.now(); timer = setInterval(tick, 250);
    note(""); $("[data-next]").hidden = true; $("[data-skip]").hidden = true; $("[data-play]").hidden = true;
    var pb = $("[data-playback]"); pb.hidden = true;
    var btn = $("[data-rec]"); btn.classList.add("btn-ruby"); label(btn, L.stop);
    watchLevel(); hearInBrowser();
  }
  function tick() {
    var s = Math.floor((Date.now() - t0) / 1000);
    $("[data-timer]").textContent = Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
    if (s >= T[ti].max || (rec && rec.state === "inactive")) stop();       // time is up, or a phone call took the microphone
  }
  var seconds = 0;
  function stop() {
    if (!recording) return;
    recording = false; clearInterval(timer); clearInterval(meter); $("[data-meter]").hidden = true;
    seconds = Math.max(1, Math.round((Date.now() - t0) / 1000));
    if (sr) { try { sr.stop(); } catch (e) {} }
    var btn = $("[data-rec]"); btn.classList.remove("btn-ruby"); label(btn, L.again); btn.disabled = true;
    if (rec.state !== "inactive") rec.stop(); else finish();
    stream.getTracks().forEach(function (x) { x.stop(); });
  }
  function finish() {
    if (recording) { stop(); return; }                          // the browser stopped the recorder by itself
    if (!stream) return;
    stream = null;
    var at = ti, secs = seconds;
    setTimeout(function () {                                    // the last words of the browser's recognition come late
      var blob = new Blob(chunks, { type: (rec && rec.mimeType) || "audio/webm" });
      if (sr) sr = null;
      $("[data-rec]").disabled = false; $("[data-play]").hidden = false; $("[data-skip]").hidden = false;
      var silent = loudest >= 0 && loudest < 3;
      if (!blob.size || silent) { note(L.quiet); return; }
      blobs[at] = blob;
      results[at] = { transcript: (before + now).trim(), seconds: secs };
      var pb = $("[data-playback]"); pb.src = URL.createObjectURL(blob); pb.hidden = false;
      note(secs < 10 && T[at].type !== "repeat" ? L.short : L.saved);
      $("[data-skip]").hidden = true;
      var nb = $("[data-next]"); nb.hidden = false; nb.textContent = at < T.length - 1 ? L.next : L.finish; nb.focus();
    }, SR ? 700 : 0);
  }
  $("[data-rec]").addEventListener("click", function () { recording ? stop() : start(); });
  function next() {
    hush();
    if (ti < T.length - 1) { ti++; render(); window.scrollTo({ top: 0 }); return; }
    if (!blobs.some(Boolean)) { note(L.empty); return; }
    submit();
  }
  $("[data-next]").addEventListener("click", next);
  $("[data-skip]").addEventListener("click", next);
  function begin() { show("speak"); render(); }
  // On the public page (no account) links often open inside Facebook or Telegram, where the microphone or the cookies may
  // be blocked: find out before the first question, not after the last one, and offer her own browser.
  function check() {
    var btn = $("[data-start]"), help = $("[data-mic-help]");
    function no(txt) { $("[data-mic-msg]").textContent = txt; help.hidden = false; btn.disabled = false; help.scrollIntoView({ block: "nearest" }); }
    document.cookie = "gc_try=1; path=/; max-age=60; samesite=lax";
    if (document.cookie.indexOf("gc_try=1") < 0) { no(L.no_cookies); return; }
    if (!window.MediaRecorder || !navigator.mediaDevices) { no(L.no_recorder); return; }
    btn.disabled = true;
    navigator.mediaDevices.getUserMedia({ audio: true, video: false }).then(function (s) {
      s.getTracks().forEach(function (x) { x.stop(); });
      help.hidden = true; btn.disabled = false; begin();
    }, function () { no(L.no_mic); });
  }
  if ($("[data-start]")) $("[data-start]").addEventListener("click", root.dataset.guest ? check : begin);
  window.addEventListener("beforeunload", function (e) { if (blobs.some(Boolean) && !sent) { e.preventDefault(); e.returnValue = ""; } });

  // ---------- send ----------
  var sent = false;
  function submit() {
    show("done");
    var fd = new FormData();
    fd.append("tasks", JSON.stringify(T.map(function (t, i) { return Object.assign({ id: t.id, transcript: "", seconds: 0 }, results[i]); })));
    blobs.forEach(function (b, i) { if (b) fd.append("audio_" + i, b, "task" + i + (b.type.indexOf("mp4") >= 0 ? ".mp4" : b.type.indexOf("ogg") >= 0 ? ".ogg" : ".webm")); });
    send(fd, 0);
  }
  // Upload with automatic retries: answers stay in the page until the server confirms them.
  function send(fd, attempt) {
    var msg = $("[data-done-msg]"); msg.textContent = L.sending;
    fetch(root.dataset.submit, { method: "POST", body: fd, headers: { "X-CSRFToken": csrf }, credentials: "same-origin" })
      .then(function (r) {
        if (r.status >= 400 && r.status < 500) {
          return r.json().catch(function () { return {}; }).then(function (d) {
            var e = new Error(r.status); e.final = true; e.say = d.message; throw e;
          });
        }
        if (!r.ok) throw new Error(r.status);
        return r.json();
      })
      .then(function (d) { sent = true; window.location = d.redirect; })
      .catch(function (e) {
        if (e.final || attempt >= 6) {
          msg.textContent = e.say || L.error;
          var b = document.createElement("button"); b.className = "btn btn-primary"; b.type = "button"; b.textContent = L.retry;
          b.addEventListener("click", function () { b.remove(); send(fd, 0); });
          msg.appendChild(document.createElement("br")); msg.appendChild(b);
          return;
        }
        msg.textContent = L.retrying;
        var go = function () { window.removeEventListener("online", go); clearTimeout(t); send(fd, attempt + 1); };
        var t = setTimeout(go, Math.min(4000 * Math.pow(2, attempt), 60000));
        window.addEventListener("online", go);
      });
  }
})();
