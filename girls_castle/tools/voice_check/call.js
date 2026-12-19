// Two-browser voice-call check (run tools/voice_check/serve.py first, then: node tools/voice_check/call.js).
// Checks: audio flows both ways, Opus FEC/DTX/bitrate in the SDP, recovery after a 30 s network drop, and that the
// microphone comes back when the phone takes it away. Prints RESULT {...}; all three should be true.
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5055', ROOM = 1;
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
  async function member(email) {
    const ctx = await browser.newContext({ permissions: ['microphone'] });
    const page = await ctx.newPage();
    await page.addInitScript(() => {
      window.__pcs = []; window.__tracks = []; window.__gum = 0;
      const P = window.RTCPeerConnection;
      window.RTCPeerConnection = function (...a) { const pc = new P(...a); window.__pcs.push(pc); return pc; };
      window.RTCPeerConnection.prototype = P.prototype;
      const g = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = c => g(c).then(s => { window.__gum++; window.__tracks.push(...s.getAudioTracks()); return s; });
    });
    page.on('console', m => { if (m.type() === 'error') console.log(email, 'console:', m.text().slice(0, 150)); });
    await page.goto(BASE + '/auth/login');
    await page.fill('input[name=email]', email); await page.fill('input[name=password]', 'Password123');
    await Promise.all([page.waitForNavigation(), page.press('input[name=password]', 'Enter')]);
    await page.goto(BASE + '/practice/room/' + ROOM);
    await page.click('[data-v-join]');
    return { ctx, page };
  }
  async function stats(page) {
    return page.evaluate(async () => {
      let inB = 0, outB = 0, states = [];
      for (const pc of window.__pcs) {
        states.push(pc.connectionState);
        if (pc.connectionState === 'closed') continue;
        (await pc.getStats()).forEach(r => { if (r.type === 'inbound-rtp' && r.kind === 'audio') inB += r.bytesReceived; if (r.type === 'outbound-rtp' && r.kind === 'audio') outB += r.bytesSent; });
      }
      return { inB, outB, states, status: document.querySelector('[data-v-status]').textContent, list: document.querySelector('[data-v-list]').innerText.replace(/\n/g, ' | ') };
    });
  }
  async function flowing(page, label) {
    const a = await stats(page); await sleep(3000); const b = await stats(page);
    const ok = b.inB > a.inB && b.outB > a.outB;
    console.log(label, ok ? 'AUDIO FLOWING' : 'NO AUDIO', 'in+', b.inB - a.inB, 'out+', b.outB - a.outB, '|', b.status, '|', b.list);
    return ok;
  }
  const A = await member('a@t.dev'); await sleep(1500);
  const B = await member('b@t.dev');
  await sleep(8000);
  const r1 = await flowing(A.page, 'A start:'); await flowing(B.page, 'B start:');
  // fmtp check: Opus FEC + DTX + capped bitrate
  console.log('SDP:', await A.page.evaluate(() => { const pc = window.__pcs.find(p => p.localDescription); const s = pc.localDescription.sdp; return (s.match(/a=fmtp:\d+ [^\r\n]*useinbandfec[^\r\n]*/) || ['none'])[0]; }));

  // 1) network drop of 30 s on A (longer than the server's 20 s timeout)
  await A.ctx.setOffline(true); console.log('A offline 30s'); await sleep(30000);
  await A.ctx.setOffline(false); console.log('A back online'); await sleep(15000);
  const r2 = await flowing(A.page, 'A after drop:'); await flowing(B.page, 'B after drop:');

  // 2) the phone takes the microphone away (track ends) on B
  const before = await B.page.evaluate(() => window.__gum);
  await B.page.evaluate(() => { const t = window.__tracks[window.__tracks.length - 1]; t.stop(); t.dispatchEvent(new Event('ended')); });
  await sleep(4000);
  const after = await B.page.evaluate(() => window.__gum);
  console.log('B mic re-acquired:', after > before);
  const r3 = await flowing(A.page, 'A hears B after mic loss:');
  console.log('RESULT', JSON.stringify({ start: r1, afterDrop: r2, micBack: after > before && r3 }));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
