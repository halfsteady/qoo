// A phone on its side, with its keyboard up: the strip of the picture that is
// left above it. Real noVNC and touches, a simulated RFB server and gateway.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const path = require('node:path');

const base = 'https://qoo.invalid';
const novnc = process.env.NOVNC || '/usr/share/novnc';
const upright = { width: 390, height: 844 }, side = { width: 844, height: 390 };
const typing = { width: 844, height: 230 }; // 160 points of it are keyboard

// RFB 3.8 at the size that the page asks for. Record the mouse, and the text.
function screen(ws, wide, high, mouse, said) {
  const size = n => [n >> 8, n & 255];
  const init = Buffer.from([...size(wide), ...size(high), 32, 24, 0, 1, 0, 255, 0, 255, 0, 255,
    16, 8, 0, 0, 0, 0, 0, 0, 0, 3, 81, 111, 111]);
  const replies = [Buffer.from([1, 1]), Buffer.alloc(4), init];
  ws.onMessage(data => {
    if (typeof data === 'string') return void said.push(data);
    if (replies.length) return ws.send(replies.shift());
    while (data.length) {
      const type = data[0];
      const length = type === 2 ? 4 + 4 * data.readUInt16BE(2) : { 0: 20, 3: 10, 4: 8, 5: 6, 150: 10 }[type];
      assert(length && length <= data.length, 'Unexpected client message ' + type);
      if (type === 5) mouse.push([data[1], data.readUInt16BE(2), data.readUInt16BE(4)]);
      data = data.subarray(length);
    }
  });
  ws.send(Buffer.from('RFB 003.008\n'));
}

async function open(browser, { viewport = side, main = false, overlay = false } = {}) {
  const page = await browser.newPage({ viewport, hasTouch: true, isMobile: true, deviceScaleFactor: 3 });
  const mouse = [], said = [], errors = [];
  let line;
  page.setDefaultTimeout(4000);
  page.on('pageerror', error => errors.push(error.stack));
  if (overlay) await page.addInitScript(() => {
    // A keyboard that covers the page instead of making it lower.
    const view = new EventTarget();
    let height;
    Object.defineProperties(view, { height: { get: () => height ?? innerHeight },
      offsetTop: { value: 0 }, scale: { value: 1 } });
    Object.defineProperty(window, 'visualViewport', { value: view });
    window.cover = now => { height = now; view.dispatchEvent(new Event('resize')); };
  });
  const here = { ok: true, people: [], main: true,
    ...(main && { signin: true, you: { login: 'alex@example.com', name: 'Alex', state: 'in', admin: true, owner: true } }) };
  await page.route('**/*', route => {
    const { pathname } = new URL(route.request().url());
    if (pathname === '/api/here') return route.fulfill({ json: here });
    const file = pathname.startsWith('/novnc/') ? path.join(novnc, pathname.slice(7)) :
      path.join(__dirname, '..', pathname === '/' ? 'index.html' : pathname);
    return route.fulfill({ path: file, ...(file.endsWith('.js') && { contentType: 'text/javascript' }) });
  });
  await page.routeWebSocket('**/*', ws => {
    line = ws;
    const asked = new URL(ws.url()).searchParams;
    const size = main ? [1600, 900] : ['width', 'height'].map(key => asked.get(key) * asked.get('scale'));
    screen(ws, ...size, mouse, said);
  });
  await page.goto(base);
  await page.evaluate(() => {
    // As in input.cjs: noVNC looks for these on the socket or its prototype.
    window.WebSocket = class extends WebSocket {
      constructor(...args) {
        super(...args);
        Object.defineProperty(this, 'send', { enumerable: true, writable: true, value: this.send });
        for (const key of ['close', 'binaryType', 'onerror', 'onmessage', 'onopen', 'protocol', 'readyState']) {
          if (Object.hasOwn(this, key)) continue;
          Object.defineProperty(this, key, {
            enumerable: true, get: () => super[key], set: value => { super[key] = value; }
          });
        }
      }
    };
  });
  if (!main) await page.fill('#name', 'Alex');
  await page.tap(main ? '#main' : '#join button');
  await page.waitForSelector('#state.live', { state: 'attached' });
  await page.waitForTimeout(350);
  const reply = message => line.send(JSON.stringify(message));
  const at = (place, app = 'Mousepad') => reply({ to: 'typing', ok: true, in: app, at: place });
  // Where the picture is, once it has stopped moving.
  const picture = async () => {
    await page.waitForTimeout(260);
    return page.evaluate(() => {
      const box = document.querySelector('#display canvas').getBoundingClientRect();
      return { top: Math.round(box.top), width: Math.round(box.width), height: Math.round(box.height),
        room: document.getElementById('display').clientHeight };
    });
  };
  const heard = async (what, ms = 700) => {
    for (let i = 0; i < ms / 20 && !said.includes(what); i++) await page.waitForTimeout(20);
    return said.splice(0);
  };
  const sizes = () => said.filter(message => message.startsWith('size '));
  const type = async () => {
    await page.locator('#quick:visible, #typing:visible').first().tap();
    assert.equal(await page.evaluate(() => document.activeElement.id), 'typing');
  };
  return { page, mouse, said, errors, reply, at, picture, heard, sizes, type };
}

