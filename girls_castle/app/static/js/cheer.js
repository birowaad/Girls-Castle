/* Reactions and the course circle without reloading the page (needs save.js). On a weak connection the press shows at
   once and is taken back with a short message when it did not arrive; a written message is never lost. */
(function () {
  "use strict";
  var FAILED = document.currentScript.dataset.failed;
  if (!window.fetch || !window.FormData) return;

  function show(form, kind) {
    form.querySelectorAll("[data-kind]").forEach(function (b) {
      var on = b.dataset.kind === kind;
      b.setAttribute("aria-pressed", on ? "true" : "false");
      b.value = on ? "off" : b.dataset.kind;
    });
  }
  function send(form, extra) {
    return window.gcSave(form.action || location.href, function () {
      var data = new FormData(form);
      data.delete("csrf_token");                 // the header carries it, and save.js can renew that one
      Object.keys(extra || {}).forEach(function (k) { data.set(k, extra[k]); });
      if (form.gcExtra) form.gcExtra(data);      // the light picture and the voice note (circle.js)
      return { body: data };
    });
  }

  document.addEventListener("submit", function (e) {
    var form = e.target, say;
    if (form.matches("[data-cheer]")) {
      var btn = e.submitter;
      if (!btn || !btn.value) return;            // very old browser: the normal form
      e.preventDefault();
      if (form.dataset.busy) return;
      say = form.querySelector(".cheer-say");
      var pressed = form.querySelector('[data-kind][aria-pressed="true"]'), before = pressed ? pressed.dataset.kind : null;
      var value = btn.value;
      form.dataset.busy = "1"; say.textContent = "";
      if (btn.dataset.kind) show(form, value === "off" ? null : value);
      send(form, { kind: value }).then(function (r) {
        if (!r.ok) throw r;
        show(form, r.data.kind);
        if (r.data.counts) form.querySelectorAll("[data-kind] b").forEach(function (b) {
          b.textContent = r.data.counts[b.parentNode.dataset.kind] || "";
        });
        var box = form.querySelector("details");
        if (box) { box.classList.toggle("has-note", !!r.data.note); if (value === "note") box.open = false; }
        say.textContent = r.data.message;
        setTimeout(function () { say.textContent = ""; }, 3000);
      }).catch(function (r) {
        show(form, before);
        say.textContent = (r && r.data && r.data.error) || FAILED;
      }).then(function () { delete form.dataset.busy; });
    } else if (form.matches("[data-circle]")) {
      e.preventDefault();
      if (form.dataset.busy) return;
      say = form.querySelector(".cheer-say");
      form.dataset.busy = "1"; say.textContent = form.dataset.sending;
      send(form).then(function (r) {
        if (!r.ok) throw r;
        forget(form);
        form.reset();
        var url = new URL(r.data.url, location.href);
        if (url.pathname + url.search === location.pathname + location.search) { location.hash = url.hash; location.reload(); }
        else location.href = url.href;
      }).catch(function (r) {
        delete form.dataset.busy;
        say.textContent = (r && r.data && r.data.error) || form.dataset.failed;
      });
    }
  });

  /* what she is writing stays on this device until it is sent */
  function key(form) { return "gc_circle:" + location.pathname + ":" + (form.elements.parent ? form.elements.parent.value : ""); }
  function forget(form) { try { localStorage.removeItem(key(form)); } catch (x) { /* private window */ } }
  document.querySelectorAll("[data-circle]").forEach(function (form) {
    var area = form.elements.body;
    try {
      var old = localStorage.getItem(key(form));
      if (old && !area.value) { area.value = old; var box = form.closest("details"); if (box) box.open = true; }
    } catch (x) { /* private window */ }
    area.addEventListener("input", function () {
      try { if (area.value.trim()) localStorage.setItem(key(form), area.value); else forget(form); } catch (x) { /* full */ }
    });
  });
})();
