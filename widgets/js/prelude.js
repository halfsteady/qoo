/*
 * What a widget finds when it starts: the elements, the hooks, and what turns a function
 * that returns JSX into a tree of boxes, text and drawings. It is read before the widget
 * is, in the same place, and has no more rights than the widget itself: everything it can
 * do goes through `native`, and what comes of that is decided outside (see hub/).
 *
 * It works as React does, as far as that goes: a component is a function, its state is
 * kept by where it stands (or by its key), and it is called again when that changes. It is
 * all called again, each time: a widget is small, and what does not look different is not
 * drawn again.
 */
(native) => {
"use strict";

const Fragment = Symbol("Fragment");
const h = (type, props, ...kids) =>
	({ $: type, p: props, key: props.key, c: kids.length ? (kids.length === 1 ? kids[0] : kids) : props.children });
const isElement = (x) => x !== null && typeof x === "object" && "$" in x && "p" in x;

/* ---- components and their state ---- */

const stringify = JSON.stringify; // (as it is now, whatever a widget makes of it)
let settings = {}, chosen = {}, saved = {}, sample = null, still = false, size = { width: 300, height: 200 };
let Main = null, meta = {}, top = null, here = null, acting = null;
let effects = [], round = 0;

class Place { // a component, where it stands
	constructor(type) { this.type = type; this.hooks = []; this.kids = new Map(); this.at = 0; this.round = 0; }
}

function leave(place) {
	for (const hook of place.hooks) if (hook.undo) { try { hook.undo(); } catch (e) { native.warn("cleaning up: " + e); } hook.undo = null; }
	for (const kid of place.kids.values()) leave(kid);
}

function hook(make) {
	if (!here) throw new Error("A hook (useState, useStore, …) can only be called in a component, not in a handler or outside of it.");
	const i = here.at++;
	if (i === here.hooks.length) here.hooks.push(make());
	return here.hooks[i];
}

const same = (a, b) => a && b && a.length === b.length && a.every((v, i) => Object.is(v, b[i]));

function useState(first) {
	const s = hook(() => {
		const s = { value: typeof first === "function" ? first() : first };
		s.set = (v) => {
			const next = typeof v === "function" ? v(s.value) : v;
			if (!Object.is(next, s.value)) { s.value = next; native.dirty(); }
		};
		return s;
	});
	return [s.value, s.set];
}
function useReducer(reduce, first, init) {
	const s = hook(() => {
		const s = { value: init ? init(first) : first };
		s.send = (action) => { const next = s.reduce(s.value, action); if (!Object.is(next, s.value)) { s.value = next; native.dirty(); } };
		return s;
	});
	s.reduce = reduce;
	return [s.value, s.send];
}
const useRef = (first) => hook(() => ({ current: first }));
function useMemo(make, deps) {
	const m = hook(() => ({}));
	if (!m.deps || !same(m.deps, deps)) { m.value = make(); m.deps = deps; }
	return m.value;
}
const useCallback = (fn, deps) => useMemo(() => fn, deps);
function useEffect(run, deps) {
	const e = hook(() => ({}));
	if (!e.deps || !deps || !same(e.deps, deps)) { e.deps = deps ?? null; e.run = run; effects.push(e); }
}
const useId = () => hook(() => ({ id: "id" + Math.random().toString(36).slice(2, 9) })).id;
function createContext(value) {
	const c = { value, stack: [] };
	c.Provider = ({ value, children }) => children;
	c.Provider.context = c;
	return c;
}
const useContext = (c) => (c.stack.length ? c.stack[c.stack.length - 1] : c.value);
const memo = (f) => f, forwardRef = (f) => (props) => f(props, null);

/* ---- what is kept ---- */

const parts = new Map(); // what is in the store, by key
const unsaved = new Set(); // (told to the hub a moment later: a drawing changes with every move)
let savedAt = 0;
function save() {
	savedAt = 0;
	for (const key of unsaved) { const v = parts.get(key).value; say({ op: "store", key, value: v === undefined ? null : v }); }
	unsaved.clear();
}
function part(key, first) {
	let s = parts.get(key);
	if (!s) {
		s = { value: Object.hasOwn(saved, key) ? saved[key] : typeof first === "function" ? first() : first };
		s.set = (v, quiet) => {
			const next = typeof v === "function" ? v(s.value) : v;
			if (Object.is(next, s.value)) return;
			s.value = saved[key] = next;
			native.dirty();
			if (quiet !== s) { unsaved.add(key); savedAt ||= native.now() + 250; }
		};
		parts.set(key, s);
	}
	return s;
}
function useStore(key, first) {
	hook(() => ({}));
	if (typeof key !== "string") throw new Error('useStore needs a name first: useStore("items", [])');
	const s = part(key, first);
	return [s.value, s.set];
}

/* ---- time ---- */

let timers = [], timerId = 0, tick = 0, now = new Date();
const UNITS = { second: 1000, minute: 60000, hour: 3600000, day: 86400000 };

function useNow(unit = "minute") {
	hook(() => ({}));
	const ms = UNITS[unit];
	if (!ms) throw new Error(`useNow("${unit}"): it is "second", "minute", "hour" or "day"`);
	if (!tick || ms < tick) tick = ms;
	return now;
}
function later(fn, ms, again, args) {
	const id = ++timerId;
	ms = Math.max(Number(ms) || 0, again ? 16 : 0);
	timers.push({ id, fn, at: native.now() + ms, every: again ? ms : 0, args });
	return id;
}
const setTimeout = (fn, ms, ...args) => later(fn, ms, false, args);
const setInterval = (fn, ms, ...args) => later(fn, ms, true, args);
const clearTimeout = (id) => { timers = timers.filter((t) => t.id !== id); };
const frames = new Map();
function requestAnimationFrame(fn) {
	const id = ++timerId;
	frames.set(id, fn);
	native.frame(true);
	return id;
}
function cancelAnimationFrame(id) {
	frames.delete(id);
}
function useInterval(fn, ms) {
	const r = useRef(fn);
	r.current = fn;
	useEffect(() => {
		if (ms === null || ms === undefined || ms === false) return;
		const id = setInterval(() => r.current(), ms);
		return () => clearTimeout(id);
	}, [ms]);
}
/* A loop for what moves: it ends with the component, or with null for the function. */
function useFrame(fn, fps = 30) {
	const f = hook(() => {
		const f = { id: 0, last: 0, undo() { cancelAnimationFrame(f.id); f.id = 0; } };
		f.go = (t) => {
			f.id = requestAnimationFrame(f.go);
			if (f.last && t - f.last < f.every - 5) return;
			const dt = f.last ? Math.min(t - f.last, 50) / 1000 : f.every / 1000; // (after a while unseen it goes on from where it was)
			f.last = t;
			f.fn(dt);
			native.redraw();
		};
		return f;
	});
	f.fn = fn;
	f.every = 1000 / Math.min(Math.max(Number(fps) || 30, 1), 60);
	if (!fn || still) f.undo();
	else if (!f.id) { f.last = 0; f.id = requestAnimationFrame(f.go); }
}
/* When it wants to be called next, in ms from now. (0: not at all.) */
function next() {
	let at = Infinity;
	for (const t of timers) at = Math.min(at, t.at - native.now());
	if (savedAt) at = Math.min(at, savedAt - native.now());
	if (tick) {
		const t = Date.now(), zone = tick === UNITS.day || tick === UNITS.hour ? new Date(t).getTimezoneOffset() * 60000 : 0;
		at = Math.min(at, tick - ((t - zone) % tick) + 2);
	}
	return at === Infinity ? 0 : Math.max(at, 1);
}
function wake(frame) {
	const t = native.now();
	if (frame) {
		// A callback can cancel a later one. New requests wait for the next picture.
		for (const id of [...frames.keys()]) {
			const fn = frames.get(id);
			if (frames.delete(id)) fn(t);
		}
	}
	if (savedAt && t >= savedAt - 1) save();
	const due = timers.filter((x) => x.at <= t + 1);
	for (const x of due) {
		if (x.every) x.at = Math.max(x.at + x.every, t + 1);
		else clearTimeout(x.id);
		x.fn(...x.args);
	}
	if (tick) {
		const d = new Date(), z = d.getTimezoneOffset() * 60000;
		if (Math.floor((d - z) / tick) !== Math.floor((now - z) / tick)) {
			tick = 0; // The pending render reads the current time and rearms useNow.
			native.dirty(true);
		}
	}
}

/* On its way from one value to another. */
function useSmooth(value, ms = 380) {
	const s = useRef(null);
	if (!s.current || still) s.current = { from: value, to: value, since: 0 };
	const c = s.current;
	const at = (t) => { const k = Math.min((t - c.since) / ms, 1); return c.from + (c.to - c.from) * (1 - Math.pow(1 - k, 3)); };
	const t = native.now();
	if (c.to !== value) { c.from = c.since ? at(t) : c.to; c.to = value; c.since = t; }
	if (c.since && t - c.since < ms) { native.frame(); return at(t); }
	return c.to;
}

/* ---- the world, by way of the hub ---- */

const say = (what) => native.say(stringify(what));
const heard = new Map(); // what was asked for, by what it is

function listen(key, ask) {
	let s = heard.get(key);
	if (s) return s;
	heard.set(key, (s = { data: null, error: null, loading: true }));
	if (!sample) { say({ ...ask, key }); return s; }
	s.data = ask.op === "fetch" ? sample.fetch?.(ask.url) ?? null : sample[ask.op] ?? null;
	if (s.data && ask.as === "feed") s.data = feed(s.data);
	s.loading = !s.data;
	return s;
}
function useFetch(url, options = {}) {
	hook(() => ({}));
	if (!url) return { data: null, error: null, loading: false, refresh() {} };
	const as = options.as ?? "json", every = options.every ?? 0, key = `${as} ${url}`;
	const s = listen(key, { op: "fetch", url: String(url), as, every });
	return { data: s.data, error: s.error, loading: s.loading, refresh: () => { s.loading = true; native.dirty(); say({ op: "fetch", url: String(url), as, every, key, fresh: true }); } };
}
const useSystem = (every = 2) => { hook(() => ({})); return listen("system", { op: "system", every: Math.max(Number(every) || 2, 1) }).data; };
const useQoo = () => { hook(() => ({})); return listen("qoo", { op: "qoo" }).data ?? { people: [], desktops: [], windows: [] }; };
const useSize = () => { hook(() => ({})); return size; };
let keyed = [], heeded = false;
const useKeys = (fn) => { hook(() => ({})); keyed.push(fn); };

const around = new Map(); // everybody who has been heard of and has not gone, by id
const ears = new Set();   // who is told when that changes: { known(by), gone(id) }
const holding = new Map(); // the keys that somebody holds down, by id
const held = (key, who) => {
	if (who !== undefined && who !== null) return !!holding.get(who.id ?? who)?.has(key);
	for (const keys of holding.values()) if (keys.has(key)) return true;
	return false;
};
const useHeld = () => { hook(() => ({})); heeded = true; return held; };
const pointers = () => native.pointers();

const open = (url) => say({ op: "open", url: String(url) });
const asPage = (what) => say({ op: "page", what: String(what) }); // an address, or HTML
const copy = (text) => native.copy(String(text));
const notify = (title, text = "") => say({ op: "notify", title: String(title), text: String(text) });
const goTo = (where) => say({ op: "goto", ...where });

function tell(m) {
	if (m.op === "fetched") {
		const s = heard.get(m.key);
		if (!s) return;
		s.loading = false;
		s.error = m.error ?? null;
		if (!m.error) s.data = m.key.startsWith("feed ") ? feed(m.data) : m.data;
		native.dirty();
	} else if (m.op === "system" || m.op === "qoo") {
		const s = heard.get(m.op);
		if (s) { s.data = m.data; s.loading = false; native.dirty(); }
	} else if (m.op === "store") {
		const s = parts.get(m.key);
		saved[m.key] = m.value;
		if (s) s.set(() => m.value, s);
	} else if (m.op === "settings") {
		settings = { ...settings, ...m.value };
		chosen = { ...chosen, ...m.value };
		native.dirty();
	} else if (m.op === "still") {
		still = !!m.value;
	}
}
const feed = (f) => (f && f.items ? { ...f, items: f.items.map((i) => ({ ...i, date: i.date ? new Date(i.date) : null })) } : f);

/* ---- elsewhere ---- */

const zones = new Map();
/* A Date that says (getHours, format.date…) what the clocks say in "Asia/Tokyo". */
function inZone(d, name) {
	d = asDate(d);
	if (!name || isNaN(d)) return d;
	const key = name + Math.floor(d / 900000);
	if (!zones.has(key)) { if (zones.size > 500) zones.clear(); zones.set(key, native.zone(String(name), +d)); }
	const ahead = zones.get(key);
	if (ahead === undefined) { native.warn(`there is no time zone "${name}": it is a name such as "Europe/Paris"`); return d; }
	const there = new Date(+d + (ahead + d.getTimezoneOffset()) * 60000);
	return new Date(+there + (there.getTimezoneOffset() - d.getTimezoneOffset()) * 60000);
}

/* ---- words ---- */

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const two = (n) => String(n).padStart(2, "0");
const asDate = (d) => (d instanceof Date ? d : new Date(d));
const format = {
	date(d, how = "d MMM yyyy", zone) {
		d = inZone(d, zone);
		if (isNaN(d)) return "";
		const H = d.getHours(), h12 = H % 12 || 12;
		return how.replace(/'([^']*)'|yyyy|yy|MMMM|MMM|MM|M|dd|d|EEEE|EEE|EE|E|HH|H|hh|h|mm|m|ss|s|a/g, (t, q) => {
			switch (t) {
				case "yyyy": return d.getFullYear();
				case "yy": return two(d.getFullYear() % 100);
				case "MMMM": return MONTHS[d.getMonth()];
				case "MMM": return MONTHS[d.getMonth()].slice(0, 3);
				case "MM": return two(d.getMonth() + 1);
				case "M": return d.getMonth() + 1;
				case "dd": return two(d.getDate());
				case "d": return d.getDate();
				case "EEEE": return DAYS[d.getDay()];
				case "EEE": case "EE": case "E": return DAYS[d.getDay()].slice(0, 3);
				case "HH": return two(H);
				case "H": return H;
				case "hh": return two(h12);
				case "h": return h12;
				case "mm": return two(d.getMinutes());
				case "m": return d.getMinutes();
				case "ss": return two(d.getSeconds());
				case "s": return d.getSeconds();
				case "a": return H < 12 ? "AM" : "PM";
				default: return q ?? t;
			}
		});
	},
	ago(d) {
		const s = (Date.now() - asDate(d)) / 1000;
		if (isNaN(s)) return "";
		if (s < 0) return format.date(d, "d MMM");
		if (s < 60) return "now";
		if (s < 3600) return Math.floor(s / 60) + "m";
		if (s < 86400) return Math.floor(s / 3600) + "h";
		if (s < 7 * 86400) return Math.floor(s / 86400) + "d";
		return format.date(d, "d MMM");
	},
	bytes(n) {
		if (!Number.isFinite(n)) return "…";
		let i = 0;
		while (Math.abs(n) >= 1000 && i < 5) { n /= 1024; i++; }
		return (i && Math.abs(n) < 10 ? n.toFixed(1) : Math.round(n)) + " " + ["B", "KB", "MB", "GB", "TB", "PB"][i];
	},
	number(n, digits) {
		if (!Number.isFinite(n)) return "…";
		const [a, b] = Math.abs(n).toFixed(digits ?? (Number.isInteger(n) ? 0 : 2)).split(".");
		return (n < 0 ? "−" : "") + a.replace(/\B(?=(\d{3})+$)/g, ",") + (b ? "." + b : "");
	},
};

