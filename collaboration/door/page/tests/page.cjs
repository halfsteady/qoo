// Optional offline browser check. No listener, live gateway, desktop or accounts.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const path = require('node:path');

const mock = `
export default class RFB extends EventTarget {
  constructor(target, socket) {
    super();
    this.socket = socket;
    this.target = target;
    window.view = this;
    const canvas = document.createElement('canvas');
    target.append(canvas);
    // Like noVNC, keep a page-wide capture layer until window sees mouseup.
    // The canvas consumes its own mouseup without releasing that layer.
    canvas.addEventListener('mouseup', event => event.stopPropagation());
    canvas.addEventListener('mousedown', () => {
      const layer = document.createElement('div');
      layer.id = 'capture';
      layer.style.cssText = 'position:fixed; inset:0; z-index:10000';
      document.body.append(layer);
      window.addEventListener('mouseup', () => layer.remove(), { once: true });
    });
    socket.addEventListener('message', event => {
      if (typeof event.data === 'string') throw Error('Text reached RFB');
      this.dispatchEvent(new Event('connect'));
    });
    socket.onclose = () => this.dispatchEvent(new Event('disconnect'));
  }
  focus() {}
  keys = [];
  sendKey(...args) { this.keys.push(args); }
  disconnect() { this.socket.close(); }
}`;

// Test only invented text. Even on a developer's laptop this never uses the OS clipboard.
async function deviceClipboard(browser, serve) {
  const page = await browser.newPage({ hasTouch: true });
  page.setDefaultTimeout(3000);
  const sent = [], errors = [];
  let socket;
  page.on('pageerror', e => errors.push(e.name));
  await page.route('**/*', serve);
  await page.routeWebSocket('**/*', ws => {
    socket = ws;
    ws.onMessage(message => {
      if (!message.startsWith('here ')) sent.push(message);
    });
    ws.send(Buffer.from('ready'));
  });
  await page.addInitScript(() => {
    window.calls = [];
    Object.defineProperty(navigator, 'clipboard', { value: {
      readText() { calls.push('read'); return new Promise(resolve => window.readDone = resolve); },
      async write(items) {
        calls.push('write');
        const blob = await items[0].getType('text/plain');
        window.copied = await blob.text();
      }
    } });
  });
  const open = async protocol => {
    await page.goto(protocol + '://qoo.invalid');
    await page.click('#main');
    await page.waitForSelector('#state.live');
    await page.click('#clipboard');
  };
  const reply = data => socket.send(JSON.stringify(data));
  const calls = () => page.evaluate(() => calls);
  const paste = page.getByRole('button', { name: 'Paste from this device' });
  const copy = page.getByRole('button', { name: 'Copy to this device' });
  await page.clock.install();
  await open('http');
  assert(await page.isVisible('#outgoing') && await paste.isHidden());
  assert.match(await page.innerText('#transfer'), /HTTPS/);
  assert.deepEqual(await calls(), []);
  await open('https');
  assert(await page.isHidden('#outgoing'));
  // The expanded controls must outlast the dialog. Escape returns to
  // the button, even after the usual three-second collapse delay.
  await page.mouse.move(1, 1);
  await page.clock.fastForward(3100);
  await page.keyboard.press('Escape');
  await page.waitForSelector('#clipboard:focus');
  await page.keyboard.press('Shift+Tab');
  await page.waitForSelector('#typing:focus');
  for (const id of ['ArrowRight', 'ArrowDown', 'ArrowUp', 'ArrowLeft', 'Ctrl', 'Tab', 'Escape']) {
    await page.keyboard.press('Shift+Tab');
    const button = id === 'Ctrl' ? '#ctrl' : '[data-key=' + id + ']';
    await page.waitForSelector(button + ':focus-visible');
    if (id === 'Ctrl' || id === 'Tab') await page.keyboard.press('Enter');
  }
  assert.deepEqual(await page.evaluate(() => view.keys),
    [[0xffe3, 'ControlLeft', true], [0xff09, 'Tab'], [0xffe3, 'ControlLeft', false]]);
  await page.keyboard.press('Tab');
  await page.keyboard.press('Tab');
  await page.keyboard.press('Space');
  assert.equal(await page.getAttribute('#ctrl', 'aria-pressed'), 'true');
  await page.keyboard.press('Escape');
  assert.equal(await page.getAttribute('#ctrl', 'aria-pressed'), 'false');
  assert(await page.isHidden('#keys') && await page.isVisible('#clipboard:focus'));
  await page.keyboard.press('Escape');
  await page.waitForSelector('#handle:focus');
  await page.keyboard.press('Enter');
  await page.waitForSelector('#leave:focus');
  await page.press('#clipboard', 'Enter');
  await page.waitForSelector('#transfer');
  for (const [width, height] of [[1280, 800], [390, 844]]) {
    await page.setViewportSize({ width, height });
    assert(await paste.isVisible() && await copy.isVisible());
    assert(await page.evaluate(() => {
      const dialog = document.querySelector('#transfer');
      return dialog.scrollWidth <= dialog.clientWidth && dialog.scrollHeight <= dialog.clientHeight;
    }));
    if (process.env.QOO_PREVIEW) await page.screenshot({
      path: path.join(process.env.QOO_PREVIEW, 'clipboard-' + width + '.png')
    });
  }
  assert.deepEqual(await calls(), []);
  await page.evaluate(() => document.querySelector('#paste-device').click());
  assert.deepEqual(await calls(), [], 'A synthetic click never reads the clipboard');
  await paste.press('Enter');
  assert(await paste.isDisabled());
  await page.evaluate(() => readDone('one\n二🍵'));
  await page.getByText('Sending…').waitFor();
  await reply({ to: 'clip', ok: true });
  await page.getByText(/Sent. Paste/).waitFor();
  assert.equal(await page.inputValue('#outgoing'), '');
  await copy.tap();
  assert.deepEqual(await calls(), ['read', 'write'], 'The write starts in the gesture');
  assert(await copy.isDisabled() && await page.isDisabled('#get'));
  await reply({ to: 'copy', ok: true, text: 'Qoo 🍵' });
  await page.getByText('Copied to this device.').waitFor();
  assert.equal(await page.evaluate(() => copied), 'Qoo 🍵');
  assert.equal(await page.inputValue('#incoming'), '');
  await paste.tap();
  await page.evaluate(() => readDone('🙂'.repeat(262145)));
  await page.getByText('Send up to 262,144 characters at once.').waitFor();
  await copy.tap();
  await reply({ to: 'copy', ok: true, text: 'x'.repeat(262145) });
  await page.locator('#received-direct').filter({ hasText: 'Copy up to 262,144 characters at once.' }).waitFor();
  assert.equal(await page.evaluate(() => copied), 'Qoo 🍵');
  await paste.tap();
  await page.evaluate(() => readDone(''));
  await page.getByText(/clipboard is empty/).waitFor();
  await paste.tap();
  await page.keyboard.press('Escape');
  await page.click('#clipboard');
  await page.evaluate(() => readDone('discard this'));
  await copy.tap();
  await page.click('#done');
  await page.click('#clipboard');
  assert(await copy.isDisabled());
  await reply({ to: 'copy', ok: true, text: 'discard this too' });
  await page.waitForSelector('#get:enabled', { state: 'attached' });
  assert.equal(await page.evaluate(() => copied), 'Qoo 🍵');
  await copy.tap();
  await reply({ to: 'copy', ok: false, error: 'Screen locked.' });
  await page.getByText('Screen locked.').waitFor();
  assert.equal(await page.evaluate(() => copied), 'Qoo 🍵');
  await page.evaluate(() => {
    navigator.clipboard.readText = navigator.clipboard.write = () => Promise.reject(new Error());
  });
  await paste.tap();
  await page.waitForSelector('#outgoing');
  assert.match(await page.innerText('#transfer'), /browser/i);
  await copy.tap();
  await reply({ to: 'copy', ok: true, text: 'manual 🍵' });
  await page.waitForSelector('#incoming');
  assert.equal(await page.inputValue('#incoming'), 'manual 🍵');
  await page.click('#done');
  await page.evaluate(() => {
    delete navigator.clipboard.write;
    navigator.clipboard.writeText = async text => window.copied = text;
  });
  await page.click('#clipboard');
  await copy.press('Space');
  await reply({ to: 'copy', ok: true, text: 'plain' });
  await page.getByText('Copied to this device.').waitFor();
  assert.equal(await page.evaluate(() => copied), 'plain');
  await page.click('#done');
  await page.evaluate(() => { delete navigator.clipboard.writeText; });
  await page.click('#clipboard');
  assert(await copy.isHidden() && await page.isVisible('#get'));
  assert.match(await page.innerText('#manual-reason'), /copy/i);
  await page.evaluate(() => {
    navigator.clipboard.readText = () => new Promise(resolve => window.finish = resolve);
  });
  await paste.tap();
  await page.evaluate(() => {
    dispatchEvent(new Event('pagehide'));
    finish('no longer here');
  });
  await page.waitForSelector('#cover');
  assert(await page.isHidden('#transfer'));
  assert.deepEqual(sent, ['clip one\n二🍵', 'copy', 'copy', 'copy', 'copy', 'copy', 'copy']);
  assert.deepEqual(errors, []);
  await page.close();
}

