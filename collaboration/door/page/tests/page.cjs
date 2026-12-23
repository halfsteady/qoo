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
    socket.addEventListener('message', () => this.dispatchEvent(new Event('connect')));
    socket.onclose = () => this.dispatchEvent(new Event('disconnect'));
  }
  focus() {}
  keys = [];
  sendKey(...args) { this.keys.push(args); }
  disconnect() { this.socket.close(); }
}`;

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
  const serve = route => {
    const url = new URL(route.request().url());
    if (url.origin === base) {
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
  const connect = ws => {
    sockets.push(ws);
    const index = sockets.length - 1;
    ws.onMessage(data => frames.push([index, data]));
    if (sockets.length === 1) ws.close({ code: 1008, reason: 'Too many screens <b>now</b>' });
    else if (sockets.length !== 2) ws.send('ready');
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
  await visit();
  await visible('#main'); // Older gateways omit the flag.
  assert.equal(await page.locator('#people li').count(), 3);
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
  assert(await page.isHidden('#name-return'));
  assert.equal(await page.locator('#people img,#people svg[onload]').count(), 0);
  assert.equal(await page.locator('.who').first().innerText(), people[0].name);
  assert(await page.evaluate(() => document.querySelector('#people').scrollWidth <= document.querySelector('#people').clientWidth));
  assert.equal(await page.locator('.place').last().textContent(), '');
  assert.equal(await page.locator('.place').last().locator('svg').count(), 0);
  await page.fill('#name', '  Zoe\u0308   Park ');
  await visible('#name-warning');
  assert.equal(sockets.length, 0);
  const roster = people;
  people = [];
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.locator('#name-warning').waitFor({ state: 'hidden' });
  people = roster;
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await visible('#name-warning');
  await page.fill('#name', 'Zoë Parks');
  assert(await page.isHidden('#name-warning'));
  for (const value of ['   ', 'a'.repeat(40), '🐚'.repeat(10), 'x\u200by',
    ...Array.from('|,="\\', symbol => 'x' + symbol + 'y')]) {
    await page.fill('#name', value);
    await visible('#name-error');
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
  assert.deepEqual(Object.fromEntries(url.searchParams), { screen: 'own', name, width: '320', height: '660' });
  await click('#retry');
  await visible('#display canvas');
  await page.setViewportSize({ width: 400, height: 680 });
  await page.waitForTimeout(450);
  assert.deepEqual(frames, []);
  assert.equal(await page.evaluate(() => localStorage.getItem('qoo.lastConnectedName')), null);
  sockets[1].send('ready');
  await visible('#state.live');
  assert(await page.isHidden('#touch'));
  assert(await page.evaluate(() => view.scaleViewport && !view.resizeSession && view.socket.protocol === 'binary'));
  await page.waitForTimeout(450);
  assert.deepEqual(frames, [[1, 'size 400x680']]);
  for (const width of [440, 460, 480]) await page.setViewportSize({ width, height: 701 });
  await page.waitForTimeout(100);
  assert.equal(frames.length, 1);
  await page.waitForTimeout(350);
  assert.deepEqual(frames, [[1, 'size 400x680'], [1, 'size 480x701']]);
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
  assert(await page.isHidden('#name-warning'));
  await click('#main');
  await visible('#state.live');
  assert.equal(sockets[2].url(), 'wss://qoo.invalid/ws?screen=main');
  await page.setViewportSize({ width: 700, height: 540 });
  await page.evaluate(() => {
    old.target.append(document.createElement('canvas'));
    old.dispatchEvent(new Event('disconnect'));
  });
  assert.equal(await page.locator('canvas').count(), 1);
  await page.mouse.move(1, 1);
  await visible('#handle');
  assert.equal(frames.length, 2, 'No stale or main-screen resizes');
  await click('#handle');
  if (await page.evaluate(() => document.fullscreenEnabled)) {
    await click('#full');
    await page.waitForFunction(() => document.fullscreenElement?.id === 'screen');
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
  people = null;
  await visit();
  assert.match(await page.innerText('#list-status'), /unavailable/);
  await page.close();
  page = phone;
  page.setDefaultTimeout(4000);
  page.on('pageerror', err => failures.push(err.message));
  await page.addInitScript(() => {
    Object.defineProperty(window, 'localStorage', { get() { throw new Error('Blocked storage'); } });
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
  await visible('#touch');
  await page.setViewportSize({ width: 320, height: 660 });
  assert(await page.evaluate(() => document.querySelector('#bar').getBoundingClientRect().width <= innerWidth));
  if (process.env.QOO_PREVIEW) {
    await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-touch.png') });
  }
  await page.tap('#typing');
  await page.keyboard.insertText('Hi!');
  await page.keyboard.press('Backspace');
  await page.keyboard.press('Enter');
  const shift = down => [0xffe1, 'ShiftLeft', down];
  assert.deepEqual(await page.evaluate(() => view.keys), [
    shift(true), [72], shift(false), [105], shift(true), [33], shift(false),
    [0xff08, 'Backspace'], [0xff0d, 'Enter']
  ]);
  await page.evaluate(() => {
    const field = document.querySelector('#typing');
    field.dispatchEvent(new InputEvent('input', { inputType: 'insertFromPaste', data: 'ignore' }));
    field.dispatchEvent(new InputEvent('input', { inputType: 'insertCompositionText', data: 'e', isComposing: true }));
    field.dispatchEvent(new CompositionEvent('compositionend', { data: 'é' }));
    field.blur();
  });
  assert.deepEqual(await page.evaluate(() => view.keys.slice(9)), [[233]]);
  assert.equal(await page.inputValue('#typing'), '');
  await page.waitForTimeout(450);
  assert.deepEqual(frames.slice(2), [[3, 'size 320x660']]);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide')));
  await visible('#lost');
  assert.equal(await page.locator('canvas').count(), 0);
  assert.deepEqual(failures, []);
  console.log('PASS layouts, presence, returning names, main availability, names, refusal, reconnect, resize, touch typing, late events, controls and cleanup');
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME, headless: true,
    args: ['--disable-background-networking', '--disable-sync', '--no-first-run'] });
  try {
    await run(await browser.newPage({ colorScheme: 'light' }), await browser.newPage({
      hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 }
    }));
  }
  finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
