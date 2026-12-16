// The castle companion: pop-up chat on every page (and the full /companion/ page).
// Screen-reader friendly: the conversation is a live log, focus moves into the panel when it opens and back to
// the launcher when it closes (Escape closes it). Answers can be read aloud with the female voice.
(function () {
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var pop = document.getElementById("companion"), launch = document.querySelector("[data-companion-toggle]");
  var KEY = "gc-companion";

  function openPop() {
    if (!pop) return false;
    pop.hidden = false; launch && launch.setAttribute("aria-expanded", "true");
    var input = pop.querySelector("[data-cmp-input]"); if (input) input.focus();
    return true;
  }
  function closePop() {
    if (!pop || pop.hidden) return;
    pop.hidden = true; launch && launch.setAttribute("aria-expanded", "false"); launch && launch.focus();
  }
  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-companion-toggle], [data-companion-open]");
    if (t && pop) { e.preventDefault(); if (pop.hidden || t.hasAttribute("data-companion-open")) openPop(); else closePop(); return; }
    if (e.target.closest("[data-companion-close]")) closePop();
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && pop && !pop.hidden) closePop(); });

  document.querySelectorAll("[data-companion]").forEach(function (panel) {
    var L = JSON.parse(panel.dataset.l), log = panel.querySelector("[data-cmp-log]"),
        form = panel.querySelector("[data-cmp-form]"), input = panel.querySelector("[data-cmp-input]");
    var history = [];
    try { history = JSON.parse(sessionStorage.getItem(KEY) || "[]"); } catch (e) {}
    history.slice(-10).forEach(function (h) { add(h.role, h.text, h.links, true); });

    function add(role, text, links, restoring) {
      var box = document.createElement("div");
      box.className = "cmp-msg " + (role === "me" ? "cmp-me" : "cmp-them");
      box.setAttribute("dir", "auto");
      var who = document.createElement("strong"); who.className = "sr-only"; who.textContent = (role === "me" ? L.you : L.name) + ": ";
      var body = document.createElement("span"); body.style.whiteSpace = "pre-line"; body.textContent = text;
      box.appendChild(who); box.appendChild(body);
      if (links && links.length) {
        var wrap = document.createElement("span"); wrap.className = "cmp-links";
        links.forEach(function (l) { if (!/^\/[a-z0-9\-\/]*$/i.test(l.url)) return; var a = document.createElement("a"); a.href = l.url; a.textContent = l.label; wrap.appendChild(a); });
        box.appendChild(wrap);
      }
      if (role !== "me" && window.CastleVoice && window.speechSynthesis) {
        var b = document.createElement("button"); b.type = "button"; b.className = "btn-ghost cmp-listen";
        b.textContent = L.listen; b.addEventListener("click", function () { CastleVoice.speak(text); });
        box.appendChild(b);
      }
      log.appendChild(box); log.scrollTop = log.scrollHeight;
      if (role !== "me" && !restoring && window.castleA11y && window.CastleVoice) CastleVoice.speak(text);
      return box;
    }
    function save() { try { sessionStorage.setItem(KEY, JSON.stringify(history.slice(-10))); } catch (e) {} }

    function ask(text) {
      text = (text || "").trim(); if (!text) return;
      add("me", text);
      var sent = history.slice(-8).map(function (h) { return { role: h.role === "me" ? "member" : "companion", text: h.text }; });
      history.push({ role: "me", text: text }); save();
      var wait = add("them", L.thinking, null, true); wait.classList.add("cmp-wait"); wait.setAttribute("aria-hidden", "true");
      input.value = ""; input.disabled = true;
      fetch(panel.dataset.ask, { method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify({ text: text, history: sent, page: location.pathname }) })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) { wait.remove(); add("them", d.reply, d.links); history.push({ role: "them", text: d.reply, links: d.links }); save(); })
        .catch(function () { wait.remove(); add("them", L.error); })
        .then(function () { input.disabled = false; input.focus(); });
    }
    form.addEventListener("submit", function (e) { e.preventDefault(); ask(input.value); });
    input.addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(input.value); } });
    panel.querySelectorAll("[data-cmp-q]").forEach(function (b) { b.addEventListener("click", function () { ask(b.dataset.cmpQ); }); });
  });
})();
