export const widget = {
  name: "Paint the floor",
  about: "Everybody paints where they go, and what they close in is theirs. For one to eight.",
  icon: "paint-roller",
  kind: "Games",
  size: [480, 560],
  accent: "#ffb454",
  settings: {
    seconds: { label: "Seconds a round", type: "number", value: 75 },
    others: { label: "Painters at least, with the computer’s", type: "number", value: 4 },
  },
  sample: { players: [{ name: "Ana", color: "#ff9429" }, { name: "Kim", color: "#4299ff" }, { name: "Robin", color: "#f561ad" }, { name: "Alex", color: "#4dd173" }], run: 19 },
};

const TILE = 15.5;               // about, so that they fit
const BRUSH = 21, OVER = 14, WIDE = 40; // how far it paints around somebody: on the bare floor, over another colour, with a find
const SPEED = 215;               // a second, on the bare floor
const LASTS = 5;                 // seconds that what one finds is good for
const FINDS = { wide: ["paint-roller", "Wider"], fast: ["zap", "Faster"], splash: ["droplets", "Splash"] };
const FREE = -1;

const clamp = (v, low, high) => Math.min(Math.max(v, low), high);

/* ---- the floor ---- */

const column = (g, x) => clamp(Math.floor((x / g.w) * g.cols), 0, g.cols - 1);
const row = (g, y) => clamp(Math.floor((y / g.h) * g.rows), 0, g.rows - 1);
const under = (g, p) => g.floor[row(g, p.y) * g.cols + column(g, p.x)];

/* Everything around a place is theirs now, of what was somebody else's only up to `over`. Says whether that may have
   closed something in. */
function paint(g, p, x, y, r, over = r) {
  const { floor, cols, rows } = g, w = g.w / cols, h = g.h / rows, me = p.seat;
  let closes = false;
  for (let j = Math.max(0, Math.floor((y - r) / h)); j < rows && j * h < y + r; j++) for (let i = Math.max(0, Math.floor((x - r) / w)); i < cols && i * w < x + r; i++) {
    const at = j * cols + i, dx = (i + 0.5) * w - x, dy = (j + 0.5) * h - y;
    if (floor[at] === me || dx * dx + dy * dy > (floor[at] === FREE ? r * r : over * over)) continue;
    floor[at] = me;
    g.stale[j] = 1;
    if (closes) continue;
    // (Theirs on two sides of it, with something else between: a line has met another one.)
    const mine = (a, b) => i + a >= 0 && i + a < cols && j + b >= 0 && j + b < rows && floor[at + b * cols + a] === me;
    let turns = 0, was = mine(-1, -1);
    for (const [a, b] of AROUND) { const is = mine(a, b); if (is && !was) turns++; was = is; }
    closes = turns > 1;
  }
  return closes;
}
const AROUND = [[0, -1], [1, -1], [1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0], [-1, -1]];

