// Is what is being shown, together with the call buttons, in front of everyone (run serve.py first, then:
// node tools/voice_check/stage.js [folder for screenshots])? The host shares from a computer, one member watches on a
// phone, one on a computer. Prints RESULT {...}; every value should be true.
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5055', SHOTS = process.argv[2];
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
  const errors = [], R = {};
  async function member(email, phone, join = true) {
    const ctx = await browser.newContext({ permissions: ['microphone', 'camera'], locale: 'ar', deviceScaleFactor: 2,
      viewport: phone ? { width: 390, height: 780 } : { width: 1366, height: 768 } });
    const page = await ctx.newPage();
    await page.addInitScript(phone => {
      // no screen picker in a headless browser: a drawn picture instead; phones have no screen sharing at all
      if (phone) { delete MediaDevices.prototype.getDisplayMedia; return; }
      navigator.mediaDevices.getDisplayMedia = async () => {
        const c = document.createElement('canvas'); c.width = 1280; c.height = 720; const g = c.getContext('2d');
        const draw = () => { g.fillStyle = '#fff5f0'; g.fillRect(0, 0, 1280, 720); g.fillStyle = '#7a0010'; g.font = '64px serif'; g.fillText('At the café: useful phrases', 90, 160); g.font = '44px serif'; ['Could I have a tea, please?', 'Is this seat taken?', 'Can I pay by card?'].forEach((t, i) => g.fillText('• ' + t, 110, 290 + i * 90)); };
        draw(); setInterval(draw, 500); return c.captureStream(2);
      };
    }, phone);
    page.on('pageerror', e => errors.push(email + ' ' + e.message));
    await page.goto(BASE + '/auth/login');
    await page.fill('input[name=email]', email); await page.fill('input[name=password]', 'Password123');
    await Promise.all([page.waitForNavigation(), page.press('input[name=password]', 'Enter')]);
    await page.goto(BASE + '/lang/ar'); await page.goto(BASE + '/practice/room/1');
    if (join) await page.click('[data-v-join]');
    return page;
  }
  const until = async (fn, ms = 15000) => { const end = Date.now() + ms; for (;;) { const v = await fn(); if (v || Date.now() > end) return !!v; await sleep(300); } };
  // the shared thing and every call button fully on the screen, below the site header, the shared thing first
  const front = (page, sel) => page.evaluate(sel => {
    const top = document.querySelector('.app-top').offsetHeight, nav = document.querySelector('.app-tabs'), end = nav && nav.offsetHeight ? nav.getBoundingClientRect().top : innerHeight, a = document.querySelector(sel).getBoundingClientRect(), b = document.querySelector('[data-v-bar]').getBoundingClientRect();
    const x = { header: top, shown: [a.top, a.bottom, a.width].map(Math.round), bar: [b.top, b.bottom].map(Math.round), screen: end, sideways: document.documentElement.scrollWidth > innerWidth };
    return { ok: a.height > 80 && a.top >= top - 1 && a.bottom <= b.top + 1 && b.bottom <= end && !x.sideways, x };
  }, sel);
  const inFront = async (name, page, sel) => { let f; R[name] = await until(async () => (f = await front(page, sel)).ok, 8000); console.log(name, JSON.stringify(f.x)); };
  const seen = page => until(() => page.evaluate(() => { const i = document.querySelector('[data-s-view]'); return i.offsetHeight > 80 && i.naturalWidth > 0; }));
  const shot = (page, n) => SHOTS && page.screenshot({ path: `${SHOTS}/${n}.png` });

  const A = await member('a@t.dev'), B = await member('b@t.dev', true), C = await member('c@t.dev');
  for (const p of [A, B, C]) await p.waitForSelector('[data-v-bar]:not([hidden])');
  await sleep(3000); await shot(A, 'host-nothing-shown'); await shot(B, 'phone-nothing-shown');
  R.nothingShownNoStage = !(await A.isVisible('[data-stage]')) && !(await B.isVisible('[data-stage]'));
  R.phoneHasNoShareButton = !(await B.isVisible('[data-s-toggle]'));
  for (const p of [A, B, C]) await p.click('[data-v-cam]');
  R.ownCameraSeen = await until(async () => await A.isVisible('.v-tile.v-me video') && await B.isVisible('.v-tile.v-me video'));
  await inFront('camerasFrontHost', A, '[data-v-tiles]'); await inFront('camerasFrontPhone', B, '[data-v-tiles]');
  await shot(A, 'host-cameras'); await shot(B, 'phone-cameras');

  // the host starts from far down the page, the member on the phone is reading the comments
  await A.evaluate(() => scrollTo(0, 1500)); await B.evaluate(() => scrollTo(0, 1500));
  await A.click('[data-s-start]');
  R.hostSeesHerShare = await seen(A); R.phoneSeesIt = await seen(B); R.computerSeesIt = await seen(C);
  await inFront('shareFrontHost', A, '[data-s-view]'); await inFront('shareFrontPhone', B, '[data-s-view]'); await inFront('shareFrontComputer', C, '[data-s-view]');
  await sleep(1000);
  await shot(A, 'host-share'); await shot(B, 'phone-share'); await shot(C, 'member-share');
  R.oneAtATime = await until(async () => { await C.click('[data-s-toggle]'); return (await C.textContent('[data-stage] [data-s-status]')).includes('انتظري'); }, 4000);
  // her second device, not in the call: the same picture
  const A2 = await member('a@t.dev', true, false);
  R.herPhoneSeesIt = await seen(A2); await A2.context().close();
  await A.click('[data-s-toggle]');
  R.stopClosesForAll = await until(async () => !(await A.isVisible('[data-stage]')) && !(await B.isVisible('[data-stage]')) && !(await C.isVisible('[data-stage]')));
  await A.click('[data-s-toggle]'); R.shareAgain = await seen(A) && await until(() => B.isVisible('[data-s-view]'));
  await A.click('[data-s-stop]'); await until(async () => !(await B.isVisible('[data-stage]')));

  // a lesson, on the same stage
  await A.selectOption('#p-lesson', { index: 1 }); await A.click('[data-p-form] button');
  await inFront('lessonFrontHost', A, '[data-p-stage]');
  await B.waitForSelector('[data-p-join]:not([hidden])'); await B.click('[data-p-join]');
  await inFront('lessonFrontPhone', B, '[data-p-stage]'); await sleep(800); await shot(A, 'host-lesson'); await shot(B, 'phone-lesson');
  // someone who is writing is not pulled away
  await A.click('[data-p-stop]'); await until(async () => !(await B.isVisible('[data-stage]')));
  await B.fill('#msg', 'I am writing'); await B.focus('#msg'); await sleep(600);
  const at = () => B.evaluate(() => Math.round(document.querySelector('#msg').getBoundingClientRect().top)), y = await at();
  await A.click('[data-s-toggle]'); await seen(B); await sleep(1200);
  const y2 = await at(); console.log('writer', y, y2); R.writerStays = Math.abs(y - y2) < 60 && await B.isVisible('[data-stage]');
  await A.click('[data-s-toggle]');
  R.noPageErrors = !errors.length; if (errors.length) console.log(errors);
  console.log('RESULT', JSON.stringify(R));
  await browser.close();
  process.exit(Object.values(R).every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
