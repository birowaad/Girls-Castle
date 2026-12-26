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
  function say(text) {
    if (!root.querySelector("[data-voice-out]").checked || !window.speechSynthesis) return;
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
        busy = false; wait.remove(); bubble("Coach Castle", d.reply, d.tip, false); say(d.reply);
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

  var SR = window.SpeechRecognition || window.webkitSpeechRecognition, rec = null, listening = false;
  micBtn.addEventListener("click", function () {
    if (!SR) { bubble("Girls' Castle", L.no_sr, "", false); return; }
    if (listening) { rec.stop(); return; }
    if (window.speechSynthesis) speechSynthesis.cancel();     // her turn: the coach stops reading aloud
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