// Every control is in sight, can be pressed and is over no other one.
const controls = page => page.evaluate(() => {
  const shown = [...document.querySelectorAll('#controls button, #touch')].filter(el => el.getClientRects().length);
  const boxes = shown.map(el => el.getBoundingClientRect());
  const good = boxes.every((a, i) => a.left >= 0 && a.right <= innerWidth && a.bottom <= innerHeight && a.height >= 40 &&
    shown[i].scrollWidth <= shown[i].clientWidth + 1 &&
    boxes.every((b, j) => j <= i || a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top));
  return [good, shown.map(el => el.id || el.dataset.key).join(' ')];
});

async function touch(page, fingers, from, by) {
  const client = await page.context().newCDPSession(page);
  const send = (type, y) => client.send('Input.dispatchTouchEvent',
    { type, touchPoints: y === undefined ? [] : fingers.map((x, id) => ({ x, y, id })) });
  await send('touchStart', from);
  for (let i = 1; i <= 10; i++) {
    await send('touchMove', from + by * i / 10);
    await page.waitForTimeout(16);
  }
  await send('touchEnd');
  await client.detach();
}

async function strip(browser) {
  const { page, mouse, said, errors, at, picture, heard, sizes, type } = await open(browser);
  const keys = 'Escape Tab ctrl ArrowLeft ArrowUp ArrowDown ArrowRight touch clipboard type-done';
  assert.deepEqual(await picture(), { top: 0, width: 844, height: 324, room: 324 });
  said.length = 0;
  await type();
  await page.setViewportSize(typing);
  // The picture is as wide as it was, and nothing of it is asked for again.
  let now = await picture();
  assert.deepEqual(now, { top: 0, width: 844, height: 324, room: 164 });
  assert.deepEqual(await controls(page), [true, keys]);
  assert.match(await page.innerText('#into'), /two fingers/);
  assert((await heard('typing')).includes('typing'));
  // The line they are in comes into sight, with some room below it.
  at(.77);
  assert.equal((await picture()).top, -129);
  await page.keyboard.insertText('m');
  assert.deepEqual(await heard('typing'), ['type m', 'typing']);
  at(.775);
  assert.equal((await picture()).top, -129, 'The same line stays where it is');
  await page.keyboard.press('Enter');
  await heard('typing');
  at(.85);
  assert.equal((await picture()).top, -155);

  // A tap goes to what is under the finger. It doesn't end Type, and what
  // they see doesn't move from under a second one.
  await page.waitForTimeout(600);
  mouse.length = 0;
  await page.touchscreen.tap(300, 20);
  await page.waitForTimeout(80);
  assert.deepEqual(mouse.find(([down]) => down), [1, 600, 350]);
  assert.equal(await page.evaluate(() => document.activeElement.id), 'typing');
  assert((await heard('typing')).includes('typing'));
  at(.54);
  assert.equal((await picture()).top, -155);
  await page.keyboard.insertText('n');
  await heard('typing');
  at(.54);
  assert.equal((await picture()).top, -147, 'Typing there shows some of what is above');

  // Two fingers move it, and only then scroll in the app. That place is right
  // for this line, and another one comes into sight again.
  mouse.length = 0;
  await touch(page, [300, 380], 40, 60);
  assert.equal((await picture()).top, -87);
  assert(!mouse.some(([down]) => down), 'Nothing is scrolled meanwhile');
  await touch(page, [300, 380], 130, -90);
  assert.equal((await picture()).top, -160);
  assert(!mouse.some(([down]) => down), 'Less than a step is left: ' + mouse);
  await touch(page, [300, 380], 150, -130);
  assert(mouse.some(([down]) => down === 16) && !mouse.some(([down]) => down === 8));
  await touch(page, [300, 380], 20, 110);
  assert.equal((await picture()).top, -50);
  await page.keyboard.insertText('o');
  await heard('typing');
  at(.54);
  at(.545);
  assert.equal((await picture()).top, -50);
  await page.keyboard.press('Enter');
  await heard('typing');
  at(.62);
  assert.equal((await picture()).top, -81);
  assert.equal(await page.innerText('#into'), 'Typing in Mousepad');
  if (process.env.QOO_PREVIEW) await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-strip.png') });

  // Another window has the keys now, without a tap of theirs.
  at(.1, 'Calendar');
  assert.equal((await picture()).top, -4);
  assert.equal(await page.innerText('#into'), 'Typing in Calendar');
  at(null, null);
  assert.equal((await picture()).top, -4);
  assert.equal(await page.innerText('#into'), 'Tap where you want to type');

  // A word is in the field until it is whole.
  await page.evaluate(() => document.getElementById('typing').dispatchEvent(new CompositionEvent('compositionstart')));
  assert(await page.evaluate(() => getComputedStyle(document.getElementById('into')).visibility === 'hidden'));
  await page.evaluate(() => document.getElementById('typing').dispatchEvent(new CompositionEvent('compositionend', { data: 'word' })));
  assert(await page.evaluate(() => getComputedStyle(document.getElementById('into')).visibility === 'visible'));
  assert((await heard('type word')).includes('type word'));

  // Done: all is as before, also if the keyboard takes its time to go.
  await page.tap('#type-done');
  assert.equal(await page.evaluate(() => document.activeElement.tagName), 'CANVAS');
  await page.setViewportSize({ width: 844, height: 300 });
  await page.waitForTimeout(450);
  await page.setViewportSize(side);
  assert.deepEqual(await picture(), { top: 0, width: 844, height: 324, room: 324 });
  await page.waitForTimeout(900);
  assert.deepEqual(sizes(), []);
  said.length = 0;
  await page.waitForTimeout(2700);
  assert(!said.includes('typing'), 'Nobody asks any more');
  assert(!(await controls(page))[1].includes('type-done'));
  assert(!await page.evaluate(() => document.getElementById('screen').classList.contains('strip')));

  // The next time it says at once what they type in.
  await type();
  await page.setViewportSize(typing);
  await heard('typing');
  at(.2);
  await picture();
  assert.equal(await page.innerText('#into'), 'Typing in Mousepad');
  assert.deepEqual(errors, []);
  await page.close();
}