async function run(page, phone) {
  const base = 'https://qoo.invalid';
  const failures = [];
  const sockets = [];
  const frames = [];
  let main;
  let people = [
    { name: 'Jo', color: '#72d8ff', admin: true, desktop: 'Main' },
    { name: 'Bea', color: '#ffb878', desktop: 'Studio' },
    { name: 'Pip', color: '#83edd0', agent: true, desktop: 'Studio' }
  ];
  page.setDefaultTimeout(4000);
  page.on('pageerror', err => failures.push(err.message));
  const loopback = ['http://localhost', 'http://127.0.0.1', 'http://[::1]'];
  const serve = route => {
    const url = new URL(route.request().url());
    if (url.origin === base || url.origin === 'http://qoo.invalid' || loopback.includes(url.origin)) {
      if (['/', '/page.js', '/page.css'].includes(url.pathname)) {
        return route.fulfill({ path: path.join(__dirname, '..', url.pathname === '/' ? 'index.html' : url.pathname) });
      }
      if (url.pathname === '/api/here') {
        if (people === null) return route.fulfill({ status: 503 });
        return route.fulfill({ json: { ok: true, main, people, desktops: ['Main', 'Studio'] } });
      }
      if (url.pathname === '/novnc/core/rfb.js') {
        return route.fulfill({ contentType: 'text/javascript', body: mock });
      }
    }
    failures.push(url.href);
    return route.abort();
  };
  // Even when the stylesheet is still on its way, the page says why we are waiting.
  const slow = await page.context().browser().newPage();
  await slow.route('**/*', serve);
  let ready;
  const waiting = new Promise(resolve => { ready = resolve; });
  await slow.route('**/page.css', async route => { await waiting; await route.fallback(); });
  await slow.goto(base, { waitUntil: 'commit' });
  try {
    await slow.waitForSelector('#opening', { timeout: 3000 });
    await slow.waitForFunction(() => performance.getEntriesByName('first-contentful-paint').length,
      null, { timeout: 3000 });
    assert.equal(await slow.innerText('#opening'), 'Opening qoo…');
  } finally { ready(); }
  await slow.waitForSelector('#main');
  assert(await slow.isHidden('#opening'));
  await slow.close();
  const local = await page.context().browser().newPage();
  await local.route('**/*', serve);
  await local.routeWebSocket('**/*', ws => ws.send(Buffer.from('ready')));
  for (const origin of [...loopback, base]) {
    await local.goto(origin);
    await local.waitForSelector('#main');
    await local.evaluate(() => dispatchEvent(new Event('offline')));
    await local.click('#main'); // an explicit choice can always try
    await local.waitForSelector('#state.live');
    await local.evaluate(() => dispatchEvent(new Event('offline')));
    assert.equal(await local.isVisible('#cover'), origin === base);
  }
  await local.close();
  await deviceClipboard(page.context().browser(), serve);
  const connect = ws => {
    sockets.push(ws);
    const index = sockets.length - 1;
    ws.onMessage(data => {
      if (!data.startsWith('here ')) frames.push([index, data]);
      else ws.send(JSON.stringify({ to: 'here', id: data.slice(5), ok: true, screen: 'own', visit: 'one' }));
    });
    if (sockets.length === 1) ws.close({ code: 1013, reason: 'Too many screens <b>now</b>' });
    else if (sockets.length !== 2) ws.send(Buffer.from('ready'));
  };
  for (const client of [page, phone]) {
    await client.route('**/*', serve);
    await client.routeWebSocket('**/*', connect);
  }
  const visit = async () => {
    await page.goto(base);
    await page.waitForFunction(() => !document.querySelector('#list-status').textContent.startsWith('Checking'));
  };
  const visible = selector => page.locator(selector).waitFor();
  const click = selector => page.locator(selector).click();
  const ax = await page.context().newCDPSession(page);
  const checkDescription = async message => {
    const expected = await page.innerText('#note');
    const { nodes } = await ax.send('Accessibility.getFullAXTree');
    const field = nodes.find(n => n.role.value === 'textbox' && n.name?.value === 'Your name');
    assert.equal(field?.description?.value, message ? await page.innerText(message) + ' ' + expected : expected);
  };
  await visit();
  await visible('#main'); // Older gateways omit the flag.
  assert.equal(await page.innerText('#main'), 'Join the main screen');
  assert.equal(await page.getAttribute('#main use', 'href'), '#monitor');
  assert(await page.isHidden('#admin-note'));
  assert.match(await page.innerText('#intro'), /Apps run on the host.*Others may see.*closing a window affects everyone.*zoom independently.*Join the main screen/);
  assert.equal(await page.innerText('#join button'), 'Open my view');
  assert.match(await page.innerText('#note'), /same screen with the same permissions/);
  await checkDescription(); // Empty, before any input.
  assert(await page.evaluate(() => {
    const box = selector => document.querySelector(selector).getBoundingClientRect();
    return box('#name').bottom <= box('#note').top && box('#note').bottom <= box('#join button').top;
  }));
  assert.equal(await page.locator('#people li').count(), 3);
  await visible('#desktop-help');
  assert.deepEqual(await page.locator('.badge').allTextContents(), ['admin', 'agent']);
  for (const [width, height] of [[1280, 800], [740, 640], [390, 844], [320, 660]]) {
    await page.setViewportSize({ width, height });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    if (process.env.QOO_PREVIEW) {
      const height = await page.evaluate(() => document.documentElement.scrollHeight);
      await page.setViewportSize({ width, height });
      await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-' + width + '.png') });
    }
  }
  await click('#theme');
  assert.equal(await page.getAttribute('html', 'data-theme'), 'dark');
  if (process.env.QOO_PREVIEW) {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-dark.png') });
  }
  people = [{ name: '<svg onload=alert(1)>', color: 'invalid', desktop: '<img src=no>' },
    { name: 'x'.repeat(40), color: '#345abc', agent: true, desktop: 'Y'.repeat(80) },
    { name: 'Zoë Park', desktop: null }];
  await page.setViewportSize({ width: 320, height: 660 });
  // The last submitted form value alone is not evidence of a connection.
  await page.evaluate(() => localStorage.setItem('qoo.name', 'Zoë Park'));
  await visit();
  await visible('#name-warning');
  await visible('#note');
  await checkDescription('#name-warning');
  assert(await page.isHidden('#name-return'));
  assert.equal(await page.locator('#people img,#people svg[onload]').count(), 0);
  assert.equal(await page.locator('.who').first().innerText(), people[0].name);
  assert(await page.evaluate(() => document.querySelector('#people').scrollWidth <= document.querySelector('#people').clientWidth));
  assert.equal(await page.locator('.place').last().textContent(), '');
  assert.equal(await page.locator('.place').last().locator('svg').count(), 0);
  // The manual name can start loading the viewer, without sending the name or joining.
  await page.route('**/novnc/test.js', route => route.fulfill({ contentType: 'text/javascript', body: '' }));
  await page.evaluate(() => {
    const link = document.createElement('link');
    link.rel = 'modulepreload';
    link.href = '/novnc/test.js';
    document.getElementById('viewer-files').content.append(link);
  });
  const loads = [];
  page.on('request', request => {
    if (request.url().includes('/novnc/')) loads.push(request.url());
  });
  await page.evaluate(() => {
    Object.defineProperty(navigator, 'connection', { configurable: true, value: { saveData: true } });
  });
  await page.fill('#name', 'Draft');
  // A browser without the connection API can also start loading as we type.
  await page.evaluate(() => { Object.defineProperty(navigator, 'connection', { value: undefined }); });
  await page.fill('#name', '   ');
  assert.deepEqual(loads, []);
  const loading = Promise.all(['core/rfb.js', 'test.js'].map(file =>
    page.waitForRequest('**/novnc/' + file, { timeout: 2000 })));
  await page.fill('#name', '  Zoe\u0308   Park ');
  await loading;
  assert.equal(await page.evaluate(() => localStorage.getItem('qoo.name')), 'Zoë Park');
  await page.evaluate(() => { delete navigator.connection; });
  assert.deepEqual(loads.sort(), [base + '/novnc/core/rfb.js', base + '/novnc/test.js']);
  await visible('#name-warning');
  assert.equal(sockets.length, 0);
  const roster = people;
  people = [{ name: 'Bea', desktop: null }];
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.locator('#desktop-help').waitFor({ state: 'hidden' });
  assert.equal(await page.locator('.who').innerText(), 'Bea');
  people = [];
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await visible('#list-status');
  assert(await page.isHidden('#desktop-help'));
  assert(await page.isHidden('#name-warning'));
  people = roster;
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await visible('#name-warning');
  await visible('#desktop-help');
  await page.fill('#name', 'Zoë Parks');
  assert(await page.isHidden('#name-warning'));
  await checkDescription(); // Unique.
  for (const value of ['   ', 'a'.repeat(40), '🐚'.repeat(10), 'x\u200by',
    ...Array.from('|,="\\', symbol => 'x' + symbol + 'y')]) {
    await page.fill('#name', value);
    await visible('#name-error');
    await checkDescription('#name-error');
    assert(await page.evaluate(() => getComputedStyle(document.getElementById('name')).borderTopColor ===
      getComputedStyle(document.getElementById('name-error')).color));
    await click('#join button');
    assert.equal(sockets.length, 0);
  }
  for (const value of ['a'.repeat(39), 'e\u0301'.repeat(19) + 'x']) {
    await page.fill('#name', value);
    assert(await page.isHidden('#name-error'));
  }
  const name = 'Zoë + / & 🐚';
  await page.fill('#name', '  ' + name.normalize('NFD').replaceAll(' ', '   ') + ' ');
  await click('#join button');
  await visible('#lost');
  assert.equal(await page.innerText('#reason'), 'Too many screens <b>now</b>');
  assert.equal(await page.evaluate(() => localStorage.getItem('qoo.lastConnectedName')), null);
  assert.equal(await page.locator('#reason b,canvas').count(), 0);
  const url = new URL(sockets[0].url());
  assert.equal(url.origin + url.pathname, 'wss://qoo.invalid/ws');
  assert.deepEqual(Object.fromEntries(url.searchParams), { screen: 'own', name, width: '320', height: '660', scale: '1' });
  await click('#retry');
  await visible('#display canvas');
  await page.setViewportSize({ width: 400, height: 680 });
  await page.waitForTimeout(450);
  assert.deepEqual(frames, []);
  assert.equal(await page.evaluate(() => localStorage.getItem('qoo.lastConnectedName')), null);
  sockets[1].send(Buffer.from('ready'));
  await visible('#state.live');
  await visible('#feedback');
  assert.match(await page.innerText('#feedback'), /Tap Apps or the grid/);
  await visible('#touch');
  await visible('#clipboard');
  assert(await page.evaluate(() => view.scaleViewport && !view.resizeSession && view.socket.protocol === 'binary'));
  await page.waitForTimeout(450);
  assert.deepEqual(frames, [[1, 'size 400x680@1']]);
  for (const width of [440, 460, 480]) await page.setViewportSize({ width, height: 701 });
  await page.waitForTimeout(100);
  assert.equal(frames.length, 1);
  await page.waitForTimeout(350);
  assert.deepEqual(frames, [[1, 'size 400x680@1'], [1, 'size 480x701@1']]);
  await page.setViewportSize({ width: 500, height: 702 });
  await page.setViewportSize({ width: 480, height: 701 });
  await page.waitForTimeout(450);
  assert.equal(frames.length, 2);
  await page.setViewportSize({ width: 560, height: 710 });
  await page.evaluate(() => { window.old = view; });
  await sockets[1].close({ code: 1000 });
  await visible('#lost');
  assert.equal(await page.locator('canvas').count(), 0);
  assert.equal(sockets.length, 2);
  // The gateway can still list our own screen after the viewer has gone.
  people = [{ name, desktop: 'Main' }, { name: 'Bea', desktop: null }];
  await click('#back');
  await visible('#name-return');
  await checkDescription('#name-return');
  await ax.detach();
  assert(await page.isHidden('#name-warning'));
  await click('#main');
  await visible('#state.live');
  assert.equal(sockets[2].url(), 'wss://qoo.invalid/ws?screen=main');
  await visible('#touch');
  await visible('#clipboard');
  await page.setViewportSize({ width: 700, height: 540 });
  await page.evaluate(() => {
    old.target.append(document.createElement('canvas'));
    old.dispatchEvent(new Event('disconnect'));
  });
  assert.equal(await page.locator('canvas').count(), 1);
  await page.mouse.move(1, 1);
  await visible('#handle');
  await visible('#quick');
  await visible('#quick-clipboard');
  assert.equal(frames.length, 2, 'No stale or main-screen resizes');
  await click('#handle');
  if (await page.evaluate(() => document.fullscreenEnabled)) {
    assert.equal(await page.getAttribute('#full', 'aria-label'), 'Full screen in this browser');
    await click('#full');
    await page.waitForFunction(() => document.fullscreenElement?.id === 'screen');
    await visible('#full[title="Exit full screen in this browser"]');
    await click('#full');
    await page.waitForFunction(() => !document.fullscreenElement);
  }
  await click('#leave');
  await visible('#lobby');
  assert.equal(await page.locator('canvas').count(), 0);
  await visit();
  assert.equal(await page.inputValue('#name'), name);
  await visible('#name-return');
  assert(await page.isHidden('#name-warning'));
  await page.fill('#name', 'Bea');
  await visible('#name-warning');
  assert(await page.isHidden('#name-return'));
  await page.fill('#name', '  ' + name.normalize('NFD') + '  ');
  await visible('#name-return');
  assert(await page.isHidden('#name-warning'));
  assert.equal(sockets.length, 3, 'A listed name never triggers an automatic connection');
  people = [];
  main = false;
  await visit();
  assert(await page.isHidden('#name-warning'));
  assert(await page.isHidden('#name-return'));
  assert(await page.isHidden('#main'));
  assert.doesNotMatch(await page.innerText('#intro'), /main screen/);
  main = true;
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await visible('#main');
  main = false;
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.locator('#main').waitFor({ state: 'hidden' });
  assert.match(await page.innerText('#list-status'), /Nobody/);
  assert.equal(await page.inputValue('#name'), name);
  await displayDensity(page.context().browser(), base, serve);
  await highRes(page.context().browser(), base, serve);
  people = null;
  await visit();
  assert.match(await page.innerText('#list-status'), /unavailable/);
  await signIn(page, base, name);
  await phoneBack(page, base);
  await page.close();
  page = phone;
  page.setDefaultTimeout(4000);
  page.on('pageerror', err => failures.push(err.message));
  await page.addInitScript(() => {
    Object.defineProperty(window, 'localStorage', { get() { throw new Error('Blocked storage'); } });
    // Model a keyboard that covers the layout instead of resizing it.
    const viewport = new EventTarget();
    let size = {};
    Object.defineProperties(viewport, {
      height: { get: () => size.height ?? innerHeight },
      offsetTop: { get: () => size.top ?? 0 },
      scale: { get: () => size.scale ?? 1 }
    });
    Object.defineProperty(window, 'visualViewport', { value: viewport });
    window.setView = next => {
      const type = next.height === size.height ? 'scroll' : 'resize';
      size = next;
      viewport.dispatchEvent(new Event(type));
    };
    window.scrolls = [];
    const scroll = window.scrollTo.bind(window);
    window.scrollTo = (...args) => { scrolls.push(args); scroll(...args); };
  });
  await page.emulateMedia({ colorScheme: 'dark' });
  people = [{ name, desktop: 'Main' }];
  await visit();
  assert.equal(await page.getAttribute('html', 'data-theme'), 'dark');
  await page.fill('#name', name);
  await visible('#name-warning');
  assert(await page.isHidden('#name-return'));
  const limit = '🐚'.repeat(9) + 'abc';
  await page.fill('#name', limit);
  await click('#join button');
  await visible('#state.live');
  assert.equal(new URL(sockets.at(-1).url()).searchParams.get('name'), limit);
  assert.equal(new URL(sockets.at(-1).url()).searchParams.get('scale'), '2');
  assert.equal(await page.innerText('#state'), 'My view');
  await visible('#feedback');
  assert.match(await page.innerText('#feedback'), /Tap Apps or the grid.*Undo fit.*Apps → Mine/);
  const checkTip = () => page.evaluate(() => {
    const tip = document.querySelector('#feedback').getBoundingClientRect();
    const top = document.querySelector('#keys').hidden ? '#bar' : '#keys';
    const below = document.elementFromPoint(tip.left + tip.width / 2, tip.top + tip.height / 2);
    return tip.height > 0 && tip.bottom <= document.querySelector(top).getBoundingClientRect().top &&
      document.getElementById('display').contains(below);
  });
  assert(await checkTip());
  assert(await page.isHidden('#shared'));
  await visible('#touch');
  await page.setViewportSize({ width: 320, height: 660 });
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  const checkBar = singleRow => page.evaluate(singleRow => {
    const bar = document.querySelector('#bar').getBoundingClientRect();
    const controls = [...document.querySelectorAll('#bar > :not([hidden])')];
    return bar.width > 0 && bar.left >= 6 && bar.right <= innerWidth - 6 && bar.top >= 0 && bar.bottom <= innerHeight &&
      controls.every(el => {
        const box = el.getBoundingClientRect();
        const target = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
        return box.left >= bar.left && box.right <= bar.right && el.scrollWidth <= el.clientWidth &&
          el.contains(target) && (el.id === 'state' || box.height >= 42) &&
          (!singleRow || Math.abs(box.top + box.bottom - bar.top - bar.bottom) < 1);
      });
  }, singleRow);
  assert(await checkBar(true), 'The 320px toolbar fits on one row');
  if (process.env.QOO_PREVIEW) {
    await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-touch.png'), scale: 'css' });
  }
  const larger = await page.addStyleTag({ content: '#bar button { font-size: 22px }' });
  assert(await checkBar(false), 'Larger labels can wrap onto another row without clipping');
  if (process.env.QOO_PREVIEW) {
    await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-large.png'), scale: 'css' });
  }
  await larger.evaluate(el => el.remove());
  await visible('#quick');
  await visible('#quick-clipboard');
  await page.tap('#quick-clipboard');
  await visible('#transfer');
  assert(await page.isDisabled('#send'));
  await page.tap('#done');
  await page.tap('#quick');
  assert(await page.evaluate(() => document.activeElement.id === 'typing'));
  assert.match(await page.innerText('#feedback'), /Select a text field in the remote app, then choose Type/);
  assert(await checkTip());
  await keyboardViewport(page, frames);
  const beforeTyping = frames.length;
  const paste = () => page.evaluate(() => {
    const field = document.querySelector('#typing');
    const clipboardData = new DataTransfer();
    clipboardData.setData('text/plain', 'discard this sample');
    const accepted = field.dispatchEvent(new ClipboardEvent('paste', { clipboardData, cancelable: true }));
    return !accepted && document.activeElement === field && !document.body.innerText.includes('discard this sample');
  });
  await page.keyboard.insertText('Hi! é ß € 中文 🙂');
  assert(await page.isHidden('#feedback'), 'The first text clears the Type tip');
  assert(await paste());
  assert.equal(await page.innerText('#feedback'), 'Use Clipboard to send text, then paste in the remote app.');
  await page.keyboard.press('Backspace');
  await page.keyboard.press('Enter');
  const joined = 'e\u0301🧑‍💻';
  await page.evaluate(value => {
    const field = document.querySelector('#typing');
    const input = (inputType, data, isComposing) =>
      field.dispatchEvent(new InputEvent('input', { inputType, data, isComposing }));
    input('insertFromPaste', 'ignore');
    input('insertCompositionText', 'e', true);
    field.dispatchEvent(new CompositionEvent('compositionend', { data: value }));
    input('insertText', value);
    field.blur();
  }, joined);
  assert.equal(await page.inputValue('#typing'), '');
  assert.deepEqual(await page.evaluate(() => view.keys), []);
  await page.tap('#typing');
  await visible('#keys');
  assert.match(await page.innerText('#feedback'), /Use Clipboard/, 'The first-focus tip only appears once');
  const control = down => [0xffe3, 'ControlLeft', down];
  const tapKey = async selector => {
    await page.tap(selector);
    assert(await page.evaluate(() => document.activeElement.id === 'typing'));
  };
  await tapKey('#ctrl');
  assert.equal(await page.getAttribute('#ctrl', 'aria-pressed'), 'true');
  assert.deepEqual(await page.evaluate(() => view.keys), []);
  await page.keyboard.insertText('c');
  assert.equal(await page.getAttribute('#ctrl', 'aria-pressed'), 'false');
  await page.keyboard.insertText('é');
  await tapKey('#ctrl');
  await tapKey('#ctrl');
  await tapKey('[data-key=Escape]');
  await tapKey('[data-key=Tab]');
  await tapKey('#ctrl');
  for (const direction of ['Left', 'Up', 'Right', 'Down']) await tapKey('[data-key=Arrow' + direction + ']');
  await tapKey('#ctrl');
  await page.keyboard.press('Enter');
  assert.deepEqual(await page.evaluate(() => view.keys), [
    control(true), [99, undefined], control(false), [0xff1b, 'Escape'], [0xff09, 'Tab'],
    control(true), [0xff51, 'ArrowLeft'], control(false), [0xff52, 'ArrowUp'],
    [0xff53, 'ArrowRight'], [0xff54, 'ArrowDown'], control(true), [0xff0d, 'Enter'], control(false)
  ]);
  await tapKey('#ctrl');
  const reply = data => sockets[3].send(JSON.stringify(data));
  await page.tap('#clipboard');
  await page.click('#by-hand summary');
  await visible('#transfer');
  assert(await page.isHidden('#keys'));
  assert.equal(await page.getAttribute('#ctrl', 'aria-pressed'), 'false');
  await page.tap('#get');
  assert(await page.isDisabled('#get'));
  assert(await page.isDisabled('#send'));
  await page.fill('#outgoing', ' ');
  assert(await page.isEnabled('#send'));
  await page.fill('#outgoing', '');
  assert(await page.isDisabled('#send'));
  await page.fill('#outgoing', 'one\n二');
  for (const top of [0, 80]) {
    await page.evaluate(top => setView({ height: 300, top }), top);
    assert(await page.evaluate(top => {
      const dialog = document.querySelector('#transfer').getBoundingClientRect();
      const field = document.querySelector('#outgoing').getBoundingClientRect();
      return dialog.top >= top && dialog.bottom <= top + 300 &&
        field.top >= dialog.top && field.bottom <= dialog.bottom;
    }, top), 'Manual transfer stays in sight above a panning keyboard');
  }
  await page.tap('#send');
  await page.evaluate(() => setView({}));
  await visible('text=Sending…');
  await page.fill('#outgoing', '');
  await reply({ to: 'clip', ok: true });
  await visible('text=/Sent. Paste/');
  assert(await page.isDisabled('#send'));
  assert(await page.isDisabled('#get'));
  await reply({ to: 'copy', ok: true, text: '<b>two</b>🍵' });
  await visible('#incoming');
  assert(await page.evaluate(() => {
    const field = document.querySelector('#incoming');
    return field.value === '<b>two</b>🍵' && field.readOnly && !field.selectionStart && field.selectionEnd === field.value.length;
  }));
  if (process.env.QOO_PREVIEW) await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-clipboard.png') });
  await page.tap('#get');
  await page.tap('#done');
  await page.tap('#clipboard');
  await page.click('#by-hand summary');
  assert(await page.isDisabled('#get'));
  await reply({ to: 'copy', ok: true, text: 'late text' });
  await visible('#get:enabled');
  for (const id of ['#outgoing', '#incoming']) assert.equal(await page.inputValue(id), '');
  await page.tap('#get');
  await reply({ to: 'copy', ok: false, error: 'what was copied is not there any more' });
  await visible('text=what was copied is not there any more');
  await page.fill('#outgoing', '🙂'.repeat(262145));
  await page.tap('#send');
  await visible('text=/Send up to/');
  await page.keyboard.press('Escape');
  await page.locator('#transfer').waitFor({ state: 'hidden' });
  assert.equal(await page.inputValue('#outgoing'), '');
  await reply({ to: 'type', ok: false, error: 'nothing they do counts now' });
  await visible('text=nothing they do counts now');
  await page.tap('#typing');
  assert(await paste());
  assert.equal(await page.innerText('#feedback'), 'nothing they do counts now');
  const edits = frames.slice(beforeTyping).map(([, data]) => data).filter(data => !data.startsWith('size '));
  assert.deepEqual(edits, [
    'type Hi! é ß € 中文 🙂', 'type \b', 'type \n', 'type ' + joined, 'type é', 'copy', 'clip one\n二', 'copy', 'copy']);
  main = true;
  await click('#leave');
  await visible('#main');
  await click('#main');
  await visible('#state.live');
  await visible('#clipboard');
  const mainStart = frames.length;
  const mainReply = data => sockets.at(-1).send(JSON.stringify(data));
  assert.equal(await page.innerText('#state'), 'Main, shared');
  assert(await page.isHidden('#feedback'));
  await page.mouse.move(1, 1);
  await visible('#shared');
  assert.equal(await page.innerText('#shared'), 'Main, shared');
  await page.tap('#quick-clipboard');
  await page.click('#by-hand summary');
  await page.fill('#outgoing', 'one\n二');
  await page.tap('#send');
  await mainReply({ to: 'clip', ok: true });
  await visible('text=Sent. Paste in the remote app.');
  await page.tap('#get');
  await mainReply({ to: 'copy', ok: true, text: 'from main 🍵' });
  await visible('#incoming');
  assert.equal(await page.inputValue('#incoming'), 'from main 🍵');
  await page.tap('#done');
  await page.tap('#quick');
  assert(await paste());
  assert.match(await page.innerText('#feedback'), /Use Clipboard/);
  for (const [width, height] of [[915, 206], [1280, 390]]) {
    await page.setViewportSize({ width, height });
    assert(await page.evaluate(() => {
      const rect = id => document.getElementById(id).getBoundingClientRect();
      return rect('keys').right <= rect('bar').left && rect('bar').right <= innerWidth &&
        rect('display').bottom < Math.min(rect('keys').top, rect('bar').top);
    }), 'Type fits beside the keys, below the picture');
    await page.tap('#clipboard'); // losing focus must not move the button before click
    await visible('#transfer');
    await page.tap('#done');
    await page.tap('#typing');
  }
  await tapKey('#ctrl');
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 420 });
    assert(await page.evaluate(() => ['keys', 'bar', 'state'].every(id => {
      const box = document.getElementById(id).getBoundingClientRect();
      return box.left >= 0 && box.right <= innerWidth && box.top >= 0 && box.bottom <= innerHeight;
    }) && getComputedStyle(document.getElementById('state')).fontSize !== '0px'));
    if (process.env.QOO_PREVIEW) await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-keys-' + width + '.png') });
  }
  await tapKey('#ctrl');
  await page.keyboard.insertText('Hi! é 中文 🙂');
  await page.keyboard.press('Backspace');
  await page.keyboard.press('Enter');
  await tapKey('#ctrl');
  await page.keyboard.insertText('c');
  await tapKey('[data-key=Escape]');
  await tapKey('[data-key=Tab]');
  await tapKey('[data-key=ArrowRight]');
  assert.deepEqual(await page.evaluate(() => view.keys), [
    control(true), [99, undefined], control(false), [0xff1b, 'Escape'], [0xff09, 'Tab'], [0xff53, 'ArrowRight']
  ]);
  await mainReply({ to: 'type', ok: false, error: 'Choose a window.' });
  await visible('text=Choose a window.');
  await tapKey('#ctrl');
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide')));
  assert.equal(await page.getAttribute('#ctrl', 'aria-pressed'), 'false');
  await visible('#cover');
  assert.deepEqual(frames.slice(mainStart).filter(([, data]) => data !== 'typing'), [
    [4, 'clip one\n二'], [4, 'copy'], [4, 'type Hi! é 中文 🙂'], [4, 'type \b'], [4, 'type \n']
  ], 'Main accepts clipboard and committed edits without away or size');
  await page.tap('#cancel');
  await visible('#lobby');
  assert.equal(await page.locator('canvas').count(), 0);
  await visible('#main');
  await page.tap('#main');
  await visible('#state.live');
  await sockets.at(-1).close({ code: 1012 });
  await visible('#retry:enabled');
  assert.equal(await page.innerText('#retry'), 'Resume main screen');
  await adminPhone(page, base, sockets, frames);
  assert.deepEqual(failures, []);
  console.log('PASS layouts, presence, returning names, name descriptions, keyboard focus, approval announcements, sign-in, approval, removal, main availability, names, refusal, reconnect, wake checks, away, connection replacement, stream restart, drag release, resize, display density, keyboard viewport, Unicode, clipboard, touch typing, extra keys, shared labels, first-use tips, late events, controls and cleanup');
}

