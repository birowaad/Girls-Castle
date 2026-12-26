// Microphone-only placement test: quiz with instant feedback, audio recording (no camera),
// live transcript where the browser supports speech recognition, instant estimate per task.
(function () {
  var root = document.getElementById("placement");
  if (!root) return;
  var Q = JSON.parse(root.dataset.questions), T = JSON.parse(root.dataset.tasks), L = JSON.parse(root.dataset.i18n);
  var lang = root.dataset.lang;
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var $ = function (s) { return root.querySelector(s); };
  var answers = [], qi = 0, ti = 0, results = [], blobs = [];
  var LINKERS = "because however although so but then first after also example when while therefore instead especially since opinion finally moreover".split(" ");

  function show(step) {
    root.querySelectorAll("[data-step]").forEach(function (el) { el.hidden = el.dataset.step !== step; });
    root.querySelectorAll("[data-step-label]").forEach(function (el) { el.setAttribute("aria-current", el.dataset.stepLabel === step ? "true" : "false"); });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  function fmt(s, o) { return s.replace(/\{(\w+)\}/g, function (_, k) { return o[k]; }); }

  // ---------- quiz ----------
  function renderQ() {
    var q = Q[qi];
    $("[data-q-count]").textContent = fmt(L.q_of, { n: qi + 1, total: Q.length });
    $("[data-q-level]").textContent = q.lv;
    $("[data-q-bar]").style.width = Math.round(qi / Q.length * 100) + "%";
    $("[data-q-text]").textContent = q.q;
    $("[data-q-type]").textContent = L["type_" + q.type] || "";
    var ctx = $("[data-q-ctx]");
    ctx.hidden = !q.ctx; ctx.textContent = q.ctx || "";
    var lb = $("[data-q-listen]"), note = $("[data-q-tts-note]");
    lb.hidden = !q.say; note.textContent = "";
    if (q.say) {
      lb.querySelector("span").textContent = L.listen;
      if (!(window.CastleVoice && window.speechSynthesis)) {   // no voice on this device: show the words instead
        lb.querySelector("button").hidden = true;
        ctx.hidden = false; ctx.textContent = "“" + q.say + "”"; note.textContent = L.no_tts;
      } else { lb.querySelector("button").hidden = false; }
    }
    var box = $("[data-q-options]"); box.innerHTML = "";
    $("[data-q-feedback]").innerHTML = ""; $("[data-q-next]").hidden = true;
    q.o.forEach(function (txt, i) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "btn btn-outline"; b.textContent = txt; b.style.fontSize = "1.15rem";
      b.addEventListener("click", function () { pick(i); });
      box.appendChild(b);
    });
  }
  function pick(i) {
    if (answers[qi] !== undefined) return;
    var q = Q[qi], ok = i === q.a; answers[qi] = i;
    root.querySelectorAll("[data-q-options] button").forEach(function (b, k) {
      b.disabled = true;
      if (k === q.a) { b.style.background = "var(--d-ok, #e6f4ea)"; b.style.color = "var(--d-ok-ink, #1d5a2e)"; b.style.borderColor = "var(--d-ok-ink, #2e8b47)"; }
      else if (k === i) { b.style.background = "var(--d-tint-2, #fde3e3)"; b.style.color = "var(--d-ruby, #8a1010)"; b.style.borderColor = "var(--d-ruby, #c0392b)"; }
    });
    var fb = $("[data-q-feedback]");
    fb.className = "flash " + (ok ? "flash-success" : "flash-error");
    fb.textContent = (ok ? L.correct : fmt(L.wrong, { a: q.o[q.a] })) + " " + (lang === "ar" ? q.ex_ar : q.ex_en);
    var nb = $("[data-q-next]"); nb.hidden = false;
    nb.textContent = qi < Q.length - 1 ? L.next : L.to_speaking; nb.focus();
  }
  $("[data-q-play]").addEventListener("click", function () {
    var q = Q[qi]; if (!q || !q.say || !window.CastleVoice) return;
    try { speechSynthesis.cancel(); } catch (e) {}
    window.CastleVoice.speak(q.say, { rate: q.lv === "A1" || q.lv === "A2" ? 0.85 : 0.95 });
    this.querySelector("span").textContent = L.listen_again;
  });
  $("[data-q-next]").addEventListener("click", function () {
    try { speechSynthesis.cancel(); } catch (e) {}
    if (qi < Q.length - 1) { qi++; renderQ(); } else { show("speak"); renderT(); }
  });
  $("[data-start]").addEventListener("click", function () { show("quiz"); renderQ(); });

  // ---------- speaking ----------
  var rec = null, sr = null, stream = null, chunks = [], t0 = 0, timer = null, finalText = "", interim = "", recording = false;
  var SR = window.SpeechRecognition || window.webkitSpeechRecognition;

  function renderT() {
    var t = T[ti];
    $("[data-t-count]").textContent = fmt(L.task_of, { n: ti + 1, total: T.length });
    $("[data-t-level]").textContent = t.lv;
    $("[data-t-prompt]").textContent = t.prompt;
    $("[data-t-hint]").textContent = lang === "ar" ? t.ar : t.en;
    $("[data-transcript]").textContent = L.placeholder;
    $("[data-timer]").textContent = "0:00";
    $("[data-t-result]").hidden = true;
    var pb = $("[data-playback]"); pb.hidden = true; pb.removeAttribute("src");
    $("[data-mode]").textContent = SR ? "" : L.no_sr;
    setRecLabel(L.record);
  }
  function setRecLabel(txt) { $("[data-rec] span").textContent = txt; }
  function tick() {
    var s = Math.round((Date.now() - t0) / 1000);
    $("[data-timer]").textContent = Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
    if (s >= 90) stop();
  }
  async function start() {
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false }); // microphone only
    } catch (e) { $("[data-mode]").textContent = L.no_mic; return; }
    chunks = []; finalText = ""; interim = "";
    try {
      // ~32 kbit/s voice: a 90-second answer is about 350 KB, so uploads work on slow connections.
      try { rec = new MediaRecorder(stream, { audioBitsPerSecond: 32000 }); } catch (e1) { rec = new MediaRecorder(stream); }
      rec.ondataavailable = function (e) { if (e.data.size) chunks.push(e.data); };
      rec.onstop = function () {
        var blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
        blobs[ti] = blob;
        var pb = $("[data-playback]"); pb.src = URL.createObjectURL(blob); pb.hidden = false;
      };
      rec.start();
    } catch (e) { rec = null; }
    if (SR) {
      sr = new SR(); sr.lang = "en-US"; sr.continuous = true; sr.interimResults = true;
      sr.onresult = function (e) {
        finalText = ""; interim = "";
        for (var k = 0; k < e.results.length; k++) {
          if (e.results[k].isFinal) finalText += e.results[k][0].transcript + " "; else interim += e.results[k][0].transcript;
        }
        $("[data-transcript]").textContent = (finalText + interim).trim() || L.placeholder;
      };
      sr.onerror = function () {};
      try { sr.start(); } catch (e) {}
    }
    recording = true; t0 = Date.now(); timer = setInterval(tick, 300);
    var btn = $("[data-rec]"); btn.classList.add("btn-ruby"); setRecLabel(L.stop);
  }
  function stop() {
    if (!recording) return;
    recording = false; clearInterval(timer);
    var seconds = Math.max(1, Math.round((Date.now() - t0) / 1000));
    if (rec && rec.state !== "inactive") rec.stop();
    if (sr) { try { sr.stop(); } catch (e) {} }
    if (stream) stream.getTracks().forEach(function (tr) { tr.stop(); });
    $("[data-rec]").classList.remove("btn-ruby"); setRecLabel(L.again);
    setTimeout(function () { evaluate(seconds); }, 600);
  }
  function evaluate(seconds) {
    var text = (finalText + " " + interim).trim();
    var words = text.match(/[A-Za-z']+/g) || [], n = words.length, t = T[ti];
    var wpm = Math.round(n / seconds * 60);
    var uniq = n ? new Set(words.map(function (w) { return w.toLowerCase(); })).size / n : 0;
    var links = words.filter(function (w) { return LINKERS.indexOf(w.toLowerCase()) >= 0; }).length;
    var pl = Math.min(n / t.target, 1), pf = Math.min(wpm / 110, 1), pv = Math.min(uniq / 0.7, 1), pk = Math.min(links / 4, 1);
    var score = n >= 3 ? Math.round(pl * 35 + pf * 25 + pv * 20 + pk * 20) : null;
    results[ti] = { transcript: text, seconds: seconds };
    var tips = [];
    if (pl < .8) tips.push(fmt(L.tip_length, { n: t.target }));
    if (pf < .7) tips.push(L.tip_fluency);
    if (pk < .5) tips.push(L.tip_links);
    if (pv < .75) tips.push(L.tip_variety);
    var box = $("[data-t-result]"); box.hidden = false;
    var html = "";
    if (score === null) {
      html = "<p>" + (SR ? L.no_sr : L.no_sr) + "</p>";
    } else {
      html = '<div class="row"><h3 style="margin:0">' + (lang === "ar" ? "التقييم اللحظي" : "Instant feedback") + '</h3><span class="stat">' + score + '<small style="font-size:1rem">/100</small></span></div>' +
        '<div class="chips" style="margin:10px 0">' +
        '<span class="chip">' + L.words + ': ' + n + '</span><span class="chip">' + L.wpm + ': ' + wpm + '</span>' +
        '<span class="chip">' + L.variety + ': ' + Math.round(uniq * 100) + '%</span><span class="chip">' + L.links + ': ' + links + '</span></div>' +
        "<ul>" + (tips.length ? tips : [L.great]).map(function (x) { return "<li>" + x + "</li>"; }).join("") + "</ul>";
    }
    html += '<div class="row" style="margin-top:10px"><button type="button" class="btn btn-outline" data-again>' + L.again + '</button>' +
      '<button type="button" class="btn btn-primary" data-next-task>' + (ti < T.length - 1 ? L.next_task : L.finish) + "</button></div>";
    box.innerHTML = html;
    box.querySelector("[data-again]").addEventListener("click", function () { renderT(); });
    box.querySelector("[data-next-task]").addEventListener("click", function () {
      if (ti < T.length - 1) { ti++; renderT(); } else { submit(); }
    });
  }
  $("[data-rec]").addEventListener("click", function () { recording ? stop() : start(); });

  // ---------- submit ----------
  function submit() {
    show("done");
    var fd = new FormData();
    fd.append("answers", JSON.stringify(Q.map(function (_, i) { return answers[i] === undefined ? null : answers[i]; })));
    fd.append("tasks", JSON.stringify(T.map(function (_, i) { return results[i] || { transcript: "", seconds: 0 }; })));
    blobs.forEach(function (b, i) { if (b) fd.append("audio_" + i, b, "task" + i + (b.type.indexOf("mp4") >= 0 ? ".mp4" : b.type.indexOf("ogg") >= 0 ? ".ogg" : ".webm")); });
    send(fd, 0);
  }
  // Upload with automatic retries: answers stay in the page until the server confirms them.
  function send(fd, attempt) {
    var msg = $("[data-done-msg]");
    fetch(root.dataset.submit, { method: "POST", body: fd, headers: { "X-CSRFToken": csrf }, credentials: "same-origin" })
      .then(function (r) {
        if (r.status >= 400 && r.status < 500) { var e = new Error(r.status); e.final = true; throw e; }
        if (!r.ok) throw new Error(r.status);
        return r.json();
      })
      .then(function (d) { window.location = d.redirect; })
      .catch(function (e) {
        if (e.final || attempt >= 6) {
          msg.textContent = L.error;
          var b = document.createElement("button"); b.className = "btn btn-primary"; b.type = "button"; b.textContent = L.retry || "Retry";
          b.addEventListener("click", function () { b.remove(); send(fd, 0); });
          msg.appendChild(document.createElement("br")); msg.appendChild(b);
          return;
        }
        msg.textContent = L.retrying || L.error;
        var go = function () { window.removeEventListener("online", go); clearTimeout(t); send(fd, attempt + 1); };
        var t = setTimeout(go, Math.min(4000 * Math.pow(2, attempt), 60000));
        window.addEventListener("online", go);
      });
  }
})();
