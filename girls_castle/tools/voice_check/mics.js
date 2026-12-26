// Three-browser check of the microphones run by the host, quick reactions and comments (run serve.py first, then:
// node tools/voice_check/mics.js [folder for screenshots]). Also works in media-server mode, see serve.py. Prints RESULT {...}.
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5055', SHOTS = process.argv[2];
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
  const errors = [], R = {};
  async function member(email, phone) {
    const ctx = await browser.newContext({ permissions: ['microphone', 'camera'], locale: 'ar', deviceScaleFactor: 2,
      viewport: phone ? { width: 390, height: 844 } : { width: 1280, height: 900 } });
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(email + ' ' + e.message));
    await page.addInitScript(() => {                       // a wavering tone: silence is really silence, and Opus does not take it for background noise (DTX)
      navigator.mediaDevices.getUserMedia = async () => {
        const ac = new AudioContext(), o = ac.createOscillator(), g = ac.createGain(), d = ac.createMediaStreamDestination();
        const w = ac.createOscillator(), a = ac.createGain();
        w.frequency.value = 5; a.gain.value = 0.25; w.connect(a); a.connect(g.gain); w.start();
        g.gain.value = 0.3; o.connect(g); g.connect(d); o.start(); return d.stream;
      };
    });
    await page.goto(BASE + '/auth/login');
    await page.fill('input[name=email]', email); await page.fill('input[name=password]', 'Password123');
    await Promise.all([page.waitForNavigation(), page.press('input[name=password]', 'Enter')]);
    await page.goto(BASE + '/lang/ar');
    await page.goto(BASE + '/practice/room/1');
    await page.click('[data-v-join]');
    return page;
  }
  const until = async (fn, ms = 12000) => { const end = Date.now() + ms; for (;;) { let v = false; try { v = await fn(); } catch (e) {} if (v || Date.now() > end) return !!v; await sleep(250); } };
  const text = (p, sel) => p.textContent(sel);
  const shot = async (p, name) => { if (SHOTS) await p.locator('.v-panel').screenshot({ path: `${SHOTS}/${name}.png` }); };
  const sends = p => p.evaluate(() => castleCall.mic().getAudioTracks()[0].enabled);
  // is this member's voice really heard here? (the sound that arrives, and whether the page plays it)
  const hears = (p, name) => p.evaluate(async name => {
    const x = castleCall.peers().find(q => q.name === name);
    if (!x || !x.voice) return false;
    const el = [...document.querySelectorAll('[data-voicebox] > audio')].find(a => a.srcObject === x.voice);
    const c = new AudioContext(), an = c.createAnalyser(); c.createMediaStreamSource(x.voice).connect(an);
    await new Promise(r => setTimeout(r, 500));
    const b = new Uint8Array(an.fftSize); let top = 0;
    for (let i = 0; i < 6; i++) { an.getByteTimeDomainData(b); top = Math.max(top, ...b); await new Promise(r => setTimeout(r, 50)); }
    c.close();
    return !el.muted && top > 134;
  }, name);
  const row = (p, name) => p.evaluate(name => { const l = [...document.querySelectorAll('.v-peer')].find(e => e.textContent.includes(name)); return { text: l.innerText.replace(/\n/g, '|'), mic: l.querySelector('.v-mic').className }; }, name);
  const btn = (p, name) => p.locator('.v-peer', { hasText: name }).locator('.v-mic-btn');

  const [A, B, C] = await Promise.all([member('a@t.dev'), member('b@t.dev', true), member('c@t.dev')]);
  R.allHeard = await until(async () => await hears(A, 'Basma') && await hears(A, 'Dana') && await hears(C, 'Basma') && await hears(B, 'Amal'), 25000);
  R.everyoneSeesOpenMics = await until(async () => /is-open/.test((await row(B, 'Dana')).mic) && /is-open/.test((await row(C, 'Amal')).mic));
  R.onlyHostHasButtons = await A.locator('.v-mic-btn').count() === 2 && !(await B.locator('.v-mic-btn, [data-v-muteall]').count()) && !(await C.locator('.v-mic-btn').count());

  // quick reactions
  const pops = p => p.$$eval('.v-pop', e => e.map(x => x.textContent).join('|'));
  R.reactionsClosedFirst = !(await B.isVisible('[data-v-react]'));
  await B.click('[data-v-reacts]'); await A.click('[data-v-reacts]'); await C.click('[data-v-reacts]');
  R.firstRowOnPhone = await B.evaluate(() => { const y = s => document.querySelector(s).getBoundingClientRect().top; return ['hand', 'reacts', 'leave'].every(k => Math.abs(y(`[data-v-${k}]`) - y('[data-v-mute]')) < 2); });
  await B.click('[data-react=flower]');
  R.reactionShown = await until(async () => /🌸.*Basma/.test(await pops(A)) && /🌸.*Basma/.test(await pops(C)), 5000) && /🌸.*أنتِ/.test(await pops(B));
  await sleep(300); await shot(A, 'reaction-host-ar'); await shot(B, 'reaction-mobile-ar');
  R.reactionFades = await until(async () => !(await pops(A)), 7000); await sleep(3000);
  R.reactionOnce = !(await pops(A)) && !(await pops(C));

  // comments: ready phrase, over the call, pinned, stopped, removed
  await C.locator('[data-quick] button').first().click();
  R.commentOverCall = await until(async () => /Dana:.*أحسنتِ/.test(await text(B, '.v-say')), 6000);
  await shot(B, 'comment-mobile-ar');
  await A.locator('[data-log] .post [data-tool=pin]').first().click();
  R.pinned = await until(async () => await B.isVisible('[data-pinned]') && /أحسنتِ/.test(await text(B, '[data-pin-text]')));
  if (SHOTS) { await A.locator('[data-chat]').screenshot({ path: SHOTS + '/chat-host-ar.png' }); await B.locator('[data-chat]').screenshot({ path: SHOTS + '/chat-mobile-ar.png' }); }
  A.on('dialog', d => d.accept());
  await A.locator('[data-log] .post [data-tool=quiet]').first().click();
  R.commentsStopped = await until(async () => await C.isDisabled('#msg') && await C.isVisible('[data-chat-note]') && await C.isDisabled('[data-react=clap]'));
  await A.locator('[data-log] .post [data-tool=quiet]').first().click();
  R.commentsBack = await until(async () => !(await C.isDisabled('#msg')));
  await A.locator('[data-log] .post [data-tool=hide]').first().click();
  R.removedForAll = await until(async () => !(await C.locator('[data-log] .post').count()) && !(await B.isVisible('[data-pinned]')));

  // one member
  await btn(A, 'Basma').click();
  R.closedForHer = await until(async () => !(await sends(B)) && await B.isVisible('[data-v-micnote]'));
  R.othersSeeIt = await until(async () => /is-off/.test((await row(C, 'Basma')).mic) && !(await hears(C, 'Basma')));
  R.danaStillHeard = await until(() => hears(A, 'Dana'), 5000);
  await B.click('[data-v-mute]'); await sleep(500);
  R.sheCannotOpenIt = !(await sends(B)) && await B.getAttribute('[data-v-mute]', 'aria-pressed') === 'true';
  // even a page that ignores the rule is not heard by the others
  await B.evaluate(() => castleCall.mic().getAudioTracks().forEach(t => t.enabled = true)); await sleep(1500);
  R.ignoringItDoesNotHelp = !(await hears(A, 'Basma')) && !(await hears(C, 'Basma'));
  await B.evaluate(() => castleCall.mic().getAudioTracks().forEach(t => t.enabled = false));
  await shot(B, 'member-closed-ar');
  await B.click('[data-v-hand]');
  R.hostSeesHand = await until(async () => /✋ 1/.test((await row(A, 'Basma')).text));
  await shot(A, 'host-one-closed-ar');
  await btn(A, 'Basma').click();
  R.herTurnOpensAtOnce = await until(async () => await sends(B) && await hears(A, 'Basma') && await B.getAttribute('[data-v-hand]', 'aria-pressed') === 'false');
  await shot(B, 'member-turn-ar');

  // everyone
  await A.click('[data-v-muteall]');
  R.everyoneClosed = await until(async () => !(await sends(B)) && !(await sends(C)) && await sends(A));
  R.hostStillHeard = await until(async () => await hears(B, 'Amal') && await hears(C, 'Amal'), 5000);
  await shot(A, 'host-all-closed-ar'); await shot(C, 'desktop-closed-ar');
  await C.reload(); await C.click('[data-v-join]').catch(() => {});
  R.refreshDoesNotOpen = await until(async () => await C.evaluate(() => castleCall.active() && castleCall.blocked()) && !(await sends(C)));
  // the small window over another page says the same
  await B.click('.app-tabs a[href="/events/"]');
  R.miniSaysSo = await until(async () => await B.isVisible('[data-mini]') && /بإذن المضيفة/.test(await text(B, '[data-m-mute]')) && /اطلبي الكلام/.test(await text(B, '[data-m-hand]')));
  await B.click('[data-m-back]');
  await A.click('[data-v-openall]');
  R.allowedNotForced = await until(async () => /يمكنكِ الكلام/.test(await text(B, '[data-v-micnote]'))) && !(await sends(B));
  await B.click('[data-v-mute]');
  R.sheOpensItHerself = await until(async () => await sends(B) && await hears(A, 'Basma'));
  await B.click('[data-v-mute]');
  R.sheMutesHerself = await until(async () => /is-shut/.test((await row(A, 'Basma')).mic));

  // the host leaves: nobody stays closed
  await A.click('[data-v-muteall]'); await until(async () => await B.evaluate(() => castleCall.blocked()));
  await A.click('[data-v-leave]');
  R.freeWithoutHost = await until(async () => !(await B.evaluate(() => castleCall.blocked())));

  R.noPageErrors = !errors.length; if (errors.length) console.log(errors);
  console.log('RESULT', JSON.stringify(R), Object.keys(R).filter(k => !R[k]).join(',') || 'ALL OK');
  await browser.close();
  process.exit(Object.values(R).every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