async function adminPhone(page, base, sockets, frames) {
  const you = { login: 'alex@example.com', name: 'Alex', color: '#2eb79c', state: 'in', owner: true, admin: true };
  const people = [{ name: 'Sam', color: '#ffb878', desktop: 'Studio', admin: true },
    { name: 'Jo', color: '#72d8ff', desktop: 'Main' }];
  await page.route('**/api/here', route => route.fulfill({ json: { ok: true, signin: true, main: true, you, people } }));
  const preview = async name => {
    if (process.env.QOO_PREVIEW) await page.screenshot({
      path: path.join(process.env.QOO_PREVIEW, 'qoo-admin-' + name + '.png'), scale: 'css', fullPage: true
    });
  };
  await page.setViewportSize({ width: 1050, height: 800 });
  await page.goto(base);
  await page.locator('#admin-note').waitFor();
  await preview('chooser');
  await page.tap('#main');
  await page.locator('#state.live').waitFor();
  assert.equal(await page.innerText('#state'), 'Admin · main screen');
  await page.mouse.move(1, 1);
  await page.locator('#shared').waitFor();
  assert.equal(await page.innerText('#shared'), 'Admin · main screen');
  const checkToolbar = async (id, label, buttons) => {
    assert.equal(await page.innerText(label), 'Admin');
    assert(await page.evaluate(({ id, label, buttons }) => {
      const bar = document.querySelector(id).getBoundingClientRect();
      return getComputedStyle(document.querySelector(label)).color === 'rgb(245, 196, 97)' &&
        bar.left >= 6 && bar.right <= innerWidth - 6 && bar.bottom <= innerHeight && bar.height < 70 &&
        [label, ...buttons].every(selector => {
          const el = document.querySelector(selector);
          const box = el.getBoundingClientRect();
          return box.width >= 40 && (selector === label || box.height >= 38) && box.left >= bar.left && box.right <= bar.right &&
            el.scrollWidth <= el.clientWidth && el.contains(document.elementFromPoint(
              box.left + box.width / 2, box.top + box.height / 2));
        });
    }, { id, label, buttons }), id + ' fits at ' + page.viewportSize().width);
  };
  const widths = [320, 360, 361, 375, 390];
  for (const width of widths) {
    await page.setViewportSize({ width, height: 420 });
    await checkToolbar('#compact', '#shared', ['#quick', '#quick-clipboard', '#handle']);
  }
  await preview('compact');
  const start = frames.length;
  const reply = data => sockets.at(-1).send(JSON.stringify(data));
  await page.tap('#quick-clipboard');
  await page.click('#by-hand summary');
  await page.fill('#outgoing', 'sample');
  await page.tap('#send');
  await reply({ to: 'clip', ok: false, error: 'Locked for sending.' });
  await page.locator('#sent:text-is("Locked for sending.")').waitFor();
  await page.tap('#get');
  await reply({ to: 'copy', ok: false, error: 'Locked for copying.' });
  await page.locator('#received:text-is("Locked for copying.")').waitFor();
  assert(await page.isHidden('#incoming'));
  await page.tap('#done');
  await page.tap('#handle');
  await page.setViewportSize({ width: 320, height: 420 });
  await checkToolbar('#bar', '#state', ['#touch', '#clipboard', '#full', '#leave']);
  await preview('expanded');
  await page.tap('#typing');
  for (const width of widths) {
    await page.setViewportSize({ width, height: 420 });
    await checkToolbar('#bar', '#state', ['#touch', '#clipboard', '#full', '#leave']);
    if (width === 320) await preview('narrow');
  }
  await preview('phone');
  await page.keyboard.insertText('à文');
  await page.tap('#clipboard');
  await page.click('#by-hand summary');
  await page.tap('#get');
  await reply({ to: 'copy', ok: true, text: 'unlocked' });
  await page.locator('#incoming').waitFor();
  assert.equal(await page.inputValue('#incoming'), 'unlocked');
  assert.deepEqual(frames.slice(start).map(([, data]) => data), ['clip sample', 'copy', 'type à文', 'copy']);
}

