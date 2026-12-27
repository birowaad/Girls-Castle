// Speaking coach chat: type or speak (microphone only), the coach replies and can read the answer aloud.
(function () {
  var root = document.getElementById("coach");
  if (!root) return;
  var L = JSON.parse(root.dataset.i18n);
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var log = root.querySelector("[data-log]"), form = root.querySelector("[data-form]"), input = root.querySelector("#coach-text");
  var micBtn = root.querySelector("[data-mic]"), spoken = false;
  log.scrollTop = log.scrollHeight;

  function bubble(who, text, tip, mine) {
    var b = document.createElement("div"); b.className = "post";
    b.style.alignSelf = mine ? "flex-end" : "flex-start"; b.style.maxWidth = "85%";
    if (mine) b.style.background = "var(--d-tint-2, #fbd9d1)";
    var meta = document.createElement("div"); meta.className = "post-meta"; meta.textContent = who;
    var body = document.createElement("div"); body.setAttribute("dir", "auto"); body.style.whiteSpace = "pre-line"; body.textContent = text;
    b.appendChild(meta); b.appendChild(body);
    if (tip) { var c = document.createElement("div"); c.className = "chip chip-gold"; c.style.marginTop = "6px"; c.style.whiteSpace = "normal"; c.textContent = L.tip + ": " + tip; b.appendChild(c); }
    log.appendChild(b); log.scrollTop = log.scrollHeight; return b;
  }
  // The coach's own voice, made on our server sentence by sentence: the first plays while the next one is fetched.
  // Any failure or a very slow network, and the phone's voice reads the rest.
  var player = null, turn = 0, voiceFails = 0;
  var SILENCE = "data:audio/wav;base64,UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQIAAAAAAA==";
  function unlock() {     // iPhones only play sound that began with a tap: start the player inside her tap
    if (!root.dataset.serverVoice || player) return;
    player = new Audio(SILENCE);
    var p = player.play(); if (p && p.catch) p.catch(function () {});
  }
  function hush() {
    turn++;
    if (player) { player.onended = player.onerror = null; player.pause(); }
    if (window.speechSynthesis) speechSynthesis.cancel();
  }
  function getSound(url) {
    var ctl = window.AbortController ? new AbortController() : null;
    var timer = setTimeout(function () { if (ctl) ctl.abort(); }, 9000);
    return fetch(url, { credentials: "same-origin", signal: ctl ? ctl.signal : undefined })
      .then(function (r) { if (!r.ok) throw new Error("voice"); return r.blob(); })
      .then(function (b) { clearTimeout(timer); return b; }, function (e) { clearTimeout(timer); throw e; });
  }
  function sayParts(parts) {
    hush();
    var mine = turn;
    function rest(i) {
      if (mine !== turn) return;
      voiceFails++;
      sayPhone(parts.slice(i).map(function (p) { return p.text; }).join(" "));
    }
    function fetchPart(i) {
      if (i >= parts.length) return null;
      var p = getSound(parts[i].url); p.catch(function () {}); return p;
    }
    function play(i, sound) {
      if (!sound) return;
      sound.then(function (blob) {
        if (mine !== turn) return;
        var next = fetchPart(i + 1), url = URL.createObjectURL(blob);
        function over() { URL.revokeObjectURL(url); if (mine === turn) play(i + 1, next); }
        player = player || new Audio();
        player.onended = over;
        player.onerror = function () { URL.revokeObjectURL(url); rest(i); };
        player.src = url;
        var p = player.play();
        if (p && p.then) p.then(function () { voiceFails = 0; }, function (e) { if (e && e.name !== "AbortError") rest(i); });
      }, function () { rest(i); });
    }
    play(0, fetchPart(0));
  }
  function say(text, parts) {
    if (!root.querySelector("[data-voice-out]").checked) return;
    if (parts && parts.length && voiceFails < 2) sayParts(parts); else sayPhone(text);
  }
  root.querySelector("[data-voice-out]").addEventListener("change", function () { if (!this.checked) hush(); });
  function sayPhone(text) {
    if (!window.speechSynthesis || !text) return;
    if (window.CastleVoice) { CastleVoice.speak(text, { rate: 0.95 }); return; }
    var u = new SpeechSynthesisUtterance(text); u.lang = "en-US"; u.rate = 0.95; u.pitch = 1.2;
    speechSynthesis.cancel(); speechSynthesis.speak(u);
  }
  // Free practice: how long she has been talking today. The server keeps the real count (a pause counts for 2 minutes
  // at most); between answers the page only keeps the clock moving.
  var talk = root.querySelector("[data-talk]"), talkBase = talk ? +talk.dataset.talk : 0, talkFrom = 0;
  function showTalk() {
    var s = talkBase + (talkFrom ? Math.min(120, Math.floor((Date.now() - talkFrom) / 1000)) : 0);
    talk.textContent = Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2);
    root.querySelector("[data-bar]").style.width = Math.min(100, Math.round(s / talk.dataset.talkGoal * 100)) + "%";
  }
  if (talk) setInterval(showTalk, 1000);
  var busy = false;     // one turn at a time: the next answer waits for the coach's reply
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    unlock();
    if (recording || reading) { sendAfter = true; stopRecording(); return; }     // she pressed Send while speaking
    var text = input.value.trim(); if (!text || busy) return;
    busy = true;
    if (rec && listening) { try { rec.abort(); } catch (x) {} }
    input.value = "";
    var mine = bubble(root.dataset.me, text, "", true);
    var wait = bubble("Coach Castle", L.thinking, "", false);
    var wasSpoken = spoken; spoken = false;
    fetch(root.dataset.send, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify({ text: text, spoken: wasSpoken }) })
      .then(function (r) { return r.json().then(function (d) { if (!r.ok) throw new Error(d.error || L.error); return d; }); })
      .then(function (d) {
        busy = false; wait.remove(); bubble("Coach Castle", d.reply, d.tip, false); say(d.reply, d.voice);
        if (d.time_up) { finish(); return; }
        if (d.achieved) showWin(d);
        if (talk) {
          talkBase = d.seconds; talkFrom = Date.now(); showTalk();
          root.querySelector("[data-streak]").textContent = d.streak;
        }
        if (d.done && root.querySelector("[data-done]")) {
          root.querySelector("[data-done]").hidden = false;
          // Today's challenge just counted: say so once, and keep the conversation open (free practice has no limit).
          if (d.just_done) bubble("Girls' Castle", L.done, "", false);
        }
      })
      .catch(function (err) {
        // Not sent: put her words back so she does not have to say them again.
        busy = false; wait.remove(); mine.remove(); if (!input.value) { input.value = text; spoken = wasSpoken; }
        bubble("Girls' Castle", err.message || L.error, "", false);
      });
  });

  // Coach practice inside a challenge: a countdown to her goal. At the goal her achievement counts (congratulation
  // screen); she then keeps talking with no limit, or ends the conversation.
  var finishing = false, won = !!root.dataset.achieved;
  function finish() {
    if (finishing || !root.dataset.finish) return;
    finishing = true;
    form.hidden = true; if (rec && listening) { try { rec.stop(); } catch (e) {} }
    dropped = true; stopRecording(); hush();
    bubble("Girls' Castle", L.sending, "", false);
    var fd = new FormData(); fd.append("csrf_token", csrf);
    fetch(root.dataset.finish, { method: "POST", credentials: "same-origin", body: fd, headers: { "X-CSRFToken": csrf, "Accept": "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (d) { location.href = d.next || location.href; })
      .catch(function () { finishing = false; setTimeout(finish, 3000); });   // weak network: try again
  }
  var win = document.querySelector("[data-win]");
  function goalDone() {
    var q = function (s) { return root.querySelector(s); };
    if (q("[data-clock]")) { q("[data-clock]").hidden = true; q("[data-clock-label]").hidden = true; q("[data-goal-done]").hidden = false; }
  }
  function showWin(d) {
    goalDone();
    if (won || !win) return;
    won = true;
    var m = win.querySelector("[data-win-min]"); if (m) m.textContent = d.minutes;
    win.querySelector("[data-win-today]").textContent = L.win_today.replace("{n}", d.today);
    var pts = win.querySelector("[data-win-points]");
    if (d.points) { pts.textContent = L.win_points.replace("{n}", d.points); pts.hidden = false; }
    win.hidden = false;
    var h = win.querySelector("h2"); if (h) h.focus();
  }
  if (win) {
    win.querySelector("[data-win-continue]").addEventListener("click", function () { win.hidden = true; input.focus(); });
    win.querySelector("[data-win-end]").addEventListener("click", function () { win.hidden = true; finish(); });
    var endForm = root.querySelector("[data-finish-form]");
    if (endForm) endForm.addEventListener("submit", function (e) { e.preventDefault(); finish(); });
  }
  function reachGoal() {
    fetch(root.dataset.goal, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf, "Accept": "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.achieved) showWin(d);
        else if (d.need_answer) { goalDone(); bubble("Girls' Castle", L.need_answer, "", false); }
        else if (d.left) { endAt = Date.now() + d.left * 1000; setTimeout(tick, 1000); }
      })
      .catch(function () { setTimeout(reachGoal, 4000); });   // weak network: try again
  }
  var endAt = 0, clock = root.querySelector("[data-clock]");
  function tick() {
    var left = Math.max(0, Math.round((endAt - Date.now()) / 1000));
    if (clock) clock.textContent = Math.floor(left / 60) + ":" + ("0" + (left % 60)).slice(-2);
    if (left <= 0) { reachGoal(); return; }
    setTimeout(tick, 1000);
  }
  if (root.dataset.goal && !won) { endAt = Date.now() + parseInt(root.dataset.left || "0", 10) * 1000; tick(); }

  // Speaking, the server way: record a small file (about 3 KB a second), send it, and get the words back in the box.
  // Works on phones whose browser has no speech recognition. If it fails, the next tap uses the browser's own.
  var MAX_SECONDS = 90, recording = null, reading = false, sendAfter = false, dropped = false, serverEars = !!root.dataset.transcribe;
  function canRecord() { return serverEars && window.MediaRecorder && navigator.mediaDevices && navigator.mediaDevices.getUserMedia; }
  function micText(text, on) {
    micBtn.classList.toggle("btn-ruby", !!on);
    micBtn.querySelector("span").textContent = text || micBtn.getAttribute("aria-label");
  }
  function stopRecording() { if (recording && recording.rec && recording.rec.state !== "inactive") recording.rec.stop(); }
  function startRecording() {
    var r = recording = { rec: null, chunks: [], from: 0, timer: 0 };
    dropped = false;
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }).then(function (stream) {
      function off() { stream.getTracks().forEach(function (t) { t.stop(); }); }
      if (dropped) { off(); recording = null; return; }
      var opts = { audioBitsPerSecond: 24000 };
      ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"].some(function (type) {
        if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(type)) { opts.mimeType = type; return true; }
      });
      try { r.rec = new MediaRecorder(stream, opts); } catch (e) { r.rec = new MediaRecorder(stream); }
      r.rec.ondataavailable = function (e) { if (e.data && e.data.size) r.chunks.push(e.data); };
      r.rec.onstop = function () {
        off(); clearInterval(r.timer); recording = null;
        if (dropped) { sendAfter = false; micText(); return; }
        read(new Blob(r.chunks, { type: r.rec.mimeType || "audio/webm" }));
      };
      r.rec.start(1000); r.from = Date.now();
      function show() {
        var s = Math.floor((Date.now() - r.from) / 1000);
        micText(L.recording + " " + Math.floor(s / 60) + ":" + ("0" + s % 60).slice(-2), true);
        if (s >= MAX_SECONDS) stopRecording();
      }
      show(); r.timer = setInterval(show, 500);
      if (sendAfter) stopRecording();
    }).catch(function (e) {
      recording = null; sendAfter = false; micText();
      bubble("Girls' Castle", e && e.name === "NotFoundError" ? L.mic_no_mic : (e && e.name === "NotAllowedError" ? L.mic_not_allowed : L.mic_error), "", false);
    });
  }
  function upload(blob, tries) {
    var fd = new FormData(); fd.append("audio", blob, "answer");
    var ctl = window.AbortController ? new AbortController() : null, timer = setTimeout(function () { if (ctl) ctl.abort(); }, 60000);
    return fetch(root.dataset.transcribe, { method: "POST", credentials: "same-origin", body: fd, headers: { "X-CSRFToken": csrf }, signal: ctl ? ctl.signal : undefined })
      .then(function (r) { clearTimeout(timer); if (!r.ok) throw new Error("voice"); return r.json(); }, function (e) { clearTimeout(timer); throw e; })
      .catch(function (e) {
        if (tries <= 1) throw e;
        return new Promise(function (go) { setTimeout(go, 1500); }).then(function () { return upload(blob, tries - 1); });
      });
  }
  function sendNow() { if (form.requestSubmit) form.requestSubmit(); else form.querySelector("[type=submit]").click(); }
  function read(blob) {
    reading = true; micBtn.disabled = true; micText(L.reading);
    function end() { reading = false; micBtn.disabled = false; micText(); }
    upload(blob, 2).then(function (d) {
      end();
      var send = sendAfter; sendAfter = false;
      if (dropped) return;
      if (!d.text) { bubble("Girls' Castle", L.mic_no_speech, "", false); return; }
      input.value = (input.value ? input.value.trim() + " " : "") + d.text; spoken = true;
      if (send) sendNow(); else input.focus({ preventScroll: true });
    }).catch(function () {
      end();
      var send = sendAfter; sendAfter = false;
      if (dropped) return;
      if (SR) serverEars = false;
      bubble("Girls' Castle", L.voice_failed, "", false);
      if (send && input.value.trim()) sendNow();      // she had also typed something and pressed Send
    });
  }

  var SR = window.SpeechRecognition || window.webkitSpeechRecognition, rec = null, listening = false;
  micBtn.addEventListener("click", function () {
    if (recording) { stopRecording(); return; }
    if (canRecord() && !listening) { if (busy || reading) return; unlock(); hush(); startRecording(); return; }
    if (!SR) { bubble("Girls' Castle", L.no_sr, "", false); return; }
    if (listening) { rec.stop(); return; }
    hush();     // her turn: the coach stops reading aloud
    rec = new SR(); rec.lang = "en-US"; rec.interimResults = true; rec.continuous = false;
    var base = input.value ? input.value + " " : "";
    rec.onresult = function (e) {
      if (busy) return;
      var txt = ""; for (var k = 0; k < e.results.length; k++) txt += e.results[k][0].transcript;
      input.value = base + txt; spoken = true;
    };
    rec.onend = function () { listening = false; micBtn.classList.remove("btn-ruby"); micBtn.querySelector("span").textContent = micBtn.getAttribute("aria-label"); };
    rec.onerror = function (e) {
      if (busy && e.error === "aborted") return;     // we stopped the microphone because she pressed Send
      listening = false;
      micBtn.classList.remove("btn-ruby");
      micBtn.querySelector("span").textContent = micBtn.getAttribute("aria-label");
      var msg = L.mic_error;
      if (e.error === "not-allowed") msg = L.mic_not_allowed;
      else if (e.error === "service-not-allowed") msg = L.mic_service_not_allowed;
      else if (e.error === "no-speech") msg = L.mic_no_speech;
      else if (e.error === "audio-capture") msg = L.mic_no_mic;
      else if (e.error === "network") msg = L.mic_network;
      else if (e.error === "aborted") msg = L.mic_aborted;
      bubble("Girls' Castle", msg, "", false);
    };
    listening = true; micBtn.classList.add("btn-ruby"); micBtn.querySelector("span").textContent = L.listening;
    try { rec.start(); } catch (e) { listening = false; }
  });
})();
