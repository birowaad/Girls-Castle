// Does the call survive when she leaves the page? Run serve.py first (restart it before each check script), then:
//   xvfb-run -a node tools/voice_check/keep.js [folder for screenshots]
// Prints RESULT {...}. The page in the background (another tab in front) is checked by background.js.
// Not covered here: real phones, a locked screen, iPhone. Those need a person with the phone in her hand.
const { chromium } = require('playwright');
const os = require('os'), fs = require('fs'), path = require('path');
const BASE = 'http://127.0.0.1:5055', SHOTS = process.argv[2];
const sleep = ms => new Promise(r => setTimeout(r, ms));
const args = ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--no-sandbox', '--disable-background-networking'];
(async () => {
  const errors = [], R = {}, open = [];
  async function member(email, extra = {}) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gc-keep-'));
    const ctx = await chromium.launchPersistentContext(dir, { headless: false, args, locale: 'ar', permissions: ['microphone', 'camera'], viewport: { width: 1280, height: 900 }, ...extra });
    open.push(ctx);
    const page = ctx.pages()[0];
    page.on('pageerror', e => errors.push(email + ' ' + e.message));
    await page.goto(BASE + '/auth/login');
    await page.fill('input[name=email]', email); await page.fill('input[name=password]', 'Password123');
    await Promise.all([page.waitForNavigation(), page.press('input[name=password]', 'Enter')]);
    await page.goto(BASE + '/lang/ar'); await page.goto(BASE + '/practice/');
    await page.evaluate(() => { location.href = '/practice/room/1'; });   // a link, so the room knows the page before it
    await page.waitForURL('**/practice/room/1'); page.setDefaultTimeout(8000); await page.click('[data-v-join]');
    await page.waitForSelector('.is-live'); return page;
  }
  const until = async (fn, ms = 15000) => { const end = Date.now() + ms; for (;;) { let v = false; try { v = await fn(); } catch (e) {} if (v || Date.now() > end) return !!v; await sleep(250); } };
  const shot = async (p, name, sel) => { if (SHOTS) await (sel ? p.locator(sel) : p).screenshot({ path: `${SHOTS}/${name}.png` }); };
  const sid = p => p.evaluate(() => performance.getEntriesByType('resource').filter(r => /voice\/poll/.test(r.name)).pop().name.match(/sid=(\w+)/)[1]);
  // sound really arriving from the other member
  const bytes = p => p.evaluate(async () => { let n = 0; for (const pc of window.__pcs) (await pc.getStats()).forEach(s => { if (s.type === 'inbound-rtp' && s.kind === 'audio') n += s.bytesReceived; }); return n; });
  const flows = async p => { const a = await bytes(p); await sleep(1500); return await bytes(p) > a; };
  const watch = p => p.context().addInitScript(() => { const P = window.RTCPeerConnection; window.__pcs = []; window.RTCPeerConnection = class extends P { constructor(...a) { super(...a); window.__pcs.push(this); } }; });

  const A = await member('a@t.dev');
  await A.waitForSelector('.is-live'); await shot(A, 'computer-note-ar', '.v-panel');
  R.noteForComputer = /التبويب/.test(await A.textContent('[data-away-text]'));
  await A.click('[data-away-ok]');

  await A.reload().catch(() => {});                                                       // refresh during the call
  R.backAfterRefresh = await until(() => A.evaluate(() => castleCall.active() && castleCall.muted()));
  R.saysSo = await until(async () => /أهلًا بعودتكِ/.test(await A.textContent('[data-away-text]')));
  await shot(A, 'resumed-ar', '.v-panel');

  // a phone (Android): Back, links, controls
  const phone = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    userAgent: 'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36' };
  const B = await member('b@t.dev', phone);
  await watch(B); await B.reload(); R.phoneBackAfterRefresh = await until(() => B.evaluate(() => castleCall.active()));
  await B.click('[data-v-mute]');                                                         // she opens the microphone herself
  await watch(A); await A.reload(); await until(() => A.evaluate(() => castleCall.active())); await A.click('[data-v-mute]');
  R.connected = await until(async () => await flows(A) && await flows(B), 30000);
  R.controls = await B.evaluate(() => /الجلسة جارية: Call test/.test(navigator.mediaSession.metadata.title) && navigator.mediaSession.playbackState === 'playing');
  const s = await sid(B);
  await B.goBack();
  R.backOpensMini = await until(async () => /\/practice\/$/.test(B.url()) && await B.isVisible('[data-mini]'));
  await sleep(800); await shot(B, 'phone-back-ar');
  R.stillTalking = await sid(B) === s && await flows(A) && await flows(B);
  await B.goBack(); R.backAgainIsRoom = await until(async () => /room\/1$/.test(B.url()) && !(await B.isVisible('[data-mini]')));
  await B.goBack(); R.neverFallsOut = await until(async () => await B.isVisible('[data-mini]')) && await sid(B) === s;
  // a link opened from outside in the installed app
  await B.evaluate(() => castleKeep.open('/events/1'));
  R.outsideLink = await until(async () => /events\/1$/.test(B.url()) && await B.isVisible('[data-mini]')) && await sid(B) === s;
  await B.click('[data-m-back]');
  R.roomAgain = await until(async () => /room\/1$/.test(B.url()) && !(await B.isVisible('[data-mini]')));

  // the phone silences the microphone (a phone call), then does not give it back
  await B.evaluate(() => { const t = castleCall.mic().getAudioTracks()[0]; window.__old = t; Object.defineProperty(t, 'muted', { value: true }); t.dispatchEvent(new Event('mute')); });
  R.heldNote = await until(() => B.evaluate(() => /أوقف جهازكِ/.test(document.querySelector('[data-away-text]').textContent)));
  R.micTakenAgain = await until(() => B.evaluate(() => castleCall.mic().getAudioTracks()[0] !== window.__old && document.querySelector('[data-away]').hidden)) && await flows(A);

  // no network for 25 seconds, then back
  await B.context().setOffline(true); await sleep(25000); await B.context().setOffline(false);
  const t0 = Date.now(); R.reconnects = await until(async () => await sid(B) !== s && await B.evaluate(() => castleCall.peers().some(p => p.voice)) && await flows(A) && await flows(B), 20000);
  console.log('back after a 25 s cut in', Date.now() - t0, 'ms');

  // the window above other programs, by its button
  await A.click('[data-v-pip]');
  R.floatButton = await until(() => A.evaluate(() => { const w = documentPictureInPicture.window; return w && !!w.document.querySelector('.is-pip [data-m-mute]') && /2/.test(w.document.querySelector('[data-m-note]').textContent); }));
  if (SHOTS) { const p = A.context().pages().find(x => x !== A); if (p) await p.screenshot({ path: SHOTS + '/float-ar.png' }).catch(() => {}); }
  await A.evaluate(() => documentPictureInPicture.window.document.querySelector('[data-m-mute]').click());
  R.floatMutes = await A.evaluate(() => castleCall.muted());
  await A.evaluate(() => documentPictureInPicture.window.close());
  R.floatCloses = await until(() => A.evaluate(() => { const m = document.querySelector('[data-mini]'); return !!m && m.hidden && !m.classList.contains('is-pip'); }));

  // leaving on purpose still works and asks nothing
  let asked = false; B.on('dialog', d => { asked = true; d.accept(); });
  await B.click('[data-v-leave]'); R.leaves = await until(async () => !/room\/1$/.test(B.url()) || !(await B.evaluate(() => castleCall.active()))) && !asked;
  await B.goto(BASE + '/practice/room/1'); await sleep(1500); R.staysOut = !(await B.evaluate(() => castleCall.active()));
  // closing the page during the call asks first
  let q = false; A.on('dialog', d => { q = d.type() === 'beforeunload'; d.dismiss(); });
  await A.evaluate(() => { setTimeout(() => { location.href = '/events/'; }, 0); }); await sleep(1500);
  R.asksBeforeClosing = q && /room\/1$/.test(A.url());

  R.noPageErrors = !errors.length; if (errors.length) console.log(errors);
  console.log('RESULT', JSON.stringify(R), Object.keys(R).filter(k => !R[k]).join(',') || 'ALL OK');
  await Promise.race([Promise.all(open.map(c => c.close())), sleep(4000)]);
  process.exit(Object.values(R).every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