async function displayDensity(browser, base, serve) {
  const page = await browser.newPage({ viewport: { width: 390, height: 750 }, deviceScaleFactor: 2.625 });
  page.setDefaultTimeout(4000);
  const frames = [], urls = [], errors = [];
  let homeHint = false;
  page.on('pageerror', err => errors.push(err.message));
  await page.route('**/*', serve);
  await page.routeWebSocket('**/*', ws => {
    urls.push(new URL(ws.url()));
    ws.onMessage(data => {
      if (!data.startsWith('here ')) frames.push(data);
      else ws.send(JSON.stringify({ to: 'here', id: data.slice(5), ok: true, screen: 'own', visit: 'one', homeHint }));
    });
    ws.send(Buffer.from('ready'));
  });
  await page.addInitScript(() => {
    const match = window.matchMedia.bind(window);
    window.matchMedia = media => {
      const query = match(media);
      if (media.includes('resolution')) window.watched = query;
      return query;
    };
  });
  const cdp = await page.context().newCDPSession(page);
  const metrics = (deviceScaleFactor, width = 390) => cdp.send('Emulation.setDeviceMetricsOverride',
    { deviceScaleFactor, width, height: 750, mobile: false });
  await page.goto(base);
  await page.fill('#name', 'Alex');
  await page.click('#join button');
  await page.locator('#state.live').waitFor();
  assert.deepEqual(Object.fromEntries(urls[0].searchParams), {
    screen: 'own', name: 'Alex', width: '390', height: '750', scale: '2.625'
  });
  // A much larger framebuffer must not change the requested CSS geometry.
  await page.evaluate(() => {
    const canvas = document.querySelector('canvas');
    canvas.width = 1170;
    canvas.height = 2250;
  });
  await page.waitForTimeout(450);
  assert.deepEqual(frames, []);
  // DevTools changes the ratio but can omit the media query change event.
  const notify = () => page.evaluate(() => watched.dispatchEvent(new Event('change')));
  await metrics(3);
  await notify();
  await page.waitForTimeout(450);
  assert.deepEqual(frames, ['size 390x750@3']);
  assert.equal(await page.evaluate(() => watched.media), '(resolution: 3dppx)');
  await metrics(2.625, 440);
  await notify();
  await page.waitForTimeout(450);
  assert.deepEqual(frames, ['size 390x750@3', 'size 440x750@2.625']);
  await metrics(1, 440);
  await page.waitForTimeout(2500);
  assert.deepEqual(frames, ['size 390x750@3', 'size 440x750@2.625', 'size 440x750@1']);
  await page.setViewportSize({ width: 1024, height: 750 });
  await page.locator('#feedback').filter({ hasText: 'choose Apps → Mine' }).waitFor();
  if (await page.isVisible('#handle')) await page.click('#handle');
  assert.equal(await page.innerText('#leave'), 'Leave screen');
  assert.match(await page.getAttribute('#leave', 'title'), /Shared apps stay open/);
  if (process.env.QOO_PREVIEW) await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-wide.png'), scale: 'css' });
  await page.click('#leave');
  assert(await page.evaluate(() => watched.onchange === null));
  // A fresh Home already shows how to start. Resizing must not add a second hint.
  homeHint = true;
  await page.evaluate(() => localStorage.clear());
  await metrics(1);
  await page.goto(base);
  await page.fill('#name', 'Alex');
  await page.click('#join button');
  await page.locator('#state.live').waitFor();
  await metrics(1, 1024);
  await page.waitForTimeout(850);
  assert(await page.isHidden('#feedback'));
  assert(await page.evaluate(() => !localStorage.getItem('qoo.seenWindowsTip') && !localStorage.getItem('qoo.seenDesktopTip')));
  await page.focus('#typing');
  assert.match(await page.innerText('#feedback'), /choose Type/);
  // A menu on the remote screen can open without the field losing focus.
  await page.dispatchEvent('#display canvas', 'pointerdown', { pointerType: 'touch' });
  assert(await page.isHidden('#feedback'), 'The Type tip must not cover the next menu');
  assert.deepEqual(errors, []);
  await page.close();
}