/* ---- elements ---- */

const BOX = 0, TEXT = 1, ICON = 2, IMAGE = 3, CANVAS = 4, EDIT = 5;
const SIZES = { xs: 11, sm: 12.5, md: 14, base: 14, lg: 17, xl: 21, "2xl": 27, "3xl": 36, "4xl": 48, "5xl": 62, "6xl": 78 };
const WEIGHTS = { thin: 200, light: 300, normal: 400, regular: 400, medium: 500, semibold: 600, bold: 700, black: 850 };
const FONTS = { sans: 0, mono: 1, serif: 2 };

const sizeOf = (s, other = 14) => (s === undefined ? other : typeof s === "number" ? s : SIZES[s] ?? (Number(s) || (native.warn(`size="${s}": it is ${Object.keys(SIZES).join(", ")} or a number`), other)));
const weightOf = (w, other = 400) => (w === undefined ? other : typeof w === "number" ? w : WEIGHTS[w] ?? (Number(w) || (native.warn(`weight="${w}": it is ${Object.keys(WEIGHTS).join(", ")}`), other)));

const host = (kind, fixed) => Object.assign(() => null, { host: kind, fixed });
const Col = host(BOX, { flow: 0 }), Row = host(BOX, { flow: 1 }), Box = host(BOX, { flow: 2 });
const GridHost = host(BOX, { flow: 3 }), Scroll = host(BOX, { flow: 0, scroll: true });
const Text = host(TEXT), Icon = host(ICON, { shrink: 0 }), Image = host(IMAGE), Canvas = host(CANVAS), Edit = host(EDIT);
const Grid = ({ cols, columns, ...p }) => h(GridHost, { cols: Number(cols ?? columns ?? 2) || 1, ...p });
const names = new Map([[Col, "Col"], [Row, "Row"], [Box, "Box"], [GridHost, "Grid"], [Scroll, "Scroll"], [Text, "Text"], [Icon, "Icon"], [Image, "Image"], [Canvas, "Canvas"], [Edit, "Input"]]);

