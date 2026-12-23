const $ = id => document.getElementById(id);
const svgNS = 'http://www.w3.org/2000/svg';
const field = $('name');
const encoder = new TextEncoder();
let namesHere = new Set();
let active = null;
let previous = null;
let pollTimer, poll, hideTimer;
let mode = 'checking';
let asking = null, askAfter = 0;

function read(key) {
  try { return localStorage.getItem('qoo.' + key); } catch { return null; }
}

function save(key, value) {
  try { localStorage.setItem('qoo.' + key, value); } catch { /* Storage is optional. */ }
}

const system = matchMedia('(prefers-color-scheme: dark)');
function theme(mode) {
  document.documentElement.dataset.theme = mode;
  $('theme').querySelector('use').setAttribute('href', mode === 'dark' ? '#sun' : '#moon');
  $('theme').ariaLabel = 'Use ' + (mode === 'dark' ? 'light' : 'dark') + ' theme';
}
const saved = read('theme');
let followSystem = !['light', 'dark'].includes(saved);
theme(followSystem ? (system.matches ? 'dark' : 'light') : saved);
system.onchange = () => {
  if (followSystem) theme(system.matches ? 'dark' : 'light');
};
$('theme').onclick = () => {
  followSystem = false;
  const mode = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  theme(mode);
  save('theme', mode);
};

function label(tag, text, cls) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function icon(id) {
  const svg = document.createElementNS(svgNS, 'svg');
  const use = document.createElementNS(svgNS, 'use');
  use.setAttribute('href', '#' + id);
  svg.setAttribute('aria-hidden', 'true');
  svg.append(use);
  return svg;
}

function pointer(color) {
  const cursor = icon('pointer');
  cursor.style.color = typeof color === 'string' && /^#[0-9a-f]{6}$/i.test(color) ? color : '#afccff';
  return cursor;
}

function person(row) {
  const li = document.createElement('li');
  const who = label('span', '', 'who');
  who.append(label('bdi', row.name));
  if (row.admin === true) who.append(label('span', 'admin', 'badge'));
  if (row.agent === true) who.append(label('span', 'agent', 'badge'));
  const place = label('span', '', 'place');
  if (typeof row.desktop === 'string' && row.desktop) {
    place.append(icon('monitor'), label('bdi', row.desktop));
  }
  li.append(pointer(row.color), who, place);
  return li;
}

// Match the gateway before comparing names, counting bytes or saving one.
function screenName(value) {
  return value.normalize('NFC').replace(/ +/g, ' ').replace(/^ | $/g, '');
}

