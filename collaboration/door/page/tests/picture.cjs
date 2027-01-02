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

async function open(browser, width, height, supported) {
  const phone = width <= 800;
  const page = await browser.newPage({ viewport: { width, height }, hasTouch: phone, isMobile: phone });
  page.setDefaultTimeout(5000);
  const errors = [], sent = [];
  let socket;
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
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
  });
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
        screen: phone ? 'own' : 'main', visit: 'one', homeHint: true, ...(supported && { picture: true }) });
      else if (!message.startsWith('size ')) sent.push(message);
    });
    ws.send(Buffer.from('ready'));
  });
  await page.goto('https://qoo.invalid');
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

async function run(browser) {
  for (const [width, height] of [[390, 750], [700, 800], [800, 700], [1280, 800]]) {
    const old = await open(browser, width, height, false);
    assert(await old.page.isHidden('#pick-picture'));
    await old.shot('before');
    await text(old);
    assert.deepEqual(await old.page.evaluate(() => calls), ['text']);
    assert.deepEqual(old.errors, []);
    await old.page.close();

    const session = await open(browser, width, height, true);
    const { page, shot, errors, sent } = session;
    await page.waitForSelector('#pick-picture');
    assert.equal(await page.getAttribute('#picture-file', 'accept'), 'image/*');
    assert.deepEqual(await page.evaluate(() => calls), []);
    await shot('pick');
    const file = await photo(page);
    await pick(session, file);
    await shot('preview');
    await checkPhoto(page, await send(session));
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
