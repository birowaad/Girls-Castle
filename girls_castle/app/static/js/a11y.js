// Accessibility helpers used on every page.
// - castleAnnounce(text, urgent): screen readers read it out (polite or assertive live region).
// - [data-read-aloud="#selector"] buttons read a lesson, story or post with the female voice (CastleVoice).
// - In accessibility mode new flash messages are read out once and decorative motion is stopped.
(function () {
  var live = document.getElementById("gc-live"), alert_ = document.getElementById("gc-alert");
  window.castleA11y = document.documentElement.classList.contains("a11y");
  window.castleAnnounce = function (text, urgent) {
    var box = urgent ? alert_ : live;
    if (!box || !text) return;
    box.textContent = "";
    setTimeout(function () { box.textContent = text; }, 60);   // a change is what makes screen readers speak
  };

  function label(btn, speaking) {
    var span = btn.querySelector("[data-ra-label]") || btn;
    span.textContent = speaking ? btn.dataset.stop : btn.dataset.label;
    btn.setAttribute("aria-pressed", speaking ? "true" : "false");
  }
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-read-aloud]");
    if (!btn || !window.CastleVoice) return;
    if (btn.getAttribute("aria-pressed") === "true") { CastleVoice.stop(); label(btn, false); return; }
    var target = document.querySelector(btn.dataset.readAloud);
    if (!target) return;
    document.querySelectorAll("[data-read-aloud][aria-pressed='true']").forEach(function (b) { label(b, false); });
    var text = (target.innerText || target.textContent || "").trim();
    CastleVoice.speak(text, { lang: target.getAttribute("lang") || undefined, onend: function () { label(btn, false); } });
    label(btn, true);
  });
  document.addEventListener("DOMContentLoaded", function () {
    if (!window.speechSynthesis) document.querySelectorAll("[data-read-aloud]").forEach(function (b) { b.hidden = true; });
  });
})();
