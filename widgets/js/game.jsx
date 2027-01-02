/*
 * What all games have in common: who plays, in which colour and where they point, coming in
 * with a press, going and coming back, the countdown, turns, time, points, the end and who
 * has won how often. A game says only what its rules are and what its field looks like.
 *
 * It is read for a widget that has a <Game> in it, after prelude.js, and has no more rights
 * than that. API.md says how it is used.
 */
(inside) => {
"use strict";
const { native, hook, part, around, ears, holding, later, never, meta, sample, still } = inside;

const HEAD = 46;          // points: the line with everybody in it
const GATHER = 7;         // seconds for others to come in, once a round can begin
const IDLE = 60000;       // nobody has moved for so long: it waits for them
const EVENING = 10 * 3600000; // who has won how often is counted anew after such a while without a game
const BOTS = ["Pixel", "Biscuit", "Comet", "Pepper", "Waffle", "Ziggy", "Noodle", "Pickle"];
const COLORS = ["#4299ff", "#ff9429", "#4dd173", "#f561ad", "#a87aff", "#fad638", "#40d6db", "#f5544f"];
const ARROWS = { ArrowLeft: [-1, 0], a: [-1, 0], ArrowRight: [1, 0], d: [1, 0], ArrowUp: [0, -1], w: [0, -1], ArrowDown: [0, 1], s: [0, 1] };

/* ---- colours ---- */

const rgb = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
const mix = (a, b, k) => { const x = rgb(a), y = rgb(b); return "#" + x.map((v, i) => Math.round(v + (y[i] - v) * k).toString(16).padStart(2, "0")).join(""); };
/* How different two look to an eye (in OKLab: about 1 from black to white). */
function lab(c) {
	const [r, g, b] = rgb(c).map((v) => Math.pow(v / 255, 2.2));
	const l = Math.cbrt(0.4122 * r + 0.5363 * g + 0.0514 * b), m = Math.cbrt(0.2119 * r + 0.6807 * g + 0.1074 * b), s = Math.cbrt(0.0883 * r + 0.2817 * g + 0.6299 * b);
	return [0.2105 * l + 0.7936 * m - 0.0041 * s, 1.978 * l - 2.4286 * m + 0.4506 * s, 0.0259 * l + 0.7828 * m - 0.8087 * s];
}
const far = (a, b) => { const x = lab(a), y = lab(b); return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]); };
function colorFor(color, used, least = 0.11) { // theirs, or one that is still like it
	const free = (c) => used.every((u) => far(u, c) >= least);
	return [color, mix(color, "#ffffff", 0.55), mix(color, "#000000", 0.4), ...COLORS].find(free) ?? color;
}

