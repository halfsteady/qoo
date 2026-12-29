const $ = id => document.getElementById(id);
let theme;
try { theme = localStorage.getItem('qoo.theme'); } catch { /* Storage is optional. */ }
if (theme !== 'dark' && theme !== 'light') theme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
document.documentElement.dataset.theme = theme;

function copy(button, field, text) {
  $(field).textContent = text;
  $(button).onclick = async () => {
    const status = $(button).parentElement.nextElementSibling;
    try {
      await navigator.clipboard.writeText(text);
      status.textContent = 'Copied.';
    } catch {
      getSelection().selectAllChildren($(field));
      status.textContent = 'Selected. Use Copy on your device.';
    }
  };
}

function start() {
  // A restored copy of the old HTML has no place for the new instructions.
  if (!$('checking')) {
    const reload = document.createElement('a');
    reload.href = '/mac';
    reload.textContent = 'Reload the updated page';
    $('setup').hidden = true;
    $('notice').replaceChildren(reload);
    $('notice').hidden = false;
    return;
  }
  $('plain').hidden = location.protocol === 'https:';
  copy('copy', 'address', location.origin);
  copy('copy-link', 'link', location.origin + '/mac');
  const platform = navigator.userAgentData?.platform || navigator.platform;
  const mac = /^Mac/i.test(platform) && !navigator.maxTouchPoints; // iPad can report MacIntel
  const other = /^(Linux|Windows|Win32|Android|CrOS|iPhone|iPad|iPod|Chrome OS)/i.test(platform) ||
    navigator.maxTouchPoints > 0;
  $('handoff').hidden = mac;
  $('install').open = !other;
  $('install').querySelector('summary').hidden = $('install').open;
  // Leaving #review in the URL could auto-scroll to the next request.
  $('jump').onclick = event => {
    event.preventDefault();
    $('review').focus();
    $('review').scrollIntoView({ block: 'center' });
  };
  $('setup').onkeydown = event => {
    const summary = $('setup').querySelector('summary');
    if (event.key !== 'Escape' || summary.hidden || !$('setup').open) return;
    event.preventDefault();
    $('setup').open = false;
    summary.focus();
  };
  update();
}

let token, pending, timer, request, sending = false;
let watching;
function showRequest(next) {
  if (pending?.id === next?.id && pending?.code === next?.code) return;
  watching?.disconnect();
  $('jump').hidden = true;
  pending = next;
  // When someone has scrolled, append the request below the steps.
  // Inserting it above would displace the line they are reading.
  const top = scrollY;
  const target = $('review')?.parentElement || (top > 0 ? $('later') : $('pending'));
  target.replaceChildren();
  if (!next) return;
  // Use new buttons for each request. A click must only ever approve the
  // request whose code was on the screen when the button was pressed.
  const panel = $('request').content.cloneNode(true);
  panel.querySelector('bdi').textContent = next.name;
  panel.querySelector('#code').textContent = next.code;
  panel.querySelector('#approve').onclick = () => update('approve', next.id);
  panel.querySelector('#deny').onclick = () => update('deny', next.id);
  target.append(panel);
  if (top > 0) window.scrollTo(0, top); // Some browsers follow the bottom edge.
  // Announce only the panel. A scrolled reader can follow the link without
  // losing their place or focus when a request arrives.
  watching = new IntersectionObserver(([entry], observer) => {
    if (observer !== watching || !pending) return;
    const seen = entry.intersectionRatio >= 0.95;
    $('jump').hidden = seen;
    if (seen) observer.disconnect();
  }, { threshold: 0.95 });
  watching.observe($('code'));
}

function showApp(app) {
  // Missing metadata from an older door isn't a definite "no download".
  const ready = !!(app?.least && typeof app.arch === 'string' && app.arch && app.size > 0);
  $('get').hidden = !ready;
  $('make').hidden = app !== null;
  $('unknown').hidden = ready || app === null;
  if (!ready) return;
  const chip = app.arch === 'arm64' ? 'Apple silicon' : app.arch.includes('arm64') ? 'any Mac' : 'Intel';
  const day = new Date(app.built || NaN); // a date alone is midnight in UTC
  $('about').textContent = 'macOS ' + app.least + ' or later, ' + chip + ', ' +
    Math.max(app.size / 1048576, 0.1).toFixed(1) + ' MB' + (isNaN(day) ? '' : ', built on ' +
    day.toLocaleDateString('en', { day: 'numeric', month: 'long', timeZone: 'UTC' }));
  $('unsigned').hidden = app.signed;
}

let showing;
function guide(mac) {
  showing = mac.id;
  $('which').textContent = mac.id.slice(-6) + ' · ' + mac.name;
  $('guide').hidden = false;
}

function showMacs(macs, approved) {
  const setup = $('setup');
  const summary = setup.querySelector('summary');
  if (!macs.length || setup.hidden) setup.open = !macs.length;
  summary.hidden = !macs.length;
  setup.hidden = false;
  $('keep').hidden = !macs.length;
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
      const show = row.querySelector('.show');
      show.setAttribute('aria-label', 'Show a window from ' + label);
      show.onclick = () => {
        $('paired').replaceChildren();
        guide(mac);
        $('window-title').focus();
      };
      const remove = row.querySelector('.unpair');
      remove.setAttribute('aria-label', 'Unpair ' + label);
      remove.onclick = () => {
        if (confirm('Unpair ' + label + '?\nThis disconnects the Mac. You’ll need to pair it again.')) {
          update('remove', mac.id);
        }
      };
      $('macs').append(row);
      if (!added || mac.id === approved) added = mac;
    }
    row.querySelector('.replace').hidden = $('get').hidden || !(mac.outdated || mac.outdated === null);
    const status = row.querySelector('.status');
    status.classList.toggle('live', mac.connected);
    status.textContent = (mac.connected ? 'Connected' : 'Offline') +
      (mac.outdated === null ? ', its app may be older' : mac.outdated ? ', a newer app is ready' : '');
    rows.delete(mac.id);
  }
  for (const row of rows.values()) row.remove();
  if (!macs.some(mac => mac.id === showing)) {
    $('guide').hidden = true;
    $('paired').replaceChildren();
  }
  if (added && updating) {
    const name = document.createElement('bdi');
    name.textContent = added.name;
    $('paired').replaceChildren(name, ' paired. Mac ID ' + added.id.slice(-6) + '.');
    guide(added);
    if (approved) {
      $('window-title').focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
    if (approved || !setup.contains(document.activeElement)) setup.open = false;
  }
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
    showMacs(state.macs, action === 'approve' ? id : null);
    $('refresh').hidden = !state.page || state.page === document.documentElement.dataset.page;
    $('notice').hidden = true;
  } catch (error) {
    if (current !== request) return;
    showRequest(null);
    $('macs').replaceChildren();
    $('keep').hidden = true;
    $('guide').hidden = true;
    $('setup').hidden = true;
    showing = null;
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
      $('checking').hidden = true;
      sending = false;
      request = null;
      for (const button of document.querySelectorAll('button')) button.disabled = false;
      timer = setTimeout(update, 3000);
    }
  }
}

start();
