const $ = id => document.getElementById(id);
const svgNS = 'http://www.w3.org/2000/svg';
const field = $('name');
const encoder = new TextEncoder();
let namesHere = new Set();
let active = null;
let offline = false; // Local gateways can work even when navigator.onLine starts false.
let previous = null;
let pollTimer, poll, hideTimer;
let mode = 'checking';
let login = null, question = 0;
let asking = null, askAfter = 0;
let yours = [], accountsShown = false, refusedName = '', returning = null;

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

function nameProblem(name) {
  if (!name.trim()) return 'Enter a name.';
  if (/[|,="\\]/.test(name)) return 'Names can’t contain | , = " or \\';
  if (/[\x00-\x1f\x7f\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/.test(name)) {
    return 'Remove invisible formatting characters from the name.';
  }
  if (encoder.encode(name).length > 39) {
    return 'Shorten the name to 39 bytes. Some letters and emoji use more than one byte.';
  }
  return '';
}

function checkName() {
  const name = screenName(field.value);
  const message = nameProblem(name);
  const error = $('name-error');
  if (error.textContent !== message) error.textContent = message;
  error.hidden = !message;
  field.setAttribute('aria-invalid', String(!!message));
  const listed = !message && namesHere.has(name);
  const returning = listed && read('lastConnectedName') === name;
  $('name-warning').hidden = !listed || returning;
  $('name-return').hidden = !returning;
  // Hidden descriptions are still read when referenced explicitly.
  const visible = ['name-error', 'name-warning', 'name-return'].find(id => !$(id).hidden);
  const description = visible ? visible + ' note' : 'note';
  if (field.getAttribute('aria-describedby') !== description) field.setAttribute('aria-describedby', description);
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

// A hint for the signed-in chooser on this device. A new account has no
// number until the gateway answers. A reconnect is still the same choice.
let lastScreen = read('lastScreen');
function rememberScreen(choice) {
  if (choice.login === null || choice.create || choice.remembered) return;
  choice.remembered = true;
  lastScreen = choice.as || choice.screen;
  save('lastScreen', lastScreen);
}

function accountId(id) {
  return typeof id === 'string' && /^[0-9a-f]{16}$/.test(id);
}

function accountButton(id) {
  return document.querySelector(`button[data-id="${id}"]`) || $('accounts').firstElementChild;
}

// The owner's own accounts for this and that. Nobody else is sent any.
function showAccounts(rows) {
  const before = JSON.stringify(yours);
  yours = rows || [];
  $('accounts').hidden = !rows;
  // Only promote a choice in the current offer. Keep the other buttons in
  // order, and leave them alone across polls while nothing has changed.
  const recent = yours.find(row => row.id === lastScreen);
  if (JSON.stringify(yours) === before && recent?.id === $('recent').firstElementChild?.dataset.id) return;
  const focused = document.activeElement.dataset.id;
  const others = yours.filter(row => row !== recent);
  $('accounts-count').hidden = !others.length;
  $('accounts-count').textContent = others.length;
  function option(row) {
    const button = label('button', '');
    button.dataset.id = row.id;
    if (row === recent) {
      button.className = 'primary';
      button.append('Open as ', label('bdi', row.name));
    } else {
      button.append(pointer(row.color), label('bdi', row.name));
    }
    if (row.here === true) {
      const place = label('span', '', 'place');
      place.append(icon('monitor'), label('bdi', row.desktop || 'Already open'));
      button.append(place);
      button.setAttribute('aria-describedby', row === recent ? 'recent-note' : 'accounts-note');
    }
    button.ariaLabel = 'Open as ' + row.name + (row.here !== true ? '' : row.desktop ? ', on ' + row.desktop : ', already open');
    button.onclick = () => openAccount(row);
    return button;
  }
  $('recent').replaceChildren();
  if (recent) $('recent').append(option(recent));
  if (recent?.here === true) {
    const note = label('p', 'You’ll share its screen and pointer across devices.');
    note.id = 'recent-note';
    $('recent').append(note);
  }
  $('yours').replaceChildren(...others.map(row => {
    const li = document.createElement('li');
    li.append(option(row));
    return li;
  }));
  if (focused) accountButton(focused).focus();
  if (others.length && !accountsShown) $('accounts').open = accountsShown = true;
}

function accountsOf(data) {
  if (data.signin !== true || data.you?.state !== 'in' || data.you.owner !== true || !Array.isArray(data.yours)) return null;
  return data.yours.filter(row => typeof row?.name === 'string' && accountId(row.id));
}

function accountError(message) {
  $('account-error').textContent = message;
  $('account-error').hidden = !message;
  $('account').setAttribute('aria-invalid', String(!!message));
  if (message) {
    $('account').focus();
    // A refusal can arrive before the rest of the card has settled.
    requestAnimationFrame(() => $('create').scrollIntoView({ block: 'nearest' }));
  }
}

// It may have been renamed in Qooers since.
function nameAccount(choice, data) {
  const row = choice.as && accountsOf(data)?.find(row => row.id === choice.as);
  if (row) [choice.who, choice.color] = [row.name, row.color];
  if (choice.who) document.title = 'qoo · ' + choice.who;
}

// Back from a screen the keyboard is where it was, unless somebody has moved on by
// then or there is something to read first.
function backToButton() {
  const from = returning;
  returning = null;
  if (!from || !$('notice').hidden || document.activeElement !== document.body) return;
  if (from.who) accountButton(from.as).focus();
  else if (from.screen === 'main') $('main').focus();
  else $('join').lastElementChild.focus();
}

function openAccount(row) {
  openScreen({ screen: 'own', as: row.id, who: row.name, color: row.color });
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
function entry(next, title, intro, main = false, accounts = null) {
  const manual = next === 'manual';
  const admitted = manual || next === 'in';
  if (next !== 'in') $('connect-mac').hidden = true;
  if (manual && mode !== 'manual' && !field.value) field.value = read('name') || '';
  if (!manual) field.value = '';
  field.disabled = !manual;
  $('manual').hidden = !manual;
  $('identity').hidden = next !== 'in';
  if (next !== 'in') $('identity').replaceChildren();
  $('join').hidden = $('theme').hidden = $('roster').hidden = !admitted;
  if (main && ($('main').hidden || mode !== next)) {
    $('main').classList.toggle('admin', !manual);
    $('main').replaceChildren(icon(manual ? 'monitor' : 'shield'), manual ? 'Join the main screen' : 'Open the admin screen');
    if (manual) $('main').removeAttribute('aria-describedby');
    else $('main').setAttribute('aria-describedby', 'admin-note');
  }
  $('main').hidden = !main;
  $('admin-note').hidden = !main || manual;
  $('detail').hidden = !admitted || !finer();
  showAccounts(accounts);
  const adminFirst = main && !manual && lastScreen === 'main';
  if ($('main').classList.contains('primary') !== adminFirst) {
    // Move the form so the button and its warning always stay together.
    if (adminFirst) $('admin-note').after($('join'));
    else $('main').before($('join'));
    $('main').classList.toggle('primary', adminFirst);
  }
  $('join').lastElementChild.classList.toggle('primary', !adminFirst && !$('recent').firstElementChild);
  if ($('title').textContent !== title) $('title').textContent = title;
  if ($('intro').textContent !== intro) $('intro').textContent = intro;
  // A new tab may already find a pending request. Its age is unknown.
  if (next === 'asked' && !askAfter) askAfter = Date.now() + 60000;
  if (admitted || next === 'out') askAfter = 0;
  // (Not while checking: a name that was refused is still there to be changed.)
  if (!accounts && next !== 'checking') $('account').value = '';
  if ((admitted && ['asked', 'new'].includes(mode)) || (mode === 'out' && next !== 'out')) notice('');
  const button = $('ask');
  const disabled = Date.now() < askAfter;
  const ask = next === 'new' || (next === 'asked' && !disabled);
  if (!ask && document.activeElement === button) $('title').focus();
  button.hidden = !ask;
  if (button.ariaDisabled !== String(disabled)) button.ariaDisabled = String(disabled);
  const label = next === 'asked' ? 'Ask again' : 'Ask to come in';
  if (button.textContent !== label) button.textContent = label;
  // Why a new account could not be is said where its name is, if that is still there.
  if (refusedName && next !== 'checking') {
    if (accounts) accountError(refusedName);
    else notice(refusedName);
    refusedName = '';
  }
  // The heading already says “Access denied” on refusal.
  if (mode !== next) {
    $('access-status').textContent = mode === 'asked' && next === 'in' ?
      'Access granted. Apps run on the host. Others may see what you open.' : '';
  }
  mode = next;
}

function offersMain(data) {
  if (data.signin === true) return data.main === true && data.you?.owner === true;
  return data.main !== false;
}

function present(data) {
  const signed = data.signin === true;
  if (!signed && data.signin !== undefined && data.signin !== false) throw Error();
  const you = signed ? data.you : null;
  if (signed && you !== null && (typeof you?.login !== 'string' || typeof you.name !== 'string' ||
      !['new', 'asked', 'in', 'out'].includes(you.state))) throw Error();
  $('connect-mac').hidden = !(you?.owner === true && you.state === 'in' && data.macs === true);
  login = you?.state === 'in' ? you.login : null;
  if (signed && you?.state !== 'in') {
    showPeople([], '');
    if (!you) return entry('unknown', 'We couldn’t identify you',
      'Open this page from a device signed in to Tailscale.');
    if (you.state === 'out') return entry('out', 'Access denied', 'You don’t have access to this workspace.');
    if (you.state === 'asked') return entry('asked', 'Waiting for approval',
      'Keep this page open. It will update automatically.');
    return entry('new', 'Request access', 'You are signed in as ' + you.login + '.');
  }
  const main = offersMain(data);
  let intro = signed ?
    'Apps run on the host. Home is your own desktop. Only you and admins can see it until you share it. Changes to shared windows affect everyone using them.' :
    'Apps run on the host. Others may see what you open. Moving, editing or closing a window affects everyone who shares it. In your view, you can switch desktops and zoom independently.';
  if (main) intro += signed ? ' Only the owner can open the admin screen.' : ' Join the main screen to share the same view.';
  const again = you?.resume === true;
  const join = $('join').lastElementChild.firstChild;
  const action = again ? 'Return to my view' : 'Open my view';
  if (join.nodeValue !== action) join.nodeValue = action;
  const title = main ? 'Choose a screen' : signed ? 'You’re in' : 'Open your view';
  entry(signed ? 'in' : 'manual', title, again && !main ? '' : intro, main, accountsOf(data));
  if (signed) {
    $('identity').replaceChildren(pointer(you.color), label('bdi', you.name));
    if (you.admin === true && you.owner !== true) $('identity').append(label('span', 'admin', 'badge'));
  }
  showPeople(data.people.filter(p => typeof p?.name === 'string'));
  if (signed) backToButton();
}

function socketURL(screen) {
  const url = new URL('/ws', location.href);
  url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  url.searchParams.set('screen', screen);
  return url;
}

$('ask').onclick = () => {
  if (asking || !['new', 'asked'].includes(mode) || $('ask').ariaDisabled === 'true' || Date.now() < askAfter) return;
  networkLost(false);
  stopPolling();
  notice('');
  $('ask').ariaDisabled = 'true';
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

async function access(signal) {
  const response = await fetch('/api/here', { cache: 'no-store', signal });
  if (!response.ok) throw Error();
  const data = await response.json();
  if (data.ok !== true || !Array.isArray(data.people)) throw Error();
  return data;
}

// A browser can restore the whole chooser from its cache, even with
// no-cache on the HTML. Check once on arrival and when replacing a line.
const thisPage = new URL(import.meta.url).pathname;
function changed(page) {
  return typeof page === 'string' && /^\/[0-9a-f]{16}\/page\.js$/.test(page) && page !== thisPage;
}
let update = null;
function hasDraft() {
  // Type normally has one space so the keyboard can send Backspace.
  const typing = $('typing').value;
  return (typing && typing !== ' ') || $('outgoing').value || $('account').value ||
    (field.value && field.value !== read('name'));
}

// Check the new module without running it in this document. The door
// serves this URL as immutable so the reload can use the same bytes.
function preload(page) {
  return new Promise(resolve => {
    const link = document.createElement('link');
    const timer = setTimeout(() => finish(false), 4500);
    function finish(ok) {
      clearTimeout(timer);
      link.remove();
      resolve(ok);
    }
    link.rel = 'modulepreload';
    link.href = page;
    link.onload = () => finish(true);
    link.onerror = () => finish(false);
    document.head.append(link);
  });
}

function reloadPage(manual, target = update) {
  if (!target) return false;
  const marker = 'qoo.loaded.' + target.page;
  try {
    if (!manual && ((target.screen && !target.reader) || sessionStorage.getItem(marker))) return false;
    sessionStorage.setItem(marker, '1');
    // A chooser has no screen to reopen. Still skip the check on arrival
    // if the door reports a different version on every request.
    if (target.reader || !target.screen) {
      sessionStorage.setItem('qoo.resume', JSON.stringify({ ...target, until: Date.now() + 30000 }));
    }
  } catch {
    // Without a way to remember the attempt, only a click may reload.
    if (!manual) return false;
  }
  update = null;
  if (manual) cover(true);
  $(target.screen ? 'connection' : 'title').textContent = 'Updating the page…';
  location.reload();
  return true;
}
$('reload')?.addEventListener('click', () => reloadPage(true));

async function renew(session, choice, data) {
  if (!$('update')) return false; // A plain /page.js can meet an earlier index.html.
  update = null;
  $('update').hidden = true;
  if (!changed(data.page) || choice.create) return false;
  const reader = choice.login !== null && typeof data.reader === 'string' &&
    /^[0-9a-f]{32}$/.test(data.reader) ? data.reader : null;
  const now = reader && !document.fullscreenElement && !choice.hadText && !hasDraft();
  if (now) $('connection').textContent = 'Updating the page…';
  const ready = await preload(data.page);
  if (active !== session) return false;
  if (offline || document.hidden) {
    interrupted(session);
    return false;
  }
  if (ready) {
    update = { page: data.page, reader, screen: choice.screen, as: choice.as };
    if (now && reloadPage(false)) return true;
    $('update').hidden = false;
  }
  networkLost(offline);
  return false;
}

function takeReturn() {
  try {
    const saved = sessionStorage.getItem('qoo.resume');
    sessionStorage.removeItem('qoo.resume');
    if (performance.getEntriesByType('navigation')[0]?.type === 'reload') return JSON.parse(saved);
  } catch { /* Storage is optional. */ }
}
let firstAnswer = true;
let resume = takeReturn();
if (resume) $('title').textContent = 'Updating the page…';
function afterReload(data) {
  const saved = resume;
  resume = null;
  const now = Date.now();
  if (!Number.isFinite(saved.until) || saved.until <= now || saved.until > now + 30000) return;
  if (saved.page !== thisPage || !['main', 'own'].includes(saved.screen) ||
      mode !== 'in' || !saved.reader || saved.reader !== data.reader) return;
  const choice = { screen: saved.screen, login, reloaded: true };
  if (saved.as !== undefined) {
    if (saved.screen !== 'own' || !accountId(saved.as) || !accountsOf(data)?.some(row => row.id === saved.as)) return;
    choice.as = saved.as;
  }
  // Do not start another update on arrival. Even a different version
  // on every reply must end in a screen or the chooser.
  if (allowed(choice, data)) openScreen(choice, false, data);
}

async function renewChooser(page, current) {
  try {
    if (sessionStorage.getItem('qoo.loaded.' + page)) return false;
  } catch { return false; }
  const untouched = () => poll === current && !document.hidden && !document.fullscreenElement &&
    document.activeElement === document.body && !field.value && !hasDraft();
  return untouched() && await preload(page) && untouched() && reloadPage(false, { page });
}

async function refresh() {
  stopPolling();
  if (offline || $('lobby').hidden || document.hidden || asking) return;
  const current = poll = new AbortController();
  const deadline = setTimeout(() => current.abort(), 8000);
  try {
    const data = await access(current.signal);
    if (poll !== current) return;
    const first = firstAnswer;
    firstAnswer = false;
    if (first && !resume && changed(data.page) && await renewChooser(data.page, current)) return;
    if (poll !== current) return;
    present(data);
    if (resume) afterReload(data);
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

// In earlier HTML the interruption message was outside the fullscreen element.
const lostInside = $('screen').contains($('lost'));
function show(id) {
  $('lobby').hidden = id !== 'lobby';
  $('screen').hidden = id === 'lobby' || (id === 'lost' && !lostInside);
  $('surface').hidden = id !== 'screen';
  $('lost').hidden = id !== 'lost';
  if (id === 'lobby') {
    update = null;
    if ($('update')) $('update').hidden = true;
  }
  document.title = 'qoo · ' + ({ lobby: 'Choose a screen', screen: 'Screen', lost: 'Disconnected' })[id];
  if (id === 'lobby') refresh();
  else stopPolling();
}

$('accounts').onkeydown = event => {
  if (event.key !== 'Escape' || event.isComposing || !$('accounts').open) return;
  event.preventDefault();
  $('accounts').open = false;
  $('accounts').querySelector('summary').focus();
};

function controls(expanded) {
  $('quick').hidden = expanded || $('touch').hidden;
  $('quick-clipboard').hidden = expanded || $('clipboard').hidden;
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
    // A dialog returns focus to the control that opened it.
    if (following || panel || $('keys').matches(':focus-within') || $('bar').matches(':focus-within, :hover')) return;
    controls(false);
  }, 3000);
}
$('handle').onclick = event => {
  controls(true);
  if (event.detail === 0) $('leave').focus();
  collapseLater();
};
$('bar').onpointerleave = collapseLater;
$('bar').addEventListener('focusout', collapseLater);
$('controls').onkeydown = event => {
  if (event.key !== 'Escape' || event.isComposing || $('bar').hidden) return;
  event.preventDefault();
  if (!$('keys').hidden) {
    $('clipboard').focus();
  } else {
    controls(false);
    $('handle').focus();
  }
};

function fullscreenLabel() {
  const button = $('full');
  button.hidden = !document.fullscreenEnabled;
  button.title = button.ariaLabel = document.fullscreenElement ? 'Exit full screen in this browser' : 'Full screen in this browser';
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

let feedbackTimer, showingTip = false;
function feedback(message, tip = false) {
  clearTimeout(feedbackTimer);
  showingTip = tip;
  $('feedback').classList.toggle('tip', tip);
  $('feedback').textContent = message;
  $('feedback').hidden = !message;
  if (message) feedbackTimer = setTimeout(() => feedback(''), 5000);
}

// Only remember which instructions appeared. Blocked storage still gives
// each tip once during this page's lifetime. Errors always take precedence.
const seenTips = new Set();
function tip(message, once) {
  if (!$('feedback').hidden && !showingTip) return;
  if (once) {
    if (seenTips.has(once) || read(once)) return;
    seenTips.add(once);
    save(once, '1');
  }
  feedback(message, once || true);
}

// Menus in the remote picture can open without taking focus from Type.
function hideTypeTip() {
  if (showingTip === 'seenTypeTip') feedback('');
}
$('screen').addEventListener('pointerdown', hideTypeTip, true);
$('screen').addEventListener('keydown', hideTypeTip, true);

function windowTip(width) {
  // Match QOO_PANEL_NARROW in src/qoo.h.
  if (!width || document.activeElement === $('typing')) return;
  if (width < 640) {
    tip('Tap Apps or the grid to start. Undo fit shows the whole desktop. Share a window in Apps → Mine.', 'seenWindowsTip');
  } else {
    tip('Open Apps to get started. To find or share a window, choose Apps → Mine.', 'seenDesktopTip');
  }
}

// A text reply has no request number. Keep its slot until it arrives, even if
// the dialog was closed. Each opening gets its own clipboard operations.
let panel = null;
function clearTransfer() {
  if (panel?.picture) finishPicture('', true);
  if (panel) clearDownload();
  if (active && !document.hidden) active.choosing = null;
  if (!active?.choosing) {
    $('pick-picture').onclick = $('picture-file').onchange = $('picture-file').oncancel = null;
    $('picture-file').value = '';
  }
  panel?.write?.cancel();
  panel = null;
  if ($('transfer').open) {
    $('transfer').close();
    collapseLater();
  }
  $('outgoing').value = $('incoming').value = '';
  $('incoming').hidden = true;
  for (const status of $('transfer').querySelectorAll('[role=status]')) status.textContent = '';
}
function updateTransfer() {
  const downloading = !!panel?.download && !panel.download.formats;
  const sending = !!active?.clip || !!panel?.reading || !!panel?.picture || downloading;
  $('pick-picture').disabled = $('paste-device').disabled = sending;
  $('send').disabled = sending || !$('outgoing').value;
  $('get').disabled = !!active?.copy || !!panel?.writing || !!panel?.picture || downloading;
  $('get-picture').disabled = sending || $('get').disabled || !!panel?.download;
  $('copy-device').disabled = active?.getPicture ? $('get-picture').disabled : $('get').disabled;
}
$('outgoing').oninput = () => {
  updateTransfer();
  if (!active?.clip) $('sent').textContent = '';
};
function manual(reason) {
  $('by-hand').open = true;
  $('manual-reason').textContent = reason;
}
$('quick-clipboard').onclick = $('clipboard').onclick = openTransfer;
function openTransfer() {
  if (!active?.live || active.paused) return;
  stopFollowing();
  active.choosing = null;
  panel = {};
  const secure = location.protocol === 'https:' && window.isSecureContext;
  const device = secure && navigator.clipboard;
  pictureControls();
  pictureFormats();
  $('paste-device').hidden = !(device?.readText || (active.picture && device?.read));
  $('copy-device').hidden = !(device?.writeText || (device?.write && window.ClipboardItem));
  $('direct').hidden = $('paste-device').hidden && $('copy-device').hidden;
  $('by-hand').open = false;
  if ($('direct').hidden) manual(secure ? 'This browser needs a manual transfer.' : 'Direct transfer needs HTTPS.');
  else if ($('paste-device').hidden) manual('This browser needs you to paste by hand.');
  else if ($('copy-device').hidden) manual('This browser needs you to copy by hand.');
  updateTransfer();
  $('transfer').showModal();
}
$('done').onclick = clearTransfer;
$('transfer').oncancel = clearTransfer;

function current(target) {
  return target && target === panel && active?.live && !active.paused && !document.hidden;
}
function exceedsLimit(text) {
  const limit = 256 * 1024;
  return text.length > limit * 2 || (text.length > limit && [...text].length > limit);
}
function transfer(command, direct, text) {
  if (!current(panel) || active[command] || panel.picture) return;
  const send = command === 'clip';
  if (send) $('picture-status').textContent = '';
  const status = $((send ? 'sent' : 'received') + (direct ? '-direct' : ''));
  if (send && !text) {
    status.textContent = 'The device clipboard is empty.';
    return;
  }
  if (send && exceedsLimit(text)) {
    status.textContent = 'Send up to 262,144 characters at once.';
    return;
  }
  active[command] = { target: panel, direct, status };
  updateTransfer();
  status.textContent = send ? 'Sending…' : 'Getting text…';
  if (!send) {
    $('incoming').hidden = true;
    $('incoming').value = '';
  }
  active.socket.send(send ? 'clip ' + text : 'copy');
}
$('send').onclick = () => transfer('clip', false, $('outgoing').value);
$('get').onclick = () => transfer('copy', false);
$('paste-device').onclick = async event => {
  const target = panel;
  if (!event.isTrusted || !current(target) || target.reading || target.picture || active.clip) return;
  target.reading = true;
  updateTransfer();
  $('picture-status').textContent = '';
  $('sent-direct').textContent = active.picture ? 'Reading clipboard…' : 'Reading text…';
  try {
    const device = navigator.clipboard;
    let text;
    if (active.picture && device.read) {
      const items = await device.read();
      if (!current(target)) return;
      const image = items.find(item => item.types.some(type => type.startsWith('image/')));
      if (image) {
        const type = image.types.find(type => type.startsWith('image/'));
        const blob = await image.getType(type);
        if (current(target)) preparePicture(blob);
        return;
      }
      const plain = items.find(item => item.types.includes('text/plain'));
      text = plain ? await (await plain.getType('text/plain')).text() : '';
    } else text = await device.readText();
    if (current(target)) transfer('clip', true, text);
  } catch {
    if (current(target)) {
      $('sent-direct').textContent = '';
      manual('The browser couldn’t read your clipboard. Paste below.');
      $('outgoing').focus();
    }
  } finally {
    target.reading = false;
    if (current(target)) updateTransfer();
  }
};

// On a phone the native picker can hide the page. Only a new selection
// may come back after that screen has been checked again, never an upload.
function pictureControls() {
  const session = active, target = panel;
  $('picture').hidden = !session.picture;
  if (!session.picture) return;
  const old = $('picture-file'), input = old.cloneNode(false);
  old.replaceWith(input);
  const chosen = () => {
    const file = input.files[0];
    if (!file || active !== session || !session.picture || session.paused || document.hidden) return;
    if (!current(target)) {
      if (session.choosing !== chosen) return;
      openTransfer();
    }
    session.choosing = null;
    input.value = '';
    if (!panel.reading && !panel.picture && !session.clip) preparePicture(file);
  };
  input.onchange = chosen;
  input.oncancel = event => {
    event.stopPropagation(); // Keep the Clipboard dialog open.
    if (session.choosing === chosen) session.choosing = null;
  };
  $('pick-picture').onclick = () => {
    if (!current(target)) return;
    session.choosing = chosen;
    input.click();
  };
}

function finishPicture(message, cancel = false) {
  const picture = panel?.picture;
  if (!picture) return;
  panel.picture = null;
  clearTimeout(picture.timer);
  if (cancel && picture.id && picture.socket.readyState === WebSocket.OPEN) {
    picture.socket.send('picture ' + picture.id + ' cancel');
  }
  $('picture-preview')?.remove();
  $('picture-review').hidden = $('picture-progress').hidden = true;
  $('picture-send').disabled = true;
  $('picture-size').textContent = '';
  $('picture-status').textContent = message;
  updateTransfer();
  if (current(panel)) $('pick-picture').focus();
}
$('picture-cancel').onclick = () => finishPicture('', true);

const pictureLimit = 8 * 1024 * 1024;
const pieceLimit = 48 * 1024;
function pictureSize(width, height, bytes) {
  const size = bytes < 1024 * 1024 ? Math.ceil(bytes / 1024) + ' KB' : (bytes / 1024 / 1024).toFixed(1) + ' MB';
  return width + ' × ' + height + ' · ' + size;
}

// Draw only decoded pixels. The selected file, its name and its metadata
// stay on this device. Redraw from the original at each smaller size.
async function preparePicture(file) {
  const picture = panel.picture = { socket: active.socket };
  $('sent').textContent = $('sent-direct').textContent = '';
  $('picture-review').hidden = false;
  $('picture-status').textContent = 'Preparing picture…';
  updateTransfer();
  $('picture-cancel').focus();
  let image;
  try {
    if (file.type === 'image/svg+xml' || /\.svgz?$/i.test(file.name)) throw new Error();
    image = await createImageBitmap(file, { imageOrientation: 'from-image' });
    const canvas = document.createElement('canvas');
    let scale = Math.min(1, 4096 / Math.max(image.width, image.height));
    while (panel?.picture === picture) {
      canvas.width = Math.max(1, Math.round(image.width * scale));
      canvas.height = Math.max(1, Math.round(image.height * scale));
      canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
      const png = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
      if (panel?.picture !== picture) return;
      if (png.size > pictureLimit) {
        scale *= Math.min(.85, .95 * Math.sqrt(pictureLimit / png.size));
        continue;
      }
      picture.bytes = new Uint8Array(await png.arrayBuffer());
      if (panel?.picture !== picture) return;
      $('picture-size').textContent = pictureSize(canvas.width, canvas.height, png.size);
      $('picture-status').textContent = '';
      canvas.id = 'picture-preview';
      canvas.setAttribute('role', 'img');
      canvas.setAttribute('aria-label', 'Picture to send');
      $('picture-review').prepend(canvas);
      $('picture-send').disabled = false;
      return;
    }
  } catch {
    if (panel?.picture === picture) finishPicture('Couldn’t open that picture. Try a PNG or JPEG.');
  } finally {
    image?.close();
  }
}

// One command at a time. A late reply cannot advance a different upload.
function pictureCommand(picture, command) {
  if (picture.socket.readyState !== WebSocket.OPEN) return finishPicture('The screen disconnected.');
  picture.socket.send('picture ' + picture.id + ' ' + command);
  picture.timer = setTimeout(() => {
    if (panel?.picture === picture) finishPicture('Sending timed out. Try again.', true);
  }, 30000);
}
$('picture-send').onclick = () => {
  const picture = panel?.picture;
  if (!current(panel) || !picture?.bytes || picture.id) return;
  active.pictureNumber = (active.pictureNumber || 0) + 1;
  if (active.pictureNumber > 999999999) return finishPicture('Reopen your screen to send more pictures.');
  picture.id = String(active.pictureNumber);
  picture.sent = 0;
  $('picture-send').disabled = true;
  $('picture-progress').max = picture.bytes.length;
  $('picture-progress').value = 0;
  $('picture-progress').hidden = false;
  $('picture-status').textContent = 'Sending…';
  pictureCommand(picture, 'start ' + picture.bytes.length);
};
function pictureReply(reply) {
  const picture = panel?.picture;
  if (!current(panel) || !picture?.id || reply.id !== picture.id) return;
  clearTimeout(picture.timer);
  if (reply.ok !== true) {
    return finishPicture(typeof reply.error === 'string' ? reply.error : 'Couldn’t send the picture.');
  }
  if (reply.received !== picture.sent) return finishPicture('The picture transfer was interrupted.', true);
  if (picture.finishing) {
    finishPicture('Sent. Paste it in the app.');
    return pictureFormats();
  }
  $('picture-progress').value = picture.sent;
  if (picture.sent === picture.bytes.length) {
    picture.finishing = true;
    return pictureCommand(picture, 'send');
  }
  const chunk = picture.bytes.subarray(picture.sent, picture.sent + pieceLimit);
  picture.sent += chunk.length;
  pictureCommand(picture, 'more ' + btoa(String.fromCharCode(...chunk)));
}

// Ask what the screen offers before the tap. A PNG-only clipboard needs a
// different ClipboardItem at the time of the tap. Never fetch data to decide.
function pictureFormats() {
  $('from-screen').hidden = true;
  panel.pngOnly = false;
  $('device-help').textContent = 'First copy text in the remote app.';
  if (active.getPicture) requestPicture('formats');
}

function clearDownload(message = '', cancel = true) {
  if (!panel) return;
  const request = panel.download;
  if (request) {
    panel.download = null;
    clearTimeout(request.timer);
    request.write?.cancel();
    if (request.formats) $('device-help').textContent = 'First copy text in the remote app.';
    if (cancel && !request.formats && !request.complete && request.socket.readyState === WebSocket.OPEN) {
      request.socket.send('get-picture ' + request.id + ' cancel');
    }
  }
  if (panel.url) {
    $('get-picture-preview').removeAttribute('src');
    $('save-picture').removeAttribute('href');
    URL.revokeObjectURL(panel.url);
    panel.url = panel.backTo = null;
  }
  $('get-picture-review').hidden = $('get-picture-actions').hidden = true;
  $('get-picture-progress').hidden = $('get-picture-cancel').hidden = true;
  $('get-picture-size').textContent = '';
  $('get-picture-status').textContent = message;
  updateTransfer();
}
$('get-picture-back').onclick = () => {
  const button = panel.backTo;
  clearDownload();
  button.focus();
};
$('get-picture-cancel').onclick = () => clearDownload();
$('get-picture').onclick = event => {
  if (event.isTrusted && !$('get-picture').disabled) requestPicture('start');
};

function requestPicture(command, direct = false) {
  if (!current(panel) || !active.getPicture) return;
  clearDownload();
  active.getPictureNumber = (active.getPictureNumber || 0) + 1;
  if (active.getPictureNumber > 999999999) return clearDownload('Reopen your screen to get more pictures.');
  const request = panel.download = {
    socket: active.socket, id: String(active.getPictureNumber), formats: command === 'formats', direct
  };
  if (request.formats) {
    $('device-help').textContent = 'Checking the screen clipboard…';
  } else {
    if (direct) request.write = startWrite('image/png');
    $('received-direct').textContent = '';
    $('get-picture-status').textContent = 'Getting picture…';
    $('get-picture-progress').removeAttribute('value');
    $('get-picture-progress').hidden = $('get-picture-cancel').hidden = false;
  }
  updateTransfer();
  getPictureCommand(request, command);
}

function getPictureCommand(request, command) {
  if (request.socket.readyState !== WebSocket.OPEN) return clearDownload('The screen disconnected.');
  request.socket.send('get-picture ' + request.id + ' ' + command);
  request.timer = setTimeout(() => {
    if (panel?.download === request) clearDownload('The screen took too long. Try again.');
  }, request.formats ? 4500 : 30000);
}

function getPictureReply(reply) {
  const request = panel?.download;
  if (!current(panel) || !request || request.complete || reply.id !== request.id) return;
  clearTimeout(request.timer);
  if (reply.ok !== true) {
    const error = reply.error === 'there is no PNG on that clipboard' ?
      'There is no picture on the clipboard.' : reply.error;
    return clearDownload(typeof error === 'string' ? error : 'Couldn’t get the picture.', false);
  }
  if (request.formats) {
    clearDownload();
    $('from-screen').hidden = reply.png !== true;
    panel.pngOnly = reply.png === true && reply.text === false;
    if (panel.pngOnly) $('device-help').textContent = 'Copy the picture or save it below.';
    else if (reply.png === true && reply.text === true) {
      $('device-help').textContent = 'Copy the text or save the picture below.';
    }
    return;
  }

  const { size, data, more } = reply;
  const error = 'The picture transfer was interrupted.';
  if (!Number.isInteger(size) || size < 1 || size > pictureLimit ||
      typeof data !== 'string' || !data || data.length > pieceLimit / 3 * 4) return clearDownload(error);
  let piece;
  try { piece = atob(data); } catch { return clearDownload(error); }
  if (!request.bytes) {
    request.bytes = new Uint8Array(size);
    request.received = 0;
    $('get-picture-progress').max = size;
  }
  const end = request.received + piece.length;
  if (size !== request.bytes.length || btoa(piece) !== data || end > size || more !== (end < size)) {
    return clearDownload(error);
  }
  for (let i = 0; i < piece.length; i++) request.bytes[request.received++] = piece.charCodeAt(i);
  $('get-picture-progress').value = end;
  if (more) return getPictureCommand(request, 'next');
  request.complete = true;
  showPicture(request);
}

async function showPicture(request) {
  const image = $('get-picture-preview'), save = $('save-picture');
  const error = 'Couldn’t open that picture. Try copying a PNG.';
  if (String.fromCharCode(...request.bytes.subarray(0, 8)) !== '\x89PNG\r\n\x1a\n') return clearDownload(error);
  const blob = new Blob([request.bytes], { type: 'image/png' });
  panel.url = URL.createObjectURL(blob);
  image.src = panel.url;
  try {
    await image.decode();
  } catch {
    if (panel?.download === request) clearDownload(error);
    return;
  }
  if (!current(panel) || panel.download !== request) return;
  const now = new Date();
  const date = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString();
  save.download = 'qoo-' + date.slice(0, 16).replace('T', '-').replace(':', '') + '.png';
  save.href = panel.url;
  $('get-picture-size').textContent = pictureSize(image.naturalWidth, image.naturalHeight, blob.size);
  panel.backTo = $(request.direct ? 'copy-device' : 'get-picture');
  $('get-picture-review').hidden = $('get-picture-actions').hidden = false;
  $('get-picture-progress').hidden = $('get-picture-cancel').hidden = true;
  const status = $('get-picture-status');
  status.textContent = '';
  save.focus();
  if (request.direct) {
    status.textContent = 'Copying picture…';
    request.write?.supply(blob);
    const copied = await request.write?.result;
    if (!current(panel) || panel.download !== request) return;
    status.textContent = copied ? 'Copied to this device.' : 'The browser couldn’t copy the picture. Save it below.';
  }
  panel.download = null;
  updateTransfer();
}

// WebKit needs the write itself inside the click. Supply the requested type
// when the gateway answers, rejecting the item on cancellation or refusal.
function startWrite(type) {
  if (!navigator.clipboard?.write || !window.ClipboardItem) return null;
  let supply, cancel;
  const data = new Promise((resolve, reject) => {
    supply = resolve;
    cancel = () => reject(new Error('Cancelled'));
  });
  data.catch(() => {}); // The browser may refuse before it consumes the item.
  try {
    const item = new ClipboardItem({ [type]: data });
    const result = navigator.clipboard.write([item]).then(() => true, () => false);
    return { supply, cancel, result };
  } catch {
    cancel();
    return null;
  }
}
$('copy-device').onclick = event => {
  if (!event.isTrusted || !current(panel) || $('copy-device').disabled) return;
  if (panel.pngOnly) return requestPicture('start', true);
  panel.write = startWrite('text/plain');
  transfer('copy', true);
};

async function copyToDevice(target, text) {
  target.writing = true;
  updateTransfer();
  try {
    if (target.write) {
      target.write.supply(new Blob([text], { type: 'text/plain' }));
      return await target.write.result;
    }
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  } finally {
    target.writing = false;
    target.write = null;
    if (current(target)) updateTransfer();
  }
}

async function textReply(session, reply) {
  if (reply.to === 'typing') return session.strip?.reply(reply);
  const error = typeof reply.error === 'string' ? reply.error : 'The screen could not process the text.';
  if (reply.to === 'type') {
    if (reply.ok !== true) feedback(error);
    return;
  }
  if (!['copy', 'clip'].includes(reply.to) || !session[reply.to]) return;
  const { target, direct, status } = session[reply.to];
  session[reply.to] = null;
  updateTransfer();
  if (reply.to === 'clip' && reply.ok === true && current(panel)) pictureFormats();
  if (!current(target)) return;
  if (reply.ok !== true) status.textContent = error;
  else if (reply.to === 'clip') status.textContent = 'Sent. Paste in the remote app.';
  else if (typeof reply.text !== 'string' || !reply.text) status.textContent = 'The screen clipboard is empty.';
  else if (exceedsLimit(reply.text)) status.textContent = 'Copy up to 262,144 characters at once.';
  else {
    if (direct) {
      const copied = await copyToDevice(target, reply.text);
      if (!current(target)) return;
      if (copied) {
        status.textContent = 'Copied to this device.';
        return;
      }
      status.textContent = '';
      manual('The browser couldn’t copy the text. Copy the selection below.');
    }
    $('received').textContent = 'Copy the selected text to this device.';
    $('incoming').hidden = false;
    $('incoming').value = reply.text;
    $('incoming').focus();
    $('incoming').select();
  }
  if (reply.to === 'copy' && target.write) {
    target.write.cancel();
    target.write = null;
  }
}

const keysyms = {
  Escape: 0xff1b, Tab: 0xff09, ArrowLeft: 0xff51, ArrowUp: 0xff52,
  ArrowRight: 0xff53, ArrowDown: 0xff54, Enter: 0xff0d, Backspace: 0xff08
};
// Keep the bar still until click. Blurring Type on mouse-down would
// remove its neighbouring keys and move the button out from under the tap.
$('bar').onmousedown = event => {
  if (navigator.maxTouchPoints && !$('keys').hidden && event.target.closest('button')) {
    event.preventDefault();
  }
};
$('keys').onpointerdown = $('keys').onmousedown = event => event.preventDefault();
$('type-done').onclick = () => {
  $('typing').blur();
  active?.rfb?.focus({ preventScroll: true });
};

// Type sends committed text on every screen. The canvas and shortcuts
// keep noVNC's keyboard path.
function typingControls(session) {
  const input = $('typing');
  const { rfb } = session;
  const keys = $('keys');
  const live = () => active === session && session.live && !session.paused;
  const ready = () => live() && document.activeElement === input;
  const canPress = () => live() && (document.activeElement === input || keys.contains(document.activeElement));
  let ctrl = false;
  function arm(on) {
    ctrl = on;
    $('ctrl').setAttribute('aria-pressed', String(on));
  }
  // Ctrl stays local until the next key, then travels as a complete chord.
  function key(symbol, code) {
    if (!canPress()) return;
    session.strip?.typed();
    if (!ctrl) return rfb.sendKey(symbol, code);
    arm(false);
    rfb.sendKey(0xffe3, 'ControlLeft', true);
    try { rfb.sendKey(symbol, code); }
    finally { rfb.sendKey(0xffe3, 'ControlLeft', false); }
  }
  keys.onclick = event => {
    if (!canPress()) return;
    if (event.target === $('ctrl')) return arm(!ctrl);
    const code = event.target.dataset.key;
    if (code) key(keysyms[code], code);
  };
  function text(value) {
    if (!ready() || !value) return;
    if (ctrl) {
      // Never split a multi-character IME commit or joined emoji into keys.
      if ([...value].length === 1) {
        const n = /^[A-Z]$/.test(value) ? value.toLowerCase().codePointAt(0) : value.codePointAt(0);
        return key(n <= 255 ? n : 0x01000000 + n);
      }
      arm(false);
    }
    if ([...value].length > 2000) return feedback('Type up to 2,000 characters at once.');
    session.socket.send('type ' + value);
    session.strip?.typed();
  }
  // A space gives the native keyboard something to delete on Backspace.
  const reset = () => {
    input.value = ready() ? ' ' : '';
    input.setSelectionRange(input.value.length, input.value.length);
  };
  input.onfocus = () => {
    stopFollowing();
    rememberPicture(session);
    reset();
    keys.hidden = false;
    fitControls();
    tip('Select a text field in the remote app, then choose Type. Your words go straight into the app.', 'seenTypeTip');
  };
  let committed;
  // Shift+Tab from Type reaches the extra keys. Keep Ctrl armed
  // while moving between the keys and the field, just as on a tap.
  function leaveTyping(event) {
    if (event.relatedTarget === input || keys.contains(event.relatedTarget)) return;
    hideTypeTip();
    arm(false);
    keys.hidden = true;
    fitControls();
    collapseLater();
  }
  keys.addEventListener('focusout', leaveTyping);
  session.stopTyping = () => keys.removeEventListener('focusout', leaveTyping);
  input.onblur = event => {
    committed = null;
    input.value = '';
    leaveTyping(event);
  };
  input.ondrop = event => event.preventDefault();
  function rejectPaste(event) {
    event.preventDefault();
    if (ready()) tip('Use Clipboard to send text, then paste in the remote app.');
  }
  input.onpaste = rejectPaste;
  input.onbeforeinput = event => {
    if (event.inputType === 'insertFromPaste') rejectPaste(event);
  };
  // (What they write stays in the field until it is a word.)
  input.addEventListener('compositionstart', () => $('touch').classList.add('writing'));
  input.addEventListener('compositionend', event => {
    $('touch').classList.remove('writing');
    if (!ready()) return;
    hideTypeTip();
    text(event.data);
    // Some keyboards follow compositionend with an insert for the same text.
    committed = event.data;
    setTimeout(() => { committed = null; }, 0);
    reset();
  });
  input.oninput = event => {
    hideTypeTip();
    if (event.isComposing || !ready()) return;
    if (event.inputType === 'insertFromPaste') rejectPaste(event);
    else if (event.inputType === 'insertText' && event.data !== committed) text(event.data);
    else if (event.inputType === 'insertLineBreak') {
      if (!ctrl) text('\n');
      else key(keysyms.Enter, 'Enter');
    } else if (event.inputType === 'deleteContentBackward') {
      if (!ctrl) text('\b');
      else key(keysyms.Backspace, 'Backspace');
    }
    committed = null;
    reset();
  };
  $('touch').hidden = false;
}

// A touch laptop or a phone with a monitor and mouse can spare the
// space under the floating controls until the keyboard comes up.
const finePointer = matchMedia('(any-pointer: fine)');
function fitControls() {
  const screen = $('screen');
  const dock = innerWidth < 900 || !finePointer.matches || !$('keys').hidden || screen.classList.contains('keyboard');
  screen.classList.toggle('touch', navigator.maxTouchPoints > 0 && dock);
}
finePointer.addEventListener('change', fitControls);

// Some browsers resize the layout for the keyboard. Others only shrink and
// pan the visual viewport. In both cases watchSize measures the final mount.
function fitScreen() {
  const viewport = window.visualViewport;
  if (!active || (viewport && viewport.scale !== 1)) return;
  const screen = $('screen');
  const layout = document.documentElement.clientHeight;
  const overlay = viewport && viewport.height > 0 && Math.round(viewport.height) < layout;
  const keyboard = overlay || layout < (active.beforeKeyboard || 0);
  if (keyboard) active.openingKeyboard = false;
  const restored = !keyboard && screen.classList.contains('keyboard');
  screen.classList.toggle('keyboard', keyboard);
  fitControls();
  screen.style.setProperty('--view-height', overlay ? viewport.height + 'px' : '');
  screen.style.setProperty('--view-top', overlay ? viewport.offsetTop + 'px' : '');
  fitStrip(active);
  if (keyboard && document.activeElement === $('outgoing')) $('outgoing').scrollIntoView({ block: 'center' });
  if (restored) window.scrollTo(0, 0);
}

// On its side a phone has a strip left above its keyboard that is lower than
// any screen of qoo's. Shrinking the picture into it leaves half the width.
// Keep the picture as it was and slide the part they type in into view.
const LEAST_HEIGHT = 240; // as Door.size has it
function rememberPicture(session) {
  if (!session?.mount || $('screen').classList.contains('keyboard')) return;
  session.before = { width: session.mount.clientWidth, height: session.mount.clientHeight };
}

function fitStrip(session) {
  const { classList } = $('screen'), width = $('display').clientWidth;
  if (!session.mount || !width) return;
  const up = classList.contains('keyboard') && classList.contains('touch');
  if (session.strip && (!up || session.strip.width !== width)) {
    session.closingKeyboard = !up;
    session.strip.end();
  }
  if (up && !session.strip && $('display').clientHeight < LEAST_HEIGHT) {
    const before = session.before?.width === width ? session.before.height : 0;
    session.strip = pictureStrip(session, width, Math.max(before, LEAST_HEIGHT));
  }
  session.strip?.fit();
}

function pictureStrip(session, width, height) {
  const screen = $('screen'), { mount, rfb } = session;
  let room = 0, top = 0, due; // what there is room for, and where that begins
  let place = null, settled = null, follow = true; // of the line, in the picture
  let app, known = read('seenStripTip'), hint = known ? '' : 'Move with two fingers';
  function move(to) {
    const all = mount.clientHeight;
    top = Math.max(0, Math.min(all - room, to));
    mount.style.transform = 'translateY(' + -Math.round(top) + 'px)';
    screen.style.setProperty('--strip-top', top / all * 100 + '%');
    screen.style.setProperty('--strip-part', all > room ? room / all * 100 + '%' : '0');
  }
  // Move as little as shows the line, with some of what is above and below.
  function show() {
    if (place === null) return move(top);
    settled = place * mount.clientHeight;
    const above = settled - Math.min(28, room * .2), below = settled + Math.min(44, room * .3) - room;
    move(Math.max(below, Math.min(above, top)));
  }
  function label() {
    const brief = width < 620; // the keys leave room for a word there
    $('into').textContent = !brief && hint || (app ? (brief ? '' : 'Typing in ') + app :
      app === null ? brief ? 'Tap to type' : 'Tap where you want to type' : '');
  }
  function ask() {
    clearTimeout(due);
    due = 0;
    // (The keyboard can also be up for the clipboard's own text.)
    if (!$('keys').hidden && !session.paused && session.socket.readyState === WebSocket.OPEN) session.socket.send('typing');
  }
  // When the app has drawn it. More letters don't put that off.
  const soon = () => { due ||= setTimeout(ask, 300); };
  // Another window can open, or be brought to the front, by itself.
  const poll = setInterval(ask, 2500);
  const hinted = setTimeout(() => { hint = ''; label(); }, 5000);
  function change(on) {
    screen.classList.toggle('strip', on);
    $('type-done').hidden = $('into').hidden = !on;
    rfb.focusOnClick = !on; // a tap in the picture says where, and Done ends it
  }
  change(true);
  label();
  ask();
  return {
    width,
    fit() {
      const now = $('display').clientHeight;
      if (now === room) return;
      room = now;
      mount.style.height = Math.max(height, room) + 'px';
      show();
    },
    typed() {
      follow = true;
      soon();
    },
    // What they tapped stays where it is for a second tap.
    tapped() {
      follow = false;
      soon();
    },
    // Returns what there was no more room for. Where they put the line is
    // where it stays, until it is another one.
    pan(by) {
      const from = top;
      move(top + by);
      if (place !== null) settled = place * mount.clientHeight;
      if (!known && top !== from) save('seenStripTip', known = '1');
      return by - (top - from);
    },
    reply({ ok, in: name, at }) {
      const other = app !== undefined && app !== name;
      app = ok === true && typeof name === 'string' ? name : null;
      place = ok === true && at >= 0 && at <= 1 ? at : null;
      label();
      if (place === null || !(follow || other)) return;
      if (settled === null || other || Math.abs(place * mount.clientHeight - settled) > 8) show();
    },
    end() {
      clearTimeout(due);
      clearTimeout(hinted);
      clearInterval(poll);
      session.strip = null;
      change(false);
      mount.style.height = mount.style.transform = '';
    }
  };
}

$('screen').addEventListener('focusin', event => {
  if (active && navigator.maxTouchPoints && event.target.tagName === 'TEXTAREA' && !$('screen').classList.contains('keyboard')) {
    if (event.target !== $('typing')) rememberPicture(active); // (Type has, before its keys were there)
    active.beforeKeyboard = document.documentElement.clientHeight;
    active.openingKeyboard = event.target === $('typing');
  }
});
$('screen').addEventListener('focusout', event => {
  if (active && event.target.tagName === 'TEXTAREA') active.beforeKeyboard = 0;
});
window.visualViewport?.addEventListener('resize', fitScreen);
window.visualViewport?.addEventListener('scroll', fitScreen);
window.addEventListener('resize', fitScreen);

// The gateway chooses the actual picture density. Both the opening request
// and subsequent changes use CSS dimensions, independent of the framebuffer.
function density() {
  const ratio = String(window.devicePixelRatio);
  return /^\d{1,2}(\.\d{1,20})?$/.test(ratio) && Number(ratio) > 0 ? ratio : '1';
}

// A phone with three pixels per point gets a picture with two. Text drawn
// for that is clear, and there is less than half as much to send while it moves.
// Its owner can ask for all three. A laptop has as many pixels however far
// its page is zoomed in, so nothing is held back there.
const highRes = $('high-res');
highRes.checked = read('highRes') === 'yes';
highRes.onchange = () => save('highRes', highRes.checked ? 'yes' : 'no');
function finer() {
  return navigator.maxTouchPoints > 0 && Number(density()) > 2.5; // (which the door rounds to three)
}

// Size qoo's controls for the primary pointer. A second pointer can
// still let the browser toolbar float, as decided separately above.
const coarsePointer = matchMedia('(pointer: coarse)');
function screenSize(mount) {
  const width = mount.clientWidth, height = mount.clientHeight;
  const scale = finer() && !highRes.checked ? '2' : density();
  return { width, height, scale, touch: coarsePointer.matches, wire: width + 'x' + height + '@' + scale };
}

function watchSize(session, mount, openingSize) {
  let last = openingSize, touchSizes = false, query, scale, timer;
  function sendSize() {
    session.closingKeyboard = false;
    if (active !== session || session.paused || session.socket.readyState !== WebSocket.OPEN) return;
    const { width, height, wire, touch } = screenSize(mount);
    if (session.showTips) windowTip(width);
    if (!width || !height || (wire === last?.wire && (!touchSizes || touch === last.touch))) return;
    const coarse = touchSizes && touch;
    session.socket.send('size ' + wire + (coarse ? '+touch' : ''));
    last = { wire, touch: coarse };
  }
  function schedule() {
    if (active !== session) return;
    clearTimeout(timer);
    // The keys appear on focus, just before the keyboard starts resizing
    // the viewport. Allow time for that first resize on a slow device.
    const opening = session.openingKeyboard && document.activeElement === $('typing');
    timer = setTimeout(sendSize, opening || session.closingKeyboard ? 750 : 300);
  }
  function checkDensity() {
    if (active !== session || session.paused || scale === density()) return;
    if (query) query.onchange = null;
    scale = density();
    query = matchMedia('(resolution: ' + scale + 'dppx)');
    query.onchange = checkDensity;
    schedule();
  }
  // Older doors ignore the extra opening parameter but reject the suffix.
  // Recheck in case the pointer changed before the first here reply.
  session.useTouchSizes = () => {
    touchSizes = true;
    schedule();
  };
  coarsePointer.addEventListener('change', schedule);
  const observer = new ResizeObserver(schedule);
  observer.observe(mount);
  checkDensity();
  // Chromium can change the ratio without delivering a media query event.
  // Check only the ratio here, with no layout read or network traffic at rest.
  let fallback = setInterval(checkDensity, 2000);
  session.pauseSize = () => clearInterval(fallback);
  // A hidden viewer drops out of the size queue. Only rejoin after both
  // wake checks succeed, even when the viewport is exactly as it was.
  session.away = () => {
    if (session.sleep === 'away' || session.socket.readyState !== WebSocket.OPEN) return;
    session.socket.send('away');
    session.sleep = 'away';
    last = null;
  };
  session.remeasure = () => {
    checkDensity();
    fallback = setInterval(checkDensity, 2000);
    sendSize();
  };
  session.stopWatching = () => {
    clearInterval(fallback);
    clearTimeout(timer);
    query.onchange = null;
    coarsePointer.removeEventListener('change', schedule);
    observer.disconnect();
  };
}

// During a drag noVNC's window listener forwards the up to the canvas
// and removes its capture layer. Otherwise go straight to the canvas.
function releaseMouse(canvas, init) {
  if (window.dispatchEvent(new MouseEvent('mouseup', init)))
    canvas?.dispatchEvent(new MouseEvent('mouseup', init));
}

// Some browsers have the API but cannot decode our JPEGs. Try a 16 x 16
// solid colour once, without holding up the first screen.
let bitmapJPEG = false;
async function decodeJPEG(bytes) {
  return createImageBitmap(new Blob([bytes], { type: 'image/jpeg' }));
}
async function tryJPEG() {
  if (typeof createImageBitmap !== 'function' || typeof ImageBitmap === 'undefined' ||
      !ImageBitmap.prototype.close) return;
  try {
    const sample = atob(
      '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwg' +
      'JC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIy' +
      'MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAQABADASIAAhEBAxEB/8QA' +
      'FQABAQAAAAAAAAAAAAAAAAAAAAX/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFQEBAQAAAAAAAAAAAAAA' +
      'AAAABAb/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIRAxEAPwCKAMnn/9k=');
    const image = await decodeJPEG(Uint8Array.from(sample, c => c.charCodeAt(0)));
    const fits = image.width === 16 && image.height === 16;
    image.close();
    bitmapJPEG = fits;
  } catch { /* Leave JPEGs to noVNC. */ }
}
tryJPEG();

// noVNC 1.6 makes an Image with a data URL for each JPEG. With hundreds
// of tiles a second the browser can keep whole screens' worth of them.
// Its video queue already draws in wire order, closes each frame and
// keeps flush() waiting for the flip, even when the decodes finish out of order.
function bitmapTiles(session) {
  const display = session.rfb._display;
  if (typeof createImageBitmap !== 'function' || !display?.videoFrame || !display.imageRect ||
      !Array.isArray(display._renderQ) || !display._scanRenderQ) return;

  function failed(reason) {
    bitmapJPEG = false; // Reconnect must work even if only the sample decoded.
    lost(session, reason);
  }
  const original = display.imageRect;
  display.imageRect = function(x, y, width, height, type, bytes) {
    if (!bitmapJPEG || type !== 'image/jpeg') return original.apply(this, arguments);
    if (!width || !height) return;
    const tile = { ready: false };
    // The receive buffer can be reused as soon as imageRect returns.
    tile.promise = decodeJPEG(bytes).then(image => {
      if (session !== active) return image.close();
      if (image.width !== width || image.height !== height) {
        image.close();
        return failed('The picture did not match the screen.');
      }
      tile.frame = image;
      tile.ready = true;
    }, () => failed('Couldn’t read the screen picture.'));
    display.videoFrame(x, y, width, height, tile);
  };

  // On a failed decode or a closed line there may already be decoded
  // frames behind the one we were waiting for. Release them and any flush.
  session.stopTiles = () => {
    for (const item of display._renderQ.splice(0)) {
      if (item.type === 'frame') item.frame.promise.then(() => item.frame.frame?.close());
    }
    display._scanRenderQ();
  };
}

// noVNC takes a finger for a drag once it has gone 50 CSS pixels. Until then it
// could be the first of two, and if it is let go, it was a tap: a short stroke, or
// something to be moved by a little, never arrived. Here 12 pixels will do when it
// is let go, or after 250 ms, in which a second finger comes down if there is one.
// With 24, which is no trembling, it begins after 150 ms. What counts is how far it
// has been: a quick stroke there and back is no tap either.
const NUDGE = 12, STROKE = 24, SOON = 150, ALONE = 250, DRAG = 8;
function shortDrags(rfb) {
  const fingers = rfb._gestures, { _touchStart: start, _touchMove: move, _touchEnd: end } = fingers ?? {};
  if (!start || !move || !end || !fingers._pushEvent || !fingers._hasDetectedGesture) return; // (another noVNC)
  let timer, far;
  const only = () => fingers._tracked.length === 1 && fingers._state & DRAG && !fingers._hasDetectedGesture() && fingers._tracked[0];
  const begin = lifted => {
    clearTimeout(timer);
    const touch = only();
    if (!touch || !far) return;
    const age = Date.now() - touch.started;
    if (!lifted && age < (far.way < STROKE ? ALONE : SOON)) {
      timer = setTimeout(begin, (age < SOON ? SOON : ALONE) - age);
      return;
    }
    const went = () => { rfb._mouseLastMoveTime = 0; fingers._pushEvent('gesturemove'); }; // (not only every 17 ms)
    fingers._stopLongpressTimeout();
    fingers._state = DRAG;
    fingers._pushEvent('gesturestart'); // (where it came down)
    const { lastX, lastY } = touch;
    if (Math.hypot(lastX - touch.firstX, lastY - touch.firstY) < NUDGE) {
      Object.assign(touch, { lastX: far.x, lastY: far.y });
      went();
      Object.assign(touch, { lastX, lastY });
    }
    went();
  };
  fingers._touchStart = function(id, x, y) {
    clearTimeout(timer);
    far = null;
    start.call(this, id, x, y);
  };
  fingers._touchMove = function(id, x, y) {
    move.call(this, id, x, y);
    const touch = only(), way = touch ? Math.hypot(x - touch.firstX, y - touch.firstY) : 0;
    if (way >= NUDGE && way >= (far?.way ?? 0)) far = { x, y, way };
    begin();
  };
  fingers._touchEnd = function(id, x, y) {
    begin(true);
    end.call(this, id, x, y);
  };
}

// Track only currently held input. Release through the same canvas before
// switching noVNC to view-only, including a drag started by a touch gesture.
function trackInput(session, mount) {
  const keys = session.keys = new Map();
  let drag, pulled = 0, scrolled = 0;
  mount.addEventListener('keydown', event => {
    // On Apple devices noVNC sends a whole Caps Lock tap on either
    // edge. A synthetic release would toggle it again.
    if (event.code === 'CapsLock' && /Mac|iPhone|iPad|iPod/i.test(navigator.platform)) return;
    // Don't let auto-repeat queue up in front of the release on a slow line.
    if (event.repeat && (!keys.has(event.code) || session.socket?.bufferedAmount > 0)) {
      event.preventDefault();
      return event.stopImmediatePropagation();
    }
    keys.set(event.code, { key: event.key, code: event.code, location: event.location });
  }, true);
  mount.addEventListener('keyup', event => keys.delete(event.code), true);
  for (const type of ['mousedown', 'mousemove', 'mouseup']) {
    mount.addEventListener(type, event => {
      if (event.buttons) drag = { clientX: event.clientX, clientY: event.clientY };
      else if (type === 'mouseup') drag = null;
    }, true);
  }
  for (const type of ['gesturestart', 'gesturemove', 'gestureend']) {
    mount.addEventListener(type, event => {
      const { type: kind, clientX, clientY } = event.detail;
      // noVNC 1.6 groups taps up to 50 CSS pixels apart at the first
      // point. Move followed by Desktop 1 can then choose Desktop 2.
      // Keep a little room for a real double tap on the same control.
      if (session.own && type === 'gesturestart' && kind === 'onetap') {
        const first = session.rfb?._gestureFirstDoubleTapEv?.detail;
        if (first?.type === kind && Math.hypot(clientX - first.clientX, clientY - first.clientY) > 12)
          session.rfb._gestureLastTapTime = null;
      }
      if (kind === 'drag' || kind === 'longpress') drag = type === 'gestureend' ? null : { clientX, clientY };
      if (!session.strip) return;
      if (kind !== 'twodrag') {
        if (type === 'gestureend') session.strip.tapped();
      } else if (type === 'gesturestart') {
        pulled = scrolled = 0;
      } else if (type === 'gesturemove') {
        // Two fingers first show the rest of the picture that way, and then scroll.
        const { magnitudeX, magnitudeY } = event.detail;
        const left = session.strip.pan(pulled - magnitudeY);
        pulled = magnitudeY;
        scrolled -= left;
        event.detail.magnitudeY = scrolled;
        if (!left && Math.abs(magnitudeX) < 50) event.stopImmediatePropagation();
      }
    }, true);
  }
  // The matching keyup may go to Type, a dialog or another window.
  // Release keys alone so a change of focus never ends a drag.
  session.releaseKeys = () => {
    session.wheel = null;
    const canvas = mount.querySelector('canvas');
    for (const key of keys.values()) canvas?.dispatchEvent(new KeyboardEvent('keyup', key));
    keys.clear();
  };
  mount.addEventListener('blur', session.releaseKeys, true);
  session.release = () => {
    session.releaseKeys();
    if (drag) releaseMouse(mount.querySelector('canvas'), { ...drag, buttons: 0, cancelable: true });
    drag = null;
  };
}

// noVNC adds small deltas until it has 50 pixels, even if the next
// scroll is over another window or after reconnecting. Give it whole
// steps, with the same limit of one per axis per event.
function wheelControls(session, mount) {
  const { rfb, keys } = session;
  // A touch pinch sends its own left Ctrl taps, even when that key is
  // held down. Only the physical release should let go of a held Ctrl.
  if (navigator.maxTouchPoints) {
    const send = rfb.sendKey.bind(rfb);
    let left = false;
    rfb.sendKey = (...args) => {
      const [, code, down] = args;
      if (code === 'ControlLeft' && down !== undefined) {
        if (down === left || (!down && keys.has(code))) return;
        left = down;
      }
      send(...args);
    };
  }
  let sending = false;
  mount.addEventListener('wheel', event => {
    if (sending || session !== active || session.paused || !event.target.matches('canvas')) return;
    event.stopImmediatePropagation();
    event.preventDefault();
    const { clientX, clientY, buttons, deltaMode, ctrlKey, shiftKey, altKey, metaKey, timeStamp } = event;
    const old = session.wheel;
    if (!old || timeStamp - old.time > 350 || Math.hypot(clientX - old.clientX, clientY - old.clientY) > 8 ||
        old.ctrlKey !== ctrlKey || old.shiftKey !== shiftKey || old.altKey !== altKey || old.metaKey !== metaKey) {
      session.wheel = { clientX, clientY, ctrlKey, shiftKey, altKey, metaKey, x: 0, y: 0 };
    }
    const wheel = session.wheel;
    wheel.time = timeStamp;
    function step(axis, delta) {
      // A partial step in the other direction must not eat a whole notch.
      if (delta * wheel[axis] < 0) wheel[axis] = 0;
      wheel[axis] += delta * (deltaMode ? 50 : 1);
      if (Math.abs(wheel[axis]) < 50) return 0;
      const amount = Math.sign(wheel[axis]) * 50;
      wheel[axis] = 0;
      return amount;
    }
    const deltaX = step('x', event.deltaX), deltaY = step('y', event.deltaY);
    if (!deltaX && !deltaY) return;
    // A trackpad pinch carries Ctrl on the wheel event alone.
    const pinch = ctrlKey && !keys.has('ControlLeft') && !keys.has('ControlRight');
    sending = true;
    try {
      if (pinch) rfb.sendKey(0xffe3, 'ControlLeft', true);
      event.target.dispatchEvent(new WheelEvent('wheel', { clientX, clientY, buttons, deltaX, deltaY,
        ctrlKey, shiftKey, altKey, metaKey, bubbles: true, cancelable: true }));
    } finally {
      sending = false;
      if (pinch) rfb.sendKey(0xffe3, 'ControlLeft', false);
    }
  }, { capture: true, passive: false });
}

// A phone can identify itself as a desktop. Look for touch support as well
// as Android, then wait for mouse clicks in different places without hover.
let following, mousePlace, warned;
const phoneMouse = navigator.maxTouchPoints || navigator.userAgentData?.platform === 'Android' ||
  /Android/.test(navigator.userAgent);
const follow = $('follow');
// Browsers end capture whenever somebody leaves the page, and coming back can
// bring a new screen. Once capture has worked on this device, the first click
// in the picture after that starts it again. Esc ends it until they have been
// away. The button turns it off.
let wanted = read('followMouse') === 'yes', resting = false;
function keepFollowing(on) {
  if (wanted !== on) save('followMouse', (wanted = on) ? 'yes' : 'no');
}
function offerMouse(event) {
  if (!phoneMouse || !active?.live || active.paused || !event.target.matches?.('#display canvas')) return;
  const { left, top, width, height } = event.target.getBoundingClientRect();
  const x = (event.clientX - left) / width, y = (event.clientY - top) / height;
  const moved = mousePlace && Math.hypot((x - mousePlace.x) * width, (y - mousePlace.y) * height) > 8;
  mousePlace = { x, y, canvas: event.target };
  if (!moved && !wanted) return;
  if (event.target.requestPointerLock && document.exitPointerLock) follow.hidden = false;
  else if (!warned) {
    warned = true;
    feedback('This browser can’t let qoo follow the mouse. Keep using the browser arrow.');
  }
}

// noVNC flushes each pointer event and update area on its own.
function trackViewer(socket, mount, session) {
  const send = socket.send.bind(socket);
  // EnableContinuousUpdates comes at negotiation and on each resize.
  // While covered, subscribe to an empty rectangle. wayvnc
  // keeps the changes for us. Disabling the extension would end it for
  // good in noVNC. Leave servers without the extension alone.
  const empty = new Uint8Array([150, 1, 0, 0, 0, 0, 0, 0, 0, 0]);
  let area, showing = true, first, clientInit, opening = true;
  session.pictures = (visible, answer = false) => {
    if (showing === visible && !answer) return;
    showing = visible;
    if (socket.readyState !== WebSocket.OPEN) return;
    // The first pixel again, changed or not. All that has changed since
    // the last picture comes with it, in one update, and nothing else.
    if (answer) send(new Uint8Array([3, 0, 0, 0, 0, 0, 0, 1, 0, 1]));
    if (area) send(visible ? area : empty);
  };
  socket.send = data => {
    // wayvnc offers continuous updates as soon as it gets the encodings.
    // It sends the whole first picture with the subscription. Asking for it
    // explicitly as well sends it twice. For servers that need the request,
    // allow three round trips for the offer. The last single byte noVNC
    // sends before the request is ClientInit, answered by ServerInit.
    if (opening && data instanceof Uint8Array && data.length === 1) clientInit = performance.now();
    if (opening && data instanceof Uint8Array && data.length === 10 && data[0] === 3) {
      opening = false;
      if (!data[1] && !area) {
        const request = data.slice();
        // With a local greeting ServerInit may already be here. Allow
        // at least the time it took to open the connection for the offer.
        const trip = clientInit === undefined ? 0 : performance.now() - clientInit;
        first = setTimeout(() => {
          if (active === session && socket.readyState === WebSocket.OPEN) send(request);
        }, Math.max(250, 3 * trip, viewerBundle ? session.openTime || 0 : 0));
        return;
      }
    }
    if (data instanceof Uint8Array && data.length === 10 && data[0] === 150) {
      if (data[1]) clearTimeout(first);
      area = data[1] ? data.slice() : null; // noVNC reuses the send buffer
      if (area && !showing) data = empty;
    }
    // Remember the actual framebuffer pixel after scaling and tap grouping.
    // Keep that pixel even if CSS pixels are now coarser.
    if (phoneMouse && data instanceof Uint8Array && data[0] === 5 && (data.length === 6 || data.length === 7)) {
      const canvas = mount.querySelector('canvas');
      if (canvas) {
        const { width, height } = canvas;
        if (following?.sending && following.still && following.session === session) {
          data = data.slice();
          data.set(following.still, 2);
        }
        session.pointer = { width, height, pixel: data.slice(2, 6) };
      }
    }
    send(data);
  };
}

const mouseHelp = 'Press Esc to get the browser arrow back. Choose Stop following the mouse to turn this off.';
function stopFollowing(message) {
  const lock = following;
  if (!lock) return;
  following = null;
  $('bar').classList.remove('pointing');
  clearTimeout(lock.timer);
  if (lock.events) {
    lock.events.abort();
    lock.session.release();
  }
  if (document.pointerLockElement === lock.canvas) document.exitPointerLock();
  follow.textContent = 'Let qoo follow the mouse';
  follow.setAttribute('aria-pressed', 'false');
  if (message || $('feedback').textContent === mouseHelp) feedback(message || '');
  collapseLater();
}
function refused(lock) {
  if (!lock || lock !== following || lock.events) return;
  resting = true;
  stopFollowing('The browser didn’t let qoo follow the mouse. Keep using the browser arrow.');
}
const unheard = 'The browser didn’t report mouse movement without a button. The browser arrow is back.';
follow.onclick = () => {
  if (following) {
    keepFollowing(false);
    return stopFollowing();
  }
  capture();
};
function capture(again = false) {
  if (follow.hidden || !active?.live || active.paused || document.hidden || $('transfer').open) return;
  resting = false;
  const { canvas } = mousePlace;
  const place = active.pointer;
  const still = place && place.width === canvas.width && place.height === canvas.height ? place.pixel : null;
  const x = still ? (256 * still[0] + still[1]) / canvas.width : .5;
  const y = still ? (256 * still[2] + still[3]) / canvas.height : .5;
  const lock = following = { canvas, x, y, width: 1, height: 1, session: active, still, unknown: !still, again, presses: 0 };
  lock.timer = setTimeout(() => refused(lock), 6000);
  try {
    // Some browsers signal failure only by event, others also reject.
    lock.canvas.requestPointerLock()?.catch(() => refused(lock));
  } catch { refused(lock); }
}
document.addEventListener('pointerlockerror', () => refused(following));
document.addEventListener('pointerlockchange', () => {
  const lock = following;
  const canvas = document.pointerLockElement;
  if (!canvas) {
    if (lock?.events) {
      resting = true; // Esc. Somebody who left is seen by blur, before or after this.
      stopFollowing();
    }
    return;
  }
  if (!lock || lock.canvas !== canvas) return document.exitPointerLock(); // Late grant after leaving.
  if (lock.events) return;
  clearTimeout(lock.timer);
  lock.events = new AbortController();
  // Intercept before heldInput on the mount sees the fixed coordinates.
  for (const type of ['mousemove', 'mousedown', 'mouseup', 'wheel'])
    addEventListener(type, relativeMouse, { capture: true, passive: false, signal: lock.events.signal });
  follow.textContent = 'Stop following the mouse';
  follow.setAttribute('aria-pressed', 'true');
  controls(true);
  lock.session.rfb.focus();
  feedback(mouseHelp);
  if (!lock.again) lock.timer = setTimeout(() => {
    if (lock === following) stopFollowing(unheard);
  }, 6000);
});
function wentAway() {
  active?.releaseKeys();
  stopFollowing();
  resting = false;
}
addEventListener('blur', wentAway);
document.addEventListener('visibilitychange', () => { if (document.hidden) wentAway(); });
addEventListener('keydown', event => {
  if (following && event.key === 'Escape') {
    event.stopImmediatePropagation();
    resting = true;
    stopFollowing();
  }
}, true);

// Locked events have fixed client coordinates. Feed noVNC coordinates in
// CSS pixels and let it do its usual conversion to the remote screen. Keep
// fractions between events so a resized canvas keeps the same position.
function relativeMouse(event) {
  const lock = following;
  if (lock.sending || event.target !== lock.canvas) return;
  event.stopImmediatePropagation();
  event.preventDefault();
  const { left, top, width, height } = lock.canvas.getBoundingClientRect();
  if (!width || !height) return stopFollowing();
  if (lock.skip) {
    if (!event.buttons) lock.skip = false;
    return;
  }
  let move = event.type === 'mousemove';
  if (lock.unknown && !move) {
    // No known place on this framebuffer. Show the pointer without
    // sending the press or any part of the drag that might follow.
    lock.skip = !!event.buttons;
    move = true;
  }
  lock.unknown = false;
  if (move && (event.movementX || event.movementY)) lock.still = null;
  if (move && !event.buttons && (event.movementX || event.movementY)) {
    clearTimeout(lock.timer);
    lock.heard = true;
    keepFollowing(true);
  }
  // Nobody asked for this capture just now. If the browser has stopped telling
  // of movement, more clicks would all go to the same old place.
  if (lock.again && !lock.heard && event.type === 'mousedown' && ++lock.presses === 3) {
    resting = true;
    return stopFollowing(unheard);
  }
  // The bar may lie inside or outside the picture. Keep a local
  // pointer over it, but never take a drag away from the remote app.
  const bar = $('bar'), bounds = bar.getBoundingClientRect();
  const px = (lock.over?.x ?? left + lock.x * (width / lock.width)) + (move ? event.movementX : 0);
  const py = (lock.over?.y ?? top + lock.y * (height / lock.height)) + (move ? event.movementY : 0);
  const over = r => px >= r.left && px < r.right && py >= r.top && py < r.bottom;
  if (!move && event.type === 'mousedown' && event.button === 0 && event.buttons === 1 && over(bounds)) {
    const control = [...bar.querySelectorAll('button, label')].find(el => over(el.getBoundingClientRect()));
    stopFollowing();
    if (control === follow) keepFollowing(false);
    else control?.click();
    return;
  }
  if (move) {
    // Keep even one-pixel movements across the gap or letterboxing.
    const below = py >= top + height && over($('surface').getBoundingClientRect());
    lock.over = !event.buttons && (below || over(bounds)) ? { x: px, y: py } : null;
    bar.classList.toggle('pointing', !!lock.over);
    if (lock.over) {
      bar.style.setProperty('--mouse-x', px - bounds.left + 'px');
      bar.style.setProperty('--mouse-y', py - bounds.top + 'px');
    }
  } else if (lock.over) return;
  const x = Math.max(0, Math.min(width - 1, px - left));
  const y = Math.max(0, Math.min(height - 1, py - top));
  // Keep the exact CSS point for the next wheel or click. Dividing
  // and multiplying by the same height can lose a pixel to rounding.
  Object.assign(lock, { x, y, width, height });
  const clientX = left + x, clientY = top + y;
  const init = { clientX, clientY, buttons: lock.skip ? 0 : event.buttons, button: event.button,
    ctrlKey: event.ctrlKey, altKey: event.altKey, shiftKey: event.shiftKey, metaKey: event.metaKey,
    bubbles: true, cancelable: true };
  lock.sending = true;
  try {
    if (move) return lock.canvas.dispatchEvent(new MouseEvent('mousemove', init));
    if (event.type === 'mouseup') return releaseMouse(lock.canvas, init);
    if (event.type === 'wheel') {
      lock.canvas.dispatchEvent(new WheelEvent('wheel', { ...init, deltaMode: event.deltaMode,
        deltaX: event.deltaX, deltaY: event.deltaY }));
    } else lock.canvas.dispatchEvent(new MouseEvent(event.type, init));
  } finally { lock.sending = false; }
}

// qoo draws the pointer into the picture, so noVNC hides the browser's own. Some
// browsers on a phone with a mouse (Samsung DeX) say where it is only while a
// button is down: the picture cannot follow it, and the browser's arrow has to
// stay. It goes once the mouse is heard of without a button, and comes back when
// a click turns up somewhere else without a word of the way there.
{
  let at, moves = 0, again = false;
  const arrow = shown => $('display').classList.toggle('arrow', shown);
  const far = event => !at || Math.hypot(event.clientX - at.x, event.clientY - at.y) > 8;
  const heard = event => { at = { x: event.clientX, y: event.clientY }; };
  const mouse = (type, then) => addEventListener(type, event => {
    if (following || event.pointerType !== 'mouse') return;
    then(event);
    heard(event);
  }, { capture: true, passive: true });
  mouse('pointermove', event => {
    if (event.buttons || (at && event.clientX === at.x && event.clientY === at.y)) return;
    if (++moves === 3) {
      arrow(false);
      follow.hidden = true;
      mousePlace = null;
    }
  });
  mouse('pointerdown', event => {
    again = false;
    if (far(event)) arrow(true);
    else if (moves >= 3) return;
    offerMouse(event);
    again = wanted && !resting && !follow.hidden && mousePlace?.canvas === event.target;
    moves = 0; // (One may come with every click. That is not following it.)
  });
  // noVNC finishes the click or drag first. The press lets the page ask for
  // capture for a few seconds; after a longer drag the next click does it.
  mouse('pointerup', () => {
    const canvas = again && mousePlace?.canvas;
    again = false;
    if (canvas) setTimeout(() => {
      if (!following && canvas === mousePlace?.canvas && document.hasFocus() &&
        navigator.userActivation?.isActive !== false) capture(true);
    });
  });
  arrow(true);
}

function allowed(choice, data) {
  if (choice.login !== null) {
    if (data.signin !== true || data.you?.state !== 'in' || data.you.login !== choice.login) return false;
    if (choice.who) return data.you.owner === true;
    return choice.screen === 'own' || offersMain(data);
  }
  return (data.signin === undefined || data.signin === false) &&
    (choice.screen === 'own' || offersMain(data));
}

function cancelCheck(session) {
  if (!session.check) return;
  clearTimeout(session.check.timer);
  session.check.controller.abort();
  session.check = null;
}

function cover(visible) {
  $('display').inert = visible;
  $('controls').hidden = visible;
  $('cover').hidden = !visible;
  if (visible) $('cancel').focus();
}

function suspend(session) {
  cancelCheck(session);
  session.id = null;
  session.pictures(false);
  if (session.paused) return;
  session.hadText = !!hasDraft();
  session.paused = true;
  session.pauseSize?.();
  stopFollowing();
  clearTransfer();
  feedback('');
  $('typing').blur();
  session.release();
  session.rfb.viewOnly = true;
  cover(true);
}

function hideScreen(session) {
  suspend(session);
  if (!offline) session.away?.();
}

function askHere(session) {
  session.id = String(++question);
  if (session.socket.readyState === WebSocket.OPEN) session.socket.send('here ' + session.id);
}

function hereReply(session, reply) {
  if (!session.id || reply.id !== session.id || reply.ok !== true || reply.screen !== previous.screen) return;
  if (session.own && (typeof reply.visit !== 'string' || !reply.visit)) return;
  session.id = null;
  session.fresh = reply.fresh === true;
  session.picture = reply.picture === true && typeof createImageBitmap === 'function';
  session.getPicture = reply.getPicture === true;
  if (panel) {
    pictureControls();
    pictureFormats();
  }
  if (typeof reply.session === 'string') session.generation = reply.session;
  if (session.own && typeof reply.key === 'string') previous.key = reply.key;
  // The first picture of a new Home already says how to start.
  if (session.own && session.showTips === undefined) {
    if (reply.touchSizes === true) session.useTouchSizes();
    session.showTips = !reply.homeHint;
    if (session.showTips && !session.check) windowTip($('display').clientWidth);
  }
  if (previous.create && accountId(reply.as)) {
    previous.as = reply.as;
    previous.color = reply.color;
    delete previous.create;
    rememberScreen(previous);
    showScreenLabel(session);
  }
  if (session.check) {
    session.check.answer = reply;
    // We may have gone away before the very first here reply.
    if (session.sleep === 'away' && session.fresh) askPicture(session, reply.id);
    verify(session);
  } else if (session.own) {
    if (previous.visit && previous.visit !== reply.visit) feedback('Select a window to type.');
    previous.visit = reply.visit;
  }
}

// The door holds everything behind front until this viewer has a fresh
// capture. Queue the request and subscription on that same trip.
function askPicture(session, id) {
  session.sleep = 'front';
  session.check.front = id;
  session.socket.send('front ' + id);
  session.pictures(true, true);
}

// Wait for the update with the pixel we asked for, then for noVNC's queued
// JPEGs and final flip. A resize, a cursor or other changes aren't it.
function firstPicture(session, reply) {
  const check = session.check;
  if (!check?.front || reply.id !== check.front || !reply.ok) return;
  check.front = null;
  const rfb = session.rfb;
  const rect = rfb._handleRect, update = rfb._framebufferUpdate;
  let asked = false, underway = !!rfb._FBU?.rects;
  function restore() {
    rfb._handleRect = rect;
    rfb._framebufferUpdate = update;
  }
  check.controller.signal.addEventListener('abort', restore, { once: true });
  rfb._handleRect = function() {
    const { encoding, x, y } = this._FBU;
    if (!rect.call(this)) return false;
    asked ||= encoding >= 0 && !x && !y;
    return true;
  };
  rfb._framebufferUpdate = function() {
    if (!update.call(this)) return false;
    if (!underway && asked) {
      restore();
      this._display.flush().then(() => {
        if (session !== active || session.check !== check) return;
        session.sleep = null;
        verify(session);
      });
    }
    underway = asked = false;
    return true;
  };
}

function verify(session) {
  const check = session.check;
  if (!check?.data) return;
  if (!allowed(previous, check.data)) return resetAccess();
  if (!check.answer) return;
  if (previous.who) {
    nameAccount(previous, check.data);
    showScreenLabel(session);
  }
  const changed = session.own && previous.visit && previous.visit !== check.answer.visit;
  if (changed && !check.replacement) return interrupted(session, check.data);
  if (session.sleep === 'front') return;
  if (session.own) previous.visit = check.answer.visit;
  session.sleep = null;
  session.pictures(true);
  cancelCheck(session);
  if (session.updateOnReturn && update && update.page === check.data.page &&
      update.reader === check.data.reader && !document.fullscreenElement && !hasDraft() && reloadPage(false)) return;
  session.updateOnReturn = false;
  // Finish only input held before the outage, on its original,
  // freshly verified line. No new presses were accepted in the meantime.
  for (const up of session.releases || []) session.socket.send(up);
  session.releases = null;
  session.paused = session.hadText = false;
  fitScreen();
  session.remeasure?.();
  if (changed) feedback('Select a window to type.');
  session.rfb.viewOnly = false;
  cover(false);
  controls(true);
  session.rfb.focus();
  collapseLater();
  if (session.picture && !changed) session.choosing?.();
  else session.choosing = null;
}

function wake(session, checkedAccess) {
  suspend(session);
  // A replacement already checked access before opening its socket. It
  // still needs a fresh answer on that socket before it can accept input.
  const check = session.check = {
    controller: new AbortController(), data: checkedAccess, replacement: !!checkedAccess
  };
  check.timer = setTimeout(() => interrupted(session, check.data), 4500);
  askHere(session);
  if (session.sleep && session.fresh) askPicture(session, session.id);
  else if (!session.sleep || session.fresh === false) session.pictures(true);
  if (checkedAccess) return;
  access(check.controller.signal).then(data => {
    if (session.check !== check) return;
    check.data = data;
    verify(session);
  }, () => {
    if (session.check === check) interrupted(session, null, accessFailure());
  });
}

function stop({ keepFullscreen = false } = {}) {
  const session = active;
  active = null;
  stopFollowing();
  mousePlace = null;
  follow.hidden = true;
  session?.release();
  $('state').classList.remove('live');
  $('screen').classList.remove('keyboard');
  $('screen').style.removeProperty('--view-height');
  $('screen').style.removeProperty('--view-top');
  clearTimeout(hideTimer);
  cover(false);
  clearTransfer();
  feedback('');
  $('clipboard').hidden = true;
  $('display').replaceChildren();
  $('typing').blur();
  session?.stopTyping?.();
  $('keys').onclick = null;
  $('keys').hidden = true;
  $('ctrl').setAttribute('aria-pressed', 'false');
  $('touch').hidden = true;
  $('typing').value = '';
  $('typing').replaceWith($('typing').cloneNode(false));
  if (!keepFullscreen && document.fullscreenElement) document.exitFullscreen().catch(() => {});
  if (!session) return;
  if (session.check) session.pictures(false);
  session.openCheck?.abort();
  cancelCheck(session);
  clearTimeout(session.deadline);
  session.stopWatching?.();
  try { session.rfb?.disconnect(); } catch { /* A failed viewer may already be detached. */ }
  session.stopTiles?.();
  session.socket?.close();
}

function accessFailure() {
  return previous.screen === 'main' ? 'We couldn’t check access. Go back to screens to try again.' :
    'We couldn’t check access. Check your connection and try again.';
}

// A missed answer does not tell us whether the old screen is still there.
// Even a manual resume checks the account again before opening a new socket.
async function checkResume(reopen, after, began = performance.now()) {
  stopPolling();
  if (offline || !previous || document.hidden) return;
  const current = poll = new AbortController();
  const timer = setTimeout(() => current.abort(), 4500);
  $('retry').disabled = true;
  const waiting = 'Waiting for qoo to come back…';
  function waitForRestart() {
    $('reason').textContent = waiting;
    pollTimer = setTimeout(() => checkResume(false, after, began), 750);
  }
  try {
    const data = await access(current.signal);
    if (poll !== current) return;
    if (!allowed(previous, data)) return resetAccess();
    // A different instance serving the same address is not a restart.
    // The new door must name the session this socket was actually on.
    if (after && data.restartedFrom === after) {
      if (document.hidden) return;
      if (previous.who && !accountsOf(data)?.some(row => row.id === previous.as)) return resetAccess();
      delete previous.key;
      return openScreen(previous, false, data);
    }
    // The old door can answer briefly while the session shuts down.
    if (after && data.session === after && performance.now() - began < 2000) return waitForRestart();
    if (reopen) return openScreen(previous, false, data);
    if ($('reason').textContent === waiting) $('reason').textContent = 'The connection to qoo was lost.';
    $('retry').hidden = false;
  } catch {
    if (poll !== current) return;
    if (after && performance.now() - began < 20000 && !document.hidden) return waitForRestart();
    $('reason').textContent = accessFailure();
    $('retry').hidden = previous.screen !== 'own';
  } finally {
    clearTimeout(timer);
    if (poll === current) $('retry').disabled = false;
  }
}

function interrupted(session, data, reason, needsAccess = false, after) {
  if (session !== active) return;
  if (session.live) previous.hadText = session.hadText || !!hasDraft();
  stop({ keepFullscreen: lostInside });
  $('lost-title').textContent = 'Connection interrupted';
  $('reason').textContent = reason || 'We couldn’t confirm the connection to your screen.';
  $('retry').textContent = previous.who ? 'Resume as ' + previous.who : previous.screen === 'own' ? 'Resume my view' :
    previous.login === null ? 'Resume main screen' : 'Resume admin screen';
  $('retry').disabled = false;
  $('retry').hidden = !offline && (needsAccess || (!data && previous.screen === 'main'));
  show('lost');
  if (data && !allowed(previous, data)) resetAccess();
  else if (needsAccess && !document.hidden) checkResume(false, after);
}

function lost(session, reason, code) {
  if (active !== session) return;
  const message = reason || 'The connection to qoo was lost.';
  if (code === 1008 || (!session.live && !session.restarting && (mode === 'in' || previous.resuming))) {
    if (previous.create && mode === 'in') refusedName = message;
    else notice(message);
    leave();
    return;
  }
  // 1012 means the screen survived the picture sender. Only personal
  // screens can restart automatically, and never in a rapid retry loop.
  if (code === 1012 && session.own && session.live && !session.paused && !document.hidden &&
      performance.now() - session.connectedAt >= 3000) {
    previous.hadText = !!hasDraft();
    stop({ keepFullscreen: true });
    return openScreen(previous, true, undefined, session.generation);
  }
  if (session.live || session.restarting) {
    const accessNow = session.check?.data;
    const after = !session.paused && previous.login !== null && session.generation;
    return interrupted(session, accessNow, message, !accessNow, after);
  }
  stop();
  $('lost-title').textContent = 'Screen disconnected';
  $('retry').textContent = 'Reconnect';
  $('retry').disabled = $('retry').hidden = false;
  $('reason').textContent = message;
  show('lost');
  $('retry').focus();
}

function showScreenLabel(session) {
  const admin = !session.own && previous.login !== null;
  $('controls').classList.toggle('admin', admin);
  if (previous.who) {
    for (const node of [$('state'), $('shared')]) {
      node.replaceChildren(pointer(previous.color), label('bdi', previous.who));
      node.title = 'You are here as ' + previous.who;
    }
    return;
  }
  if (!admin) {
    $('state').textContent = session.own ? 'My view' : 'Main, shared';
    $('shared').textContent = 'Main, shared';
    return;
  }
  for (const node of [$('state'), $('shared')]) {
    const shield = icon('shield');
    shield.classList.add('screen-shield');
    const text = label('span', 'Admin');
    text.append(label('span', ' · main screen', 'screen-detail'));
    node.replaceChildren(shield, text);
  }
}

// The door supplies a bundle URL only for a viewer it can join at startup.
const viewerBundle = '';
let viewerReady;
function viewer() {
  if (!viewerReady) {
    viewerReady = viewerBundle ? import(viewerBundle).catch(viewerFiles) : viewerFiles();
    viewerReady.catch(() => { viewerReady = null; }); // Whoever tries again asks for it again.
  }
  return viewerReady;
}

function viewerFiles() {
  const ready = import('/novnc/core/rfb.js');
  // Until someone wants the viewer, the links in the template are inert.
  // Moving the content empties the template, so this only happens once.
  const files = $('viewer-files');
  if (files) document.head.append(files.content);
  return ready;
}

// Give the viewer a head start while the visitor types, without opening
// a screen or sending the name.
function prepareViewer() {
  if (!this.value.trim() || navigator.connection?.saveData) return;
  this.removeEventListener('input', prepareViewer);
  viewer().catch(() => {}); // openScreen handles errors when the viewer is needed.
}
field.addEventListener('input', prepareViewer);
$('account').addEventListener('input', prepareViewer);

async function openScreen(choice, restarting = false, checkedAccess, generation) {
  if (active) return;
  if (offline && restarting) return;
  networkLost(false);
  notice('');
  previous = choice;
  choice.login = login;
  const session = active = { live: false, own: choice.screen === 'own', restarting, generation };
  show('screen');
  nameAccount(choice, checkedAccess || {});
  const replacement = choice.connected || choice.reloaded;
  if (replacement) cover(true);
  fitScreen();
  $('state').textContent = 'Connecting…';
  $('controls').classList.remove('admin');
  $('controls').classList.toggle('named', !!choice.who);
  // (Whose screen it is stays readable, also on a phone.)
  $('state').classList.toggle('shared', !session.own || !!choice.who);
  $('shared').hidden = session.own && !choice.who;
  $('shared').textContent = '';
  for (const node of [$('state'), $('shared')]) node.removeAttribute('title');
  controls(true);
  const mount = session.mount = document.createElement('div');
  trackInput(session, mount);
  $('display').append(mount);
  session.deadline = setTimeout(() => lost(session, 'The screen took too long to open.'), 20000);
  try {
    if (restarting || (!session.own && !checkedAccess)) {
      session.openCheck = new AbortController();
      checkedAccess = await access(session.openCheck.signal);
      if (active !== session) return;
      if (!allowed(choice, checkedAccess)) return resetAccess();
      // A stopped sender can also be the first sign of a full restart.
      // Never send the old line key to a different session.
      if (generation && checkedAccess.session !== generation) return lost(session);
      nameAccount(choice, checkedAccess);
    }
    if (choice.connected && checkedAccess) {
      if (await renew(session, choice, checkedAccess)) {
        clearTimeout(session.deadline);
        return;
      }
      if (active !== session) return;
    }
    // Give a cached viewer or a quick failure time to arrive. On a slow
    // first download, open the signed-in visitor's own screen alongside it.
    // Creating an account, sharing the main screen and resuming still wait.
    const loading = viewer();
    if (session.own && login && !choice.create && !replacement) {
      await Promise.race([loading, new Promise(resolve => setTimeout(resolve, 250))]);
    } else await loading;
    if (active !== session) return;
    const url = socketURL(choice.screen);
    let openingSize;
    if (choice.screen === 'own') {
      openingSize = screenSize(mount);
      if (choice.name) url.searchParams.set('name', choice.name);
      // The first try may have made the account without getting as far as a picture.
      if (choice.create && checkedAccess) {
        choice.as = accountsOf(checkedAccess)?.find(row => screenName(row.name) === choice.create)?.id;
        if (choice.as) delete choice.create;
        // It was there, and nobody can say which it is now: not another one for it.
        else if (choice.connected) return resetAccess();
      }
      if (choice.create) url.searchParams.set('new', choice.create);
      else if (choice.as) url.searchParams.set('as', choice.as);
      for (const key of ['width', 'height', 'scale']) url.searchParams.set(key, openingSize[key]);
      if (openingSize.touch) url.searchParams.set('touch', '1');
      if (choice.key) url.searchParams.set('again', choice.key);
    }
    // Keep the raw socket's close reason. noVNC's disconnect event reports
    // only whether shutdown was clean.
    // Only the viewer the door knows can ask for the local greeting.
    if (viewerBundle) url.searchParams.set('rfb', '3.8');
    const began = performance.now();
    const socket = session.socket = new WebSocket(url.href, 'binary');
    socket.addEventListener('open', () => { session.openTime = performance.now() - began; });
    // Version, one kind, result, ServerInit and a short desktop name.
    const most = viewerBundle ? 12 + 2 + 4 + 24 + 256 : 12;
    const greeting = [];
    let bytes = 0;
    socket.binaryType = 'arraybuffer';
    const receive = event => {
      if (typeof event.data === 'string' || !event.data.byteLength) return;
      bytes += event.data.byteLength;
      if (bytes > most) return lost(session, 'The screen sent an unexpected greeting.');
      greeting.push(event);
    };
    socket.addEventListener('message', receive);
    // noVNC expects only binary frames. Claim gateway replies before it attaches.
    socket.addEventListener('message', event => {
      if (typeof event.data !== 'string') return;
      event.stopImmediatePropagation();
      if (session !== active || !session.live) return;
      let reply;
      try { reply = JSON.parse(event.data); } catch { return; }
      if (reply?.to === 'here') hereReply(session, reply);
      else if (reply?.to === 'front') firstPicture(session, reply);
      else if (reply?.to === 'picture') pictureReply(reply);
      else if (reply?.to === 'get-picture') getPictureReply(reply);
      else if (reply && !session.paused) textReply(session, reply);
      else if (session.paused && ['copy', 'clip'].includes(reply?.to)) session[reply.to] = null;
    });
    socket.addEventListener('close', event => lost(session, event.reason, event.code));
    const { default: RFB } = await loading;
    socket.removeEventListener('message', receive);
    if (active !== session || socket.readyState >= WebSocket.CLOSING) return;
    trackViewer(socket, mount, session);
    const rfb = session.rfb = new RFB(mount, socket);
    bitmapTiles(session);
    shortDrags(rfb);
    if (replacement) rfb.viewOnly = true;
    rfb.scaleViewport = true;
    rfb.resizeSession = false;
    rfb.background = '#090f1d';
    rfb.addEventListener('connect', () => {
      if (active !== session || session.live) return;
      clearTimeout(session.deadline);
      session.live = true;
      choice.connected = true;
      rememberScreen(choice);
      session.connectedAt = performance.now();
      session.restarting = false;
      delete choice.key; // The new line gets its own key in the next here reply.
      typingControls(session);
      wheelControls(session, mount);
      $('clipboard').hidden = false;
      if (choice.screen === 'own') {
        // A saved form value can also be a refused attempt. Only remember a
        // return hint after this viewer actually connected.
        if (choice.name) save('lastConnectedName', choice.name);
        if (choice.who) $('account').value = '';
        watchSize(session, mount, openingSize);
      }
      showScreenLabel(session);
      $('state').classList.add('live');
      if (offline) return suspend(session);
      if (document.hidden) return hideScreen(session);
      if (replacement) return wake(session, checkedAccess);
      askHere(session);
      cover(false);
      rfb.focus();
      collapseLater();
    });
    rfb.addEventListener('credentialsrequired', () => lost(session, 'This screen requires credentials.'));
    rfb.addEventListener('disconnect', () => lost(session));
    for (const event of greeting) socket.dispatchEvent(event);
  } catch {
    lost(session, 'The screen could not open. Check that qoo and its viewer are available.');
  }
}

function resetAccess() {
  stop();
  previous = login = null;
  entry('checking', 'Checking access…', '');
  showPeople([], '');
  show('lobby');
}

function leave() {
  if (mode === 'in') {
    returning = refusedName ? null : previous;
    return resetAccess();
  }
  stop();
  if (field.value) checkName();
  show('lobby');
  (previous?.screen === 'main' ? $('main') : field).focus();
  previous = null;
}
$('cancel').onclick = $('leave').onclick = $('back').onclick = leave;
$('retry').onclick = () => {
  if (!previous) return;
  networkLost(false);
  previous.resuming = true;
  checkResume(true);
};
$('main').onclick = () => {
  if (!$('main').hidden) openScreen({ screen: 'main' });
};
field.oninput = checkName;
$('account').oninput = () => accountError('');
$('create').onsubmit = event => {
  event.preventDefault();
  if (mode !== 'in' || $('accounts').hidden) return;
  const name = screenName($('account').value);
  const problem = nameProblem(name);
  if (problem) {
    accountError(problem);
    return;
  }
  const there = yours.find(row => screenName(row.name) === name);
  if (there) openAccount(there);
  else openScreen({ screen: 'own', create: name, who: name });
};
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
  if (active?.live) return hideScreen(active);
  if (active?.restarting) return interrupted(active);
  if (active) lost(active, 'The screen closed when you left this page.');
  stopPolling();
  if (mode !== 'manual' && !$('lobby').hidden) {
    login = null;
    entry('checking', 'Checking access…', '');
    showPeople([], '');
    notice('');
  }
});
function networkLost(gone) {
  offline = gone;
  $('connection').textContent = gone ? 'Waiting for the network…' : 'Reconnecting…';
  $('check-line').hidden = $('check-again').hidden = !gone;
  if (gone && !$('lost').hidden) $('retry').hidden = $('retry').disabled = false;
}

// A browser can report the network gone long before the socket closes.
// Stop accepting input immediately. During the synchronous release of a
// held key or drag, save only RFB key-up and pointer-up, never a press.
window.addEventListener('offline', () => {
  if (['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)) return;
  networkLost(true);
  stopPolling();
  const session = active;
  if (!session?.live) return;
  if (session.paused) return suspend(session);
  // If this socket survives, release its draft before filtering out sends.
  if (panel?.picture) finishPicture('', true);
  if (panel) clearDownload();
  const socket = session.socket, send = socket.send;
  session.releases = [];
  socket.send = data => {
    if (data instanceof Uint8Array && ((data[0] === 4 && !data[1]) ||
        (data[0] === 255 && !data[1] && !data[2] && !data[3]) || (data[0] === 5 && !data[1]))) {
      session.releases.push(data.slice());
    }
  };
  try { suspend(session); } finally { socket.send = send; }
});
function tryAgain() {
  if (!offline) return;
  networkLost(false);
  if (!document.hidden) visibility();
}
$('check-line').onclick = $('check-again').onclick = tryAgain;
window.addEventListener('online', tryAgain);
function visibility() {
  if (offline) return;
  if (active?.restarting && document.hidden) return interrupted(active);
  if (active?.live) {
    if (document.hidden) {
      active.updateOnReturn = update && !active.paused && !document.fullscreenElement && !hasDraft();
      hideScreen(active);
    } else wake(active);
  } else if (!$('lost').hidden) {
    checkResume(false);
  } else refresh();
}
document.addEventListener('visibilitychange', visibility);
window.addEventListener('pageshow', event => { if (event.persisted) visibility(); });
$('opening')?.remove();
$('startup')?.remove();
refresh();
