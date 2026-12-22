// Loopback exercise. No accounts, Wayland, VNC, real pictures or network targets.
// The driver owns policy. A duplex /view can edit only a synthetic note.
const http = require('node:http');
const fs = require('node:fs');
const { route } = require('./route.js');
const { randomUUID } = require('node:crypto');
const { once } = require('node:events');
const { create, configure, project, queue, act } = require('../model.js');

const width = 400, height = 160, rowHeight = 40;

// This fake compositor knows who's looking. It never gives the router a master
// picture to redact. Only the permitted rows reach this tiny SVG renderer.
function picture(rows, pan) {
  const escape = text => text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
  const labels = rows.map((row, i) => {
    const y = rowHeight * i + rowHeight / 2;
    if (row.kind === 'placeholder') return '<rect x="10" y="' + (y - 12) + '" width="100" height="16"/>';
    const label = row.kind === 'note' ? row.title + ' · ' + row.body.slice(0, 24) : row.title;
    return '<text x="10" y="' + y + '">' + escape(label) + '</text>';
  });
  return '<svg xmlns="http://www.w3.org/2000/svg" width="' + width + '" height="' + height + '"><g transform="translate(' +
    pan + ' 0)">' + labels.join('') + '</g></svg>';
}

async function start(onReady = (_audience, publish) => publish(), onEdit = deliver => deliver()) {
  let nextID = 0;
  const state = create();
  const devices = new Map();
  const streams = new Map();
  let online = true;

  function projection(device) {
    return project(state, device.session, device.space);
  }

  // A stream object is one incarnation. Reopening /view always makes a new one.
  function end(stream) {
    if (stream && streams.get(stream.device) === stream) {
      streams.delete(stream.device);
      stream.route.stop();
      if (stream.response.headersSent) stream.response.destroy();
      else if (!stream.response.destroyed) stream.response.writeHead(403).end();
    }
  }

  // A single synthetic gesture combines selecting a note and entering text.
  // Only the server's projection maps that point to an object. No target IDs.
  function edit(stream, turn, line) {
    const { device } = stream;
    const active = () => turn && stream.turn === turn && streams.get(device) === stream && !stream.response.destroyed;
    if (!active()) return;
    let event;
    try { event = JSON.parse(line); } catch { return; }
    if (!event || Object.keys(event).length !== 3) return;
    const { x, y, text } = event;
    if (!Number.isInteger(x) || !Number.isInteger(y) || x < 0 || x >= width || y < 0 || y >= height ||
        x - device.pan < 0 || x - device.pan >= width || typeof text !== 'string') return;
    const row = projection(device)?.[Math.floor(y / rowHeight)];
    if (row?.kind !== 'note' || !row.interact) return;
    const ticket = queue(state, device.session, device.space, row.key, 'interact');
    if (!ticket) return;
    onEdit(() => {
      if (!active() || !act(state, ticket, 'write', text)) return false;
      for (const peer of streams.values()) {
        if (peer.ready && projection(peer.device)?.some(item => item.key === row.key)) {
          prepare(peer.device)();
        }
      }
      return true;
    });
  }

  function receive(req, stream) {
    let pending = '', turn;
    req.setEncoding('utf8');
    req.on('error', () => end(stream));
    req.on('end', () => end(stream));
    req.on('data', chunk => {
      // A line belongs to the input interval in which it began. A partial
      // message spanning pause or readiness must never become a fresh edit.
      const atArrival = stream.turn;
      if (!pending) turn = atArrival;
      pending += chunk;
      let newline;
      while ((newline = pending.indexOf('\n')) >= 0) {
        if (newline > 4096) return end(stream);
        edit(stream, turn, pending.slice(0, newline));
        turn = atArrival;
        pending = pending.slice(newline + 1);
      }
      if (pending.length > 4096) end(stream);
    });
  }

  const server = http.createServer((req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const device = devices.get(req.headers.cookie);
    const input = req.method === 'POST';
    const rows = device && projection(device);
    if (!online || req.url !== '/view' || !rows || (!input && req.method !== 'GET') ||
        (input && (!device.input || state.sessions.get(device.session).paused ||
          !rows.some(row => row.kind === 'note' && row.interact)))) {
      res.writeHead(403).end();
      return;
    }
    // One connection per fixture session. A second device gets its own session.
    end(streams.get(device));
    const stream = { device, input, response: res, ready: false };
    streams.set(device, stream);
    res.on('close', () => end(stream));
    res.on('error', () => end(stream));
    if (input) receive(req, stream);
    const current = () => streams.get(device) === stream;
    const lost = () => end(stream);
    stream.route = route(directory, ++nextID, data => {
      if (current() && stream.ready && !res.write(data)) lost();
    }, lost, () => {
      if (!current()) return;
      // Stand-in for the compositor's first successful filtered frame.
      onReady(stream.route.audience, () => {
        if (!current() || stream.ready) return false;
        stream.ready = true;
        if (input && !state.sessions.get(device.session).paused) stream.turn = Symbol();
        res.setHeader('Content-Type', 'application/x-ndjson');
        return prepare(device)();
      });
    });
  });
  // Keep Unix paths short on macOS. mkdtemp gives this test a private directory.
  const directory = fs.mkdtempSync('/tmp/qoo-views-');
  try {
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
  } catch (error) {
    fs.rmdirSync(directory);
    throw error;
  }

  // A delayed renderer callback is bound to its original stream. No lookup by
  // output name, reuse on reconnect, or fallback if an audience disappears.
  function prepare(device) {
    const stream = streams.get(device);
    if (!stream?.ready) throw new Error('No ready audience');
    const svg = picture(projection(device), device.pan);
    const data = JSON.stringify({ svg }) + '\n';
    return () => {
      if (streams.get(device) !== stream || picture(projection(device), device.pan) !== svg) return false;
      return stream.route.send(data);
    };
  }

  // The test driver is the only issuer. An HTTP caller cannot nominate a person,
  // space, audience or backend. Throwaway cookies never leave these tests.
  function issue(person, space = 'studio', pan = 0, { input = false } = {}) {
    if (state.people.get(person)?.kind !== 'human' || !Number.isFinite(pan)) throw new Error('Invalid device');
    const session = randomUUID();
    const device = Object.freeze({ session, space, pan, input: input === true, cookie: 'fixture=' + session });
    state.sessions.set(session, { person, active: true });
    devices.set(device.cookie, device);
    return device;
  }

  function logout(device) {
    devices.delete(device.cookie);
    state.sessions.delete(device.session);
    end(streams.get(device));
  }

  // Only the host test driver can pause a device. Keep its picture live.
  function pause(device, paused) {
    if (!device.input || devices.get(device.cookie) !== device || typeof paused !== 'boolean') return false;
    const session = state.sessions.get(device.session);
    if (!!session.paused === paused) return true;
    session.paused = paused;
    const stream = streams.get(device);
    if (stream?.input && stream.ready) stream.turn = paused ? null : Symbol();
    return true;
  }

  // A downgrade from usable to shown changes input even with identical pixels.
  function scope({ device, input }) {
    return JSON.stringify(projection(device)?.map(row => [row.key, input && row.interact]));
  }
  function change(setting, value) {
    const before = Array.from(streams.values(), stream => [stream, scope(stream)]);
    if (!configure(state, 'jo', setting, value)) throw new Error('Unknown fixture setting');
    for (const [stream, previous] of before) {
      if (scope(stream) !== previous) end(stream);
    }
  }

  function offline() {
    online = false;
    for (const stream of streams.values()) end(stream);
  }

  return {
    url: 'http://127.0.0.1:' + server.address().port + '/view',
    issue, logout, change, prepare, pause, offline,
    // A notification can itself arrive after a reconnect.
    ended: device => {
      const stream = streams.get(device);
      return () => end(stream);
    },
    loseWorker: device => streams.get(device).route.loseWorker(),
    endpoints(device) {
      const { audience, backend } = streams.get(device).route;
      return { ...audience, backend };
    },
    count: () => streams.size,
    async close() {
      offline();
      const closed = once(server, 'close');
      server.close();
      server.closeAllConnections();
      await closed;
      fs.rmdirSync(directory);
    }
  };
}

module.exports = { start };