const clamp = (v, low, high) => Math.min(Math.max(v, low), high);
const clock = (s) => { s = Math.ceil(s); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
const list = (names) => (names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " and " + names[names.length - 1]);
const several = (n, one, many) => `${format.number(n)} ${n === 1 ? one : many}`;

/* ---- a game ---- */

const initial = (name) => (Array.from(name.trim())[0] ?? "?").toUpperCase();
/* One letter for each of them; and where others begin with the same one, the first that only they have there as well. */
function signOf(p, all) {
	const letters = (o) => Array.from(o.name.trim()), mine = letters(p), same = all.filter((o) => o !== p && initial(o.name) === initial(p.name)).map(letters);
	if (!same.length) return initial(p.name);
	const at = mine.findIndex((x, i) => i > 0 && x.trim() && same.every((o) => o[i]?.toLowerCase() !== x.toLowerCase()));
	return initial(p.name) + (mine[at > 0 ? at : 1]?.trim() ?? "").toLowerCase();
}

/* What they are called in a game: two with the same name are to be told apart. */
function calledIn(name, others) {
	const taken = others.map((o) => o.name.trim().toLowerCase());
	let n = 1, out = name;
	while (taken.includes(out.trim().toLowerCase())) out = `${name} ${++n}`;
	return out;
}

function engine() {
	let rules = null, ins = [], queue = [], dealt = false, outcome = null, startsAt = 0, count = 0, ticking = 0;
	let waits = [], outs = [], effects = [], until = 0, idle = native.now(), paused = false, began = 0, seen = "", hint = null, arm = null, thinks = null, asks = null, keptAt = 0, placed = false, cameAt = 0, spot = [0.5, 0.5], writes = null;
	let area = { w: 480, h: 480 }, view = {}, repaint = 0, mark = "";
	const icons = new Map(), hand = new Map(); // (the second: what is known of a player's pointer from the last time)

	const g = { phase: "lobby", players: [], turn: null, w: 480, h: 480, round: 0, points: 0, time: 0, clock: 0, now: native.now() };
	const limits = () => { const [a, b] = [].concat(rules.players ?? [1, 8]); return [Math.max(a, 1), Math.max(b ?? a, a, 1)]; };
	const machines = () => (!rules.bot ? 0 : rules.bots === true ? limits()[0] : Math.min(Number(rules.bots) || 0, limits()[1]));
	const kept = () => !!(rules.turns || rules.open);
	const of = (by) => (by ? g.players.find((p) => p.id === by.id && !p.bot) ?? null : null);
	const handOf = (p) => { let k = hand.get(p); if (!k) hand.set(p, (k = {})); return k; };

	const call = (p, name) => { p.said = name; p.name = calledIn(name, g.players.filter((o) => o !== p)); };
	const player = (by, bot) => ({ who: by.who, id: bot ? 0 : by.id, name: calledIn(by.name, g.players), said: by.name, color: by.color, ink: "#000000", seat: 0, points: 0, bot: !!bot, agent: !!by.agent, away: false, auto: false, out: false, backIn: 0,
		at: { x: g.w / 2, y: g.h / 2 }, down: false, way: { x: 0, y: 0 } });

	function paint(p, others) {
		const used = others.map((o) => o.color);
		/* (The computer has the quiet ones, and of these what is least like anybody's.) */
		const quiet = COLORS.map((c) => mix(c, "#8b92a3", 0.45)), apart = (c) => Math.min(...used.map((u) => far(u, c)), 1);
		p.color = p.bot ? quiet.reduce((a, b) => (apart(b) > apart(a) + 1e-6 ? b : a)) : colorFor(p.color, used);
		p.ink = far(p.color, "#000000") > 0.62 ? "#14171f" : "#ffffff";
	}
	function bot() {
		const taken = g.players.map((p) => p.name), name = BOTS.map((_, i) => BOTS[(i + g.round) % BOTS.length]).find((n) => !taken.includes(n)) ?? "Robot";
		return player({ who: "", name, color: COLORS[0] }, true);
	}
	function seat(p) {
		const taken = g.players.map((o) => o.seat);
		p.seat = 0;
		while (taken.includes(p.seat)) p.seat++;
		paint(p, g.players);
		g.players.push(p);
		g.players.sort((a, b) => a.seat - b.seat);
	}

	/* The field as it is when a round begins, with everybody in their place. */
	function deal(people) {
		for (const k of Object.keys(g)) if (!ours.has(k)) delete g[k];
		const size = typeof rules.field === "function" ? rules.field(area.w, area.h) : rules.field;
		if (Array.isArray(size)) [g.w, g.h] = size;
		else { // (as much of it for everybody, whatever shape the widget has)
			const side = Number(size) || 480, k = Math.sqrt(clamp(area.w / area.h, 0.4, 2.5));
			g.w = Math.round(side * k);
			g.h = Math.round(side / k);
		}
		hand.clear();
		g.players = [];
		g.points = g.clock = 0;
		g.time = rules.time ?? 0;
		g.turn = null;
		outs = [];
		effects = [];
		for (const by of people) seat(player(by));
		if (!rules.open) while (g.players.length < Math.max(limits()[0], machines())) seat(bot());
		place();
		rules.start?.(g);
		if (rules.join) for (const p of [...g.players]) rules.join(g, p);
		if (rules.turns && !g.turn) g.turn = g.players[Math.max(g.round - 1, 0) % g.players.length];
		repaint++;
		dealt = true;
	}
	function place() { // how it lies in the widget
		const edge = Array.isArray(rules.field) || typeof rules.field === "function" ? 12 : 0, k = Math.min((area.w - 2 * edge) / g.w, (area.h - 2 * edge) / g.h);
		view = { k, x: (area.w - g.w * k) / 2, y: (area.h - g.h * k) / 2 };
	}

	/* One person who could play the computer, or waits for somebody: it is for them to say. (Where others can come in during a round, it just begins.) */
	const lone = () => ins.length === 1 && machines() > 1 && !rules.join;
	const enough = () => ins.length >= limits()[0] || (ins.length > 0 && machines() > 0);
	function tick() { // the seconds before it begins
		never(ticking);
		ticking = 0;
		if (!startsAt) return;
		const left = startsAt - native.now();
		if (left <= 10) return begin();
		ticking = later(tick, left % 1000 || 1000);
		native.dirty();
	}
	function begin() {
		startsAt = 0;
		never(ticking);
		ticking = 0;
		if (!enough()) return native.dirty();
		g.round++;
		if (outcome || !dealt || rules.turns || placed) deal(ins); // (`placed`: where nobody points, as they do now)
		outcome = null;
		ins = [];
		began = idle = native.now();
		look(0);
		if (rules.turns) { g.phase = "play"; settle(); } else g.ready();
		native.dirty();
	}
	/* Where the count lies over nobody, and nobody's pointer over it: in the middle, if that is so. (Parts of the field as it is seen.) */
	const big = () => Math.round(Math.min(120, area.w * 0.36, area.h * 0.36));
	function clear() {
		const at = [...native.pointers().flatMap(({ x, y }) => [[x, y - HEAD], [x + 45, y - HEAD + 32]]), ...g.players.filter((p) => p.x !== undefined).map((p) => [view.x + p.x * view.k, view.y + p.y * view.k])], room = ([x, y]) => Math.min(...at.map((t) => Math.hypot(t[0] - x * area.w, t[1] - y * area.h)), 1e9);
		const all = [[0.5, 0.5], [0.5, 0.2], [0.5, 0.8], [0.2, 0.5], [0.8, 0.5], [0.2, 0.2], [0.8, 0.2], [0.2, 0.8], [0.8, 0.8]];
		return room(all[0]) > big() * 0.75 ? all[0] : all.reduce((a, b) => (room(b) > room(a) ? b : a));
	}
	function countdown() {
		if (--count > 0) ticking = later(countdown, 700);
		else {
			g.phase = "play";
			idle = native.now();
			const late = queue;
			if (rules.join) { queue = []; for (const by of late) if (around.has(by.id) && !of(by)) come(by); }
		}
		native.dirty();
	}

	function enter(by) { // somebody presses who is not in yet
		if (ins.length >= limits()[1]) return say(`All places are taken. ${by.name} can watch`, by.color); // (everybody sees it: so never “you”)
		ins.push({ ...by });
		if (!outcome) deal(ins);
		if (ins.length === limits()[1]) return begin();
		const people = ins.length >= limits()[0] && (!rules.turns || limits()[0] > 1);
		cameAt = native.now();
		if (!lone() && (people || (!rules.turns && enough()))) startsAt = Math.max(startsAt, native.now() + (startsAt ? 4 : GATHER) * 1000);
		tick();
		native.dirty();
	}
	const given = (p) => p.away && native.now() - handOf(p).gone > 5000; // (so long their place is kept for them)
	function come(by) { // the same in the middle of a round
		const free = g.players.find((p) => (rules.turns && p.bot) || given(p));
		const [, max] = limits();
		if (rules.turns && free) {
			say(`${by.name} goes on for ${free.name}`, by.color);
			Object.assign(free, { who: by.who, id: by.id, agent: !!by.agent, bot: false, away: false, auto: false, color: by.color });
			call(free, by.name);
			paint(free, g.players.filter((p) => p !== free));
			hand.set(free, { new: true });
			repaint++;
			return free;
		}
		if ((rules.join || rules.open) && (g.players.length < max || g.players.some((p) => p.bot || p.away))) {
			const bots = g.players.filter((p) => p.bot).sort((a, b) => a.points - b.points);
			const leaves = g.players.length >= Math.min(max, Math.max(machines(), 1)) ? bots[0] ?? (g.players.length >= max ? g.players.find((p) => p.away) : null) : null;
			if (leaves) { rules.leave?.(g, leaves); g.players = g.players.filter((p) => p !== leaves); hand.delete(leaves); }
			const p = player(by);
			seat(p);
			rules.join?.(g, p);
			if (p.x !== undefined) g.burst(p.x, p.y, p.color, 18);
			return p;
		}
		if (!queue.some((q) => q.id === by.id)) queue.push({ ...by });
		say(`${rules.open || rules.join ? "All places are taken. " : ""}${by.name} is in for the next round`, by.color);
		return null;
	}

	function say(text, color, ms = 2400, first = false) { // (`first`: also where they are asked something)
		const mine = (hint = { text, color, first });
		later(() => { if (hint === mine) { hint = null; native.dirty(); } }, ms);
		native.dirty();
	}

	/* After anything that the rules have done. */
	function settle() {
		if (g.phase !== "play") return;
		if (outs.length) {
			const now = outs, left = g.players.filter((p) => !p.out || p.backIn);
			outs = [];
			if (rules.together ? !left.length : left.length < Math.min(2, g.players.length)) return g.end(rules.together ? undefined : left[0] ?? (now.length > 1 ? now : undefined));
			if (rules.turns && g.turn?.out) g.next();
		}
		if (!rules.step) g.clock = (native.now() - began) / 1000;
		if (rules.turns && rules.bot && !still()) think();
		/* (What moves by itself is written down now and then, and a turn once it is over.) */
		if (kept() && (rules.step ? native.now() > keptAt + 3000 : !waits.length)) keep();
		tell();
	}
	/* The computer's turn, after a moment. And that of somebody who is away: if two or more wait for it, the computer goes
	 * on for them after a while, and says so before; if it is only one, when that one wants it. (`auto`: so it stays until
	 * they are back.) */
	function think() {
		const p = g.turn, here = g.players.filter((o) => !o.bot && !o.away).length, now = !!p && (p.bot || (p.auto && here > 0)), gone = !!p && p.away && !p.auto, due = now || (gone && here > 1);
		if (!gone || here !== 1) asks = null;
		else if (asks?.p !== p) asks = { p, at: native.now() };
		if (thinks && (!due || thinks.p !== p || thinks.now !== now)) { never(thinks.id); thinks = null; }
		if (!due || thinks || waits.length) return;
		if (now) thinks = { p, now, id: after(Math.max(until - native.now() + 250, 650), () => { thinks = null; if (!waits.length) rules.bot(g, p, 0); }) }; // (what it thought of can have been the end)
		else { thinks = { p, now, at: Math.max(handOf(p).gone + 25000, native.now() + 5000) }; wait(); }
	}
	function wait() { // (its seconds are to be seen)
		const { p, at } = thinks, left = at - native.now();
		native.dirty();
		if (left > 10) { thinks.id = later(wait, left % 1000 || 1000); return; }
		thinks = null;
		goOn(p);
	}
	const plays = (p, gap = " ") => `The computer plays for ${p.name}${gap}until ${p.name} is back`;
	function goOn(p) {
		p.auto = true;
		say(plays(p, "\n"), p.color, 4500);
		settle();
	}
	const after = (ms, fn) => later(() => { g.now = native.now(); fn(); settle(); native.dirty(); native.redraw(); }, ms);
	function dropWaits() {
		for (const id of waits) never(id);
		if (thinks) never(thinks.id);
		waits = [];
		thinks = null;
	}

	/* ---- what is kept: a game with turns goes on tomorrow ---- */

	const OWN = ["at", "down", "way", "id", "away", "ink"];
	function keep() {
		const own = {}, all = part("game", null);
		keptAt = native.now();
		for (const k of Object.keys(g)) if (!ours.has(k)) own[k] = g[k];
		const people = g.players.map((p) => Object.fromEntries(Object.entries(p).filter(([k]) => !OWN.includes(k))));
		const now = { mark, round: g.round, clock: Math.round(g.clock), points: g.points, field: [g.w, g.h], turn: g.turn ? g.turn.seat : null, players: people, own };
		if (JSON.stringify({ ...now, clock: 0 }) !== JSON.stringify({ ...all.value, clock: 0 })) all.set(JSON.parse(JSON.stringify(now)));
	}
	function restore() {
		const was = part("game", null).value;
		if (!was || was.mark !== mark || !Array.isArray(was.players)) return false;
		[g.w, g.h] = was.field;
		place();
		for (const q of was.players) {
			const p = Object.assign(player(q, q.bot), q);
			p.id = 0;
			p.ink = far(p.color, "#000000") > 0.62 ? "#14171f" : "#ffffff";
			p.away = !p.bot;
			handOf(p).gone = native.now();
			g.players.push(p);
		}
		Object.assign(g, was.own, { round: was.round, points: was.points ?? 0, clock: was.clock ?? 0, phase: "play" });
		g.turn = g.players.find((p) => p.seat === was.turn) ?? null;
		began = native.now() - g.clock * 1000;
		dealt = true;
		for (const by of around.values()) back(by);
		return true;
	}

	/* ---- people ---- */

	function back(by) {
		const p = g.players.find((p) => p.away && !p.bot && p.who === by.who);
		if (!p || of(by)) return;
		Object.assign(p, { away: false, auto: false, id: by.id });
		call(p, by.name);
		hand.delete(p);
		look(0);
		if (g.phase === "play") say(`${p.name} is back`, p.color);
		settle();
	}
	const ear = {
		known(by) {
			const p = of(by);
			if (p && p.said !== by.name) { call(p, by.name); native.dirty(); }
			if (p) p.who = by.who;
			for (const q of [...ins, ...queue]) if (q.id === by.id) Object.assign(q, { name: by.name, who: by.who });
			if (!p && g.phase !== "lobby") back(by);
		},
		gone(id) {
			const p = g.phase === "lobby" ? null : g.players.find((p) => p.id === id && !p.bot);
			queue = queue.filter((q) => q.id !== id);
			if (ins.some((q) => q.id === id)) {
				ins = ins.filter((q) => q.id !== id);
				if (!enough()) startsAt = 0;
				if (!outcome) deal(ins);
				native.dirty();
			}
			if (!p) return;
			lift(p, p.at.x, p.at.y, { cancelled: true });
			p.away = true;
			p.id = 0;
			p.way = { x: 0, y: 0 };
			handOf(p).gone = native.now();
			if (rules.open && !p.points) { rules.leave?.(g, p); g.players = g.players.filter((o) => o !== p); }
			settle();
			native.dirty();
		},
	};
	function quit(p) { // they do not want to go on
		if (rules.turns || (rules.bot && !rules.join)) Object.assign(p, rules.bot ? { ...bot(), seat: p.seat, color: p.color, ink: p.ink, points: p.points, at: p.at } : { id: 0, away: true });
		else if (rules.open || (rules.join && (rules.bot || g.players.length > limits()[0]))) { rules.leave?.(g, p); g.players = g.players.filter((o) => o !== p); }
		else { Object.assign(p, { id: 0, away: true }); g.out(p); }
		handOf(p).gone = 0;
		if (!g.players.some((o) => !o.bot && !o.away) && !rules.open) { stop(); return; }
		if (rules.join && rules.bot && !rules.open) while (g.players.length < Math.max(limits()[0], machines())) { // (as when a round begins)
			const b = bot();
			seat(b);
			rules.join(g, b);
		}
		settle();
		native.dirty();
	}
	function stop() { // back to where one comes in
		dropWaits();
		g.phase = "lobby";
		g.round = Math.max(g.round, 0);
		outcome = null;
		paused = false;
		startsAt = 0;
		ins = [];
		if (kept()) part("game", null).set(null);
		if (rules.open) { g.round++; deal([]); g.phase = "play"; began = native.now(); } else deal(ins);
		native.dirty();
	}

	/* Where everybody points, once for each picture. */
	function look(dt) {
		const all = native.pointers();
		g.now = native.now();
		for (const p of g.players) {
			if (p.bot || p.away) continue;
			const k = handOf(p), at = all.find((a) => a.by.id === p.id), keys = holding.get(p.id);
			if (k.key && !keys?.has(k.key)) { k.key = null; lift(p, p.at.x, p.at.y, { button: 0 }); }
			if (at && (at.x !== k.x || at.y !== k.y)) {
				k.x = at.x;
				k.y = at.y;
				p.at.x = clamp((at.x - view.x) / view.k, 0, g.w);
				p.at.y = clamp((at.y - HEAD - view.y) / view.k, 0, g.h);
				idle = g.now;
			}
			let x = 0, y = 0;
			if (keys) for (const key of keys) if (ARROWS[key]) { x += ARROWS[key][0]; y += ARROWS[key][1]; }
			x = Math.sign(x);
			y = Math.sign(y);
			p.way.x = x;
			p.way.y = y;
			if (!x && !y) continue;
			idle = g.now;
			const far = (Math.max(g.w, g.h) * 0.9 * dt) / Math.hypot(x, y);
			p.at.x = clamp(p.at.x + x * far, 0, g.w);
			p.at.y = clamp(p.at.y + y * far, 0, g.h);
		}
	}

	function rested(dt) { // who was out for a while is in it again
		for (const p of g.players) {
			if (!p.backIn || (p.backIn = Math.max(0, p.backIn - dt))) continue;
			p.out = false;
			rules.join?.(g, p);
			if (p.x !== undefined) g.burst(p.x, p.y, p.color, 12);
		}
	}
	function frame(dt) {
		g.now = native.now();
		if (g.phase === "play" && rules.step && !paused) {
			look(dt);
			const here = g.players.some((p) => !p.bot && !p.away);
			if (g.now - idle > (here ? IDLE : 4000)) { paused = true; native.dirty(); }
			g.clock += dt;
			rested(dt);
			if (rules.bot) for (const p of g.players) if (!p.out && (p.bot || (p.away && g.now - handOf(p).gone > 1200))) rules.bot(g, p, dt);
			rules.step(g, dt);
			if (g.phase === "play" && rules.time) {
				g.time = Math.max(0, g.time - dt);
				if (!g.time) { settle(); g.end(best()); }
			}
			settle();
		}
		for (const e of effects) { e.age += dt; e.x += e.vx * dt; e.y += e.vy * dt; e.vy += e.fall * dt; e.turn += e.spin * dt; }
		if (effects.length) effects = effects.filter((e) => e.age < e.life);
		if (!moving()) native.dirty(); // (the loop ends)
	}
	const moving = () => (g.phase === "play" && !!rules.step && !paused) || effects.length > 0 || native.now() < until;
	const best = () => { const most = Math.max(...g.players.map((p) => p.points)); return rules.together ? undefined : g.players.filter((p) => p.points === most); };

	/* Only if the line with everybody in it says something else now. */
	function tell() {
		let now = `${g.phase} ${g.points} ${Math.ceil(g.time)} ${g.turn ? g.turn.seat : ""} `;
		for (const p of g.players) now += `${p.seat}${p.name}${p.color}${p.points}${p.out}${Math.ceil(p.backIn)}${p.away}${p.auto} `;
		if (now !== seen) { seen = now; native.dirty(); }
	}

	/* ---- what somebody does on the field ---- */

	const unit = (e) => [clamp((e.x - view.x) / view.k, 0, g.w), clamp((e.y - view.y) / view.k, 0, g.h)];
	function press(by, x, y, e) {
		idle = g.now = native.now();
		let p = of(by);
		if (paused) { paused = false; native.dirty(); if (p) return; }
		if (g.phase === "lobby") {
			if (outcome && g.now < outcome.at + (rules.turns ? 2000 : 1500)) return;
			if (rules.open) { stop(); come(by); return settle(); }
			if (!ins.some((q) => q.id === by.id)) return enter(by);
			if (lone() && !e.key) return; // (the first press can have been to come closer, on a phone: there is a button for that)
			if (enough()) return begin();
			const more = limits()[0] - ins.length;
			return say(more === 1 ? "One more is needed" : `${more} more are needed`, by.color);
		}
		if (!p && g.phase === "play") p = come(by);
		else if (!p) {
			if (!queue.some((q) => q.id === by.id)) queue.push({ ...by });
			say(`${by.name} is in${rules.join ? ", in a moment" : " for the next round"}`, by.color);
		}
		if (!p) return native.dirty();
		if (rules.turns && handOf(p).new) { handOf(p).new = false; look(0); settle(); return native.dirty(); } // (they have sat down: that was all)
		p.at.x = x;
		p.at.y = y;
		p.down = true;
		if (g.phase !== "play") return;
		act(p, () => rules.press?.(g, p, x, y, e), !!(rules.press || rules.release));
	}
	function lift(p, x, y, e) {
		const was = p.down;
		p.down = false;
		if (was && g.phase === "play" && rules.release) act(p, () => rules.release(g, p, x, y, e), false);
	}
	function act(p, fn, tells) { // (with turns: only if it is theirs)
		if (p.out) return;
		if (rules.turns && g.turn !== p) {
			if (tells && g.turn && (!g.turn.away || g.turn.auto)) say(`It is ${g.turn.name}’s turn${g.turn.said === p.said ? `, not ${p.name}’s` : ""}`, g.turn.color); // (that they are away is there already)
			return;
		}
		if (rules.turns && waits.length) return;
		g.now = native.now(); // (somebody can have pressed long before they let go)
		fn();
		settle();
		native.dirty();
		native.redraw();
	}
	function drag(e) {
		const [x, y] = unit(e), p = of(e.by);
		if (e.phase === "start") return press(e.by, x, y, e);
		if (!p) return;
		const k = handOf(p);
		if (e.phase === "move") {
			if (!rules.step) { p.at.x = x; p.at.y = y; idle = native.now(); if (g.phase === "play") native.redraw(); }
			/* (A slide of some length is a way to go, and so is the next after it.) */
			const from = (k.slide ??= [e.x - e.dx, e.y - e.dy]), dx = e.x - from[0], dy = e.y - from[1];
			if (Math.max(Math.abs(dx), Math.abs(dy)) > 22) {
				k.slide = [e.x, e.y];
				if (rules.way && !rules.release && g.phase === "play") act(p, () => (Math.abs(dx) > Math.abs(dy) ? rules.way(g, p, Math.sign(dx), 0) : rules.way(g, p, 0, Math.sign(dy))), false);
			}
			return;
		}
		k.slide = null;
		lift(p, x, y, e);
	}
	function move(e) {
		const p = e && !rules.step && g.phase === "play" ? of(e.by) : null;
		if (!p) return;
		[p.at.x, p.at.y] = unit(e);
		native.redraw();
	}
	function key(name, e) {
		if (e.repeat || e.ctrl || e.alt) return;
		const p = of(e.by), way = ARROWS[name.length === 1 ? name.toLowerCase() : name];
		if (name === " " || name === "Enter") {
			const at = p?.at ?? { x: g.w / 2, y: g.h / 2 }, was = { by: e.by, key: name, button: 0 };
			press(e.by, at.x, at.y, was);
			if (!p?.down) return;
			if (rules.step) handOf(p).key = name; // (for as long as it is held)
			else lift(p, at.x, at.y, was);
			return;
		}
		if (!way || !p || g.phase !== "play") return;
		idle = native.now();
		if (paused) { paused = false; native.dirty(); }
		if (rules.way) act(p, () => rules.way(g, p, way[0], way[1]), true);
	}

	/* ---- what the rules can call ---- */

	Object.assign(g, {
		by(e) { // (what they do then is up to the rules: a moment later it is seen what has come of it)
			const by = e?.by ?? e;
			if (g.phase !== "play" || !by) return null;
			idle = g.now = native.now();
			let p = of(by), ok = null;
			if (!p && (p = come(by)) && rules.turns) { handOf(p).new = false; p = null; }
			if (p) act(p, () => { ok = p; }, true);
			if (p) later(() => { settle(); native.dirty(); native.redraw(); }, 0);
			return ok;
		},
		next(p) {
			const n = g.players.length, at = g.players.indexOf(g.turn);
			g.turn = p ?? Array.from({ length: n }, (_, i) => g.players[(at + 1 + i) % n]).find((q) => !q.out) ?? g.turn;
			tell();
		},
		out(p, seconds = 0) { // (and then they are in it again)
			if (p.out) return;
			p.out = true;
			p.backIn = seconds;
			outs.push(p);
			tell();
		},
		end(result) {
			if (g.phase !== "play") return;
			const won = typeof result === "string" ? [] : [].concat(result ?? []).filter((p) => p && p.name), people = g.players.filter((p) => !p.bot);
			dropWaits();
			g.now = native.now();
			g.phase = "lobby";
			const alone = g.players.length === 1, all = won.length === g.players.length && !alone;
			outcome = { at: g.now, won: all ? [] : won, text: typeof result === "string" ? result : rules.together || alone ? several(rules.together ? g.points : g.players[0].points, "point", "points") : !won.length || all ? "A draw" : `${list(won.map((p) => p.name))} ${won.length > 1 ? "win" : "wins"}` };
			if (rules.together) {
				const s = part("best", null);
				if (g.points > (s.value?.points ?? 0)) { s.set({ points: g.points, names: people.map((p) => p.name) }); outcome.best = true; }
			} else if (!alone) {
				const s = part("standings", null), fresh = !s.value || Date.now() - s.value.at > EVENING, all = fresh ? {} : { ...s.value.by };
				for (const p of people) all[p.who] = { name: p.name, color: p.color, won: (all[p.who]?.won ?? 0) + (outcome.won.includes(p) ? 1 : 0), played: (all[p.who]?.played ?? 0) + 1 };
				s.set({ at: Date.now(), by: all });
			}
			if (kept()) part("game", null).set(null);
			later(names, reads() + 50);
			if (!sample()) {
				const colors = outcome.won.length ? outcome.won.map((p) => p.color) : outcome.best || typeof result === "string" ? g.players.map((p) => p.color) : [];
				for (let i = 0; i < (colors.length ? 70 : 0); i++) effect({ x: Math.random() * g.w, y: -Math.random() * g.h * 0.5, vx: (Math.random() - 0.5) * 60, vy: 90 + Math.random() * 120, fall: 90, life: 3, spin: (Math.random() - 0.5) * 12, turn: Math.random() * 6, size: 4 + Math.random() * 4, color: i % 4 ? colors[i % colors.length] : "#ffffff", flat: true });
			}
			ins = queue.filter((q) => around.has(q.id)).slice(0, limits()[1]);
			queue = [];
			later(() => native.dirty(), rules.turns ? 1510 : 910);
			if (ins.length && enough()) { startsAt = native.now() + (GATHER + 2) * 1000; tick(); }
			native.dirty();
		},
		ready() {
			count = 3;
			spot = clear();
			g.phase = "ready";
			never(ticking);
			ticking = later(countdown, 700);
			native.dirty();
		},
		/* What is there is kept although something waits: for an end that is shown for a while before it counts. */
		keep() { if (kept()) keep(); },
		later(ms, fn) { const id = after(ms, () => { waits = waits.filter((x) => x !== id); fn(); }); waits.push(id); },
		animate(ms) { until = Math.max(until, native.now() + ms); native.dirty(); },
		repaint() { repaint++; native.dirty(); },
		free(edge = 60, more = []) { // (a name lies below and to the right of each pointer)
			const taken = [...more];
			for (const { x, y } of native.pointers()) for (const d of [0, 45]) taken.push([(x + d - view.x) / view.k, (y + d * 0.7 - HEAD - view.y) / view.k]);
			for (const p of g.players) if (p.x !== undefined && !p.out) taken.push([p.x, p.y]);
			let best = null, most = -1;
			for (let i = 0; i < 24; i++) {
				const x = edge + Math.random() * (g.w - 2 * edge), y = edge + Math.random() * (g.h - 2 * edge), room = Math.min(...taken.map((t) => Math.hypot(t[0] - x, t[1] - y)), 1e9);
				if (room > most) { most = room; best = [x, y]; }
			}
			placed = true;
			return best;
		},
		follow(p, most) {
			const dx = p.at.x - p.x, dy = p.at.y - p.y, d = Math.hypot(dx, dy), k = d > most ? most / d : 1;
			p.x += dx * k;
			p.y += dy * k;
			return [dx * k, dy * k];
		},
		burst(x, y, color, n = 10) {
			for (let i = 0; i < n; i++) { const a = Math.random() * 7, v = 40 + Math.random() * 130; effect({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 0.3 + Math.random() * 0.3, size: 2 + Math.random() * 2.5, color }); }
		},
		float(x, y, text, color) { effect({ x, y, vx: 0, vy: -34, life: 0.9, text: String(text), color }); },
		icon(c, name, x, y, size, color, full) {
			if (!icons.has(name)) icons.set(name, native.icon(name));
			c.save();
			c.translate(x - size / 2, y - size / 2);
			c.scale(size / 24, size / 24);
			c.lineWidth = 2;
			c.lineCap = c.lineJoin = "round";
			c.strokeStyle = c.fillStyle = color;
			if (full) c.fill(icons.get(name));
			c.stroke(icons.get(name));
			c.restore();
		},
		sign: (p) => signOf(p, g.players),
		name(c, p, x, y) {
			if (g.phase === "lobby") return; // (there is enough to read before it)
			writes?.add(p);
			const k = 1 / view.k, half = width(c, p.name, k) / 2 + 6 * k;
			x = clamp(x, half, Math.max(g.w - half, half));
			y = clamp(y, 9 * k, g.h - 9 * k);
			c.save();
			c.font = `600 ${11.5 * k}px sans`;
			c.textAlign = "center";
			c.textBaseline = "middle";
			if (p.bot) { c.fillStyle = "#ffffff/60"; c.fillText(p.name, x, y); } else {
				c.fillStyle = p.color;
				c.beginPath();
				c.roundRect(x - half, y - 8.5 * k, half * 2, 17 * k, 8.5 * k);
				c.fill();
				c.fillStyle = p.ink;
				c.fillText(p.name, x, y + 0.5 * k);
			}
			c.restore();
		},
	});
	const ours = new Set(Object.keys(g));
	const widths = new Map();
	function width(c, text, k) { // (to measure them anew for each picture would take most of its time)
		if (!widths.has(text)) { c.font = `600 ${11.5 * k}px sans`; if (widths.size > 200) widths.clear(); widths.set(text, c.measureText(text).width / k); }
		return widths.get(text) * k;
	}
	function effect(e) {
		if (still() || effects.length > 160) return;
		if (!moving()) native.dirty();
		effects.push({ age: 0, fall: 0, turn: 0, spin: 0, ...e });
	}

	/* ---- what is seen ---- */

	function inField(c, fn, cut = true) {
		c.save();
		c.translate(view.x, view.y);
		c.scale(view.k, view.k);
		c.save();
		if (cut && (view.x > 0.5 || view.y > 0.5)) { c.beginPath(); c.roundRect(0, 0, g.w, g.h, 10 / view.k); c.clip(); }
		fn(c, g);
		c.restore();
		c.restore();
	}
	/* Whose name stands in the field, in the colour of their pointer, does not need it beside that as well.
	 * (qoo leaves it out for as long as they point at this, and never with an agent.) */
	const written = {};
	function write(what, c, fn) {
		writes = written[what] = new Set();
		if (fn) inField(c, fn);
		writes = null;
		names();
	}
	/* (And at the end for a moment, while they see how it has come out: their pointers are right there.) */
	const ranked = () => g.phase === "lobby" && !!outcome && !rules.together && g.players.some((p) => p.points);
	const reads = () => (ranked() ? 8000 : 3000);
	function names() {
		if (!native.named) return;
		const on = (g.phase === "play" || g.phase === "ready") && !paused, end = g.phase === "lobby" && !!outcome && native.now() < outcome.at + reads();
		for (const { by } of native.pointers()) {
			const p = on || end ? of(by) : null;
			native.named(by.id, !!p && (end || (p.color === by.color && (!!written.back?.has(p) || !!written.draw?.has(p)))));
		}
	}
	function drawEffects(c) {
		const k = 1 / view.k;
		for (const e of effects) {
			c.globalAlpha = clamp((e.life - e.age) / Math.min(e.life, 0.4), 0, 1);
			c.fillStyle = e.color;
			if (e.text) { c.font = `700 ${14 * k}px sans`; c.textAlign = "center"; c.textBaseline = "middle"; c.fillText(e.text, e.x, e.y); } else if (e.flat) {
				const w = e.size * k, h = w * (0.35 + Math.abs(Math.sin(e.turn)));
				c.fillRect(e.x - w / 2, e.y - h / 2, w, h);
			} else { c.beginPath(); c.arc(e.x, e.y, e.size * k, 0, 7); c.fill(); }
		}
		c.globalAlpha = 1;
	}

	function use(now, w, h) {
		const first = !rules;
		rules = now;
		const to = { w: Math.max(w, 60), h: Math.max(h - HEAD, 60) };
		const other = to.w !== area.w || to.h !== area.h;
		area = to;
		if (first) {
			const text = String(rules.start) + String(rules.join) + String(rules.field);
			let sum = 7;
			for (let i = 0; i < text.length; i++) sum = (sum * 31 + text.charCodeAt(i)) | 0;
			mark = sum.toString(36); // (what was kept by other rules is no use to these)
			if (sample()?.players) return show(sample());
			if (kept() && !sample() && restore()) return settle();
			deal([]);
			if (rules.open) { g.round = 1; g.phase = "play"; began = native.now(); }
		} else if (other) {
			if (g.phase === "lobby" && !outcome) deal(ins);
			else place();
			repaint++;
		}
	}
	/* A picture of it: it plays by itself for a while, always the same way. */
	function show(s) {
		let seed = 11;
		Math.random = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
		g.round = 1;
		const all = rules;
		rules = { ...rules, bots: 0 }; // (everybody in it is somebody)
		deal(s.players.map((p, i) => ({ id: i + 1, who: "s" + i, color: COLORS[i], ...p })));
		rules = all;
		g.phase = "play";
		const now = waits, { later } = g;
		g.later = (ms, fn) => { if (g.phase === "play") fn(); }; // (nobody waits for it)
		for (let i = 0; i < (s.run ?? 0) * (rules.turns ? 1 : 30) && g.phase === "play"; i++) {
			if (rules.turns) rules.bot?.(g, g.turn, 0);
			else { rested(1 / 30); for (const p of g.players) if (!p.out) rules.bot?.(g, p, 1 / 30); rules.step?.(g, 1 / 30); g.time = Math.max(0, g.time - 1 / 30); }
		}
		dropWaits();
		waits = now;
		until = 0;
		g.later = later;
		s.players.forEach((p, i) => { if (p.points !== undefined && g.players[i]) g.players[i].points = p.points; });
		g.now = native.now() + 1e6; // (whatever was on its way has come there)
	}

	const e = {
		g, ear, use, frame, moving, drag, move, key, inField, write, names, drawEffects, quit, stop, ranked, get spot() { return spot; }, get big() { return big(); },
		get rules() { return rules; }, get view() { return view; }, get ins() { return ins; }, get outcome() { return outcome; }, get count() { return count; }, get paused() { return paused; },
		get hint() { return hint; }, get repaint() { return repaint; }, get startsIn() { return startsAt ? Math.max(1, Math.ceil((startsAt - native.now()) / 1000 - 0.05)) : 0; },
		get shown() { return !outcome || native.now() >= outcome.at + (rules.turns ? 1500 : 900); },
		limits, machines, enough, lone, say, plays,
		get gap() { // whose turn it is and who is away: in how many seconds the computer goes on for them, or that it can
			const p = rules.turns && g.phase === "play" ? g.turn : null;
			return p?.away && !p.auto ? { p, left: thinks?.at ? Math.max(1, Math.ceil((thinks.at - native.now()) / 1000 - 0.05)) : 0, ask: asks?.p === p } : null;
		},
		goOn({ by }) { // for the one who is left to say, and not by a press that was for the field
			if (!asks || e.gap?.p !== asks.p || native.now() < asks.at + 900) return;
			if (of(by)) goOn(asks.p);
			else say(`${g.players.find((o) => !o.bot && !o.away).name} can choose that.` + (given(asks.p) ? `\nPress below to play for ${asks.p.name}` : ""), by.color, 2500, true);
		},
		alone(by) { // the button for that
			if (!ins.some((q) => q.id === by.id)) return enter(by);
			if (native.now() > cameAt + 900) begin(); // (and not by a double press)
		},
		sure(what, by, fn) { // pressed twice: that is meant
			if (arm && arm.what === what && arm.id === by.id) { arm = null; fn(); } else {
				const mine = (arm = { what, id: by.id });
				later(() => { if (arm === mine) { arm = null; native.dirty(); } }, 3000);
			}
			native.dirty();
		},
		armed: (what) => arm?.what === what,
	};
	Object.defineProperty(g, "$", { value: e, enumerable: false });
	return e;
}

function useGame(rules = {}) {
	const s = hook(() => {
		const e = engine();
		ears.add(e.ear);
		return { e, undo() { ears.delete(e.ear); } };
	});
	const { width, height } = useSize(), { e } = s;
	e.use(rules, width, height);
	useKeys(e.key);
	useFrame(e.moving() ? e.frame : null, rules.fps ?? 30);
	return e.g;
}

/* ---- the frame around all of them ---- */


/* A round mark in somebody's colour: their first letter, or what plays there. */
function Mark({ p, size = 22, text, sign = initial(p.name) }) {
	const icon = p.bot ? "cpu" : p.agent ? "bot" : null;
	return <Box w={size} h={size} radius={size / 2} shrink={0} bg={p.color} align="center" justify="center">
		{icon && text === undefined ? <Icon name={icon} size={size * 0.6} color={p.ink ?? "#14171f"} /> : <Text size={size * ((text ?? sign).length > 1 ? 0.48 : 0.52)} weight="bold" color={p.ink ?? "#14171f"} tabular>{text ?? sign}</Text>}
	</Box>;
}

/* (`many`: how there is room for all of them, if they are many: "wide", "close" or "high", with the letter above the number.
 * Who is out for a moment has only an edge there: their seconds would be taken for their points.) */
function Chip({ e, p, full, many, w, points, unit, lead }) {
	const turn = e.g.turn === p && e.g.phase === "play", mine = `leave ${p.seat}`, armed = e.armed(mine), seen = p.auto ? { ...p, bot: true } : p;
	const leave = p.auto ? () => e.say(e.plays(p, "\n"), p.color) : p.bot || p.away ? undefined : (x) => { if (x.by.id === p.id) e.sure(mine, x.by, () => e.quit(p)); };
	const rest = p.out && p.backIn ? Math.ceil(p.backIn) : 0, sign = e.g.sign(p); // (the first: out for so many seconds)
	const tip = rest ? `${p.name} is out for a moment` : p.out ? `${p.name} is out` : p.bot ? `${p.name}, the computer` : p.auto ? e.plays(p) : p.away ? `${p.name} is away` : `${p.name}${p.agent ? ", an agent" : ""}. Press twice to leave`;
	if (many) {
		const high = many === "high", In = high ? Col : Row, small = many === "wide" ? 12 : 10.5;
		return <In h={high ? 31 : 26} w={w} gap={high ? 0 : many === "wide" ? 3 : 2} radius={high ? 9 : 13} shrink={0} bg={rest ? p.color + "/18" : p.color} opacity={p.away && rest ? 0.5 : rest ? 1 : p.auto ? 0.7 : p.out || p.away ? 0.35 : 1} border={turn ? "white" : rest ? p.color + "/60" : undefined} borderW={2} align="center" justify="center" tip={tip} onClick={leave}>
			{lead && <Row left={0} right={0} top={high ? -7 : -10} justify="center"><Icon name="crown" size={high ? 10 : 12} color="#ffd23f" fill /></Row>}
			{p.auto && !points ? <Icon name="cpu" size={15} color={p.ink} /> : <Text size={points ? small : 12.5} weight={points ? "medium" : "bold"} color={rest ? "dim" : p.ink}>{sign}</Text>}
			{points && <Text size={many === "wide" ? 12.5 : 11.5} weight="bold" color={rest ? "dim" : p.ink} tabular>{p.points}{unit}</Text>}
		</In>;
	}
	return <Row h={30} pl={4} pr={full || points ? 10 : 4} gap={6} radius={15} align="center" shrink={0} bg={armed ? "bad" : turn ? p.color : p.color + "/20"} opacity={p.away && rest ? 0.5 : rest ? 1 : p.out ? 0.35 : p.auto ? 0.8 : p.away ? 0.55 : 1} tip={tip} onClick={leave}>
		{lead && <Row left={4} w={22} top={-7} justify="center"><Icon name="crown" size={12} color="#ffd23f" fill /></Row>}
		{rest ? <Box w={22} h={22} radius={11} shrink={0} border={p.color + "/60"} borderW={2} align="center" justify="center"><Text size={11.5} weight="bold" tabular>{rest}</Text></Box> : <Mark p={turn ? { ...seen, color: p.ink, ink: p.color } : seen} sign={sign} />}
		{full && <Text size={13} weight="semibold" lines={1} shrink={1} color={armed ? "white" : rest ? "dim" : turn ? p.ink : "text"}>{armed ? "Leave?" : p.name}</Text>}
		{points && !armed && <Text size={13.5} weight="bold" tabular color={rest ? "dim" : turn ? p.ink : "text"}>{p.points}{unit}</Text>}
	</Row>;
}

/* What is said while they play, and how wide that is in one line. */
const long = (text, size = 13) => Array.from(text).length * size * 0.5, PLAY_ON = 184;
const newsWide = ({ text, color, ask }) => (color ? 17 : 0) + long(text) + (ask ? PLAY_ON + 10 : 0);
const away = ({ p, left, ask }, rules) => ({ p, ask, color: p.color, text: ask ? `${p.name}\nis away` : `${p.name} is away` + (left ? `.\nThe computer plays for ${p.name} in ${left} s` : rules.bot ? "" : `.\nSomebody else can press to go on for ${p.name}`) });
function News({ e, news, room }) {
	const { text, color, ask, p } = news, rest = room - (color ? 17 : 0) - (ask ? PLAY_ON + 10 : 0), most = Math.max(...text.split("\n").map((t) => long(t)));
	const one = long(text) <= rest, words = !ask || most <= rest;
	return <Row gap={ask ? 10 : 8} flex={room < 1e9 ? 1 : undefined} align="center" shrink={1}>
		{words ? <Row gap={8} flex={room < 1e9 ? 1 : undefined} align="center" shrink={1}>{color && <Box w={9} h={9} radius={5} shrink={0} bg={color} />}<Text size={one || (ask ? words : most <= rest * 1.9) ? 13 : 12} weight="medium" color={color ? "text" : "dim"} shrink={1} lines={2} tabular>{one ? text.replace("\n", " ") : text}</Text></Row> : <Mark p={p} />}
		{ask && <Row h={40} w={PLAY_ON} radius={20} align="center" justify="center" shrink={0} bg="text/12" border="text/25" onClick={e.goOn}><Text size={13.5} weight="semibold">Let the computer play on</Text></Row>}
	</Row>;
}

function Head({ e, width, how }) {
	const { g, rules } = e, m = meta();
	if (g.phase === "lobby") {
		const best = part("best", null).value, s = part("standings", null).value;
		const top = s && Date.now() - s.at < EVENING ? Object.values(s.by).filter((x) => x.won).sort((a, b) => b.won - a.won).slice(0, width < 300 ? 1 : width < 420 ? 2 : 4) : [];
		return <Row h={HEAD} px={14} gap={9} align="center">
			<Icon name={m.icon ?? "gamepad-2"} size={18} color="accent" />
			<Text weight="semibold" size={15} lines={1} flex={1}>{m.name ?? "Game"}</Text>
			{rules.together && best && <Row gap={6} align="center" tip={`The best so far: ${list(best.names)}`}><Icon name="trophy" size={15} color="warn" /><Text weight="bold" tabular>{format.number(best.points)}</Text></Row>}
			{top.length > 0 && <Row gap={9} align="center" tip="Rounds won tonight"><Icon name="trophy" size={15} color="warn" />
				{top.map((x) => <Row gap={5} align="center"><Box w={9} h={9} radius={5} bg={x.color} /><Text size={13} color="dim" lines={1} maxW={74}>{x.name}</Text><Text size={13} weight="bold" tabular>{x.won}</Text></Row>)}</Row>}
		</Row>;
	}
	const points = g.players.some((p) => p.points) || (!rules.turns && !rules.together && !rules.open), n = g.players.length, over = rules.turns || rules.open;
	const side = (rules.time ? 50 : 0) + (rules.together ? 60 : 0) + (over ? 34 : 0), room = width - 26 - side;
	/* (With less room the computer's names go first, then all, and then there is a colour and a number.) */
	const wide = (p, full) => 36 + (full ? Math.min(Array.from(p.name).length * 7.6, 110) + 8 : 0) + (points ? 8 + `${p.points}${rules.unit ?? ""}`.length * 8 : 0), sum = (full) => g.players.reduce((a, p) => a + 6 + wide(p, full(p)), 0);
	const named = sum(() => true) <= room ? () => true : sum((p) => !p.bot) <= room ? (p) => !p.bot : () => false, many = n > 2 && sum(() => false) > room;
	/* (Of many at least the first letter, in their colour. Each is as wide as two figures, so that nothing moves with the points.) */
	const figures = points ? Math.max(...g.players.map((p) => String(p.points).length), 2) : 0, all = width - 16 - side, each = Math.floor((all + 3) / Math.max(n, 1)) - 3;
	const more = g.players.some((p) => g.sign(p).length > 1) ? 6 : 0, wide1 = Math.round(24 + figures * 7.6 + more), close = Math.round(18 + figures * 6.9 + more), form = !many ? null : each >= wide1 + 1 ? "wide" : each >= close ? "close" : "high", room1 = (rules.unit ?? "").length * 10, unit = !many || (form === "wide" && each > wide1 + room1) ? rules.unit : undefined, w = form === "wide" ? wide1 + (unit ? room1 : 0) : form === "close" ? close : clamp(each, 16, 26);
	/* (Who leads, whether they are in it at that moment or not.) */
	const most = points && !rules.together && g.players.some((p) => p.points !== g.players[0].points) ? Math.max(...g.players.map((p) => p.points)) : 0;
	const last = rules.time && g.time <= 10;
	/* (What there is to say: beside everybody, or in their place if there is no room. Nothing lies over the field while they play.) */
	const { hint, gap } = e, news = hint && (hint.first || !gap?.ask) ? hint : gap ? away(gap, rules) : rules.open && !n && how ? { text: how } : null;
	const beside = news && newsWide(news) <= room - (many ? n * (w + 4) : n ? sum(named) : long(m.name ?? "") + 30) - 8, alone = news && !beside, again = over && !(alone && width < 340);
	return <Col h={HEAD}>
		<Row flex={1} px={many ? 8 : 10} gap={form === "wide" ? 4 : many ? 3 : 6} align="center">
			{n === 0 && <Icon name={m.icon ?? "gamepad-2"} size={18} color="accent" />}
			{!alone && g.players.map((p) => <Chip key={"p" + p.seat} e={e} p={p} full={named(p)} many={form} w={w} points={points} unit={unit} lead={most > 0 && p.points === most} />)}
			{n === 0 && !alone && <Text weight="semibold" size={14}>{m.name}</Text>}
			{!alone && <Spacer />}
			{news && <News e={e} news={news} room={alone ? width - 20 - (again ? 40 : 0) - (rules.time ? 56 : 0) - (rules.together && n ? 60 : 0) - (n ? 0 : 27) : 1e9} />}
			{rules.together && (n > 0 || !alone) && <Text weight="bold" size={17} tabular color="accent">{format.number(g.points)}</Text>}
			{g.phase === "ready" && (rules.time || !many) && <Text weight="bold" size={20} tabular>{e.count}</Text>}
			{rules.time && g.phase !== "ready" && <Text weight="bold" size={last ? 18 : 15} tabular color={last ? "bad" : "dim"}>{clock(g.time)}</Text>}
			{again && <Button size="sm" kind={e.armed("over") ? "danger" : "quiet"} icon="rotate-ccw" tip={e.armed("over") ? "Press again to start over" : "Start over"} onClick={(x) => e.sure("over", x.by, e.stop)} />}
		</Row>
		<Box h={3} bg={g.turn ? g.turn.color : rules.time ? "text/8" : undefined}>{rules.time && !g.turn && <Box left={0} top={0} h={3} w={(100 * g.time) / rules.time + "%"} bg={last ? "bad" : "accent"} />}</Box>
	</Col>;
}

/* Where one comes in: a place for each, and somebody who presses anywhere sits down in it. */
function Places({ e, width, low, bare }) { // (`bare`: there is room for who is in, and that is all)
	const [min, max] = e.limits(), { ins } = e, free = bare ? 0 : Math.max(0, Math.min(max, Math.max(min, ins.length + 1, 4)) - ins.length);
	const used = [], all = [];
	for (const by of ins) { const color = colorFor(by.color, used); used.push(color); all.push({ ...by, name: calledIn(by.name, all), color, ink: far(color, "#000000") > 0.62 ? "#14171f" : "#ffffff" }); }
	const many = ins.length + free > 4, size = bare ? 24 : low && many ? 34 : width < 420 && many ? 40 : 50;
	if (bare) return <Row gap={4} justify="center">{all.map((p) => <Seat key={"in" + p.id} p={p} size={size} sign={signOf(p, all)} />)}</Row>;
	return <Row gap={low && many ? 4 : 10} wrap justify="center">
		{all.map((p) => <Col key={"in" + p.id} w={size + 16} gap={5} align="center"><Seat p={p} size={size} sign={signOf(p, all)} /><Text size={12} weight="semibold" lines={1} color="white">{p.name}</Text></Col>)}
		{Array.from({ length: free }, (_, i) => <Col key={"free" + i} w={size + 16} gap={5} align="center">
			<Canvas w={size} h={size} draw={(c, { w }) => { c.strokeStyle = "#ffffff/45"; c.lineWidth = 1.6; c.setLineDash([5, 4.4]); c.beginPath(); c.arc(w / 2, w / 2, w / 2 - 1.5, 0, 6.3); c.stroke(); c.setLineDash([]); c.lineWidth = 2; c.lineCap = "round"; c.beginPath(); c.moveTo(w / 2 - 6, w / 2); c.lineTo(w / 2 + 6, w / 2); c.moveTo(w / 2, w / 2 - 6); c.lineTo(w / 2, w / 2 + 6); c.stroke(); }} />
			<Text size={12} color="white/50">{i + ins.length < (e.machines() ? 1 : min) ? "needed" : "free"}</Text>
		</Col>)}
	</Row>;
}
function Seat({ p, size, sign }) { // (it pops up as they come in)
	const [on, setOn] = useState(still() ? 1 : 0), k = useSmooth(on, 260);
	useEffect(() => setOn(1), []);
	const d = size * (0.4 + 0.6 * k);
	return <Box w={size} h={size} shrink={0} align="center" justify="center"><Mark p={p} size={d} sign={sign} /></Box>;
}

function Lobby({ e, how, width, height }) {
	const { g, rules, outcome, ins } = e, m = meta(), n = e.startsIn, [min, max] = e.limits(), low = height < 430;
	const rest = min - ins.length, lone = e.lone();
	const say = !ins.length ? (outcome ? "Press anywhere to play again" : "Press anywhere to join")
		: n ? `Starts in ${n}. Press again to start now`
		: !e.enough() ? (rest === 1 ? "Waiting for one more" : `Waiting for ${rest} more`)
		: lone ? "Somebody else can press now to join" : "Press again to start";
	const won = outcome?.won ?? [], rank = e.ranked() ? [...g.players].sort((a, b) => b.points - a.points) : [];
	const two = rank.length > (low ? 3 : 5), half = two ? Math.ceil(rank.length / 2) : rank.length; // (all of them: in two columns if they are many)
	return <Col bg="#0b0e15/72" align="center" justify="center" p={18} gap={low ? 12 : 18} quiet>
		{outcome ? <Col align="center" gap={10}>
			{won.length > 0 && !(low && two) && <Row gap={6}>{won.map((p) => <Mark p={p} size={low ? 38 : 52} sign={g.sign(p)} />)}</Row>}
			<Text size={low ? 23 : 29} weight="bold" color={won.length === 1 ? won[0].color : "white"} align="center">{outcome.text}</Text>
			{outcome.best && <Text color="warn" weight="semibold">The best so far</Text>}
			{rank.length > 1 && <Row gap={18} w={Math.min(two ? 330 : 230, width - 28)}>{[rank.slice(0, half), rank.slice(half)].map((some) => some.length > 0 && <Col gap={4} flex={1}>
				{some.map((p) => <Row gap={7} align="center"><Box w={9} h={9} radius={5} shrink={0} bg={p.color} /><Text size={13.5} flex={1} lines={1} color="white/85">{p.name}</Text><Text size={13.5} weight="bold" color="white" tabular>{p.points}{rules.unit}</Text></Row>)}</Col>)}</Row>}
		</Col> : <Col align="center" gap={8}>
			{!low && <Icon name={m.icon ?? "gamepad-2"} size={40} color="accent" />}
			<Text size={low ? 23 : 29} weight="bold" color="white" align="center">{m.name}</Text>
			{how && !(lone && height < 340) && <Text size={14} color="white/80" align="center" maxW={330}>{how}</Text>}
		</Col>}
		{!rules.open && <Places e={e} width={width} low={low} bare={low && (two || (width < 280 && ins.length > 4))} />}
		<Text weight="semibold" size={14.5} color={ins.length ? "white" : "accent"} align="center">{say}</Text>
		{lone && <Row h={42} px={20} gap={9} radius={21} align="center" shrink={0} bg="white/14" border="white/25" onClick={(x) => e.alone(x.by)}><Icon name="cpu" size={17} color="white" /><Text size={14.5} weight="semibold" color="white">Play the computer</Text></Row>}
	</Col>;
}

function Game({ of: g, how, back, draw, children }) {
	if (!g?.$) throw new Error("<Game> needs of={game}, with what useGame() gave.");
	const e = g.$, { rules } = e, { width, height } = useSize();
	const pictures = useRef({});
	pictures.current.back = back;
	pictures.current.draw = draw;
	const ground = useCallback((c) => e.write("back", c, (c, g) => pictures.current.back?.(c, g)), [e.repaint, width, height, g.phase === "lobby" && !e.outcome]);
	const live = useCallback((c) => { if (!still()) g.now = native.now(); e.write("draw", c, (c, g) => pictures.current.draw?.(c, g)); if (g.phase !== "lobby" || !e.shown) e.inField(c, e.drawEffects, false); }, []);
	const over = useCallback((c) => e.inField(c, e.drawEffects, false), []);
	useEffect(e.names); // (after each round, too)
	const { hint } = e, lobby = g.phase === "lobby" && e.shown;
	return <Col>
		<Head e={e} width={width} how={how} />
		<Box flex={1} onDrag={e.drag} onMove={rules.step ? undefined : (x) => x && e.move(x)} cursor="default" quiet>
			{g.turn && g.phase === "play" && <Box left={0} right={0} top={0} h={110} bg={[g.turn.color + "/38", g.turn.color + "/0"]} />}
			{back && <Canvas draw={ground} />}
			{draw && <Canvas live draw={live} />}
			{children}
			{g.phase === "ready" && <Box left={e.spot[0] * width - e.big / 2} top={e.spot[1] * (height - HEAD) - e.big / 2} w={e.big} h={e.big} radius={e.big / 2} bg="#0b0e15/60" align="center" justify="center"><Text size={e.big * 0.65} weight="bold" color="white" tabular>{e.count}</Text></Box>}
			{lobby && <Lobby e={e} how={how} width={width} height={height} />}
			{lobby && e.moving() && <Canvas live draw={over} />}
			{e.paused && g.phase === "play" && <Col bg="#0b0e15/72" align="center" justify="center" gap={8}><Icon name="pause" size={36} color="accent" /><Text size="xl" weight="bold" color="white">Paused</Text><Text color="white/80">Press to go on</Text></Col>}
			{hint && g.phase === "lobby" && <Said {...hint} />}
		</Box>
	</Col>;
}
function Said({ text, color }) {
	return <Row left={14} right={14} bottom={14} justify="center"><Row px={14} py={8} gap={8} radius={17} bg="#1d212c/94" align="center" maxW="94%"><Box w={9} h={9} radius={5} shrink={0} bg={color} /><Text size={13} weight="medium" color="white" shrink={1}>{text}</Text></Row></Row>;
}

Object.assign(globalThis, { useGame, Game });
}
