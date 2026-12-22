const test = require('node:test');
const assert = require('node:assert/strict');
const { create, desktop, can, project, configure, queue, current, act } = require('./model.js');
const desk = 'studio';
const list = (s, who) => project(s, who, desk)?.find(r => r.key === 'list');
const edit = (s, who) => queue(s, who, desk, 'list', 'interact');

test('two sessions of one participant see one personal list, a namesake does not', () => {
  const s = create();
  s.sessions.set('phone', { person: 'bea', active: true });
  s.people.get('kai').name = 'Bea';
  const t = queue(s, 'phone', 'home-bea', 'list-bea', 'interact');
  assert.ok(act(s, t, 'add', 'Pack the map'));
  assert.deepEqual(project(s, 'phone', 'home-bea'), project(s, 'bea', 'home-bea'));
  assert.equal(project(s, 'bea', 'home-bea')[0].items.at(-1).text, 'Pack the map');
  for (const id of ['kai', 'pip', 'jo', 'missing']) assert.equal(project(s, id, 'home-bea'), null);
  assert.equal(can(s, 'bea', desk, 'list-bea', 'view'), false);
  assert.equal(can(s, 'bea', 'home-bea', 'list-bea', 'share'), false);
});

test('hidden objects disappear from the payload, a box discloses no metadata or target', () => {
  const s = create();
  const before = project(s, 'bea', desk);
  assert.deepEqual(before.map(i => i.key), ['list', 'mac']);
  assert.ok(configure(s, 'jo', 'note', 'placeholder'));
  const box = project(s, 'bea', desk).at(-1);
  assert.deepEqual(box, { kind: 'placeholder' });
  assert.equal(can(s, 'bea', desk, 'note', 'discover'), true);
  for (const action of ['view', 'interact', 'move', 'share', 'remove', 'clipboard', 'unknown']) {
    assert.equal(can(s, 'bea', desk, 'note', action), false);
  }
  const item = s.objects.get('note');
  item.title = 'Very secret';
  item.body = 'Something else';
  assert.deepEqual(project(s, 'bea', desk), [...before, box]);
  assert.equal(project(s, 'jo', desk).at(-1).body, item.body);
});

test('named read exception, team membership and explicit deny', () => {
  const s = create();
  configure(s, 'jo', 'read', true);
  const t = queue(s, 'jo', desk, 'note', 'interact');
  assert.ok(act(s, t, 'write', 'New plan'));
  assert.equal(project(s, 'bea', desk).at(-1).body, 'New plan');
  assert.equal(can(s, 'kai', desk, 'note', 'view'), false);
  assert.equal(can(s, 'bea', desk, 'note', 'interact'), false);
  configure(s, 'jo', 'access', false);
  assert.equal(project(s, 'bea', desk), null);
  configure(s, 'jo', 'access', true);
  configure(s, 'jo', 'note', 'members');
  s.objects.get('note').blocked.add('group:team');
  assert.equal(can(s, 'bea', desk, 'note', 'view'), false);
  assert.equal(can(s, 'kai', desk, 'note', 'discover'), false);
});

test('a pending view lasts until the last reading permission ends', () => {
  for (const individualFirst of [true, false]) {
    const s = create();
    configure(s, 'jo', 'note', 'members');
    configure(s, 'jo', 'read', true);
    const frame = queue(s, 'bea', desk, 'note', 'view');
    assert.ok(frame);
    const removeIndividual = () => configure(s, 'jo', 'read', false);
    const removeTeamRead = () => configure(s, 'jo', 'note', 'placeholder');
    const [first, last] = individualFirst ? [removeIndividual, removeTeamRead] : [removeTeamRead, removeIndividual];
    assert.ok(first());
    assert.ok(current(s, frame));
    assert.equal(can(s, 'kai', desk, 'note', 'view'), individualFirst);
    assert.ok(last());
    assert.equal(current(s, frame), false);
    assert.deepEqual(project(s, 'bea', desk).at(-1), { kind: 'placeholder' });
    configure(s, 'jo', 'read', true);
    assert.equal(current(s, frame), false);
    assert.ok(queue(s, 'bea', desk, 'note', 'view'));
  }
});

