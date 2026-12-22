const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const { start } = require('./fixture.js');

async function fixture(t, onReady) {
  const door = await start(onReady);
  t.after(() => door.close());
  return door;
}

// These clients see only the same HTTP address and their own fixture cookie.
function connect(door, device, suffix = '') {
  return new Promise((resolve, reject) => {
    const headers = device ? { Cookie: device.cookie } : {};
    const req = http.get(door.url + suffix, { headers, agent: false }, response => {
      if (response.statusCode === 403) {
        response.resume();
        resolve(null);
        return;
      }
      const frames = [];
      let secondFrame;
      const second = new Promise(done => { secondFrame = done; });
      let part = '';
      const closed = new Promise(done => response.once('close', done));
      response.on('error', error => {
        if (error.code !== 'ECONNRESET') reject(error);
      });
      response.setEncoding('utf8');
      response.on('data', chunk => {
        part += chunk;
        const lines = part.split('\n');
        part = lines.pop();
        for (const line of lines) {
          const frame = JSON.parse(line);
          assert.deepEqual(Object.keys(frame), ['svg']);
          frames.push(frame.svg);
          if (frames.length === 1) resolve({ frames, closed, second });
          if (frames.length === 2) secondFrame(frame.svg);
        }
      });
    });
    req.on('error', reject);
  });
}

const options = { timeout: 5000 };

test('one loopback address, no default picture or client-selected target', options, async t => {
  const door = await fixture(t);
  assert.equal(new URL(door.url).hostname, '127.0.0.1');
  const jo = door.issue('jo'), bea = door.issue('bea');
  assert.equal(await connect(door), null);
  assert.equal(await connect(door, { cookie: 'fixture=jo' }), null);
  assert.equal(await connect(door, bea, '?audience=jo'), null);
  assert.equal(await connect(door, door.issue('bea', 'home-jo')), null);
  assert.throws(() => door.issue('pip'));
  const a = await connect(door, jo), b = await connect(door, bea);
  assert.match(a.frames[0], /Speaker notes/);
  assert.match(b.frames[0], /Opening checklist/);
  assert.doesNotMatch(b.frames[0], /Speaker notes|jo|fixture=/);
  assert.equal(door.count(), 2);
});

test('a second device has its own camera and logout, with the same home', options, async t => {
  const door = await fixture(t);
  const laptop = door.issue('bea', 'home-bea'), phone = door.issue('bea', 'home-bea', 32);
  const a = await connect(door, laptop), b = await connect(door, phone);
  for (const screen of [a, b]) assert.match(screen.frames[0], /My checklist/);
  assert.notEqual(a.frames[0], b.frames[0]);
  const waiting = door.prepare(phone);
  door.logout(phone);
  assert.equal(waiting(), false);
  await b.closed;
  assert.equal(await connect(door, phone), null);
  assert.equal(door.prepare(laptop)(), true);
  assert.equal(await a.second, a.frames[0]);
  assert.equal(door.count(), 1);
});

test('a withdrawn note cuts both views immediately and reopening cannot revive old work', options, async t => {
  const door = await fixture(t);
  door.change('read', true);
  const laptop = door.issue('bea'), phone = door.issue('bea'), kai = door.issue('kai');
  const a = await connect(door, laptop), b = await connect(door, phone);
  const teammate = await connect(door, kai);
  assert.match(a.frames[0], /Speaker notes/);
  const delayed = door.prepare(laptop);
  door.change('read', false);
  assert.equal(door.count(), 1);
  await Promise.all([a.closed, b.closed]);
  const after = await connect(door, laptop);
  assert.doesNotMatch(after.frames[0], /Speaker notes/);
  door.change('read', true);
  await after.closed;
  const fresh = await connect(door, laptop);
  assert.equal(delayed(), false);
  assert.equal(door.prepare(kai)(), true);
  assert.equal(await teammate.second, teammate.frames[0]);
  assert.match(fresh.frames[0], /Speaker notes/);
  assert.equal(a.frames.length, 1);
  assert.equal(b.frames.length, 1);
});

