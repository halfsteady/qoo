const $ = id => document.getElementById(id);
const svgNS = 'http://www.w3.org/2000/svg';
const field = $('name');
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

function showPeople(rows, status) {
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
    if (poll === current) showPeople(data.people.filter(p => typeof p?.name === 'string'));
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

// Detach the whole mount first. A late frame or disconnect from the previous
// noVNC instance can only touch the old, detached subtree.
function stop() {
  const session = active;
  active = null;
  clearTimeout(hideTimer);
  $('display').replaceChildren();
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  if (!session) return;
  clearTimeout(session.deadline);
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
    if (choice.screen === 'own') {
      url.searchParams.set('name', choice.name);
      url.searchParams.set('width', mount.clientWidth);
      url.searchParams.set('height', mount.clientHeight);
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
      if (active !== session) return;
      clearTimeout(session.deadline);
      session.live = true;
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
  show('lobby');
  (previous?.screen === 'main' ? $('main') : field).focus();
  previous = null;
}
$('leave').onclick = $('back').onclick = leave;
$('retry').onclick = () => openScreen(previous);
$('main').onclick = () => openScreen({ screen: 'main' });
field.value = read('name') || '';
field.oninput = () => {
  $('name-error').hidden = true;
  field.removeAttribute('aria-invalid');
};
$('join').onsubmit = event => {
  event.preventDefault();
  const name = field.value.trim();
  if (!name || Array.from(name).length > 40) {
    $('name-error').hidden = false;
    field.setAttribute('aria-invalid', 'true');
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