test('team removal retires individual rights and rejoining restores only team defaults', () => {
  const s = create();
  assert.ok(configure(s, 'jo', 'beaNote', 'use'));
  const frame = queue(s, 'bea', desk, 'note', 'view');
  const input = queue(s, 'bea', desk, 'note', 'interact');
  assert.ok(frame);
  assert.ok(input);
  configure(s, 'jo', 'access', false);
  assert.equal(project(s, 'bea', desk), null);
  assert.equal(configure(s, 'jo', 'beaNote', 'use'), false);
  configure(s, 'jo', 'access', true);
  assert.equal(can(s, 'bea', desk, 'note', 'discover'), false);
  configure(s, 'jo', 'note', 'members');
  assert.equal(current(s, frame), false);
  assert.ok(queue(s, 'bea', desk, 'note', 'view'));
  assert.equal(can(s, 'bea', desk, 'note', 'interact'), false);
  configure(s, 'jo', 'beaNote', 'use');
  assert.equal(act(s, input, 'write', 'Late edit'), false);
});

test('May use edits only this note and a downgrade cancels pending changes', () => {
  const s = create();
  const write = () => queue(s, 'bea', desk, 'note', 'interact');
  assert.equal(configure(s, 'bea', 'beaNote', 'use'), false);
  assert.equal(configure(s, 'jo', 'beaNote', 'invalid'), false);
  assert.ok(configure(s, 'jo', 'beaNote', 'use'));
  assert.ok(act(s, write(), 'write', 'Revised plan'));
  assert.equal(project(s, 'jo', desk).at(-1).body, 'Revised plan');
  for (const right of ['share', 'remove', 'move']) assert.equal(can(s, 'bea', desk, 'note', right), false);
  const late = write();
  assert.ok(late);
  configure(s, 'jo', 'beaNote', 'shown');
  assert.equal(write(), null);
  assert.equal(project(s, 'bea', desk).at(-1).body, 'Revised plan');
  configure(s, 'jo', 'beaNote', 'use');
  assert.equal(act(s, late, 'write', 'Too late'), false);
});

test('edit, arrange, launch, remove, share and admin are independent', () => {
  const s = create();
  assert.ok(act(s, edit(s, 'kai'), 'toggle', 0));
  assert.equal(list(s, 'bea').items[0].done, false);
  assert.equal(edit(s, 'bea'), null);
  for (const who of ['bea', 'kai', 'pip']) {
    assert.equal(desktop(s, who, desk, 'launch'), false);
    assert.equal(configure(s, who, 'arrange', true), false);
    for (const right of ['move', 'remove', 'share']) assert.equal(can(s, who, desk, 'list', right), false);
  }
  assert.ok(configure(s, 'jo', 'arrange', true));
  assert.ok(act(s, queue(s, 'bea', desk, 'mac', 'move'), 'earlier'));
  assert.equal(project(s, 'jo', desk)[0].key, 'mac');
  assert.equal(edit(s, 'bea'), null);
  assert.equal(can(s, 'pip', desk, 'list', 'move'), false);
  assert.equal(can(s, 'bea', desk, 'mac', 'remove'), false);
  assert.equal(desktop(s, 'kai', 'home-kai', 'launch'), true);
});

test('group removal cancels queued input even after permission returns', () => {
  const s = create();
  const t = edit(s, 'kai');
  configure(s, 'jo', 'edit', false);
  assert.equal(list(s, 'kai').interact, false);
  configure(s, 'jo', 'edit', true);
  assert.equal(act(s, t, 'toggle', 1), false);
  assert.ok(act(s, edit(s, 'kai'), 'toggle', 1));
});

test('a task never inherits the sponsor’s desktop, a group or a stronger grant', () => {
  const s = create();
  s.groups.get('team').add('pip');
  s.task.actions.add('share');
  configure(s, 'jo', 'note', 'members');
  assert.deepEqual(project(s, 'pip', desk).map(o => o.key), ['list']);
  assert.equal(can(s, 'pip', desk, 'list', 'share'), false);
  assert.equal(desktop(s, 'pip', 'home-jo', 'enter'), false);
  const t = edit(s, 'pip');
  assert.ok(t);
  configure(s, 'jo', 'agent', false);
  assert.equal(project(s, 'pip', desk), null);
  assert.equal(act(s, t, 'toggle', 0), false);
  assert.equal(list(s, 'jo').items[0].done, true);
  configure(s, 'jo', 'agent', true);
  s.spaces.get(desk).blocked.add('jo');
  assert.equal(edit(s, 'pip'), null);
});

