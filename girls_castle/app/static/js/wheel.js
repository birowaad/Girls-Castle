// The question wheel in a room. The server picks the question and whose turn it is, and room.js passes it to every
// page ("castle:wheel").
(function () {
  var box = document.querySelector("[data-wheel]");
  if (!box) return;
  var L = JSON.parse(box.dataset.labels);
  function part(q) { return L.kinds.findIndex(function (k) { return k.key === q.kind; }); }
  function $(s) { return box.querySelector(s); }
  var disc = $("[data-disc]"), btn = $("[data-spin]"), swap = $("[data-swap]"), arBtn = $("[data-ar-btn]"), ar = $("[data-ar]"), err = $("[data-error]");
  var angle = 0, shown = 0, first = true, landing = null, busy = false, hers = false;
  var calm = matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.classList.contains("a11y");
  function level() { return box.querySelector(".qw-levels input:checked").value; }
  function lock(on) { btn.disabled = on; swap.disabled = on; }

  function show(q) {
    clearInterval(clock); $("[data-timer-label]").textContent = L.timer;
    $("[data-ready]").hidden = true; $("[data-shown]").hidden = false; err.hidden = true;
    $("[data-kind]").textContent = L.kinds[part(q)].name; $("[data-lv]").textContent = L[q.level];
    $("[data-q]").textContent = q.en; ar.textContent = q.ar; ar.hidden = true;
    arBtn.hidden = !q.ar; arBtn.setAttribute("aria-expanded", "false");
    $("[data-starters]").textContent = ""; L.kinds[part(q)].starters.forEach(function (s) { var i = document.createElement("span"); i.textContent = s; $("[data-starters]").appendChild(i); });
    var who = $("[data-who]"), mine = String(q.uid) === box.dataset.me;
    who.hidden = !q.who; who.textContent = mine ? L.your_turn : L.turn.replace("{name}", q.who || "");
    swap.hidden = !mine && box.dataset.manage !== "true";
    $("[data-spin-label]").textContent = L.next;
    if (hers) {       // she pressed: on a phone the question is under the wheel, so bring it into view
      hers = false;
      var card = $("[data-card]"), r = card.getBoundingClientRect();
      if (r.bottom > innerHeight - 80 || r.top < 80) card.scrollIntoView({ block: "center", behavior: calm ? "auto" : "smooth" });
    }
  }
  // Turn to the question's part, then show it. Without motion it shows at once.
  function turn(q) {
    clearTimeout(landing);
    var to = -45 * part(q) + (calm ? 0 : Math.random() * 26 - 13);
    var next = angle + (calm ? 0 : 1800) + ((to - angle) % 360 + 360) % 360, ms = calm ? 0 : 3600;
    if (disc.animate && !calm) disc.animate([{ transform: "rotate(" + angle + "deg)" }, { transform: "rotate(" + next + "deg)" }],
      { duration: ms, easing: "cubic-bezier(.12,.7,.12,1)" });
    disc.style.transform = "rotate(" + next + "deg)"; angle = next;
    if (calm) { show(q); lock(false); return; }
    box.classList.add("is-turning"); lock(true);
    landing = setTimeout(function () { box.classList.remove("is-turning"); show(q); lock(false); }, ms);
  }

  function arrive(q) {
    if (!q || q.id <= shown) return;
    var fresh = !first; shown = q.id; first = false;
    if (fresh) { box.open = true; turn(q); } else show(q);      // coming into the room: the question of the moment, no turning
  }
  document.addEventListener("castle:wheel", function (e) { if (!busy) arrive(e.detail); });
  setTimeout(function () { first = false; }, 6000);
  function ask(again) {
    hers = true;
    var lv = level(); busy = true; lock(true); err.hidden = true; first = false;
    fetch(box.dataset.url, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": document.querySelector('meta[name="csrf-token"]').content },
      body: JSON.stringify({ level: lv === "steps" ? null : lv, swap: again }) })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) { busy = false; lock(false); if (!d.wheel || d.wheel.id <= shown) hers = false; arrive(d.wheel); }, function () { busy = hers = false; lock(false); err.hidden = false; });
  }
  btn.addEventListener("click", function () { ask(false); });
  swap.addEventListener("click", function () { ask(true); });
  arBtn.addEventListener("click", function () { ar.hidden = !ar.hidden; arBtn.setAttribute("aria-expanded", String(!ar.hidden)); });

  // one minute to speak, only on her own screen
  var clock = null;
  $("[data-timer-btn]").addEventListener("click", function () {
    var label = $("[data-timer-label]"), end = Date.now() + 60000;
    clearInterval(clock);
    function tick() {
      var s = Math.max(0, Math.ceil((end - Date.now()) / 1000));
      label.textContent = s ? Math.floor(s / 60) + ":" + ("0" + s % 60).slice(-2) : L.time_up;
      if (!s) clearInterval(clock);
    }
    tick(); clock = setInterval(tick, 250);
  });
})();
