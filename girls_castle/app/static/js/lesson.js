// Updates lesson progress automatically: "started" when the video plays, "completed" when it ends
// (or 90% has been watched). Works for YouTube links and direct .mp4/.webm files.
(function () {
  var root = document.getElementById("lesson");
  if (!root) return;
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var sent = {};
  function send(status, seconds) {
    if (sent[status]) return; sent[status] = true;
    fetch(root.dataset.progress, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify({ status: status, seconds: Math.round(seconds || 0) }) })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.status === "completed") {
          var chip = root.querySelector("[data-status]"); chip.textContent = root.dataset.doneLabel; chip.classList.add("chip-gold");
          if (d.points && root.dataset.pointsLabel) {   // "+2 castle points" next to the status
            var p = document.createElement("span"); p.className = "chip chip-gold"; p.setAttribute("role", "status");
            p.textContent = root.dataset.pointsLabel.replace("{n}", d.points); chip.insertAdjacentElement("afterend", p);
          }
          if (d.just_done) showDone();
        }
      }).catch(function () {});
  }
  // the congratulations screen (courses/_lesson_done.html): opened by the server after a form, or here after a video
  var done = document.getElementById("lesson-done");
  function showDone() {
    if (!done) return;
    done.hidden = false;
    var h = document.getElementById("lesson-done-h"); if (h) h.focus();
  }
  if (done) {
    done.querySelectorAll("[data-close-done]").forEach(function (b) { b.addEventListener("click", function () { done.hidden = true; }); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") done.hidden = true; });
    if (!done.hidden) { var h0 = document.getElementById("lesson-done-h"); if (h0) h0.focus(); }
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
