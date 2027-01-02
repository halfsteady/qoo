// Offline. A picture we make here, a fake door and no access to the OS clipboard.
const { chromium, webkit } = require('playwright-core');
const assert = require('node:assert/strict');
const { existsSync } = require('node:fs');
const path = require('node:path');

const mock = `
export default class RFB extends EventTarget {
  constructor(target, socket) {
    super();
    this.socket = socket;
    target.append(document.createElement('canvas'));
    socket.addEventListener('message', event => {
      if (typeof event.data === 'string') throw Error('Text reached RFB');
      this.dispatchEvent(new Event('connect'));
    });
  }
  focus() {}
  sendKey() {}
  disconnect() { this.socket.close(); }
}`;

const note = Buffer.from('Private camera note\0');

// A sideways JPEG. EXIF says to turn it clockwise, putting the sky above the lake.
// Grain keeps the PNG large enough to need more than one message.
async function photo(page) {
  const data = await page.evaluate(() => {
    const canvas = document.createElement('canvas');
    canvas.width = 800;
    canvas.height = 480;
    const ctx = canvas.getContext('2d');
    ctx.translate(0, 480);
    ctx.rotate(-Math.PI / 2);
    const sky = ctx.createLinearGradient(0, 0, 0, 480);
    sky.addColorStop(0, '#ee8759');
    sky.addColorStop(1, '#ffe7a6');
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, 480, 800);
    ctx.fillStyle = '#fff9d2';
    ctx.beginPath();
    ctx.arc(300, 300, 70, 0, 2 * Math.PI);
    ctx.fill();
    for (const [n, colour] of ['#bc6963', '#794d60', '#303953'].entries()) {
      ctx.fillStyle = colour;
      for (let x = 0; x < 480; x++) {
        ctx.fillRect(x, 355 + n * 60 + 33 * Math.sin(x / 86 + n * 3) + 13 * Math.cos(x / 32), 1, 260);
      }
    }
    ctx.fillStyle = '#0b626f';
    ctx.fillRect(0, 540, 480, 260);
    ctx.fillStyle = '#ffa46d';
    for (let i = 0; i < 30; i++) ctx.fillRect(285 + 10 * Math.sin(i), 540 + i * 6, 32 - i, 3);
    const image = ctx.getImageData(0, 0, 800, 480);
    let seed = 13;
    for (let i = 0; i < image.data.length; i += 4) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      for (let c = 0; c < 3; c++) image.data[i + c] += (seed >>> 28) - 8;
    }
    ctx.putImageData(image, 0, 0);
    return canvas.toDataURL('image/jpeg', .94).split(',')[1];
  });
  const jpeg = Buffer.from(data, 'base64');
  // Little endian TIFF. IFD0 contains ImageDescription and Orientation=6.
  const tiff = Buffer.from('49492a000800000002000e010200000000002600000012010300010000000600000000000000', 'hex');
  tiff.writeUInt32LE(note.length, 14);
  const exif = Buffer.concat([Buffer.from('Exif\0\0'), tiff, note]);
  const header = Buffer.from([255, 225, 0, 0]);
  header.writeUInt16BE(exif.length + 2, 2);
  return { name: 'Lake.jpg', mimeType: 'image/jpeg',
    buffer: Buffer.concat([jpeg.subarray(0, 2), header, exif, jpeg.subarray(2)]) };
}

