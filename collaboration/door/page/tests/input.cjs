// Real noVNC, simulated RFB server and gateway. No listener or live screen.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const path = require('node:path');

const base = 'https://qoo.invalid';
const novnc = process.env.NOVNC || '/usr/share/novnc';

// RFB 3.8 with a single 800x600 display and optional continuous updates. After the
// handshake, record every key, pointer and clipboard message on this line.
function screen(ws, input, probes, sizes, areas, requests, offer) {
  const main = new URL(ws.url()).searchParams.get('screen') === 'main';
  const hello = Buffer.from('RFB 003.008\n');
  const init = Buffer.from([3, 32, 2, 88, 32, 24, 0, 1, 0, 255, 0, 255, 0, 255,
    16, 8, 0, 0, 0, 0, 0, 0, 0, 3, 81, 111, 111]);
  const replies = [Buffer.from([1, 1]), Buffer.alloc(4), init];
  ws.onMessage(data => {
    if (typeof data === 'string') {
      if (data.startsWith('here ')) {
        probes.push(data.slice(5));
        areas.push('here');
      }
      else if (!main && data.startsWith('size ')) sizes.push(data);
      else if (main || (data !== 'away' && !data.startsWith('size '))) input.push(data);
    } else if (replies.length) {
      const reply = replies.shift();
      if (offer && reply === init) setTimeout(() => ws.send(reply), 200);
      else ws.send(reply);
    } else {
      // A WebSocket frame can hold several RFB messages.
      while (data.length) {
        const type = data[0];
        const length = type === 2 ? 4 + 4 * data.readUInt16BE(2) :
          type === 6 ? 8 + data.readUInt32BE(4) : { 0: 20, 3: 10, 4: 8, 5: 6, 150: 10, 255: 12 }[type];
        assert(length && length <= data.length, 'Unexpected client message ' + type);
        if (type === 2 && offer) setTimeout(() => ws.send(Buffer.from([150])), 320);
        if (type === 3) requests.push([...data.subarray(0, length)]);
        if (type === 150) areas.push([...data.subarray(0, length)]);
        else if (type >= 4) input.push([...data.subarray(0, length)]);
        data = data.subarray(length);
      }
    }
  });
  ws.send(hello);
}

// Two overlapping Tight JPEGs. Decode the second one first, then check that
// the last tile wins and that neither decoded image is kept after the flip.
async function tiles(page, line, test) {
  const jpeg = await page.evaluate(() => {
    const c = document.createElement('canvas');
    c.width = c.height = 16;
    const ctx = c.getContext('2d');
    return ['red', 'blue'].map(color => {
      ctx.fillStyle = color;
      ctx.fillRect(0, 0, 16, 16);
      return Array.from(atob(c.toDataURL('image/jpeg').split(',')[1]), ch => ch.charCodeAt(0));
    });
  });
  const tile = (bytes, width = 16) => [0, 0, 0, 0, 0, width, 0, 16, 0, 0, 0, 7, 0x90,
    (bytes.length & 127) | 128, bytes.length >> 7, ...bytes];
  const update = (...parts) => line.send(Buffer.from([0, 0, 0, parts.length, ...parts.flat()]));
  if (test === 'fallback') {
    update(tile(jpeg[0]));
    await page.waitForFunction(() => document.querySelector('#display canvas')
      .getContext('2d').getImageData(5, 5, 1, 1).data[0] > 240);
    return;
  }
  await page.evaluate(waking => {
    const decode = window.createImageBitmap.bind(window);
    window.tiles = [];
    window.releaseTile = null;
    window.tileColors = () => {
      const ctx = document.querySelector('#display canvas').getContext('2d');
      const color = x => [...ctx.getImageData(x, 5, 1, 1).data].map(v => v > 127);
      return [color(5), color(21)];
    };
    if (waking) {
      const cover = document.querySelector('#cover');
      const observer = new MutationObserver(() => {
        if (!cover.hidden) return;
        window.firstColors = tileColors();
        observer.disconnect();
      });
      observer.observe(cover, { attributes: true, attributeFilter: ['hidden'] });
    }
    window.createImageBitmap = async blob => {
      const i = tiles.length;
      tiles.push(null);
      const image = tiles[i] = await decode(blob);
      if (!i) await new Promise(resolve => { window.releaseTile = resolve; });
      return image;
    };
  }, test === 'wake');
  // Copy the red square to the right, then paint the original blue.
  const copy = [0, 16, 0, 0, 0, 16, 0, 16, 0, 0, 0, 1, 0, 0, 0, 0];
  update(tile(jpeg[0]), copy, tile(jpeg[1]));
  if (test === 'resize') update([0, 0, 0, 0, 3, 33, 2, 88, 255, 255, 255, 33]); // 801 by 600
  await page.waitForFunction(() => window.releaseTile && tiles[1]);
  assert.equal(await page.evaluate(() => tiles[1].width), 16);
  if (test === 'disconnect') return;
  if (test === 'wake') assert(await page.isVisible('#cover'), 'Uncovered before the first tile');
  else assert.equal(await page.locator('#display canvas').evaluate(c => c.width), 800);
  await page.evaluate(() => releaseTile());
  await page.waitForFunction(() => tiles.every(image => !image.width));
  const expected = [[false, false, true, true], [true, false, false, true]];
  if (test === 'wake') {
    await page.waitForFunction(() => window.firstColors);
    assert.deepEqual(await page.evaluate(() => firstColors), expected, 'Incomplete first picture');
  } else {
    await page.waitForFunction(() => document.querySelector('#display canvas').width === 801);
    assert.deepEqual(await page.evaluate(() => tileColors()), expected, 'Resize overtook CopyRect');
  }

  // Bad dimensions and a rejected decode must both end the line cleanly.
  if (test === 'resize') update(tile(jpeg[0], 15));
  else update(tile(new Array(200).fill(0)));
  await page.locator('#lost').waitFor();
  if (test === 'resize') assert.equal(await page.evaluate(() => tiles[2].width), 0);
  console.log('PASS JPEG, CopyRect, bitmap release and', test === 'resize' ? 'resize and wrong size' : 'first reveal and failed decode');
}

