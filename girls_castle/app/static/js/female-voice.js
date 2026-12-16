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

  // Arabic text (posts, lessons, the companion's answers) is read with an Arabic voice, female when the device has one.
  var AR_FEMALE = /(female|woman|hoda|salma|zariyah|laila|layla|mariam|maryam|amira|amina|fatima|rana|hala|nour|noura|sana|lana|ar-xa-x-(arc|arz))/i;
  var AR_MALE = /(\bmale\b|naayf|tarik|hamed|maged|majed|shakir|fahed|omar|ar-xa-x-(ard|are))/i;
  function arabicVoice() {
    var all = speechSynthesis.getVoices().filter(function (v) { return /^ar([-_]|$)/i.test(v.lang); });
    all.sort(function (a, b) {
      var sa = (AR_FEMALE.test(a.name) ? 100 : 0) - (AR_MALE.test(a.name.replace(/female/i, "")) ? 100 : 0) + (/natural|neural|online/i.test(a.name) ? 5 : 0);
      var sb = (AR_FEMALE.test(b.name) ? 100 : 0) - (AR_MALE.test(b.name.replace(/female/i, "")) ? 100 : 0) + (/natural|neural|online/i.test(b.name) ? 5 : 0);
      return sb - sa;
    });
    return all[0] || null;
  }
  function isArabic(text) { var ar = (text.match(/[\u0600-\u06FF]/g) || []).length; return ar > text.replace(/\s/g, "").length * 0.3; }

  function speak(text, opts) {
    opts = opts || {};
    var arabic = opts.lang ? /^ar/i.test(opts.lang) : isArabic(text);
    var u = new SpeechSynthesisUtterance(text), v = arabic ? arabicVoice() : chosen();
    u.lang = v ? v.lang : (arabic ? "ar-SA" : "en-US");
    if (v) u.voice = v;
    u.rate = opts.rate || (window.castleA11y ? 1 : 0.95);
    // No recognisably female voice on this device: raise the pitch a little so it sounds softer.
    var female = v && (arabic ? AR_FEMALE.test(v.name) && !AR_MALE.test(v.name.replace(/female/i, "")) : isFemale(v));
    u.pitch = female ? 1 : 1.2;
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

  window.CastleVoice = { speak: speak, isFemale: isFemale, current: chosen, stop: function () { speechSynthesis.cancel(); } };
})();