function checkName() {
  const name = screenName(field.value);
  let message = '';
  if (!name.trim()) message = 'Enter a name.';
  else if (/[|,="\\]/.test(name)) message = 'Names can’t contain | , = " or \\';
  else if (/[\x00-\x1f\x7f\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/.test(name)) {
    message = 'Remove invisible formatting characters from your name.';
  } else if (encoder.encode(name).length > 39) {
    message = 'Shorten your name to 39 bytes. Some letters and emoji use more than one byte.';
  }
  const error = $('name-error');
  if (error.textContent !== message) error.textContent = message;
  error.hidden = !message;
  field.setAttribute('aria-invalid', String(!!message));
  const listed = !message && namesHere.has(name);
  const returning = listed && read('lastConnectedName') === name;
  $('name-warning').hidden = !listed || returning;
  $('name-return').hidden = !returning;
  return message ? '' : name;
}

function showPeople(rows, status) {
  namesHere = new Set(rows.map(row => screenName(row.name)));
  if (field.value) checkName();
  $('count').hidden = !!status;
  $('count').textContent = rows.length;
  $('list-status').hidden = rows.length > 0;
  $('list-status').textContent = status || (rows.length ? '' : 'Nobody else is here yet.');
  $('people').replaceChildren(...rows.map(person));
}

function stopPolling() {
  clearTimeout(pollTimer);
  poll?.abort();
  poll = null;
}

function notice(text) {
  $('notice').textContent = text;
  $('notice').hidden = !text;
}

// Only an explicit reply from the gateway can reveal the old name form.
function entry(next, title, intro, main = false) {
  const manual = next === 'manual';
  const admitted = manual || next === 'in';
  const ask = next === 'new' || next === 'asked';
  if (manual && mode !== 'manual') field.value = read('name') || '';
  if (!manual) field.value = '';
  field.disabled = !manual;
  $('manual').hidden = $('note').hidden = !manual;
  $('identity').hidden = next !== 'in';
  if (next !== 'in') $('identity').replaceChildren();
  $('join').hidden = $('theme').hidden = $('roster').hidden = !admitted;
  $('main').hidden = !main;
  if ($('title').textContent !== title) $('title').textContent = title;
  if ($('intro').textContent !== intro) $('intro').textContent = intro;
  // A new tab may already find a pending request. Its age is unknown.
  if (next === 'asked' && !askAfter) askAfter = Date.now() + 60000;
  if (admitted || next === 'out') askAfter = 0;
  if ((admitted && ['asked', 'new'].includes(mode)) || (mode === 'out' && next !== 'out')) notice('');
  $('ask').hidden = !ask;
  $('ask').disabled = Date.now() < askAfter;
  $('ask').textContent = next === 'asked' ? 'Ask again' : 'Ask to come in';
  mode = next;
}

function present(data) {
  const signed = data.signin === true;
  if (!signed && data.signin !== undefined && data.signin !== false) throw Error();
  const you = signed ? data.you : null;
  if (signed && you !== null && (typeof you?.login !== 'string' || typeof you.name !== 'string' ||
      !['new', 'asked', 'in', 'out'].includes(you.state))) throw Error();
  if (signed && you?.state !== 'in') {
    showPeople([], '');
    if (!you) return entry('unknown', 'We couldn’t identify you',
      'Open this page from a device signed in to Tailscale.');
    if (you.state === 'out') return entry('out', 'Access denied', 'You don’t have access to this workspace.');
    if (you.state === 'asked') return entry('asked', 'Waiting for approval',
      'Keep this page open. Your request went to the main screen. This page will update automatically when you’re let in.');
    return entry('new', 'Request access', 'You are signed in as ' + you.login + '.');
  }
  const main = signed ? data.main === true && you.admin === true : data.main !== false;
  entry(signed ? 'in' : 'manual', main ? 'Choose a screen' : 'Open your screen',
    main ? 'Open your own view or join everyone on the main screen.'
      : signed ? 'Open your own view of the workspace.' : 'Choose a name to open your own view of the workspace.', main);
  if (signed) $('identity').replaceChildren(pointer(you.color), label('bdi', you.name));
  showPeople(data.people.filter(p => typeof p?.name === 'string'));
}

function socketURL(screen) {
  const url = new URL('/ws', location.href);
  url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  url.searchParams.set('screen', screen);
  return url;
}

$('ask').onclick = () => {
  if (asking || !['new', 'asked'].includes(mode) || Date.now() < askAfter) return;
  stopPolling();
  notice('');
  $('ask').disabled = true;
  $('ask').textContent = 'Sending request…';
  askAfter = Date.now() + 60000;
  const request = asking = {};
  function finish(error) {
    if (asking !== request) return;
    clearTimeout(request.timer);
    asking = null;
    if (error) notice(error);
    refresh();
  }
  const failure = 'The request could not be confirmed. Please try again in a minute.';
  try {
    const socket = request.socket = new WebSocket(socketURL('ask').href, 'binary');
    socket.onclose = event => finish(event.code === 1000 ? '' : event.reason || failure);
    request.timer = setTimeout(() => {
      finish(failure);
      socket.close();
    }, 10000);
  } catch { finish(failure); }
};

async function refresh() {
  stopPolling();
  if ($('lobby').hidden || document.hidden || asking) return;
  const current = poll = new AbortController();
  const deadline = setTimeout(() => current.abort(), 8000);
  try {
    const response = await fetch('/api/here', { cache: 'no-store', signal: current.signal });
    if (!response.ok) throw Error();
    const data = await response.json();
    if (data.ok !== true || !Array.isArray(data.people)) throw Error();
    if (poll === current) present(data);
  } catch {
    if (poll === current) {
      if (mode !== 'manual') entry('checking', 'Can’t check access', 'We’ll try again in a few seconds.');
      showPeople([], 'The list is unavailable right now.');
    }
  } finally {
    clearTimeout(deadline);
    if (poll === current) pollTimer = setTimeout(refresh, 5000);
  }
}

function show(id) {
  for (const panel of ['lobby', 'screen', 'lost']) $(panel).hidden = panel !== id;
  document.title = 'qoo · ' + ({ lobby: 'Choose a screen', screen: 'Screen', lost: 'Disconnected' })[id];
  if (id === 'lobby') refresh();
  else stopPolling();
}

function controls(expanded) {
  $('quick').hidden = expanded || $('touch').hidden;
  $('handle').hidden = expanded;
  $('handle').setAttribute('aria-expanded', String(expanded));
  $('bar').hidden = !expanded;
}
$('quick').onclick = () => {
  controls(true);
  $('typing').focus();
  collapseLater();
};

function collapseLater() {
  clearTimeout(hideTimer);
  if (!active?.live) return;
  hideTimer = setTimeout(() => {
    if ($('bar').matches(':focus-within, :hover')) return;
    controls(false);
  }, 3000);
}
$('handle').onclick = event => {
  controls(true);
  if (event.detail === 0) $('leave').focus();
  collapseLater();
};
$('bar').onpointerleave = $('bar').onfocusout = collapseLater;

function fullscreenLabel() {
  const button = $('full');
  button.hidden = !document.fullscreenEnabled;
  button.title = button.ariaLabel = document.fullscreenElement ? 'Exit full screen' : 'Full screen';
}
document.addEventListener('fullscreenchange', fullscreenLabel);
fullscreenLabel();
$('full').onclick = async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await $('screen').requestFullscreen();
  } catch { /* Some browsers restrict fullscreen to specific contexts. */ }
  active?.rfb?.focus();
  collapseLater();
};

let feedbackTimer;
function feedback(message) {
  clearTimeout(feedbackTimer);
  $('feedback').textContent = message;
  $('feedback').hidden = !message;
  if (message) feedbackTimer = setTimeout(() => feedback(''), 5000);
}

// Each opening has a fresh token. A slow reply can unlock its button but
// must never put an earlier clipboard into a newly opened panel.
let panel = null;
function clearTransfer() {
  panel = null;
  $('transfer').close();
  $('outgoing').value = $('incoming').value = '';
  $('incoming').hidden = true;
  $('sent').textContent = $('received').textContent = '';
}
$('clipboard').onclick = () => {
  if (!active?.own || !active.live) return;
  panel = {};
  $('get').disabled = !!active.copy;
  $('send').disabled = !!active.clip;
  $('transfer').showModal();
};
$('done').onclick = clearTransfer;
$('transfer').oncancel = clearTransfer;

function transfer(command) {
  if (!panel || !active?.own || !active.live || active[command]) return;
  const send = command === 'clip';
  if (send && [...$('outgoing').value].length > 256 * 1024) {
    $('sent').textContent = 'Send up to 262,144 characters at once.';
    return;
  }
  active[command] = panel;
  $(send ? 'send' : 'get').disabled = true;
  $(send ? 'sent' : 'received').textContent = send ? 'Sending…' : 'Getting text…';
  if (!send) {
    $('incoming').hidden = true;
    $('incoming').value = '';
  }
  active.socket.send(send ? 'clip ' + $('outgoing').value : 'copy');
}
$('send').onclick = () => transfer('clip');
$('get').onclick = () => transfer('copy');

function textReply(session, reply) {
  const error = typeof reply.error === 'string' ? reply.error : 'The screen could not process the text.';
  if (reply.to === 'type') {
    if (reply.ok !== true) feedback(error);
    return;
  }
  if (!['copy', 'clip'].includes(reply.to) || !session[reply.to]) return;
  const send = reply.to === 'clip';
  const target = session[reply.to];
  session[reply.to] = null;
  $(send ? 'send' : 'get').disabled = false;
  if (target !== panel) return;
  if (reply.ok !== true) $(send ? 'sent' : 'received').textContent = error;
  else if (send) $('sent').textContent = 'Sent. Paste in the app on your screen.';
  else if (typeof reply.text === 'string' && reply.text) {
    $('received').textContent = 'Copy the selected text to this device.';
    $('incoming').hidden = false;
    $('incoming').value = reply.text;
    $('incoming').focus();
    $('incoming').select();
  } else $('received').textContent = 'The screen clipboard is empty.';
}

// The dedicated field sends committed text on personal screens. The canvas
// keeps noVNC’s keyboard path and the main screen only accepts keys.
function touchKeyboard(session) {
  if (!session.own && !navigator.maxTouchPoints) return;
  const input = $('typing');
  const { rfb } = session;
  const ready = () => active === session && session.live && document.activeElement === input;
  function text(value) {
    if (!ready() || !value) return;
    if (session.own) {
      if ([...value].length > 2000) return feedback('Type up to 2,000 characters at once.');
      session.socket.send('type ' + value);
      return;
    }
    for (const char of value.normalize('NFC')) {
      const n = char.codePointAt(0);
      if (n < 32 || n === 127) continue;
      // Explicit Shift for the US layout used in the demo. A symbol by
      // itself can arrive as the corresponding unshifted physical key.
      const shifted = /[A-Z~!@#$%^&*()_+{}|:"<>?]/.test(char);
      if (shifted) rfb.sendKey(0xffe1, 'ShiftLeft', true);
      try {
        rfb.sendKey(n <= 255 ? n : 0x01000000 + n);
      } finally {
        if (shifted) rfb.sendKey(0xffe1, 'ShiftLeft', false);
      }
    }
  }
  // A space gives the native keyboard something to delete on Backspace.
  const reset = () => {
    input.value = ready() ? ' ' : '';
    input.setSelectionRange(input.value.length, input.value.length);
  };
  input.onfocus = reset;
  let committed;
  input.onblur = () => { committed = null; input.value = ''; };
  input.onpaste = input.ondrop = event => event.preventDefault();
  input.addEventListener('compositionend', event => {
    if (!ready()) return;
    text(event.data);
    // Some keyboards follow compositionend with an insert for the same text.
    committed = event.data;
    setTimeout(() => { committed = null; }, 0);
    reset();
  });
  input.oninput = event => {
    if (event.isComposing || !ready()) return;
    if (event.inputType === 'insertText' && event.data !== committed) text(event.data);
    else if (event.inputType === 'insertLineBreak') {
      if (session.own) text('\n');
      else rfb.sendKey(0xff0d, 'Enter');
    } else if (event.inputType === 'deleteContentBackward') {
      if (session.own) text('\b');
      else rfb.sendKey(0xff08, 'Backspace');
    }
    committed = null;
    reset();
  };
  $('touch').hidden = false;
}

// Watch the browser's viewport, never the canvas whose resolution we change.
// The first observation catches resizes during the noVNC handshake.
function watchSize(session, mount, openingSize) {
  let last = openingSize;
  session.observer = new ResizeObserver(() => {
    if (active !== session) return;
    clearTimeout(session.resizeTimer);
    session.resizeTimer = setTimeout(() => {
      if (active !== session || session.socket.readyState !== WebSocket.OPEN) return;
      const width = mount.clientWidth, height = mount.clientHeight;
      const size = width + 'x' + height;
      if (!width || !height || size === last) return;
      session.socket.send('size ' + size);
      last = size;
    }, 300);
  });
  session.observer.observe(mount);
}

// Detach the whole mount first. A late frame or disconnect from the previous
// noVNC instance can only touch the old, detached subtree.
function stop() {
  const session = active;
  active = null;
  clearTimeout(hideTimer);
  clearTransfer();
  feedback('');
  $('clipboard').hidden = true;
  $('display').replaceChildren();
  $('touch').hidden = true;
  $('typing').value = '';
  $('typing').replaceWith($('typing').cloneNode(false));
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  if (!session) return;
  clearTimeout(session.deadline);
  clearTimeout(session.resizeTimer);
  session.observer?.disconnect();
  try { session.rfb?.disconnect(); } catch { /* A failed viewer may already be detached. */ }
  session.socket?.close();
}

function lost(session, reason) {
  if (active !== session) return;
  const message = reason || 'The connection to qoo was lost.';
  if (mode === 'in') {
    notice(message);
    leave();
    return;
  }
  stop();
  $('reason').textContent = message;
  show('lost');
  $('retry').focus();
}

async function openScreen(choice) {
  if (active) return;
  notice('');
  previous = choice;
  const session = active = { live: false, own: choice.screen === 'own' };
  show('screen');
  $('state').textContent = 'Connecting…';
  $('state').classList.remove('live');
  controls(true);
  const mount = document.createElement('div');
  $('display').append(mount);
  session.deadline = setTimeout(() => lost(session, 'The screen took too long to open.'), 20000);
  try {
    const { default: RFB } = await import('/novnc/core/rfb.js');
    if (active !== session) return;
    const url = socketURL(choice.screen);
    let openingSize;
    if (choice.screen === 'own') {
      const width = mount.clientWidth, height = mount.clientHeight;
      openingSize = width + 'x' + height;
      if (choice.name) url.searchParams.set('name', choice.name);
      url.searchParams.set('width', width);
      url.searchParams.set('height', height);
    }
    // Keep the raw socket's close reason. noVNC's disconnect event reports
    // only whether shutdown was clean.
    const socket = session.socket = new WebSocket(url.href, 'binary');
    // noVNC expects only binary frames. Claim gateway replies before it attaches.
    socket.addEventListener('message', event => {
      if (typeof event.data !== 'string') return;
      event.stopImmediatePropagation();
      if (session !== active || !session.live) return;
      let reply;
      try { reply = JSON.parse(event.data); } catch { return; }
      if (reply && session.own) textReply(session, reply);
    });
    socket.addEventListener('close', event => lost(session, event.reason));
    const rfb = session.rfb = new RFB(mount, socket);
    rfb.scaleViewport = true;
    rfb.resizeSession = false;
    rfb.background = '#090f1d';
    rfb.addEventListener('connect', () => {
      if (active !== session || session.live) return;
      clearTimeout(session.deadline);
      session.live = true;
      touchKeyboard(session);
      if (choice.screen === 'own') {
        $('clipboard').hidden = false;
        // A saved form value can also be a refused attempt. Only remember a
        // return hint after this viewer actually connected.
        if (choice.name) save('lastConnectedName', choice.name);
        watchSize(session, mount, openingSize);
      }
      $('state').textContent = 'Connected';
      $('state').classList.add('live');
      rfb.focus();
      collapseLater();
    });
    rfb.addEventListener('credentialsrequired', () => lost(session, 'This screen requires credentials.'));
    rfb.addEventListener('disconnect', () => lost(session));
  } catch {
    lost(session, 'The screen could not open. Check that qoo and its viewer are available.');
  }
}

function leave() {
  stop();
  if (mode === 'in') {
    previous = null;
    entry('checking', 'Checking access…', '');
    showPeople([], '');
    show('lobby');
    return;
  }
  if (field.value) checkName();
  show('lobby');
  (previous?.screen === 'main' ? $('main') : field).focus();
  previous = null;
}
$('leave').onclick = $('back').onclick = leave;
$('retry').onclick = () => openScreen(previous);
$('main').onclick = () => {
  if (!$('main').hidden) openScreen({ screen: 'main' });
};
field.oninput = checkName;
$('join').onsubmit = event => {
  event.preventDefault();
  if (mode === 'in') return openScreen({ screen: 'own' });
  if (mode !== 'manual') return;
  const name = checkName();
  if (!name) {
    field.focus();
    return;
  }
  field.value = name;
  save('name', name);
  openScreen({ screen: 'own', name });
};
window.addEventListener('pagehide', () => {
  if (asking) {
    clearTimeout(asking.timer);
    asking.socket.close();
    asking = null;
  }
  if (active) lost(active, 'The screen closed when you left this page.');
  stopPolling();
  if (mode !== 'manual') {
    entry('checking', 'Checking access…', '');
    showPeople([], '');
    notice('');
  }
});
document.addEventListener('visibilitychange', refresh);
window.addEventListener('pageshow', event => { if (event.persisted) refresh(); });
refresh();
