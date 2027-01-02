export const widget = {
  name: "Minefield",
  about: "Clear the field all at once, each with a flag in their own colour. A number says how many mines touch it. For one to eight.",
  icon: "bomb",
  kind: "Games",
  size: [480, 580],
  accent: "#7fd6a4",
  settings: { mines: { label: "Mines", type: "choice", options: ["Few", "Some", "Many"], value: "Some" } },
  sample: { players: [{ name: "Ana", color: "#ff9429" }, { name: "Kim", color: "#4299ff" }, { name: "Robin", color: "#f561ad" }], run: 9 },
};

const CELL = 40, BAR = 48, HOLD = 380;      // (ms: a finger that stays so long sets a flag)
const DIZZY = 6000;                         // ms that somebody is out after they have hit one
const SHARE = { Few: 0.125, Some: 0.16, Many: 0.2 };
const NUMBERS = ["", "#7cc4ff", "#86e38f", "#ff9a94", "#cda6ff", "#ffb95e", "#62e3da", "#ffffff", "#c3cad8"];

const clamp = (v, low, high) => Math.min(Math.max(v, low), high);
const clock = (s) => Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0");

/* ---- the field ---- */

const beside = new Map(); // which cells touch which, for a field of that size
function touching(g) {
  const key = g.cols + " " + g.rows;
  if (!beside.has(key)) beside.set(key, Array.from({ length: g.cols * g.rows }, (_, i) => {
    const x = i % g.cols, y = Math.floor(i / g.cols), all = [];
    for (let b = y - 1; b <= y + 1; b++) for (let a = x - 1; a <= x + 1; a++) if ((a !== x || b !== y) && a >= 0 && b >= 0 && a < g.cols && b < g.rows) all.push(b * g.cols + a);
    return all;
  }));
  return beside.get(key);
}
function spread(g, seen, from) { // what opens with that one: [cell, how far away]
  const near = touching(g), all = [], queue = [[from, 0]];
  if (seen[from]) return all;
  seen[from] = 1;
  while (queue.length) {
    const [i, far] = queue.shift();
    all.push([i, far]);
    if (!g.near[i]) for (const k of near[i]) if (!seen[k] && !g.mine[k]) { seen[k] = 1; queue.push([k, far + 1]); }
  }
  return all;
}
/* What can be known for certain from the numbers that are open. */
function certain(g, seen, mines) {
  const near = touching(g), all = [], safe = new Set(), bad = new Set();
  for (let i = 0; i < g.near.length; i++) {
    if (!seen[i] || !g.near[i] || g.mine[i]) continue;
    const shut = near[i].filter((k) => !seen[k] && !mines[k]);
    if (!shut.length) continue;
    const left = g.near[i] - near[i].filter((k) => mines[k]).length;
    if (left === 0) shut.forEach((k) => safe.add(k));
    else if (left === shut.length) shut.forEach((k) => bad.add(k));
    else all.push({ i, shut, left });
  }
  if (!safe.size && !bad.size) for (const a of all) for (const b of all) { // (one within another: what is left over is known)
    if (a === b || a.shut.length >= b.shut.length || Math.abs((a.i % g.cols) - (b.i % g.cols)) > 2 || Math.abs(a.i - b.i) > 2 * g.cols + 2) continue;
    if (!a.shut.every((k) => b.shut.includes(k))) continue;
    const rest = b.shut.filter((k) => !a.shut.includes(k));
    if (b.left === a.left) rest.forEach((k) => safe.add(k));
    else if (b.left - a.left === rest.length) rest.forEach((k) => bad.add(k));
  }
  return { safe: [...safe], bad: [...bad] };
}
/* The mines are laid at the first press, so that it is none of them; and so, if that can be found, that nobody ever has to guess. */
function lay(g, first) {
  const n = g.cols * g.rows, near = touching(g), free = new Set([first, ...near[first]]), spots = Array.from({ length: n }, (_, i) => i).filter((i) => !free.has(i));
  let best = null;
  const since = Date.now();
  for (let t = 0; t < 60 && (t < 2 || Date.now() - since < 250); t++) {
    for (let k = 0; k < g.many; k++) { const at = k + Math.floor(Math.random() * (spots.length - k)); [spots[k], spots[at]] = [spots[at], spots[k]]; }
    g.mine = Array(n).fill(0);
    for (let k = 0; k < g.many; k++) g.mine[spots[k]] = 1;
    g.near = g.mine.map((_, i) => near[i].reduce((a, k) => a + g.mine[k], 0));
    const seen = Array(n).fill(0), known = Array(n).fill(0);
    let count = spread(g, seen, first).length;
    for (let more = true; more;) {
      const { safe, bad } = certain(g, seen, known);
      for (const i of bad) known[i] = 1;
      for (const i of safe) count += spread(g, seen, i).length;
      more = safe.length + bad.length > 0;
    }
    if (!best || count > best.count) best = { count, mine: g.mine, near: g.near };
    if (count === n - g.many) break;
  }
  g.mine = best.mine;
  g.near = best.near;
  g.fair = best.count === n - g.many;
}

