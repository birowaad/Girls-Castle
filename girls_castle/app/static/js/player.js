/* The team's recording player (templates/partials/_player.html): speed buttons and 10-second jumps.
   The chosen speed is remembered on this device and used for every recording. Starting one pauses the others. */
(function () {
  "use strict";
  var KEY = "gc_audio_rate", boxes = Array.prototype.slice.call(document.querySelectorAll("[data-ap]"));
  if (!boxes.length) return;
  var rates = Array.prototype.map.call(boxes[0].querySelectorAll("[data-rate]"), function (b) { return +b.dataset.rate; });
  var rate = 1;
  try { rate = +localStorage.getItem(KEY) || 1; } catch (e) { /* private window */ }
  if (rates.indexOf(rate) === -1) rate = 1;

  function apply(box) {
    var au = box.querySelector("audio");
    au.defaultPlaybackRate = rate;       // loading a file puts playbackRate back to this
    au.playbackRate = rate;
    box.querySelectorAll("[data-rate]").forEach(function (b) { b.setAttribute("aria-pressed", String(+b.dataset.rate === rate)); });
  }
  boxes.forEach(function (box) {
    var au = box.querySelector("audio");
    box.querySelector(".ap-bar").hidden = false;
    apply(box);
    au.addEventListener("play", function () {
      boxes.forEach(function (other) { if (other !== box) other.querySelector("audio").pause(); });
    });
    box.addEventListener("click", function (e) {
      var b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.rate) {
        rate = +b.dataset.rate;
        try { localStorage.setItem(KEY, rate); } catch (err) { /* private window */ }
        boxes.forEach(apply);
      } else if (b.dataset.skip) {
        var to = Math.max(0, au.currentTime + +b.dataset.skip);
        au.currentTime = isFinite(au.duration) ? Math.min(to, au.duration) : to;   // recordings may not know their length
      }
    });
  });
})();