// Turned with the keyboard up there is no picture from before to keep.
async function turned(browser) {
  const { page, said, errors, picture, heard, sizes, type } = await open(browser, { viewport: upright });
  await type();
  await page.setViewportSize({ width: 390, height: 524 });
  await page.waitForTimeout(450);
  const tall = (await picture()).room;
  assert(tall > 300 && sizes().at(-1) === 'size 390x' + tall + '@2', 'There is room enough when it is upright');
  assert(!said.includes('typing'));
  assert((await controls(page))[1].includes('leave'));
  said.length = 0;
  await page.setViewportSize(typing);
  await page.waitForTimeout(450);
  assert.deepEqual([sizes(), (await picture()).room], [['size 844x240@2'], 164]);
  assert((await heard('typing')).includes('typing'));
  // An answer that never comes leaves the picture to them.
  await touch(page, [300, 380], 140, -50);
  await page.setViewportSize({ width: 390, height: 524 });
  await page.waitForTimeout(450);
  assert.equal(sizes().at(-1), 'size 390x' + tall + '@2');
  assert.equal(await page.evaluate(() => document.querySelector('#display > div').style.transform), '');
  assert.deepEqual(errors, []);
  await page.close();
}

async function covered(browser) {
  const { page, said, errors, at, picture, type } = await open(browser, { overlay: true });
  await type();
  said.length = 0;
  await page.evaluate(() => cover(230));
  at(.9);
  assert.deepEqual(await picture(), { top: -160, width: 844, height: 324, room: 164 });
  assert((await controls(page))[0]);
  await page.evaluate(() => cover());
  assert.deepEqual(await picture(), { top: 0, width: 844, height: 324, room: 324 });
  assert.deepEqual(said.filter(message => message !== 'typing'), []);
  assert.deepEqual(errors, []);
  await page.close();
}

