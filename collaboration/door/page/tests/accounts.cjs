// Optional offline browser check of the owner's named accounts. No listener,
// live gateway, desktop or accounts.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const path = require('node:path');

const mock = `
export default class RFB extends EventTarget {
  constructor(target, socket) {
    super();
    this.socket = socket;
    target.append(document.createElement('canvas'));
    socket.addEventListener('message', () => this.dispatchEvent(new Event('connect')));
    socket.onclose = () => this.dispatchEvent(new Event('disconnect'));
  }
  focus() {}
  sendKey() {}
  disconnect() { this.socket.close(); }
}`;

const id = digit => digit.repeat(16);

async function accounts(page, phone) {
  const base = 'https://qoo.invalid', root = path.join(__dirname, '..');
  const you = { login: 'sam@example.com', name: 'Sam', state: 'in', admin: true, owner: true, color: '#8ff2d8' };
  const here = { ok: true, signin: true, you, main: true, people: [
    { name: 'Morgan Summers with a long name', color: '#8ff2d8', desktop: 'Desktop 2', admin: true }
  ], yours: [] };
  const sockets = [], probes = [], errors = [];
  let refuse = '', silent = false, viewerRequests = 0, unavailable = 0, oldDoor;
  if (phone) await page.addInitScript(() => {
    Object.defineProperty(navigator, 'connection', { value: { saveData: true } });
  });
  page.setDefaultTimeout(5000);
  page.on('pageerror', error => errors.push(error));
  await page.route('**/*', route => {
    const at = new URL(route.request().url()).pathname;
    if (at === '/api/here' && oldDoor) {
      const session = oldDoor;
      oldDoor = null;
      return route.fulfill({ json: { ...here, session, restartedFrom: null } });
    }
    if (at === '/api/here' && unavailable) {
      unavailable--;
      return route.fulfill({ status: 503 });
    }
    if (at === '/api/here') return route.fulfill({ json: here });
    if (at === '/novnc/core/rfb.js') {
      viewerRequests++;
      return route.fulfill({ contentType: 'text/javascript', body: mock });
    }
    if (at === '/favicon.ico') return route.fulfill({ status: 404 });
    return route.fulfill({ path: path.join(root, at === '/' ? 'index.html' : at.slice(1)) });
  });
  await page.routeWebSocket('**/*', ws => {
    sockets.push(ws);
    if (refuse) return ws.close({ code: 1008, reason: refuse });
    ws.onMessage(data => {
      if (/^here /.test(data)) probes.push(data.slice(5));
    });
    if (!silent) ws.send(Buffer.from('ready'));
  });
  const visible = selector => page.locator(selector).first().waitFor();
  const hidden = selector => page.locator(selector).waitFor({ state: 'hidden' });
  const poll = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  const asked = () => new URL(sockets.at(-1).url()).searchParams;
  const answer = (visit, key, more) => sockets.at(-1).send(JSON.stringify(
    { to: 'here', id: probes.at(-1), ok: true, screen: 'own', visit, key, ...more }));
  // How many attempts there have been, once this one has got as far as asking who is there.
  const opened = async count => {
    await visible('#display canvas');
    for (let i = 0; i < 100 && probes.length < count; i++) await page.waitForTimeout(20);
    assert.equal(probes.length, count);
  };
  const stored = () => page.evaluate(() => JSON.stringify([localStorage, sessionStorage, location.href]));
  const last = () => page.evaluate(() => localStorage.getItem('qoo.lastScreen'));
  const first = async selector => {
    await visible(selector + '.primary');
    const choices = page.locator('#recent button:visible, #join button:visible, #main:visible');
    assert(await choices.first().evaluate(button => button.classList.contains('primary')));
    assert.equal(await page.locator('.entry .primary:visible').count(), 1);
  };
  const picture = async name => {
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name + ' fits across');
    if (process.env.QOO_PREVIEW) await page.screenshot({
      path: path.join(process.env.QOO_PREVIEW, `qoo-accounts-${name}${phone ? '-phone' : ''}.png`)
    });
  };

  // With none there is one quiet line, and nothing unfolds by itself.
  await page.goto(base);
  await visible('#accounts summary');
  assert(await page.isHidden('#account') && await page.isHidden('#accounts-count'));
  await picture('none');
  assert(await page.locator('#people .place bdi').evaluate(el =>
    el.clientHeight <= parseFloat(getComputedStyle(el).lineHeight) * 2), 'A long name leaves room for Desktop');

  // Nobody but the owner sees anything of it, whatever the reply says.
  here.yours = [{ id: id('a'), name: 'Coding', color: '#f5c461', here: false, desktop: null }];
  for (const other of [{ owner: false }, { state: 'out' }, { state: 'new' }]) {
    here.you = { ...you, ...other };
    await poll();
    await hidden('#accounts');
    assert.equal(await page.locator('#yours li').count(), 0);
  }
  here.you = you;
  here.signin = false;
  await poll();
  await visible('#manual');
  assert(await page.isHidden('#accounts'));
  here.signin = true;

  // They are listed, as text, and a refresh leaves the keyboard where it is.
  here.yours.push({ id: id('b'), name: '<b>Music</b>', color: 'url(x)', here: true, desktop: 'Desktop 3' },
    { id: 'not an id', name: 'Wrong' });
  await poll();
  await visible('#yours button');
  assert.deepEqual(await page.locator('#yours button').allInnerTexts().then(all => all.map(one => one.replace(/\s+/g, ' ').trim())),
    ['Coding', '<b>Music</b> Desktop 3']);
  assert.equal(await page.innerText('#accounts-count'), '2');
  await page.focus(`[data-id="${id('b')}"]`);
  here.yours[0].here = true;
  await poll();
  await visible('text="Already open"');
  assert.equal(await page.evaluate(() => document.activeElement.dataset.id), id('b'));
  assert.deepEqual(await page.locator('#yours button').evaluateAll(all => all.map(one => one.ariaLabel)),
    ['Open as Coding, already open', 'Open as <b>Music</b>, on Desktop 3']);
  assert.match(await page.innerText('#accounts-note'), /same account share one screen and pointer/);
  assert.equal(await page.locator('#yours button').last().getAttribute('aria-describedby'), 'accounts-note');
  await picture('some');

  // Typing can fetch the viewer, but opens no connection. A browser
  // saving data waits for the actual choice of screen.
  assert.equal(viewerRequests, 0);
  await page.fill('#account', '   ');
  assert.equal(viewerRequests, 0);
  if (phone) {
    await page.fill('#account', 'Draft');
    await Promise.all([page.waitForResponse('**/api/here'), poll()]);
    assert.equal(viewerRequests, 0);
  } else {
    const loading = page.waitForRequest('**/novnc/core/rfb.js', { timeout: 2000 });
    await page.fill('#account', 'Draft');
    await loading;
  }
  assert.equal(sockets.length, 0);
  await page.fill('#account', '');

  // Going in as one of them.
  await page.click(`[data-id="${id('a')}"]`);
  await opened(1);
  assert.equal(viewerRequests, 1);
  assert.deepEqual([asked().get('screen'), asked().get('as'), asked().get('new'), asked().get('name')], ['own', id('a'), null, null]);
  assert(asked().get('width') && asked().get('scale'));
  await answer('one', 'key-one', { as: id('a') });
  assert.equal(await page.title(), 'qoo · Coding');
  assert.equal((await page.innerText('#state')).trim(), 'Coding');
  await picture('inside');
  await page.evaluate(() => { document.activeElement.blur(); });
  await visible('#compact #shared');
  assert.equal((await page.innerText('#shared')).trim(), 'Coding');
  await picture('collapsed');

  // Coming back to it is as the same one, with the key.
  await sockets.at(-1).close({ code: 1013, reason: 'Gone for now.' });
  await visible('#retry:enabled');
  assert.equal(await page.innerText('#retry'), 'Resume as Coding');
  await page.click('#retry');
  await opened(2);
  assert.deepEqual([asked().get('as'), asked().get('again')], [id('a'), 'key-one']);
  await answer('one', 'key-two', { as: id('a') });
  await hidden('#cover');
  // Left with the keyboard, it is on the button of that one again.
  await page.focus('#leave');
  await page.keyboard.press('Enter');
  await visible(`[data-id="${id('a')}"]:focus`);
  assert.equal(await page.title(), 'qoo · Choose a screen');

  assert.equal(await last(), id('a'));
  assert.doesNotMatch(await stored(), /Coding|Music|key-|example/);
  const attempts = sockets.length;
  await page.reload();
  await first('#recent button');
  assert.equal(await page.locator(`[data-id="${id('a')}"]`).count(), 1);
  assert.equal(await page.innerText('#recent bdi:first-child'), 'Coding');
  assert.equal(await page.locator('#recent button').getAttribute('aria-describedby'), 'recent-note');
  assert.match(await page.innerText('#recent-note'), /share its screen and pointer/);
  await picture('named-first');
  here.yours[0].here = false;
  await poll();
  await hidden('#recent-note');
  assert.equal(await page.locator('#recent button').getAttribute('aria-describedby'), null);
  here.yours[0].name = 'Writing';
  await poll();
  await visible('#recent bdi:text-is("Writing")');
  const removed = here.yours.shift();
  await poll();
  await first('#join button');
  assert.equal(await page.locator('#recent button').count(), 0);
  assert.equal(sockets.length, attempts, 'a preference never opens a screen');
  here.yours.unshift(removed);

  // My own view is my own again.
  await page.click('#join button');
  await opened(3);
  assert.deepEqual([asked().get('as'), asked().get('new'), asked().get('again')], [null, null, null]);
  assert.equal(await page.title(), 'qoo · Screen');
  assert(!(await page.innerText('#state')).includes('Coding'));
  assert(await page.isHidden('#shared'));
  await page.click('#leave');
  await visible('#join button:focus');
  await first('#join button');
  assert.equal(await last(), 'own');

  // A name that cannot be is said at once, one that qoo refuses is kept to be changed.
  await page.fill('#account', 'a|b');
  await page.press('#account', 'Enter');
  await visible('text=/Names can’t contain/');
  await page.fill('#account', '');
  await page.click('#create button');
  await visible('text="Enter a name."');
  assert.equal(sockets.length, 3);
  refuse = 'Somebody is called that already. Choose another name.';
  await page.fill('#account', '  Sam ');
  assert(await page.isHidden('#account-error'));
  await page.press('#account', 'Enter');
  await visible('#account:focus');
  assert.equal(await page.innerText('#account-error'), refuse);
  assert(await page.isHidden('#notice'));
  await page.waitForFunction(() => document.querySelector('#account-error').getBoundingClientRect().bottom <= innerHeight);
  assert.equal(asked().get('new'), 'Sam');
  assert.equal(await page.inputValue('#account'), '  Sam ');
  assert.equal(await last(), 'own', 'refusing a name left the choice alone');
  refuse = '';

  // One step for a new one. It comes back as that one, not as another new one.
  await page.fill('#account', 'Ausgänge');
  await page.press('#account', 'Enter');
  await opened(4);
  assert.deepEqual([asked().get('new'), asked().get('as')], ['Ausgänge', null]);
  await answer('two', 'key-three', { as: id('c'), color: '#17ad9a' });
  await page.locator('#state svg[style*="rgb(23, 173, 154)"]').waitFor({ state: 'attached' });
  assert.equal(await page.title(), 'qoo · Ausgänge');
  assert.equal(await last(), id('c'));
  // (Renamed since, in Qooers: it is known by its number.)
  here.yours.push({ id: id('c'), name: 'Outings', color: '#ffffff', here: true, desktop: null });
  await sockets.at(-1).close({ code: 1013 });
  await visible('#retry:enabled');
  await page.click('#retry');
  await opened(5);
  assert.deepEqual([asked().get('new'), asked().get('as'), asked().get('again')], [null, id('c'), 'key-three']);
  await answer('two', 'key-four', { as: id('c') });
  await hidden('#cover');
  assert.equal(await page.title(), 'qoo · Outings');
  assert.equal((await page.innerText('#state')).trim(), 'Outings');
  // And renamed while the page was away.
  here.yours.at(-1).name = 'Trips';
  for (const away of [true, false]) await page.evaluate(away => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: away });
    document.dispatchEvent(new Event('visibilitychange'));
  }, away);
  for (let i = 0; i < 100 && probes.length < 6; i++) await page.waitForTimeout(20);
  await answer('two', 'key-four', { as: id('c') });
  await hidden('#cover');
  assert.equal(await page.title(), 'qoo · Trips');
  assert.equal((await page.innerText('#state')).trim(), 'Trips');
  here.yours.at(-1).name = 'Outings';
  await page.click('#leave');
  await visible('#yours button');
  assert.equal(await page.inputValue('#account'), '');

  // The name of one there is opens that one.
  await page.fill('#account', ' Outings');
  await page.press('#account', 'Enter');
  await opened(7);
  assert.deepEqual([asked().get('new'), asked().get('as')], [null, id('c')]);
  await page.click('#leave');
  await visible('#yours button');

  // Made, but lost before it said so: the second try finds it by its name.
  await page.fill('#account', 'Late');
  await page.press('#account', 'Enter');
  await opened(8);
  assert.equal(asked().get('new'), 'Late');
  here.yours.push({ id: id('d'), name: 'Late', color: '#ffffff', here: true, desktop: null });
  await sockets.at(-1).close({ code: 1013 });
  await visible('#retry:enabled');
  await page.click('#retry');
  await opened(9);
  assert.deepEqual([asked().get('new'), asked().get('as')], [null, id('d')]);

  await answer('three', 'key-five', { as: id('d') });
  await page.click('#leave');
  await visible('#yours button');

  // The same, and nothing there has that name any more: no other one is made for it.
  await page.fill('#account', 'Fleeting');
  await page.press('#account', 'Enter');
  await opened(10);
  await sockets.at(-1).close({ code: 1013 });
  await visible('#retry:enabled');
  const made = sockets.length;
  await page.click('#retry');
  await visible('#yours button');
  assert.equal(sockets.length, made);

  // Whoever stops being the owner is not brought back as one.
  await page.click(`[data-id="${id('d')}"]`);
  await opened(11);
  await answer('three', 'key-six', { as: id('d') });
  await sockets.at(-1).close({ code: 1013 });
  await visible('#retry:enabled');
  here.you = { ...you, owner: false };
  delete here.yours;
  const before = sockets.length;
  await page.click('#retry');
  await visible('#join button');
  assert(await page.isHidden('#accounts'));
  assert.equal(await page.locator('#recent button').count(), 0);
  await first('#join button');
  assert.equal(sockets.length, before);

  // A long account name leaves room for the desktop. Tab through a scrolling
  // list without cutting off the focus ring or the reason a name was refused.
  here.you = you;
  here.yours = Array.from({ length: 40 }, (_, i) => ({
    id: i.toString(16).padStart(16, '0'), name: i ? 'Desk ' + i : 'W'.repeat(39),
    color: '#5590ae', here: !i, desktop: i ? null : 'Work'
  }));
  await poll();
  await visible('#yours .place bdi');
  assert(await page.locator('#yours .place bdi').evaluate(el => el.scrollWidth <= el.clientWidth));
  await page.focus('#accounts summary');
  for (const row of here.yours) {
    await page.keyboard.press('Tab');
    const focused = await page.evaluate(() => {
      const list = document.querySelector('#yours').getBoundingClientRect();
      const button = document.activeElement.getBoundingClientRect();
      if (button.top >= list.top + 5 && button.bottom <= list.bottom - 5) return document.activeElement.dataset.id;
    });
    assert.equal(focused, row.id);
  }
  await picture('many');
  await page.keyboard.press('Tab');
  await visible('#account:focus');
  await page.keyboard.insertText('W'.repeat(40));
  await page.keyboard.press('Enter');
  await visible('#account-error');
  await page.waitForFunction(() => document.querySelector('#account-error').getBoundingClientRect().bottom <= innerHeight);
  await picture('too-long');
  await page.keyboard.press('Escape');
  await visible('#accounts summary:focus-visible');
  assert(await page.isHidden('#account'));
  await page.keyboard.press('Enter');
  await visible('#account');
  assert.equal(await page.inputValue('#account'), 'W'.repeat(40));

  // Only a confirmed restart of this session brings the page back by itself.
  const account = here.yours[1];
  await page.click(`[data-id="${account.id}"]`);
  await opened(12);
  await answer('old', 'key-old', { session: 'before' });
  oldDoor = 'before';
  here.session = 'after';
  here.restartedFrom = 'before';
  unavailable = 1;
  await sockets.at(-1).close({ code: 1011 });
  await opened(13);
  assert.deepEqual([asked().get('as'), asked().get('again'), asked().get('new')], [account.id, null, null]);
  await visible('#cover');
  await answer('fresh', 'key-fresh', { session: 'after' });
  await hidden('#cover');
  here.session = 'second';
  here.restartedFrom = 'after';
  here.yours.splice(1, 1);
  await sockets.at(-1).close({ code: 1011 });
  await visible('#join button');
  assert.equal(probes.length, 13, 'Removed named account stays removed');
  await first('#join button');
  assert.equal(await page.locator('#recent button').count(), 0);

  await page.click('#main');
  await opened(14);
  const main = session => sockets.at(-1).send(JSON.stringify(
    { to: 'here', ok: true, screen: 'main', id: probes.at(-1), session }));
  await main('second');
  here.session = 'third';
  here.restartedFrom = 'second';
  await sockets.at(-1).close({ code: 1000 });
  await opened(15);
  assert.equal(asked().get('screen'), 'main');
  await visible('#cover');
  await main('third');
  await hidden('#cover');
  unavailable = 1;
  here.restartedFrom = 'third';
  await sockets.at(-1).close({ code: 1011 });
  await visible('#lost');
  await visible('text=Waiting for qoo to come back…');
  await page.click('#back');
  await visible('#join button');
  assert.equal(probes.length, 15, 'Back cancels the wait');

  await first('#main');
  assert.equal(await last(), 'main');
  assert(await page.isVisible('#main + #admin-note'));
  await picture('admin-first');
  here.main = false;
  await poll();
  await first('#join button');
  assert(await page.isHidden('#main'));
  here.main = true;

  // A stopped picture sender can be the first sign of a full restart.
  await page.click('#join button');
  await opened(16);
  await answer('personal', 'key-own', { session: 'third' });
  await page.waitForTimeout(3100);
  here.session = 'fourth';
  unavailable = 1;
  await sockets.at(-1).close({ code: 1012 });
  await opened(17);
  assert.equal(asked().get('again'), null);
  await answer('new-personal', 'key-new', { session: 'fourth' });
  await hidden('#cover');
  here.restartedFrom = 'unrelated';
  here.session = 'fifth';
  unavailable = 1;
  await sockets.at(-1).close({ code: 1011 });
  await visible('#retry:enabled');
  assert.doesNotMatch(await page.innerText('#reason'), /Waiting/);
  assert.equal(probes.length, 17, 'An unrelated new session needs a click');

  assert.doesNotMatch(await stored(), /Coding|Music|Late|Outings|key-|aaaa|example/);
  assert.deepEqual(errors, []);
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME, headless: true,
    args: ['--disable-background-networking', '--disable-sync', '--no-first-run'] });
  try {
    await Promise.all([
      browser.newPage({ colorScheme: 'light' }).then(page => accounts(page, false)),
      browser.newPage({ colorScheme: 'dark', hasTouch: true, isMobile: true, deviceScaleFactor: 3,
        viewport: { width: 390, height: 844 } }).then(page => accounts(page, true))
    ]);
    console.log('PASS named accounts: owner only, list, coming in, coming back, new ones, refusals and names');
  }
  finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
