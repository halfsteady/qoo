// Loopback exercise. No accounts, Wayland, VNC, real pictures or network targets.
// The test driver owns the policy and pretend compositor. HTTP only reads /view.
const http = require('node:http');
const fs = require('node:fs');
const { route } = require('./route.js');
const { randomUUID } = require('node:crypto');
const { once } = require('node:events');
const { create, configure, project } = require('../model.js');

// This fake compositor knows who's looking. It never gives the router a master
// picture to redact. Only the permitted rows reach this tiny SVG renderer.
function picture(rows, pan) {
  const escape = text => text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
  const labels = rows.map((row, i) => {
    const y = 20 + 40 * i;
    if (row.kind === 'placeholder') return '<rect x="10" y="' + (y - 12) + '" width="100" height="16"/>';
    return '<text x="10" y="' + y + '">' + escape(row.title) + '</text>';
  });
  return '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="160"><g transform="translate(' +
    pan + ' 0)">' + labels.join('') + '</g></svg>';
}

async function start(onReady = (_audience, publish) => publish()) {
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

  const server = http.createServer((req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const device = devices.get(req.headers.cookie);
    if (!online || req.method !== 'GET' || req.url !== '/view' || !device || !projection(device)) {
      res.writeHead(403).end();
      return;
    }
    // One connection per fixture session. A second device gets its own session.
    end(streams.get(device));
    const stream = { device, response: res, ready: false };
    streams.set(device, stream);
    res.on('close', () => end(stream));
    res.on('error', () => end(stream));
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
    const data = JSON.stringify({ svg: picture(projection(device), device.pan) }) + '\n';
    return () => {
      if (streams.get(device) !== stream) return false;
      return stream.route.send(data);
    };
  }

  // The test driver is the only issuer. An HTTP caller cannot nominate a person,
  // space, audience or backend. Throwaway cookies never leave these tests.
  function issue(person, space = 'studio', pan = 0) {
    if (state.people.get(person)?.kind !== 'human' || !Number.isFinite(pan)) throw new Error('Invalid device');
    const session = randomUUID();
    const device = Object.freeze({ session, space, pan, cookie: 'fixture=' + session });
    state.sessions.set(session, { person, active: true });
    devices.set(device.cookie, device);
    return device;
  }

  function logout(device) {
    devices.delete(device.cookie);
    state.sessions.delete(device.session);
    end(streams.get(device));
  }

  // Stand-in for compositor-side invalidation. A read-only audience depends
  // on the visible objects, their order and any permitted boxes. Ending one
  // device must not end every stream sharing the same person or desktop.
  function scope(device) {
    return JSON.stringify(projection(device)?.map(row => row.key ?? null));
  }
  function change(setting, value) {
    const before = Array.from(streams.values(), stream => [stream, scope(stream.device)]);
    if (!configure(state, 'jo', setting, value)) throw new Error('Unknown fixture setting');
    for (const [stream, previous] of before) {
      if (scope(stream.device) !== previous) end(stream);
    }
  }

  function offline() {
    online = false;
    for (const stream of streams.values()) end(stream);
  }

  return {
    url: 'http://127.0.0.1:' + server.address().port + '/view',
    issue, logout, change, prepare, offline,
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