async function open(browser, width, height, features = {}, protocol = 'https') {
  const phone = width <= 800;
  const page = await browser.newPage({ viewport: { width, height }, hasTouch: phone, isMobile: phone });
  page.setDefaultTimeout(5000);
  const errors = [], sent = [];
  let socket;
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(getPicture => {
    window.calls = [];
    window.sample = 'Two lines\n茶';
    Object.defineProperty(navigator, 'clipboard', { value: {
      async readText() { calls.push('text'); return sample; },
      async writeText() { calls.push('write'); },
      async read() {
        calls.push('read');
        return [{ types: window.png ? ['text/plain', 'image/png'] : ['text/plain'],
          async getType(type) {
            return type === 'image/png' ? window.png : new Blob([sample], { type });
          } }];
      }
    } });
    if (!getPicture) return;
    let trusted = false;
    window.addEventListener('click', event => { trusted = event.isTrusted; }, true);
    window.addEventListener('click', () => { trusted = false; });
    navigator.clipboard.write = async items => {
      const item = items[0];
      calls.push(trusted && items.length === 1 && item instanceof ClipboardItem ? item.types.join() : 'invalid');
      if (window.refuse) throw new Error('Refused');
      try { window.copied = await item.getType(item.types[0]); }
      catch (error) { window.cancelled = true; throw error; }
    };
  }, features.getPicture === true);
  await page.route('**/*', route => {
    const { pathname } = new URL(route.request().url());
    if (pathname === '/api/here') return route.fulfill({ json: { ok: true, people: [], main: true } });
    if (pathname === '/novnc/core/rfb.js') return route.fulfill({ contentType: 'text/javascript', body: mock });
    if (!['/', '/index.html', '/page.js', '/page.css'].includes(pathname)) return route.abort();
    return route.fulfill({ path: path.join(__dirname, '..', pathname === '/' ? 'index.html' : pathname) });
  });
  const reply = data => socket.send(JSON.stringify(data));
  await page.routeWebSocket('**/*', ws => {
    socket = ws;
    ws.onMessage(message => {
      if (message.startsWith('here ')) reply({ to: 'here', id: message.slice(5), ok: true,
        screen: phone ? 'own' : 'main', visit: 'one', homeHint: true, ...features });
      else if (!message.startsWith('size ')) sent.push(message);
    });
    ws.send(Buffer.from('ready'));
  });
  if (features.getPicture === true) {
    const localTime = await page.evaluate(() => new Date(2026, 5, 7, 8, 9).getTime());
    await page.clock.setFixedTime(localTime);
  }
  await page.goto(protocol + '://qoo.invalid');
  if (phone) await page.fill('#name', 'Alex');
  await page.click(phone ? '#join button' : '#main');
  await page.waitForSelector('#state.live', { state: 'attached' });
  const clipboard = () => page.locator('#clipboard:visible, #quick-clipboard:visible').first().click();
  await clipboard();
  await page.waitForSelector('#transfer');
  const next = async () => {
    for (let i = 0; i < 200 && !sent.length; i++) await page.waitForTimeout(20);
    assert(sent.length, 'Expected a message from Clipboard');
    return sent.shift();
  };
  const shot = async name => {
    assert(await page.locator('#transfer').evaluate(el =>
      el.scrollWidth <= el.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth),
    width + ': Clipboard fits across at ' + name);
    if (process.env.QOO_PREVIEW) await page.screenshot({ scale: 'css', path: path.join(
      process.env.QOO_PREVIEW, ['picture', browser.browserType().name(), width, name].join('-') + '.png') });
  };
  return { page, sent, errors, next, reply, shot, clipboard };
}

async function text({ page, next, reply }) {
  await page.click('#paste-device');
  assert.equal(await next(), 'clip Two lines\n茶');
  reply({ to: 'clip', ok: true });
  await page.locator('#sent-direct').filter({ hasText: /Sent/ }).waitFor();
}

async function pick({ page, sent }, file) {
  const chooser = page.waitForEvent('filechooser');
  await page.click('#pick-picture');
  await (await chooser).setFiles(file);
  await page.waitForSelector('#picture-send:enabled');
  await page.waitForSelector('#picture-preview');
  assert.match(await page.innerText('#picture-size'), /480\s*×\s*800/);
  assert.equal(sent.length, 0, 'Picking a picture must not send it');
}

async function start({ page, next }) {
  await page.click('#picture-send');
  const match = /^picture (\d{1,9}) start ([1-9]\d*)$/.exec(await next());
  assert(match, 'Expected picture ID start BYTES');
  await page.waitForSelector('#picture-progress');
  return { id: match[1], total: Number(match[2]) };
}

async function send(session, multipart = true) {
  const { page, next, reply, shot } = session;
  const { id, total } = await start(session);
  assert(total <= 8 * 1024 * 1024);
  if (multipart) assert(total > 48 * 1024, 'Expected a multi-part PNG');
  const parts = [];
  let received = 0;
  const ack = () => reply({ to: 'picture', id, ok: true, received });
  ack();
  while (received < total) {
    const frame = await next(), prefix = 'picture ' + id + ' more ';
    assert(frame.startsWith(prefix), 'Expected a chunk of the same picture');
    const encoded = frame.slice(prefix.length), part = Buffer.from(encoded, 'base64');
    assert(part.length && part.length <= 48 * 1024 && part.toString('base64') === encoded);
    parts.push(part);
    received += part.length;
    ack();
    if (multipart && parts.length === 1) {
      await page.waitForFunction(() => {
        const progress = document.getElementById('picture-progress');
        return progress.position > 0 && progress.position < 1;
      });
      await shot('sending');
    }
  }
  assert.equal(received, total);
  assert.equal(await next(), 'picture ' + id + ' send');
  const status = page.locator('#picture-status');
  assert(!/Sent\./.test(await status.innerText()), 'Wait for the final acknowledgement');
  ack();
  await status.filter({ hasText: 'Sent. Paste it in the app.' }).waitFor();
  if (multipart) await shot('after');
  return Buffer.concat(parts);
}

