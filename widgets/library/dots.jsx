export const widget = {
  name: "Dots and boxes",
  about: "Draw lines between the dots and close boxes. For two to four, or one against the computer.",
  icon: "grid-2x2",
  kind: "Games",
  size: [460, 530],
  accent: "#8fd0ff",
  settings: { boxes: { label: "Boxes from side to side", type: "number", value: 5 } },
  sample: { players: [{ name: "Ana", color: "#ff9429" }, { name: "Kim", color: "#4299ff" }, { name: "Robin", color: "#f561ad" }], run: 44 },
};

const CELL = 80, EDGE = 38, FREE = -1;

/* What lies where, for a board of n × n: the lines across first, then those down. */
const shapes = {};
function shape(n) {
  if (shapes[n]) return shapes[n];
  const down = (n + 1) * n, ends = [], sides = [], near = Array.from({ length: 2 * down }, () => []), at = (i) => EDGE + i * CELL;
  for (let r = 0; r <= n; r++) for (let c = 0; c < n; c++) ends.push([at(c), at(r), at(c + 1), at(r)]);
  for (let r = 0; r < n; r++) for (let c = 0; c <= n; c++) ends.push([at(c), at(r), at(c), at(r + 1)]);
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) {
    sides.push([r * n + c, (r + 1) * n + c, down + r * (n + 1) + c, down + r * (n + 1) + c + 1]);
    for (const e of sides[sides.length - 1]) near[e].push(sides.length - 1);
  }
  return (shapes[n] = { n, ends, sides, near });
}
const middle = ([x1, y1, x2, y2]) => [(x1 + x2) / 2, (y1 + y2) / 2];
const corner = (s, b) => [EDGE + (b % s.n) * CELL, EDGE + Math.floor(b / s.n) * CELL];

/* ---- the computer ---- */

/* A board to think on: which lines are there, and how many sides each box has. */
const copy = (t) => ({ s: t.s, lines: [...t.lines], count: [...t.count] });
function put(t, e) { // → how many boxes that closes
  let closed = 0;
  t.lines[e] = 1;
  for (const b of t.s.near[e]) if (++t.count[b] === 4) closed++;
  return closed;
}
const open = (t, b) => t.s.sides[b].find((e) => !t.lines[e]);
const safe = (t, e) => t.s.near[e].every((b) => t.count[b] < 2);
const free = (t) => t.lines.flatMap((v, e) => (v ? [] : [e]));

/* All that can be had from box b on, one after the other. */
function chain(t, b) {
  const had = [], left = [b];
  t = copy(t);
  while (left.length) {
    const at = left.pop();
    if (t.count[at] !== 3) continue;
    const e = open(t, at);
    put(t, e);
    for (const o of t.s.near[e]) { had.push(...(t.count[o] === 4 && !had.includes(o) ? [o] : [])); left.push(o); }
  }
  return { had, t };
}
/* What is left when no line is safe any more: how much each of the chains is worth, and the line that gives it away. */
function chains(t) {
  const all = [], seen = new Set();
  for (const e of free(t)) {
    if (seen.has(e)) continue;
    const then = copy(t);
    put(then, e);
    const b = t.s.near[e].find((o) => then.count[o] === 3), { had, t: after } = b === undefined ? { had: [], t: then } : chain(then, b);
    for (const o of free(t)) if (after.lines[o]) seen.add(o);
    all.push({ e, had, n: had.length });
  }
  return all.sort((a, b) => a.n - b.n);
}
/* Who gets how many of these, the one first who has to give the smallest away. Who takes it can
   leave the last two, and then the next one has to give. */
function share(sizes, n) {
  if (!sizes.length) return Array(n).fill(0);
  const [first, ...rest] = sizes, then = share(rest, n), turned = (k) => then.map((_, i) => then[(i - k + 2 * n) % n]);
  const all = turned(1), keep = turned(2);
  all[1] += first;
  if (first > 2 && rest.length) { keep[1] += first - 2; keep[2 % n] += 2; if (keep[1] > all[1]) return keep; }
  return all;
}

const any = (list) => list[Math.floor(Math.random() * list.length)];
function shuffled(list) {
  for (let i = list.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [list[i], list[j]] = [list[j], list[i]]; }
  return list;
}

