// Emoji picker for chat boxes on computers (phones already have emoji on their keyboard: hidden there by CSS).
// Any <input> or <textarea> with data-emoji="button label" gets a button after it. No library, no download: the
// emoji are the device's own characters.
(function () {
  var fields = document.querySelectorAll("[data-emoji]");
  if (!fields.length) return;
  var ar = document.documentElement.lang === "ar", KEY = "gc-emoji", MAX_RECENT = 16;
  var SETS = [
    ["😊", ar ? "وجوه" : "Faces", "😀 😃 😄 😁 😆 😅 😂 🤣 😊 😇 🙂 🙃 😉 😌 😍 🥰 😋 😛 😜 🤓 😎 🤩 🥳 😏 😔 😟 🙁 😣 😫 🥺 😢 😭 😤 😡 😳 😱 😨 😰 🤗 🤔 🤭 🤫 😐 😬 🙄 😮 🥱 😴 🤒 🤕 🧕"],
    ["👍", ar ? "إشارات" : "Gestures", "👍 👎 👏 🙌 🤝 🙏 👌 ✌️ 🤞 🤟 👋 ✋ 🖐️ ☝️ 👆 👇 👉 👈 💪 ✍️ 🫶 🤲 👀 👂 🗣️"],
    ["❤️", ar ? "قلوب وزهور" : "Hearts and flowers", "❤️ 🧡 💛 💚 💙 💜 🤍 🤎 🖤 💖 💕 💞 💐 🌷 🌹 🌸 🌺 🌻 🌼 🌿 🍀 🦋 ✨ ⭐ 🌟 🌙 ☀️ 🌈"],
    ["📚", ar ? "تعلّم وإنجاز" : "Learning", "📚 📖 📝 ✏️ 📌 📎 🎯 🏆 🥇 🏅 🎖️ 👑 🏰 🎓 💡 🔥 🚀 ⏰ ⏳ 📅 🎧 🎤 🎙️ 💻 📱 💬 💯 ✅ ❌ ❓ ❗"],
    ["☕", ar ? "الحياة اليومية" : "Everyday life", "☕ 🫖 🍵 🥤 🍰 🎂 🧁 🍪 🍫 🍎 🍓 🍉 🌴 🏠 🏫 🏥 🛒 ✈️ 🚗 🎁 🎈 🎉 🎊 👗 👜 🧳 🐱 🐦 🌍 🌧️ ❄️"]
  ];
  var panel = null, field = null, opener = null;
  function recent() { try { return JSON.parse(localStorage.getItem(KEY) || "[]").filter(function (x) { return typeof x === "string"; }); } catch (e) { return []; } }
  function button(text, name) { var b = document.createElement("button"); b.type = "button"; b.textContent = text; if (name) { b.title = name; b.setAttribute("aria-label", name); } return b; }

  function build() {
    panel = document.createElement("div");
    panel.className = "emo-panel"; panel.hidden = true; panel.setAttribute("role", "dialog");
    var tabs = document.createElement("div"), grid = document.createElement("div");
    tabs.className = "emo-tabs"; grid.className = "emo-grid";
    panel.appendChild(tabs); panel.appendChild(grid); document.body.appendChild(panel);
    var show = function (list, tab) {
      grid.textContent = "";
      list.forEach(function (e) { grid.appendChild(button(e)); });
      grid.scrollTop = 0;
      tabs.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-pressed", b === tab ? "true" : "false"); });
    };
    var last = button("🕘", ar ? "المستخدمة مؤخرًا" : "Recent");
    last.addEventListener("click", function () { show(recent(), last); });
    tabs.appendChild(last);
    SETS.forEach(function (s) {
      var b = button(s[0], s[1]); b.addEventListener("click", function () { show(s[2].split(" "), b); }); tabs.appendChild(b);
    });
    panel.start = function () { last.hidden = !recent().length; tabs.children[1].click(); };
    grid.addEventListener("click", function (e) { var b = e.target.closest("button"); if (b) insert(b.textContent); });
    // arrow keys walk through the grid, in reading order
    grid.addEventListener("keydown", function (e) {
      var i = Array.prototype.indexOf.call(grid.children, document.activeElement); if (i < 0) return;
      var cols = getComputedStyle(grid).gridTemplateColumns.split(" ").length, fwd = getComputedStyle(grid).direction === "rtl" ? -1 : 1;
      var step = { ArrowRight: fwd, ArrowLeft: -fwd, ArrowDown: cols, ArrowUp: -cols }[e.key];
      if (!step) return;
      e.preventDefault(); var next = grid.children[i + step]; if (next) next.focus();
    });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !panel.hidden) { e.stopPropagation(); close(); field.focus(); } }, true);
    document.addEventListener("click", function (e) { if (!panel.hidden && !panel.contains(e.target) && !opener.contains(e.target)) close(); });
    window.addEventListener("resize", close);
    window.addEventListener("scroll", function () { if (!panel.hidden) place(); }, { passive: true });
  }
  function insert(e) {
    var max = field.maxLength;
    var a = field.selectionStart, b = field.selectionEnd;
    if (max > 0 && field.value.length - (b - a) + e.length > max) return;
    field.setRangeText(e, a, b, "end");
    field.dispatchEvent(new Event("input", { bubbles: true }));
    try { localStorage.setItem(KEY, JSON.stringify([e].concat(recent().filter(function (x) { return x !== e; })).slice(0, MAX_RECENT))); } catch (err) {}
  }
  function place() {
    var r = opener.getBoundingClientRect(), w = panel.offsetWidth, h = panel.offsetHeight;
    panel.style.left = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), document.documentElement.clientWidth - w - 8) + "px";
    panel.style.top = (r.top - h - 8 > 8 ? r.top - h - 8 : Math.min(r.bottom + 8, innerHeight - h - 8)) + "px";
  }
  function close() { if (!panel || panel.hidden) return; panel.hidden = true; opener.setAttribute("aria-expanded", "false"); }
  function open(f, b) {
    if (!panel) build();
    if (!panel.hidden) { var same = b === opener; close(); if (same) return; }
    field = f; opener = b; panel.setAttribute("aria-label", f.dataset.emoji);
    panel.hidden = false; panel.start(); place(); b.setAttribute("aria-expanded", "true");
    var first = panel.querySelector(".emo-grid button"); if (first) first.focus();
  }
  fields.forEach(function (f) {
    var b = button("😊", f.dataset.emoji); b.className = "emo-btn"; b.setAttribute("aria-haspopup", "dialog"); b.setAttribute("aria-expanded", "false");
    b.addEventListener("click", function () { open(f, b); });
    f.insertAdjacentElement("afterend", b);
  });
})();