function checkPNG(png, width, height) {
  assert.deepEqual(png.subarray(0, 8), Buffer.from('89504e470d0a1a0a', 'hex'));
  assert.deepEqual([png.readUInt32BE(16), png.readUInt32BE(20)], [width, height]);
  assert.equal(png.includes(note), false);
  for (let i = 8; i < png.length; i += 12 + png.readUInt32BE(i)) {
    assert(!['eXIf', 'tEXt', 'zTXt', 'iTXt'].includes(png.toString('ascii', i + 4, i + 8)));
  }
}

async function checkPhoto(page, png) {
  checkPNG(png, 480, 800);
  const [width, height, sky, lake] = await page.evaluate(async encoded => {
    const img = new Image();
    img.src = 'data:image/png;base64,' + encoded;
    await img.decode();
    const canvas = document.createElement('canvas');
    canvas.width = img.width;
    canvas.height = img.height;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(img, 0, 0);
    const red = y => ctx.getImageData(100, y, 1, 1).data[0];
    return [img.width, img.height, red(50), red(750)];
  }, png.toString('base64'));
  assert.deepEqual([width, height], [480, 800]);
  assert(sky > 200 && lake < 50, 'The JPEG orientation was applied exactly once');
}

async function cancel(session, file) {
  const { page, sent, next, reply } = session;
  await pick(session, file);
  await page.click('#picture-cancel');
  await page.waitForSelector('#picture-preview', { state: 'hidden' });
  assert.equal(sent.length, 0, 'No socket traffic when cancelling a preview');
  await pick(session, file);
  const { id } = await start(session);
  reply({ to: 'picture', id, ok: true, received: 0 });
  const chunk = await next();
  assert(chunk.startsWith('picture ' + id + ' more '));
  await page.click('#picture-cancel');
  assert.equal(await next(), 'picture ' + id + ' cancel');
  await page.waitForSelector('#picture-progress', { state: 'hidden' });
  await pick(session, file);
  const again = await start(session);
  assert.notEqual(id, again.id);
  reply({ to: 'picture', id, ok: true, received: Buffer.from(chunk.split(' ')[3], 'base64').length });
  reply({ to: 'picture', id: again.id, ok: false, error: 'Screen locked.' });
  await page.locator('#picture-status').filter({ hasText: 'Screen locked.' }).waitFor();
  assert.equal(sent.length, 0, 'No continuation after a late reply or refusal');
  assert(await page.isHidden('#picture-preview'));
  await pick(session, file);
  assert(await page.isDisabled('#copy-device') && await page.isDisabled('#get'));
  const closing = await start(session);
  await page.keyboard.press('Escape');
  assert.equal(await next(), 'picture ' + closing.id + ' cancel');
  reply({ to: 'picture', id: closing.id, ok: true, received: 0 });
  await session.clipboard();
  assert(await page.isEnabled('#copy-device') && await page.isEnabled('#get'));
  assert.equal(sent.length, 0);
}

// One clipboard item supplies both formats. The device paste button must
// preview the resized image and leave the accompanying text alone.
async function paste(session) {
  const { page, sent } = session;
  await page.evaluate(async () => {
    calls.length = 0;
    const canvas = document.createElement('canvas');
    canvas.width = 5120;
    canvas.height = 800;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#0b626f';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    window.png = await new Promise(done => canvas.toBlob(done));
    document.querySelector('#paste-device').click();
  });
  assert.deepEqual(await page.evaluate(() => calls), []);
  await page.click('#paste-device');
  await page.waitForSelector('#picture-send:enabled');
  assert.deepEqual(await page.evaluate(() => calls), ['read']);
  assert.match(await page.innerText('#picture-size'), /4096\s*×\s*640/);
  assert.equal(sent.length, 0);
  if (page.viewportSize().width === 1280) {
    checkPNG(await send(session, false), 4096, 640);
    return;
  }
  await page.keyboard.press('Escape');
  await session.clipboard();
  assert(await page.isHidden('#picture-preview'));
  assert.equal(sent.length, 0);
}

