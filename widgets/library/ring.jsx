export const widget = {
  name: "Out of the ring",
  about: "Bump the others over the edge while the ring gets smaller. For two to eight.",
  icon: "circle-dot",
  kind: "Games",
  size: [480, 560],
  accent: "#9fb4ff",
  settings: {
    rounds: { label: "Rounds", type: "number", value: 5 },
    others: { label: "Players at least, with the computer’s", type: "number", value: 4 },
  },
  sample: { players: [{ name: "Ana", color: "#ff9429", points: 6 }, { name: "Kim", color: "#4299ff", points: 9 }, { name: "Robin", color: "#f561ad", points: 4 }, { name: "Alex", color: "#4dd173", points: 7 }, { name: "Sam", color: "#fad638", points: 5 }], run: 12 },
};

const R = 27;                     // how large one is
const SPEED = 165, GRIP = 3.1;    // a second: how fast one rolls, and how soon
const THRUST = 300, LOAD = 1.5;   // how hard a press pushes, and how long until the next
const BAND = 32;                  // how much of the floor falls at a time
const FIRST = 7, NEXT = 4, WARN = 2; // seconds until the first of it falls, between two of them, and how long one is told before
const MANY = 4, LAST = 10.2, HASTE = 1.6; // with so many it is over so long after the first one is out (who has to watch), and then it falls so fast

const clamp = (v, low, high) => Math.min(Math.max(v, low), high);

/* ---- the rules ---- */

const inside = (g) => g.players.filter((p) => !p.fell);
function start(g) {
  g.cx = g.w / 2;
  g.cy = g.h / 2;
  g.full = Math.min(g.w, g.h) / 2 - 16;
  g.game = 1;
  g.bits = [];
  g.over = 0;
  g.won = null;
  lay(g);
}
function lay(g) { // everybody stands in a ring again, in another order each time
  g.size = g.full;
  g.t = 0;
  g.falls = FIRST;
  g.band = BAND;
  g.many = g.players.length;
  g.watched = 0;
  g.haste = false;
  const n = g.players.length, turn = Math.random() * 7;
  g.players.forEach((p, i) => stand(g, p, turn + (i / n) * 6.283));
}
function stand(g, p, a) {
  Object.assign(p, { x: g.cx + Math.cos(a) * g.full * 0.62, y: g.cy + Math.sin(a) * g.full * 0.62, vx: 0, vy: 0, dir: a + 3.1416, load: 0, rush: 0, dazed: 0, fell: 0, by: null, hit: 0, wait: 0.5, late: false });
  if (p.bot) { p.at.x = p.x; p.at.y = p.y; }
}
function join(g, p) { // (in the middle of a round: they are in for the next one)
  if (p.x !== undefined) return;
  stand(g, p, Math.random() * 7);
  if (g.clock > 0 && g.t > 2) { p.fell = 1e9; p.late = true; }
}

const aim = (g, p) => { // where they want to go: to the pointer, or as the arrows say
  const keys = p.way.x || p.way.y, dx = keys ? p.way.x : p.at.x - p.x, dy = keys ? p.way.y : p.at.y - p.y, d = Math.hypot(dx, dy);
  return d < 1 ? [Math.cos(p.dir), Math.sin(p.dir), 0] : [dx / d, dy / d, keys ? 1e9 : d];
};
function thrust(g, p) {
  if (p.fell || p.load > 0 || g.over) return;
  const [ax, ay] = aim(g, p);
  p.vx = p.vx * 0.4 + ax * THRUST;
  p.vy = p.vy * 0.4 + ay * THRUST;
  p.load = LOAD;
  p.rush = 0.34;
  for (let i = 0; i < 6; i++) g.bits.push({ x: p.x - ax * R, y: p.y - ay * R, vx: -ax * (60 + Math.random() * 90) + (Math.random() - 0.5) * 90, vy: -ay * (60 + Math.random() * 90) + (Math.random() - 0.5) * 90, age: 0, life: 0.45, r: 3 + Math.random() * 4, color: "#ffffff" });
}

/* A finger has to press to steer, and a mouse has not. So it is a tap that counts, and not a press that is held or dragged.
   Only who has been pointing about without a press, as no finger can, does not have to wait until they let go. */
