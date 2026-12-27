// "Extend the call" in a partner call, two members on phones (run serve.py first, then:
// node tools/voice_check/extend.js [folder for screenshots]). Prints RESULT {...}; every value should be true.
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5055', SHOTS = process.argv[2];
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
  const errors = [], R = {};
  async function member(email) {
    const ctx = await browser.newContext({ permissions: ['microphone', 'camera'], locale: 'ar', deviceScaleFactor: 2, viewport: { width: 390, height: 780 } });
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(email + ' ' + e.message));
    await page.goto(BASE + '/auth/login');
    await page.fill('input[name=email]', email); await page.fill('input[name=password]', 'Password123');
    await Promise.all([page.waitForNavigation(), page.press('input[name=password]', 'Enter')]);
    await page.goto(BASE + '/lang/ar'); await page.goto(BASE + '/practice/room/2');
    return page;
  }
  const until = async (fn, ms = 15000) => { const end = Date.now() + ms; for (;;) { const v = await fn(); if (v || Date.now() > end) return !!v; await sleep(300); } };
  const box = page => page.evaluate(() => { const x = document.querySelector('[data-ext]'); const [m, s] = (x.querySelector('[data-ext-left]').textContent || '0:0').split(':');
    return { shown: x.offsetHeight > 0, left: m * 60 + +s, text: x.querySelector('[data-ext-text]').textContent, btn: x.querySelector('[data-ext-btn]').offsetHeight > 0, wide: document.documentElement.scrollWidth > innerWidth }; });
  const shot = async (page, n) => { if (SHOTS) { await page.locator('[data-ext]').scrollIntoViewIfNeeded(); await page.screenshot({ path: `${SHOTS}/${n}.png` }); } };
  const [a, b] = await Promise.all([member('a@t.dev'), member('b@t.dev')]);
  R.hiddenBefore = !(await box(a)).shown;
  await a.click('[data-v-join]'); await b.click('[data-v-join]');
  R.shownToBoth = await until(async () => (await box(a)).shown && (await box(b)).shown, 25000);
  R.thirty = (await box(a)).left > 1700 && (await box(a)).left <= 1800;
  await shot(a, 'before');
  await a.click('[data-ext-btn]');
  R.addedForHer = await until(async () => (await box(a)).left > 2300, 5000);
  R.partnerSees = await until(async () => { const x = await box(b); return x.left > 2300 && x.text.includes('Amal'); }, 15000);
  await shot(a, 'after-me'); await shot(b, 'after-partner');
  // her page thinks the time is up although the partner has just added minutes: it must go on, without a reload
  await b.evaluate(() => { window.stillHere = true; const now = Date.now; Date.now = () => now() + 3e6; setTimeout(() => { Date.now = now; }, 1500); });
  await sleep(7000);
  R.noReload = await b.evaluate(() => window.stillHere === true) && (await box(b)).left > 2200;
  await b.click('[data-ext-btn]');
  await until(async () => (await box(a)).left > 2900);
  await a.click('[data-ext-btn]');
  R.threeAtMost = await until(async () => { const x = await box(a), y = await box(b); return x.left > 3400 && y.left > 3400 && !x.btn && !y.btn; });
  await shot(b, 'last');
  R.fits = !(await box(a)).wide;
  R.noErrors = !errors.length; if (errors.length) console.log(errors);
  console.log('RESULT ' + JSON.stringify(R));
  await browser.close();
})();