// A phone sends two pixels per point unless its owner wants them all. The
// choice stays on this device. A mouse alone has no such switch.
async function highRes(browser, base, serve) {
  const page = await browser.newPage({ hasTouch: true, isMobile: true, deviceScaleFactor: 2.625, viewport: { width: 390, height: 750 } });
  page.setDefaultTimeout(4000);
  const frames = [], urls = [], errors = [];
  page.on('pageerror', err => errors.push(err.message));
  await page.route('**/*', serve);
  await page.routeWebSocket('**/*', ws => {
    urls.push(new URL(ws.url()));
    ws.onMessage(data => {
      if (!data.startsWith('here ')) frames.push(data);
      else ws.send(JSON.stringify({ to: 'here', id: data.slice(5), ok: true, screen: 'own', visit: 'one', touchSizes: true }));
    });
    ws.send(Buffer.from('ready'));
  });
  const toggle = page.getByRole('switch', { name: 'High-res picture' });
  const enter = async () => {
    await page.fill('#name', 'Alex');
    await page.tap('#join button');
    await page.locator('#state.live').waitFor();
    assert.equal(urls.at(-1).searchParams.get('touch'), '1');
    return urls.at(-1).searchParams.get('scale');
  };
  const leave = async () => {
    if (await page.isVisible('#handle')) await page.tap('#handle');
    await page.tap('#leave');
    await toggle.waitFor();
  };
  await page.goto(base);
  await toggle.waitFor();
  assert(!await toggle.isChecked());
  const box = await page.locator('#detail').boundingBox();
  assert(box.height >= 44 && box.x >= 0 && box.x + box.width <= 390, JSON.stringify(box));
  if (process.env.QOO_PREVIEW) await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-high-res.png'), fullPage: true });
  assert.equal(await enter(), '2');
  await page.setViewportSize({ width: 420, height: 750 });
  await page.waitForTimeout(450);
  assert.match(frames.at(-1), /^size 420x\d+@2\+touch$/);
  await leave();
  await page.tap('#detail');
  assert(await toggle.isChecked());
  assert.equal(await enter(), '2.625');
  await page.setViewportSize({ width: 390, height: 750 });
  await page.waitForTimeout(450);
  assert.match(frames.at(-1), /^size 390x\d+@2\.625\+touch$/);
  await page.reload();
  await toggle.waitFor();
  assert(await toggle.isChecked(), 'This device keeps the choice');
  await page.tap('#detail');
  assert.equal(await enter(), '2');
  assert.deepEqual(errors, []);
  await page.close();
}