function glides(g) {
  for (const p of g.players) {
    const held = p.down || g.now - (p.let ?? 0) < 120; // (the last bit of a slide comes late)
    if (held) p.free = 0;
    else if (!p.free && p.rest && Math.hypot(p.at.x - p.rest[0], p.at.y - p.rest[1]) > 4) p.free = g.now;
    if (held || p.free || !p.rest) p.rest = [p.at.x, p.at.y];
  }
}
function press(g, p, x, y, e) {
  p.tap = null;
  if (e.button === 2) return; // (also a finger that rests for a second, from the page on a phone)
  if (e.key || (p.free && g.now - p.free > 80)) thrust(g, p); else p.tap = { x, y, at: g.now }; // (a finger comes from nowhere)
}
function release(g, p, x, y, e) {
  const { tap } = p;
  p.tap = null;
  p.let = g.now;
  if (tap && !e.cancelled && g.now - tap.at < 220 && Math.hypot(x - tap.x, y - tap.y) < 12) thrust(g, p);
}

function bump(g, p, o) {
  const dx = o.x - p.x, dy = o.y - p.y, d = Math.hypot(dx, dy) || 1, deep = R * 2 - d;
  if (deep <= 0) return;
  const nx = dx / d, ny = dy / d, v = (p.vx - o.vx) * nx + (p.vy - o.vy) * ny;
  p.x -= (nx * deep) / 2; p.y -= (ny * deep) / 2; o.x += (nx * deep) / 2; o.y += (ny * deep) / 2;
  if (v <= 0) return;
  // (Whoever has just thrust is the heavier one. Nearly all of it is passed on: that is what it is about.)
  const a = p.rush > 0 ? 1.3 : 1, b = o.rush > 0 ? 1.3 : 1, all = (1.85 * v) / (a + b);
  p.vx -= nx * all * b; p.vy -= ny * all * b; o.vx += nx * all * a; o.vy += ny * all * a;
  for (const [q, by, push] of [[p, o, all * b], [o, p, all * a]]) {
    q.by = by;
    q.since = g.now;
    if (push > 90) { q.dazed = Math.max(q.dazed, Math.min(0.3, push / 1100)); q.hit = g.now; }
  }
  if (v > 130) { g.burst(p.x + nx * R, p.y + ny * R, "#ffffff", Math.min(14, v / 35)); g.bits.push({ x: p.x + nx * R, y: p.y + ny * R, age: 0, life: 0.35, ring: clamp(v / 9, 18, 52), color: "#ffffff" }); }
}
function fall(g, p) {
  const by = p.by && g.now - p.since < 2600 && g.players.includes(p.by) ? p.by : null;
  p.fell = g.now;
  g.burst(p.x, p.y, p.color, 16);
  for (const o of inside(g)) { o.points++; if (o !== by) g.float(o.x, o.y - R - 8, "+1", o.color); } // (whoever is still in has got further)
  if (by) { by.points++; g.float(by.x, by.y - R - 8, by.fell ? `${p.name} too: +1` : "+2", by.color); }
}

