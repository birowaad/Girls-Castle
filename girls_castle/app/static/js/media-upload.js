// Uploads course media in small pieces so big videos survive slow or broken connections.
// A broken upload resumes where it stopped (also after closing the page), then the server converts the file.
(function () {
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content;

  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  function api(url, opts) {
    opts = opts || {};
    opts.credentials = "same-origin";
    opts.headers = Object.assign({ "X-CSRFToken": csrf }, opts.headers || {});
    return fetch(url, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) { d._status = r.status; return d; });
    });
  }

  function memoryKey(cfg, file, fileId) {
    return ["castle-up", cfg.book ? "b" + cfg.book : cfg.lesson, fileId || "", file.name, file.size, file.lastModified].join(":");
  }

  // cfg: {init, up, status, lesson} ; returns a promise of the server's file record when processing ends
  function upload(cfg, file, fileId, report) {
    var memKey = memoryKey(cfg, file, fileId);
    var uid = null, chunk = 8 * 1024 * 1024, offset = 0;
    var stored = null;
    try { stored = localStorage.getItem(memKey); } catch (e) {}

    function start() {
      if (stored) {
        return api(cfg.up.replace("UID", stored)).then(function (d) {
          if (d._status === 200) { uid = stored; offset = d.received; return; }
          stored = null; return start();
        });
      }
      return api(cfg.init, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lesson_id: cfg.lesson, book_id: cfg.book || null, file_id: fileId || null, filename: file.name, size: file.size }) })
        .then(function (d) {
          if (d._status !== 200) throw new Error(d.error || "Upload refused");
          uid = d.upload_id; chunk = d.chunk || chunk; offset = 0;
          try { localStorage.setItem(memKey, uid); } catch (e) {}
        });
    }

    function sendChunks(tries) {
      if (offset >= file.size) return Promise.resolve();
      var piece = file.slice(offset, Math.min(offset + chunk, file.size));
      return fetch(cfg.up.replace("UID", uid) + "?offset=" + offset, {
        method: "POST", credentials: "same-origin", body: piece,
        headers: { "X-CSRFToken": csrf, "Content-Type": "application/octet-stream" }
      }).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (r.status === 200 || r.status === 409) { offset = d.received; report("up", offset / file.size); return sendChunks(0); }
          var err = new Error(d.error || ("HTTP " + r.status));
          err.fatal = r.status >= 400 && r.status < 500;   // refused by the server: retrying will not help
          throw err;
        });
      }).catch(function (err) {
        if (err.fatal || tries >= 8) throw err;
        report("retry", offset / file.size);
        return sleep(Math.min(30000, 1500 * Math.pow(2, tries))).then(function () {
          return api(cfg.up.replace("UID", uid)).then(function (d) { if (d._status === 200) offset = d.received; return sendChunks(tries + 1); },
                                                       function () { return sendChunks(tries + 1); });
        });
      });
    }

    function finish() {
      return api(cfg.up.replace("UID", uid) + "/complete", { method: "POST" }).then(function (d) {
        if (d._status !== 200) throw new Error(d.error || "Upload failed");
        try { localStorage.removeItem(memKey); } catch (e) {}
        return poll(d.file);
      });
    }

    function poll(f) {
      if (f.status === "ready" || f.status === "failed") return f;
      report("processing", 1);
      return sleep(3000).then(function () {
        return api(cfg.status.replace(/0$/, f.id)).then(function (d) { return poll(d.file || f); });
      });
    }

    return start().then(function () { return sendChunks(0); }).then(finish);
  }

  function row(list, name) {
    var li = document.createElement("li");
    li.innerHTML = '<span class="up-name"></span><progress max="100" value="0"></progress><small class="up-msg muted"></small>';
    li.querySelector(".up-name").textContent = name;
    list.appendChild(li);
    return li;
  }

  function reporter(li, root) {
    return function (state, frac) {
      li.querySelector("progress").value = Math.round(frac * 100);
      var msg = li.querySelector(".up-msg");
      msg.textContent = state === "retry" ? root.dataset.msgRetry : state === "processing" ? root.dataset.msgProcessing : Math.round(frac * 100) + "%";
    };
  }

  function cfgFrom(root, lesson) {
    return { init: root.dataset.init, up: root.dataset.up, status: root.dataset.status, lesson: lesson || root.dataset.lesson, book: root.dataset.book };
  }

  function runQueue(jobs, root, done) {
    var i = 0, ok = 0;
    function next() {
      if (i >= jobs.length) { if (done) done(ok); return; }
      var job = jobs[i++];
      var rep = reporter(job.li, root);
      upload(job.cfg, job.file, job.fileId, rep).then(function (f) {
        job.li.querySelector(".up-msg").textContent = f.status === "ready" ? root.dataset.msgDone : (f.error || root.dataset.msgFailed);
        job.li.classList.add(f.status === "ready" ? "up-ok" : "up-bad");
        if (f.status === "ready") ok++;
        if (job.onDone) job.onDone(f);
      }).catch(function (err) {
        job.li.querySelector(".up-msg").textContent = err.message || root.dataset.msgFailed;
        job.li.classList.add("up-bad");
      }).then(next);
    }
    next();
  }

  // ---- lesson editor: add files / replace a missing one
  document.querySelectorAll("[data-uploader]").forEach(function (root) {
    var list = root.querySelector("[data-progress-list]");
    var maxBytes = (+root.dataset.maxMb || 1500) * 1024 * 1024;
    root.querySelectorAll("[data-file-input]").forEach(function (input) {
      input.addEventListener("change", function () {
        var jobs = [];
        Array.prototype.forEach.call(input.files, function (file) {
          var li = row(list, file.name);
          if (file.size > maxBytes) { li.querySelector(".up-msg").textContent = root.dataset.msgBig; li.classList.add("up-bad"); return; }
          jobs.push({ cfg: cfgFrom(root), file: file, fileId: input.dataset.fileId || null, li: li });
        });
        input.value = "";
        function start(lesson) {
          jobs.forEach(function (j) { if (lesson) j.cfg.lesson = lesson; });
          runQueue(jobs, root, function (ok) { if (ok) setTimeout(function () { location.reload(); }, 900); });
        }
        // a page can save its form first and give the lesson to attach to (weekly plan: week-plan.js)
        var prepare = root.dataset.prepare && window[root.dataset.prepare];
        if (prepare && jobs.length) {
          prepare(root).then(start).catch(function () {
            jobs.forEach(function (j) { j.li.querySelector(".up-msg").textContent = root.dataset.msgFailed; j.li.classList.add("up-bad"); });
          });
        } else {
          start();
        }
      });
    });
  });

  // ---- Telegram import: match the export folder's files to the lessons' missing media
  var tg = document.querySelector("[data-tg-media]");
  if (tg) {
    var picked = {}, byName = {};
    var folder = tg.querySelector("[data-folder]");
    var startBtn = tg.querySelector("[data-start]");
    var summary = tg.querySelector("[data-summary]");
    var rows = Array.prototype.slice.call(tg.querySelectorAll("tr[data-file-id]"));
    function waiting(tr) { return tr.dataset.state !== "ready"; }
    function refresh() {
      var found = 0, need = 0;
      rows.forEach(function (tr) {
        if (!waiting(tr)) return;
        need++;
        var f = picked[tr.dataset.ref] || byName[tr.dataset.name];
        tr.querySelector("[data-match]").textContent = f ? "✓ " + (Math.round(f.size / 1048576 * 10) / 10) + " MB" : "—";
        if (f) found++;
      });
      summary.textContent = tg.dataset.msgFound.replace("{found}", found).replace("{need}", need);
      startBtn.disabled = !found;
    }
    folder.addEventListener("change", function () {
      picked = {}; byName = {};
      Array.prototype.forEach.call(folder.files, function (f) {
        var rel = (f.webkitRelativePath || f.name).split("/");
        if (rel.length > 1) rel.shift();          // drop the export folder's own name
        picked[rel.join("/")] = f;
        byName[f.name] = byName[f.name] === undefined ? f : null;   // a name that appears twice is not used
      });
      refresh();
    });
    startBtn.addEventListener("click", function () {
      startBtn.disabled = true; folder.disabled = true;
      var jobs = [];
      rows.forEach(function (tr) {
        if (!waiting(tr)) return;
        var f = picked[tr.dataset.ref] || byName[tr.dataset.name];
        if (!f) return;
        var li = row(tg.querySelector("[data-progress-list]"), f.name);
        jobs.push({ cfg: cfgFrom(tg, tr.dataset.lesson), file: f, fileId: tr.dataset.fileId, li: li,
          onDone: function (res) {
            tr.dataset.state = res.status;
            tr.querySelector("[data-state-cell]").textContent = res.status === "ready" ? tg.dataset.msgDone : (res.error || tg.dataset.msgFailed);
          } });
      });
      runQueue(jobs, tg, function () { folder.disabled = false; refresh(); });
    });
    window.addEventListener("beforeunload", function (e) {
      if (startBtn.disabled && folder.disabled) { e.preventDefault(); e.returnValue = ""; }
    });
    refresh();
  }
})();