/* What cannot be reached from the edge without crossing their colour is closed in. It is theirs, unless somebody else is in there. */
function fill(g, p) {
  const { floor, cols, rows } = g, n = cols * rows, seen = new Uint8Array(n), stack = [], me = p.seat;
  const go = (at) => { if (!seen[at] && floor[at] !== me) { seen[at] = 1; stack.push(at); } };
  for (let i = 0; i < cols; i++) { go(i); go(n - 1 - i); }
  for (let j = 0; j < rows; j++) { go(j * cols); go(j * cols + cols - 1); }
  while (stack.length) {
    const at = stack.pop(), i = at % cols;
    if (i) go(at - 1);
    if (i < cols - 1) go(at + 1);
    if (at >= cols) go(at - cols);
    if (at < n - cols) go(at + cols);
  }
  const all = [];
  for (let from = 0; from < n; from++) { // each of them by itself
    if (seen[from] || floor[from] === me) continue;
    const part = [from];
    seen[from] = 1;
    for (let k = 0; k < part.length; k++) {
      const at = part[k], i = at % cols;
      for (const to of [i ? at - 1 : -1, i < cols - 1 ? at + 1 : -1, at - cols, at + cols]) if (to >= 0 && to < n && !seen[to] && floor[to] !== me) { seen[to] = 1; part.push(to); }
    }
    const who = g.players.find((o) => o !== p && part.includes(row(g, o.y) * cols + column(g, o.x)));
    if (!who) all.push(...part);
    else if (part.length > 20 && g.now > (p.told ?? 0)) { p.told = g.now + 2500; g.float(p.x, p.y - 34, `${who.name} is in there`, who.color); }
  }
  if (!all.length) return;
  for (const at of all) { floor[at] = me; g.stale[Math.floor(at / cols)] = 1; }
  if (all.length < 9) return;
  g.shine.push({ all, x: p.x, y: p.y, since: g.now });
  g.float(p.x, p.y - 34, `+${Math.max(1, Math.round((all.length / n) * 100))}`, "#ffffff");
  for (let k = 0; k < Math.min(18, all.length / 6); k++) { const at = all[Math.floor(Math.random() * all.length)]; g.burst(((at % cols) + 0.5) * (g.w / cols), (Math.floor(at / cols) + 0.5) * (g.h / rows), p.color, 1); }
}

/* Who has how much, and where in it there is most room for their letter. */
function count(g) {
  const { floor, cols } = g, many = new Map(g.players.map((p) => [p.seat, { n: 0, size: 0, at: 0 }])), square = new Uint8Array(floor.length);
  for (let at = 0; at < floor.length; at++) {
    const s = many.get(floor[at]);
    if (!s) { if (floor[at] !== FREE) { floor[at] = FREE; g.stale[Math.floor(at / cols)] = 1; } continue; } // (of somebody who has left)
    s.n++;
    const v = floor[at], same = at % cols && at >= cols && floor[at - 1] === v && floor[at - cols] === v && floor[at - cols - 1] === v;
    square[at] = same ? Math.min(square[at - 1], square[at - cols], square[at - cols - 1]) + 1 : 1;
    if (square[at] > s.size) { s.size = square[at]; s.at = at; }
  }
  for (const p of g.players) {
    const { n, size, at } = many.get(p.seat), w = g.w / cols, h = g.h / g.rows, x = ((at % cols) + 1 - size / 2) * w, y = (Math.floor(at / cols) + 1 - size / 2) * h;
    p.points = Math.round((n / floor.length) * 100);
    const to = size > 3 ? Math.min(size * w * 0.72, 92) : 0;
    if (!p.mark || !p.mark.to || Math.hypot(p.mark.x - x, p.mark.y - y) > 60) p.mark = { x, y, size: to, since: g.now };
    Object.assign(p.mark, { tx: x, ty: y, to });
  }
}

/* ---- the rules ---- */

function start(g) {
  g.cols = Math.round(g.w / TILE);
  g.rows = Math.round(g.h / TILE);
  g.floor = new Int8Array(g.cols * g.rows).fill(FREE);
  g.stale = new Uint8Array(g.rows).fill(1);
  g.runs = [];
  g.shine = [];
  g.finds = [];
  g.next = 5;
  g.sum = 0;
}
function join(g, p) {
  const n = g.players.length, i = g.players.indexOf(p), a = (i / n) * 6.283 - 0.9;
  p.x = g.w / 2 + Math.cos(a) * g.w * 0.34;
  p.y = g.h / 2 + Math.sin(a) * g.h * 0.34;
  p.vx = p.vy = 0;
  p.dir = a + 3.14;
  p.wide = p.fast = p.look = 0;
  p.goes = [];
  p.at.x = g.w / 2;
  p.at.y = g.h / 2;
  paint(g, p, p.x, p.y, 42);
  count(g);
}