function start(g, share) {
  g.cols = Math.round(g.w / CELL);
  g.rows = Math.round((g.h - BAR) / CELL);
  const n = g.cols * g.rows;
  Object.assign(g, { many: Math.round(n * share), mine: null, near: null, open: Array(n).fill(0), flag: Array(n).fill(null), boom: Array(n).fill(null), hits: 0, left: 0, lifts: [], rings: [], stuck: [] });
  g.left = n - g.many;
}

/* ---- what they do ---- */

const cell = (g, x, y) => (x < 0 || y < 0 || x >= g.cols * CELL || y >= g.rows * CELL ? -1 : Math.floor(y / CELL) * g.cols + Math.floor(x / CELL));
const middle = (g, i) => [(i % g.cols + 0.5) * CELL, (Math.floor(i / g.cols) + 0.5) * CELL];
const dizzy = (g, p) => p.until > g.now && p.until - g.now <= DIZZY; // (the time is another one when qoo starts anew)
const mine = (p) => ({ color: p.color, ink: p.ink, letter: p.name.slice(0, 1).toUpperCase() });

function open(g, p, i) {
  if (!g.mine) lay(g, i);
  if (g.open[i] || g.flag[i] || g.boom[i]) return 0;
  if (g.mine[i]) { blow(g, p, i); return 0; }
  const all = spread(g, g.open, i);
  for (const [k] of all) g.flag[k] = null; // (a flag that was wrong)
  g.left -= all.length;
  g.lifts = g.lifts.filter((l) => g.now - l.at < 900).concat([{ at: g.now, all }]);
  g.animate(Math.min(900, 240 + 26 * all[all.length - 1][1]));
  return all.length;
}
function blow(g, p, i) {
  const [x, y] = middle(g, i);
  g.boom[i] = mine(p);
  g.hits++;
  p.until = g.now + DIZZY;
  p.flagging = false;
  g.rings = g.rings.filter((r) => g.now - r.at < 600).concat([{ x, y, at: g.now, color: p.color }]);
  g.burst(x, y, "#ffcf70", 22);
  g.burst(x, y, p.color, 16);
  g.float(x, y - 24, `${p.name} sits out`, p.color);
  g.animate(DIZZY + 50);
}
function mark(g, p, i) {
  if (i < 0 || g.open[i] || g.boom[i]) return;
  g.stuck = g.stuck.filter((s) => s.at <= g.now && g.now - s.at < 900);
  if (g.stuck.some((s) => s.i === i && s.by !== p.seat)) return; // (two who do the same there at once: the second does not undo it)
  g.flag[i] = g.flag[i] ? null : mine(p);
  g.stuck = [...g.stuck.filter((s) => s.i !== i), { i, at: g.now, by: p.seat }];
  g.animate(220);
  g.repaint();
}
function around(g, p, i) { // all flags around a number are there: the rest of it opens
  const near = touching(g)[i];
  if (near.filter((k) => g.flag[k] || g.boom[k]).length !== g.near[i]) return 0;
  let n = 0;
  for (const k of near) if (!g.open[k] && !g.flag[k] && !g.boom[k] && !dizzy(g, p)) n += open(g, p, k);
  return n;
}
function press(g, p, x, y, e) {
  const i = cell(g, x, y);
  p.held = null;
  if (dizzy(g, p)) return;
  if (i < 0) { if (y > g.rows * CELL && x > g.w - 2 * SIDE) { p.flagging = x > g.w - SIDE; g.repaint(); } return; }
  if (e.button === 2) return mark(g, p, i);
  const held = (p.held = { i, x, y, at: g.now, was: state(g, i) });
  g.later(HOLD, () => { if (p.held === held && p.down && still(g, p, p.at.x, p.at.y) && !g.open[i]) { p.held = null; mark(g, p, i); } });
}
const state = (g, i) => (g.open[i] ? "open" : g.boom[i] ? "boom" : g.flag[i] ? "flag" : "shut");
/* What counts is where it came down and what was there then: fingers slip, and others are quick. Whoever goes further away has changed their mind. */
const still = (g, p, x, y) => state(g, p.held.i) === p.held.was && Math.hypot(x - p.held.x, y - p.held.y) < Math.max(CELL / 2, 13 / (g.$?.view.k ?? 1));
function release(g, p, x, y, e) {
  const { held } = p, yes = held && !e.cancelled && !dizzy(g, p) && still(g, p, x, y);
  p.held = null;
  if (!yes) return;
  const { i } = held;
  if (!g.open[i] && (p.flagging || g.now - held.at >= HOLD)) return mark(g, p, i); // (after so long nobody means to open it)
  const n = g.open[i] ? around(g, p, i) : open(g, p, i);
  if (n) p.points++;
  g.repaint();
  if (n && !g.left) done(g);
}
function done(g) {
  g.mine.forEach((m, i) => { if (m && !g.boom[i]) g.flag[i] ??= { color: "#ffffff", ink: "#14171f", letter: "" }; });
  for (const p of g.players) p.until = 0;
  const time = g.clock < 3600 ? ` in ${clock(g.clock)}` : "";
  g.later(700, () => g.end(g.hits ? `All clear${time}, hit ${g.hits === 1 ? "once" : g.hits === 2 ? "twice" : `${g.hits} times`}` : `All clear${time}, and nobody hit one`));
}