async function keyboardViewport(page, frames) {
  const view = options => page.evaluate(options => window.setView(options), options);
  const geometry = () => page.evaluate(() => {
    const box = window.view.target.getBoundingClientRect();
    const controls = document.getElementById('controls').getBoundingClientRect();
    return [innerHeight, box.top, box.height, controls.top - box.bottom, controls.bottom];
  });
  const sizes = () => frames.slice(2).map(([, data]) => data);
  // The extra keys appear first. Even a slower keyboard should give one resize.
  await page.waitForTimeout(375);
  assert.deepEqual(sizes(), ['size 320x594@2']);
  await page.evaluate(() => { scrolls.length = 0; });
  await view({ height: 410, top: 35 });
  assert.deepEqual(await geometry(), [660, 35, 287, 4, 437]);
  await view({ height: 410, top: 80 });
  assert.deepEqual(await geometry(), [660, 80, 287, 4, 482]);
  if (process.env.QOO_PREVIEW) await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-keyboard.png') });
  await page.waitForTimeout(450);
  assert.deepEqual(sizes(), ['size 320x594@2', 'size 320x287@2']);
  await view({ height: 205, top: 100, scale: 2 });
  await page.waitForTimeout(450);
  assert.deepEqual(sizes(), ['size 320x594@2', 'size 320x287@2']);
  assert.deepEqual(await page.evaluate(() => scrolls), []);
  await view({});
  assert.deepEqual(await geometry(), [660, 0, 537, 4, 652]);
  assert.deepEqual(await page.evaluate(() => scrolls), [[0, 0]]);
  await page.waitForTimeout(450);
  await view({ height: 330, top: 45, scale: 2 });
  await page.waitForTimeout(450);
  await view({});
  assert.deepEqual(sizes(), ['size 320x594@2', 'size 320x287@2', 'size 320x537@2']);
  assert.deepEqual(await page.evaluate(() => scrolls), [[0, 0]]);
  assert.match(await page.getAttribute('meta[name=viewport]', 'content'), /interactive-widget=resizes-content/);
  // Both viewports shrink together. The mount should follow the layout once.
  await page.setViewportSize({ width: 320, height: 390 });
  await page.waitForTimeout(450);
  assert.deepEqual(await geometry(), [390, 0, 267, 4, 382]);
  assert(await page.isVisible('#screen.keyboard'));
  await page.setViewportSize({ width: 320, height: 660 });
  await page.waitForTimeout(450);
  assert.deepEqual(await geometry(), [660, 0, 537, 4, 652]);
  assert(await page.isHidden('#screen.keyboard'));
  assert.deepEqual(sizes(), ['size 320x594@2', 'size 320x287@2', 'size 320x537@2', 'size 320x267@2', 'size 320x537@2']);
  assert.deepEqual(await page.evaluate(() => scrolls), [[0, 0], [0, 0]]);
}