async function phoneMouse(page, main, input, click, seen, renew) {
  const button = page.locator('#follow');
  const canvas = page.locator('#display canvas');
  const rect = await canvas.boundingBox();
  assert.equal(rect.height, main ? 750 : 360);
  assert(rect.y + rect.height <= (await page.locator('#controls').boundingBox()).y);
  const scale = rect.width / 800;
  const point = (x, y) => [rect.x + x * scale, rect.y + y * scale];
  const offered = () => button.evaluate(el => !el.hidden);
  await page.touchscreen.tap(...point(100, 120));
  await canvas.dispatchEvent('pointerdown', { pointerType: 'pen', clientX: 180, clientY: 100 });
  await click(...point(200, 100));
  assert(!await offered(), 'One mouse click, taps and pen should not offer capture');
  await canvas.evaluate(el => { el.requestPointerLock = undefined; });
  await click(...point(280, 200));
  assert(!await offered());
  assert.match(await page.textContent('#feedback'), /can’t let/);
  await canvas.evaluate(el => { delete el.requestPointerLock; });
  await click(...point(300, 200));
  assert(await offered());

  const followed = () => page.waitForSelector('#follow[aria-pressed=true]');
  const start = async () => {
    await button.evaluate(el => el.click());
    await followed();
  };
  const unlocked = async () => {
    await page.waitForFunction(() => !document.pointerLockElement &&
      document.getElementById('follow').getAttribute('aria-pressed') === 'false');
    assert.equal(await canvas.evaluate(el => getComputedStyle(el).cursor), 'default');
  };
  const send = (type, buttons = 0, movementX = 0, movementY = 0) =>
    canvas.dispatchEvent(type, { clientX: 7, clientY: 9, movementX, movementY, buttons, deltaY: 100 });
  const packets = async () => {
    await page.waitForTimeout(60);
    return input.splice(0).filter(m => m[0] === 5)
      .map(([, mask, a, b, c, d]) => [mask, a * 256 + b, c * 256 + d]);
  };
  await button.click();
  await page.waitForSelector('#follow[aria-pressed=true]');
  assert.match(await page.textContent('#feedback'), /Esc/);
  await packets();
  await send('mousemove', 0, 40 * scale, -20 * scale);
  await send('mousedown', 1);
  await send('mousemove', 1, 60 * scale, 40 * scale);
  await send('mouseup');
  await send('wheel');
  assert.deepEqual(await packets(), [[0, 340, 180], [1, 340, 180], [1, 400, 220],
    [0, 400, 220], [16, 400, 220], [0, 400, 220]]);
  await page.keyboard.press('Escape');
  await unlocked();

  // Re-enter without moving. Press at the last captured pixel.
  const press = async (x, y) => {
    await send('mousedown', 1);
    await send('mouseup');
    assert.deepEqual(await packets(), [[1, x, y], [0, x, y]]);
  };
  await start();
  await press(400, 220);

  // Motion is clamped to the picture. Drags are released at its edge
  // before focus or the connection is lost, including noVNC's capture.
  await send('mousemove', 0, -3000, 3000);
  await send('mousedown', 1);
  await page.evaluate(() => window.dispatchEvent(new Event('blur')));
  await unlocked();
  const bottom = Math.floor((rect.height - 1) / scale);
  assert.deepEqual(await packets(), [[0, 0, bottom], [1, 0, bottom], [0, 0, bottom]]);
  assert(!await page.locator('#noVNC_mouse_capture_elem').isVisible());

  const kept = () => page.evaluate(() => localStorage.getItem('qoo.followMouse'));
  // Locked mouse events target the canvas even over the stop button.
  await start();
  const stop = await button.boundingBox();
  const [x, y] = point(0, bottom);
  assert.equal(await kept(), 'yes');
  const gap = rect.y + rect.height + 1;
  await send('mousemove', 0, Math.round(stop.x + stop.width / 2 - x), Math.round(gap - y));
  assert(await page.locator('#bar.pointing').isVisible());
  for (let i = 0; i < Math.round(stop.y + stop.height / 2 - gap); i++) await send('mousemove', 0, 0, 1);
  assert(await page.locator('#bar.pointing').isVisible());
  await send('wheel'); // even under capture, never scroll behind the bar
  await send('mousedown', 1);
  await unlocked();
  assert(!await page.locator('#bar.pointing').count());
  const toolbar = await packets();
  assert(toolbar.length > 0 && toolbar.every(([mask]) => mask === 0),
    'Only moves should reach the screen on the way to the toolbar');
  assert.equal(await kept(), 'no');
  // A finger put the pointer elsewhere and the browser changed scale.
  await page.touchscreen.tap(...point(160, 240));
  const [, tx, ty] = (await packets()).at(-1);
  const size = page.viewportSize();
  await page.setViewportSize({ width: 750, height: 410 });
  await page.waitForFunction(w => document.querySelector('#display canvas').getBoundingClientRect().width !== w, rect.width);
  await start();
  await press(tx, ty);
  await button.evaluate(el => el.click());
  await unlocked();
  await page.setViewportSize(size);
  await page.waitForFunction(w => document.querySelector('#display canvas').getBoundingClientRect().width === w, rect.width);

  // A different framebuffer has no known pixel. Swallow the whole first click.
  await canvas.evaluate(el => el.width++);
  await start();
  await send('mousedown', 1);
  await send('mousemove', 1, 40, 30);
  await send('mouseup');
  const shown = await packets();
  assert.equal(shown.length, 1);
  assert.equal(shown[0][0], 0);
  await page.evaluate(() => document.exitPointerLock());
  await unlocked();
  await canvas.evaluate(el => el.width--);
  await click(...point(300, 200));
  await start();
  await page.focus('#typing');
  await unlocked();
  await canvas.focus();
  await start();
  await page.locator('#clipboard').evaluate(el => el.click());
  await unlocked();
  await page.click('#done');

  // It has worked once. After leaving the page the next click brings it back.
  const left = () => page.evaluate(() => window.dispatchEvent(new Event('blur')));
  const free = async () => {
    await page.waitForTimeout(150);
    assert.equal(await page.evaluate(() => document.pointerLockElement), null);
  };
  assert.equal(await kept(), 'no', 'Stop following the mouse turns it off');
  await click(...point(300, 200));
  await free();
  await start();
  await send('mousemove', 0, 5, 5);
  assert.equal(await kept(), 'yes');
  await page.keyboard.press('Escape');
  await unlocked();
  await click(...point(200, 150));
  await free(); // Esc holds until they have been away.
  await left();
  await packets();
  await click(...point(300, 200));
  await followed();
  assert.deepEqual((await packets()).filter(([mask], i, all) => mask || all[i - 1]?.[0]), [[1, 300, 200], [0, 300, 200]],
    'The click that brings it back still counts, once');
  await press(300, 200);
  await press(300, 200);
  await send('mousedown', 1);
  await unlocked();
  assert.match(await page.textContent('#feedback'), /without a button/);
  assert(!(await packets()).some(([mask]) => mask), 'A third click without movement is not sent');
  await click(...point(200, 150));
  await free();
  await renew(); // Away, and back to a new line and picture.
  assert(!await offered());
  await click(...point(160, 240));
  await followed();
  assert(await offered());
  await packets();
  await press(160, 240);
  await send('mousemove', 0, 5, 5);
  await button.evaluate(el => el.click());
  await unlocked();
  await left();
  await click(...point(300, 200));
  await free(); // Turned off.
  await packets();

  if (!main) {
    await start();
    await send('mousemove'); // Zero movement and drags alone don't help.
    await send('mousedown', 1);
    await send('mousemove', 1, 10, 10);
    await page.waitForFunction(() => !document.pointerLockElement, null, { timeout: 9000 });
    await unlocked();
    assert.match(await page.textContent('#feedback'), /without a button/);
    assert.equal((await packets()).at(-1)[0], 0);
  }

  await canvas.evaluate(el => {
    el.requestPointerLock = () => {
      document.dispatchEvent(new Event('pointerlockerror'));
      return Promise.reject(new Error('refused'));
    };
  });
  await button.evaluate(el => el.click());
  await unlocked();
  assert.match(await page.textContent('#feedback'), /didn’t let/);
  await canvas.evaluate(el => { delete el.requestPointerLock; });
  for (const x of [230, 240, 250]) await page.mouse.move(...point(x, 150));
  assert(!await offered(), 'Capture still offered after ordinary hover resumed');
  await click(...point(200, 100));
  await click(...point(300, 200));
  assert(await offered(), 'Capture should return when hover stops again');
  await start();
  await send('mousedown', 1);
  if (main) {
    await page.locator('#leave').evaluate(el => el.click());
    await page.waitForFunction(() => !document.pointerLockElement);
    assert(!await offered());
  } else {
    await seen(true);
    await unlocked();
    assert.equal((await packets()).at(-1)[0], 0);
  }
}