function step(g, dt) {
  glides(g);
  for (const b of g.bits) { b.age += dt; if (!b.ring && !b.band) { b.x += b.vx * dt; b.y += b.vy * dt; } }
  g.bits = g.bits.filter((b) => b.age < b.life);
  const n = Math.ceil((dt * 700) / 10), h = dt / n;
  for (let i = 0; i < n; i++) {
    const all = inside(g);
    for (const p of all) {
      const [ax, ay, d] = aim(g, p), want = Math.min(SPEED, d * 4), k = 1 - Math.exp(-h * (p.dazed > 0 ? 0.5 : p.rush > 0 ? 0.8 : GRIP));
      p.vx += (ax * want - p.vx) * k;
      p.vy += (ay * want - p.vy) * k;
      p.x += p.vx * h;
      p.y += p.vy * h;
      if (d > 6) p.dir = Math.atan2(ay, ax);
    }
    for (let a = 0; a < all.length; a++) for (let b = 0; b < a; b++) bump(g, all[a], all[b]);
  }
  for (const p of g.players) {
    p.load = Math.max(0, p.load - dt);
    p.rush = Math.max(0, p.rush - dt);
    p.dazed = Math.max(0, p.dazed - dt);
    if (p.fell) { p.x += p.vx * dt * 0.5; p.y += p.vy * dt * 0.5; }
  }
  if (g.over) { // a moment to see who it was
    if ((g.over -= dt) > 0) return;
    g.over = 0;
    if (g.game >= g.rounds) return g.end(best(g));
    g.game++;
    g.won = null;
    lay(g);
    return g.ready();
  }
  g.t += dt;
  const many = inside(g).length;
  if (g.many >= MANY && many < g.many) g.watched += dt;
  if (!g.haste && g.watched > 0 && (many < 3 || g.watched > LAST / 2)) { // the end: all that is left of it in three or four pieces
    g.haste = true;
    g.band = Math.max(BAND, g.size / clamp(1 + Math.floor((LAST - g.watched - WARN) / HASTE), 3, 4));
    g.falls = WARN; // (also if a narrow one was about to: what one is told is to hold)
  }
  if ((g.falls -= dt) <= 0) {
    g.falls = g.haste ? HASTE : NEXT;
    const to = g.size - g.band < 1 ? 0 : g.size - g.band;
    g.bits.push({ band: g.size, to, age: 0, life: 0.8 });
    g.size = to;
  }
  const far = (p) => Math.hypot(p.x - g.cx, p.y - g.cy);
  for (const p of inside(g).sort((a, b) => far(b) - far(a))) if (far(p) > g.size + 4 && inside(g).length > 1) fall(g, p); // (not before one's middle is over the edge)
  const left = inside(g);
  if (left.length < 2) {
    g.over = 1.7;
    g.won = left[0] ?? null;
    if (g.won) { g.won.by = null; g.burst(g.won.x, g.won.y, g.won.color, 26); }
  }
}
const best = (g) => { const most = Math.max(...g.players.map((p) => p.points)); return g.players.filter((p) => p.points === most); };

/* ---- the computer ---- */

/* It keeps to the middle, goes for whoever stands between it and the edge, and is a little late with everything. */
function think(g, p, dt) {
  if (p.fell || (p.wait -= dt) > 0) return;
  p.wait = 0.16 + Math.random() * 0.16;
  const out = Math.hypot(p.x - g.cx, p.y - g.cy), safe = g.falls < WARN ? g.size - g.band : g.size;
  const ahead = { x: p.x + p.vx * 0.35, y: p.y + p.vy * 0.35 }, soon = Math.hypot(ahead.x - g.cx, ahead.y - g.cy);
  if (soon > safe - R * 1.1) { // back, and with a push if it is late for that
    p.at.x = g.cx;
    p.at.y = g.cy;
    if (soon > safe - 4 && !p.load && Math.random() < 0.6) thrust(g, p);
    return;
  }
  let best = null, most = -1e9;
  for (const o of inside(g)) {
    if (o === p) continue;
    const d = Math.hypot(o.x - p.x, o.y - p.y), edge = Math.hypot(o.x - g.cx, o.y - g.cy), worth = edge - out - d * 0.7 + Math.random() * 60;
    if (worth > most) { most = worth; best = o; }
  }
  if (!best) { p.at.x = g.cx; p.at.y = g.cy; return; }
  const late = 0.16, x = best.x + best.vx * late + (Math.random() - 0.5) * 30, y = best.y + best.vy * late + (Math.random() - 0.5) * 30, d = Math.hypot(x - p.x, y - p.y) || 1;
  const nx = (x - p.x) / d, ny = (y - p.y) / d, outward = ((x - g.cx) * nx + (y - g.cy) * ny) / (Math.hypot(x - g.cx, y - g.cy) || 1);
  if (outward > 0.1 || Math.hypot(x - g.cx, y - g.cy) < 50) { // it pushes that one outwards from there
    p.at.x = x;
    p.at.y = y;
    if (!p.load && d < 150 && Math.random() < 0.5) thrust(g, p);
  } else { // it goes round to the inner side first
    p.at.x = x + (g.cx - x) * 0.45;
    p.at.y = y + (g.cy - y) * 0.45;
  }
}

/* ---- how it looks ---- */