const words = (c) => c === null || c === undefined || typeof c === "boolean" ? true : Array.isArray(c) ? c.every(words) : typeof c !== "object" || (c.$ === Text && false);

function Spacer() { return h(Box, { flex: 1, shrink: 1, w: 0, minW: 0 }); }
const Divider = ({ vertical, color = "line", ...p }) => h(Box, vertical ? { w: 1, self: "stretch", bg: color, shrink: 0, ...p } : { h: 1, bg: color, shrink: 0, self: "stretch", ...p });

const Label = (children, style) => (words(children) ? h(Text, style, children) : [].concat(children).map((c, i) => (typeof c === "string" || typeof c === "number" ? h(Text, { ...style, key: "t" + i }, c) : c)));

function Button({ kind = "plain", size = "md", icon, iconRight, disabled, children, onClick, color, active, ...p }) {
	const small = size === "sm" || size === "xs", big = size === "lg", tall = small ? 26 : big ? 40 : 32;
	const bare = children === undefined || children === null || children === false || children === "";
	const tint = color ?? "accent";
	const look = { plain: ["raised", "text"], primary: [tint, native.ink(tint)], quiet: [undefined, color ?? "dim"], danger: ["bad/18", "bad"], good: ["good/18", "good"] }[kind];
	if (!look) native.warn(`kind="${kind}": a button is plain, primary, quiet or danger`);
	let [bg, ink] = look ?? ["raised", "text"];
	if (active) { bg = tint + "/22"; ink = tint; }
	const glyph = small ? 14 : big ? 18 : 16;
	return h(Row, { control: true, h: tall, ...(bare ? { w: tall } : { px: small ? 9 : big ? 18 : 13 }), shrink: bare ? 0 : 1, gap: small ? 5 : 7, align: "center", justify: "center", radius: small ? 8 : 10, bg,
		opacity: disabled ? 0.4 : undefined, disabled, onClick: disabled ? undefined : onClick ?? (() => {}), ...p },
		icon && h(Icon, { name: icon, size: glyph, color: ink }),
		!bare && Label(children, { size: small ? 12.5 : big ? 15 : 13.5, weight: "medium", color: ink, lines: 1 }),
		iconRight && h(Icon, { name: iconRight, size: glyph, color: ink }));
}