async function wideMouse(page, click, sizes) {
  const display = page.locator('#display');
  const check = async (width, height, touch = false, delay = 450) => {
    await page.waitForTimeout(delay);
    assert.equal((await display.boundingBox()).height, height);
    assert.deepEqual(sizes.splice(0), ['size ' + width + 'x' + height + '@1' + (touch ? '+touch' : '')]);
  };
  assert.equal((await display.boundingBox()).height, 800);
  await page.evaluate(() => plug(false));
  await check(1280, 734, true);
  await page.evaluate(() => plug(true));
  await check(1280, 800);
  await page.setViewportSize({ width: 880, height: 800 });
  await check(880, 734);
  // The toolbar stays docked at this width. Only the primary pointer changes.
  await page.evaluate(() => plug(false));
  await check(880, 734, true);
  await page.evaluate(() => plug(true));
  await check(880, 734);
  await page.setViewportSize({ width: 1280, height: 800 });
  await check(1280, 800);
  await page.waitForSelector('#quick');
  await page.click('#quick');
  await check(1280, 734, false, 900);
  await page.keyboard.press('Escape');
  await check(1280, 800);

  // A local click on the floating bar still reaches its button.
  const canvas = page.locator('#display canvas');
  await click(300, 200);
  await click(400, 300);
  await page.locator('#follow').evaluate(el => el.click());
  await page.waitForSelector('#follow[aria-pressed=true]');
  const clip = await page.locator('#clipboard').boundingBox();
  await canvas.dispatchEvent('mousemove', {
    movementX: Math.round(clip.x + clip.width / 2 - 400),
    movementY: Math.round(clip.y + clip.height / 2 - 300)
  });
  await page.waitForSelector('#bar.pointing');
  await canvas.dispatchEvent('mousedown', { buttons: 1 });
  await page.waitForSelector('#follow[aria-pressed=false]');
  assert(!await page.locator('#bar.pointing').count());
  await page.waitForSelector('#transfer[open]');
  assert.equal(await page.evaluate(() => localStorage.getItem('qoo.followMouse')), 'yes');
}

