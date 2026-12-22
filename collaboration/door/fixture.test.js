const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const { start } = require('./fixture.js');

async function fixture(t, onReady, onEdit) {
  const door = await start(onReady, onEdit);
  t.after(() => door.close());
  return door;
}

// These clients see only the same HTTP address and their own fixture cookie.
function connect(door, device, suffix = '', method = 'GET') {
  return new Promise((resolve, reject) => {
    const headers = device ? { Cookie: device.cookie } : {};
    const req = http.request(door.url + suffix, { headers, method, agent: false }, response => {
      if (response.statusCode === 403) {
        if (!req.writableEnded) req.end();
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
          if (frames.length === 1) resolve({ frames, closed, second, req });
          if (frames.length === 2) secondFrame(frame.svg);
        }
      });
    });
    req.on('error', reject);
    if (method === 'POST') req.flushHeaders();
    else req.end();
  });
}

const options = { timeout: 5000 };

const attach = (door, device) => connect(door, device, '', 'POST');
const edit = (x, text) => JSON.stringify({ x, y: 100, text }) + '\n';

test('one duplex connection needs both device opt-in and an editable note', options, async t => {
  const door = await fixture(t);
  const guest = door.issue('bea', 'studio', 64, { input: true });
  const viewer = door.issue('bea');
  for (const level of ['private', 'placeholder', 'members']) {
    door.change('note', level);
    assert.equal(await attach(door, guest), null);
  }
  door.change('beaNote', 'use');
  const other = await connect(door, viewer);
  assert.equal(await attach(door, viewer), null);
  const live = await attach(door, guest);
  const old = door.prepare(viewer);
  const valid = edit(80, 'New <plan>');
  live.req.write(edit(12, 'Outside pan') + edit(400, 'Outside view'));
  live.req.write('{"x":80,"y":20,"text":"Wrong row"}\n{"x":80,"y":100,"text":"Wrong route","audience":1}\n');
  live.req.write(valid.slice(0, 6));
  live.req.write(valid.slice(6));
  assert.match(await live.second, /New &lt;plan&gt;/);
  assert.match(await other.second, /New &lt;plan&gt;/);
  assert.equal(old(), false);
  assert.equal(door.count(), 2);
  live.req.end();
  await live.closed;
  assert.equal(door.count(), 1);
});

test('May use to Shown ends both directions even when the picture stays the same', options, async t => {
  let hold;
  const waiting = new Promise(resolve => { hold = resolve; });
  const door = await fixture(t, undefined, hold);
  const guest = door.issue('bea', 'studio', 0, { input: true });
  door.change('beaNote', 'use');
  const live = await attach(door, guest);
  const viewer = await connect(door, door.issue('bea'));
  const old = door.prepare(guest);
  live.req.write(edit(20, 'Late edit'));
  const deliver = await waiting;
  door.change('beaNote', 'shown');
  await live.closed;
  assert.equal(door.count(), 1);
  assert.equal(old(), false);
  assert.equal(await attach(door, guest), null);
  door.change('beaNote', 'use');
  const fresh = await attach(door, guest);
  assert.equal(deliver(), false);
  assert.equal(fresh.frames[0], viewer.frames[0]);
  door.change('access', false);
  await Promise.all([fresh.closed, viewer.closed]);
  door.change('access', true);
  assert.equal(await attach(door, guest), null);
  assert.doesNotMatch((await connect(door, guest)).frames[0], /Speaker notes/);
});

test('pending input belongs to one connection even across same-person reconnect and logout', options, async t => {
  const held = [];
  const pause = () => new Promise(resolve => held.push(resolve));
  const door = await fixture(t, undefined, deliver => held.shift()(deliver));
  door.change('beaNote', 'use');
  const laptop = door.issue('bea', 'studio', 0, { input: true });
  const phone = door.issue('bea', 'studio', 0, { input: true });
  const a = await attach(door, laptop), b = await attach(door, phone);
  async function pending(client, text) {
    const wait = pause();
    client.req.write(edit(30, text));
    return wait;
  }
  const late = await pending(a, 'First');
  const other = await pending(b, 'Second');
  const next = await attach(door, laptop);
  await a.closed;
  assert.equal(late(), false);
  const revoked = await pending(next, 'Third');
  door.logout(laptop);
  await next.closed;
  assert.equal(revoked(), false);
  assert.equal(other(), true);
  assert.equal(other(), false);
  assert.match(await b.second, /Second/);
});

test('pause keeps pictures live and resume accepts only fresh edits', options, async t => {
  let hold;
  const waiting = new Promise(resolve => { hold = resolve; });
  const door = await fixture(t, undefined, deliver => {
    if (!hold) return deliver();
    hold(deliver);
    hold = null;
  });
  door.change('beaNote', 'use');
  const guest = door.issue('bea', 'studio', 0, { input: true });
  const live = await attach(door, guest);
  const viewer = await connect(door, door.issue('bea'));
  const split = edit(20, 'Straddled pause');
  live.req.write(edit(20, 'Before pause') + split.slice(0, 10));
  const late = await waiting;
  assert.ok(door.pause(guest, true));
  assert.equal(await attach(door, guest), null);
  assert.ok(door.prepare(guest)());
  assert.equal(await live.second, live.frames[0]);
  assert.ok(door.pause(guest, false));
  assert.equal(late(), false);
  live.req.write(split.slice(10) + edit(20, 'After resume'));
  assert.match(await viewer.second, /After resume/);
});

test('paused input is discarded and reconnect requires a host resume', options, async t => {
  const door = await fixture(t);
  door.change('beaNote', 'use');
  const guest = door.issue('bea', 'studio', 0, { input: true });
  const live = await attach(door, guest);
  assert.ok(door.pause(guest, true));
  live.req.end(edit(20, 'During pause'));
  await live.closed;
  assert.equal(await attach(door, guest), null);
  assert.ok(door.pause(guest, false));
  const next = await attach(door, guest);
  assert.equal(next.frames[0], live.frames[0]);
  assert.ok(door.pause(guest, true));
  door.change('beaNote', 'shown');
  await next.closed;
  assert.ok(door.pause(guest, false));
  assert.equal(await attach(door, guest), null);
});

test('worker shutdown retires a held edit without a policy change', options, async t => {
  let hold;
  const waiting = new Promise(resolve => { hold = resolve; });
  const door = await fixture(t, undefined, hold);
  door.change('beaNote', 'use');
  const guest = door.issue('bea', 'studio', 0, { input: true });
  const live = await attach(door, guest);
  live.req.write(edit(20, 'Lost worker'));
  const deliver = await waiting;
  door.loseWorker(guest);
  await live.closed;
  assert.equal(door.count(), 0);
  assert.equal(deliver(), false);
  assert.equal((await attach(door, guest)).frames[0], live.frames[0]);
});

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