function Field({ icon, value, placeholder, onChange, onSubmit, focus, autoFocus, disabled, size, many, mono, plain, children, color, weight, hug, align, secret, ...p }) {
	return h(Row, { minH: many ? undefined : 34, px: plain ? 0 : 11, py: plain ? 0 : many ? 9 : 0, gap: 8, align: many && !hug ? "stretch" : "center", radius: 10, bg: plain ? undefined : "raised", ...p },
		icon && h(Icon, { name: icon, size: 15, color: "dim" }),
		h(Edit, { flex: 1, hug, each: value === undefined && !many && !!onSubmit, heavy: weight ? weightOf(weight) : undefined, align, value, placeholder, onChange, onSubmit, focus: focus ?? autoFocus, disabled, many, mono, secret, color, fontSize: sizeOf(size, 13.5) }),
		children);
}
const Input = (p) => h(Field, p);
const TextArea = (p) => h(Field, { flex: p.h || p.minH || p.hug ? undefined : 1, minH: p.hug ? undefined : 60, ...p, many: true });

function Checkbox({ value, checked, onChange, children, label, size = 18, color = "accent", disabled, round, ...p }) {
	const on = !!(value ?? checked), full = useSmooth(on ? 1 : 0, 160);
	const box = h(Box, { w: size, h: size, shrink: 0, radius: round ? size / 2 : size * 0.33, bg: on ? color : undefined, border: on ? undefined : "text/32", borderW: 1.5, align: "center", justify: "center", opacity: disabled ? 0.4 : undefined },
		on && h(Icon, { name: "check", size: size * 0.74 * (0.6 + 0.4 * full), stroke: 3.2, color: native.ink(color) }));
	const change = disabled ? undefined : (e) => onChange?.(!on, e);
	const text = children ?? label;
	return text === undefined
		? h(Box, { shrink: 0, p: 2, m: -2, radius: 8, onClick: change, ...p }, box)
		: h(Row, { gap: 9, align: "center", radius: 8, onClick: change, ...p }, box, Label(text, { flex: 1, color: on ? "dim" : "text" }));
}
function Switch({ value, checked, onChange, children, label, color = "accent", disabled, ...p }) {
	const on = !!(value ?? checked), k = useSmooth(on ? 1 : 0, 170);
	const text = children ?? label;
	const knob = h(Box, { w: 36, h: 21, shrink: 0, radius: 11, bg: on ? color : "text/20", opacity: disabled ? 0.4 : undefined, onClick: text !== undefined || disabled ? undefined : (e) => onChange?.(!on, e), ...(text === undefined ? p : {}) },
		h(Box, { w: 17, h: 17, radius: 9, bg: "white", top: 2, left: 2 + 15 * k }));
	return text === undefined ? knob : h(Row, { gap: 10, align: "center", radius: 8, onClick: disabled ? undefined : (e) => onChange?.(!on, e), ...p }, Label(text, { flex: 1 }), knob);
}
function Slider({ value = 0, min = 0, max = 1, step, onChange, color = "accent", ...p }) {
	const span = max - min || 1, k = Math.min(Math.max((value - min) / span, 0), 1);
	const s = step ?? (span <= 1 ? 0.01 : 1);
	const go = (e) => {
		if (e.phase === "end") return;
		const v = min + Math.min(Math.max((e.x - 8) / Math.max(e.w - 16, 1), 0), 1) * span;
		const to = Math.min(max, Math.max(min, Number((Math.round((v - min) / s) * s + min).toFixed(6))));
		if (to !== value) onChange?.(to, e);
	};
	return h(Box, { h: 22, minW: 60, cursor: "pointer", onDrag: go, ...p },
		h(Canvas, { draw: (c, { w, h }) => {
			const x = 8 + k * (w - 16);
			c.lineCap = "round"; c.lineWidth = 5;
			c.strokeStyle = "text/16"; c.beginPath(); c.moveTo(4, h / 2); c.lineTo(w - 4, h / 2); c.stroke();
			c.strokeStyle = color; c.beginPath(); c.moveTo(4, h / 2); c.lineTo(x, h / 2); c.stroke();
			c.fillStyle = "white"; c.beginPath(); c.arc(x, h / 2, 8, 0, 7); c.fill();
		} }));
}
function Choice({ options = [], value, onChange, size = "md", color, ...p }) {
	const small = size === "sm";
	const all = options.map((o) => (typeof o === "object" && o !== null ? { value: o.value ?? o.id ?? o.label, ...o } : { value: o, label: String(o) }));
	return h(Row, { h: small ? 26 : 32, p: 3, gap: 2, radius: small ? 8 : 10, bg: "raised", ...p }, all.map((o) => {
		const on = o.value === value;
		return h(Row, { control: true, key: String(o.value), flex: 1, h: small ? 20 : 26, px: small ? 7 : 10, gap: 5, align: "center", justify: "center", radius: small ? 6 : 8, bg: on ? (color ? color + "/30" : "text/16") : undefined, onClick: (e) => onChange?.(o.value, e), tip: o.tip },
			o.icon && h(Icon, { name: o.icon, size: 14, color: on ? "text" : "dim" }),
			o.label && h(Text, { size: small ? 11.5 : 12.5, weight: "medium", lines: 1, color: on ? "text" : "dim" }, o.label));
	}));
}