async function signIn(page, base, remembered) {
  const alex = { login: 'alex@example.com', name: 'Alex', color: '#2eb79c', admin: false, owner: false, state: 'new' };
  const here = { ok: true, signin: true, main: false, you: null, people: [] };
  const sockets = [];
  let offline = true, refuse = false;
  await page.route('**/api/here', route => offline ? route.fulfill({ status: 503 }) : route.fulfill({ json: here }));
  await page.routeWebSocket('**/*', ws => {
    sockets.push(ws);
    if (new URL(ws.url()).searchParams.get('screen') === 'ask') {
      if (refuse) return ws.close({ code: 1008, reason: 'Request refused.' });
      alex.state = 'asked';
      ws.close({ code: 1000 });
    } else ws.send(Buffer.from('ready'));
  });
  const poll = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  const visible = selector => page.locator(selector).waitFor();
  const fits = async stage => {
    assert(await page.isHidden('#name') && await page.isHidden('#note'));
    assert.equal(await page.inputValue('#name'), '');
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
      document.querySelector('.entry').getBoundingClientRect().bottom <= innerHeight));
    if (process.env.QOO_PREVIEW) await page.screenshot({
      path: path.join(process.env.QOO_PREVIEW, 'qoo-sign-' + stage + '.png')
    });
  };
  await page.setViewportSize({ width: 390, height: 750 });
  await page.clock.install();
  await page.goto(base);
  await visible('text=Can’t check access');
  await page.evaluate(() => {
    const status = document.querySelector('#access-status[role=status]');
    window.announcements = [];
    new MutationObserver(() => {
      if (status.textContent) announcements.push(status.textContent);
    }).observe(status, { childList: true, subtree: true, characterData: true });
  });
  const announcements = () => page.evaluate(() => window.announcements);
  await fits('offline');
  offline = false;
  await poll();
  await visible('text=/device signed in to Tailscale/');
  assert.equal(await page.locator('button:visible').count(), 0);
  here.you = alex;
  alex.login = '<b>Alex</b>@example.com';
  await poll();
  await visible('#ask');
  assert.equal(await page.innerText('#intro'), 'You are signed in as ' + alex.login + '.');
  assert.equal(await page.locator('#intro b').count(), 0);
  alex.login = 'alex@example.com';
  await poll();
  await visible('text=/alex@example.com/');
  await fits('new');
  assert.equal(sockets.length, 0);
  await page.keyboard.press('Tab');
  await visible('#ask:focus');
  await page.evaluate(() => dispatchEvent(new Event('offline')));
  await page.keyboard.press('Enter');
  await visible('text=Waiting for approval');
  await visible('#title:focus');
  assert(await page.isHidden('#ask'));
  await page.keyboard.press('Space');
  await page.keyboard.press('Enter');
  assert.deepEqual(await announcements(), []);
  assert.equal(sockets[0].url(), 'wss://qoo.invalid/ws?screen=ask');
  assert.equal(await page.locator('canvas').count(), 0);
  await fits('asked');
  await page.clock.fastForward(55000);
  assert(await page.isHidden('#ask'));
  await page.clock.fastForward(6000);
  await visible('#ask[aria-disabled=false]:text-is("Ask again")');
  await page.keyboard.press('Tab');
  await visible('#ask:focus');
  assert.equal(sockets.length, 1, 'Disabled requests ignore keyboard activation');
  await page.keyboard.press('Space');
  await visible('#title:focus');
  assert(await page.isHidden('#ask'));
  assert.equal(sockets.length, 2);
  alex.state = 'in';
  alex.name = '<i>Alex</i>';
  here.people = [{ name: 'Sam', desktop: 'Studio', admin: true }];
  await page.clock.fastForward(5100);
  await visible('#identity');
  await visible('#title:focus:text-is("You’re in")');
  const grant = ['Access granted. Apps run on the host. Others may see what you open.'];
  assert.deepEqual(await announcements(), grant);
  await page.keyboard.press('Tab');
  await visible('#join button:focus');
  await page.clock.fastForward(5100);
  await visible('#join button:focus');
  assert.deepEqual(await announcements(), grant);
  assert.match(await page.innerText('#intro'), /Home is your own desktop.*admins.*shared windows/);
  assert.match(await page.innerText('#desktop-help'), /tap the current desktop/);
  assert.equal(await page.innerText('#identity'), alex.name);
  assert.equal(await page.locator('#identity i').count(), 0);
  assert(await page.isHidden('#main'));
  assert.equal(sockets.length, 2, 'Admission requires a click to open a screen');
  alex.resume = true;
  await poll();
  await visible('#join button:focus:text-is("Return to my view")');
  assert.equal(await page.textContent('#intro'), '');
  delete alex.resume;
  await poll();
  await visible('#join button:focus:text-is("Open my view")');
  assert.match(await page.innerText('#intro'), /Home is your own desktop/);
  alex.name = 'Alex';
  alex.admin = true;
  await poll();
  await visible('#identity .badge:text-is("admin")');
  assert(await page.isHidden('#main'));
  assert(await page.isHidden('#admin-note'));
  assert.doesNotMatch(await page.innerText('#intro'), /admin screen/);
  // A stale or older admin-only offer is insufficient without ownership.
  here.main = true;
  alex.name = 'Other admin';
  await poll();
  await visible('#identity bdi:text-is("Other admin")');
  assert(await page.isHidden('#main'));
  alex.name = 'Alex';
  alex.owner = true;
  here.main = false;
  await poll();
  await visible('#identity bdi:text-is("Alex")');
  assert(await page.isHidden('#main'));
  here.main = true;
  alex.resume = true;
  await poll();
  await visible('#main');
  assert.equal(await page.innerText('#join button'), 'Return to my view');
  assert.equal(await page.innerText('#main'), 'Open the admin screen');
  assert.equal(await page.getAttribute('#main use', 'href'), '#shield');
  assert.equal(await page.getAttribute('#main', 'aria-describedby'), 'admin-note');
  assert.equal(await page.innerText('#admin-note'), 'The main screen. What you do there is done as admin.');
  assert.match(await page.innerText('#intro'), /Only the owner can open the admin screen/);
  await fits('in');
  // The offer can change between a chooser poll and clicking the button.
  delete alex.resume;
  alex.owner = false;
  await page.click('#main');
  await visible('#identity .badge');
  assert(await page.isHidden('#main'));
  assert.equal(sockets.length, 2);
  alex.owner = true;
  await poll();
  await visible('#main');
  await page.click('#main');
  await visible('#state.live');
  assert.equal(sockets[2].url(), 'wss://qoo.invalid/ws?screen=main');
  assert.equal(await page.innerText('#state'), 'Admin');
  alex.owner = false;
  here.main = false;
  const reason = 'The main screen is only for whoever this machine belongs to.';
  await sockets[2].close({ code: 1008, reason });
  await visible('#identity');
  assert(await page.isHidden('#main'));
  assert.equal(await page.innerText('#notice'), reason);
  await page.click('#join button');
  await visible('#state.live');
  assert.equal(sockets[3].url(), 'wss://qoo.invalid/ws?screen=own&width=390&height=750&scale=1');
  assert(await page.isHidden('#feedback'), 'The narrow screen tip stays dismissed after a reload');
  alex.state = 'out';
  await sockets[3].close({ code: 1008, reason: 'Closed <b>now</b>' });
  await visible('text=Access denied');
  assert.equal(await page.innerText('#notice'), 'Closed <b>now</b>');
  assert.equal(await page.locator('#notice b,canvas,button:visible,#people li').count(), 0);
  await fits('out');
  await page.clock.fastForward(10000);
  assert.equal(sockets.length, 4);
  alex.state = 'new';
  refuse = true;
  await poll();
  await visible('#ask[aria-disabled=false]');
  await page.click('#ask');
  await visible('text=Request refused.');
  assert(await page.isDisabled('#ask'));
  assert(await page.isHidden('#join'));
  alex.state = 'in';
  await poll();
  await visible('#identity');
  assert(await page.isHidden('#notice'));
  assert.deepEqual(await announcements(), grant, 'No grant announcement on direct entry');
  alex.state = 'asked';
  await poll();
  await visible('text=Waiting for approval');
  assert(await page.isHidden('#ask'));
  await page.clock.fastForward(61000);
  await visible('#ask[aria-disabled=false]');
  await page.focus('#ask');
  alex.state = 'out';
  await poll();
  await visible('#title:focus[aria-live=polite]:text-is("Access denied")');
  assert.equal(await page.textContent('#access-status'), '');
  assert.deepEqual(await announcements(), grant);
  offline = true;
  await poll();
  await visible('text=Can’t check access');
  assert.equal(await page.locator('button:visible,#people li').count(), 0);
  assert.equal(await page.innerText('#identity'), '');
  assert.equal(page.url(), base + '/');
  assert.deepEqual(await page.evaluate(() => ({ ...localStorage })), {
    'qoo.name': remembered, 'qoo.lastConnectedName': remembered, 'qoo.theme': 'dark', 'qoo.seenWindowsTip': '1', 'qoo.lastScreen': 'own'
  });
}

