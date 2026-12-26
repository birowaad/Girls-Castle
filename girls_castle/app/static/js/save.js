/* window.gcSave: send her finished work to the server without losing it.
   gcSave(url, build) -> Promise of { ok, status, data, signedOut }; it rejects only when the network failed.
   build(token) returns the fetch options (body and headers) for one attempt. When the page was open so long that its
   security token is no longer accepted, the server answers with a fresh one ("csrf") and the work is sent again with it. */
(function () {
  "use strict";
  var meta = document.querySelector('meta[name="csrf-token"]');
  function once(url, build, again) {
    var token = meta ? meta.content : "", o = build(token);
    o.method = "POST"; o.credentials = "same-origin";
    o.headers = Object.assign({ "X-CSRFToken": token, "Accept": "application/json" }, o.headers || {});
    return fetch(url, o).then(function (r) {
      return r.json().catch(function () { return null; }).then(function (data) {
        if (r.status === 400 && data && data.csrf && meta && !again) { meta.content = data.csrf; return once(url, build, true); }
        return { ok: r.ok && !!data, status: r.status, data: data,
                 signedOut: r.redirected && r.url.indexOf("/auth/login") !== -1 };
      });
    });
  }
  window.gcSave = function (url, build) { return once(url, build, false); };
})();