// The main screen is as large as it is: its picture stays as it was too.
async function shared(browser) {
  const { page, errors, at, picture, heard, type } = await open(browser, { main: true });
  const before = await picture();
  assert.equal(before.height, 324);
  await type();
  await page.setViewportSize(typing);
  assert((await heard('typing')).includes('typing'));
  at(.5);
  assert.deepEqual(await picture(), { ...before, top: -42, room: 164 });
  assert((await controls(page))[0]);
  await page.tap('#type-done');
  await page.setViewportSize(side);
  assert.deepEqual(await picture(), before);
  assert.deepEqual(errors, []);
  await page.close();
}

// The smallest phones, and room for everything on a large one.
async function widths(browser) {
  // (The first is upright, and has as little room for its two rows.)
  for (const [width, height, keyboard] of [[320, 568, 260], [568, 320, 150], [640, 360, 170], [667, 375, 200], [932, 430, 200]]) {
    const { page, errors, at, picture, heard, type } = await open(browser, { viewport: { width, height } });
    const before = await picture();
    await type();
    await page.setViewportSize({ width, height: height - keyboard });
    assert((await heard('typing')).includes('typing'));
    at(.5, 'LibreOffice Writer');
    const now = await picture();
    assert(now.width === width && now.height === before.height, width + ': ' + JSON.stringify(now));
    assert(now.room === before.room - keyboard || (width === 320 && now.room < 240), width + ': ' + JSON.stringify(now));
    const [good, which] = await controls(page);
    assert(good && which.endsWith('touch clipboard type-done'), width + ': ' + which);
    if (width < 620) assert.equal(await page.innerText('#into'), 'LibreOffice Writer');
    if (process.env.QOO_PREVIEW) await page.screenshot({ path: path.join(process.env.QOO_PREVIEW, 'qoo-strip-' + width + '.png') });
    assert.deepEqual(errors, []);
    await page.close();
  }
}

