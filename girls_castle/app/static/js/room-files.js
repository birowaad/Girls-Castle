// Files attached to an event or a session room: choosing a file sends it at once with its progress, and the list is
// refreshed in place, so a running call is never interrupted. Without this script the form still works.
(function () {
  var box = document.querySelector("[data-files]"), list = box && box.querySelector("[data-f-list]");
  if (!list) return;
  var status = box.querySelector("[data-f-status]"), add = box.querySelector("[data-f-add]"), D = box.dataset, busy = false;
  function say(text, bad) { status.textContent = text; status.hidden = !text; status.classList.toggle("v-error", !!bad); }
  function show(d) { list.innerHTML = d.html; D.v = d.v; if (d.n) box.hidden = false; }
  function send(form, done, progress) {
    var x = new XMLHttpRequest();
    x.open("POST", form.action);
    x.setRequestHeader("X-Requested-With", "fetch");
    if (progress) x.upload.onprogress = function (e) { if (e.lengthComputable) progress(Math.round(e.loaded / e.total * 100)); };
    x.onload = function () {
      var d = null;
      try { d = JSON.parse(x.responseText); } catch (e) {}
      if (x.status === 200 && d && d.html !== undefined) { show(d); done(true); }
      else { say(d && d.error || (x.status === 413 ? D.big : D.fail), true); done(false); }
    };
    x.onerror = function () { say(D.fail, true); done(false); };
    x.send(new FormData(form));
  }
  if (add) {
    var input = add.querySelector("input[type=file]"), pick = add.querySelector(".rf-pick");
    add.querySelector("[data-f-send]").hidden = true;
    var upload = function () {
      var f = input.files[0];
      if (!f || busy) return;
      if (f.size > D.max * 1048576) { say(D.big, true); input.value = ""; return; }
      busy = true; pick.classList.add("is-busy"); say(D.busy.replace("{p}", 0));
      send(add, function (ok) {
        busy = false; pick.classList.remove("is-busy"); input.disabled = false; input.value = "";
        if (ok) say(D.added);
      }, function (p) { status.textContent = D.busy.replace("{p}", p); });
      input.disabled = true;          // after FormData has read it
    };
    input.addEventListener("change", upload);
    add.addEventListener("submit", function (e) { e.preventDefault(); upload(); });
  }
  list.addEventListener("submit", function (e) {
    if (!e.target.matches("[data-f-del]")) return;
    e.preventDefault();
    if (busy || !window.confirm(D.sure)) return;
    busy = true;
    send(e.target, function (ok) { busy = false; if (ok) say(D.deleted); });
  });
  // the room's chat poll (room.js) says the list changed
  document.addEventListener("castle:files", function (e) {
    if (busy || e.detail.v === D.v) return;
    busy = true;
    fetch(D.files, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        var more = +d.v.split("-")[1] > +D.v.split("-")[1];
        show(d);
        if (more) say(D["new"]);
      }).catch(function () {}).then(function () { busy = false; });
  });
})();
