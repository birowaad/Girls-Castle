// Three-browser check of cameras, screen sharing and "watch a lesson together" (run serve.py first, then:
// node tools/voice_check/video.js [folder for screenshots]). Prints RESULT {...}; every value should be true.
// The YouTube player itself is not covered: only the lesson-file player is.
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5055', ROOM = 1, SHOTS = process.argv[2];
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
  const errors = [];
  async function member(email, phone, slow) {
    const ctx = await browser.newContext({ permissions: ['microphone', 'camera'], locale: 'ar', deviceScaleFactor: 2,
      viewport: phone ? { width: 390, height: 844 } : { width: 1280, height: 900 } });
    const page = await ctx.newPage();
    await page.addInitScript(slow => {
      if (slow) Object.defineProperty(navigator, 'connection', { value: { effectiveType: '3g' } });
      window.__pcs = [];
      const P = window.RTCPeerConnection;
      window.RTCPeerConnection = function (...a) { const pc = new P(...a); window.__pcs.push(pc); return pc; };
      window.RTCPeerConnection.prototype = P.prototype;
      // no screen picker in a headless browser: share a drawn picture instead
      navigator.mediaDevices.getDisplayMedia = async () => {
        const c = document.createElement('canvas'); c.width = 1280; c.height = 720; const g = c.getContext('2d');
        const draw = () => { g.fillStyle = '#fff5f0'; g.fillRect(0, 0, 1280, 720); g.fillStyle = '#7a0010'; g.font = '64px serif'; g.fillText('At the café: useful phrases', 90, 160); g.font = '44px serif'; ['Could I have a tea, please?', 'Is this seat taken?', 'Can I pay by card?'].forEach((t, i) => g.fillText('• ' + t, 110, 290 + i * 90)); };
        draw(); setInterval(draw, 500); return c.captureStream(2);
      };
    }, slow);
    page.on('pageerror', e => errors.push(email + ' ' + e.message));
    await page.goto(BASE + '/auth/login');
    await page.fill('input[name=email]', email); await page.fill('input[name=password]', 'Password123');
    await Promise.all([page.waitForNavigation(), page.press('input[name=password]', 'Enter')]);
    await page.goto(BASE + '/lang/ar');
    await page.goto(BASE + '/practice/room/' + ROOM);
    await page.click('[data-v-join]');
    return page;
  }
  // frames painted by the other members' tiles in 2 s, and the bytes of video that arrived
  const frames = page => page.evaluate(async () => {
    const vs = () => [...document.querySelectorAll('.v-tile:not(.v-me) video')].map(v => v.getVideoPlaybackQuality().totalVideoFrames);
    const bytes = async () => { let n = 0; for (const pc of window.__pcs) if (pc.connectionState !== 'closed') (await pc.getStats()).forEach(r => { if (r.type === 'inbound-rtp') n += r.kind === 'video' ? r.bytesReceived : 0; }); return n; };
    const audio = async () => { let n = 0; for (const pc of window.__pcs) if (pc.connectionState !== 'closed') (await pc.getStats()).forEach(r => { if (r.type === 'inbound-rtp' && r.kind === 'audio') n += r.bytesReceived; }); return n; };
    const a = vs(), b0 = await bytes(), a0 = await audio(); await new Promise(r => setTimeout(r, 2000)); const b = vs();
    return { tiles: b.length, moving: b.filter((x, i) => x > (a[i] || 0)).length, videoBytes: await bytes() - b0, audioBytes: await audio() - a0 };
  });
  const until = async (fn, ms = 15000) => { const end = Date.now() + ms; for (;;) { const v = await fn(); if (v || Date.now() > end) return !!v; await sleep(400); } };
  const video = page => page.evaluate(() => { const v = document.querySelector('.p-stage video'); return v && { t: v.currentTime, playing: !v.paused }; });
  const R = {};

  const [A, B] = [await member('a@t.dev'), await member('b@t.dev', true)];
  const C = await member('c@t.dev', false, true);                    // on a slow network: video hidden until she asks
  await sleep(5000);
  R.offOnJoin = (await frames(A)).tiles === 0 && (await A.evaluate(() => document.querySelectorAll('.v-tile').length)) === 0;
  await A.click('[data-v-cam]'); await B.click('[data-v-cam]');
  R.camerasSeen = await until(async () => { const a = await frames(A), b = await frames(B); return a.moving === 1 && b.moving === 1 && a.audioBytes > 0; }, 25000);
  let c = await frames(C); console.log('C on 3g:', JSON.stringify(c));
  R.slowMemberGetsNoVideo = c.tiles === 0 && c.videoBytes < 2000 && c.audioBytes > 0;
  await C.click('[data-v-view]');
  R.slowMemberCanAsk = await until(async () => (await frames(C)).moving === 2, 25000);
  await A.click('[data-v-view]');
  R.hideStopsData = await until(async () => { const f = await frames(A); return f.tiles === 0 && f.videoBytes < 2000 && f.audioBytes > 0; });
  await A.click('[data-v-view]');
  R.showAgain = await until(async () => (await frames(A)).moving === 1, 25000);
  await B.click('[data-v-cam]');
  R.cameraOff = await until(async () => (await frames(A)).tiles === 0);
  await B.click('[data-v-cam]');
  R.cameraOnAgain = await until(async () => (await frames(A)).moving === 1, 25000);

  // watch together: A leads, B follows
  await A.selectOption('#p-lesson', { index: 1 }); await A.click('[data-p-form] button');
  await A.waitForSelector('.p-stage video'); await B.waitForSelector('[data-p-join]:not([hidden])');
  R.nothingLoadsBeforeTap = !(await video(B));
  await A.evaluate(() => { const v = document.querySelector('.p-stage video'); v.muted = true; v.currentTime = 20; v.play(); });
  await sleep(2500); await B.click('[data-p-join]');
  const close = async () => { const [a, b] = await Promise.all([video(A), video(B)]); return a && b && b.playing === a.playing && Math.abs(a.t - b.t) < 2.5 && a.t > 15; };
  R.together = await until(close);
  await A.evaluate(() => document.querySelector('.p-stage video').pause());
  R.pauseTogether = await until(async () => { const b = await video(B); return b && !b.playing && await close(); });
  if (SHOTS) {
    await A.evaluate(() => scrollTo(0, 0)); await B.evaluate(() => scrollTo(0, 0));
    await A.screenshot({ path: SHOTS + '/room-desktop-ar.png', fullPage: true }); await B.screenshot({ path: SHOTS + '/room-mobile-ar.png', fullPage: true });
  }
  await A.click('[data-p-stop]');
  R.stopForAll = await until(async () => !(await video(B)));

  // screen sharing in an ordinary room
  await A.click('[data-s-start]');
  R.screenSeen = await until(() => B.evaluate(() => { const i = document.querySelector('[data-s-view]'); return !i.hidden && i.naturalWidth > 0; }));
  if (SHOTS) await (await B.$('[data-screen]')).screenshot({ path: SHOTS + '/screen-mobile-ar.png' });
  await A.click('[data-s-stop]');

  // a drop longer than the server's 20 s: she comes back with her camera
  await B.context().setOffline(true); await sleep(24000); await B.context().setOffline(false);
  R.cameraAfterDrop = await until(async () => { const f = await frames(A); return f.moving === 1 && f.audioBytes > 0; }, 40000);
  R.noPageErrors = !errors.length; if (errors.length) console.log(errors);
  console.log('RESULT', JSON.stringify(R));
  await browser.close();
  process.exit(Object.values(R).every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