/* Their letter, and the next one too where somebody else has the same. */
const first = (p) => (Array.from(p.name.trim())[0] ?? "?").toUpperCase();
const sign = (g, p) => first(p) + (g.players.some((o) => o !== p && first(o) === first(p)) ? (Array.from(p.name.trim())[1] ?? "").toLowerCase() : "");

function ground(c, g) {
  const sky = c.createRadialGradient(g.cx, g.cy, 40, g.cx, g.cy, Math.max(g.w, g.h) * 0.75);
  sky.addColorStop(0, "#1a1740");
  sky.addColorStop(1, "#0b0c1c");
  c.fillStyle = sky;
  c.fillRect(0, 0, g.w, g.h);
  let s = 7;
  const next = () => (s = (s * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < 70; i++) { c.fillStyle = `#cfd8ff/${Math.round(12 + next() * 38)}`; c.beginPath(); c.arc(next() * g.w, next() * g.h, 0.6 + next() * 1.3, 0, 7); c.fill(); }
}

function floor(c, g) {
  const { cx, cy, size } = g, warn = g.falls < WARN && g.phase !== "lobby" && !g.over;
  for (const b of g.bits) if (b.band) { // what has just come off sinks away
    const k = b.age / b.life;
    c.globalAlpha = (1 - k) * 0.8;
    c.strokeStyle = "#39426e";
    c.lineWidth = (b.band - b.to) * (1 - k * 0.6);
    c.beginPath(); c.arc(cx, cy + k * 16, ((b.band + b.to) / 2) * (1 - k * 0.07), 0, 7); c.stroke();
    c.globalAlpha = 1;
  }
  if (size <= 0) return;
  c.fillStyle = "#1d2343"; // (its side, as it is a little thick)
  c.beginPath(); c.arc(cx, cy + 9, size, 0, 7); c.fill();
  c.fillStyle = "#3d4776";
  c.beginPath(); c.arc(cx, cy, size, 0, 7); c.fill();
  for (let r = size - BAND, i = 1; r > 4; r -= BAND, i++) { c.fillStyle = i % 2 ? "#455186" : "#3d4776"; c.beginPath(); c.arc(cx, cy, r, 0, 7); c.fill(); }
  if (warn) {
    const k = 1 - g.falls / WARN;
    c.strokeStyle = "#ff6b5e";
    c.globalAlpha = 0.25 + 0.5 * k;
    const wide = Math.min(g.band, size);
    c.lineWidth = wide;
    c.beginPath(); c.arc(cx, cy, size - wide / 2, 0, 7); c.stroke();
    c.globalAlpha = 1;
  }
  c.strokeStyle = warn ? "#ffb3a8" : "#b9c6ff";
  c.lineWidth = 2.5;
  c.beginPath(); c.arc(cx, cy, size, 0, 7); c.stroke();
}

function piece(c, g, p, first) {
  const k = p.fell ? clamp(1 - (g.now - p.fell) / 650, 0, 1) : 1, r = R * (0.35 + 0.65 * k);
  if (k <= 0) return;
  c.globalAlpha = k;
  if (!p.fell) { c.fillStyle = "#0a0c1a/45"; c.beginPath(); c.arc(p.x + 2, p.y + 6, r, 0, 7); c.fill(); }
  if (p.rush > 0) { // what it leaves behind
    const v = Math.hypot(p.vx, p.vy) || 1;
    c.fillStyle = p.color;
    for (const [far, a] of [[16, 0.4], [30, 0.2]]) { c.globalAlpha = k * a; c.beginPath(); c.arc(p.x - (p.vx / v) * far, p.y - (p.vy / v) * far, r * (1 - far / 80), 0, 7); c.fill(); }
    c.globalAlpha = k;
  }
  const lit = clamp(1 - (g.now - (p.hit || -1e9)) / 180, 0, 1);
  c.fillStyle = p.color; // a rubber ring, and a lid with their letter
  c.beginPath(); c.arc(p.x, p.y, r, 0, 7); c.fill();
  c.fillStyle = "#000000/30";
  c.beginPath(); c.arc(p.x, p.y, r, 0, 7); c.fill();
  c.fillStyle = p.color;
  c.beginPath(); c.arc(p.x, p.y, r - 6, 0, 7); c.fill();
  if (lit) { c.fillStyle = "#ffffff"; c.globalAlpha = lit * 0.7; c.beginPath(); c.arc(p.x, p.y, r, 0, 7); c.fill(); c.globalAlpha = k; }
  if (!p.fell) {
    const ready = 1 - p.load / LOAD; // how far it has loaded, around it; and where it would go
    c.strokeStyle = ready >= 1 ? "#ffffff" : "#ffffff/70";
    c.lineWidth = 3;
    c.beginPath(); c.arc(p.x, p.y, r - 2.5, p.dir - ready * 3.1416, p.dir + ready * 3.1416); c.stroke();
    if (ready >= 1) {
      const a = p.dir, far = r + 9;
      c.fillStyle = "#ffffff";
      c.beginPath(); c.moveTo(p.x + Math.cos(a) * far, p.y + Math.sin(a) * far); c.lineTo(p.x + Math.cos(a + 0.3) * (r + 1), p.y + Math.sin(a + 0.3) * (r + 1)); c.lineTo(p.x + Math.cos(a - 0.3) * (r + 1), p.y + Math.sin(a - 0.3) * (r + 1)); c.closePath(); c.fill();
    }
  }
  c.fillStyle = p.ink;
  c.font = `700 ${(17 * r) / R}px sans`;
  c.textAlign = "center";
  c.textBaseline = "middle";
  c.fillText(sign(g, p), p.x, p.y + 0.5);
  c.globalAlpha = 1;
  if (p.fell) return;
  if (first) g.icon(c, "crown", p.x, p.y - R - 11, 18, "#ffd23f", true);
  g.name(c, p, p.x, p.y - R - (first ? 29 : 17));
}

function draw(c, g) {
  floor(c, g);
  for (const b of g.bits) {
    if (b.band) continue;
    const k = b.age / b.life;
    c.globalAlpha = (1 - k) * (b.ring ? 0.8 : 0.5);
    if (b.ring) { c.strokeStyle = b.color; c.lineWidth = 4 * (1 - k); c.beginPath(); c.arc(b.x, b.y, b.ring * (0.3 + 0.7 * k), 0, 7); c.stroke(); } else { c.fillStyle = b.color; c.beginPath(); c.arc(b.x, b.y, b.r * (1 - k * 0.5), 0, 7); c.fill(); }
  }
  c.globalAlpha = 1;
  const late = g.players.filter((p) => p.late);
  for (const p of g.players) if (p.fell && !p.late) piece(c, g, p);
  for (const p of g.players) if (!p.fell) piece(c, g, p, p === g.won);
  c.textBaseline = "middle";
  if (g.over && g.won) { // (where they are not)
    c.globalAlpha = clamp((1.7 - g.over) * 5, 0, 1);
    c.font = "700 30px sans";
    c.textAlign = "center";
    c.fillStyle = g.won.color;
    c.fillText(g.won.name, g.cx, g.cy + (g.won.y > g.cy ? -124 : 92));
    c.font = "600 15px sans";
    c.fillStyle = "#ffffff/80";
    c.fillText(`is the last one in round ${g.game}`, g.cx, g.cy + (g.won.y > g.cy ? -124 : 92) + 27);
    c.globalAlpha = 1;
  }
  c.font = "600 14px sans";
  c.textAlign = "left";
  c.fillStyle = "#ffffff/60";
  c.fillText(`Round ${g.game} of ${g.rounds}`, 14, 18);
  if (late.length) { c.textAlign = "right"; c.fillText(`Next round: ${late.map((p) => p.name).join(", ")}`, g.w - 14, 18); }
}

export default function Ring({ settings }) {
  const rounds = Math.round(clamp(Number(settings.rounds) || 5, 1, 20));
  const game = useGame({
    players: [2, 8],
    bots: Math.round(clamp(Number(settings.others) || 2, 2, 8)),
    fps: 60,
    field: 600,
    start(g) { g.rounds = rounds; start(g); },
    join,
    step,
    press,
    release,
    bot: think,
  });
  return <Game of={game} how="Point or drag to steer, and tap to thrust. Push the others over the edge." back={ground} draw={draw} />;
}