async function wheels(page, input, seen, wake, answer, click) {
  const canvas = page.locator('#display canvas');
  const wheel = (deltaY, options = {}) => canvas.dispatchEvent('wheel',
    { clientX: 180, clientY: 180, deltaY, ...options });
  const read = async () => {
    await page.waitForTimeout(60);
    return input.splice(0).filter(m => m[0] === 4 || m[0] === 5)
      .map(m => m[0] === 4 ? (m[1] ? m[7] : -m[7]) : m[1]);
  };

  // A quick tap on Desktop 1 after Move must not land on Desktop 2.
  // A second tap a few pixels away still makes a double click.
  for (const y of [194, 158, 161]) await page.touchscreen.tap(610, y);
  await page.waitForTimeout(60);
  assert.deepEqual(input.splice(0).filter(m => m[0] === 5 && m[1] === 1)
    .map(m => m[4] * 256 + m[5]), [194, 158, 158]);

  await wheel(-30);
  await wheel(1, { deltaMode: 1 });
  await wheel(0, { deltaMode: 2, deltaX: -1 });
  await wheel(-500, { deltaX: 500 });
  assert.deepEqual(await read(), [16, 0, 32, 0, 64, 0, 8, 0]);

  // A fine wheel can move the mouse a little. Measure drift from the
  // start of the gesture, even when each individual move is small.
  for (const clientX of [200, 201, 202, 203, 204]) await wheel(10, { clientX });
  assert.deepEqual(await read(), [16, 0]);
  for (const clientX of [220, 222, 224, 226, 229]) await wheel(10, { clientX });
  assert.deepEqual(await read(), []);
  await wheel(40, { clientX: 237 }); // exactly eight pixels from the new start
  assert.deepEqual(await read(), [16, 0]);

  // A partial step cannot finish after a pause, with different modifiers,
  // over another window or after a wake.
  await wheel(48);
  await page.waitForTimeout(400);
  await wheel(2);
  await wheel(48, { ctrlKey: true });
  await wheel(48);
  await wheel(2, { clientX: 420 });
  await wheel(48);
  await seen(true);
  await wake();
  await answer();
  await page.waitForSelector('#controls');
  await wheel(2);
  assert.deepEqual(await read(), []);
  await wheel(48);
  assert.deepEqual(await read(), [16, 0]);

  // Trackpad zoom has no physical keydown. Keep real Ctrl held across
  // both this gesture and noVNC's separate touch pinch.
  await wheel(-60, { ctrlKey: true });
  assert.deepEqual(await read(), [0xe3, 8, 0, -0xe3]);
  await canvas.focus();
  await page.keyboard.down('Control');
  await wheel(-60, { ctrlKey: true });
  await canvas.evaluate(el => {
    for (const [event, magnitudeX] of [['gesturestart', 100], ['gesturemove', 200], ['gestureend', 200]]) {
      el.dispatchEvent(new CustomEvent(event, { detail: {
        type: 'pinch', clientX: 180, clientY: 180, magnitudeX, magnitudeY: 0
      } }));
    }
  });
  assert.deepEqual((await read()).filter(Boolean), [0xe3, 8, 8]);
  await page.keyboard.up('Control');
  assert.deepEqual(await read(), [-0xe3]);

  await click(210, 200);
  await click(300, 200);
  await page.locator('#follow').evaluate(el => el.click());
  await page.waitForSelector('#follow[aria-pressed=true]');
  await canvas.dispatchEvent('mousemove', { movementX: 40, movementY: 20 });
  await read();
  await wheel(100, { ctrlKey: true });
  await page.waitForTimeout(60);
  assert.deepEqual(input.filter(m => m[0] === 5), [[5, 16, 1, 84, 0, 220], [5, 0, 1, 84, 0, 220]]);
  assert.deepEqual(await read(), [0xe3, 16, 0, -0xe3]);
}