function take(g, p, f) {
  g.burst(f.x, f.y, "#ffffff", 12);
  g.float(f.x, f.y - 46, FINDS[f.what][1], "#ffffff");
  if (f.what === "splash") {
    paint(g, p, f.x, f.y, 82);
    p.closes = true;
    g.burst(f.x, f.y, p.color, 26);
    g.shine.push({ round: 82, x: f.x, y: f.y, since: g.now });
  } else p[f.what] = LASTS;
}
function somewhere(g) { // where nobody is near
  let best = null;
  for (let i = 0; i < 8; i++) {
    const x = 40 + Math.random() * (g.w - 80), y = 40 + Math.random() * (g.h - 80), room = Math.min(...[...g.players, ...g.finds].map((p) => Math.hypot(p.x - x, p.y - y)));
    if (!best || room > best.room) best = { x, y, room };
  }
  return best;
}

function step(g, dt) {
  for (const p of g.players) {
    const dx = p.at.x - p.x, dy = p.at.y - p.y, d = Math.hypot(dx, dy), on = under(g, { x: p.x + Math.cos(p.dir) * 34, y: p.y + Math.sin(p.dir) * 34 });
    // (One is quick on one's own colour, and slow into that of others.)
    const most = SPEED * (p.fast > 0 ? 1.55 : 1) * (on === p.seat ? 1.15 : on === FREE ? 1 : 0.8), v = Math.min(most, d * 9), k = 1 - Math.exp(-dt * 14);
    p.vx += ((d > 2 ? (dx / d) * v : 0) - p.vx) * k;
    p.vy += ((d > 2 ? (dy / d) * v : 0) - p.vy) * k;
    p.x = clamp(p.x + p.vx * dt, 12, g.w - 12);
    p.y = clamp(p.y + p.vy * dt, 12, g.h - 12);
    if (Math.hypot(p.vx, p.vy) > 30) p.dir = Math.atan2(p.vy, p.vx);
    p.wide = Math.max(0, p.wide - dt);
    p.fast = Math.max(0, p.fast - dt);
    if (p.wide > 0 ? paint(g, p, p.x, p.y, WIDE) : paint(g, p, p.x, p.y, BRUSH, OVER)) p.closes = true;
    for (const f of g.finds) if (Math.hypot(f.x - p.x, f.y - p.y) < 35) { f.gone = true; take(g, p, f); }
    g.finds = g.finds.filter((f) => !f.gone);
    p.look -= dt;
    if (p.closes && p.look <= 0) { p.closes = false; p.look = 0.15; fill(g, p); }
  }
  if ((g.next -= dt) <= 0) {
    g.next = 7;
    if (g.finds.length < 3) { const all = Object.keys(FINDS); g.finds.push({ ...somewhere(g), what: all[Math.floor(Math.random() * all.length)], since: g.now }); }
  }
  g.shine = g.shine.filter((s) => g.now - s.since < 900);
  if ((g.sum -= dt) <= 0 || g.time <= dt * 1.5) { g.sum = 0.25; count(g); }
}

/* ---- the computer ---- */

