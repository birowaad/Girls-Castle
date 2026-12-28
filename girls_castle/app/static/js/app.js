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

// Offline / back-online notice, so a weak connection doesn't look like a broken site.
(function () {
  var bar = document.querySelector("[data-net]");
  if (!bar) return;
  var t = null;
  function show(text, keep) { bar.textContent = text; bar.hidden = false; clearTimeout(t); if (!keep) t = setTimeout(function () { bar.hidden = true; }, 3500); }
  window.addEventListener("offline", function () { show(bar.dataset.off, true); });
  window.addEventListener("online", function () { show(bar.dataset.on, false); });
  if (navigator.onLine === false) show(bar.dataset.off, true);
})();

// Her call was cut because its page was closed or reloaded (room-keep.js notes it): offer the way back for 10 minutes.
(function () {
  var bar = document.querySelector("[data-room-back]");
  if (!bar || window.top !== window || document.getElementById("room")) return;
  var r = null;
  try { r = JSON.parse(localStorage.getItem("gc-room")); } catch (e) {}
  if (!r || !/^\/practice\/room\/\d+$/.test(r.url) || Date.now() - r.at > 600000) return;
  if (!r.left && Date.now() - r.at < 75000) return;    // the call is still on in another tab
  bar.querySelector("a").href = r.url; bar.querySelector("b").textContent = r.title; bar.hidden = false;
  bar.querySelector("button").addEventListener("click", function () { bar.hidden = true; try { localStorage.removeItem("gc-room"); } catch (e) {} });
})();

// Installable app + offline reading of saved pages.
if ("serviceWorker" in navigator) {
  window.addEventListener("load", function () { navigator.serviceWorker.register("/sw.js").catch(function () {}); });
  document.addEventListener("submit", function (e) {
    if (/\/auth\/logout/.test(e.target.action || "") && navigator.serviceWorker.controller) navigator.serviceWorker.controller.postMessage("logout");
  });
}

// A platform link (an event reminder, for example) opened while the installed app is already running arrives here
// (launch_handler in manifest.json) instead of loading over the open page, which would cut a call.
if ("launchQueue" in window && window.top === window) {
  (function () {
    var since = Date.now();
    launchQueue.setConsumer(function (p) {
      // the launch that opened this very page is handed over as well, at once: nothing to do for it
      if (!p.targetURL || Date.now() - since < 1000) return;
      var u = new URL(p.targetURL);
      if (u.origin !== location.origin || u.pathname === "/my-castle/") return;      // the app's icon: just come back to it
      if (window.castleKeep) castleKeep.open(u.href); else location.href = u.href;
    });
  })();
}

// Install as an app: the button where the browser offers it (Chrome, Edge, Android), otherwise the steps for her device.
(function () {
  var box = document.querySelector("[data-install]"), offer = null;
  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault(); offer = e;
    if (box) box.querySelector("[data-install-now]").hidden = false;
  });
  if (!box) return;
  var ua = navigator.userAgent, now = box.querySelector("[data-install-now]"), done = box.querySelector("[data-install-done]");
  var ios = /iphone|ipad|ipod/i.test(ua) || (/macintosh/i.test(ua) && navigator.maxTouchPoints > 1);
  var kind = ios ? "ios" : /android/i.test(ua) ? "android" : "computer";
  var mine = box.querySelector('[data-install-for="' + kind + '"]');
  if (mine) { mine.open = true; mine.parentNode.insertBefore(mine, mine.parentNode.firstChild); }
  var finished = function () { now.hidden = true; done.hidden = false; };
  if (matchMedia("(display-mode: standalone)").matches || navigator.standalone) finished();
  window.addEventListener("appinstalled", finished);
  now.querySelector("button").addEventListener("click", function () {
    if (!offer) return;
    var o = offer; offer = null; o.prompt();      // each offer can be used once; the browser sends another if she says no
    o.userChoice.then(function (c) { if (c.outcome === "accepted") finished(); });
  });
})();

// Signed-in layout: sidebar drawer on phones, close pop-up menus when clicking elsewhere.
(function () {
  var side = document.getElementById("app-side"), scrim = document.querySelector("[data-side-close]");
  if (side) {
    var open = function () { side.classList.add("open"); if (scrim) scrim.hidden = false; document.body.style.overflow = "hidden"; };
    var close = function () { side.classList.remove("open"); if (scrim) scrim.hidden = true; document.body.style.overflow = ""; };
    document.querySelectorAll("[data-side-open]").forEach(function (b) { b.addEventListener("click", open); });
    if (scrim) scrim.addEventListener("click", close);
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") close(); });
  }
  document.addEventListener("click", function (e) {
    document.querySelectorAll("details.app-pop[open]").forEach(function (d) { if (!d.contains(e.target)) d.removeAttribute("open"); });
  });
  // Search: changing the scope re-runs the search
  var scope = document.getElementById("app-scope");
  if (scope) scope.addEventListener("change", function () { if (document.getElementById("app-q").value.trim()) scope.form.requestSubmit ? scope.form.requestSubmit() : scope.form.submit(); });
})();

