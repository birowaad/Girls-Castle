/* The course group and the castle community: pictures, voice notes, mentions and polls (courses/circle_extras.py).
   cheer.js sends the message; this file hands it the picture and the voice note through form.gcExtra. Without
   JavaScript a picture and a poll still work with the plain form. */
(function () {
  "use strict";
  var cfg = document.currentScript.dataset, MAX = parseInt(cfg.max, 10), SIDE = 1080;
  var tag = document.getElementById("circle-names"), NAMES = tag ? JSON.parse(tag.textContent) : [];
  function clock(s) { s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ":" + ("0" + s % 60).slice(-2); }

  /* ---- a picture is made small on the phone, before it uses her internet ---- */
  function shrink(file, done, bad) {
    var url = URL.createObjectURL(file), img = new Image();
    img.onload = function () {
      var k = Math.min(1, SIDE / Math.max(img.naturalWidth, img.naturalHeight)), c = document.createElement("canvas");
      c.width = Math.max(1, Math.round(img.naturalWidth * k)); c.height = Math.max(1, Math.round(img.naturalHeight * k));
      var x = c.getContext("2d");
      x.fillStyle = "#fff"; x.fillRect(0, 0, c.width, c.height); x.drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      c.toBlob(function (b) { if (b) done(b); else bad(); }, "image/jpeg", .8);
    };
    img.onerror = function () { URL.revokeObjectURL(url); bad(); };
    img.src = url;
  }

  function audioType() {
    var types = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"];
    for (var i = 0; i < types.length; i++) if (MediaRecorder.isTypeSupported(types[i])) return types[i];
    return "";
  }

  var busyMic = null;                                       // one recording at a time on the page
  document.querySelectorAll("[data-circle]").forEach(function (form) {
    var $ = function (s) { return form.querySelector(s); };
    var say = $(".cheer-say"), send = $('[type="submit"]'), area = form.elements.body, input = form.elements.photo;
    var photoBox = $("[data-photo-box]"), live = $("[data-live]"), voiceBox = $("[data-voice-box]"), mic = $("[data-voice]");
    var photo = null, voice = null, voiceExt = "", player = voiceBox.querySelector("audio"), thumb = photoBox.querySelector("img");

    function free(el) { if (el.src) { URL.revokeObjectURL(el.src); el.removeAttribute("src"); } }
    function dropPhoto() { photo = null; input.value = ""; free(thumb); photoBox.hidden = true; }
    function dropVoice() { voice = null; player.pause(); free(player); voiceBox.hidden = true; }
    form.gcExtra = function (data) {
      data.delete("photo");
      if (photo) data.set("photo", photo, "photo.jpg");
      if (voice) data.set("voice", voice, "voice." + voiceExt);
    };
    form.addEventListener("reset", function () { dropPhoto(); dropVoice(); });       // sent
    form.addEventListener("click", function (e) {
      var b = e.target.closest("[data-drop]");
      if (b) { (b.dataset.drop === "photo" ? dropPhoto : dropVoice)(); area.focus(); }
    });
    window.addEventListener("beforeunload", function (e) { if (photo || voice || !live.hidden) { e.preventDefault(); e.returnValue = ""; } });

    input.addEventListener("change", function () {
      var file = input.files[0];
      if (!file) return;
      send.disabled = true; say.textContent = "";
      shrink(file, function (b) {
        dropPhoto(); photo = b; thumb.src = URL.createObjectURL(b); photoBox.hidden = false; send.disabled = false;
      }, function () { dropPhoto(); send.disabled = false; say.textContent = cfg.photoBad; });
    });

    if (window.MediaRecorder && navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
      mic.hidden = false;
      mic.addEventListener("click", function () {
        if (busyMic) return;
        busyMic = form; say.textContent = "";
        navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }).then(function (stream) {
          var type = audioType(), chunks = [], began = Date.now(), rec, timer;
          var opts = { audioBitsPerSecond: 32000 };
          if (type) opts.mimeType = type;
          try { rec = new MediaRecorder(stream, opts); } catch (x) { rec = new MediaRecorder(stream); }
          function stop() { if (rec.state !== "inactive") rec.stop(); }
          rec.ondataavailable = function (e) { if (e.data && e.data.size) chunks.push(e.data); };
          rec.onstop = function () {
            clearInterval(timer); stream.getTracks().forEach(function (tr) { tr.stop(); });
            var kind = (rec.mimeType || type || "audio/webm").split(";")[0];
            dropVoice();
            voice = new Blob(chunks, { type: kind }); voiceExt = /mp4/.test(kind) ? "m4a" : /ogg/.test(kind) ? "ogg" : "webm";
            player.src = URL.createObjectURL(voice);
            live.hidden = true; voiceBox.hidden = false; send.disabled = mic.disabled = false; busyMic = null; send.focus();
          };
          rec.start(1000);
          live.hidden = false; voiceBox.hidden = true; send.disabled = mic.disabled = true;
          $("[data-clock]").textContent = clock(0) + " / " + clock(MAX);
          timer = setInterval(function () {
            var s = (Date.now() - began) / 1000;
            $("[data-clock]").textContent = clock(Math.min(s, MAX)) + " / " + clock(MAX);
            if (s >= MAX) stop();
          }, 500);
          $("[data-stop]").onclick = stop; $("[data-stop]").focus();
        }).catch(function () { busyMic = null; say.textContent = cfg.noMic; });
      });
    }

    /* ---- mentions: "@" opens the names of those who wrote here ---- */
    if (!NAMES.length) return;
    var list = document.createElement("div"), at = $("[data-at]");
    list.className = "circle-names"; list.hidden = true; list.setAttribute("role", "group"); list.setAttribute("aria-label", cfg.names);
    area.closest(".field").appendChild(list);
    function typed() { var m = /(?:^|\s)@([^@\n]{0,40})$/.exec(area.value.slice(0, area.selectionStart)); return m ? m[1] : null; }
    function close() { list.hidden = true; list.textContent = ""; }
    function suggest() {
      var q = typed();
      list.textContent = "";
      if (q !== null) NAMES.filter(function (n) { return n.toLowerCase().indexOf(q.toLowerCase()) !== -1 && q !== n + " "; })
        .slice(0, 5).forEach(function (n) {
          var b = document.createElement("button"), i = document.createElement("bdi");
          b.type = "button"; i.textContent = n; b.appendChild(i);
          b.addEventListener("click", function () {
            var end = area.selectionStart, from = end - typed().length;
            area.setRangeText(n + " ", from, end, "end");
            area.dispatchEvent(new Event("input", { bubbles: true })); close(); area.focus();
          });
          list.appendChild(b);
        });
      list.hidden = !list.children.length;
    }
    area.addEventListener("input", suggest);
    area.addEventListener("keydown", function (e) { if (e.key === "ArrowDown" && !list.hidden) { e.preventDefault(); list.firstChild.focus(); } });
    list.addEventListener("keydown", function (e) {
      var next = e.key === "ArrowDown" ? document.activeElement.nextSibling : e.key === "ArrowUp" ? document.activeElement.previousSibling || area : null;
      if (next) { e.preventDefault(); next.focus(); }
    });
    form.addEventListener("keydown", function (e) { if (e.key === "Escape" && !list.hidden) { close(); area.focus(); } });
    at.hidden = false;
    at.addEventListener("click", function () {
      var before = area.value.slice(0, area.selectionStart);
      area.focus(); area.setRangeText((before && !/\s$/.test(before) ? " " : "") + "@", area.selectionStart, area.selectionEnd, "end");
      area.dispatchEvent(new Event("input", { bubbles: true }));
    });
  });

  /* ---- "Reply" under a reply: answers in the same conversation and names her ---- */
  document.querySelectorAll("[data-answer]").forEach(function (b) {
    b.hidden = false;
    b.addEventListener("click", function () {
      var box = document.getElementById("a" + b.dataset.answer), area = box.querySelector("textarea"), name = "@" + b.dataset.name + " ";
      box.open = true;
      if (area.value.indexOf(name.trim()) === -1) {
        area.value = name + area.value;
        area.dispatchEvent(new Event("change", { bubbles: true }));
      }
      area.focus(); area.setSelectionRange(area.value.length, area.value.length);
    });
  });

  /* ---- reactions stay small: the heart, those already used, and "+" for the rest ---- */
  document.querySelectorAll(".circle-post .cheer").forEach(function (form) {
    var b = document.createElement("button"), row = form.querySelector(".cheer-btns");
    b.type = "button"; b.className = "cheer-plus"; b.textContent = "+"; b.setAttribute("aria-label", cfg.more);
    function fold(on) { form.classList.toggle("is-folded", on); b.setAttribute("aria-expanded", on ? "false" : "true"); b.textContent = on ? "+" : "−"; }
    b.addEventListener("click", function () { fold(!form.classList.contains("is-folded")); });
    row.addEventListener("click", function (e) { if (e.target.closest("[data-kind]")) setTimeout(function () { fold(true); }, 0); });
    row.appendChild(b); fold(true);
  });

  /* ---- a vote, without reloading ---- */
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.matches("[data-vote]") || !e.submitter || !window.gcSave) return;
    e.preventDefault();
    if (form.dataset.busy) return;
    form.dataset.busy = "1";
    var option = e.submitter.value;
    window.gcSave(form.action, function () { var d = new FormData(); d.set("option", option); return { body: d }; }).then(function (r) {
      if (!r.ok) throw r;
      var box = document.createElement("div");
      box.innerHTML = r.data.html;
      var fresh = box.querySelector("form");
      form.replaceWith(fresh);
      fresh.querySelector('[aria-pressed="true"]').focus();
    }).catch(function () { delete form.dataset.busy; form.querySelector(".cheer-say").textContent = form.dataset.failed; });
  });

  /* ---- a voice note: one round button, the place in the note, the speed ---- */
  var PLAY = '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M7 4l13 8-13 8z"/></svg>';
  var PAUSE = '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M6 4h4v16H6zM14 4h4v16h-4z"/></svg>';
  var playing = null;
  document.querySelectorAll("[data-voice-note]").forEach(function (box) {
    var a = box.querySelector("audio"), d = box.dataset, total = parseInt(d.seconds, 10) || 1;
    var b = document.createElement("button"), bar = document.createElement("input"), time = document.createElement("small"), speed = document.createElement("button");
    b.type = speed.type = "button"; b.className = "circle-play"; speed.className = "circle-speed"; bar.className = "circle-wave";
    bar.type = "range"; bar.min = 0; bar.max = total; bar.step = "any"; bar.value = 0; bar.setAttribute("aria-label", a.getAttribute("aria-label"));
    speed.textContent = "1×"; speed.setAttribute("aria-label", d.speed); time.textContent = clock(total);
    function face() { b.innerHTML = a.paused ? PLAY : PAUSE; b.setAttribute("aria-label", a.paused ? d.play : d.pause); }
    face(); box.classList.add("is-on");
    [b, bar, time, speed].forEach(function (el) { box.appendChild(el); });
    b.addEventListener("click", function () {
      if (!a.paused) return a.pause();
      if (playing && playing !== a) playing.pause();
      playing = a; a.play().catch(function () { box.classList.remove("is-on"); [b, bar, time, speed].forEach(function (el) { el.remove(); }); });
    });
    ["play", "pause", "ended"].forEach(function (n) { a.addEventListener(n, face); });
    a.addEventListener("ended", function () { bar.value = 0; time.textContent = clock(total); });
    a.addEventListener("timeupdate", function () { if (!a.ended) { bar.value = a.currentTime; time.textContent = clock(a.currentTime || total); } });
    bar.addEventListener("input", function () { a.currentTime = parseFloat(bar.value); });
    speed.addEventListener("click", function () {
      var next = a.playbackRate === 1 ? 1.5 : a.playbackRate === 1.5 ? .75 : 1;      // slower helps with pronunciation
      a.playbackRate = a.defaultPlaybackRate = next; speed.textContent = next + "×";
    });
  });

  /* a link to a reply that is folded away */
  function unfold() {
    var el = /^#m\d+$/.test(location.hash) && document.getElementById(location.hash.slice(1)), box = el && el.closest(".circle-old");
    if (box && !box.open) { box.open = true; el.scrollIntoView(); }
  }
  window.addEventListener("hashchange", unfold); unfold();
})();
