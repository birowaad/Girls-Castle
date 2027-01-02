/* The end-of-course survey, one section at a time. Without this script the same form shows all sections in one page.
   - a choice marked data-alone cannot stay together with the others (and the other way round)
   - a question with data-when shows only for the answers that open it; hiding it keeps what she wrote
   - her answers are saved on the server when she moves between sections and a few seconds after each change */
(function () {
  "use strict";
  var form = document.querySelector("[data-cfb]");
  if (!form) return;
  var steps = [].slice.call(form.querySelectorAll("[data-step]")), now = 0, timer = null, sending = false, dirty = false;
  var bar = form.querySelector("[data-bar]"), where = form.querySelector("[data-where]"), saved = form.querySelector("[data-saved]");
  var prev = form.querySelector("[data-prev]"), next = form.querySelector("[data-next]"), send = form.querySelector("[data-send]");

  function picked(name) {
    return [].map.call(form.querySelectorAll('input[name="' + name + '"]:checked'), function (i) { return i.value; });
  }
  function conditions() {
    form.querySelectorAll("[data-when]").forEach(function (q) {
      var want = q.dataset.values.split(" "), on = picked(q.dataset.when).some(function (v) { return want.indexOf(v) >= 0; });
      q.hidden = !on;
    });
  }
  function alone(box) {
    if (!box.checked) return;
    form.querySelectorAll('input[name="' + box.name + '"]').forEach(function (o) {
      if (o !== box && ("alone" in box.dataset || "alone" in o.dataset)) o.checked = false;
    });
  }
  function missing(q) {
    if (q.hidden || !("required" in q.dataset)) return false;
    var groups = {}, text = q.querySelector("textarea");
    if (text) return !text.value.trim();
    q.querySelectorAll("input").forEach(function (i) { groups[i.name] = groups[i.name] || i.checked; });
    return Object.keys(groups).some(function (k) { return !groups[k]; });
  }
  function mark(q, bad) {
    q.classList.toggle("is-wrong", bad);
    var e = q.querySelector("[data-err]");
    e.hidden = !bad;
    if (bad && !e.textContent.trim()) e.textContent = e.dataset.err;
  }
  function good(step) {
    var wrong = [].filter.call(step.querySelectorAll("[data-q]"), function (q) { var bad = missing(q); mark(q, bad); return bad; });
    if (wrong.length) {
      wrong[0].scrollIntoView({ block: "start" });
      var field = wrong[0].querySelector("input, textarea");
      if (field) field.focus({ preventScroll: true });
    }
    return !wrong.length;
  }
  function show(i, move) {
    now = i;
    steps.forEach(function (s, n) { s.hidden = n !== i; });
    prev.hidden = i === 0; next.hidden = i === steps.length - 1; send.hidden = i !== steps.length - 1;
    bar.parentNode.setAttribute("aria-valuenow", i + 1);
    bar.style.width = (100 * (i + 1) / steps.length) + "%";
    where.textContent = where.dataset.text.replace("{n}", i + 1).replace("{total}", steps.length);
    if (move) { form.scrollIntoView({ block: "start" }); steps[i].querySelector("h2").focus({ preventScroll: true }); }
  }
  function save() {
    clearTimeout(timer);
    if (!dirty || sending || !window.gcSave) return;
    dirty = false;
    window.gcSave(form.dataset.draft, function (token) {
      var d = new FormData(form); d.set("csrf_token", token); return { body: d };
    }).then(function (r) {
      if (!r.ok) dirty = true;
      saved.textContent = r.ok ? saved.dataset.ok : (r.data && r.data.error) || saved.dataset.fail;
    }, function () { dirty = true; saved.textContent = saved.dataset.fail; });
  }
  form.addEventListener("input", function (e) {
    if (e.target.type === "checkbox") alone(e.target);
    conditions();
    var q = e.target.closest("[data-q]");
    if (q && q.classList.contains("is-wrong") && !missing(q)) mark(q, false);
    dirty = true; clearTimeout(timer); timer = setTimeout(save, 4000);
  });
  next.addEventListener("click", function () { if (good(steps[now])) { save(); show(now + 1, true); } });
  prev.addEventListener("click", function () { save(); show(now - 1, true); });
  form.addEventListener("submit", function (e) {
    for (var i = 0; i < steps.length; i++) {
      if (!good(steps[i])) { e.preventDefault(); show(i, false); good(steps[i]); return; }
    }
    if (sending) { e.preventDefault(); return; }
    sending = true; clearTimeout(timer); send.setAttribute("aria-busy", "true");
  });
  window.addEventListener("pageshow", function (e) { if (e.persisted) { sending = false; send.removeAttribute("aria-busy"); } });
  document.addEventListener("visibilitychange", function () { if (document.hidden) save(); });
  form.classList.add("is-steps");
  conditions();
  var start = steps.findIndex(function (s) { return s.dataset.step === form.dataset.start; });
  show(start < 0 ? 0 : start, false);
})();
