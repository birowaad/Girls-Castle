// Read-aloud with a female English voice (speaking coach + story library).
// Phones and browsers ship different voices, so we look for a known female voice by name,
// prefer natural/online voices, and fall back to a slightly higher pitch when none is found.
// The member can choose another voice; the choice is kept on her device only.
(function () {
  if (!window.speechSynthesis) return;
  var KEY = "gc-voice";
  var FEMALE = /(female|woman|samantha|victoria|karen|moira|tessa|fiona|veena|allison|ava|susan|serena|kate|zoe|nicky|aria|jenny|zira|hazel|libby|sonia|michelle|emma|ana\b|natasha|clara|ashley|sara|salli|joanna|kendra|kimberly|ivy|amy|olivia|ruth|catherine|heera|neerja|google us english|google uk english female|en-us-x-(sfg|tpf|tpc|iob|iog)|en-gb-x-(gba|gbc|gbg))/i;
  var MALE = /(\bmale\b|daniel|alex\b|fred|tom\b|aaron|guy\b|david|mark\b|george|ryan|rishi|arthur|gordon|oliver|thomas|james|eric|brian|matthew|justin|joey|christopher|roger|en-us-x-(iom|tpd|iol)|en-gb-x-(rjs|gbd))/i;

  function english() {
    return speechSynthesis.getVoices().filter(function (v) { return /^en[-_]/i.test(v.lang) || /^en$/i.test(v.lang); });
  }
  function isFemale(v) { return FEMALE.test(v.name) && !MALE.test(v.name.replace(/female/i, "")); }
  function score(v) {
    var s = 0;
    if (isFemale(v)) s += 100; else if (MALE.test(v.name)) s -= 100;
    if (/en[-_]US/i.test(v.lang)) s += 10; else if (/en[-_]GB/i.test(v.lang)) s += 8;
    if (/natural|neural|online|enhanced|premium/i.test(v.name)) s += 5;
    return s;
  }
  function sorted() { return english().sort(function (a, b) { return score(b) - score(a); }); }
  function chosen() {
    var saved = null; try { saved = localStorage.getItem(KEY); } catch (e) {}
    var all = english();
    if (saved) { for (var i = 0; i < all.length; i++) if (all[i].name === saved) return all[i]; }
    return sorted()[0] || null;
  }

  function speak(text, opts) {
    opts = opts || {};
    var u = new SpeechSynthesisUtterance(text), v = chosen();
    u.lang = v ? v.lang : "en-US";
    if (v) u.voice = v;
    u.rate = opts.rate || 0.95;
    // No recognisably female voice on this device: raise the pitch a little so it sounds softer.
    u.pitch = v && isFemale(v) ? 1 : 1.2;
    if (opts.onend) u.onend = opts.onend;
    speechSynthesis.cancel(); speechSynthesis.speak(u);
    return u;
  }

  // Optional voice menu: <select data-voice-pick data-auto="..." data-test="...">
  function fillPickers() {
    document.querySelectorAll("[data-voice-pick]").forEach(function (sel) {
      var list = sorted(), saved = null; try { saved = localStorage.getItem(KEY); } catch (e) {}
      sel.innerHTML = "";
      var auto = document.createElement("option"); auto.value = ""; auto.textContent = sel.dataset.auto; sel.appendChild(auto);
      list.forEach(function (v) {
        var o = document.createElement("option"); o.value = v.name;
        o.textContent = (isFemale(v) ? "♀ " : "") + v.name.replace(/^(Microsoft|Google)\s+/, "") + " (" + v.lang + ")";
        if (v.name === saved) o.selected = true;
        sel.appendChild(o);
      });
      sel.closest("[data-voice-wrap]") && (sel.closest("[data-voice-wrap]").hidden = !list.length);
      if (!sel.dataset.bound) {
        sel.dataset.bound = "1";
        sel.addEventListener("change", function () {
          try { if (sel.value) localStorage.setItem(KEY, sel.value); else localStorage.removeItem(KEY); } catch (e) {}
          speak(sel.dataset.test || "Hello! I'm your English coach.");
        });
      }
    });
  }
  speechSynthesis.getVoices();
  if ("onvoiceschanged" in speechSynthesis) speechSynthesis.addEventListener("voiceschanged", fillPickers);
  document.addEventListener("DOMContentLoaded", fillPickers);
  setTimeout(fillPickers, 800);  // some phones load voices late without firing the event

  window.CastleVoice = { speak: speak, isFemale: isFemale, current: chosen };
})();