async function hardwareKeys(page, line, input) {
  // As on wayvnc, negotiate QEMU extended keys. Observe the physical
  // scan codes even where noVNC uses different keysyms on a Mac.
  const update = Buffer.alloc(16);
  update.writeUInt16BE(1, 2);
  update.writeInt32BE(-258, 12);
  line.send(update);
  const canvas = page.locator('#display canvas');
  const keys = async () => {
    await page.waitForTimeout(60);
    return input.splice(0).filter(m => m[0] === 255).map(m => m[3] ? m[11] : -m[11]);
  };
  for (const [key, code, control] of [['Alt', 0x38, '#typing'], ['Meta', 0xdb, '#clipboard']]) {
    await canvas.focus();
    await page.keyboard.down(key);
    await page.focus(control);
    await page.keyboard.up(key);
    await canvas.focus();
    await page.keyboard.press('x');
    assert.deepEqual(await keys(), [code, -code, 0x2d, -0x2d], key + ' released before x');
  }

  // A German Z at the physical Y position. Leave translation to the chosen layout.
  await canvas.focus();
  for (const type of ['keydown', 'keyup'])
    await canvas.dispatchEvent(type, { code: 'KeyY', key: 'z', bubbles: true });
  assert.deepEqual(await keys(), [0x15, -0x15]);

  // While the socket is backed up only the first press and the release should queue.
  await page.evaluate(() => { window.pendingBytes = 512; });
  try {
    await page.keyboard.down('a');
    for (let i = 0; i < 30; i++) await page.keyboard.down('a');
    await page.keyboard.up('a');
    assert.deepEqual(await keys(), [0x1e, -0x1e]);
  } finally {
    await page.evaluate(() => { window.pendingBytes = 0; });
  }

  await page.keyboard.down('a');
  await page.keyboard.down('a'); // repeat while still held
  await page.evaluate(() => dispatchEvent(new Event('blur')));
  await page.keyboard.down('a'); // stale repeat after the browser released it
  await page.keyboard.up('a');
  assert.deepEqual(await keys(), [0x1e, 0x1e, -0x1e]);

  // On a Mac the keydown alone sends one tap. Leaving the picture
  // before keyup must not send another one.
  await page.keyboard.down('CapsLock');
  await page.focus('#typing');
  await page.keyboard.up('CapsLock');
  assert.deepEqual(await keys(), [0x3a, -0x3a]);
}