/* For the picture in the list, and to try it: somebody who sees what can be known. */
function think(g, p) {
  p.wait = (p.wait ?? 6 * p.seat) - 1;
  if (p.wait > 0 || !g.left || g.phase !== "play") return;
  p.wait = 20 + Math.random() * 20;
  const shut = g.open.map((o, i) => i).filter((i) => !g.open[i] && !g.flag[i] && !g.boom[i]), pick = (list) => list[Math.floor(Math.random() * list.length)];
  let i = pick(shut), what = open;
  if (g.mine) {
    const { safe, bad } = certain(g, g.open, g.flag.map((f, k) => (f || g.boom[k] ? 1 : 0))), nearest = (list) => list.sort((a, b) => Math.abs(middle(g, a)[0] - p.at.x) + Math.abs(middle(g, a)[1] - p.at.y) - Math.abs(middle(g, b)[0] - p.at.x) - Math.abs(middle(g, b)[1] - p.at.y))[Math.floor(Math.random() * Math.min(3, list.length))];
    if (bad.length && Math.random() < 0.5) { i = nearest(bad); what = null; } else if (safe.length) i = nearest(safe); else if (bad.length) { i = nearest(bad); what = null; }
  } else i = cell(g, g.w * 0.4, g.h * 0.4);
  [p.at.x, p.at.y] = middle(g, i);
  if (!what) return mark(g, p, i);
  if (open(g, p, i)) p.points++;
  if (!g.left) done(g);
}

/* ---- how it looks ---- */

const SIDE = 62; // how wide each half of the switch is
const shut = (c, x, y, d = 0) => c.roundRect(x + 1 + d, y + 1 + d, CELL - 2 - 2 * d, CELL - 2 - 2 * d, 7);

