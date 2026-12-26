/* Record button for course recording tasks (templates/courses/_recorder.html, server: courses.record).
   Records with MediaRecorder at a low bit rate (small files for slow networks), lets her listen, then sends one
   file. The recording stays in the page if sending fails, so "Try again" does not lose it.
   Without MediaRecorder (old phones) she can pick an audio file recorded with the phone instead. */
(function () {
  "use strict";
  function pickType() {
    if (!window.MediaRecorder || !MediaRecorder.isTypeSupported) return "";
    var types = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"];
    for (var i = 0; i < types.length; i++) if (MediaRecorder.isTypeSupported(types[i])) return types[i];
    return "";
  }
  function fmt(s) { s = Math.floor(s); return Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2); }

  function setup(root) {
    var $ = function (sel) { return root.querySelector(sel); };
    var d = root.dataset, need = parseInt(d.need || "0", 10);
    var bStart = $(".rec-start"), bStop = $(".rec-stop"), bSend = $(".rec-send"), bRedo = $(".rec-redo"), bDiscard = $(".rec-discard");
    var live = $(".rec-live"), timeEl = $(".rec-time"), bar = $(".rec-bar"), preview = $(".rec-preview");
    var msg = $(".rec-msg"), fileInput = $(".rec-input");
    if (!bStart) return;   // closed task
    var rec = null, stream = null, chunks = [], started = 0, timer = null, blob = null, seconds = 0, ext = "webm", offline = false;

    function show(el, on) { if (el) el.hidden = !on; }
    function say(text) { msg.textContent = text || ""; }
    function tick() {
      seconds = (Date.now() - started) / 1000;
      timeEl.textContent = fmt(seconds);
      if (bar && need) bar.style.width = Math.min(100, seconds / need * 100) + "%";
      if (need && seconds >= need && !root.dataset.reached) { root.dataset.reached = "1"; say(d.lReached); }
    }
    function stopStream() { if (stream) stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; }

    function start() {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
        say(d.lNoMic); var det = root.querySelector(".rec-file"); if (det) det.open = true; return;
      }
      navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }).then(function (s) {
        stream = s; chunks = []; blob = null; delete root.dataset.reached;
        var type = pickType(), opts = { audioBitsPerSecond: 24000 };
        if (type) opts.mimeType = type;
        try { rec = new MediaRecorder(s, opts); } catch (e) { rec = new MediaRecorder(s); }
        ext = /mp4/.test(rec.mimeType || type) ? "m4a" : (/ogg/.test(rec.mimeType || type) ? "ogg" : "webm");
        rec.ondataavailable = function (e) { if (e.data && e.data.size) chunks.push(e.data); };
        rec.onstop = function () {
          stopStream(); clearInterval(timer);
          blob = new Blob(chunks, { type: (rec.mimeType || type || "audio/webm").split(";")[0] });
          preview.src = URL.createObjectURL(blob); show(preview, true); show(live, false);
          show(bStop, false); show(bSend, true); show(bRedo, true); show(bDiscard, true); show(bStart, false);
          say(seconds < 5 ? d.lShort : notSent());
          bSend.disabled = seconds < 5;
        };
        rec.start(1000);
        started = Date.now(); seconds = 0; tick(); timer = setInterval(tick, 500);
        show(live, true); show(preview, false); show(bStart, false); show(bRedo, false); show(bDiscard, false); show(bSend, false); show(bStop, true);
        say("");
        bStop.focus();
      }).catch(function () { say(d.lNoMic); var det = root.querySelector(".rec-file"); if (det) det.open = true; });
    }
    function stop() { if (rec && rec.state !== "inactive") rec.stop(); }
    /* after "stop" the recording is only on her phone: say so, and say when it is shorter than the task needs */
    function notSent() {
      var s = Math.round(seconds);
      return need && s < need ? d.lNotEnough.replace("{have}", fmt(s)).replace("{need}", fmt(need)) : d.lNotSent;
    }
    function build(token) {
      var fd = new FormData();
      fd.append("csrf_token", token);
      fd.append("seconds", String(Math.round(seconds)));
      fd.append("audio", blob, "recording." + ext);
      return { body: fd };
    }
    function failed(text) {
      say(text); bSend.disabled = false; bRedo.disabled = false; bDiscard.disabled = false; bSend.textContent = d.lRetry;
    }
    function send() {
      if (!blob) return;
      offline = false;
      bSend.disabled = true; bRedo.disabled = true; bDiscard.disabled = true; say(d.lSending);
      window.gcSave(d.url, build).then(function (r) {
        var j = r.data;
        if (r.ok && j.ok) {
          blob = null;        // it is on the server: she may leave the page
          if (j.done_url) { window.location.href = j.done_url; return; }
          say(j.message || ""); setTimeout(function () { window.location.reload(); }, 1600);
        } else {
          failed(r.signedOut ? d.lSignedOut : (j && j.error) || d.lRetry);
        }
      }).catch(function () { offline = true; failed(d.lRetry); });
    }
    window.addEventListener("online", function () { if (offline) send(); });
    /* leaving now would lose a recording she has not sent */
    window.addEventListener("beforeunload", function (e) {
      if (blob || (rec && rec.state === "recording")) { e.preventDefault(); e.returnValue = ""; }
    });
    /* drop the attempt she has not sent yet; a recording sent earlier stays as it is */
    function discard() {
      blob = null; chunks = []; seconds = 0; delete root.dataset.reached;
      if (preview.src) { preview.pause(); URL.revokeObjectURL(preview.src); preview.removeAttribute("src"); }
      if (fileInput) fileInput.value = "";
      show(preview, false); show(bSend, false); show(bRedo, false); show(bDiscard, false); show(bStart, true);
      say(""); bStart.focus();
    }
    bStart.addEventListener("click", start);
    bDiscard.addEventListener("click", discard);
    bStop.addEventListener("click", stop);
    bRedo.addEventListener("click", function () { show(preview, false); start(); });
    bSend.addEventListener("click", send);
    if (fileInput) fileInput.addEventListener("change", function () {
      var f = fileInput.files && fileInput.files[0];
      if (!f) return;
      var a = new Audio(); a.preload = "metadata";
      a.onloadedmetadata = function () {
        if (isFinite(a.duration)) return ready();
        // files recorded by a browser carry no length: jump to the end so the browser works it out
        a.ondurationchange = function () { if (isFinite(a.duration)) { a.ondurationchange = null; ready(); } };
        a.currentTime = 1e7;
      };
      function ready() {
        seconds = a.duration;
        blob = f; var n = (f.name || "").toLowerCase();
        ext = n.slice(n.lastIndexOf(".") + 1) || "m4a";
        preview.src = a.src; show(preview, true); show(bSend, true); show(bStart, true); show(bRedo, false); show(bDiscard, true);
        bSend.disabled = seconds < 5; say(seconds < 5 ? d.lShort : fmt(seconds) + " · " + notSent());
      }
      a.onerror = function () { say(d.lBadFile); };
      a.src = URL.createObjectURL(f);
    });
  }
  function init() { document.querySelectorAll("[data-recorder]").forEach(setup); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