// A photo can fit the dimensions and still exceed the byte limit.
async function largePhoto({ page, sent }) {
  const original = await page.evaluate(async () => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1800;
    const ctx = canvas.getContext('2d');
    const pixels = ctx.createImageData(canvas.width, canvas.height);
    let seed = 34567;
    for (let i = 0; i < pixels.data.length; i++) {
      seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
      pixels.data[i] = i % 4 === 3 ? 255 : seed >>> 24;
    }
    ctx.putImageData(pixels, 0, 0);
    window.png = await new Promise(done => canvas.toBlob(done));
    return window.png.size;
  });
  assert(original > 8 * 1024 * 1024);
  await page.click('#paste-device');
  await page.waitForSelector('#picture-send:enabled', { timeout: 15000 });
  const [width, height, size] = await page.locator('#picture-preview').evaluate(async canvas =>
    [canvas.width, canvas.height, (await new Promise(done => canvas.toBlob(done))).size]);
  assert(width === height && width < 1800 && width > 0 && size <= 8 * 1024 * 1024);
  await page.click('#picture-cancel');
  assert.equal(sent.length, 0);
}

async function request({ next }, command) {
  const match = /^get-picture ([1-9]\d{0,8}) (formats|start)$/.exec(await next());
  assert(match && match[2] === command, 'Expected get-picture ID ' + command);
  return match[1];
}

async function formats(session, text = false) {
  const { page, reply } = session;
  const id = await request(session, 'formats');
  reply({ to: 'get-picture', id, ok: true, text, png: true });
  await page.waitForSelector('#get-picture:enabled');
  await page.waitForSelector('#copy-device:enabled', { state: 'attached' });
  assert.equal(await page.innerText('#get-picture'), 'Save picture…');
}

async function receive(session, png, { direct = false, copied = false, name }) {
  const { page, sent, next, reply, shot } = session;
  const writes = await page.evaluate(() => calls.length);
  await page.click(direct ? '#copy-device' : '#get-picture');
  const id = await request(session, 'start');
  if (direct && await page.evaluate(() => !!navigator.clipboard.write)) {
    assert.deepEqual(await page.evaluate(n => calls.slice(n), writes), ['image/png'],
      'The ClipboardItem write starts inside the press, before the first byte arrives');
  }
  assert(await page.isDisabled('#get-picture') && await page.isHidden('#save-picture'));
  const size = png.length, limit = 48 * 1024;
  for (let offset = 0; offset < size; offset += limit) {
    const more = offset + limit < size;
    const data = png.subarray(offset, offset + limit).toString('base64');
    assert.equal(sent.length, 0, 'Only one chunk request at a time');
    reply({ to: 'get-picture', id, ok: true, size, data, more });
    if (more) {
      assert.equal(await next(), 'get-picture ' + id + ' next');
      if (!offset) {
        await page.waitForSelector('#get-picture-progress');
        assert(await page.isHidden('#save-picture'), 'Never save a partial picture');
      }
    }
  }
  await page.waitForSelector('#save-picture');
  const link = page.locator('#save-picture');
  assert.equal(await link.innerText(), 'Save to this device');
  assert.equal(await link.getAttribute('download'), 'qoo-2026-06-07-0809.png');
  const url = await link.getAttribute('href');
  assert.match(url, /^blob:/);
  const preview = page.locator('#get-picture-preview');
  await preview.waitFor();
  assert.equal(await preview.getAttribute('src'), url);
  assert.deepEqual(await preview.evaluate(async img => {
    await img.decode();
    return [img.naturalWidth, img.naturalHeight];
  }), [480, 800]);
  if (copied) {
    await page.locator('#get-picture-status').filter({ hasText: 'Copied to this device.' }).waitFor();
  } else if (direct) {
    await page.locator('#get-picture-status').filter({ hasText: /couldn.t copy/i }).waitFor();
  }
  for (const selector of ['#direct', '#get-picture', '#pick-picture', '#manual-reason', '#by-hand']) {
    assert(await page.isHidden(selector), selector + ' stays out of the preview');
  }
  assert.equal(await page.innerText('#get-picture-back'), 'Back');
  assert(await page.locator('#transfer').evaluate(dialog => {
    const save = dialog.querySelector('#save-picture').getBoundingClientRect();
    const back = dialog.querySelector('#get-picture-back').getBoundingClientRect();
    const bounds = dialog.getBoundingClientRect();
    return save.right < back.left && save.top === back.top && save.height >= 44 &&
      bounds.top >= 0 && bounds.bottom <= innerHeight && !dialog.scrollTop &&
      dialog.scrollHeight <= dialog.clientHeight && dialog.scrollWidth <= dialog.clientWidth;
  }), 'The whole picture preview and both actions fit at ' + page.viewportSize().width);
  if (name) await shot(name);
  assert(await page.evaluate(async ({ encoded, url, copied }) => {
    const bytes = atob(encoded);
    const same = async blob => {
      const data = new Uint8Array(await blob.arrayBuffer());
      return blob.type === 'image/png' && data.length === bytes.length &&
        data.every((byte, i) => byte === bytes.charCodeAt(i));
    };
    return await same(await (await fetch(url)).blob()) &&
      (copied ? await same(window.copied) : !window.copied);
  }, { encoded: png.toString('base64'), url, copied }), 'Save and clipboard match the original PNG');
  if (!direct) assert.equal(await page.evaluate(() => calls.length), writes, 'Manual retrieval never writes');
  if (name) {
    await page.click('#get-picture-back');
    assert.equal(await page.evaluate(() => document.activeElement.id), direct ? 'copy-device' : 'get-picture');
    assert(await page.isHidden('#get-picture-review') && await page.isHidden('#save-picture'));
    assert(await page.isVisible('#get-picture') && await page.isVisible('#pick-picture'));
    assert(await page.evaluate(url => fetch(url).then(() => false, () => true), url), 'Back releases the blob URL');
  }
  await page.click('#done');
  assert(await page.evaluate(url => fetch(url).then(() => false, () => true), url), 'Closing releases the blob URL');
  assert.equal(sent.length, 0);
}

