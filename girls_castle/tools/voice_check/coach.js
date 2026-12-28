// Check of the speaking coach's one-tap microphone (run serve.py first, then:
// node tools/voice_check/coach.js [folder for screenshots]): one tap starts, pauses do not end it, the second tap does.
// The browser's speech recognition is played by a fake that closes itself at a pause, like the real ones.
// Prints RESULT {...}: every value should be true and errors empty.
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5055', SHOTS = process.argv[2];
const sleep = ms => new Promise(r => setTimeout(r, ms));
const ANDROID = 'Mozilla/5.0 (Linux; Android 14; SM-A155F) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36';
(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });
  const R = {}, errors = [];
  const until = async (fn, ms = 6000) => { const end = Date.now() + ms; for (;;) { let v = false; try { v = await fn(); } catch (e) {} if (v || Date.now() > end) return !!v; await sleep(100); } };
  let state;
  async function open(phone, server) {
    const ctx = await browser.newContext({ locale: 'ar', storageState: state, userAgent: phone ? ANDROID : undefined, deviceScaleFactor: 2, viewport: phone ? { width: 390, height: 844 } : { width: 1280, height: 900 } });
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(e.message));
    await page.addInitScript(() => {
      window.__recs = [];
      window.SpeechRecognition = window.webkitSpeechRecognition = class {
        start() { window.__recs.push(this); this.res = []; this.live = true; }
        words(t) { this.res.push([{ transcript: t }]); this.onresult({ results: this.res }); }
        close(error) { if (!this.live) return; this.live = false; if (error) this.onerror({ error }); this.onend(); }
        stop() { setTimeout(() => this.close(), 100); }
        abort() { setTimeout(() => this.close('aborted'), 0); }
      };
    });
    if (!state) {
      await page.goto(BASE + '/auth/login');
      await page.fill('input[name=email]', 'b@t.dev'); await page.fill('input[name=password]', 'Password123');
      await Promise.all([page.waitForNavigation(), page.press('input[name=password]', 'Enter')]);
      await page.goto(BASE + '/lang/ar');
      state = await ctx.storageState();
    }
    if (server) {
      await page.route('**/coach/', async r => { const a = await r.fetch(); await r.fulfill({ response: a, body: (await a.text()).replace('id="coach"', 'id="coach" data-server-voice="1" data-transcribe="/coach/transcribe"') }); });
      await page.route('**/coach/transcribe', r => r.fulfill({ json: { text: 'I like tea.' } }));
    }
    await page.goto(BASE + '/coach/');
    return page;
  }
  const mic = '#coach [data-mic]', box = p => p.inputValue('#coach-text'), label = p => p.textContent(mic + ' span');
  const idle = async p => await label(p) === 'تحدّثي', on = async p => (await label(p)).startsWith('إيقاف');
  const last = (p, fn, arg) => p.evaluate(([f, a]) => { window.__recs[window.__recs.length - 1][f](a); }, [fn, arg]);
  const count = p => p.evaluate(() => window.__recs.length);

  // phone, the browser's recognition: two pauses, one of them silent, then her own Stop
  let p = await open(true);
  await p.click(mic); R.oneTapStarts = await on(p);
  await last(p, 'words', 'I went'); await last(p, 'words', 'I went to the market');      // Android repeats itself
  R.noRepeatedWords = await box(p) === 'I went to the market';
  await last(p, 'close'); R.pauseReopens = await until(async () => await count(p) === 2) && await on(p);
  await last(p, 'close', 'no-speech'); R.silenceReopens = await until(async () => await count(p) === 3) && await on(p);
  await last(p, 'words', 'with my sister');
  R.wordsAddUp = await box(p) === 'I went to the market with my sister';
  if (SHOTS) { await p.locator(mic).scrollIntoViewIfNeeded(); await p.screenshot({ path: SHOTS + '/mobile-speaking-ar.png' }); }
  await p.click(mic); R.secondTapStops = await until(() => idle(p));
  await sleep(600); R.staysStopped = await count(p) === 3 && await box(p) === 'I went to the market with my sister';
  // she taps Speak again to add more, and Send while speaking sends all of it once
  await p.click(mic); await last(p, 'words', 'yesterday');
  await p.click('#coach [type=submit]');
  R.sendWhileSpeaking = await until(async () => (await p.textContent('[data-log]')).includes('with my sister yesterday')) && await idle(p) && await box(p) === '';
  await sleep(600); R.closedAfterSend = await count(p) === 4;
  // a blocked microphone or a dead network does not loop
  await until(async () => await p.locator('[data-log] .post').count() >= 3);
  await p.click(mic); await last(p, 'close', 'not-allowed'); R.blockedStops = await idle(p) && await count(p) === 5;
  await p.click(mic);
  for (let i = 0; i < 4; i++) { const n = await count(p); await last(p, 'close', 'network'); if (i < 3) await until(async () => await count(p) > n); }
  R.networkGivesUp = await until(() => idle(p)) && await count(p) === 9;
  await p.context().close();

  // computer: the same tap, and the last words that arrive after Stop are kept
  p = await open(false);
  await p.click(mic); await last(p, 'words', 'My name is');
  if (SHOTS) { await p.locator(mic).scrollIntoViewIfNeeded(); await p.screenshot({ path: SHOTS + '/desktop-speaking-ar.png' }); }
  await p.click(mic); await last(p, 'words', 'Sara');
  R.lastWordsKept = await until(() => idle(p)) && await box(p) === 'My name is Sara';
  await p.context().close();

  // our own voice service: records until her second tap
  p = await open(true, true);
  await p.click(mic); R.serverStarts = await until(() => on(p));
  await sleep(1500); R.serverKeepsOn = await on(p);
  await p.click(mic); R.serverStops = await until(async () => await idle(p) && await box(p) === 'I like tea.');
  await browser.close();
  console.log('RESULT ' + JSON.stringify({ ...R, errors }));
})().catch(e => { console.error(e); process.exit(1); });