function ground(c, g) {
  c.fillStyle = "#161c2b";
  c.fillRect(0, 0, g.w, g.h);
  const n = g.cols * g.rows, at = (i) => [(i % g.cols) * CELL, Math.floor(i / g.cols) * CELL], odd = (i) => (i % g.cols + Math.floor(i / g.cols)) % 2;
  for (const o of [0, 1]) { // (many at once: that is a lot quicker than one by one)
    c.fillStyle = o ? "#1d2536" : "#1a2131";
    c.beginPath(); for (let i = 0; i < n; i++) if (g.open[i] && odd(i) === o) c.rect(...at(i), CELL, CELL); c.fill();
  }
  c.fillStyle = "#0e2b25";
  c.beginPath(); for (let i = 0; i < n; i++) if (!g.open[i] && !g.boom[i]) { const [x, y] = at(i); shut(c, x, y + 2); } c.fill();
  for (const o of [0, 1]) {
    c.fillStyle = o ? "#3a8a6c" : "#348063";
    c.beginPath(); for (let i = 0; i < n; i++) if (!g.open[i] && !g.boom[i] && odd(i) === o) shut(c, ...at(i)); c.fill();
  }
  c.strokeStyle = "#ffffff/16"; c.lineWidth = 1.5;
  c.beginPath(); for (let i = 0; i < n; i++) if (!g.open[i] && !g.boom[i]) { const [x, y] = at(i); c.moveTo(x + 7, y + 2.2); c.lineTo(x + CELL - 7, y + 2.2); } c.stroke();
  c.font = "700 19px sans"; c.textAlign = "center"; c.textBaseline = "middle";
  for (let k = 1; k < 9; k++) {
    c.fillStyle = NUMBERS[k];
    for (let i = 0; i < n; i++) if (g.open[i] && g.near?.[i] === k) { const [x, y] = middle(g, i); c.fillText(String(k), x, y + 0.5); }
  }
  for (let i = 0; i < n; i++) {
    const [x, y] = middle(g, i);
    if (g.boom[i]) {
      c.fillStyle = g.boom[i].color + "/40"; c.beginPath(); c.rect(x - CELL / 2, y - CELL / 2, CELL, CELL); c.fill();
      bomb(c, x, y, g.boom[i].color);
    } else if (g.flag[i] && !g.stuck.some((s) => s.i === i)) flag(c, g.flag[i], x, y);
  }
  bar(c, g);
}
function bomb(c, x, y, color) {
  c.strokeStyle = "#0b0e15"; c.lineWidth = 3; c.lineCap = "round";
  c.beginPath(); for (let k = 0; k < 4; k++) { const a = (k * Math.PI) / 4, dx = Math.cos(a) * 12, dy = Math.sin(a) * 12; c.moveTo(x - dx, y - dy); c.lineTo(x + dx, y + dy); } c.stroke();
  c.fillStyle = "#0b0e15"; c.beginPath(); c.arc(x, y, 9, 0, 7); c.fill();
  c.fillStyle = color; c.beginPath(); c.arc(x, y, 4, 0, 7); c.fill();
}
function flag(c, f, x, y, size = 1) { // in the colour of who has set it, with their letter
  c.save();
  c.translate(x - 1, y + 13);
  c.scale(size, size);
  c.fillStyle = "#000000/25"; c.beginPath(); c.ellipse(-5, 0, 8, 2.6, 0, 0, 7); c.fill();
  c.strokeStyle = "#f4f1e6"; c.lineWidth = 2.6; c.lineCap = "round";
  c.beginPath(); c.moveTo(-6, 0); c.lineTo(-6, -26); c.stroke();
  c.fillStyle = f.color;
  c.beginPath(); c.moveTo(-5, -27); c.bezierCurveTo(1, -30, 6, -23, 14, -26); c.lineTo(14, -12); c.bezierCurveTo(6, -9, 1, -16, -5, -13); c.fill();
  c.restore();
  if (size !== 1 || !f.letter) return;
  c.fillStyle = f.ink; c.font = "700 10.5px sans"; c.textAlign = "center"; c.textBaseline = "middle";
  c.fillText(f.letter, x + 3.5, y - 6);
}
function bar(c, g) { // what is left, and the switch: everybody has their own, and their mark is on the side it is on
  const y = g.rows * CELL + BAR / 2 + 2, set = g.flag.filter(Boolean).length + g.boom.filter(Boolean).length;
  c.textAlign = "left"; c.textBaseline = "middle"; c.font = "700 17px sans";
  g.icon(c, "bomb", 20, y, 20, "#ffffff/75");
  c.fillStyle = "#ffffff"; c.fillText(String(g.many - set), 35, y + 0.5);
  if (g.hits) { g.icon(c, "zap", 84, y, 19, "#ffcf70"); c.fillStyle = "#ffcf70"; c.fillText(String(g.hits), 97, y + 0.5); }
  const left = g.w - 2 * SIDE - 6;
  c.fillStyle = "#ffffff/9"; c.beginPath(); c.roundRect(left, y - 18, 2 * SIDE, 36, 18); c.fill();
  const on = g.players.filter((p) => p.flagging), off = g.players.filter((p) => !p.flagging);
  for (const [k, who] of [[0, off], [1, on]]) {
    const x = left + k * SIDE;
    if (who.length) { c.fillStyle = who.length === 1 ? who[0].color + "/45" : "#ffffff/16"; c.beginPath(); c.roundRect(x + 3, y - 15, SIDE - 6, 30, 15); c.fill(); }
    g.icon(c, k ? "flag" : "shovel", x + SIDE / 2, y - (who.length > 1 ? 3 : 0), 18, who.length ? "#ffffff" : "#ffffff/50");
    if (who.length > 1) who.forEach((p, i) => { c.fillStyle = p.color; c.beginPath(); c.arc(x + SIDE / 2 + (i - (who.length - 1) / 2) * 6.4, y + 10.5, 2.6, 0, 7); c.fill(); });
  }
}