function choose(g) {
  const s = shape(g.n), n = g.players.length, t = { s, lines: g.lines.map((v) => (v === FREE ? 0 : 1)), count: s.sides.map((es) => es.filter((e) => g.lines[e] !== FREE).length) };
  const can = t.count.flatMap((v, b) => (v === 3 ? [b] : [])), calm = free(t).filter((e) => safe(t, e));
  if (can.length) {
    const runs = can.map((b) => ({ b, ...chain(t, b) })).sort((a, b) => a.had.length - b.had.length), first = runs[0], e = open(t, first.b);
    // The last of a long one: take it, or leave two and have the next one begin?
    if (g.sly && !calm.length && runs.every((r) => r.had.includes(first.b))) {
      const rest = chains(first.t).map((c) => c.n).filter((v) => v), left = first.had.length, then = share(rest, n);
      const other = (b, e) => s.near[e].find((o) => o !== b), next = other(first.b, e);
      if (left === 2 && next !== undefined && t.count[next] === 2 && rest.length && then[n - 1] > 2 + then[0]) return s.sides[next].find((o) => o !== e && !t.lines[o]);
      if (left === 4 && can.length === 2 && rest.length && then[n - 1] > 4 + then[0]) {
        const mid = s.sides[next ?? 0].find((o) => o !== e && !t.lines[o]);
        if (next !== undefined && s.near[mid]?.every((b) => t.count[b] === 2)) return mid;
      }
    }
    return e;
  }
  if (!calm.length) { // one has to go: the smallest (and of a pair the line in the middle, so that both have to be taken)
    const all = chains(t), least = all.filter((c) => c.n === all[0].n), c = any(least);
    return (c.n === 2 && s.sides[c.had[0]].find((e) => !t.lines[e] && s.near[e].includes(c.had[1]))) || c.e;
  }
  if (!g.sly || calm.length > 14) return any(calm);
  // The safe ones come to an end: which of them leaves somebody else to begin?
  let best = null;
  for (const e of shuffled([...calm]).slice(0, 9)) {
    let sum = 0;
    for (let i = 0; i < 5; i++) {
      const then = copy(t);
      let who = 1;
      put(then, e);
      for (const o of shuffled([...calm])) if (!then.lines[o] && safe(then, o)) { put(then, o); who++; }
      sum += share(chains(then).map((c) => c.n).filter((v) => v), n)[(((-who) % n) + n) % n];
    }
    if (!best || sum > best.sum) best = { e, sum };
  }
  return best.e;
}

/* ---- the rules ---- */

/* The nearest free line to a place. (A finger shakes: the one it has keeps a little longer.) */
function aim(g, p, x, y) {
  const { ends } = shape(g.n);
  let best = -1, least = CELL * 0.85;
  ends.forEach(([x1, y1, x2, y2], e) => {
    if (g.lines[e] !== FREE) return;
    const d = Math.hypot(Math.max(x1 - x, 0, x - x2), Math.max(y1 - y, 0, y - y2)) - (p.aim === e ? 7 : 0);
    if (d < least) { least = d; best = e; }
  });
  return (p.aim = best);
}

/* Whether they have pointed at it since it began. (Where one was when one sat down says nothing.) */
const before = new WeakMap();
function been(p) {
  if (!before.has(p.at)) before.set(p.at, [p.at.x, p.at.y]);
  const was = before.get(p.at);
  if (was !== true && (p.down || p.at.x !== was[0] || p.at.y !== was[1])) before.set(p.at, true);
  return before.get(p.at) === true;
}
/* The line that is shown to the one whose turn it is: as an offer, or as what they have their finger on. */
function shown(g) {
  const all = g.phase === "play" ? g.players.filter((p) => !p.bot && !p.away && been(p)) : [];
  if (g.won || !all.includes(g.turn)) return null;
  const e = aim(g, g.turn, g.turn.at.x, g.turn.at.y);
  return e < 0 ? null : { e, held: !!g.turn.down };
}

function line(g, p, e) {
  if (g.lines[e] !== FREE) return;
  const s = shape(g.n), closed = s.near[e].filter((b) => s.sides[b].every((i) => i === e || g.lines[i] !== FREE));
  g.lines[e] = p.seat;
  g.last = { ...g.last, [p.seat]: e };
  g.fresh = { e, since: g.now };
  g.got = g.got.filter((x) => g.now - x.since < 600);
  g.animate(1100);
  if (!closed.length) { g.row = 0; return g.next(); }
  for (const b of closed) {
    const [x, y] = corner(s, b);
    g.boxes[b] = p.seat;
    g.got.push({ b, since: g.now });
    p.points++;
    g.row++;
    g.burst(x + CELL / 2, y + CELL / 2, p.color, 6 + Math.min(g.row, 10));
    if (g.row > 2) g.run = { n: g.row, b, since: g.now };
  }
  if (g.boxes.some((v) => v === FREE)) return;
  const most = Math.max(...g.players.map((o) => o.points)), won = g.players.filter((o) => o.points === most);
  g.won = { seats: won.map((o) => o.seat), since: g.now };
  g.animate(1500);
  g.later(1100, () => g.end(won));
}