async function cancelGet(session, png) {
  const { page, reply, next, sent, clipboard } = session;
  await page.click('#copy-device');
  const first = await request(session, 'start');
  const piece = { to: 'get-picture', ok: true, size: png.length, more: true,
    data: png.subarray(0, 48 * 1024).toString('base64') };
  reply({ ...piece, id: first });
  assert.equal(await next(), 'get-picture ' + first + ' next');
  await page.keyboard.press('Escape');
  assert.equal(await next(), 'get-picture ' + first + ' cancel');
  await page.waitForFunction(() => window.cancelled);
  await clipboard();
  await formats(session);
  assert(await page.isHidden('#save-picture') && await page.isHidden('#get-picture-preview'));
  await page.click('#get-picture');
  const second = await request(session, 'start');
  assert.notEqual(first, second);
  reply({ ...piece, id: first });
  reply({ to: 'get-picture', id: second, ok: false, error: 'Screen locked.' });
  await page.locator('#get-picture-status').filter({ hasText: 'Screen locked.' }).waitFor();
  assert.equal(sent.length, 0, 'Ignore late chunks and stop after a refusal');
  await page.click('#get-picture');
  const gone = await request(session, 'start');
  reply({ to: 'get-picture', id: gone, ok: false, error: 'there is no PNG on that clipboard' });
  await page.locator('#get-picture-status').filter({ hasText: 'There is no picture on the clipboard.' }).waitFor();
  for (const bad of [{ size: 8 * 1024 * 1024 + 1 },
    { data: png.subarray(0, 48 * 1024 + 1).toString('base64') }]) {
    await page.click('#get-picture');
    const id = await request(session, 'start');
    reply({ ...piece, id, ...bad });
    assert.equal(await next(), 'get-picture ' + id + ' cancel');
    assert(await page.isHidden('#save-picture'));
  }
}