const share = (v) => Math.min(Math.max(Number(v) || 0, 0), 1);
function Progress({ value, color = "accent", h: height = 6, height: tall, bg = "text/14", ...p }) {
	const k = useSmooth(share(value)), t = tall ?? height;
	return h(Box, { h: t, radius: t / 2, bg, minW: 24, shrink: 1, ...p }, k > 0.001 && h(Box, { left: 0, top: 0, h: t, w: Math.max(k * 100, 0.1) + "%", minW: t, radius: t / 2, bg: color }));
}
function Ring({ value, size = 80, thickness, color = "accent", bg = "text/12", children, start = 0, ...p }) {
	const k = useSmooth(share(value), 500), t = thickness ?? Math.max(4, size * 0.09);
	return h(Box, { w: size, h: size, shrink: 0, align: "center", justify: "center", ...p },
		h(Canvas, { w: size, h: size, draw: (c, { w, h }) => {
			const r = Math.min(w, h) / 2 - t / 2 - 0.5, from = -Math.PI / 2 + start * Math.PI * 2;
			c.lineWidth = t; c.lineCap = "round";
			c.strokeStyle = bg; c.beginPath(); c.arc(w / 2, h / 2, r, 0, Math.PI * 2); c.stroke();
			if (k > 0.002) { c.strokeStyle = color; c.beginPath(); c.arc(w / 2, h / 2, r, from, from + Math.PI * 2 * Math.min(k, 0.9999)); c.stroke(); }
		} }),
		children !== undefined && h(Col, { align: "center", justify: "center" }, words(children) ? Label(children, { size: size * 0.22, weight: "semibold", tabular: true }) : children));
}