async function run(page, main, phone = false, trial) {
  if (trial) await page.addInitScript(mode => {
    window.trials = window.closedTrials = 0;
    window.createImageBitmap = async () => {
      window.trials++;
      if (mode === 'pending') return new Promise(() => {});
      if (mode === 'reject') throw new Error('Unsupported JPEG');
      return { width: 15, height: 16, close() { window.closedTrials++; } };
    };
  }, trial);
  const modules = new Set();
  const input = [], probes = [], lines = [], errors = [], sizes = [], areas = [], requests = [];
  if (phone === 'wide') await page.addInitScript(() => {
    const media = window.matchMedia.bind(window);
    const mouse = new EventTarget(), coarse = new EventTarget();
    window.plug = present => {
      mouse.matches = present;
      coarse.matches = !present;
      mouse.dispatchEvent(new Event('change'));
      coarse.dispatchEvent(new Event('change'));
    };
    window.matchMedia = query => query === '(any-pointer: fine)' ? mouse :
      query === '(pointer: coarse)' ? coarse : media(query);
    plug(true);
  });
  const here = { ok: true, people: [], main: true };
  if (main) {
    here.signin = true;
    here.you = { login: 'alex@example.com', name: 'Alex', state: 'in', admin: true, owner: true };
  }
  let delay;
  page.setDefaultTimeout(5000);
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    window.clipboardCalls = [];
    const record = method => () => { clipboardCalls.push(method); return Promise.resolve(); };
    Object.defineProperty(navigator, 'clipboard', { value: {
      read: record('read'), readText: record('readText'), write: record('write'), writeText: record('writeText')
    } });
    document.execCommand = command => { clipboardCalls.push(command); return false; };
  });
  await page.route('**/*', async route => {
    const { origin, pathname } = new URL(route.request().url());
    assert.equal(origin, base);
    if (pathname === '/api/here') {
      if (delay) await delay;
      return route.fulfill({ json: here });
    }
    if (/^\/novnc\/(core|vendor)\/[\w./-]+\.js$/.test(pathname)) {
      assert(!modules.has(pathname), 'Viewer requested twice on one page: ' + pathname);
      modules.add(pathname);
      return route.fulfill({ path: path.join(novnc, pathname.slice(7)), contentType: 'text/javascript' });
    }
    if (phone === 'keyboard' && pathname === '/page.js') {
      // A new page and an older door. This server still waits after each message.
      const source = require('node:fs').readFileSync(path.join(__dirname, '..', 'page.js'), 'utf8');
      return route.fulfill({ contentType: 'text/javascript',
        body: source.replace("const viewerBundle = ''", "const viewerBundle = '/novnc/core/rfb.js'") });
    }
    assert(['/', '/page.css', '/page.js'].includes(pathname));
    return route.fulfill({ path: path.join(__dirname, '..', pathname === '/' ? 'index.html' : pathname) });
  });
  await page.routeWebSocket('**/*', ws => {
    assert.equal(new URL(ws.url()).searchParams.get('screen'), main ? 'main' : 'own');
    if (main || phone === 'wide') assert(!new URL(ws.url()).searchParams.has('touch'));
    if (phone === 'keyboard') assert.equal(new URL(ws.url()).searchParams.get('rfb'), '3.8');
    lines.push(ws);
    screen(ws, input, probes, sizes, areas, requests, phone === 'keyboard');
  });
  const visible = selector => page.locator(selector).waitFor();
  const seen = hidden => page.evaluate(hidden => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: hidden });
    document.dispatchEvent(new Event('visibilitychange'));
  }, hidden);
  const reply = message => lines.at(-1).send(JSON.stringify(message));
  const answer = (id = probes.at(-1)) => reply({ to: 'here', ok: true, id,
    ...(main ? { screen: 'main' } : { screen: 'own', visit: 'first', key: 'test', touchSizes: true }) });
  const wake = async () => {
    const before = probes.length;
    await seen(false);
    await visible('#cover');
    assert.equal(probes.length, before + 1);
  };
  const attempt = async blocked => {
    const start = input.length;
    await page.mouse.click(80, 90);
    await page.keyboard.press('a');
    // Include a late commit and toolbar clicks even when hidden by the cover.
    await page.evaluate(() => {
      const field = document.getElementById('typing');
      field.focus();
      field.dispatchEvent(new InputEvent('input', { inputType: 'insertText', data: 'q' }));
      if (!document.getElementById('cover').hidden) {
        document.getElementById('clipboard').click();
        document.getElementById('get').click();
      }
    });
    await page.waitForTimeout(60); // Flush noVNC's throttled mouse events.
    const sent = input.slice(start);
    if (blocked) return assert.deepEqual(sent, [], 'Input while checking the screen');
    assert(sent.some(m => m[0] === 5 && m[1] === 1), 'Missing pointer down');
    assert(sent.some(m => m[0] === 5 && m[1] === 0), 'Missing pointer up');
    assert(sent.some(m => m[0] === 4 && m[1] === 1), 'Missing key down');
    assert(sent.some(m => m[0] === 4 && m[1] === 0), 'Missing key up');
    assert(sent.includes('type q'));
  };
  await page.goto(base);
  await page.evaluate(() => {
    // noVNC checks for own properties or an immediate prototype. Playwright
    // puts some WebSocket members further up the prototype chain.
    window.WebSocket = class extends WebSocket {
      constructor(...args) {
        super(...args);
        Object.defineProperty(this, 'bufferedAmount', { get: () => window.pendingBytes || 0 });
        // Like a native WebSocket the send method can be wrapped.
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
  if (!phone) await page.evaluate(main => {
    window.originalDecode = window.createImageBitmap;
    if (main) window.createImageBitmap = undefined;
  }, main);
  if (!main) await page.fill('#name', 'Alex');
  await page.click(main ? '#main' : '#join button');
  await visible('#state.live');
  await answer();
  if (trial) {
    assert.equal(await page.evaluate(() => window.trials), 1, 'Try JPEG once at page load');
    await tiles(page, lines.at(-1), 'fallback');
    assert.deepEqual(await page.evaluate(() => [window.trials, window.closedTrials]),
      [1, trial === 'wrong size' ? 1 : 0]);
    assert.equal(lines.length, 1);
    assert(await page.isVisible('#state.live'));
    assert.deepEqual(errors, []);
    console.log('PASS first JPEG with bitmap trial', trial);
    return;
  }
  // Even an unsolicited ServerCutText must leave the device clipboard alone.
  lines.at(-1).send(Buffer.from([3, 0, 0, 0, 0, 0, 0, 1, 65]));
  if (phone === 'keyboard') {
    // The offer takes longer than 250 ms but less than three handshake trips.
    for (let i = 0; i < 100 && !areas.some(Array.isArray); i++) await page.waitForTimeout(20);
    await hardwareKeys(page, lines.at(-1), input);
    assert.deepEqual(areas.filter(Array.isArray), [[150, 1, 0, 0, 0, 0, 3, 32, 2, 88]]);
    assert.deepEqual(requests, [], 'Asked for the first picture a second time');
    assert.deepEqual(errors, []);
    console.log('PASS held keys, repeat, focus changes and Mac Caps Lock');
    return;
  }
  if (!phone) await attempt(false);

  // The pointer is in the picture. The browser shows its own arrow as long as it
  // has not said where the mouse is while no button is down.
  const mouse = await page.context().newCDPSession(page);
  const send = (type, x, y, down) => mouse.send('Input.dispatchMouseEvent', {
    type, x, y, button: type === 'mouseMoved' && !down ? 'none' : 'left', buttons: down ? 1 : 0,
    clickCount: type === 'mouseMoved' ? 0 : 1, pointerType: 'mouse'
  });
  const click = async (x, y) => {
    await send('mousePressed', x, y, true);
    await send('mouseReleased', x, y, false);
  };
  if (phone === 'wheel') {
    await wheels(page, input, seen, wake, answer, click);
    assert.deepEqual(errors, []);
    console.log('PASS wheel, trackpad, pinch and captured scrolling');
    return;
  }
  if (phone) {
    const renew = async () => {
      await seen(true);
      await wake();
      await lines.at(-1).close({ code: 1013, reason: 'Try again in a moment.' });
      await visible('#retry:enabled');
      await page.click('#retry');
      await page.locator('#state.live').waitFor({ state: 'attached' });
      await answer();
      await visible('#controls');
    };
    if (phone === 'wide') await wideMouse(page, click, sizes);
    else await phoneMouse(page, main, input, click, seen, renew);
    assert.deepEqual(errors, []);
    console.log('PASS', phone === 'wide' ? 'wide touch screen with mouse' : main ? 'admin phone mouse' : 'personal phone mouse');
    return;
  }
  const cursor = () => page.evaluate(() => getComputedStyle(document.querySelector('#display canvas')).cursor);
  const presses = () => input.filter(m => m[0] === 5 && m[1] === 1).length;
  const pressed = presses();
  assert.equal(await cursor(), 'default', 'No arrow before the mouse was heard of');
  for (const x of [200, 260, 320, 380]) { // One word with each click, as a phone may do it.
    await send('mouseMoved', x, 200, false);
    await click(x, 200);
  }
  assert.equal(await cursor(), 'default', 'The arrow went although the mouse is heard of only with a click');
  for (const x of [390, 400, 410]) await send('mouseMoved', x, 200, false);
  assert.equal(await cursor(), 'none', 'Two pointers where the picture follows the mouse');
  await click(410, 200);
  await send('mousePressed', 410, 200, true);
  for (const x of [430, 470, 500]) await send('mouseMoved', x, 220, true);
  await send('mouseReleased', 500, 220, false);
  await click(500, 220);
  assert.equal(await cursor(), 'none', 'The arrow came back after a drag');
  await click(120, 300);
  assert(await page.locator('#follow').evaluate(el => el.hidden), 'Mouse capture offered on a desktop');
  assert.equal(await cursor(), 'default', 'No arrow although nobody said that the mouse went there');
  await send('mousePressed', 120, 300, true);
  for (const x of [140, 170, 200]) await send('mouseMoved', x, 300, true);
  await send('mouseReleased', 200, 300, false);
  assert.equal(await cursor(), 'default', 'The arrow went with a drag');
  await page.waitForTimeout(60); // Flush noVNC's throttled mouse events.
  const extra = presses() - pressed;

  // Without an offer at negotiation we still need the original request.
  for (let i = 0; i < 50 && !requests.length; i++) await page.waitForTimeout(20);
  assert.deepEqual(requests, [[3, 0, 0, 0, 0, 0, 3, 32, 2, 88]]);
  // Offer continuous updates. The server may resize while we are away.
  const full = [150, 1, 0, 0, 0, 0, 3, 32, 2, 88];
  areas.length = 0;
  const empty = [150, 1, 0, 0, 0, 0, 0, 0, 0, 0];
  lines.at(-1).send(Buffer.from([150]));
  // The browser knows before the WebSocket does. Do not queue any input
  // behind a stalled line, even if the tab goes away and comes back.
  const network = type => page.evaluate(type => window.dispatchEvent(new Event(type)), type);
  await page.keyboard.down('Shift');
  await send('mousePressed', 220, 140, true);
  await page.waitForTimeout(60);
  assert.deepEqual(areas.splice(0), [full]);
  const before = input.length, asked = probes.length;
  await network('offline');
  await visible('#cover');
  assert.equal(await page.innerText('#connection'), 'Waiting for the network…');
  await page.keyboard.up('Shift');
  await send('mouseReleased', 220, 140, false);
  await seen(true);
  await seen(false);
  await attempt(true);
  assert.equal(probes.length, asked);
  assert.deepEqual(input.slice(before), []);
  assert.deepEqual(areas.splice(0), [empty]);
  await network('online');
  await attempt(true);
  assert.equal(probes.length, asked + 1);
  const first = probes.at(-1);
  await network('offline');
  await answer(first);
  await attempt(true);
  await page.click('#check-line'); // no online event
  assert.equal(await page.innerText('#connection'), 'Reconnecting…');
  assert(await page.isHidden('#check-line'));
  await attempt(true);
  assert.equal(probes.length, asked + 2);
  await answer();
  await visible('#controls');
  await page.waitForTimeout(60);
  assert.deepEqual(input.slice(before).map(m => m.slice(0, 2)), [[4, 0], [5, 0]],
    'Only releases of input held before offline');
  assert.equal(lines.length, 1);
  assert.deepEqual(areas.splice(0), ['here', full, empty, 'here', full]);

  // Transfers require a deliberate request. Leave one reply in flight.
  await page.click('#clipboard');
  await page.click('#by-hand summary');
  await page.fill('#outgoing', 'sample');
  await page.click('#send');
  await reply({ to: 'clip', ok: true });
  await visible('#send:enabled');
  await page.click('#get');
  await reply({ to: 'copy', ok: true, text: 'résumé 🍵' });
  await visible('#incoming');
  assert.equal(await page.inputValue('#incoming'), 'résumé 🍵');
  await page.click('#get');
  await seen(true);
  await reply({ to: 'copy', ok: true, text: 'late' });
  // DesktopSize, 800 by 601. Keep the new size for the verified wake.
  lines.at(-1).send(Buffer.from([0, 0, 0, 1, 0, 0, 0, 0, 3, 32, 2, 89, 255, 255, 255, 33]));
  await attempt(true);

  // Socket first, then access.
  let release;
  delay = new Promise(resolve => { release = resolve; });
  await wake();
  const resized = [...full.slice(0, -1), 89];
  // A resize during a check already wants pictures. Hiding again cancels it.
  lines.at(-1).send(Buffer.from([0, 0, 0, 1, 0, 0, 0, 0, 3, 32, 2, 88, 255, 255, 255, 33]));
  await attempt(true);
  assert.deepEqual(areas.splice(0), [empty, empty, 'here', resized, full]);
  await seen(true);
  await wake();
  await answer();
  await attempt(true);
  assert.deepEqual(areas.splice(0), [empty, 'here', full]);
  release();
  delay = null;
  await visible('#controls');
  await attempt(false);
  assert.deepEqual(areas, []);
  await page.click('#clipboard');
  await page.click('#by-hand summary');
  for (const field of ['#outgoing', '#incoming']) assert.equal(await page.inputValue(field), '');
  await page.fill('#outgoing', 'unsent draft');

  // Access first, then socket.
  await seen(true);
  const access = page.waitForResponse(base + '/api/here');
  await wake();
  await (await access).finished();
  await attempt(true);
  assert.deepEqual(areas.splice(0), [empty, 'here', full]);
  await answer();
  await visible('#controls');
  await attempt(false);

  assert.deepEqual(areas, []);

  // Exercise an older browser on one line and a disconnect partway
  // through two decodes on the other, before replacing the viewer.
  await tiles(page, lines.at(-1), main ? 'fallback' : 'disconnect');
  await page.evaluate(() => { window.createImageBitmap = originalDecode; });

  // Lose the line mid-check. A delayed answer must not unlock its successor.
  await seen(true);
  await wake();
  const stale = probes.at(-1);
  await attempt(true);
  await lines.at(-1).close({ code: 1013, reason: 'Try again in a moment.' });
  await visible('#retry:enabled');
  await page.click('#retry');
  await page.locator('#state.live').waitFor({ state: 'attached' });
  if (!main) {
    await page.waitForFunction(() => !tiles[1].width);
    await page.evaluate(() => releaseTile());
    await page.waitForFunction(() => !tiles[0].width);
  }
  assert.equal(lines.length, 2);
  assert.deepEqual(areas.splice(0), [empty, 'here', full, 'here']);
  assert.notEqual(probes.at(-1), stale);
  await answer(stale);
  await attempt(true);
  await answer();
  await visible('#controls');
  await attempt(false);
  await page.click('#clipboard');
  await page.click('#by-hand summary');
  for (const field of ['#outgoing', '#incoming']) assert.equal(await page.inputValue(field), '');
  assert.deepEqual(areas, [], 'No subscription carried over to a new server');
  assert.deepEqual(input.filter(m => typeof m === 'string'),
    ['type q', 'clip sample', 'copy', 'copy', 'type q', 'type q', 'type q'], 'No deferred or repeated transfers');
  assert.equal(input.filter(m => m[0] === 4 && m[1] === 1).length, 5);
  assert.equal(presses() - extra, 5);
  assert(!input.some(m => m[0] === 6), 'Unexpected RFB clipboard write');
  assert.deepEqual(await page.evaluate(() => clipboardCalls), []);
  if (!main) {
    await seen(true);
    await wake();
    const id = probes.at(-1);
    await reply({ to: 'here', ok: true, id, screen: 'own', visit: 'first', fresh: true });
    for (let i = 0; i < 50 && !input.includes('front ' + id); i++) await page.waitForTimeout(10);
    assert(input.includes('front ' + id));
    await reply({ to: 'front', ok: true, id });
  }
  await tiles(page, lines.at(-1), main ? 'resize' : 'wake');
  // A browser that failed on a real tile gets the original decoder on Reconnect.
  await visible('#retry:enabled');
  await page.click('#retry');
  await page.locator('#state.live').waitFor({ state: 'attached' });
  await answer();
  await tiles(page, lines.at(-1), 'fallback');
  assert.equal(await page.evaluate(() => tiles.length), 3, 'Retried failed bitmap decoder');
  assert.equal(lines.length, 3);
  assert.deepEqual(errors, []);
  console.log('PASS', main ? 'admin' : 'personal', 'real noVNC key, pointer and text traffic, offline and online, both wake orders, replacement and manual clipboard only');
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME, headless: true,
    args: ['--disable-background-networking', '--disable-sync', '--no-first-run'] });
  try {
    for (const trial of ['reject', 'pending', 'wrong size']) {
      const page = await browser.newPage({ viewport: { width: 800, height: 600 } });
      await run(page, false, false, trial);
      await page.close();
    }
    for (const main of [false, true]) {
      const page = await browser.newPage({ viewport: { width: 800, height: 600 } });
      await run(page, main);
      await page.close();
      const phone = await browser.newPage({ hasTouch: true, deviceScaleFactor: 2,
        // Leave 66px for controls, retaining the same exact RFB pixel scales.
        viewport: main ? { width: 1000, height: 816 } : { width: 640, height: 426 } });
      await run(phone, main, true);
      await phone.close();
    }
    const touch = await browser.newPage({ hasTouch: true, viewport: { width: 800, height: 666 } });
    await run(touch, false, 'wheel');
    await touch.close();
    const mac = await browser.newPage();
    await mac.addInitScript(() => Object.defineProperty(navigator, 'platform', { value: 'MacIntel' }));
    await run(mac, false, 'keyboard');
    await mac.close();
    const wide = await browser.newPage({ hasTouch: true, viewport: { width: 1280, height: 800 } });
    await run(wide, false, 'wide');
    await wide.close();
  }
  finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