test('loss of membership invalidates a pending picture and prevents a new stream', options, async t => {
  const door = await fixture(t);
  const device = door.issue('bea');
  const a = await connect(door, device);
  const delayed = door.prepare(device);
  door.change('access', false);
  await a.closed;
  assert.equal(delayed(), false);
  assert.equal(await connect(door, device), null);
  door.change('access', true);
  await connect(door, device);
  assert.equal(delayed(), false);
});

test('reconnect, output loss and control loss never redirect an old stream', options, async t => {
  const door = await fixture(t);
  const device = door.issue('jo');
  const first = await connect(door, device);
  const oldFrame = door.prepare(device), oldEnd = door.ended(device);
  const next = await connect(door, device);
  await first.closed;
  oldEnd();
  assert.equal(oldFrame(), false);
  assert.equal(door.count(), 1);
  door.ended(device)();
  await next.closed;
  assert.equal(door.count(), 0);
  const a = await connect(door, device), b = await connect(door, door.issue('kai'));
  const pending = door.prepare(device);
  door.offline();
  await Promise.all([a.closed, b.closed]);
  assert.equal(pending(), false);
  assert.equal(await connect(door, device), null);
});

test('stopping a source removes it on reconnect, leaving unrelated homes open', options, async t => {
  const door = await fixture(t);
  const jo = door.issue('jo'), home = door.issue('jo', 'home-jo');
  const a = await connect(door, jo);
  await connect(door, home);
  assert.match(a.frames[0], /Field day/);
  door.change('capture', false);
  await a.closed;
  assert.equal(door.count(), 1);
  assert.doesNotMatch((await connect(door, jo)).frames[0], /Field day/);
});

test('each device has its own display and viewer sockets, removed on end', options, async t => {
  const door = await fixture(t);
  const laptop = door.issue('jo'), phone = door.issue('jo');
  const a = await connect(door, laptop), b = await connect(door, phone);
  const left = door.endpoints(laptop), right = door.endpoints(phone);
  assert.notEqual(left.id, right.id);
  const sockets = new Set([left.wayland, left.backend, right.wayland, right.backend]);
  assert.equal(sockets.size, 4);
  for (const socket of sockets) {
    assert.ok(fs.statSync(socket).isSocket());
    assert.ok(!a.frames[0].includes(socket) && !b.frames[0].includes(socket));
  }
  door.ended(laptop)();
  await a.closed;
  assert.ok(!fs.existsSync(left.wayland) && !fs.existsSync(left.backend));
  assert.equal(door.prepare(phone)(), true);
  assert.equal(await b.second, b.frames[0]);
  await connect(door, laptop);
  const fresh = door.endpoints(laptop);
  assert.notEqual(fresh.id, left.id);
  assert.ok(!sockets.has(fresh.wayland) && !sockets.has(fresh.backend));
});

test('withdrawing before the first frame cancels startup and any delayed ready', options, async t => {
  let notify;
  const allowed = new Promise(resolve => { notify = resolve; });
  const door = await fixture(t, (audience, publish) => {
    if (audience.id === 1) notify(publish);
    else publish();
  });
  const device = door.issue('bea');
  const pending = connect(door, device);
  const publish = await allowed;
  assert.throws(() => door.prepare(device), /No ready audience/);
  door.change('access', false);
  assert.equal(await pending, null);
  assert.equal(door.count(), 0);
  door.change('access', true);
  const replacement = await connect(door, device);
  assert.equal(publish(), false);
  assert.equal(door.prepare(device)(), true);
  assert.equal(await replacement.second, replacement.frames[0]);
});

test('a worker socket closing unexpectedly stops only that device', options, async t => {
  const door = await fixture(t);
  const jo = door.issue('jo'), bea = door.issue('bea');
  const owner = await connect(door, jo), viewer = await connect(door, bea);
  const old = door.endpoints(bea), late = door.prepare(bea);
  door.loseWorker(bea);
  await viewer.closed;
  assert.equal(door.count(), 1);
  assert.equal(late(), false);
  assert.ok(!fs.existsSync(old.wayland) && !fs.existsSync(old.backend));
  assert.equal(door.prepare(jo)(), true);
  assert.equal(await owner.second, owner.frames[0]);
  assert.equal(viewer.frames.length, 1);
});