function draw(c, g) {
  // What has just been opened lifts off, from where it was pressed outwards.
  for (const l of g.lifts) {
    if (g.now - l.at > 900 || g.now < l.at) continue;
    for (const [i, far] of l.all) {
      const k = (g.now - l.at - far * 26) / 220;
      if (k >= 1) continue;
      const d = k <= 0 ? 0 : k * 9;
      c.fillStyle = `#4aa583/${Math.round(k <= 0 ? 100 : 100 * (1 - k))}`;
      c.beginPath(); shut(c, (i % g.cols) * CELL, Math.floor(i / g.cols) * CELL - d * 0.6, d); c.fill();
    }
  }
  for (const { i, at } of g.stuck) if (g.flag[i]) { // a flag comes down
    const [x, y] = middle(g, i), k = clamp((g.now - at) / 190, 0, 1);
    flag(c, g.flag[i], x, y - 14 * (1 - k) * (1 - k), k < 1 ? 1.5 - 0.5 * k : 1);
  }
  for (const r of g.rings) {
    const k = (g.now - r.at) / 600;
    if (k < 0 || k > 1) continue;
    c.strokeStyle = `#ffcf70/${Math.round(80 * (1 - k))}`; c.lineWidth = 7 * (1 - k) + 1;
    c.beginPath(); c.arc(r.x, r.y, 14 + 80 * Math.sqrt(k), 0, 7); c.stroke();
  }
  if (g.phase !== "play") return;
  // Where each of them is.
  for (const p of g.players) {
    if (p.away) continue;
    const on = p.down && p.held && still(g, p, p.at.x, p.at.y), i = on ? p.held.i : cell(g, p.at.x, p.at.y);
    if (dizzy(g, p)) {
      const [x, y] = i < 0 ? [p.at.x, p.at.y] : middle(g, i), left = (p.until - g.now) / DIZZY, a = g.now / 260;
      c.fillStyle = "#0b0e15/72"; c.beginPath(); c.arc(x, y, 21, 0, 7); c.fill();
      c.strokeStyle = p.color; c.lineWidth = 3.5; c.lineCap = "round"; c.beginPath(); c.arc(x, y, 21, -Math.PI / 2, -Math.PI / 2 + 6.283 * left); c.stroke();
      c.fillStyle = "#ffffff"; c.font = "700 17px sans"; c.textAlign = "center"; c.textBaseline = "middle"; c.fillText(String(Math.ceil((p.until - g.now) / 1000)), x, y + 0.5);
      for (let k = 0; k < 3; k++) g.icon(c, "star", x + Math.cos(a + k * 2.09) * 27, y - 4 + Math.sin(a + k * 2.09) * 11, 9, "#ffcf70", true);
      continue;
    }
    if (i < 0) continue;
    const x = (i % g.cols) * CELL, y = Math.floor(i / g.cols) * CELL, off = (p.seat % 3) * 1.2;
    c.strokeStyle = p.color; c.lineWidth = on ? 4 : 2.4;
    if (on) { c.fillStyle = p.color + "/30"; c.beginPath(); c.roundRect(x + 1, y + 1, CELL - 2, CELL - 2, 7); c.fill(); }
    c.beginPath(); c.roundRect(x + 1 + off, y + 1 + off, CELL - 2 - 2 * off, CELL - 2 - 2 * off, 7); c.stroke();
    if (p.flagging) { c.fillStyle = p.color; c.beginPath(); c.moveTo(x + CELL - 13, y + 3); c.lineTo(x + CELL - 2, y + 7); c.lineTo(x + CELL - 13, y + 12); c.fill(); }
  }
}

export default function Minefield({ settings }) {
  const game = useGame({
    players: [1, 8],
    open: true,
    // As many cells as there is room for a finger.
    field: (w, h) => [clamp(Math.floor((w - 24) / 38), 8, 24) * CELL, clamp(Math.floor((h - 24 - 44) / 38), 8, 18) * CELL + BAR],
    start: (g) => start(g, SHARE[settings.mines] ?? SHARE.Some),
    press, release,
    way(g, p, x, y) { p.at.x = clamp((Math.floor(p.at.x / CELL) + 0.5 + x) * CELL, CELL / 2, g.cols * CELL - CELL / 2); p.at.y = clamp((Math.floor(p.at.y / CELL) + 0.5 + y) * CELL, CELL / 2, g.rows * CELL - CELL / 2); },
    bot: think,
  });
  useKeys((key, e) => { if (key !== "f" || e.repeat) return; const p = game.by(e); if (p && !dizzy(game, p)) mark(game, p, cell(game, p.at.x, p.at.y)); });
  return <Game of={game} how="Press to open. Hold for a flag, where you know of a mine." back={ground} draw={draw} />;
}
