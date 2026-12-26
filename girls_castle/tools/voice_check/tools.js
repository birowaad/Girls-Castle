// Three-browser check of raised hands, the camera lock, recording with consent, the small call window and the emoji
// picker (run serve.py first, then: node tools/voice_check/tools.js [folder for screenshots]). Prints RESULT {...}.
const { chromium } = require('playwright');
const fs = require('fs');
const BASE = 'http://127.0.0.1:5055', SHOTS = process.argv[2];
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
  const errors = [], R = {};
  async function member(email, phone, tone) {
    const ctx = await browser.newContext({ permissions: ['microphone', 'camera'], locale: 'ar', deviceScaleFactor: 2, acceptDownloads: true,
      viewport: phone ? { width: 390, height: 844 } : { width: 1280, height: 900 } });
    const page = await ctx.newPage();
    // a different tone as each member's voice, so the recording can be checked for whose voice is in it
    await page.addInitScript(tone => {
      const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = async c => {
        if (!c.audio) return real(c);
        const ac = new AudioContext(), o = ac.createOscillator(), g = ac.createGain(), d = ac.createMediaStreamDestination();
        o.frequency.value = tone; g.gain.value = 0.3; o.connect(g); g.connect(d); o.start(); return d.stream;
      };
    }, tone);
    page.on('pageerror', e => errors.push(email + ' ' + e.message));
    await page.goto(BASE + '/auth/login');
    await page.fill('input[name=email]', email); await page.fill('input[name=password]', 'Password123');
    await Promise.all([page.waitForNavigation(), page.press('input[name=password]', 'Enter')]);
    await page.goto(BASE + '/lang/ar');
    await page.goto(BASE + '/practice/room/1');
    await page.click('[data-v-join]');
    return page;
  }
  const until = async (fn, ms = 15000) => { const end = Date.now() + ms; for (;;) { let v = false; try { v = await fn(); } catch (e) {} if (v || Date.now() > end) return !!v; await sleep(300); } };
  const see = (p, sel) => p.isVisible(sel);
  const text = (p, sel) => p.textContent(sel);
  const shot = async (p, name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${name}.png` }); };
  // bytes of voice arriving from the others in one second
  const hears = p => p.evaluate(async () => {
    const lv = () => castleCall.peers().filter(x => x.voice && x.voice.getAudioTracks().some(t => t.readyState === 'live')).length; return lv(); });
  // average loudness of the saved file
  const loud = p => p.evaluate(async () => {
    const buf = await (await fetch(document.querySelector('[data-r-save]').href)).arrayBuffer();
    const c = new AudioContext(), a = await c.decodeAudioData(buf), d = a.getChannelData(0); const at = f => {      // strength of one tone over the last 5 seconds (Goertzel, 0.1 s blocks)
      const n = Math.round(a.sampleRate / 10), k = 2 * Math.cos(2 * Math.PI * f / a.sampleRate); let top = 0;
      for (let b = d.length - 50 * n; b + n <= d.length; b += n) {
        let s1 = 0, s2 = 0; for (let i = Math.max(b, 0); i < b + n; i++) { const s0 = d[i] + k * s1 - s2; s2 = s1; s1 = s0; }
        top = Math.max(top, 2 * Math.sqrt(Math.max(0, s1 * s1 + s2 * s2 - k * s1 * s2)) / n);
      } return top; };
    return { sec: a.duration, A: at(400), B: at(900), C: at(1700) };
  });

  const [A, B, C] = await Promise.all([member('a@t.dev', false, 400), member('b@t.dev', true, 900), member('c@t.dev', false, 1700)]);
  R.connected = await until(async () => await hears(A) === 2 && await hears(B) === 2 && await hears(C) === 2, 25000);

  // hands
  await C.click('[data-v-hand]'); await sleep(400); await B.click('[data-v-hand]');
  R.handOrder = await until(async () => (await A.$$eval('.v-hand-badge', e => e.map(x => x.parentNode.textContent))).join('|').match(/Dana.*✋ 1[^|]*\|\s*Basma.*✋ 2/));
  await shot(A, 'hands-host-ar');
  await A.click('button.v-hand-badge >> nth=0');
  R.hostLowersHand = await until(async () => await C.getAttribute('[data-v-hand]', 'aria-pressed') === 'false');
  R.guestHasNoHostTools = !(await see(C, '[data-v-host]')) && await see(A, '[data-v-host]');

  // her own camera lock, then the host's
  await C.click('[data-v-camlock]');
  R.ownLock = await C.isDisabled('[data-v-cam]');
  await C.click('[data-v-camlock]'); await C.click('[data-v-cam]');
  R.cameraOn = await until(async () => await A.$$eval('.v-tile:not(.v-me)', e => e.length) === 1, 20000);
  await A.click('[data-v-lockall]');
  R.hostLock = await until(async () => await C.isDisabled('[data-v-cam]') && !(await C.$('.v-tile.v-me')) && !(await A.$('.v-tile:not(.v-me)')));
  await A.click('[data-v-lockall]');
  R.hostUnlock = await until(async () => !(await C.isDisabled('[data-v-cam]')));
  await C.click('[data-v-cam]');

  // recording: B agrees, C does not. The button is in the main row, for the host only
  R.recordButton = await see(A, '.v-bar [data-r-toggle]') && !(await C.$('[data-r-toggle]')) && !(await C.$('[data-r-sheet]'));
  await A.click('[data-r-toggle]');
  R.everyoneAsked = await until(async () => await see(B, '[data-r-ask]') && await see(C, '[data-r-ask]'));
  R.nobodyInBefore = /1 من 3/.test(await text(A, '[data-r-note]'));
  await shot(B, 'record-ask-mobile-ar');
  await B.click('[data-r-yes]'); await C.click('[data-r-no]');
  R.onlyWhoAgreed = await until(async () => /2 من 3/.test(await text(A, '[data-r-note]')));
  await sleep(3000);
  await shot(A, 'record-host-ar');

  // the host opens other pages while the call and the recording go on
  const sidOf = p => p.evaluate(() => performance.getEntriesByType('resource').filter(r => /voice\/poll/.test(r.name)).pop().name.match(/sid=(\w+)/)[1]);
  const sid = await sidOf(A);
  await A.click('.app-nav a[href="/events/"]');
  R.miniOpens = await until(async () => await see(A, '[data-mini]') && A.url().endsWith('/events/') && !!A.frame('castle-page'));
  const F = () => A.frame('castle-page');
  await F().waitForSelector('.app-nav');
  await until(() => A.evaluate(() => document.querySelector('.rm-cams video')?.videoWidth > 0));
  R.miniShowsCamera = await A.evaluate(() => document.querySelector('.rm-cams video')?.videoWidth > 0);
  await shot(A, 'mini-desktop-ar');
  await F().click('.app-nav a[href="/coach/"]');
  R.urlFollows = await until(() => A.url().endsWith('/coach/'));
  R.stillInCall = await sidOf(A) === sid && await hears(A) === 2 && await hears(B) === 2;
  await A.goBack(); R.backButton = await until(() => A.url().endsWith('/events/') && F().url().endsWith('/events/'));
  await F().waitForSelector('#app-q'); await F().fill('#app-q', 'Basma'); await F().press('#app-q', 'Enter');
  R.formInPage = await until(() => /\/search\?/.test(A.url()));
  await B.fill('#msg', 'hello'); await B.press('#msg', 'Enter');
  R.chatBadge = await until(() => see(A, '[data-m-chat]'));
  await A.click('[data-m-mute]'); R.miniMute = await until(async () => /Amal[^●◌]*مغلق/.test(await text(B, '[data-v-list]')));
  await A.click('[data-m-mute]');
  await A.click('[data-m-back]');
  R.backToRoom = await until(async () => A.url().endsWith('/practice/room/1') && !(await see(A, '[data-mini]')) && !F());
  R.sameCallAfter = await sidOf(A) === sid && await hears(A) === 2;

  // the host's "+5 minutes" keeps the call
  await A.evaluate(() => { document.querySelector('[data-extend]') && (document.querySelector('[data-extend]').hidden = false); });
  if (await A.$('[data-extend] button')) { await A.evaluate(() => document.querySelector('[data-extend] button').click());   // the room's timer hides it again each second
    await sleep(1500); R.extendKeepsCall = await sidOf(A) === sid; }
  await A.selectOption('#count', '2'); await A.click('[data-part=breakouts] form button');
  R.splitKeepsCall = await until(async () => await A.$$eval('[data-part=breakouts] li a', e => e.length) === 2) && await sidOf(A) === sid;

  // the file
  await A.click('[data-r-toggle]');
  R.fileReady = await until(() => see(A, '[data-r-save]'));      // the window opens by itself
  await A.click('[data-r-later]');
  R.waitsInRoom = !(await see(A, '[data-r-save]')) && await see(A, '[data-r-open]');
  await shot(A, 'record-waiting-ar');
  // closing the room with an unsaved recording: asked to save first, the room stays open
  await A.click('form[action$="/close"] button');
  R.closeAsksToSave = await until(() => see(A, '[data-r-save]')) && A.url().endsWith('/practice/room/1') && await sidOf(A) === sid;
  await A.keyboard.press('Escape'); await A.click('[data-r-open]');
  const l = await loud(A); console.log('recording', JSON.stringify(l));
  R.agreedVoiceIn = l.sec > 5 && l.B > 0.02;
  R.refusedVoiceOut = l.C < l.B / 50;
  R.recorderSilentWhileRefusedSpeaks = l.A < l.B / 50;
  await shot(A, 'record-ready-ar');
  const [d] = await Promise.all([A.waitForEvent('download'), A.click('[data-r-save]')]);
  console.log('file', d.suggestedFilename(), fs.statSync(await d.path()).size); R.saved = /Call test .*\.webm/.test(d.suggestedFilename());
  await A.click('[data-r-later]'); R.savedStrip = !(await see(A, '[data-r-save]')) && await see(A, '.v-saverec.is-saved');
  R.bannerGone = await until(async () => !(await see(B, '[data-r-ask]')));

  // phone: small window, then leaving from it
  await B.click('.app-tabs a[href="/events/"]');
  await until(async () => await see(B, '[data-mini]') && B.url().endsWith('/events/')); await sleep(800);
  await shot(B, 'mini-mobile-ar');
  await B.click('[data-m-leave]');
  R.leaveFromMini = await until(async () => await hears(A) === 1 && !(await see(B, '[data-m-mute]')) && B.url().endsWith('/events/'));
  // closed page: the way back
  await C.goto(BASE + '/events/');
  R.wayBack = await until(() => see(C, '[data-room-back]')) && /Call test/.test(await text(C, '[data-room-back]'));
  await shot(C, 'way-back-ar');
  await C.click('[data-room-back] a'); await C.waitForSelector('#msg');

  // emoji
  await C.fill('#msg', 'Hi '); await C.click('.panel .emo-btn');
  await C.click('.emo-grid button >> text=🥰'); await shot(C, 'emoji-ar');
  R.emojiTyped = await C.inputValue('#msg') === 'Hi 🥰';
  await C.keyboard.press('Escape'); R.emojiCloses = !(await see(C, '.emo-panel')) && await C.evaluate(() => document.activeElement.id === 'msg');
  await C.keyboard.press('Enter');
  R.emojiSent = await until(async () => /Hi 🥰/.test(await text(A, '[data-log]')));

  // the host leaves the room while recording, from a phone-sized screen: save, then go on
  await A.setViewportSize({ width: 390, height: 844 });
  await A.click('[data-r-toggle]'); await until(async () => /●/.test(await text(A, '[data-r-note]'))); await sleep(1500);
  await A.locator('[data-v-bar]').scrollIntoViewIfNeeded(); await shot(A, 'record-host-mobile-ar');
  await A.click('form[action$="/room/1/leave"] button');
  R.leaveAsksToSave = await until(() => see(A, '[data-r-save]')) && A.url().endsWith('/practice/room/1');
  await shot(A, 'record-ready-mobile-ar');
  await Promise.all([A.waitForEvent('download'), A.click('[data-r-save]')]); await sleep(200);
  await A.click('[data-r-later]');
  R.thenLeaves = await until(() => !A.url().endsWith('/practice/room/1'));

  R.noPageErrors = !errors.length; if (errors.length) console.log(errors);
  console.log('RESULT', JSON.stringify(R), Object.keys(R).filter(k => !R[k]).join(',') || 'ALL OK');
  await browser.close();
  process.exit(Object.values(R).every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
