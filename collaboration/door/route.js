// Stand-ins for a compositor and a view-only WayVNC worker. Real private
// Unix sockets carry synthetic SVG records, without Wayland or RFB framing.
const net = require('node:net');
const path = require('node:path');

// Connect a single local producer to a single reader. Closing either end
// stops the entire route. There is no reconnect to another display.
function channel(filename, consume, lost, connected) {
  let writer, reader, stopped = false;
  const listener = net.createServer(socket => {
    if (stopped || writer) return socket.destroy();
    writer = socket;
    writer.on('error', lost);
    writer.on('close', lost);
    connected();
  });
  listener.on('error', lost);
  listener.listen(filename, () => {
    if (stopped) return;
    reader = net.createConnection(filename);
    reader.on('error', lost);
    reader.on('close', lost);
    reader.on('data', consume);
  });
  return {
    write(data) {
      if (stopped || !writer || !writer.write(data)) {
        lost();
        return false;
      }
      return true;
    },
    stop() {
      if (stopped) return;
      stopped = true;
      listener.close();
      reader?.destroy();
      writer?.destroy();
    }
  };
}

function route(directory, id, receive, lost, ready) {
  const audience = Object.freeze({ id, wayland: path.join(directory, 'display-' + id) });
  const backend = path.join(directory, 'viewer-' + id);
  let waiting = 2;
  function connected() {
    if (--waiting === 0) ready();
  }
  const viewer = channel(backend, receive, lost, connected);
  const display = channel(audience.wayland, data => viewer.write(data), lost, connected);
  return {
    audience, backend,
    send: data => display.write(data),
    loseWorker: () => viewer.stop(),
    stop() {
      viewer.stop();
      display.stop();
    }
  };
}

module.exports = { route };
