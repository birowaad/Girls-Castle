/* Course content page (templates/admin/content.html): adding a picture or a file to a NEW lesson first saves
   the lesson form (JSON), so the lesson exists and nothing typed is lost; media-upload.js then uploads into it. */
(function () {
  "use strict";
  window.lessonPrepare = function (root) {
    var form = document.getElementById("lesson-main-form");
    if (!form.reportValidity()) return Promise.reject(new Error(root.dataset.errRequired || "required"));
    // The form has a field named "action", which hides form.action: read the attribute instead.
    return fetch(form.getAttribute("action") || window.location.href, {
      method: "POST", body: new FormData(form), credentials: "same-origin", headers: { "Accept": "application/json" }
    }).then(function (r) { return r.json(); }).then(function (j) {
      if (!j.ok || !j.id) throw new Error(j.error || "save");
      form.querySelector('input[name="lesson_id"]').value = j.id;
      // after the upload the page reloads: open it on this lesson, with its files
      var u = new URL(window.location.href);
      u.searchParams.set("edit", j.id); u.hash = "lesson-files";
      history.replaceState(null, "", u.toString());
      return String(j.id);
    });
  };
})();
