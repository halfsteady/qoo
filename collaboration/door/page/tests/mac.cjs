// Offline check of the owner's Mac page. All requests stay in Playwright.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const path = require('node:path');

async function pairing(page, width) {
  const base = 'https://qoo.invalid', root = path.join(__dirname, '..');
  const you = { login: 'sam@example.invalid', name: 'Sam', state: 'in', admin: true, owner: true };
  const here = { ok: true, signin: true, you, people: [], yours: [] };
  const name = 'Studio Mac', first = 'a'.repeat(24), second = 'b'.repeat(24), third = 'c'.repeat(24);
  const state = { token: 'test-token', app: null, pending: { name, id: second, code: '012345' },
    macs: [{ id: first, name, connected: false }] };
  const errors = [], posts = [], questions = [];
  let unavailable = false;
  page.setDefaultTimeout(8000);
  page.on('pageerror', error => errors.push(error));
  page.on('dialog', dialog => {
    questions.push(dialog.message());
    return questions.length === 1 ? dialog.dismiss() : dialog.accept();
  });
  await page.route('**/*', route => {
    const request = route.request(), url = new URL(request.url());
    if (url.origin !== base) return route.abort();
    const at = url.pathname;
    if (at === '/api/here') return route.fulfill(unavailable ? { status: 503 } : { json: here });
    if (at === '/api/macs') {
      if (unavailable) return route.fulfill({ status: 503, body: 'The list is unavailable.' });
      if (request.method() === 'POST') {
        const { action, id } = request.postDataJSON();
        const headers = request.headers();
        posts.push({ action, id, token: headers['x-qoo-token'], type: headers['content-type'] });
        if (action === 'remove') state.macs = state.macs.filter(mac => mac.id !== id);
        else if (state.pending?.id === id) {
          if (action === 'approve') state.macs.push({ id, name: state.pending.name, connected: true });
          state.pending = null;
        }
      }
      return route.fulfill({ json: state });
    }
    const file = at === '/' ? 'index.html' : at === '/mac' ? 'mac.html' : at.slice(1);
    if (!/^(index|page|mac)\.(html|js|css)$/.test(file)) return route.abort();
    return route.fulfill({ path: path.join(root, file) });
  });
  const visible = selector => page.locator(selector).waitFor();
  const hidden = selector => page.locator(selector).waitFor({ state: 'hidden' });
  const fits = async () => assert(await page.evaluate(() =>
    [document.documentElement, ...document.querySelectorAll('.card, .entry, .roster, li')].every(
      el => el.scrollWidth <= el.clientWidth)), 'Fits across at ' + width);

  // The setting alone and admin rights alone must each leave the link hidden.
  await page.goto(base);
  await visible('#identity');
  assert(await page.isHidden('#connect-mac'));
  here.macs = true;
  you.owner = false;
  await page.reload();
  await visible('#identity .badge');
  assert(await page.isHidden('#connect-mac'));
  you.owner = true;
  await page.reload();
  await visible('#connect-mac');
  await fits();
  const refreshAccess = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  unavailable = true;
  await refreshAccess();
  await hidden('#connect-mac');
  unavailable = false;
  await refreshAccess();
  await visible('#connect-mac');
  await page.press('#connect-mac', 'Enter');
  await visible('#code');
  assert.equal(page.url(), base + '/mac');
  if (width <= 730) await page.click('#setup summary');
  assert.equal(await page.innerText('#address'), base);
  assert(await page.isHidden('#plain'));
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write'], { origin: base });
  await page.click('#copy');
  await page.getByText('Copied.').waitFor();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), base);
  assert.equal(await page.innerText('#code'), '012345');
  assert.equal(await page.innerText('#macs .status'), 'Offline');
  // Without a copy to hand out it says how to build one. With one, that is all it offers.
  assert.match(await page.innerText('#make'), /make -C mac\/host install/);
  assert.match(await page.innerText('#make'), /unavailable/);
  assert(await page.isHidden('#get'));
  await fits();
  state.app = { size: 2516582, least: '15.2', arch: 'arm64', signed: false };
  await visible('#get');
  assert(await page.isHidden('#make'));
  assert.equal(await page.getAttribute('#get a', 'href'), '/mac/app');
  assert.equal(await page.innerText('#about'), 'macOS 15.2 or later, Apple silicon, 2.4 MB');
  state.app = { ...state.app, built: '2026-12-01' };
  await page.getByText('macOS 15.2 or later, Apple silicon, 2.4 MB, built on December 1', { exact: true }).waitFor();
  assert.match(await page.innerText('#unsigned'), /Open Anyway/);
  await fits();
  const app = state.app;
  state.app = { least: app.least, size: app.size };
  await visible('#make');
  assert(await page.isHidden('#get') && await page.isHidden('#notice'));
  assert.equal(await page.innerText('#code'), '012345');
  state.app = { ...app, signed: true };
  await visible('#get');
  await hidden('#unsigned');
  state.app = { ...state.app, signed: false };
  await visible('#unsigned');

  await page.click('#approve');
  await hidden('#approve');
  assert.match(await page.innerText('#paired'), /Studio Mac.*bbbbbb/);
  assert(await page.isVisible('#address'), 'Keep the steps open through approval');
  await visible('#macs .live');
  assert.deepEqual(await page.locator('#macs bdi').allTextContents(), [name, name]);
  assert.deepEqual(await page.locator('#macs .badge').allTextContents(), ['aaaaaa', 'bbbbbb']);
  assert.deepEqual(await page.locator('#macs .status').allTextContents(), ['Offline', 'Connected']);
  // An older app is no fault. The row says it, and how to replace it is beside the download.
  assert(await page.isHidden('#replace'));
  state.macs[1].outdated = true;
  await page.waitForFunction(() => /newer app/.test(document.querySelector('#macs').textContent));
  assert.deepEqual(await page.locator('#macs .status').allTextContents(),
    ['Offline', 'Connected, a newer app is ready']);
  assert(await page.locator('#replace').evaluate(el => !el.hidden && /stays paired/.test(el.textContent)));
  await fits();
  // A local build can omit its version just like an older release.
  state.macs[1].outdated = null;
  await page.waitForFunction(() => /may be older/.test(document.querySelector('#macs').textContent));
  assert.deepEqual(await page.locator('#macs .status').allTextContents(),
    ['Offline', 'Connected, its app may be older']);
  assert(await page.isVisible('#replace'));
  await fits();
  state.macs[1].outdated = false;
  await hidden('#replace');
  assert.deepEqual(await page.locator('#macs .status').allTextContents(), ['Offline', 'Connected']);
  await fits();
  if (process.env.SNAPSHOTS) await page.screenshot({ fullPage: true,
    path: path.join(root, '../../../build', 'connect-a-mac-' + width + '.png') });

  // The next request arrives while the page is open. Keep the name as text.
  state.pending = { name: '<b>Book</b>', id: third, code: '987654' };
  await visible('#deny');
  assert.equal(await page.innerText('#code'), '987654');
  assert.equal(await page.innerText('#pending bdi'), state.pending.name);
  await page.click('#deny');
  await hidden('#deny');
  assert.equal(await page.locator('#macs li').count(), 2);

  // Cancel once, then remove just the connected Mac with that name.
  const remove = page.getByRole('button', { name: 'Remove Studio Mac (bbbbbb)' });
  await remove.click();
  assert.equal(posts.length, 2);
  await remove.click();
  await hidden('#macs .live');
  assert.equal(questions.length, 2);
  assert.equal(await page.innerText('#paired'), '');
  assert(questions.every(text => text.includes('bbbbbb')));
  assert.equal(await page.innerText('#macs .badge'), 'aaaaaa');
  assert.deepEqual(posts, [['approve', second], ['deny', third], ['remove', second]].map(
    ([action, id]) => ({ action, id, token: state.token, type: 'application/json' })));

  unavailable = true;
  await visible('#notice');
  assert.equal(await page.innerText('#notice'), 'The list is unavailable.');
  assert.equal(await page.locator('#macs button').count(), 0);
  unavailable = false;
  await visible('#macs button');
  assert(await page.isHidden('#notice'));

  assert.equal(await page.innerText('#paired'), '', 'Recovery did not pair a Mac');

  // The owner approves in another browser. This page may be open elsewhere,
  // with a different Mac selected. Keep focus there while the list grows.
  state.macs.push({ name: 'Kitchen', id: second, connected: true },
    { name: 'Workshop', id: third, connected: false });
  await page.reload();
  await visible('#macs li:nth-child(3)');
  if (width <= 730) {
    assert(await page.isVisible('#setup summary') && await page.isHidden('#address'));
    assert(await page.locator('#macs').evaluate(el => el.getBoundingClientRect().top < innerHeight));
    await page.press('#setup summary', 'Enter');
    await visible('#address');
    await page.press('#copy', 'Escape');
    await visible('#setup summary:focus-visible');
    assert(await page.isHidden('#address'));
  }
  assert.match(await page.innerText('#match'), /Mac ID/);
  const chosen = page.getByRole('button', { name: 'Remove Kitchen (bbbbbb)' });
  await chosen.focus();
  const fourth = 'd'.repeat(24);
  state.macs.push({ name, id: fourth, connected: true });
  await visible('#macs li:nth-child(4)');
  assert.equal(await page.innerText('#count'), '4');
  assert.match(await page.innerText('#paired'), /Studio Mac.*dddddd/);
  assert(await chosen.evaluate(button => document.activeElement === button));
  assert.equal(posts.length, 3);
  await fits();
  state.macs[2].name = 'W'.repeat(64);
  await page.reload();
  await visible('#macs li:nth-child(4)');
  await fits();

  const paired = state.macs;
  state.macs = [];
  await visible('#list-status');
  assert(await page.isVisible('#address') && await page.isHidden('#match'));
  state.macs = paired;

  // By plain http it says what is missing, and the address can be copied by hand.
  await page.route('http://qoo.invalid/**', route => {
    const at = new URL(route.request().url()).pathname;
    if (at === '/api/macs') return route.fulfill({ json: state });
    return route.fulfill({ path: path.join(root, at === '/mac' ? 'mac.html' : at.slice(1)) });
  });
  await page.goto('http://qoo.invalid/mac');
  await visible('#plain');
  if (width <= 730) await page.click('#setup summary');
  await page.click('#copy');
  await page.getByText('Selected.').waitFor();
  assert.equal(await page.evaluate(() => String(getSelection())), 'http://qoo.invalid');
  await fits();
  assert.deepEqual(errors, []);
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME, headless: true,
    args: ['--disable-background-networking', '--disable-sync', '--no-first-run'] });
  try {
    await Promise.all([
      browser.newPage({ viewport: { width: 1280, height: 900 } }).then(page => pairing(page, 1280)),
      browser.newPage({ colorScheme: 'dark', hasTouch: true, isMobile: true,
        viewport: { width: 390, height: 844 } }).then(page => pairing(page, 390))
    ]);
    console.log('PASS Mac page: owner link, approval, denial, same names, removal and reconnection');
  }
  finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