/* A line through points, without corners and without going past them. */
function smooth(c, pts) {
	c.moveTo(pts[0][0], pts[0][1]);
	const n = pts.length, d = [], m = [];
	for (let i = 0; i < n - 1; i++) d.push((pts[i + 1][1] - pts[i][1]) / (pts[i + 1][0] - pts[i][0] || 1));
	for (let i = 0; i < n; i++) m.push(i === 0 ? d[0] : i === n - 1 ? d[n - 2] : d[i - 1] * d[i] <= 0 ? 0 : 2 * d[i - 1] * d[i] / (d[i - 1] + d[i]));
	for (let i = 0; i < n - 1; i++) {
		const [x1, y1] = pts[i], [x2, y2] = pts[i + 1], t = (x2 - x1) / 3;
		c.bezierCurveTo(x1 + t, y1 + m[i] * t, x2 - t, y2 - m[i + 1] * t, x2, y2);
	}
}
const TINTS = ["accent", "teal", "orange", "purple", "green", "pink", "yellow", "blue"];
function round125(v) {
	const e = Math.pow(10, Math.floor(Math.log10(v || 1))), f = v / e;
	return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * e;
}
function Chart({ type = "line", data, series, labels, min, max, color, height, axis = false, format: show, bare, dots, thickness = 2, h: tall, ...p }) {
	const [at, setAt] = useState(null);
	const point = (d) => (d !== null && typeof d === "object" ? Number(d.value ?? d.y ?? d.v) : d === null || d === undefined ? NaN : Number(d));
	const all = (series ?? [{ data: data ?? [], color }]).map((s, i) => ({ ...s, color: s.color ?? color ?? TINTS[i % TINTS.length], data: (s.data ?? []).map(point) }));
	const names = labels ?? (data ?? []).map((d) => (d !== null && typeof d === "object" ? d.label ?? d.x : undefined));
	const values = all.flatMap((s) => s.data).filter(Number.isFinite), n = Math.max(0, ...all.map((s) => s.data.length));
	const say1 = (v) => (show ? String(show(v)) : Math.abs(v) >= 10000 ? format.number(v / 1000, 0) + "k" : String(Number(v.toFixed(Math.abs(v) < 10 ? 1 : 0))));
	let low = min ?? (type === "bar" ? Math.min(0, ...values) : Math.min(...values)), high = max ?? Math.max(...values);
	if (!values.length) { low = 0; high = 1; }
	if (low === high) { high += Math.abs(high) || 1; if (min === undefined && type !== "bar") low -= Math.abs(low) * 0.5 || 1; }
	if (min === undefined && type !== "bar" && !bare) low -= (high - low) * 0.08;
	if (max === undefined && !bare) high += (high - low) * 0.08;
	const labelled = !bare && names && names.some((l) => l !== undefined && l !== "");
	const draw = (c, { w, h }) => {
		c.font = "10.5px sans"; c.textBaseline = "middle";
		const pad = type === "bar" ? 0 : bare ? thickness : 4, bottom = labelled ? h - 17 : h - pad;
		let left = 0;
		if (axis) {
			const step = round125((high - low) / Math.max(1.5, bottom / 34)), lines = [];
			for (let v = Math.ceil(low / step) * step; v <= high + 1e-9; v += step) lines.push(v);
			left = Math.max(...lines.map((v) => c.measureText(say1(v)).width), 0) + 8;
			for (const v of lines) {
				const y = Math.round(pad + (bottom - pad) * (1 - (v - low) / (high - low))) + 0.5;
				if (y < 6 && lines.length > 2) continue;
				c.strokeStyle = "text/10"; c.lineWidth = 1; c.beginPath(); c.moveTo(left, y); c.lineTo(w, y); c.stroke();
				c.fillStyle = "faint"; c.textAlign = "right"; c.fillText(say1(v), left - 8, y);
			}
		}
		if (!n) return;
		const y = (v) => pad + (bottom - pad) * (1 - (v - low) / (high - low));
		const slot = (w - left) / n, x = (i) => (type === "bar" ? left + slot * (i + 0.5) : n === 1 ? (left + w) / 2 : left + pad + (w - left - 2 * pad) * (i / (n - 1)));
		if (labelled) {
			c.fillStyle = "faint"; c.textAlign = "center";
			const wide = Math.max(...names.map((l) => c.measureText(String(l ?? "")).width)) + 8;
			const every = Math.max(1, Math.ceil(wide / Math.max((x(1) || w) - x(0), 1)));
			names.forEach((l, i) => {
				if (i >= n || l === undefined || (at !== null ? i !== at && every > 1 && i % every : i % every)) return;
				const half = c.measureText(String(l)).width / 2;
				c.fillStyle = i === at ? "text" : "faint";
				c.fillText(String(l), Math.min(Math.max(x(i), left + half), w - half), h - 6);
			});
		}
		if (type === "bar") {
			const each = Math.min((slot * 0.68) / all.length, 34), zero = y(Math.max(low, Math.min(high, 0)));
			all.forEach((s, k) => s.data.forEach((v, i) => {
				if (!Number.isFinite(v)) return;
				const bx = x(i) - (each * all.length) / 2 + k * each, top = Math.min(y(v), zero), tall = Math.max(Math.abs(y(v) - zero), 1.5), r = Math.min(each / 2 - 0.5, 5, tall);
				const own = Array.isArray(s.colors) ? s.colors[i] : s.color;
				c.globalAlpha = at === null || at === i ? 1 : 0.45;
				c.fillStyle = own; c.beginPath();
				if (v >= 0) c.roundRect(bx + 0.5, top, each - 1, tall, [r, r, 1, 1]); else c.roundRect(bx + 0.5, top, each - 1, tall, [1, 1, r, r]);
				c.fill(); c.globalAlpha = 1;
			}));
		} else {
			if (at !== null && at < n) { c.strokeStyle = "text/25"; c.lineWidth = 1; c.beginPath(); c.moveTo(Math.round(x(at)) + 0.5, 0); c.lineTo(Math.round(x(at)) + 0.5, bottom); c.stroke(); }
			for (const s of all) {
				const runs = [[]];
				s.data.forEach((v, i) => (Number.isFinite(v) ? runs[runs.length - 1].push([x(i), y(v)]) : runs[runs.length - 1].length && runs.push([])));
				for (const pts of runs) {
					if (!pts.length) continue;
					if (type === "area" && pts.length > 1) {
						const g = c.createLinearGradient(0, pad, 0, bottom);
						g.addColorStop(0, s.color + "/38"); g.addColorStop(1, s.color + "/2");
						c.fillStyle = g; c.beginPath(); smooth(c, pts); c.lineTo(pts[pts.length - 1][0], bottom); c.lineTo(pts[0][0], bottom); c.closePath(); c.fill();
					}
					c.strokeStyle = s.color; c.fillStyle = s.color; c.lineWidth = thickness; c.lineCap = "round"; c.lineJoin = "round"; c.beginPath();
					if (pts.length > 1) { smooth(c, pts); c.stroke(); } else { c.arc(pts[0][0], pts[0][1], thickness * 1.4, 0, 7); c.fill(); }
					if (dots) for (const [px, py] of pts) { c.beginPath(); c.arc(px, py, thickness * 1.5, 0, 7); c.fill(); }
				}
				if (at !== null && Number.isFinite(s.data[at])) { c.fillStyle = "surface"; c.beginPath(); c.arc(x(at), y(s.data[at]), 5, 0, 7); c.fill(); c.fillStyle = s.color; c.beginPath(); c.arc(x(at), y(s.data[at]), 3.5, 0, 7); c.fill(); }
			}
		}
		if (at !== null && at < n && !bare) {
			const text = all.map((s) => (Number.isFinite(s.data[at]) ? (all.length > 1 && s.name ? s.name + " " : "") + say1(s.data[at]) : "–")).join("  ");
			c.font = "600 11px sans"; c.textAlign = "center";
			const tw = c.measureText(text).width + 14, tx = Math.min(Math.max(x(at), left + tw / 2), w - tw / 2);
			c.fillStyle = "#30343f"; c.beginPath(); c.roundRect(tx - tw / 2, 0, tw, 19, 6); c.fill();
			c.fillStyle = "white"; c.fillText(text, tx, 9.5);
		}
	};
	const move = (e) => {
		if (!e || !n) return setAt(null);
		setAt(Math.min(n - 1, Math.max(0, type === "bar" ? Math.floor((e.x / e.w) * n) : Math.round((e.x / e.w) * (n - 1)))));
	};
	return h(Canvas, { h: tall ?? height, flex: tall ?? height ? undefined : 1, minH: 24, draw, onMove: bare ? undefined : move, ...p });
}
const Sparkline = ({ data, color = "accent", h: tall = 32, fill = true, ...p }) => h(Chart, { type: fill ? "area" : "line", data, color, h: tall, bare: true, thickness: 1.6, ...p });

