// Three-browser check of the connection bars (run serve.py first, then: node tools/voice_check/net.js [folder for screenshots]).
// The browser cannot slow down a WebRTC connection by itself, so Basma's numbers are made bad in getStats. Prints RESULT {...}.
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5055', SHOTS = process.argv[2];
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
  const errors = [], R = {};
  async function member(email, phone) {
    const ctx = await browser.newContext({ permissions: ['microphone', 'camera'], deviceScaleFactor: 2, viewport: phone ? { width: 390, height: 844 } : { width: 1280, height: 900 } });
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(email + ' ' + e.message));
    await page.addInitScript(() => {
      const real = RTCPeerConnection.prototype.getStats;
      RTCPeerConnection.prototype.getStats = async function (...a) {
        const s = await real.apply(this, a);
        if (!window.__rtt) return s;
        const m = new Map(); s.forEach((v, k) => m.set(k, v.type === 'candidate-pair' ? { ...v, currentRoundTripTime: window.__rtt } : v.type === 'remote-inbound-rtp' ? { ...v, fractionLost: window.__loss } : v));
        return m;
      };
    });
    await page.goto(BASE + '/auth/login');
    await page.fill('input[name=email]', email); await page.fill('input[name=password]', 'Password123');
    await Promise.all([page.waitForNavigation(), page.press('input[name=password]', 'Enter')]);
    await page.goto(BASE + '/lang/ar'); await page.goto(BASE + '/practice/room/1');
    await page.click('[data-v-join]');
    return page;
  }
  const until = async (fn, ms = 30000) => { const end = Date.now() + ms; for (;;) { let v = false; try { v = await fn(); } catch (e) {} if (v || Date.now() > end) return !!v; await sleep(300); } };
  const row = (p, name) => p.evaluate(name => { const n = [...document.querySelectorAll('.v-peer')].find(e => e.textContent.includes(name)).querySelector('.v-net'); return n.className + ' ' + n.innerText; }, name);
  const shot = async (p, name) => { if (SHOTS) await p.locator('.v-panel').screenshot({ path: `${SHOTS}/${name}.png` }); };
  const [A, B, C] = await Promise.all([member('a@t.dev'), member('b@t.dev', true), member('c@t.dev')]);
  R.goodForAll = await until(async () => /is-good.*%/.test((await row(A, 'Basma')).replace(/\n/g, ' ')) && /is-good/.test(await row(C, 'Basma')) && /is-good/.test(await row(B, 'أنتِ')));
  R.numberOnlyForHost = !/%/.test(await row(C, 'Basma'));
  await B.click('[data-v-cam]');
  await B.evaluate(() => { window.__rtt = 0.7; window.__loss = 0.2; });
  R.weakSeenByAll = await until(async () => /is-weak/.test(await row(A, 'Basma')) && /is-weak/.test(await row(C, 'Basma')));
  R.othersNotBlamed = /is-good/.test(await row(A, 'Dana')) && /is-good/.test(await row(C, 'Amal'));
  R.gentleNote = await until(() => B.isVisible('[data-v-netnote]')) && !(await C.isVisible('[data-v-netnote]'));
  await shot(B, 'net-weak-mobile-ar'); await shot(A, 'net-host-ar');
  await B.click('[data-n-cam]');
  R.cameraOffFromNote = await until(async () => await B.getAttribute('[data-v-cam]', 'aria-pressed') === 'false' && !(await B.isVisible('[data-n-cam]')), 5000);
  await B.evaluate(() => { window.__rtt = 0; });
  R.recovers = await until(async () => /is-good/.test(await row(A, 'Basma')) && !(await B.isVisible('[data-v-netnote]')));
  await B.context().setOffline(true);
  R.dropSeen = await until(async () => /is-weak/.test(await row(A, 'Basma')) && /is-weak/.test(await row(B, 'أنتِ')), 18000);
  R.noPageErrors = !errors.length; if (errors.length) console.log(errors);
  console.log('RESULT', JSON.stringify(R), Object.keys(R).filter(k => !R[k]).join(',') || 'ALL OK');
  await browser.close();
  process.exit(Object.values(R).every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
