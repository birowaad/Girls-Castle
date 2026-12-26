// "Try my microphone" (partials/mic_check.html), in a session room and on an event page.
// Asks for the microphone only, never the camera. The sound stays on her device and the test ends by itself.
// When the microphone is blocked it opens the steps for the browser she is using.
(function () {
  var box = document.querySelector("[data-mic]");
  if (!box || box.dataset.on) return;
  box.dataset.on = "1";
  var L = JSON.parse(box.dataset.labels), $ = function (s) { return box.querySelector(s); };
  var text = $("[data-mic-say]"), btn = $("[data-mic-try]"), level = $("[data-mic-level]"), help = $("[data-mic-help]");
  var stream = null, ctx = null, timer = null, turn = 0, heard = false;
  var ua = navigator.userAgent, md = navigator.mediaDevices;
  var MAX_MS = 15000, QUIET_MS = 5000, LOUD = 10;            // level (of 128) that counts as a voice

  // ------------------------------------------------------------------ which steps are hers
  function browser() {
    var ios = /iphone|ipad|ipod/i.test(ua) || (/macintosh/i.test(ua) && navigator.maxTouchPoints > 1);
    if (/FBAN|FBAV|Instagram|Telegram|WhatsApp|Snapchat|TikTok|musical_ly/i.test(ua) || window.TelegramWebview || window.TelegramWebviewProxy ||
        /; wv\)/.test(ua)) return "inapp";
    if (ios) return /CriOS|EdgiOS|FxiOS/.test(ua) ? "iphone_chrome" : "iphone";
    if (/SamsungBrowser/i.test(ua)) return "samsung";
    if (/firefox/i.test(ua)) return "firefox";
    if (/android/i.test(ua)) return "android";
    return /macintosh/i.test(ua) && /safari/i.test(ua) && !/chrome|chromium|edg/i.test(ua) ? "mac" : "computer";
  }
  var kind = box.dataset.kind = browser(), mine = $('[data-mic-for="' + kind + '"]');
  if (mine) { mine.open = true; mine.classList.add("is-mine"); help.insertBefore(mine, $("[data-mic-others]")); $("[data-mic-others]").open = false; }

  function say(key, look) {
    text.textContent = L[key];
    box.dataset.look = look || "";
    btn.textContent = stream ? L.stop : key === "idle" ? L.try : L.again;
  }
  function inCall() {
    // the event page can be open in a frame over the room while the call goes on: leave its microphone alone
    try { return [window, window.parent].some(function (w) { return w.castleCall && w.castleCall.active(); }); } catch (e) { return false; }
  }

  // ------------------------------------------------------------------ the test
  function release() {
    turn++; clearInterval(timer);
    if (stream) stream.getTracks().forEach(function (t) { t.stop(); });
    if (ctx) ctx.close().catch(function () {});
    stream = ctx = null; level.hidden = true; btn.disabled = false;
  }
  function failed(e) {
    var n = e && e.name, m = (e && e.message) || "";
    release();
    if (n === "NotFoundError") return say("none", "bad");
    if (n === "NotReadableError" || n === "AbortError") return say("busy", "bad");
    if (/dismissed/i.test(m)) return say("dismissed", "bad");          // she closed the question: it can be asked again
    if (n !== "NotAllowedError" && n !== "SecurityError") return say("insecure", "bad");
    say(kind === "inapp" ? "inapp" : /system/i.test(m) ? "system" : "denied", "bad");
    help.open = true;
  }
  function start() {
    if (!md || !md.getUserMedia) { say(kind === "inapp" ? "inapp" : "insecure", "bad"); help.open = true; return; }
    var my = ++turn;
    // made inside the tap, or an iPhone keeps it asleep
    try { ctx = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { ctx = null; }
    btn.disabled = true; say("asking");
    md.getUserMedia({ audio: true, video: false }).then(function (s) {
      if (my !== turn) { s.getTracks().forEach(function (t) { t.stop(); }); return; }
      stream = s; btn.disabled = false; heard = false; help.open = false;
      if (!ctx) { release(); say("done", "good"); return; }
      if (ctx.state === "suspended") ctx.resume().catch(function () {});
      var an = ctx.createAnalyser(), buf = new Uint8Array(4096), bar = level.firstElementChild, began = Date.now(), loud = 0;
      an.fftSize = 4096; ctx.createMediaStreamSource(s).connect(an);
      level.hidden = false; say("speak");
      timer = setInterval(function () {
        an.getByteTimeDomainData(buf);
        var peak = 0, gone = Date.now() - began;
        for (var i = 0; i < buf.length; i++) peak = Math.max(peak, Math.abs(buf[i] - 128));
        bar.style.width = Math.min(100, peak * 1.6) + "%";
        if (peak > LOUD) loud++;
        if (!heard && loud >= 3) { heard = true; say("heard", "good"); }
        else if (!heard && gone > QUIET_MS && box.dataset.look !== "bad") say("silent", "bad");
        if (gone > MAX_MS) { var ok = heard; release(); say(ok ? "done" : "silent", ok ? "good" : "bad"); }
      }, 100);
    }).catch(function (e) { if (my === turn) failed(e); });
  }
  btn.addEventListener("click", function () {
    if (!stream) { start(); return; }
    var ok = heard; release(); say(ok ? "done" : "idle", ok ? "good" : "");
  });

  // ------------------------------------------------------------------ what the browser already decided
  // Not every browser answers; then the first tap tells.
  if (navigator.permissions && navigator.permissions.query) {
    try {
      navigator.permissions.query({ name: "microphone" }).then(function (p) {
        var show = function (first) {
          if (stream || btn.disabled) return;                  // a test is running
          if (p.state === "denied") { say(kind === "inapp" ? "inapp" : "denied", "bad"); help.open = true; }
          else if (!first) { help.open = false; say(p.state === "granted" ? "done" : "idle", p.state === "granted" ? "good" : ""); }
        };
        show(true); p.onchange = function () { show(false); };
      }).catch(function () {});
    } catch (e) {}
  }

  // ------------------------------------------------------------------ together with the call (voice.js)
  document.addEventListener("castle:mic-wanted", function () { release(); });
  document.addEventListener("castle:call-start", function () { box.hidden = true; });
  document.addEventListener("castle:call-end", function () { box.hidden = false; say("idle"); });
  document.addEventListener("castle:mic-error", function (e) {
    box.hidden = false; failed(e.detail.error);
    if (!inCall()) box.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });
  window.addEventListener("pagehide", release);
  if (inCall()) box.hidden = true;

  // The room guide opens by itself on her first visit only, and closes when she joins the call.
  var guide = document.querySelector("[data-room-guide]");
  if (guide) {
    try { if (!localStorage.getItem("gc-room-guide")) { guide.open = true; localStorage.setItem("gc-room-guide", "1"); } } catch (e) {}
    document.addEventListener("castle:call-start", function () { guide.open = false; });
  }
})();
