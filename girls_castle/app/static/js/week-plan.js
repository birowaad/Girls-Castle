/* Weekly plan (templates/admin/week_plan.html): adding a picture or a file to a task first saves the week's form
   (so nothing typed is lost and the task exists), then media-upload.js uploads into that task. */
(function () {
  "use strict";
  window.wpPrepare = function (root) {
    var form = document.getElementById("wp-week-form");
    var key = root.dataset.key;
    var keep = form.querySelector('input[name="' + key + '_keep"]');
    if (keep) keep.value = "1";
    var data = new FormData(form);
    // The form has a field named "action", which hides form.action: read the attribute instead.
    return fetch(form.getAttribute("action") || window.location.href, {
      method: "POST", body: data, credentials: "same-origin", headers: { "Accept": "application/json" }
    }).then(function (r) { return r.json(); }).then(function (j) {
      if (!j.ok || !j.ids || !j.ids[key]) throw new Error((j.errors || []).join(" ") || "save");
      return String(j.ids[key]);
    });
  };
})();