async function getPictures(browser, width, height, png) {
  const features = { picture: true, getPicture: true };
  const session = await open(browser, width, height, features);
  const { page, next, reply, shot, clipboard, errors } = session;
  await formats(session);
  await shot('get-before');
  await page.evaluate(() => document.querySelector('#copy-device').click());
  assert.deepEqual(await page.evaluate(() => calls), [], 'Synthetic clicks cannot write');
  assert.equal(session.sent.length, 0);
  await receive(session, png, { direct: true, copied: true, name: 'get-after' });

  await page.evaluate(() => { window.copied = null; calls.length = 0; });
  if (width === 390) {
    for (const text of [false, true]) {
      await clipboard();
      const id = await request(session, 'formats');
      assert(await page.isHidden('#get-picture'));
      reply({ to: 'get-picture', id, ok: true, text, png: false });
      await page.waitForSelector('#copy-device:enabled');
      assert(await page.isHidden('#from-screen'));
      await shot(text ? 'get-text' : 'get-empty');
      await page.click('#done');
    }
    await clipboard();
    await formats(session, true);
    await page.click('#copy-device');
    assert.equal(await next(), 'copy');
    assert.deepEqual(await page.evaluate(() => calls), ['text/plain']);
    reply({ to: 'copy', ok: true, text: 'Tea 🍵' });
    await page.locator('#received-direct').filter({ hasText: 'Copied to this device.' }).waitFor();
    assert.equal(await page.evaluate(() => copied.text()), 'Tea 🍵');
    await page.evaluate(() => { window.copied = null; });
    await receive(session, png, { name: 'get-mixed' });
  } else if (width === 700 || width === 740) {
    await page.evaluate(() => { window.refuse = true; });
    await clipboard();
    await formats(session);
    await receive(session, png, { direct: true, name: 'get-refused' });
  } else if (width === 1280) {
    await clipboard();
    await formats(session);
    await cancelGet(session, png);
    await page.click('#done');
    await page.evaluate(() => { delete navigator.clipboard.write; });
    await clipboard();
    await formats(session);
    await receive(session, png, { direct: true });
  }
  assert.deepEqual(errors, []);
  await page.close();
  const http = await open(browser, width, height, features, 'http');
  await formats(http);
  assert(await http.page.isHidden('#copy-device'));
  await http.shot('http-before');
  await receive(http, png, { name: 'get-http' });
  assert.deepEqual(http.errors, []);
  await http.page.close();
}

async function run(browser) {
  for (const [width, height] of [[390, 750], [700, 800], [740, 360], [800, 700], [1280, 800]]) {
    const old = await open(browser, width, height);
    assert(await old.page.isHidden('#get-picture'));
    assert(await old.page.isHidden('#pick-picture'));
    await old.shot('before');
    await text(old);
    assert.deepEqual(await old.page.evaluate(() => calls), ['text']);
    assert.deepEqual(old.errors, []);
    await old.page.close();

    const session = await open(browser, width, height, width === 1280 ?
      { picture: true, getPicture: 'true' } : { picture: true });
    assert(await session.page.isHidden('#get-picture'));
    const { page, shot, errors, sent } = session;
    await page.waitForSelector('#pick-picture');
    assert.equal(await page.getAttribute('#picture-file', 'accept'), 'image/*');
    assert.deepEqual(await page.evaluate(() => calls), []);
    await shot('pick');
    const file = await photo(page);
    await pick(session, file);
    await shot('preview');
    const png = await send(session);
    await checkPhoto(page, png);
    await text(session);
    if (width === 390) {
      await cancel(session, file);
      await page.setInputFiles('#picture-file', { ...file, buffer: Buffer.from('broken') });
      await page.locator('#picture-status').filter({ hasText: /PNG or JPEG/ }).waitFor();
      assert(await page.isHidden('#picture-preview') && await page.isEnabled('#pick-picture'));
    }
    if (width === 700 || width === 1280) await paste(session);
    if (width === 1280) await largePhoto(session);
    assert.equal(sent.length, 0);
    assert.deepEqual(errors, []);
    await page.close();
    await getPictures(browser, width, height, png);
    console.log('PASS', browser.browserType().name(), width, height, 'picture Clipboard');
  }
}

(async () => {
  for (const engine of [chromium, webkit]) {
    const executablePath = engine === chromium ? process.env.CHROME : process.env.WEBKIT;
    if (engine === webkit && !executablePath && !existsSync(engine.executablePath())) {
      console.log('SKIP WebKit (no Playwright WebKit installed)');
      continue;
    }
    const browser = await engine.launch({ executablePath, headless: true, ...(engine === chromium && {
      args: ['--disable-background-networking', '--disable-sync', '--no-first-run']
    }) });
    try { await run(browser); }
    finally { await browser.close(); }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