function bot(g, p) {
  line(g, p, choose(g));
  // (What else there is to close follows soon, but so that one can see it happen.)
  if (g.turn === p && !g.won) g.later(330, () => { if (g.turn === p && (p.bot || p.away)) bot(g, p); });
}

/* By the keys: to the next free line that way. */
function way(g, p, x, y) {
  const { ends } = shape(g.n), from = middle(ends[aim(g, p, p.at.x, p.at.y)] ?? [p.at.x, p.at.y, p.at.x, p.at.y]);
  let best = null, least = 1e9;
  ends.forEach((l, e) => {
    const m = middle(l), dx = m[0] - from[0], dy = m[1] - from[1], along = dx * x + dy * y, cost = along + Math.abs(dx * y + dy * x) * 0.9;
    if (g.lines[e] === FREE && along > 4 && cost < least) { least = cost; best = m; }
  });
  if (best) [p.at.x, p.at.y] = best;
}

/* ---- how it looks ---- */

function ground(c, g) {
  const side = c.createLinearGradient(0, 0, 0, g.h), { ends } = shape(g.n);
  side.addColorStop(0, "#1c2436");
  side.addColorStop(1, "#131928");
  c.fillStyle = side;
  c.beginPath(); c.roundRect(0, 0, g.w, g.h, 20); c.fill();
  c.strokeStyle = "#ffffff/9"; c.lineWidth = 2; c.setLineDash([2, 7]); c.lineCap = "round";
  c.beginPath();
  for (const [x1, y1, x2, y2] of ends) { c.moveTo(x1, y1); c.lineTo(x2, y2); }
  c.stroke();
}

/* Their first letter; two, if somebody else begins with the same. */
function sign(g, p) {
  const first = (o) => o.name.slice(0, 1).toUpperCase();
  return g.players.some((o) => o !== p && first(o) === first(p)) ? first(p) + p.name.slice(1, 2).toLowerCase() : first(p);
}
const spring = (k) => (k >= 1 ? 1 : 1 + 2.2 * (k - 1) ** 3 + 1.2 * (k - 1) ** 2);

function box(c, g, s, b, p, size, alpha) {
  const [x, y] = corner(s, b), m = CELL / 2, r = (m - 5) * size;
  c.globalAlpha = alpha;
  c.fillStyle = p.color;
  c.beginPath(); c.roundRect(x + m - r, y + m - r, 2 * r, 2 * r, 9); c.fill();
  const light = c.createLinearGradient(0, y + m - r, 0, y + m + r);
  light.addColorStop(0, "#ffffff/38");
  light.addColorStop(0.55, "#ffffff/0");
  light.addColorStop(1, "#000000/14");
  c.fillStyle = light; c.fill();
  if (!g.won || g.now - g.won.since < 2500) { // (after that there is something to read over them)
    c.fillStyle = p.ink + "/80"; c.font = `700 ${30 * size}px sans`; c.textAlign = "center"; c.textBaseline = "middle";
    c.fillText(sign(g, p), x + m, y + m + 1);
  }
  c.globalAlpha = 1;
}

function stroke(c, [x1, y1, x2, y2], color, wide, k = 1) {
  const [mx, my] = middle([x1, y1, x2, y2]);
  c.strokeStyle = color; c.lineWidth = wide;
  c.beginPath(); c.moveTo(mx + (x1 - mx) * k, my + (y1 - my) * k); c.lineTo(mx + (x2 - mx) * k, my + (y2 - my) * k); c.stroke();
}