/* It walks around something that is not its own yet, and comes back to where it began. */
function plan(g, p) {
  let best = null;
  for (let i = 0; i < 5; i++) {
    const w = (70 + Math.random() * 130) * (Math.random() < 0.5 ? -1 : 1), h = (70 + Math.random() * 130) * (Math.random() < 0.5 ? -1 : 1);
    const x = clamp(p.x + w, 16, g.w - 16), y = clamp(p.y + h, 16, g.h - 16), long = Math.abs(x - p.x) + Math.abs(y - p.y) + 60;
    let worth = 0;
    for (let k = 0; k < 14; k++) { const at = { x: p.x + (x - p.x) * Math.random(), y: p.y + (y - p.y) * Math.random() }; if (under(g, at) !== p.seat) worth++; }
    for (const o of g.players) if (o !== p && (o.x - p.x) * (o.x - x) < 0 && (o.y - p.y) * (o.y - y) < 0) worth -= 7;
    worth = (worth * Math.abs((x - p.x) * (y - p.y))) / long;
    if (!best || worth > best.worth) best = { worth, goes: Math.random() < 0.5 ? [[x, p.y], [x, y], [p.x, y], [p.x, p.y]] : [[p.x, y], [x, y], [x, p.y], [p.x, p.y]] };
  }
  return best.goes;
}
function think(g, p) {
  const near = g.finds.find((f) => Math.hypot(f.x - p.x, f.y - p.y) < 110);
  if (near && p.goes[0]?.[2] !== near) p.goes = [[near.x, near.y, near], ...p.goes.filter((w) => !w[2])];
  if (p.goes[0]?.[2]?.gone) p.goes.shift();
  if (!p.goes.length) p.goes = plan(g, p);
  const [x, y] = p.goes[0], d = Math.hypot(x - p.x, y - p.y), much = p.bot ? 20 : 1e9; // (not quite as quick as a hand)
  if (d < 13) p.goes.shift();
  p.at.x = p.x + ((x - p.x) / (d || 1)) * Math.min(d, much);
  p.at.y = p.y + ((y - p.y) / (d || 1)) * Math.min(d, much);
}

/* ---- how it looks ---- */

function ground(c, g) {
  c.fillStyle = "#171b28";
  c.fillRect(0, 0, g.w, g.h);
  const w = g.w / g.cols, h = g.h / g.rows;
  c.beginPath();
  for (let j = 0; j < g.rows; j++) for (let i = 0; i < g.cols; i++) c.roundRect(i * w + 0.7, j * h + 0.7, w - 1.4, h - 1.4, 3);
  const light = c.createLinearGradient(0, 0, g.w, g.h);
  light.addColorStop(0, "#2d3347");
  light.addColorStop(1, "#232838");
  c.fillStyle = light;
  c.fill();
}

/* What lies side by side in one colour, by row. (Only what has changed is looked at again.) */
function runs(g) {
  const { floor, cols, rows } = g;
  for (let j = 0; j < rows; j++) {
    if (!g.stale[j]) continue;
    const all = (g.runs[j] = []);
    for (let i = 0, from = j * cols; i < cols;) {
      const v = floor[from + i], was = i;
      while (i < cols && floor[from + i] === v) i++;
      if (v !== FREE) all.push(v, was, i - was);
    }
    g.stale[j] = 0;
  }
  return g.runs;
}
/* Their letter, and the next one too where somebody else has the same. */
const letter = (p) => (Array.from(p.name.trim())[0] ?? "?").toUpperCase();
const sign = (g, p) => letter(p) + (g.players.some((o) => o !== p && letter(o) === letter(p)) ? (Array.from(p.name.trim())[1] ?? "").toLowerCase() : "");