const known = { Col, Row, Box, Grid, Scroll, Spacer, Divider, Text, Icon, Image, Button, Input, TextArea, Checkbox, Switch, Slider, Choice, Progress, Ring, Chart, Sparkline, Canvas };

/* ---- from elements to what is drawn ---- */

const INHERITED = ["size", "weight", "color", "font", "strike", "italic", "underline", "upper", "tabular"];

function runs(c, style, out, place, path) {
	if (c === null || c === undefined || typeof c === "boolean") return;
	if (Array.isArray(c)) { c.forEach((x, i) => runs(x, style, out, place, path + "," + i)); return; }
	if (isElement(c)) {
		if (c.$ === Text || c.$ === Fragment) {
			const s = { ...style };
			for (const k of INHERITED) if (c.p[k] !== undefined) s[k] = c.p[k];
			if (c.p.onClick) { (out.links ??= []).push(c.p.onClick); s.link = out.links.length; }
			runs(c.c, s, out, place, path);
		} else if (typeof c.$ === "function" && c.$.host === undefined) {
			runs(call(c, place, path), style, out, place, path + ".");
		} else {
			native.warn(`<${names.get(c.$) ?? c.$}> cannot be inside <Text>: put them beside each other in a <Row>`);
		}
		return;
	}
	if (typeof c === "object") { native.warn("an object was put where text goes: " + stringify(c)?.slice(0, 80)); return; }
	const s = String(c);
	out.push({ s: style.upper ? s.toUpperCase() : s, size: sizeOf(style.size), weight: weightOf(style.weight), font: FONTS[style.font] ?? 0, color: style.color, strike: !!style.strike, italic: !!style.italic, underline: !!style.underline, tabular: !!style.tabular, spaced: !!style.upper, link: style.link ?? 0 });
}

function call(el, parent, path) {
	const type = el.$, key = path;
	let place = parent.kids.get(key);
	if (!place || place.type !== type) {
		if (place) leave(place);
		place = new Place(type);
		parent.kids.set(key, place);
	}
	if (place.round === round) native.warn(`two in one list have the same key ("${el.key}")`);
	place.round = round;
	place.at = 0;
	const was = here;
	here = place;
	el.place = place;
	try { return type(el.c === undefined ? el.p : { ...el.p, children: el.c }); } finally { here = was; }
}

