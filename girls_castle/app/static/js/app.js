// Mobile menu toggle (progressive enhancement; the site works without JS).
document.addEventListener("DOMContentLoaded", function () {
  var btn = document.querySelector("[data-menu]");
  var panel = document.getElementById("nav-collapse");
  if (btn && panel) {
    btn.addEventListener("click", function () {
      var open = panel.classList.toggle("open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }
});
