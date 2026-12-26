// The call with another tab in front. Browsers slow the timers of a hidden page down, and the server forgets a member
// after 20 seconds, so she must keep asking it, and keep hearing the others. Run serve.py first, then:
//   xvfb-run -a node tools/voice_check/background.js
// Playwright keeps every page "visible", so this drives a plain Chromium itself. The slow-down normally starts after
// 5 minutes; here after 10 seconds. Prints RESULT {...}.
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const os = require('os'), fs = require('fs'), path = require('path');
const BASE = 'http://127.0.0.1:5055', PORT = 9333, sleep = ms => new Promise(r => setTimeout(r, ms));
const chrome = spawn(chromium.executablePath(), ['--no-sandbox', '--no-first-run', '--remote-debugging-port=' + PORT, '--disable-background-networking',
  '--user-data-dir=' + fs.mkdtempSync(path.join(os.tmpdir(), 'gc-bg-')), '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream',
  '--enable-features=IntensiveWakeUpThrottling:grace_period_seconds/10', 'about:blank'], { stdio: 'ignore' });
const api = (p, m = 'GET') => fetch(`http://127.0.0.1:${PORT}/json/${p}`, { method: m }).then(r => r.json());
async function attach(t) {
  const ws = new WebSocket(t.webSocketDebuggerUrl), wait = {}; let n = 0;
  await new Promise(r => { ws.onopen = r; });
  ws.onmessage = m => { const d = JSON.parse(m.data); if (wait[d.id]) wait[d.id](d.result); };
  return async code => { const id = ++n, p = new Promise(r => { wait[id] = r; });
    ws.send(JSON.stringify({ id, method: 'Runtime.evaluate', params: { expression: code, awaitPromise: true, returnByValue: true, userGesture: true } }));
    const r = await p; return r && r.result && r.result.value; };
}
(async () => {
  let tabs; for (let i = 0; i < 40 && !tabs; i++) { await sleep(300); tabs = await api('list').catch(() => null); }
  const run = await attach(tabs.find(t => t.type === 'page')), R = {};
  await run(`location.href='${BASE}/auth/login'`); await sleep(2500);
  await run(`document.querySelector('[name=email]').value='a@t.dev';document.querySelector('[name=password]').value='Password123';document.querySelector('[name=password]').form.submit()`); await sleep(2500);
  await run(`location.href='${BASE}/practice/room/1'`); await sleep(2500);
  await run(`(P=>{window.__pcs=[];window.RTCPeerConnection=class extends P{constructor(...a){super(...a);__pcs.push(this)}}})(RTCPeerConnection)`);
  const heard = () => run(`(async()=>{let n=0;for(const p of __pcs)(await p.getStats()).forEach(s=>{if(s.type==='inbound-rtp'&&s.kind==='audio')n+=s.bytesReceived});return n})()`);
  await run(`document.querySelector('[data-v-join]').click()`); await sleep(2500);
  // the other member
  const b = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
  const B = await (await b.newContext({ permissions: ['microphone'] })).newPage();
  await B.goto(BASE + '/auth/login'); await B.fill('input[name=email]', 'b@t.dev'); await B.fill('input[name=password]', 'Password123');
  await Promise.all([B.waitForNavigation(), B.press('input[name=password]', 'Enter')]);
  await B.goto(BASE + '/practice/room/1'); await B.click('[data-v-join]');
  for (let i = 0; i < 40 && !(await run(`castleCall.peers().some(p=>p.voice)`)); i++) await sleep(300);
  await sleep(1500);
  await run(`window.__n=[];(f=>{window.fetch=(u,...a)=>{if(/voice\\/poll/.test(u))__n.push(Date.now());return f(u,...a)}})(window.fetch);
    performance.setResourceTimingBufferSize(5000)`);
  R.inCall = await run('castleCall.active()');
  await api('new?' + encodeURIComponent(BASE + '/events/'), 'PUT'); await sleep(1500);
  R.hidden = await run('document.hidden');
  const floats = await run('!!(window.documentPictureInPicture && documentPictureInPicture.window)');
  console.log('floating window opened by itself:', floats);      // up to the browser: not a failure
  if (floats) await run('documentPictureInPicture.window.close()');      // without it the page is slowed down
  await sleep(30000);
  const h = await heard(); await sleep(2000); R.stillHears = await heard() > h;
  const gap = await run('Math.max(...__n.map((t,i)=>(__n[i+1]||Date.now())-t))');
  console.log('longest silence towards the server:', gap, 'ms');
  R.staysMember = gap < 15000;
  console.log('RESULT', JSON.stringify(R), Object.keys(R).filter(k => !R[k]).join(',') || 'ALL OK');
  chrome.kill(); await b.close(); process.exit(Object.values(R).every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); chrome.kill(); process.exit(1); });