function build(el, parent, path, out) {
	if (el === null || el === undefined || typeof el === "boolean") return;
	if (typeof el === "string" || typeof el === "number") {
		if (String(el).trim()) { const r = []; runs(el, {}, r); out.push({ k: TEXT, id: path, p: {}, r }); }
		return;
	}
	if (Array.isArray(el)) {
		el.forEach((x, i) => build(x, parent, path + "," + (x && x.key !== undefined && x.key !== null ? "k" + x.key : i), out));
		return;
	}
	if (!isElement(el)) {
		throw new Error(typeof el === "function" ? "a function was put where an element goes" : "an object was put where an element goes: " + stringify(el)?.slice(0, 80));
	}
	const type = el.$;
	if (type === Fragment) return build(el.c, parent, path + "f", out);
	if (typeof type === "string") {
		const instead = { div: "Col, Row or Box", span: "Text", p: "Text", h1: "Text", h2: "Text", h3: "Text", button: "Button", input: "Input", img: "Image", svg: "Icon or Canvas", ul: "Col", li: "Row", canvas: "Canvas", a: "Text with onClick={() => open(url)}" }[type];
		throw new Error(`There is no <${type}> here${instead ? `: use ${instead}` : ""}.`);
	}
	if (type === undefined || type === null) throw new Error("An element that does not exist was used. There are: " + Object.keys(known).join(", "));
	if (type.host === undefined) {
		if (typeof type !== "function") throw new Error("Something that is no component was used as one.");
		if (type.context) type.context.stack.push(el.p.value);
		try {
			const made = call(el, parent, path);
			build(made, el.place, path + "/", out);
		} finally { if (type.context) type.context.stack.pop(); }
		return;
	}
	let p = type.fixed ? { ...type.fixed, ...el.p } : el.p;
	const node = { k: type.host, id: path, p, c: null, r: null };
	if (type.host === TEXT) {
		node.r = [];
		runs(el.c, p, node.r, parent, path);
		if (node.r.links) { // (something in it can be pressed by itself)
			const { links } = node.r, whole = p.onClick;
			p = node.p = { ...p, quiet: !whole, onClick: (e) => (links[e.link - 1] ?? whole)?.(e) };
		}
	} else if (type.host === ICON) {
		node.r = [{ s: "", size: 14, weight: 400, font: 0, color: p.color ?? "text" }];
	} else if (el.c !== undefined && type.host === BOX) {
		node.c = [];
		build(el.c, parent, path + ">", node.c);
	}
	out.push(node);
}
function sweep(place) {
	for (const [key, kid] of place.kids) {
		if (kid.round !== round) { leave(kid); place.kids.delete(key); } else sweep(kid);
	}
}

function render() {
	round++;
	effects = [];
	keyed = [];
	heeded = false;
	tick = 0;
	now = new Date();
	top ??= new Place(null);
	const out = [];
	build(h(Main, { settings, width: size.width, height: size.height, ...size }), top, "w", out);
	sweep(top);
	return out;
}
function after() {
	const run = effects;
	effects = [];
	for (const e of run) {
		if (e.undo) { const u = e.undo; e.undo = null; u(); }
		const undo = e.run();
		e.undo = typeof undo === "function" ? undo : null;
	}
}

const console = {};
for (const k of ["log", "info", "warn", "error", "debug"]) console[k] = (...a) => native.log(a.map((x) => (typeof x === "string" ? x : stringify(x) ?? String(x))).join(" "));

Object.assign(globalThis, known, { h, $h: h, $Fragment: Fragment, Fragment, useState, useReducer, useRef, useMemo, useCallback, useEffect, useLayoutEffect: useEffect, useId,
	createContext, useContext, memo, forwardRef, useStore, useNow, useInterval, useFetch, useSystem, useQoo, useSize, useKeys, useHeld, useFrame, pointers, useSmooth,
	setTimeout, setInterval, clearTimeout, clearInterval: clearTimeout, requestAnimationFrame, cancelAnimationFrame,
	open, asPage, copy, notify, goTo, format, inZone, console });
if (native.trusted) Object.assign(globalThis, { hub: say, Field });

return {
	render, after, wake, next, save,
	load(ns) {
		meta = ns.widget ?? {};
		Main = ns.default;
		if (typeof Main !== "function") throw new Error("The file has no `export default function …`: that is what draws the widget.");
		for (const [k, s] of Object.entries(meta.settings ?? {})) settings[k] = s !== null && typeof s === "object" && !Array.isArray(s) ? s.value ?? s.default : s;
		return stringify({ ...meta, sample: undefined });
	},
	start(m) {
		chosen = m.settings ?? {};
		settings = { ...settings, ...chosen };
		saved = m.store ?? {};
		if (m.sample) { // (a picture of it, for the library)
			sample = meta.sample ?? {};
			saved = { ...sample.store, ...saved };
			settings = { ...settings, ...sample.settings };
		}
		still = !!m.still;
	},
	held: () => stringify({ store: saved, settings: chosen }), // what another version of it goes on with
	size(w, h) { size = { width: w, height: h }; },
	tell,
	event(fn, who, ...args) {
		const was = acting;
		acting = who;
		try { return fn(...args); } finally { acting = was; }
	},
	key(who, e) {
		let used = false;
		if (e.held) {
			if (!holding.has(who.id)) holding.set(who.id, new Set());
			const keys = holding.get(who.id);
			e.repeat = keys.has(e.held);
			if (heeded && !e.repeat) native.dirty();
			keys.add(e.held);
			delete e.held;
		}
		const was = acting;
		acting = who;
		try { for (const fn of keyed) { fn(e.key, e); used = true; } } finally { acting = was; }
		return used;
	},
	up(id, key) { // (no key: none of them is held any more)
		const keys = holding.get(id);
		if (!keys || (key !== null && !keys.delete(key))) return;
		if (key === null || !keys.size) holding.delete(id);
		if (heeded) native.dirty();
	},
	known(by) {
		around.set(by.id, by);
		for (const ear of ears) ear.known(by);
	},
	gone(id) {
		holding.delete(id);
		if (around.delete(id)) for (const ear of ears) ear.gone(id);
	},
	canvas(fn, c, w, h, x, y) { fn(c, { w, h, width: w, height: h, x, y }); },
	/* What game.jsx is made with. */
	inside: { native, hook, part, around, ears, holding, later: setTimeout, never: clearTimeout, meta: () => meta, sample: () => (sample ? meta.sample ?? {} : null), still: () => still },
};
}