// Home: topic slides (swipe or dots, gentle auto-advance) and next-event countdown.
(function () {
  var box = document.querySelector("[data-slides]");
  if (box) {
    var track = box.querySelector("[data-track]"), dots = box.querySelectorAll("[data-dot]"), i = 0, timer = null;
    var go = function (n) { if (!track.clientWidth) return; i = (n + dots.length) % dots.length; track.scrollTo({ left: track.clientWidth * i * (document.dir === "rtl" ? -1 : 1), behavior: "smooth" }); mark(); };
    var mark = function () { dots.forEach(function (d, k) { d.setAttribute("aria-current", k === i ? "true" : "false"); }); };
    dots.forEach(function (d) { d.addEventListener("click", function () { go(+d.dataset.dot); restart(); }); });
    track.addEventListener("scroll", function () { var n = Math.round(Math.abs(track.scrollLeft) / track.clientWidth); if (n !== i) { i = n; mark(); } }, { passive: true });
    var restart = function () { clearInterval(timer); if (dots.length > 1 && !matchMedia("(prefers-reduced-motion: reduce)").matches) timer = setInterval(function () { go(i + 1); }, 7000); };
    track.addEventListener("pointerdown", function () { clearInterval(timer); });
    mark(); restart();
  }
  var c = document.querySelector("[data-countdown]");
  if (c) {
    var L = JSON.parse(c.dataset.l), start = Date.parse(c.dataset.countdown), end = start + (+c.dataset.dur) * 60000;
    var join = document.querySelector("[data-join]");
    var tick = function () {
      var now = Date.now(), ms = start - now;
      if (now >= end) { c.textContent = ""; c.hidden = true; return; }
      if (ms <= 0) { c.textContent = L.live; c.classList.add("is-live"); }
      else {
        var m = Math.floor(ms / 60000), d = Math.floor(m / 1440), h = Math.floor((m % 1440) / 60), mm = m % 60;
        c.textContent = L["in"] + " " + (d ? d + " " + L.d + " " : "") + (h ? h + " " + L.h + " " : "") + (d ? "" : mm + " " + L.m);
      }
      if (join) join.hidden = ms > 15 * 60000;  // the room opens 15 minutes before the start
    };
    tick(); setInterval(tick, 30000);
  }
})();

// Admin drop-down menus: one open at a time, Escape closes and returns focus, a click elsewhere closes.
(function () {
  var menus = document.querySelectorAll("details.admin-menu");
  if (!menus.length) return;
  menus.forEach(function (d) {
    d.addEventListener("toggle", function () {
      if (d.open) menus.forEach(function (o) { if (o !== d) o.removeAttribute("open"); });
    });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    menus.forEach(function (d) { if (d.open) { d.removeAttribute("open"); d.querySelector("summary").focus(); } });
  });
  document.addEventListener("click", function (e) {
    menus.forEach(function (d) { if (d.open && !d.contains(e.target)) d.removeAttribute("open"); });
  });
})();

// Events: member's time zone, "Are you sure?" and calendar dialogs, share, confirm-before-cancel.
(function () {
  // The server shows event times in the zone from the `tzo` cookie (minutes east of UTC).
  var tzo = -new Date().getTimezoneOffset();
  if (document.cookie.indexOf("tzo=" + tzo) === -1) {
    document.cookie = "tzo=" + tzo + ";path=/;max-age=31536000;samesite=lax";
  }
  var page = document.querySelector("[data-tzo]");
  document.querySelectorAll("[data-tzo-field]").forEach(function (f) { f.value = tzo; });
  if (page && +page.dataset.tzo !== tzo && !sessionStorage.getItem("tzo-reloaded")) {
    sessionStorage.setItem("tzo-reloaded", "1");
    location.reload();
    return;
  }
  var supportsDialog = typeof HTMLDialogElement === "function";
  var open = function (id) {
    var d = document.getElementById(id);
    if (d && supportsDialog) { d.showModal(); return true; }
    return false;
  };
  document.querySelectorAll("[data-confirm]").forEach(function (btn) {
    btn.addEventListener("click", function (e) {
      if (open(btn.dataset.confirm)) e.preventDefault();
    });
  });
  document.querySelectorAll("[data-open]").forEach(function (btn) {
    if (!supportsDialog) return;
    btn.hidden = false;
    btn.addEventListener("click", function () { open(btn.dataset.open); });
  });
  document.querySelectorAll("dialog[data-autoopen]").forEach(function (d) {
    if (supportsDialog) d.showModal();
    if (history.replaceState) history.replaceState(null, "", location.pathname);
  });
  document.querySelectorAll("dialog.ev-dialog").forEach(function (d) {
    d.addEventListener("click", function (e) { if (e.target === d) d.close(); });  // click on the backdrop closes
  });
  // a file over the limit is refused here, before the server turns the whole form away
  document.querySelectorAll("input[data-file-max]").forEach(function (i) {
    i.addEventListener("change", function () {
      var f = i.files[0];
      i.setCustomValidity(f && f.size > i.dataset.fileMax * 1048576 ? i.dataset.big : "");
      i.reportValidity();
    });
  });
  document.querySelectorAll("form[data-confirm-cancel]").forEach(function (f) {
    f.addEventListener("submit", function (e) { if (!window.confirm(f.dataset.confirmCancel)) e.preventDefault(); });
  });
  document.querySelectorAll("a[data-share]").forEach(function (a) {   // links only: the invite box (share.js) has its own buttons
    a.addEventListener("click", function (e) {
      e.preventDefault();
      var url = a.href;
      if (navigator.share) { navigator.share({ title: a.dataset.title, text: a.dataset.text || "", url: url }).catch(function () {}); return; }
      if (navigator.clipboard) {
        navigator.clipboard.writeText(url).then(function () {
          var old = a.textContent; a.textContent = a.dataset.copied;
          setTimeout(function () { a.textContent = old; }, 2200);
        }, function () { window.prompt("", url); });
      } else { window.prompt("", url); }
    });
  });
})();
