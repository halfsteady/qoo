// Optional offline Chromium check of page updates across a signed-in restart.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const { EventEmitter, once } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
const first = '/1111111111111111/page.js', next = '/2222222222222222/page.js';
const mock = `
export default class RFB extends EventTarget {
  constructor(target, socket) {
    super();
    window.viewer = this;
    this.socket = socket;
    this.picture = document.createElement('canvas');
    this.picture.tabIndex = -1;
    target.append(this.picture);
    socket.addEventListener('message', () => this.dispatchEvent(new Event('connect')));
    socket.onclose = () => this.dispatchEvent(new Event('disconnect'));
  }
  focus() { this.picture.focus(); }
  sendKey() {}
  disconnect() { this.socket.close(); }
}`;

async function renew(page, test) {
  const you = { login: 'sam@example.com', name: 'Sam', state: 'in', owner: true, admin: true };
  const account = { id: 'a'.repeat(16), name: 'Writing', color: '#8ff2d8' };
  const here = { ok: true, signin: true, you, people: [], yours: [account], main: true,
    session: 'before', reader: 'b'.repeat(32), page: first };
  const named = ['named', 'changed reader', 'removed'].includes(test);
  const screen = ['admin', 'revoked'].includes(test) ? 'main' : 'own';
  const blocked = test === 'blocked storage';
  const scripts = [], sockets = [], errors = [], probes = new EventEmitter();
  const bundle = '/novnc/0123456789abcdef/core/rfb.js', modules = [];
  let script = first, version = 1;
  page.setDefaultTimeout(5000);
  page.on('pageerror', error => errors.push(error));
  await page.addInitScript(({ blocked, test }) => {
    if (test === 'expired' && sessionStorage.getItem('qoo.resume')) {
      const now = Date.now();
      Date.now = () => now + 31000;
    }
    // Inspect even a one-use handoff before the new module consumes it.
    window.arrival = JSON.stringify([localStorage, sessionStorage, location.href]);
    if (blocked) for (const key of ['localStorage', 'sessionStorage']) {
      Object.defineProperty(window, key, { get() { throw new Error('Blocked storage'); } });
    }
  }, { blocked, test });
  await page.route('**/*', route => {
    const at = new URL(route.request().url()).pathname;
    if (at === '/') {
      if (test === 'stale HTML') script = first;
      scripts.push(script);
      return route.fulfill({ contentType: 'text/html', body: html.replace('./page.js', script) });
    }
    if (at === first || at === next) {
      if (test === 'missing' && at === next) return route.fulfill({ status: 404 });
      if (test === 'missing viewer' || test === 'viewer again') {
        const source = fs.readFileSync(path.join(root, 'page.js'), 'utf8');
        return route.fulfill({ contentType: 'text/javascript',
          body: source.replace("const viewerBundle = ''", "const viewerBundle = '" + bundle + "'") });
      }
      return route.fulfill({ path: path.join(root, 'page.js') });
    }
    if (at === '/api/here') {
      if (test === 'removed' && scripts.length > 1) here.yours = [];
      if (test === 'revoked' && scripts.length > 1) here.main = false;
      if (test === 'changed reader' && scripts.length > 1) {
        here.reader = 'd'.repeat(32);
        you.login = 'other@example.com';
      }
      if (test === 'changing') here.page = '/' + (version++).toString(16).repeat(16) + '/page.js';
      return route.fulfill({ json: here });
    }
    if (at.startsWith('/novnc/')) modules.push(at);
    if (at === bundle) return route.fulfill({ status: 404 });
    if (at === '/novnc/core/rfb.js' && test === 'viewer again' && modules.length === 2) return route.abort();
    if (at === '/novnc/core/rfb.js') return route.fulfill({ contentType: 'text/javascript', body: mock });
    if (at === '/page.css') return route.fulfill({ path: path.join(root, 'page.css') });
    return route.fulfill({ status: 404 });
  });
  await page.routeWebSocket('**/*', ws => {
    sockets.push(ws);
    let opened = false;
    ws.onMessage(data => {
      if (!/^here /.test(data)) return;
      const answer = () => ws.send(JSON.stringify({ to: 'here', id: data.slice(5), ok: true,
        screen, session: here.session, visit: here.session, key: 'line-' + here.session }));
      if (opened) return answer(); // Wake on the same socket.
      opened = true;
      probes.emit('open', ws, answer);
    });
    ws.send(Buffer.from('ready'));
  });
  const wake = () => page.evaluate(() => {
    for (const value of [true, false]) {
      Object.defineProperty(document, 'hidden', { configurable: true, value });
      document.dispatchEvent(new Event('visibilitychange'));
    }
  });
  const check = async (action, count, replacement = count > 1) => {
    const [[ws, answer]] = await Promise.all([
      once(probes, 'open', { signal: AbortSignal.timeout(5000) }), action()
    ]);
    assert.equal(sockets.length, count);
    const asked = new URL(ws.url()).searchParams;
    assert.deepEqual(['screen', 'as', 'again', 'new', 'name'].map(key => asked.get(key)),
      [screen, named ? account.id : null, null, null, null]);
    if (replacement) {
      await page.locator('#cover').waitFor();
      assert(await page.evaluate(() => window.viewer.viewOnly && document.querySelector('#display').inert));
    }
    await answer();
    await page.locator('#cover').waitFor({ state: 'hidden' });
    if (replacement) await page.locator('#display canvas:focus').waitFor();
    const stored = await page.evaluate(blocked => JSON.stringify([window.arrival, location.href,
      !blocked && localStorage, !blocked && sessionStorage]), blocked);
    assert.doesNotMatch(stored + ws.url(), /example|Sam|Writing|line-|Unsent/);
    assert.deepEqual(errors, []);
  };

  await page.goto('https://qoo.invalid/');
  if (test === 'missing viewer') {
    await page.locator('#join button').waitFor();
    assert.deepEqual(modules, []);
  }
  if (test === 'viewer again') {
    // The line is gone for a moment: nothing of the viewer comes. Trying again asks for it again.
    await page.click('#join button');
    await page.waitForFunction(() => document.querySelector('#notice').textContent);
    assert.deepEqual(modules, [bundle, '/novnc/core/rfb.js']);
    await page.locator('#join button').waitFor();
  }
  if (test === 'slow viewer' || test === 'leave while loading') {
    // Hold the download until the greeting actually reaches the browser.
    let release;
    const wait = new Promise(resolve => { release = resolve; });
    await page.route('**/novnc/core/rfb.js', async route => {
      await wait;
      await route.fallback();
    });
    await page.evaluate(() => {
      window.WebSocket = class extends WebSocket {
        constructor(...args) {
          super(...args);
          this.addEventListener('message', () => { window.greeted = true; }, { once: true });
          this.addEventListener('close', () => { window.left = true; });
        }
      };
    });
    await page.click('#join button');
    await page.waitForFunction(() => window.greeted);
    const waiting = () => page.locator('#display').evaluate(el => getComputedStyle(el, '::after').content);
    assert.match(await waiting(), /Opening screen/);
    assert(!await page.evaluate(() => window.viewer));
    if (test === 'leave while loading') {
      await page.click('#leave');
      await page.locator('#join button').waitFor();
      release();
      await page.waitForFunction(() => window.left);
      await page.evaluate(() => import('/novnc/core/rfb.js').then(() => {}));
      assert(!await page.evaluate(() => window.viewer));
      assert.deepEqual(errors, []);
    } else {
      await check(release, 1);
      assert.equal(await waiting(), 'none');
    }
    return;
  }
  if (test === 'account') await page.fill('#account', 'Unsent name');
  await check(() => page.click(named ? '#yours button' : screen === 'main' ? '#main' : '#join button'), 1);
  if (test === 'missing viewer') {
    assert.deepEqual(modules, [bundle, '/novnc/core/rfb.js']);
    return;
  }
  if (test === 'viewer again') {
    assert(modules.length > 2, modules.join());
    return;
  }
  if (test === 'typing') {
    await page.focus('#typing');
    await page.locator('#typing').evaluate(input => { input.value = 'Unsent composition'; });
  }
  if (test === 'clipboard') {
    await page.click('#clipboard');
    if (await page.isHidden('#outgoing')) await page.click('#by-hand summary');
    await page.fill('#outgoing', 'Unsent clipboard');
  }
  if (test === 'fullscreen') {
    await page.click('#full');
    await page.waitForFunction(() => document.fullscreenElement?.id === 'screen');
  }

  if (test !== 'same' && test !== 'old gateway') script = here.page = next;
  if (test === 'old gateway') delete here.page;
  if (test === 'hidden during update') {
    let release;
    const wait = new Promise(resolve => { release = resolve; });
    await page.route('**' + next, async route => {
      await wait;
      await route.fallback();
    });
    Object.assign(here, { session: 'after', restartedFrom: 'before' });
    await sockets[0].close({ code: 1011 });
    await page.getByText('Updating the page…').waitFor();
    await page.evaluate(() => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: true });
      document.dispatchEvent(new Event('visibilitychange'));
    });
    release();
    await page.locator('#lost').waitFor();
    assert.deepEqual(scripts, [first]);
    assert.equal(sockets.length, 1);
    return;
  }
  if (test === 'wake') {
    await Promise.all([page.waitForResponse('**/api/here'), wake()]);
    await page.locator('#cover').waitFor({ state: 'hidden' });
    assert.deepEqual(scripts, [first]);
    assert.equal(sockets.length, 1);
    return;
  }
  Object.assign(here, { session: 'after', restartedFrom: 'before', reader: 'c'.repeat(32) });
  const lose = () => sockets[0].close({ code: 1011 });
  if (['expired', 'removed', 'revoked', 'changed reader', 'stale HTML'].includes(test)) {
    await lose();
    await page.locator('#join button').waitFor();
    assert.deepEqual(scripts, [first, test === 'stale HTML' ? first : next]);
    assert.equal(sockets.length, 1);
    assert.equal(await page.evaluate(() => sessionStorage.getItem('qoo.resume')), null);
    if (test === 'stale HTML') {
      await check(() => page.click('#join button'), 2, false);
      Object.assign(here, { session: 'third', restartedFrom: 'after' });
      await check(() => sockets[1].close({ code: 1011 }), 3);
      assert.deepEqual(scripts, [first, first], 'Only one automatic reload for this version');
      assert(await page.isVisible('#reload'));
    }
    assert.deepEqual(errors, []);
    return;
  }
  await check(lose, 2);
  if (script === first || test === 'missing') {
    assert.deepEqual(scripts, [first]);
    assert(await page.isHidden('#reload'));
    return;
  }
  if (['typing', 'clipboard', 'account', 'fullscreen', 'blocked storage'].includes(test)) {
    await page.locator('#reload:enabled').waitFor();
    assert.deepEqual(scripts, [first]);
    assert(await page.locator('#reload').evaluate(button =>
      button.getBoundingClientRect().right <= innerWidth && button.getBoundingClientRect().left >= 0));
    if (blocked) {
      await page.click('#reload');
      await page.locator('#join button').waitFor();
      assert.deepEqual(scripts, [first, next]);
      assert.equal(sockets.length, 2);
      return;
    }
    if (test === 'account') {
      await wake();
      await page.locator('#cover').waitFor({ state: 'hidden' });
      assert.equal(await page.inputValue('#account'), 'Unsent name');
      assert.deepEqual(scripts, [first]);
      await page.locator('#account').evaluate(input => { input.value = ''; });
    }
    if (test === 'fullscreen') {
      assert.equal(await page.evaluate(() => document.fullscreenElement?.id), 'screen');
      await page.evaluate(() => document.exitFullscreen());
    }
    await check(wake, 3);
  }
  assert.deepEqual(scripts, [first, next]);
  if (test === 'changing') assert(version >= 4, 'Fresh access check after reload');
  if (test === 'named') {
    await page.reload();
    await page.locator('#join button').waitFor();
    assert.equal(sockets.length, 2, 'A reload by hand stays at the chooser');
  }
}

