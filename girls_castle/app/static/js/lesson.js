// Updates lesson progress automatically: "started" when the video plays, "completed" when it ends
// (or 90% has been watched). Works for YouTube links and direct .mp4/.webm files.
(function () {
  var root = document.getElementById("lesson");
  if (!root) return;
  var sent = {}, wanted = null, busy = false, tries = 0, timer = null, note = null;
  function say(text) {
    if (!text) { if (note) note.hidden = true; return; }
    if (!note) {
      note = document.createElement("p"); note.className = "chip chip-wait"; note.setAttribute("role", "status");
      note.setAttribute("data-save-note", ""); note.style.whiteSpace = "normal";
      document.getElementById("lesson-top").insertAdjacentElement("afterend", note);
    }
    note.textContent = text; note.hidden = false;
  }
  function send(status, seconds) {
    if (sent[status]) return; sent[status] = true;
    if (!wanted || status === "completed") wanted = { status: status, seconds: Math.round(seconds || 0) };
    flush();
  }
  // One request at a time. On a weak network it is sent again until it arrives: a finished video must not stay "not started".
  function flush() {
    if (busy || !wanted) return;
    clearTimeout(timer); busy = true;
    var now = wanted;
    window.gcSave(root.dataset.progress, function () {
      return { headers: { "Content-Type": "application/json" }, body: JSON.stringify(now), keepalive: true };
    }).then(function (r) {
      busy = false;
      if (r.ok) {
        if (wanted === now) wanted = null;
        tries = 0; say(""); saved(r.data); flush();
      } else if (r.signedOut) { say(root.dataset.lSignedOut); again(); }
      else if (r.status >= 500 || r.status === 429) later();
      else { wanted = null; if (now.status === "completed") say((r.data && r.data.error) || root.dataset.lFailed); }
    }).catch(function () { busy = false; later(); });
  }
  function later() { if (wanted && wanted.status === "completed") say(root.dataset.lSaving); again(); }
  function again() { timer = setTimeout(flush, Math.min(60, 3 * Math.pow(2, tries++)) * 1000); }
  window.addEventListener("online", function () { tries = 0; flush(); });
  function saved(d) {
    if (d.status !== "completed") return;
    var chip = root.querySelector("[data-status]"); chip.textContent = root.dataset.doneLabel; chip.classList.add("chip-gold");
    if (d.points && root.dataset.pointsLabel) {   // "+2 castle points" next to the status
      var p = document.createElement("span"); p.className = "chip chip-gold"; p.setAttribute("role", "status");
      p.textContent = root.dataset.pointsLabel.replace("{n}", d.points); chip.insertAdjacentElement("afterend", p);
    }
    if (d.done_url && root.dataset.wellDone) {   // the congratulation screen, without cutting the video short
      var a = document.createElement("a"); a.className = "btn btn-primary btn-sm"; a.href = d.done_url;
      a.textContent = root.dataset.wellDone; a.style.marginInlineStart = "8px"; a.setAttribute("role", "status");
      chip.parentNode.appendChild(a);
    }
  }
  var v = root.querySelector("video[data-html5]") || root.querySelector("audio[data-html5]");
  if (v) {
    v.addEventListener("play", function () { send("started", v.currentTime); });
    v.addEventListener("timeupdate", function () { if (v.duration && v.currentTime / v.duration >= 0.9) send("completed", v.currentTime); });
    v.addEventListener("ended", function () { send("completed", v.duration); });
  }
  // course media: no right-click saving, and the member's name drifts across the picture as a watermark
  root.querySelectorAll("[data-protect]").forEach(function (box) {
    box.addEventListener("contextmenu", function (e) { e.preventDefault(); });
    box.addEventListener("dragstart", function (e) { e.preventDefault(); });
    var wm = box.querySelector(".wm");
    if (!wm) return;
    function move() {
      wm.style.top = (8 + Math.random() * 72) + "%";
      wm.style.insetInlineStart = (4 + Math.random() * 46) + "%";
    }
    move(); setInterval(move, 12000);
  });
  var ext = root.querySelector("[data-external]");
  if (ext) ext.addEventListener("click", function () { send("started", 0); });
  var host = document.getElementById("yt-player");
  if (host) {
    window.onYouTubeIframeAPIReady = function () {
      var player = new YT.Player("yt-player", {
        videoId: host.dataset.videoId, width: "100%", height: "100%",
        playerVars: { rel: 0, modestbranding: 1 },
        events: { onStateChange: function (e) {
          if (e.data === YT.PlayerState.PLAYING) send("started", player.getCurrentTime());
          if (e.data === YT.PlayerState.ENDED) send("completed", player.getDuration());
        } }
      });
      setInterval(function () {
        try { var d = player.getDuration(), c = player.getCurrentTime(); if (d && c / d >= 0.9) send("completed", c); } catch (e) {}
      }, 5000);
    };
    var s = document.createElement("script"); s.src = "https://www.youtube.com/iframe_api"; document.head.appendChild(s);
  }
})();