async function phoneBack(page, base) {
  const you = { login: 'alex@example.com', name: 'Alex', state: 'in', admin: true, owner: true };
  const here = { ok: true, signin: true, you, main: true, people: [] };
  const sockets = [], probes = [], other = [];
  let block, requests = 0, offline = false;
  await page.route('**/api/here', async route => {
    requests++;
    if (block) await block;
    if (offline) return route.fulfill({ status: 503 });
    await route.fulfill({ json: here });
  });
  await page.routeWebSocket('**/*', ws => {
    sockets.push(ws);
    ws.onMessage(data => {
      if (/^here [a-zA-Z0-9]{1,32}$/.test(data)) probes.push(data.slice(5));
      else other.push(data);
    });
    ws.send(Buffer.from('ready'));
  });
  const visible = selector => page.locator(selector).waitFor();
  const hidden = selector => page.locator(selector).waitFor({ state: 'hidden' });
  const seen = async hidden => {
    await page.evaluate(hidden => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: hidden });
      document.dispatchEvent(new Event('visibilitychange'));
    }, hidden);
  };
  const answer = (id, visit = 'first', key = 'line-one') =>
    sockets.at(-1).send(JSON.stringify({ to: 'here', ok: true, id, visit, key, screen: 'own' }));
  const again = () => new URL(sockets.at(-1).url()).searchParams.get('again');
  const size = 'size 390x750@1';
  const open = async selector => {
    const count = probes.length;
    await page.click(selector);
    await page.locator('#state.live').waitFor({ state: 'attached' });
    assert.equal(probes.length, count + 1);
    return probes.at(-1);
  };
  await page.goto(base);
  const first = await open('#join button');
  const drag = async () => {
    await page.dispatchEvent('canvas', 'mousedown', { buttons: 1, clientX: 18, clientY: 12 });
    await visible('#capture');
  };
  await page.evaluate(() => {
    const canvas = document.querySelector('canvas');
    window.released = [];
    canvas.onkeyup = event => released.push(event.code);
    canvas.onmouseup = event => released.push(event.buttons);
    canvas.dispatchEvent(new KeyboardEvent('keydown', { key: 'Shift', code: 'ShiftLeft' }));
  });
  await drag();
  await seen(true);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide')));
  await visible('#cover');
  assert.deepEqual(other, ['away'], 'Both hide events together yield size control once');
  assert.equal(await page.locator('#capture').count(), 0);
  assert.deepEqual(await page.evaluate(() => released), ['ShiftLeft', 0]);
  assert(await page.evaluate(() => view.viewOnly && document.getElementById('display').inert));
  await seen(false);
  const second = probes.at(-1);
  await answer(first);
  await visible('#cover');
  await seen(true);
  let unblock;
  block = new Promise(resolve => { unblock = resolve; });
  await seen(false);
  const third = probes.at(-1);
  assert.equal(new Set([first, second, third]).size, 3);
  await answer(second);
  await answer(third);
  await visible('#cover');
  assert.deepEqual(other, ['away'], 'No size before both checks succeed');
  unblock();
  block = null;
  await hidden('#cover');
  assert.deepEqual(other, ['away', size], 'Rejoin even at the same size');
  assert.equal(sockets.length, 1, 'Quiet screen stays connected');
  // Learn that this sender can take a new picture before we go away.
  const beforeSleep = other.length;
  const tell = reply => sockets.at(-1).send(JSON.stringify({ id: probes.at(-1), ok: true, ...reply }));
  const hereAgain = () => tell({ to: 'here', screen: 'own', visit: 'first', key: 'line-one', fresh: true });
  await seen(false);
  await hereAgain();
  await hidden('#cover');
  await page.evaluate(() => {
    const v = window.view;
    v._fbWidth = 390;
    v._fbHeight = 750;
    v._display = { flush: () => new Promise(done => { window.painted = done; }) };
    v._handleRect = () => true;
    v._framebufferUpdate = () => v._handleRect() && !v._FBU.rects;
    v.socket.send(new Uint8Array([150, 1, 0, 0, 0, 0, 1, 134, 2, 238]));
  });
  const frame = (x, rects = 0, encoding = 7) => page.evaluate(({ x, rects, encoding }) => {
    view._FBU = { encoding, x, y: 0, width: 16, height: 16, rects };
    view._framebufferUpdate();
  }, { x, rects, encoding });
  const resume = async () => {
    await seen(true);
    assert.equal(other.at(-1), 'away');
    await seen(false);
    await visible('#cover');
    // All of this before a single answer, in the order the door will read it.
    assert.equal(other.at(-3), 'front ' + probes.at(-1));
    assert.deepEqual([...other.at(-2)], [3, 0, 0, 0, 0, 0, 0, 1, 0, 1]);
    assert.deepEqual([...other.at(-1)], [150, 1, 0, 0, 0, 0, 1, 134, 2, 238]);
  };
  await resume();
  const stale = probes.at(-1);
  await hereAgain();
  await resume(); // away after here
  await hereAgain();
  await tell({ to: 'front', id: stale });
  await frame(0);
  assert(!await page.evaluate(() => !!window.painted));
  await tell({ to: 'front' });
  await resume(); // away after front
  await hereAgain();
  await tell({ to: 'front' });
  await frame(0, 1, -239); // only the cursor has arrived
  await resume(); // away partway through a picture
  await hereAgain();
  await tell({ to: 'front' });
  await frame(0); // rest of the previous picture, even though it has that pixel
  await frame(32); // something else has changed
  await frame(0, 0, -239); // a cursor
  assert(!await page.evaluate(() => !!window.painted));
  await frame(0);
  await page.evaluate(() => { window.late = window.painted; window.painted = null; });
  await visible('#cover');
  block = new Promise(resolve => { unblock = resolve; });
  await resume(); // away while the full picture is still being decoded
  await page.evaluate(() => window.late());
  await tell({ to: 'front' });
  await frame(0);
  await page.evaluate(() => window.painted());
  await visible('#cover');
  await hereAgain();
  await visible('#cover');
  assert(!other.slice(beforeSleep).includes(size));
  unblock();
  block = null;
  await hidden('#cover');
  assert.equal(other.at(-1), size);
  await page.evaluate(() => view.socket.send(new Uint8Array([150, 0, 0, 0, 0, 0, 0, 0, 0, 0])));
  await page.waitForTimeout(50);
  await seen(false);
  await answer(probes.at(-1)); // Back to the older door for the remaining checks.
  await hidden('#cover');
  other.splice(beforeSleep);

  assert(await page.evaluate(() => !view.viewOnly && !document.getElementById('display').inert));
  await page.click('#clipboard');
  await page.click('#by-hand summary');
  await page.fill('#outgoing', 'discard this draft');
  await seen(true);
  assert.equal(await page.inputValue('#outgoing'), '');
  await seen(false);
  await answer(probes.at(-1));
  await hidden('#cover');
  await drag();
  await seen(true);
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: false });
    window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
  });
  await visible('#cover');
  await answer(third, 'first', 'stale-line');
  const count = requests;
  await page.clock.fastForward(4600);
  await visible('#retry');
  assert.equal(await page.innerText('#retry'), 'Resume my view');
  assert.equal(sockets.length, 1);
  assert.equal(requests, count);
  const resumed = await open('#retry');
  assert.equal(again(), 'line-one');
  await visible('#cover');
  await answer(resumed, 'replacement');
  await visible('text=Select a window to type.');
  assert.deepEqual(other, ['away', size, 'away', size, 'away']);
  await seen(true);
  you.login = 'second@example.com';
  you.name = 'Jo';
  await seen(false);
  await visible('#identity');
  assert.equal(await page.innerText('#identity'), 'Jo');
  assert(await page.isHidden('#retry'));
  await open('#main');
  const beforeMain = other.length;
  await seen(true);
  await seen(false);
  await sockets.at(-1).send(JSON.stringify({ to: 'here', id: probes.at(-1), ok: true, screen: 'main' }));
  await hidden('#cover');
  assert.equal(other.length, beforeMain, 'Main never sends away or size');
  await seen(true);
  you.owner = false;
  await seen(false);
  await visible('#identity');
  assert(await page.isHidden('#main'));
  await open('#join button');
  assert.equal(again(), null, 'No key crosses an account change');
  await seen(true);
  await seen(false);
  await visible('#cover');
  await page.click('#cancel');
  await visible('#identity');
  await page.clock.fastForward(6000);
  assert.equal(sockets.length, 4);
  assert(await page.isHidden('#retry'));
  await open('#join button');
  await sockets.at(-1).close({ code: 1008, reason: 'No longer available.' });
  await visible('#identity');
  assert.equal(await page.innerText('#notice'), 'No longer available.');
  assert(await page.isHidden('#retry'));
  assert.equal(sockets.length, 5);
  await open('#join button');
  await drag();
  await sockets.at(-1).close({ code: 1011, reason: 'Lost during drag.' });
  await visible('#retry');
  assert.equal(await page.locator('#capture').count(), 0);
  await page.click('#back');
  await visible('#identity');
  await open('#join button');
  you.state = 'out';
  await sockets.at(-1).close({ code: 1000, reason: 'Your screen was closed at the main screen.' });
  await visible('text=Access denied');
  assert(await page.isHidden('#retry'));
  assert.equal(sockets.length, 7);

  // A stable stream whose picture sender stopped can recover once. Keep
  // the cover up during the access check and require a click on rapid loss.
  you.state = 'in';
  await seen(false);
  const stable = await open('#join button');
  await answer(stable, 'stable', 'line-two');
  const full = await page.evaluate(() => document.fullscreenEnabled);
  if (full) {
    await page.click('#full');
    await page.waitForFunction(() => document.fullscreenElement?.id === 'screen');
  }
  await page.clock.fastForward(3100);
  block = new Promise(resolve => { unblock = resolve; });
  await sockets.at(-1).close({ code: 1012, reason: 'The picture has stopped.' });
  await visible('#cover');
  assert(await page.isHidden('#controls'));
  assert.equal(sockets.length, 8);
  unblock();
  block = null;
  await page.locator('#state.live').waitFor({ state: 'attached' });
  await visible('#cover');
  assert.equal(sockets.length, 9);
  assert.equal(again(), 'line-two');
  if (full) assert.equal(await page.evaluate(() => document.fullscreenElement?.id), 'screen');
  assert.notEqual(probes.at(-1), stable);
  await answer(probes.at(-1), 'stable', 'line-three');
  await hidden('#cover');
  await sockets.at(-1).close({ code: 1012, reason: 'The picture has stopped.' });
  await visible('#retry');
  await page.clock.fastForward(6000);
  assert.equal(sockets.length, 9, 'No retry loop on a short-lived replacement');
  await open('#retry');
  assert.equal(again(), 'line-three');
  assert.equal(page.url(), base + '/');
  assert.doesNotMatch(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage])), /line-|stale-line/);
  await answer(probes.at(-1), 'stable', 'line-four');
  await hidden('#cover');
  await page.click('#leave');
  await open('#join button');
  assert.equal(again(), null, 'Leave discards the key');
  await page.clock.fastForward(3100);
  you.login = 'another@example.com';
  you.name = 'Sam';
  await sockets.at(-1).close({ code: 1012 });
  await visible('#identity');
  assert.equal(await page.innerText('#identity bdi'), 'Sam');
  assert.equal(sockets.length, 11, 'A fresh access check prevents reopening for a different login');

  await open('#join button');
  await page.clock.fastForward(3100);
  block = new Promise(resolve => { unblock = resolve; });
  await sockets.at(-1).close({ code: 1012 });
  await visible('#cover');
  await page.click('#cancel');
  unblock();
  block = null;
  await visible('#identity');
  assert.equal(sockets.length, 12, 'Leave cancels the pending restart');
  await open('#join button');
  await page.clock.fastForward(3100);
  await seen(true);
  await sockets.at(-1).close({ code: 1012 });
  await visible('#lost');
  await seen(false);
  await visible('#retry');
  assert.equal(sockets.length, 13, 'A hidden tab never takes back the screen automatically');
  offline = true;
  await page.click('#retry');
  await visible('text=/couldn’t check access/');
  assert.equal(sockets.length, 13);
  offline = false;
  await open('#retry');
  await visible('#cover');
  await page.clock.fastForward(4600);
  await visible('#retry');
  assert.equal(sockets.length, 14, 'A silent replacement needs a manual retry');
  you.owner = here.main = true;
  await page.click('#back');
  await open('#main');
  await seen(true);
  offline = true;
  await seen(false);
  await visible('text=/Go back to screens to try again/');
  assert(await page.isHidden('#retry'));
  offline = false;
  await page.click('#back');
  await visible('#main');
  assert.equal(sockets.length, 15);
  await open('#main');
  await page.clock.fastForward(3100);
  await sockets.at(-1).close({ code: 1012 });
  await visible('#retry:enabled');
  assert.equal(await page.innerText('#retry'), 'Resume admin screen');
  assert.equal(sockets.length, 16, 'No automatic admin screen restart');
  const adminProbe = await open('#retry');
  await visible('#cover');
  await sockets.at(-1).send(JSON.stringify({ to: 'here', id: adminProbe, ok: true, screen: 'main' }));
  await hidden('#cover');
  assert.equal(await page.innerText('#state'), 'Admin');
  await sockets.at(-1).close({ code: 1013 });
  await visible('#retry:enabled');
  you.owner = false;
  await page.click('#retry');
  await visible('#identity .badge');
  assert(await page.isHidden('#main'));
  assert.equal(sockets.length, 17, 'Ownership must still hold when resuming');
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME, headless: true,
    args: ['--disable-background-networking', '--disable-sync', '--no-first-run'] });
  try {
    await run(await browser.newPage({ colorScheme: 'light' }), await browser.newPage({
      hasTouch: true, isMobile: true, deviceScaleFactor: 3, viewport: { width: 390, height: 844 }
    }));
  }
  finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