test('task expiry at delivery cancels a frame without any policy write', () => {
  const s = create();
  s.task.expires = 100;
  const frame = queue(s, 'pip', desk, 'list', 'view', 99);
  assert.ok(current(s, frame, 99));
  assert.equal(current(s, frame, 100), false);
  assert.equal(project(s, 'pip', desk, 101), null);
});

test('capture, source capability and control must all agree', () => {
  const s = create();
  const source = s.sources.get('mac');
  const frame = queue(s, 'bea', desk, 'mac', 'view');
  assert.ok(frame);
  assert.equal(can(s, 'jo', desk, 'mac', 'interact'), false);
  source.control = true;
  assert.equal(can(s, 'jo', desk, 'mac', 'interact'), false);
  source.supportsControl = true;
  assert.equal(can(s, 'jo', desk, 'mac', 'interact'), true);
  assert.equal(can(s, 'kai', desk, 'mac', 'interact'), false);
  configure(s, 'jo', 'capture', false);
  assert.equal(current(s, frame), false);
  assert.equal(can(s, 'jo', desk, 'mac', 'view'), false);
  configure(s, 'jo', 'capture', true);
  assert.equal(source.control, false);
  source.generation++;
  assert.equal(can(s, 'jo', desk, 'mac', 'view'), false);
  assert.equal(can(s, 'bea', desk, 'mac', 'discover'), false);
});

test('lock, session replacement, desktop removal and placement removal stop pending work', () => {
  for (const change of [
    s => { s.locked = true; },
    s => { s.sessions.get('kai').active = false; },
    s => { s.sessions.get('kai').person = 'jo'; },
    s => s.spaces.delete('studio'),
    s => s.spaces.get('studio').order.shift(),
    s => s.objects.delete('list')
  ]) {
    const s = create(), t = edit(s, 'kai');
    assert.ok(t);
    change(s);
    assert.equal(current(s, t), false);
    assert.equal(act(s, t, 'toggle', 0), false);
  }
});

test('returned values are snapshots and cannot mutate shared state', () => {
  const s = create();
  const row = list(s, 'bea');
  row.items[0].text = 'Changed locally';
  row.interact = true;
  assert.equal(list(s, 'jo').items[0].text, 'Confirm the venue');
  assert.equal(act(s, queue(s, 'bea', desk, 'list', 'view'), 'toggle', 0), false);
});

test('bad requests and replayed edits do nothing', () => {
  const s = create(), t = edit(s, 'kai');
  assert.equal(act(s, t, 'toggle', -1), false);
  assert.equal(act(s, t, 'add', ' '), false);
  assert.equal(act(s, t, 'add', 'z'.repeat(101)), false);
  assert.equal(act(s, t, 'earlier'), false);
  assert.equal(configure(s, 'jo', 'note', 'typo'), false);
  assert.equal(can(s, 'jo', desk, 'list', 'typo'), false);
  assert.ok(act(s, t, 'add', 'Ticket'));
  assert.equal(act(s, t, 'add', 'Ticket'), false);
});