// One finger that goes a short way draws or moves something. It is no tap, and
// two fingers that come down a little apart are still two.
async function strokes(browser) {
  const { page, mouse, errors } = await open(browser, { viewport: upright });
  const box = await page.evaluate(() => {
    const { left, top, width } = document.querySelector('#display canvas').getBoundingClientRect();
    return { left, top, k: document.querySelector('#display canvas').width / width };
  });
  const client = await page.context().newCDPSession(page);
  const send = (type, ...at) => client.send('Input.dispatchTouchEvent',
    { type, touchPoints: at.map(([x, y], id) => ({ x: box.left + x, y: box.top + y, id })) });
  // What came of it: where the button went down and where it was let go, in CSS pixels.
  const came = async () => {
    await page.waitForTimeout(120);
    const all = mouse.splice(0), at = ([, x, y]) => [Math.round(x / box.k), Math.round(y / box.k)];
    const down = all.findIndex(([buttons]) => buttons), up = all.findIndex(([buttons], i) => i > down && !buttons);
    return down < 0 ? [] : [all[down][0], at(all[down]), at(all[up] ?? all.at(-1)), up - down];
  };
  const go = async (from, to, steps, ms) => {
    await send('touchStart', from);
    for (let i = 1; i <= steps; i++) {
      await send('touchMove', from.map((v, j) => v + (to[j] - v) * i / steps));
      await page.waitForTimeout(ms);
    }
  };
  mouse.length = 0;
  // Slowly, by a little: it follows from where the finger came down.
  await go([100, 200], [120, 200], 10, 30);
  await send('touchEnd');
  let [button, from, to, n] = await came();
  assert.deepEqual([button, from, to], [1, [100, 200], [120, 200]]);
  assert(n > 2, 'It follows the finger: ' + n);
  // In a moment, such as the dot of an i.
  await go([100, 300], [100, 318], 2, 10);
  await send('touchEnd');
  assert.deepEqual((await came()).slice(0, 3), [1, [100, 300], [100, 318]]);
  // There and back before anybody could tell: it was where it was, and that is no tap.
  for (const back of [300, 306]) {
    await send('touchStart', [100, 300]);
    await send('touchMove', [100, 316]);
    await send('touchMove', [100, 332]);
    await send('touchMove', [100, back]);
    await send('touchEnd');
    await page.waitForTimeout(120);
    const way = mouse.splice(0).filter(([buttons]) => buttons).map(([, x, y]) => Math.round(x / box.k) + ',' + Math.round(y / box.k));
    assert.deepEqual(way.filter((at, i) => at !== way[i - 1]), ['100,300', '100,332', '100,' + back], 'There and back: ' + JSON.stringify(way));
  }
  // It goes a little, and then rests: that is no long press, which would be the other button.
  await go([200, 300], [214, 300], 2, 10);
  await page.waitForTimeout(250);
  assert.deepEqual((await came()).slice(0, 3), [1, [200, 300], [214, 300]]);
  await page.waitForTimeout(900);
  await send('touchEnd');
  await page.waitForTimeout(120);
  const rest = mouse.splice(0);
  assert(rest.every(([buttons, x, y]) => buttons < 2 && Math.abs(x / box.k - 214) < 1 && Math.abs(y / box.k - 300) < 1) && !rest.at(-1)[0], JSON.stringify(rest));
  // A finger that trembles taps.
  await page.waitForTimeout(600);
  await go([200, 400], [207, 404], 3, 60);
  await send('touchEnd');
  const tap = await came();
  assert.deepEqual([tap[0], tap[1]], [1, tap[2]], 'A tap is in one place');
  // And one that rests asks for the menu.
  await page.waitForTimeout(600);
  await send('touchStart', [200, 200]);
  await page.waitForTimeout(1150);
  await send('touchEnd');
  assert.deepEqual((await came()).slice(0, 3), [4, [200, 200], [200, 200]]);
  // The second finger comes a moment after the first, which has moved by then.
  for (const late of [50, 190]) {
    await page.waitForTimeout(300);
    mouse.length = 0;
    await send('touchStart', [150, 400]);
    await send('touchMove', [150, 416]);
    await page.waitForTimeout(late);
    await send('touchStart', [150, 416], [230, 400]);
    for (let i = 1; i <= 10; i++) {
      await send('touchMove', [150, 416 + i * 12], [230, 400 + i * 12]);
      await page.waitForTimeout(16);
    }
    await send('touchEnd');
    const wheel = mouse.filter(([buttons]) => buttons);
    assert(wheel.length && wheel.every(([buttons]) => buttons & 0x78), late + ', two fingers scroll: ' + JSON.stringify(mouse));
  }
  assert.deepEqual(errors, []);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME, headless: true,
    args: ['--disable-background-networking', '--disable-sync', '--no-first-run'] });
  try {
    const wrong = [];
    // Two pages at a time.
    await Promise.all([[strip, strokes], [turned, covered, shared, widths]].map(async tests => {
      for (const test of tests) await test(browser).catch(error => wrong.push(error.stack));
    }));
    if (wrong.length) throw new Error(wrong.join('\n'));
  } finally { await browser.close(); }
  console.log('PASS typing on a phone that lies on its side: full width, the line in sight, two fingers, Done, turning, ' +
    'a keyboard that covers the page, the main screen and every width; and a finger that goes only a little way');
})().catch(error => { console.error(error.message); process.exitCode = 1; });
