const $ = id => document.getElementById(id);
let theme;
try { theme = localStorage.getItem('qoo.theme'); } catch { /* Storage is optional. */ }
if (theme !== 'dark' && theme !== 'light') theme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
document.documentElement.dataset.theme = theme;
$('address').textContent = location.origin;
$('plain').hidden = location.protocol === 'https:';
$('copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText(location.origin);
    $('copied').textContent = 'Copied.';
  } catch { // (not over http, and a browser may say no: then it is there to be copied by hand)
    getSelection().selectAllChildren($('address'));
    $('copied').textContent = 'Selected. Use Copy on your device.';
  }
};

let token, pending, timer, request, sending = false;

function showRequest(next) {
  if (pending?.id === next?.id && pending?.code === next?.code) return;
  pending = next;
  $('pending').replaceChildren();
  if (!next) return;
  // Use new buttons for each request. A click must only ever approve the
  // request whose code was on the screen when the button was pressed.
  const panel = $('request').content.cloneNode(true);
  panel.querySelector('bdi').textContent = next.name;
  panel.querySelector('#code').textContent = next.code;
  panel.querySelector('#approve').onclick = () => update('approve', next.id);
  panel.querySelector('#deny').onclick = () => update('deny', next.id);
  $('pending').append(panel);
}

function showApp(app) {
  // An older host may not provide all the download details.
  if (!app?.least || typeof app.arch !== 'string' || !app.arch || !(app.size > 0)) app = null;
  $('get').hidden = !app;
  $('make').hidden = !!app;
  if (!app) return;
  const chip = app.arch === 'arm64' ? 'Apple silicon' : app.arch.includes('arm64') ? 'any Mac' : 'Intel';
  const day = new Date(app.built || NaN); // a date alone is midnight in UTC
  $('about').textContent = 'macOS ' + app.least + ' or later, ' + chip + ', ' +
    Math.max(app.size / 1048576, 0.1).toFixed(1) + ' MB' + (isNaN(day) ? '' : ', built on ' +
    day.toLocaleDateString('en', { day: 'numeric', month: 'long', timeZone: 'UTC' }));
  $('unsigned').hidden = app.signed;
}

$('setup').onkeydown = event => {
  const summary = $('setup').querySelector('summary');
  if (event.key !== 'Escape' || summary.hidden || !$('setup').open) return;
  event.preventDefault();
  $('setup').open = false;
  summary.focus();
};

let firstList = true;
function showMacs(macs) {
  // On a phone, show returning visitors their Macs first. Never fold the
  // instructions under somebody while they are following them.
  if (!macs.length) {
    $('setup').open = true;
    $('setup').querySelector('summary').hidden = true;
  } else if (firstList && matchMedia('(max-width: 730px)').matches &&
      !$('setup').contains(document.activeElement)) {
    $('setup').querySelector('summary').hidden = false;
    $('setup').open = false;
  }
  $('match').hidden = !macs.length;
  $('replace').hidden = !macs.some(mac => mac.outdated || mac.outdated === null);
  const updating = !$('count').hidden;
  $('count').hidden = false;
  $('count').textContent = macs.length;
  $('list-status').hidden = !!macs.length;
  if (!macs.length) $('list-status').textContent = 'No Macs paired yet.';
  // Keep focus on the same Mac when another connects or goes away.
  const rows = new Map([...$('macs').children].map(row => [row.dataset.id, row]));
  let added;
  for (const mac of macs) {
    let row = rows.get(mac.id);
    if (!row) {
      row = $('mac').content.firstElementChild.cloneNode(true);
      row.dataset.id = mac.id;
      const tag = mac.id.slice(-6);
      const label = mac.name + ' (' + tag + ')';
      row.querySelector('bdi').textContent = mac.name;
      row.querySelector('.badge').textContent = tag;
      const remove = row.querySelector('button');
      remove.setAttribute('aria-label', 'Remove ' + label);
      remove.onclick = () => {
        if (confirm('Remove ' + label + '?\nThis disconnects the Mac. You’ll need to pair it again.')) {
          update('remove', mac.id);
        }
      };
      $('macs').append(row);
      added = mac;
    }
    const status = row.querySelector('.status');
    status.classList.toggle('live', mac.connected);
    status.textContent = (mac.connected ? 'Connected' : 'Offline') +
      (mac.outdated === null ? ', its app may be older' : mac.outdated ? ', a newer app is ready' : '');
    rows.delete(mac.id);
  }
  for (const row of rows.values()) row.remove();
  // Approval may have happened in a different tab. On a phone the list
  // can be below the instructions they are still reading.
  if (added && updating) {
    const name = document.createElement('bdi');
    name.textContent = added.name;
    $('paired').replaceChildren(name, ' paired. Mac ID ' + added.id.slice(-6) + '.');
    $('paired').dataset.id = added.id;
  } else if (rows.has($('paired').dataset.id)) {
    $('paired').replaceChildren();
  }
  firstList = false;
}

async function update(action, id) {
  if (sending) return;
  clearTimeout(timer);
  request?.abort();
  const current = request = new AbortController();
  const timeout = setTimeout(() => current.abort(), 12000);
  const options = {cache: 'no-store', signal: current.signal};
  if (action) {
    sending = true;
    for (const button of document.querySelectorAll('button')) button.disabled = true;
    options.method = 'POST';
    options.headers = {'Content-Type': 'application/json', 'X-Qoo-Token': token};
    options.body = JSON.stringify({action, id});
  }
  try {
    const response = await fetch('/api/macs', options);
    if (!response.ok) throw new Error(await response.text());
    const state = await response.json();
    if (current !== request) return;
    token = state.token;
    showRequest(state.pending);
    showApp(state.app);
    showMacs(state.macs);
    $('notice').hidden = true;
  } catch (error) {
    if (current !== request) return;
    showRequest(null);
    $('macs').replaceChildren();
    $('match').hidden = true;
    $('paired').replaceChildren();
    $('count').hidden = true;
    $('list-status').hidden = false;
    $('list-status').textContent = 'Checking connections…';
    $('notice').textContent = error.name === 'Error' && error.message
      ? error.message : 'Can’t reach qoo. Trying again…';
    $('notice').hidden = false;
  } finally {
    clearTimeout(timeout);
    if (current === request) {
      sending = false;
      request = null;
      for (const button of document.querySelectorAll('button')) button.disabled = false;
      timer = setTimeout(update, 3000);
    }
  }
}

update();