test('all 192 reachable combinations preserve the projection and agent limits', () => {
  for (const audience of ['private', 'placeholder', 'members']) {
    for (let mask = 0; mask < 64; mask++) {
      const s = create();
      const level = ['off', 'none', 'shown', 'use'][mask >> 4];
      configure(s, 'jo', 'note', audience);
      if (level === 'off') configure(s, 'jo', 'access', false);
      else assert.ok(configure(s, 'jo', 'beaNote', level));
      const flags = { edit: !!(mask & 1), arrange: !!(mask & 2), agent: !!(mask & 4), capture: !!(mask & 8) };
      for (const [key, value] of Object.entries(flags)) configure(s, 'jo', key, value);
      for (const who of ['jo', 'kai', 'bea', 'pip']) {
        const rows = project(s, who, desk);
        const active = who === 'pip' ? flags.agent : who !== 'bea' || level !== 'off';
        assert.equal(!!rows, active);
        if (!rows) continue;
        assert.equal(rows.find(r => r.key === 'list').interact,
          ['jo', 'pip'].includes(who) || (who === 'kai' && flags.edit));
        assert.equal(rows.some(r => r.key === 'mac'), who !== 'pip' && flags.capture);
        assert.ok(!rows.find(r => r.key === 'mac')?.interact);
        assert.equal(rows.some(r => r.key === 'note'), who !== 'pip' &&
          (who === 'jo' || audience === 'members' || (who === 'bea' && level !== 'none')));
        assert.equal(!!rows.find(r => r.key === 'note')?.interact,
          who === 'jo' || (who === 'bea' && level === 'use'));
        if (who === 'pip') assert.deepEqual(rows.map(r => r.key), ['list']);
        assert.equal(rows.some(r => r.move), who === 'jo' || (who !== 'pip' && flags.arrange));
      }
    }
  }
});

for (const example of require('./scenarios.json')) {
  test('portable scenario • ' + example.case, () => {
    const s = create();
    for (const [setting, value] of Object.entries(example.settings)) {
      assert.ok(configure(s, 'jo', setting, value));
    }
    const rows = project(s, example.session, desk);
    const actual = rows && rows.map(row => {
      if (row.kind === 'placeholder') {
        assert.deepEqual(row, { kind: 'placeholder' });
        return [null, 'placeholder'];
      }
      const shape = [row.key, row.interact ? 'interact' : 'view'];
      if (row.move) shape.push('move');
      return shape;
    });
    assert.deepEqual(actual, example.expected);
  });
}

test('group readers see the note unless blocked, without edit access', () => {
  const s = create(), note = s.objects.get('note');
  note.readers.add('group:team');
  for (const who of ['kai', 'bea']) {
    assert.ok(can(s, who, desk, 'note', 'view'));
    assert.equal(can(s, who, desk, 'note', 'interact'), false);
  }
  note.blocked.add('bea');
  assert.equal(can(s, 'bea', desk, 'note', 'discover'), false);
  assert.equal(can(s, 'pip', desk, 'note', 'view'), false);
});

test('private changes preserve unrelated queued edits, conflicting edits expire', () => {
  const s = create(), kai = edit(s, 'kai'), pip = edit(s, 'pip');
  assert.ok(act(s, queue(s, 'jo', desk, 'note', 'interact'), 'write', 'Private update'));
  configure(s, 'jo', 'read', true);
  configure(s, 'jo', 'edit', true);
  assert.ok(current(s, pip));
  assert.ok(act(s, kai, 'toggle', 0));
  assert.equal(act(s, pip, 'toggle', 0), false);
});

test('placeholder position and queued moves reveal no private reordering', () => {
  const s = create();
  configure(s, 'jo', 'note', 'placeholder');
  configure(s, 'jo', 'arrange', true);
  const before = project(s, 'bea', desk);
  const move = who => queue(s, who, desk, 'mac', 'move');
  const bea = move('bea'), kai = move('kai');
  assert.ok(act(s, queue(s, 'jo', desk, 'note', 'move'), 'earlier'));
  assert.deepEqual(project(s, 'bea', desk), before);
  assert.ok(act(s, bea, 'earlier'));
  assert.equal(current(s, kai), false);
  assert.ok(act(s, queue(s, 'jo', desk, 'list', 'move'), 'earlier'));
  assert.ok(act(s, queue(s, 'jo', desk, 'list', 'move'), 'earlier'));
  assert.equal(current(s, bea), false);
});

test('a restarted source or task cannot revive an old ticket', () => {
  const s = create(), pip = edit(s, 'pip'), frame = queue(s, 'bea', desk, 'mac', 'view');
  configure(s, 'jo', 'agent', false);
  configure(s, 'jo', 'agent', true);
  assert.equal(current(s, pip), false);
  assert.ok(current(s, frame));
  configure(s, 'jo', 'capture', false);
  configure(s, 'jo', 'capture', true);
  assert.equal(current(s, frame), false);
});
