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
        }
      }).catch(function () {});
  }
  var v = root.querySelector("video[data-html5]");
  if (v) {
    v.addEventListener("play", function () { send("started", v.currentTime); });
    v.addEventListener("timeupdate", function () { if (v.duration && v.currentTime / v.duration >= 0.9) send("completed", v.currentTime); });
    v.addEventListener("ended", function () { send("completed", v.duration); });
  }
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
