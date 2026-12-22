// Executable design example. All identities, grants and data are local fixtures.
// A real compositor or broker must own this state. A browser cannot enforce it.
const Workspace = (() => {
  'use strict';

  function create() {
    const people = new Map([
      ['jo', { name: 'Jo', kind: 'human' }],
      ['bea', { name: 'Bea', kind: 'human' }],
      ['kai', { name: 'Kai', kind: 'human' }],
      ['pip', { name: 'Pip', kind: 'agent' }]
    ]);
    const project = {
      owner: 'jo', personal: false, members: new Set(['group:team']),
      arrangers: new Set(), blocked: new Set(), order: ['list', 'mac', 'note']
    };
    const state = {
      grants: new Map(), locked: false, people,
      sessions: new Map([...people.keys()].map(id => [id, { person: id, active: true }])),
      groups: new Map([['team', new Set(['bea', 'kai'])], ['editors', new Set(['kai'])]]),
      spaces: new Map([['studio', project]]),
      objects: new Map([
        ['list', { owner: 'jo', space: 'studio', title: 'Opening checklist', kind: 'checklist',
          audience: 'members', editors: new Set(['group:editors']), blocked: new Set(),
          items: [{ text: 'Confirm the venue', done: true }, { text: 'Print the field guides', done: false },
            { text: 'Pack the welcome kits', done: false }, { text: 'Walk the route', done: false }] }],
        ['note', { owner: 'jo', space: 'studio', title: 'Speaker notes', kind: 'note',
          audience: 'private', readers: new Set(), body: 'Ask Val to lead the sunset walk. Keep the surprise guest off the printed schedule.',
          editors: new Set(), blocked: new Set() }],
        ['mac', { owner: 'jo', space: 'studio', title: 'Field day', kind: 'remote',
          audience: 'members', source: 'mac', generation: 1, editors: new Set(), blocked: new Set() }]
      ]),
      sources: new Map([['mac', { owner: 'jo', generation: 1, capture: true, control: false, supportsControl: false }]]),
      task: { agent: 'pip', sponsor: 'jo', space: 'studio', object: 'list', active: true,
        expires: Infinity, actions: new Set(['discover', 'view', 'interact']) }
    };
    for (const [id, person] of people) {
      if (person.kind !== 'human') continue;
      const space = 'home-' + id;
      const key = 'list-' + id;
      state.spaces.set(space, { personal: true, owner: id, order: [key] });
      state.objects.set(key, { space, owner: id, title: 'My checklist', kind: 'checklist',
        audience: 'private', editors: new Set(), blocked: new Set(),
        items: [{ text: 'Plan my morning', done: false }] });
    }
    return state;
  }

  function matches(state, subjects, person) {
    return subjects.has(person) || [...subjects].some(group =>
      group.startsWith('group:') && state.groups.get(group.slice(6))?.has(person));
  }

  function principal(state, session) {
    const s = state.sessions.get(session);
    return !state.locked && s?.active && state.people.has(s.person) && !s.person.startsWith('group:') ? s.person : null;
  }

  function member(state, person, space) {
    if (!space || state.people.get(person)?.kind !== 'human') return false;
    if (space.personal) return space.owner === person;
    return !matches(state, space.blocked, person) &&
      (person === space.owner || matches(state, space.members, person));
  }

  function taskValid(state, person, space, now) {
    const t = state.task;
    const item = state.objects.get(t?.object);
    return !!t && t.active && t.agent === person && state.people.get(person)?.kind === 'agent' &&
      now < t.expires && t.space === space && item?.space === space &&
      !state.spaces.get(space)?.personal && member(state, t.sponsor, state.spaces.get(space)) &&
      !matches(state, state.spaces.get(space).blocked, person) && !matches(state, item.blocked, person) &&
      item.owner === t.sponsor && !item.source;
  }

  function desktop(state, session, space, action, now = Date.now()) {
    const actor = principal(state, session);
    const desk = state.spaces.get(space);
    if (!actor || !desk) return false;
    if (state.people.get(actor).kind === 'agent') {
      return action === 'enter' && taskValid(state, actor, space, now) &&
        state.task.actions.has('discover') && state.task.actions.has('view');
    }
    if (!member(state, actor, desk)) return false;
    if (action === 'enter') return true;
    if (action === 'arrange') return actor === desk.owner || matches(state, desk.arrangers, actor);
    if (action === 'launch' || action === 'admin') return actor === desk.owner;
    return false;
  }

  // Binding the actor to a session is distinct from her current desktop.
  // No call infers a participant from a visible label, window title or colour.
  function can(state, session, space, key, action, now = Date.now()) {
    if (!desktop(state, session, space, 'enter', now)) return false;
    const desk = state.spaces.get(space);
    const item = state.objects.get(key);
    if (!item || item.space !== space || !desk.order.includes(key)) return false;
    const person = principal(state, session);
    if (matches(state, item.blocked, person)) return false;
    let actor = person;
    if (state.people.get(person).kind === 'agent') {
      const task = state.task;
      if (key !== task.object || !task.actions.has(action) ||
          !['discover', 'view', 'interact'].includes(action)) return false;
      actor = task.sponsor;
      if (matches(state, item.blocked, actor)) return false;
    }
    const own = actor === item.owner;
    const source = item.source && state.sources.get(item.source);
    if (item.kind === 'remote' && (!source?.capture || source.owner !== item.owner ||
        source.generation !== item.generation)) return false;
    const view = own || item.audience === 'members' || (!!item.readers && matches(state, item.readers, actor));
    if (action === 'discover') return view || item.audience === 'placeholder';
    if (!view) return false;
    switch (action) {
      case 'view': return true;
      case 'interact':
        if (item.kind === 'remote' && !(source.supportsControl && source.control)) return false;
        return own || matches(state, item.editors, actor);
      case 'move': return desktop(state, session, space, 'arrange', now);
      case 'remove': return own; // Remove the placement only.
      case 'share': return own && !desk.personal;
      default: return false;
    }
  }

  // Return only what the selected audience may receive. Never send a blurred
  // title, actual bounds, source information or a target handle as a placeholder.
  function project(state, session, space, now = Date.now()) {
    if (!desktop(state, session, space, 'enter', now)) return null;
    const result = [];
    let boxes = 0;
    for (const key of state.spaces.get(space).order) {
      const allowed = action => can(state, session, space, key, action, now);
      if (!allowed('discover')) continue;
      if (!allowed('view')) {
        boxes++;
        continue;
      }
      const item = state.objects.get(key);
      const row = { key, kind: item.kind, title: item.title, interact: allowed('interact'), move: allowed('move') };
      if (item.kind === 'checklist') row.items = item.items.map(i => ({ text: i.text, done: i.done }));
      if (item.kind === 'note') row.body = item.body;
      result.push(row);
    }
    for (let i = 0; i < boxes; i++) result.push({ kind: 'placeholder' });
    return result;
  }

  // Short fixture controls. In a real deployment the capture switch lives at
  // the source and agent grants are expiring tasks with unique credentials.
  function configure(state, session, setting, value) {
    if (!desktop(state, session, 'studio', 'admin')) return false;
    const desk = state.spaces.get('studio');
    function set(group, key, enabled = value) {
      if (enabled) group.add(key);
      else group.delete(key);
    }
    if (setting === 'note') {
      if (!can(state, session, 'studio', 'note', 'share') ||
          !['private', 'placeholder', 'members'].includes(value)) return false;
      state.objects.get('note').audience = value;
    } else if (setting === 'beaNote' || setting === 'read') {
      // Keep the original boolean read setting for portable scenario files.
      if (setting === 'read') {
        if (typeof value !== 'boolean') return false;
        value = value ? 'shown' : 'none';
      }
      if (!['none', 'shown', 'use'].includes(value) || !member(state, 'bea', desk) ||
          !can(state, session, 'studio', 'note', 'share')) return false;
      const note = state.objects.get('note');
      set(note.readers, 'bea', value !== 'none');
      set(note.editors, 'bea', value === 'use');
    } else {
      if (typeof value !== 'boolean') return false;
      switch (setting) {
        case 'access':
          set(state.groups.get('team'), 'bea');
          if (!value) {
            for (const item of state.objects.values()) {
              if (item.space !== 'studio') continue;
              item.readers?.delete('bea');
              item.editors.delete('bea');
            }
          }
          break;
        case 'arrange': set(desk.arrangers, 'group:team'); break;
        case 'edit': set(state.groups.get('editors'), 'kai'); break;
        case 'agent':
          if (!can(state, session, 'studio', 'list', 'share')) return false;
          state.task.active = value;
          break;
        case 'capture': {
          const source = state.sources.get('mac');
          if (principal(state, session) !== source.owner) return false;
          source.capture = value;
          source.control = false;
          break;
        }
        default: return false;
      }
    }
    invalidate(state);
    return true;
  }

  // A move depends only on the order the person can see. Content edits
  // depend on the version of one object. Neither depends on hidden activity.
  function visibleOrder(state, session, space, now) {
    return JSON.stringify(state.spaces.get(space).order.filter(key =>
      can(state, session, space, key, 'view', now)));
  }

  function valid(state, grant, now) {
    const { session, person, space, key, action, order } = grant;
    return person === principal(state, session) && can(state, session, space, key, action, now) &&
      (action !== 'move' || order === visibleOrder(state, session, space, now));
  }

  // Only the dispatcher holds these tokens. Retire a revoked grant even if
  // the same right is later restored. One token per active scope in this lab.
  function invalidate(state, now = Date.now()) {
    for (const [id, grant] of state.grants) {
      if (!valid(state, grant, now)) state.grants.delete(id);
    }
  }

  function queue(state, session, space, key, action, now = Date.now()) {
    if (!can(state, session, space, key, action, now)) return null;
    const person = principal(state, session);
    const id = JSON.stringify([session, person, space, key, action]);
    let grant = state.grants.get(id);
    if (!grant || !valid(state, grant, now)) {
      const order = action === 'move' ? visibleOrder(state, session, space, now) : null;
      grant = Object.freeze({ id, session, person, space, key, action, order });
      state.grants.set(id, grant);
    }
    const version = state.objects.get(key).version ?? 0;
    return Object.freeze({ grant, version });
  }

  function current(state, ticket, now = Date.now()) {
    const grant = ticket?.grant;
    if (!grant || state.grants.get(grant.id) !== grant || !valid(state, grant, now)) return false;
    return !['view', 'interact'].includes(grant.action) ||
      ticket.version === (state.objects.get(grant.key).version ?? 0);
  }

  function act(state, ticket, op, arg) {
    if (!current(state, ticket)) return false;
    const { key, action, space, session } = ticket.grant;
    const item = state.objects.get(key);
    if (op === 'earlier' && action === 'move') {
      const order = state.spaces.get(space).order;
      const i = order.indexOf(key);
      let j = i - 1;
      while (j >= 0 && !can(state, session, space, order[j], 'view')) j--;
      if (j < 0) return false;
      [order[i], order[j]] = [order[j], order[i]];
    } else if (action === 'interact' && item.kind === 'note' && op === 'write' &&
               typeof arg === 'string' && arg.trim() && arg.length <= 500) {
      item.body = arg.trim();
    } else if (action === 'interact' && item.kind === 'checklist') {
      if (op === 'toggle' && Number.isInteger(arg) && arg >= 0 && arg < item.items.length) {
        item.items[arg].done = !item.items[arg].done;
      } else if (op === 'add' && typeof arg === 'string' && arg.trim() &&
                 arg.length <= 100 && item.items.length < 24) {
        item.items.push({ text: arg.trim(), done: false });
      } else return false;
    } else return false;
    if (action === 'move') invalidate(state);
    else item.version = (item.version ?? 0) + 1;
    return true;
  }

  return { create, desktop, can, project, configure, queue, current, act };
})();
if (typeof module !== 'undefined') module.exports = Workspace;