// Restoring a tab can bring back the HTML alone or the old module as well.
async function chooser(browser) {
  const earlier = html.replace(/.*id="(?:startup|update)".*\n/g, '');
  assert(!/id="(?:reload|startup)"/.test(earlier));
  // Exercise the actual reply to a request for a script the door no longer has.
  const fallback = require('node:child_process').execFileSync('python3', ['-B', '-c',
    "import runpy, sys; sys.stdout.buffer.write(runpy.run_path(sys.argv[1])['earlier_page'](sys.argv[2]))",
    path.join(root, '../../../scripts/qoo-door'), next]);
  for (const test of ['restored', 'later poll', 'typed', 'focus', 'fullscreen', 'no storage',
    'old HTML', 'old twice', 'old without storage', 'plain']) {
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    let visits = 0, checks = 0, fetched = 0;
    const errors = [];
    page.on('pageerror', e => errors.push(e));
    if (['no storage', 'old without storage', 'plain'].includes(test)) {
      await page.addInitScript(() => {
        Object.defineProperty(window, 'sessionStorage', { get() { throw Error('Storage blocked'); } });
      });
    }
    await page.route('**/*', async route => {
      const at = new URL(route.request().url()).pathname;
      if (at === '/') {
        ++visits;
        if (visits > 2) return route.abort();
        const old = test.startsWith('old') && (visits === 1 || test === 'old twice');
        const body = test === 'plain' ? earlier :
          (old ? earlier : html).replace('./page.js', old || visits === 1 ? first : next);
        return route.fulfill({ contentType: 'text/html', body });
      }
      if (at === next) fetched++;
      if (at === first && test.startsWith('old')) {
        return route.fulfill({ contentType: 'text/javascript', body: fallback });
      }
      if (at === '/api/here') {
        ++checks;
        if (checks === 1) {
          if (test === 'typed') await page.evaluate(() => { document.querySelector('#name').value = 'Draft'; });
          if (test === 'focus') await page.evaluate(() => document.body.appendChild(document.createElement('input')).focus());
          if (test === 'fullscreen') await page.evaluate(() => document.body.requestFullscreen());
        }
        const later = test === 'later poll';
        const version = (checks === 1) === later ? first : next;
        const people = later && checks === 2 ? [{ name: 'Kim' }] : [];
        return route.fulfill({ json: { ok: true, people, page: version } });
      }
      const file = at === '/page.css' ? 'page.css' : 'page.js';
      return route.fulfill({ path: path.join(root, file) });
    });
    try {
      await page.goto('https://qoo.invalid/');
      if (['old twice', 'old without storage'].includes(test)) {
        const link = page.getByRole('link', { name: 'Open qoo again' });
        if (test === 'old twice') await page.waitForFunction(() => performance.getEntriesByType('navigation')[0].type === 'reload');
        await link.waitFor();
        assert.equal(await link.getAttribute('href'), '/');
        assert.equal(checks, 0);
      } else {
        await page.locator('#join button').waitFor();
        if (test === 'later poll') {
          await Promise.all([page.waitForResponse('**/api/here'),
            page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))]);
          await page.waitForFunction(() => document.getElementById('people').textContent.includes('Kim'));
          assert.equal(checks, 2);
        }
        if (test === 'typed') assert.equal(await page.inputValue('#name'), 'Draft');
        if (test !== 'old HTML' && test !== 'restored') assert.equal(fetched, 0, test);
      }
      assert.equal(visits, ['old HTML', 'old twice', 'restored'].includes(test) ? 2 : 1, test);
      assert.deepEqual(errors, [], test);
    } catch (error) { console.error(test); throw error; }
    finally { await page.close(); }
  }
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME, headless: true,
    args: ['--disable-background-networking', '--disable-sync', '--no-first-run'] });
  try {
    await chooser(browser);
    for (const test of ['named', 'changing', 'old gateway', 'same', 'wake', 'missing', 'missing viewer', 'viewer again', 'blocked storage',
      'slow viewer', 'leave while loading',
      'typing', 'clipboard', 'account', 'fullscreen', 'changed reader', 'removed', 'revoked',
      'admin', 'expired', 'stale HTML', 'hidden during update']) {
      const page = await browser.newPage(test === 'account' ?
        { hasTouch: true, isMobile: true, viewport: { width: 320, height: 660 } } : {});
      try { await renew(page, test); }
      catch (error) { console.error(test); throw error; }
      finally { await page.close(); }
    }
    console.log('PASS restored choosers, earlier HTML, page updates on restart, checked return, changed identity and deferred reloads');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