function painter(c, g, p, first) {
  const wide = p.wide > 0 ? WIDE : BRUSH;
  c.save();
  c.translate(p.x, p.y);
  c.rotate(p.dir);
  c.fillStyle = "#05070c/45";
  c.beginPath(); c.roundRect(9, -wide + 4, 13, wide * 2, 6); c.fill();
  c.beginPath(); c.arc(1, 4, 16, 0, 7); c.fill();
  c.fillStyle = p.color; // the roller, and how wide it paints
  c.strokeStyle = "#ffffff";
  c.lineWidth = 2;
  c.beginPath(); c.roundRect(11, -wide, 12, wide * 2, 6); c.fill(); c.stroke();
  c.restore();
  c.fillStyle = p.color;
  c.beginPath(); c.arc(p.x, p.y, 15, 0, 7); c.fill();
  c.strokeStyle = "#ffffff";
  c.lineWidth = 2.5;
  c.stroke();
  const left = Math.max(p.wide, p.fast) / LASTS;
  if (left > 0) { c.strokeStyle = p.fast > p.wide ? "#ffe14d" : "#ffffff"; c.lineWidth = 3.5; c.beginPath(); c.arc(p.x, p.y, 21, -1.571, -1.571 + left * 6.283); c.stroke(); }
  c.fillStyle = p.ink;
  const text = sign(g, p);
  c.font = `700 ${text.length > 1 ? 13 : 15}px sans`;
  c.textAlign = "center";
  c.textBaseline = "middle";
  c.fillText(text, p.x, p.y + 0.5);
  if (first) g.icon(c, "crown", p.x, p.y - 27, 17, "#ffd23f", true);
  g.name(c, p, p.x, p.y - (first ? 45 : 32));
}
function draw(c, g) {
  const w = g.w / g.cols, h = g.h / g.rows;
  const all = runs(g);
  for (const p of g.players) {
    c.beginPath();
    for (let j = 0; j < all.length; j++) for (let r = all[j], k = 0; k < r.length; k += 3) if (r[k] === p.seat) c.rect(r[k + 1] * w, j * h, r[k + 2] * w, h);
    c.fillStyle = p.color + "/90";
    c.fill();
  }
  c.textAlign = "center";
  c.textBaseline = "middle";
  for (const p of g.players) { // their letter, in the middle of what is theirs
    const m = p.mark;
    if (!m) continue;
    m.x += (m.tx - m.x) * 0.1;
    m.y += (m.ty - m.y) * 0.1;
    m.size += (m.to - m.size) * 0.1;
    if (m.size < 26) continue;
    c.globalAlpha = 0.26 * clamp((g.now - m.since) / 600, 0, 1);
    c.fillStyle = p.ink;
    const text = sign(g, p);
    c.font = `700 ${(m.size * (text.length > 1 ? 0.75 : 1)).toFixed(1)}px sans`;
    c.fillText(text, m.x, m.y);
  }
  c.globalAlpha = 1;
  for (const s of g.shine) { // what was just closed in lights up, from where that was done
    const age = (g.now - s.since) / 900;
    c.fillStyle = "#ffffff";
    if (s.round) { c.globalAlpha = 0.5 * (1 - age) ** 2; c.beginPath(); c.arc(s.x, s.y, s.round * (0.6 + 0.4 * Math.sqrt(age)), 0, 7); c.fill(); continue; }
    for (let k = 0; k < 4; k++) {
      c.beginPath();
      for (const at of s.all) {
        const x = (at % g.cols) * w, y = Math.floor(at / g.cols) * h, t = age * 900 - Math.hypot(x - s.x, y - s.y) * 1.5;
        if (t >= k * 90 && t < (k + 1) * 90) c.rect(x, y, w, h);
      }
      c.globalAlpha = 0.6 - k * 0.15;
      c.fill();
    }
  }
  c.globalAlpha = 1;
  for (const f of g.finds) {
    const t = (g.now - f.since) / 1000, r = 23 * Math.min(1, t * 4) + Math.sin(t * 4) * 1.2;
    c.fillStyle = "#ffffff/25";
    c.beginPath(); c.arc(f.x, f.y, r + 6, 0, 7); c.fill();
    c.fillStyle = "#ffffff";
    c.beginPath(); c.arc(f.x, f.y, r, 0, 7); c.fill();
    g.icon(c, FINDS[f.what][0], f.x, f.y, r * 1.35, "#1a1e2b", f.what === "fast");
  }
  const [first, second] = [...g.players].sort((a, b) => b.points - a.points);
  for (const p of g.players) painter(c, g, p, p === first && p.points > (second?.points ?? 0));
}

export default function Paint({ settings }) {
  const game = useGame({
    players: [1, 8],
    bots: Math.round(clamp(Number(settings.others) || 1, 1, 8)),
    time: clamp(Number(settings.seconds) || 75, 20, 600),
    field: 600,
    fps: 60,
    start,
    join,
    step,
    bot: think,
  });
  return <Game of={game} how="Paint as much as you can. Walk around a piece of the floor to have all of it." back={ground} draw={draw} />;
}
