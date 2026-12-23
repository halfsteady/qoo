const $ = id => document.getElementById(id);
const svgNS = 'http://www.w3.org/2000/svg';
const field = $('name');
const encoder = new TextEncoder();
let namesHere = new Set();
let active = null;
let previous = null;
let pollTimer, poll, hideTimer;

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

function person(row) {
  const li = document.createElement('li');
  const cursor = icon('pointer');
  cursor.style.color = typeof row.color === 'string' && /^#[0-9a-f]{6}$/i.test(row.color) ? row.color : '#afccff';
  const who = label('span', '', 'who');
  who.append(label('bdi', row.name));
  if (row.admin === true) who.append(label('span', 'admin', 'badge'));
  if (row.agent === true) who.append(label('span', 'agent', 'badge'));
  const place = label('span', '', 'place');
  if (typeof row.desktop === 'string' && row.desktop) {
    place.append(icon('monitor'), label('bdi', row.desktop));
  }
  li.append(cursor, who, place);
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

async function refresh() {
  stopPolling();
  if ($('lobby').hidden || document.hidden) return;
  const current = poll = new AbortController();
  const deadline = setTimeout(() => current.abort(), 8000);
  try {
    const response = await fetch('/api/here', { cache: 'no-store', signal: current.signal });
    if (!response.ok) throw Error();
    const data = await response.json();
    if (data.ok !== true || !Array.isArray(data.people)) throw Error();
    if (poll === current) {
      const main = data.main !== false;
      $('main').hidden = !main;
      $('title').textContent = main ? 'Choose a screen' : 'Open your screen';
      $('intro').textContent = main ? 'Open your own view or join everyone on the main screen.'
        : 'Choose a name to open your own view of the workspace.';
      showPeople(data.people.filter(p => typeof p?.name === 'string'));
    }
  } catch {
    if (poll === current) showPeople([], 'The list is unavailable right now.');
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
  $('handle').hidden = expanded;
  $('handle').setAttribute('aria-expanded', String(expanded));
  $('bar').hidden = !expanded;
}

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

// A phone keyboard commits text to an editable element. Only this explicit
// field translates text to keysyms. The canvas keeps noVNC's keyboard path.
function touchKeyboard(session) {
  if (!navigator.maxTouchPoints) return;
  const input = $('typing');
  const { rfb } = session;
  const ready = () => active === session && session.live && document.activeElement === input;
  function text(value) {
    if (!ready()) return;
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
  input.onblur = () => { input.value = ''; };
  input.onpaste = input.ondrop = event => event.preventDefault();
  input.addEventListener('compositionend', event => {
    if (event.data) text(event.data);
    reset();
  });
  input.oninput = event => {
    if (event.isComposing || !ready()) return;
    if (event.inputType === 'insertText' && event.data) text(event.data);
    else if (event.inputType === 'insertLineBreak') rfb.sendKey(0xff0d, 'Enter');
    else if (event.inputType === 'deleteContentBackward') rfb.sendKey(0xff08, 'Backspace');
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
  stop();
  $('reason').textContent = reason || 'The connection to qoo was lost.';
  show('lost');
  $('retry').focus();
}

async function openScreen(choice) {
  if (active) return;
  previous = choice;
  const session = active = { live: false };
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
    const url = new URL('/ws', location.href);
    url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    url.searchParams.set('screen', choice.screen);
    let openingSize;
    if (choice.screen === 'own') {
      const width = mount.clientWidth, height = mount.clientHeight;
      openingSize = width + 'x' + height;
      url.searchParams.set('name', choice.name);
      url.searchParams.set('width', width);
      url.searchParams.set('height', height);
    }
    // Keep the raw socket's close reason. noVNC's disconnect event reports
    // only whether shutdown was clean.
    const socket = session.socket = new WebSocket(url.href, 'binary');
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
        // A saved form value can also be a refused attempt. Only remember a
        // return hint after this viewer actually connected.
        save('lastConnectedName', choice.name);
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
  if (field.value) checkName();
  show('lobby');
  (previous?.screen === 'main' ? $('main') : field).focus();
  previous = null;
}
$('leave').onclick = $('back').onclick = leave;
$('retry').onclick = () => openScreen(previous);
$('main').onclick = () => openScreen({ screen: 'main' });
field.value = read('name') || '';
if (field.value) checkName();
field.oninput = checkName;
$('join').onsubmit = event => {
  event.preventDefault();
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
  stopPolling();
  if (active) lost(active, 'The screen closed when you left this page.');
});
document.addEventListener('visibilitychange', refresh);
window.addEventListener('pageshow', event => { if (event.persisted) refresh(); });
refresh();