function draw(c, g) {
  const s = shape(g.n), by = (seat) => g.players.find((p) => p.seat === seat), { e, held } = shown(g) ?? { e: -1 }, { turn } = g;
  const since = (at, ms) => { const t = g.now - at; return t < 0 || t > ms ? 1 : t / ms; };
  g.boxes.forEach((seat, b) => {
    const p = by(seat), got = g.got.find((x) => x.b === b);
    if (!p) return;
    let size = got ? spring(since(got.since, 280)) : 1, alpha = 1;
    if (g.won) {
      const wins = g.won.seats.includes(seat), k = since(g.won.since + 250 + (b % s.n) * 60 + Math.floor(b / s.n) * 40, 320);
      if (wins) size = 1 + (k < 1 ? Math.sin(k * Math.PI) * 0.1 : 0);
      else alpha = 1 - 0.65 * since(g.won.since + 150, 400);
    }
    box(c, g, s, b, p, Math.max(size, 0.05), alpha);
  });
  if (e >= 0) for (const b of s.near[e]) if (s.sides[b].filter((i) => g.lines[i] === FREE).length === 1) box(c, g, s, b, turn, 1, held ? 0.4 : 0.2);
  c.lineCap = "round";
  const last = g.won ? [] : g.players.map((p) => g.last?.[p.seat]);
  g.lines.forEach((seat, i) => {
    if (seat === FREE) return;
    const p = by(seat);
    if (last.includes(i) && p) stroke(c, s.ends[i], p.color + "/40", 17, g.fresh?.e === i ? since(g.fresh.since, 130) : 1);
    stroke(c, s.ends[i], last.includes(i) && p ? p.color : "#d5def0", 7, g.fresh?.e === i ? since(g.fresh.since, 130) : 1);
  });
  if (held) {
    stroke(c, s.ends[e], turn.color + "/45", 26);
    stroke(c, s.ends[e], turn.color, 10);
  } else if (e >= 0) { // (dashed: it is not there yet)
    c.setLineDash([5, 12.5]);
    stroke(c, s.ends[e], turn.color + "/85", 5, 0.72);
    c.setLineDash([]);
  }
  c.fillStyle = "#f2f6ff";
  for (let r = 0; r <= g.n; r++) for (let i = 0; i <= g.n; i++) { c.beginPath(); c.arc(EDGE + i * CELL, EDGE + r * CELL, 6.5, 0, 7); c.fill(); }
  if (held) { // (its ends are larger: a finger hides the rest)
    const [x1, y1, x2, y2] = s.ends[e], r = 13;
    for (const [x, y] of [[x1, y1], [x2, y2]]) { c.fillStyle = turn.color; c.beginPath(); c.arc(x, y, r, 0, 7); c.fill(); c.fillStyle = "#ffffff"; c.beginPath(); c.arc(x, y, r - 4, 0, 7); c.fill(); }
  }
  const run = g.run, age = run ? g.now - run.since : -1;
  if (age >= 0 && age < 1000 && by(g.boxes[run.b])) { // how many so far: one sign, that goes along with them
    const [x, y] = corner(s, run.b), text = `${run.n} in a row`, half = 52, at = Math.min(Math.max(x + CELL / 2, half + 4), g.w - half - 4);
    c.globalAlpha = Math.min(1, (1000 - age) / 250);
    c.fillStyle = "#0d1220/85"; c.beginPath(); c.roundRect(at - half, y - 13, 2 * half, 27, 13.5); c.fill();
    c.strokeStyle = by(g.boxes[run.b]).color; c.lineWidth = 2; c.stroke();
    c.fillStyle = "#ffffff"; c.font = "700 15px sans"; c.textAlign = "center"; c.textBaseline = "middle"; c.fillText(text, at, y + 1);
    c.globalAlpha = 1;
  }
}

export default function Dots({ settings }) {
  const n = Math.round(Math.max(3, Math.min(8, Number(settings.boxes) || 5)));
  const game = useGame({
    players: [2, 4],
    bots: true,
    turns: true,
    field: () => [n * CELL + 2 * EDGE, n * CELL + 2 * EDGE],
    start(g) {
      g.n = n;
      g.lines = Array(2 * n * (n + 1)).fill(FREE);
      g.boxes = Array(n * n).fill(FREE);
      g.got = [];
      g.row = 0;
      g.run = null;
      g.sly = Math.random() < 0.7; // (now and then it only sees what is there)
    },
    release(g, p, x, y, e) { const at = aim(g, p, x, y); if (at >= 0 && !e.cancelled && (been(p) || !e.key)) line(g, p, at); }, // (by the keys: none that is not shown)
    way,
    bot,
  });
  return <Game of={game} how="Draw a line from dot to dot. Close a box and it is yours, and you go on." back={ground} draw={draw} />;
}
