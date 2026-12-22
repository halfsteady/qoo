(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const { create, configure, desktop, can, queue, project, act } = Workspace;
  let state = create(), person = 'jo', space = 'studio', pending = null;
  const roles = { jo: 'Owner', bea: 'Guest', kai: 'Editor', pip: 'Agent' };
  const settings = {
    access: 'Bea is on the team', edit: 'Kai can edit the list',
    arrange: 'Team can rearrange', agent: 'Pip can edit the list',
    capture: 'Mac shares this window'
  };

  function el(tag, text, cls) {
    const e = document.createElement(tag);
    if (text !== undefined) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  }

  function pressed(button, on) { button.setAttribute('aria-pressed', String(on)); }
  function change(setting, value) {
    if (configure(state, 'jo', setting, value)) draw();
  }

  for (const [id, info] of state.people) {
    const button = el('button', undefined, 'person');
    const label = el('span', info.name);
    label.append(el('small', roles[id]));
    const avatar = el('span', info.name[0], 'avatar ' + id);
    avatar.setAttribute('aria-hidden', 'true');
    button.append(avatar, label);
    button.id = id;
    button.onclick = () => {
      person = id;
      space = 'studio';
      draw();
    };
    $('people').append(button);
  }
  for (const [id, text] of Object.entries(settings)) {
    const label = el('label', text, 'switch');
    const input = el('input');
    input.id = id;
    input.type = 'checkbox';
    input.setAttribute('role', 'switch');
    input.onchange = () => change(id, input.checked);
    label.append(input);
    $('switches').append(label);
  }
  const options = document.querySelectorAll('[data-note]');
  for (const button of options) button.onclick = () => change('note', button.dataset.note);
  const extra = document.querySelectorAll('[data-bea]');
  for (const button of extra) button.onclick = () => change('beaNote', button.dataset.bea);
  $('home').onclick = () => { space = 'home-' + person; draw(); };
  $('studio').onclick = () => { space = 'studio'; draw(); };
  $('reset').onclick = () => {
    state = create();
    person = 'jo';
    space = 'studio';
    pending = null;
    $('result').textContent = '';
    draw();
  };
  $('queue').onclick = () => {
    pending = queue(state, 'pip', 'studio', 'list', 'interact');
    $('result').textContent = pending ? 'A change to the first task is waiting.' : 'Pip has no access.';
    draw();
  };
  $('apply').onclick = () => {
    const ok = act(state, pending, 'toggle', 0);
    $('result').textContent = ok ? 'Applied. The first task changed.' :
      'Blocked. The list or Pip’s access changed after the edit was queued.';
    pending = null;
    draw();
  };

  function checklist(card, row) {
    const content = el('div', undefined, 'content');
    const heading = el('div', undefined, 'row');
    const done = row.items.filter(item => item.done).length;
    heading.append(el('h3', row.title), el('small', done + '/' + row.items.length));
    const meter = el('div', undefined, 'progress');
    const bar = el('span');
    bar.style.width = 100 * done / Math.max(1, row.items.length) + '%';
    meter.append(bar);
    content.append(heading, meter);
    const ticket = queue(state, person, space, row.key, 'interact');
    row.items.forEach((item, i) => {
      const label = el('label', undefined, 'entry');
      const box = el('input');
      box.type = 'checkbox';
      box.disabled = !row.interact;
      box.checked = item.done;
      box.onchange = () => {
        act(state, ticket, 'toggle', i);
        draw();
        document.querySelectorAll('.entry input')[i]?.focus({ preventScroll: true });
      };
      label.append(box, el('span', item.text));
      content.append(label);
    });
    if (row.interact && row.items.length < 24) {
      const form = el('form', undefined, 'add');
      const field = el('input');
      field.placeholder = 'Add a task';
      field.setAttribute('aria-label', field.placeholder);
      field.maxLength = 100;
      field.required = true;
      field.autocomplete = 'off';
      form.append(field, el('button', 'Add'));
      form.onsubmit = e => {
        e.preventDefault();
        if (!field.value.trim()) return;
        act(state, ticket, 'add', field.value);
        draw();
        document.querySelector('.add input')?.focus({ preventScroll: true });
      };
      content.append(form);
    }
    card.append(content);
  }

  function paper(card, row) {
    const art = el('div');
    // Fixed illustration for the fictitious document. No remote content.
    art.innerHTML = '<svg class="art" viewBox="0 0 400 156" aria-hidden="true">' +
      '<path fill="#c9e2df" d="M0 0h400v156H0z"/><circle fill="#ffcf70" cx="291" cy="53" r="33"/>' +
      '<path fill="#709d93" d="M0 86 84 34l59 42 48-21 104 56 105-40v85H0z"/>' +
      '<path fill="#286e66" d="m0 77 124 27 97-30 73 24 106-60v118H0z"/>' +
      '<path fill="#edba78" d="M0 131Q158 85 400 117v39H0z"/>' +
      '<path fill="#124a43" d="M0 102q89 6 196 54H0zm400 54H252q88-42 148-68z"/>' +
      '<path fill="#fff4c6" d="M236 156q-58-24-17-35t-36-13q49-3 22 5t-3 19l63 24z"/>' +
      '<path stroke="#245548" stroke-width="2" fill="none" d="M164 33q6-3 10 2 4-6 10-4m9-9q4-2 8 2 4-5 9-3"/></svg>';
    const doc = el('div', undefined, 'paper');
    doc.append(el('small', 'Route guide   /   01'), el('h3', row.title),
      el('p', 'Meet at the north trailhead at 9 AM. Follow the river to the old footbridge.'));
    card.append(art, doc);
  }

  function show(row, earlier) {
    if (row.kind === 'placeholder') {
      const box = el('article', undefined, 'placeholder');
      box.append(el('strong', 'Private window'), el('span', 'Only its presence is shared.'));
      return box;
    }
    const card = el('article', undefined, 'card ' + row.kind);
    const top = el('div', undefined, 'cardheader');
    const label = { note: 'Sticky note', remote: 'Mac · Sample window', checklist: 'Checklist' };
    top.append(el('span', label[row.kind]), el('span', row.interact ? 'Can edit' : 'View only'));
    if (row.move && earlier) {
      const button = el('button', '← Earlier', 'earlier');
      const ticket = queue(state, person, space, row.key, 'move');
      button.setAttribute('aria-label', 'Move ' + row.title + ' earlier');
      button.onclick = () => { act(state, ticket, 'earlier'); draw(); };
      top.append(button);
    }
    card.append(top);
    if (row.kind === 'checklist') checklist(card, row);
    if (row.kind === 'remote') paper(card, row);
    if (row.kind === 'note') {
      const content = el('div', undefined, 'content');
      const title = el('div', undefined, 'row');
      title.append(el('h3', row.title));
      const body = el('p', row.body);
      content.append(title, body);
      if (row.interact) {
        const edit = el('button', 'Edit', 'edit');
        const ticket = queue(state, person, space, row.key, 'interact');
        title.append(edit);
        edit.onclick = () => {
          const field = el('textarea');
          field.value = row.body;
          field.maxLength = 500;
          field.setAttribute('aria-label', 'Note text');
          const save = el('button', 'Save');
          const cancel = el('button', 'Cancel');
          save.onclick = () => {
            if (!field.value.trim()) return field.focus();
            act(state, ticket, 'write', field.value);
            draw();
          };
          cancel.onclick = draw;
          edit.remove();
          body.replaceWith(field);
          content.append(save, cancel);
          field.focus();
        };
      }
      card.append(content);
    }
    return card;
  }

  function draw() {
    const shared = space === 'studio';
    const rows = project(state, person, space);
    const name = state.people.get(person).name;
    const arranger = desktop(state, person, space, 'arrange');
    for (const id of state.people.keys()) pressed($(id), person === id);
    pressed($('home'), !shared);
    pressed($('studio'), shared);
    $('home').disabled = person === 'pip';
    $('canvas').replaceChildren();
    let earlier = false;
    for (const row of rows || []) {
      $('canvas').append(show(row, earlier));
      earlier ||= row.kind !== 'placeholder';
    }
    if (!rows) {
      const empty = el('div', undefined, 'empty');
      empty.append(el('h2', 'Access ended'), el('p', name + ' can no longer open this desktop.'));
      $('canvas').append(empty);
    }
    $('rights').textContent = !rows ? 'No access' : !shared ? 'Personal desktop' :
      person === 'pip' ? 'One widget only' : arranger ? 'Can arrange' : 'Layout locked';
    $('caption').textContent = !rows ? 'No workspace content is included in this preview.' :
      !shared ? 'Only ' + name + ' can use this checklist. Switch back to Shared studio to collaborate.' :
      person === 'pip' ? 'Pip can update this list for one task. No other windows are visible.' :
      name + (rows.some(r => r.kind === 'checklist' && r.interact) ? ' can change the shared checklist.' : ' can read the shared checklist.') +
      (arranger && rows.filter(r => r.key).length > 1 ? ' Use Earlier to reorder windows.' : arranger ? '' : ' Jo controls the layout.');
    if (rows && shared && person === 'jo' && !state.sources.get('mac').capture) {
      $('caption').textContent = 'Mac sharing stopped. The original window stays open.';
    }
    const { audience, readers, editors } = state.objects.get('note');
    for (const button of options) pressed(button, button.dataset.note === audience);
    $('access').checked = state.groups.get('team').has('bea');
    const level = editors.has('bea') ? 'use' : readers.has('bea') ? 'shown' : 'none';
    for (const button of extra) {
      pressed(button, button.dataset.bea === level);
      button.disabled = !$('access').checked;
    }
    // Explain the owner's switches here. Keep grant details out of the participant view.
    let hint;
    if (!desktop(state, 'bea', 'studio', 'enter')) {
      hint = 'Bea is off the team. Rejoining gives her only the team setting.';
    } else if (can(state, 'bea', 'studio', 'note', 'interact')) {
      hint = 'Bea can read and edit this note. Her checklist stays read-only.';
    } else if (can(state, 'bea', 'studio', 'note', 'view')) {
      if (audience === 'members') {
        hint = readers.has('bea')
          ? 'Bea can read through the team and her individual permission. Remove both to hide the note from her.'
          : 'Bea can read through the team setting alone.';
      } else {
        hint = 'Bea can read through her individual permission. ' +
          (audience === 'placeholder' ? 'Kai sees only a box.' : 'The note is hidden from Kai.');
      }
    } else {
      hint = audience === 'placeholder' ? 'Bea and Kai see only an unnamed box.' : 'Only Jo sees the note.';
    }
    if ($('notehint').textContent !== hint) $('notehint').textContent = hint;
    $('edit').checked = state.groups.get('editors').has('kai');
    $('arrange').checked = state.spaces.get('studio').arrangers.has('group:team');
    $('capture').checked = state.sources.get('mac').capture;
    $('agent').checked = state.task.active;
    $('queue').disabled = !!pending || !state.task.active;
    $('apply').disabled = !pending;
  }
  draw();
})();
