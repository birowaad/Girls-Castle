// Practice room: text chat by polling (works on any host), audio-only voice room on demand.
(function () {
  var root = document.getElementById("room");
  if (!root) return;
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var log = root.querySelector("[data-log]"), last = 0, manage = root.dataset.canManage === "true";
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; }
  function add(m) {
    var row = el("div", "post");
    row.style.padding = "10px 12px"; row.style.alignSelf = m.mine ? "flex-end" : "flex-start"; row.style.maxWidth = "85%";
    if (m.mine) row.style.background = "#fbd9d1";
    var meta = el("div", "post-meta", m.user + " · " + m.time);
    var body = el("div", null, m.body); body.setAttribute("dir", "auto"); body.style.whiteSpace = "pre-line";
    row.appendChild(meta); row.appendChild(body);
    if (manage) {
      var h = el("button", "btn btn-ghost", root.dataset.hideLabel); h.type = "button"; h.style.minHeight = "28px";
      h.addEventListener("click", function () {
        fetch(root.dataset.hide.replace("/0/", "/" + m.id + "/"), { method: "POST", headers: { "X-CSRFToken": csrf } }).then(function () { row.remove(); });
      });
      row.appendChild(h);
    }
    log.appendChild(row);
  }
  function poll() {
    fetch(root.dataset.messages + "?after=" + last, { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        var atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
        d.messages.forEach(function (m) { add(m); last = Math.max(last, m.id); });
        if (d.messages.length && atBottom) log.scrollTop = log.scrollHeight;
      }).catch(function () {});
  }
  poll(); setInterval(poll, 3000);
  var form = root.querySelector("[data-send]");
  if (form) form.addEventListener("submit", function (e) {
    e.preventDefault();
    var input = form.querySelector("input"), body = input.value.trim();
    if (!body) return;
    input.value = "";
    fetch(root.dataset.messages, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify({ body: body }) })
      .then(function () { poll(); setTimeout(function () { log.scrollTop = log.scrollHeight; }, 300); });
  });
  var vb = root.querySelector("[data-voice]"), frame = root.querySelector("[data-voice-frame]");
  if (vb) vb.addEventListener("click", function () {
    if (!frame.hidden) { frame.innerHTML = ""; frame.hidden = true; return; }
    var f = document.createElement("iframe");
    f.src = vb.dataset.src; f.allow = "microphone; autoplay; display-capture";  // no camera permission requested
    f.title = vb.textContent; f.style.width = "100%"; f.style.height = "420px"; f.style.border = "0"; f.style.borderRadius = "16px";
    frame.appendChild(f); frame.hidden = false;
  });
})();
