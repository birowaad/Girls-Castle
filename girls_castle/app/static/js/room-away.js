// The call while she is away from the page: another app, a locked screen, a page the phone closed (needs voice.js).
// - The screen does not turn itself off while she looks at the room.
// - The phone's media controls name the session. On Android they also show it in the notifications and on the lock screen.
// - If the phone or a refresh unloads the page during the call, opening it again puts her back in, microphone muted.
// - One short note tells her what to expect on her own device.
// A web page cannot do more than the browser allows: see the notes per device in translations ("away.*").
(function () {
  var call = window.castleCall, box = document.querySelector("[data-voicebox]"), note = box && box.querySelector("[data-away]");
  if (!call || !note) return;
  var L = JSON.parse(note.dataset.labels), text = note.querySelector("[data-away-text]"), muteB = box.querySelector("[data-v-mute]");
  var mic = document.querySelector("[data-mic]"), kind = (mic && mic.dataset.kind) || "computer", shown = null;
  if (/^iphone/.test(kind)) kind = navigator.standalone ? "iphone_app" : "iphone";
  else if (/android/i.test(navigator.userAgent) && kind !== "inapp") kind = "android";
  else if (kind !== "inapp") kind = "computer";

  // ------------------------------------------------------------------ the note
  function say(key) { shown = key; note.hidden = !key; if (key) text.textContent = L[key]; }
  function known() { try { return localStorage.getItem("gc-away") === kind; } catch (e) { return false; } }
  note.querySelector("[data-away-ok]").addEventListener("click", function () {
    if (shown === kind) { try { localStorage.setItem("gc-away", kind); } catch (e) {} }
    say(null);
  });
  if (kind === "inapp" || kind === "iphone_app") say(kind);       // these two are worth knowing before she joins

  // ------------------------------------------------------------------ the screen stays on
  var lock = null;
  function awake() {
    if (!navigator.wakeLock || lock || document.hidden || !call.active()) return;
    lock = navigator.wakeLock.request("screen");
    lock.then(function (l) {
      l.addEventListener("release", function () { lock = null; });       // the browser drops it whenever she looks away
      if (!call.active()) l.release();
    }, function () { lock = null; });                                    // refused, for example when the battery is low
  }
  document.addEventListener("visibilitychange", awake);

  // ------------------------------------------------------------------ notification and lock-screen controls
  var ms = navigator.mediaSession, quiet = null, byControl = false;
  function silence() {                   // 10 seconds of silence: Android shows the controls only for a playing sound
    var n = 80000, b = new DataView(new ArrayBuffer(44 + n)), w = function (at, s) { for (var i = 0; i < s.length; i++) b.setUint8(at + i, s.charCodeAt(i)); };
    w(0, "RIFF"); b.setUint32(4, 36 + n, true); w(8, "WAVEfmt "); b.setUint32(16, 16, true); b.setUint16(20, 1, true); b.setUint16(22, 1, true);
    b.setUint32(24, 8000, true); b.setUint32(28, 8000, true); b.setUint16(32, 1, true); b.setUint16(34, 8, true); w(36, "data"); b.setUint32(40, n, true);
    for (var i = 44; i < 44 + n; i++) b.setUint8(i, 128);
    var a = new Audio(URL.createObjectURL(new Blob([b.buffer], { type: "audio/wav" }))); a.loop = true; a.dataset.away = "1"; return a;
  }
  function setMuted(want) { if (call.active() && call.muted() !== want) muteB.click(); }
  function on(action, fn) { try { ms.setActionHandler(action, fn); } catch (e) {} }
  function show() {
    if (!ms || !window.MediaMetadata || !call.active()) return;
    ms.metadata = new MediaMetadata({ title: L.live + ": " + box.dataset.title, artist: call.muted() ? L.mic_off : L.mic_on, album: "Girls' Castle",
      artwork: [{ src: "/static/icons/icon-512.png", sizes: "512x512", type: "image/png" }] });
    ms.playbackState = call.muted() ? "paused" : "playing";
    try { ms.setMicrophoneActive(!call.muted()); } catch (e) {}
  }
  function controls() {
    if (!ms) return;
    on("hangup", function () { box.querySelector("[data-v-leave]").click(); });
    on("togglemicrophone", function () { setMuted(!call.muted()); });
    if (kind === "android") {
      on("pause", function () { if (!call.muted()) { byControl = true; setMuted(true); } });
      // a headset can send "play" by itself: it opens the microphone only if these controls muted it
      on("play", function () { if (byControl) setMuted(false); if (quiet) quiet.play().catch(function () {}); });
      if (!quiet) quiet = silence();
      quiet.play().catch(function () {});
    }
    show();
  }
  new MutationObserver(function () { if (!call.muted()) byControl = false; show(); }).observe(muteB, { attributes: true, attributeFilter: ["aria-pressed"] });
  document.addEventListener("visibilitychange", function () { if (!document.hidden && call.active() && quiet && quiet.paused) quiet.play().catch(function () {}); });

  // ------------------------------------------------------------------ back in after the page was unloaded
  var KEY = "gc-in-call";
  function read() { try { return JSON.parse(sessionStorage.getItem(KEY)); } catch (e) { return null; } }
  function write(v) { try { if (v) sessionStorage.setItem(KEY, JSON.stringify(v)); else sessionStorage.removeItem(KEY); } catch (e) {} }
  var was = read(), resumed = false, moving = false;
  // The platform moves her to a small room (room.js): the new page joins the call by itself, her microphone as it was.
  window.castleAway = { moveTo: function (url) {
    if (!call.active()) return;
    write({ url: url, at: Date.now(), moved: true, muted: call.muted() }); moving = true;
  } };
  write(null);
  if (was && was.url === location.pathname && Date.now() - was.at < 600000 && navigator.permissions) {
    // only where the browser remembers her "allow": otherwise she presses Join herself
    try {
      navigator.permissions.query({ name: "microphone" }).then(function (p) {
        if (p.state !== "granted" || call.active()) return;
        resumed = true; box.querySelector("[data-v-join]").click();
      }).catch(function () {});
    } catch (e) {}
  }

  document.addEventListener("castle:call-start", function () {
    awake(); controls(); here();
    if (resumed && was.moved) { resumed = false; if (was.muted) setMuted(true); }
    else if (resumed) { resumed = false; setMuted(true); say("resumed"); }
    else if (!known()) say(kind);
  });
  document.addEventListener("castle:mic-error", function () { resumed = false; });
  function here() { if (!moving) write({ url: location.pathname, at: Date.now() }); }
  document.addEventListener("castle:call", here);
  document.addEventListener("castle:mic-held", function (e) { if (e.detail.held) say("held"); else if (shown === "held") say(null); });
  document.addEventListener("castle:call-end", function () {
    if (!moving) write(null);
    say(null); byControl = false;
    if (lock) lock.then(function (l) { l.release(); }, function () {});
    if (quiet) quiet.pause();
    if (ms) { ms.metadata = null; ms.playbackState = "none"; ["hangup", "togglemicrophone", "pause", "play"].forEach(function (a) { on(a, null); }); }
  });
})();
