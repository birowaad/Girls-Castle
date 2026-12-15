// Founding-member share box: copy the personal link, or open the phone's own share sheet when it has one.
(function () {
  var box = document.querySelector("[data-share]");
  if (!box) return;
  var input = box.querySelector("[data-link]");
  var copy = box.querySelector("[data-copy]");
  var native = box.querySelector("[data-native]");
  var label = copy.textContent;

  copy.addEventListener("click", function () {
    function done() {
      copy.textContent = box.dataset.copied;
      setTimeout(function () { copy.textContent = label; }, 2000);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(input.value).then(done, function () { input.select(); document.execCommand("copy"); done(); });
    } else {
      input.select();
      document.execCommand("copy");
      done();
    }
  });
  input.addEventListener("focus", function () { input.select(); });

  if (native && navigator.share) {
    native.hidden = false;
    native.addEventListener("click", function () {
      navigator.share({ title: document.title, text: native.dataset.text, url: input.value }).catch(function () {});
    });
  }
})();
