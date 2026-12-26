// Check of the microphone help on the event page and in the room (run serve.py first, then:
// node tools/voice_check/mic.js [folder for screenshots]): the test hears her, asks for the microphone only and lets go of
// it, a blocked microphone opens the steps for her browser, and allowing it later is noticed. Prints RESULT {...}.
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5055', SHOTS = process.argv[2];
const sleep = ms => new Promise(r => setTimeout(r, ms));
const UA = {
  android: 'Mozilla/5.0 (Linux; Android 14; SM-A155F) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36',
  samsung: 'Mozilla/5.0 (Linux; Android 14; SM-A155F) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/28.0 Chrome/130.0.0.0 Mobile Safari/537.36',
  iphone: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1',
  iphone_chrome: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/140.0.0.0 Mobile/15E148 Safari/604.1',
  inapp: 'Mozilla/5.0 (Linux; Android 14; SM-A155F; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/140.0.0.0 Mobile Safari/537.36',
  firefox: 'Mozilla/5.0 (Android 14; Mobile; rv:140.0) Gecko/140.0 Firefox/140.0',
  mac: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15',
  computer: undefined };
(async () => {
  // the full browser without --use-fake-ui: it really refuses until the permission is given
  const browser = await chromium.launch({ channel: 'chromium', args: ['--use-fake-device-for-media-stream'] });
  const R = {}, errors = [];
  const until = async (fn, ms = 12000) => { const end = Date.now() + ms; for (;;) { let v = false; try { v = await fn(); } catch (e) {} if (v || Date.now() > end) return !!v; await sleep(200); } };
  async function member(kind, phone, state) {
    const ctx = await browser.newContext({ locale: 'ar', userAgent: UA[kind], storageState: state, deviceScaleFactor: 2, viewport: phone ? { width: 390, height: 844 } : { width: 1280, height: 900 } });
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(kind + ' ' + e.message));
    await page.addInitScript(() => {
      window.__asked = []; window.__tracks = [];
      const g = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = c => { window.__asked.push(!!c.audio + '/' + !!c.video); return g(c).then(s => { window.__tracks.push(...s.getTracks()); return s; }); };
    });
    if (state) return { ctx, page };
    await page.goto(BASE + '/auth/login');
    await page.fill('input[name=email]', 'b@t.dev'); await page.fill('input[name=password]', 'Password123');
    await Promise.all([page.waitForNavigation(), page.press('input[name=password]', 'Enter')]);
    await page.goto(BASE + '/lang/ar');
    return { ctx, page };
  }
  const look = p => p.getAttribute('[data-mic]', 'data-look'), said = p => p.textContent('[data-mic-say]');
  const shot = async (p, name, sel) => { if (SHOTS) await (sel ? await p.$(sel) : p).screenshot({ path: `${SHOTS}/${name}.png`, ...(sel ? {} : { fullPage: true }) }); };

  // blocked: her own steps come first and open
  const { ctx, page } = await member('android', true);
  const state = await ctx.storageState();
  await page.goto(BASE + '/events/1');
  await page.click('[data-mic-try]');
  R.blockedOpensSteps = await until(async () => await look(page) === 'bad' && await page.isVisible('[data-mic-for=android] li'));
  await shot(page, 'event-blocked-mobile-ar', '.ev-main');
  await page.goto(BASE + '/practice/room/1');
  R.guideOpenFirstTime = await page.isVisible('[data-room-guide] .rg-list');
  await shot(page, 'room-first-visit-mobile-ar');
  await page.click('[data-v-join]');
  R.joinBlockedOpensSteps = await until(async () => await page.isVisible('[data-mic-for=android] li') && await page.isVisible('[data-v-join]') && await page.isEnabled('[data-v-join]'));
  // she allows it: noticed without a reload
  await ctx.grantPermissions(['microphone'], { origin: BASE });
  await page.click('[data-mic-try]');
  R.hearsHer = await until(async () => await look(page) === 'good');
  await shot(page, 'mic-heard-mobile-ar', '[data-mic]');
  await page.click('[data-mic-try]');
  R.microphoneReleased = await page.evaluate(() => window.__tracks.length > 0 && window.__tracks.every(t => t.readyState === 'ended'));
  R.microphoneOnly = await page.evaluate(() => window.__asked.length > 0 && window.__asked.every(a => a === 'true/false'));
  // the test is running when she joins: the call takes over
  await page.click('[data-mic-try]'); await page.click('[data-v-join]');
  R.joinsAfterTest = await until(() => page.isVisible('[data-v-mute]'));
  R.helpHiddenInCall = !(await page.isVisible('[data-mic]')) && !(await page.isVisible('[data-v-lobby]')) && !(await page.isVisible('[data-room-guide] .rg-list'));
  await page.click('[data-v-mute]');
  R.mutedPicture = await page.isVisible('[data-v-mute] .i-on svg') && !(await page.isVisible('[data-v-mute] .i-off svg'));
  await page.click('[data-v-mute]');
  R.oneLiveTrack = await page.evaluate(() => window.__tracks.filter(t => t.readyState === 'live').length) === 1;
  R.fitsPhone = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
  await ctx.close();

  // every browser gets its own steps
  await Promise.all(Object.keys(UA).map(async kind => {
    const m = await member(kind, kind !== 'computer', state);
    await m.page.goto(BASE + '/events/1');
    R['steps_' + kind] = await m.page.getAttribute('[data-mic-help] > details', 'data-mic-for') === kind;
    if (kind === 'computer') { await m.page.goto(BASE + '/lang/en'); await m.page.goto(BASE + '/practice/room/1'); await shot(m.page, 'room-first-visit-desktop-en'); }
    await m.ctx.close();
  }));
  R.noPageErrors = !errors.length; if (errors.length) console.log(errors);
  console.log('RESULT', JSON.stringify(R), Object.keys(R).filter(k => !R[k]).join(',') || 'ALL OK');
  await browser.close();
  process.exit(Object.values(R).every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
