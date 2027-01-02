export const widget = {
  name: "Fireflies",
  about: "Throw the die and bring your four lights around the pond and home. For two to four, or one against the computer.",
  icon: "dice-5",
  kind: "Games",
  size: [460, 560],
  accent: "#ffe08a",
  settings: { least: { label: "At least this many play", type: "choice", options: [2, 3, 4], value: 2 } },
  sample: { players: [{ name: "Ana", color: "#ff9429" }, { name: "Kim", color: "#4299ff" }, { name: "Robin", color: "#f561ad" }, { name: "Alex", color: "#4dd173" }], run: 150 },
};

/* A light begins at 0, in the grass. 1 to 24 are the leaves around the pond, 25 is home. */
const AROUND = 24, SIDE = AROUND / 4, HOME = AROUND + 1, LIGHTS = 4;
const WIDE = 480, TALL = 550, MX = WIDE / 2, MY = TALL / 2;
const THROW = 620, STEP = 70; // ms: for the die, and from leaf to leaf

/* ---- where everything is ---- */

/* The leaves lie on a round square, six from corner to corner, clockwise from the bottom left. */
const LEAVES = (() => {
  const rx = 198, ry = 226, all = [], at = (a) => { const c = Math.cos(a), s = Math.sin(a), k = Math.pow(Math.abs(c) ** 2.7 + Math.abs(s) ** 2.7, -1 / 2.7); return [MX + rx * k * c, MY + ry * k * s]; };
  for (let side = 0; side < 4; side++) {
    const steps = 400, points = Array.from({ length: steps + 1 }, (_, i) => at(Math.PI * (0.75 + side / 2 + i / steps / 2))), far = [0];
    for (let i = 1; i <= steps; i++) far.push(far[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
    for (let n = 0; n < SIDE; n++) all.push(points[far.findIndex((d) => d >= (far[steps] * n) / SIDE)]);
  }
  return all;
})();
/* The flowers, where nobody is caught: in the middle of each side, and with three or four also in the corners. (Otherwise it would take too long.) */
const safe = (g, leaf) => leaf % SIDE === SIDE / 2 || (g.players.length > 2 && leaf % SIDE === 0);
/* A corner for each: two sit across from each other. */
const corner = (g, p) => (g.players.length === 2 ? p.seat * 2 : p.seat);
const SIDES = [[-1, 1], [-1, -1], [1, -1], [1, 1]];
const grass = (q) => [MX + SIDES[q][0] * 193, MY + SIDES[q][1] * 213];
const lantern = (q) => [MX + SIDES[q][0] * 92, MY + SIDES[q][1] * 108];
const leafOf = (g, p, n) => (corner(g, p) * SIDE + n - 1) % AROUND;
const four = (i, d) => [i % 2 ? d : -d, i < 2 ? -d : d];

/* Where light i of p is, if it is at n. */
function spot(g, p, i, n) {
  if (n > 0 && n < HOME) return LEAVES[leafOf(g, p, n)];
  const [x, y] = n ? lantern(corner(g, p)) : grass(corner(g, p)), [dx, dy] = n ? four(i, 11) : four(i, 15);
  return [x + dx, y + dy + (n ? 3 : 0)];
}

/* ---- the rules ---- */

/* What can be done with the number on the die: one for each place where somebody of theirs is. */
function choices(g, p) {
  if (!g.die || g.step !== "go") return [];
  return [...new Set(p.lights)].filter((n) => n < HOME).map((n) => {
    const to = Math.min(n + g.die.n, HOME), leaf = to < HOME ? leafOf(g, p, to) : -1;
    const hits = leaf < 0 || safe(g, leaf) ? [] : g.players.flatMap((o) => (o === p ? [] : o.lights.flatMap((m, i) => (m > 0 && m < HOME && leafOf(g, o, m) === leaf ? [{ seat: o.seat, i, n: m }] : []))));
    return { i: p.lights.lastIndexOf(n), n, to, hits };
  });
}

let drawn = false; // (for the picture in the list nothing takes any time)
const after = (g, ms, fn) => (drawn ? fn() : g.later(ms, fn));

function roll(g, p) {
  g.die = { n: 1 + Math.floor(Math.random() * 6), seat: p.seat, since: g.now, turn: Math.random() * 6 };
  g.step = "go";
  g.flown = null;
  g.animate(THROW + 60);
  after(g, THROW, () => {
    const all = choices(g, p);
    if (p.bot || p.away || drawn) return go(g, p, pick(g, p, all));
    // (Nothing to choose: it goes by itself in a moment, or at a press.)
    if (all.length === 1) { const { die } = g; setTimeout(() => { if (g.die === die && g.step === "go" && g.turn === p && g.phase === "play") g.later(0, () => go(g, p, all[0])); }, 350); }
  });
}

function go(g, p, c) {
  const again = g.die.n === 6, ms = 140 + STEP * (c.to - c.n);
  g.step = "fly";
  p.lights[c.i] = c.to;
  g.flown = { seat: p.seat, i: c.i, from: c.n, to: c.to, since: g.now, ms, hits: c.hits };
  g.animate(ms + 700);
  after(g, ms, () => {
    const [x, y] = spot(g, p, c.i, c.to);
    for (const h of c.hits) g.players.find((o) => o.seat === h.seat).lights[h.i] = 0;
    if (c.hits.length) { g.burst(x, y, "#ffffff", 16); g.float(Math.max(95, Math.min(WIDE - 95, x)), y - 26, `${p.name} caught ${g.players.find((o) => o.seat === c.hits[0].seat).name}`, p.color); }
    if (c.to === HOME) { p.points++; g.burst(x, y, p.color, 22); g.float(x, y - 34, p.points === LIGHTS ? "All home" : "Home", p.color); }
    if (p.points === LIGHTS) { g.step = "over"; return after(g, 900, () => g.end(p)); }
    if (again) g.float(MX, MY - 44, "Six: once more", p.color);
    g.step = "roll";
    if (!again) g.next();
    if (!drawn && g.turn.bot) { const next = g.turn; g.later(again ? 420 : c.hits.length ? 420 : 170, () => { if (next.bot && g.turn === next) bot(g, next); }); }
  });
}

/* ---- the computer ---- */

/* How likely it is that one of theirs is caught on a leaf before it is their turn again. */
function danger(g, p, leaf) {
  if (safe(g, leaf)) return 0;
  let miss = 1;
  for (const o of g.players) if (o !== p) for (let n = 1; n <= 6; n++) if (o.lights.some((m) => m + n < HOME && leafOf(g, o, m + n) === leaf)) miss *= 5 / 6;
  return 1 - miss;
}
function pick(g, p, all) {
  const worth = (c) => {
    let v = Math.random() * 7 + c.n * 0.12;
    if (c.to === HOME) v += 16;
    else v -= danger(g, p, leafOf(g, p, c.to)) * (4 + c.to);
    if (c.n) v += danger(g, p, leafOf(g, p, c.n)) * (4 + c.n);
    else v += 2;
    for (const h of c.hits) v += 9 + h.n;
    return v;
  };
  return all.map((c) => [worth(c), c]).reduce((a, b) => (b[0] > a[0] ? b : a))[1];
}
function bot(g, p) {
  drawn = !p.bot && !p.away;
  if (g.step === "go") go(g, p, pick(g, p, choices(g, p)));
  else if (g.step === "roll") roll(g, p);
  drawn = false;
}

/* ---- what one does ---- */

/* The one that is meant: that is nearest, or where it would come to is. If there is only one, always that. */
function aim(g, p, x, y) {
  const all = choices(g, p);
  if (all.length < 2) return all[0] ?? null;
  const near = (c) => Math.min(...[c.n, c.to].map((n, k) => { const [a, b] = n && n < HOME ? spot(g, p, c.i, n) : n ? lantern(corner(g, p)) : grass(corner(g, p)); return Math.hypot(a - x, b - y) + k * 6; }));
  const best = all.map((c) => [near(c), c]).reduce((a, b) => (b[0] < a[0] ? b : a));
  return best[0] < 74 ? best[1] : null;
}
function press(g) { if (g.step === "roll") { g.shaken = g.now; g.animate(3000); } } // (it is shaken for as long as they hold it)
function release(g, p, x, y, e) {
  if (e.cancelled) return;
  if (g.step === "roll") return roll(g, p);
  const c = g.step === "go" && aim(g, p, x, y);
  if (c) go(g, p, c);
}
function way(g, p, x, y) { // by the keys: from one that can go to the next
  const all = choices(g, p), at = aim(g, p, p.at.x, p.at.y);
  if (!all.length) return;
  const next = all[(all.findIndex((c) => c.n === at?.n) + (x + y > 0 ? 1 : -1) + all.length) % all.length];
  [p.at.x, p.at.y] = next.n ? spot(g, p, next.i, next.n) : grass(corner(g, p));
}

/* ---- how it looks ---- */

function ground(c, g) {
  const night = c.createLinearGradient(0, 0, 0, TALL);
  night.addColorStop(0, "#12283a");
  night.addColorStop(1, "#10291f");
  c.fillStyle = night;
  c.fillRect(0, 0, WIDE, TALL);
  // The pond, with the moon in it.
  const water = c.createRadialGradient(MX, MY - 30, 20, MX, MY, 210);
  water.addColorStop(0, "#24506a");
  water.addColorStop(0.7, "#173a50");
  water.addColorStop(1, "#173a50/0");
  c.fillStyle = water;
  c.beginPath(); c.ellipse(MX, MY, 200, 226, 0, 0, 7); c.fill();
  c.strokeStyle = "#bfe3ff/9"; c.lineWidth = 2;
  for (const r of [66, 92, 124]) { c.beginPath(); c.ellipse(MX, MY, r, r * 0.94, 0, 0, 7); c.stroke(); }
  // The way around.
  c.strokeStyle = "#ffffff/7"; c.lineWidth = 12; c.lineJoin = "round";
  c.beginPath();
  LEAVES.forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y)));
  c.closePath(); c.stroke();
  for (const p of g.players) { // how one comes out of the grass, and into the lantern
    const q = corner(g, p), [lx, ly] = lantern(q);
    c.strokeStyle = p.color + "/70"; c.lineWidth = 4; c.lineCap = "round"; c.setLineDash([1, 9]);
    c.beginPath(); c.moveTo(...grass(q)); c.lineTo(...spot(g, p, 0, 1)); c.moveTo(...spot(g, p, 0, AROUND)); c.lineTo(lx, ly + 4); c.stroke(); c.setLineDash([]);
  }
  LEAVES.forEach(([x, y], i) => {
    const turn = Math.atan2(y - MY, x - MX);
    if (safe(g, i)) {
      for (let k = 0; k < 7; k++) { const a = turn + (k * Math.PI * 2) / 7; c.fillStyle = k % 2 ? "#e9dcff" : "#f7f0ff"; c.beginPath(); c.ellipse(x + Math.cos(a) * 13.5, y + Math.sin(a) * 13.5, 11, 8, a, 0, 7); c.fill(); }
      c.fillStyle = "#ffd76b"; c.beginPath(); c.arc(x, y, 7, 0, 7); c.fill();
      return;
    }
    c.fillStyle = "#000000/22"; c.beginPath(); c.arc(x + 1, y + 3, 19, 0, 7); c.fill();
    c.fillStyle = i % 2 ? "#3c7a58" : "#35704f";
    c.beginPath(); c.moveTo(x, y); c.arc(x, y, 19, turn + 0.28, turn + 6.0); c.closePath(); c.fill();
    c.strokeStyle = "#a9e2bd/30"; c.lineWidth = 1.4;
    c.beginPath(); for (const a of [1.6, 2.6, 3.6, 4.6]) { c.moveTo(x, y); c.lineTo(x + Math.cos(turn + a) * 14, y + Math.sin(turn + a) * 14); } c.stroke();
  });
  for (const p of g.players) {
    const q = corner(g, p), [x, y] = grass(q), [lx, ly] = lantern(q);
    // Their grass.
    c.fillStyle = "#0c1f19/85"; c.beginPath(); c.arc(x, y, 37, 0, 7); c.fill();
    c.strokeStyle = p.color + "/60"; c.lineWidth = 2; c.stroke();
    c.strokeStyle = "#4f9a6c/70"; c.lineWidth = 2; c.lineCap = "round";
    c.beginPath(); for (let k = -4; k <= 4; k++) { c.moveTo(x + k * 7, y + 33 - Math.abs(k) * 2.2); c.quadraticCurveTo(x + k * 7, y + 22, x + k * 8.6 + (k % 2) * 3, y + 15 - (k % 3) * 4); } c.stroke();
    // Their lantern.
    c.strokeStyle = "#dbe7f2/70"; c.lineWidth = 2.5; c.beginPath(); c.arc(lx, ly - 33, 9, Math.PI, 0); c.stroke();
    c.fillStyle = "#dbe7f2/12"; c.beginPath(); c.roundRect(lx - 27, ly - 26, 54, 58, 14); c.fill();
    c.strokeStyle = "#dbe7f2/50"; c.lineWidth = 2; c.stroke();
    c.fillStyle = p.color; c.beginPath(); c.roundRect(lx - 19, ly - 33, 38, 9, 4); c.fill();
    c.beginPath(); c.roundRect(lx - 23, ly + 29, 46, 8, 4); c.fill();
    c.strokeStyle = "#ffffff/20"; c.lineWidth = 1.5; c.setLineDash([2, 3]);
    for (let i = 0; i < LIGHTS; i++) { const [a, b] = spot(g, p, i, HOME); c.beginPath(); c.arc(a, b, 7.5, 0, 7); c.stroke(); }
    c.setLineDash([]);
  }
}

/* One of them: a light with a head and two wings, and the letter of whose it is. */
function fly(c, p, x, y, size, { up = 0, dark = 0, letter = true } = {}) {
  const r = 14 * size;
  if (!dark) { const glow = c.createRadialGradient(x, y, r * 0.5, x, y, r * 2.1); glow.addColorStop(0, p.color + "/60"); glow.addColorStop(1, p.color + "/0"); c.fillStyle = glow; c.beginPath(); c.arc(x, y, r * 2.1, 0, 7); c.fill(); }
  const spread = 0.5 + up;
  c.fillStyle = "#eaf6ff/70";
  for (const s of [-1, 1]) { c.beginPath(); c.ellipse(x + s * r * 0.72, y - r * 0.86, r * 0.72, r * 0.36, s * -spread, 0, 7); c.fill(); }
  c.fillStyle = "#1a2030"; c.beginPath(); c.arc(x, y - r * 0.95, r * 0.42, 0, 7); c.fill();
  c.fillStyle = dark ? "#5b6478" : p.color; c.beginPath(); c.arc(x, y, r, 0, 7); c.fill();
  c.strokeStyle = dark ? "#ffffff/20" : "#ffffff/75"; c.lineWidth = 1.6 * size; c.stroke();
  if (!letter) return;
  c.fillStyle = dark ? "#ffffff/60" : p.ink; c.font = `700 ${13.5 * size}px sans`; c.textAlign = "center"; c.textBaseline = "middle";
  c.fillText(p.sign, x, y + 0.5);
}

/* The die: a cube that is turned in space, of which one sees the sides that look this way. */
const turnX = (a) => [[1, 0, 0], [0, Math.cos(a), -Math.sin(a)], [0, Math.sin(a), Math.cos(a)]];
const turnY = (a) => [[Math.cos(a), 0, Math.sin(a)], [0, 1, 0], [-Math.sin(a), 0, Math.cos(a)]];
const turnZ = (a) => [[Math.cos(a), -Math.sin(a), 0], [Math.sin(a), Math.cos(a), 0], [0, 0, 1]];
const times = (a, b) => a.map((row) => [0, 1, 2].map((j) => row[0] * b[0][j] + row[1] * b[1][j] + row[2] * b[2][j]));
const turned = (m, [x, y, z]) => m.map((r) => r[0] * x + r[1] * y + r[2] * z);
const FACES = [[1, [0, 0, 1], [1, 0, 0], [0, 1, 0]], [6, [0, 0, -1], [1, 0, 0], [0, 1, 0]], [2, [0, 1, 0], [1, 0, 0], [0, 0, 1]], [5, [0, -1, 0], [1, 0, 0], [0, 0, 1]], [3, [1, 0, 0], [0, 1, 0], [0, 0, 1]], [4, [-1, 0, 0], [0, 1, 0], [0, 0, 1]]];
const SHOWS = { 1: turnX(0), 6: turnX(Math.PI), 2: turnX(Math.PI / 2), 5: turnX(-Math.PI / 2), 3: turnY(-Math.PI / 2), 4: turnY(Math.PI / 2) };
const DOTS = { 1: [[0, 0]], 2: [[-1, -1], [1, 1]], 3: [[-1, -1], [0, 0], [1, 1]], 4: [[-1, -1], [1, -1], [-1, 1], [1, 1]], 5: [[-1, -1], [1, -1], [0, 0], [-1, 1], [1, 1]], 6: [[-1, -1], [1, -1], [-1, 0], [1, 0], [-1, 1], [1, 1]] };
function die(c, x, y, half, n, spin, color, ink, alpha) {
  const m = times(times(turnX(0.42), turnY(-0.36)), times(spin, SHOWS[n]));
  c.globalAlpha = alpha;
  for (const [value, normal, u, v] of FACES) {
    const [nx, ny, nz] = turned(m, normal), [ux, uy] = turned(m, u), [vx, vy] = turned(m, v);
    if (nz < 0.02) continue;
    c.save();
    c.transform(ux * half, uy * half, vx * half, vy * half, x + nx * half, y + ny * half);
    c.lineJoin = "round";
    c.fillStyle = c.strokeStyle = color; c.lineWidth = 0.34;
    c.beginPath(); c.rect(-0.84, -0.84, 1.68, 1.68); c.fill(); c.stroke();
    const light = nz * 0.75 - ny * 0.55 - nx * 0.25;
    c.fillStyle = c.strokeStyle = light > 0.6 ? `#ffffff/${Math.round((light - 0.6) * 60)}` : `#000000/${Math.round((0.6 - light) * 55)}`;
    c.fill(); c.stroke();
    c.fillStyle = ink;
    for (const [a, b] of DOTS[value]) { c.beginPath(); c.arc(a * 0.5, b * 0.5, 0.19, 0, 7); c.fill(); }
    c.restore();
  }
  c.globalAlpha = 1;
}

const smooth = (k) => k * k * (3 - 2 * k);
/* How far along the way from leaf to leaf it has come. */
function along(points, k) {
  const at = Math.min(k, 0.9999) * (points.length - 1), i = Math.floor(at), [x1, y1] = points[i], [x2, y2] = points[i + 1];
  return [x1 + (x2 - x1) * (at - i), y1 + (y2 - y1) * (at - i)];
}

function draw(c, g) {
  const part = (since, ms) => { const t = g.now - since; return t < 0 || t > ms ? 1 : t / ms; }, by = (seat) => g.players.find((p) => p.seat === seat);
  const turn = g.phase === "play" && !g.turn.bot && !g.turn.away ? g.turn : null, f = g.flown, k = f ? part(f.since, f.ms) : 1, back = f?.hits.length ? part(f.since + f.ms, 480) : 1;
  const first = (p) => p.name.slice(0, 1).toUpperCase(), rolling = g.die && part(g.die.since, THROW);
  for (const p of g.players) p.sign = g.players.some((o) => o !== p && first(o) === first(p)) ? first(p) + p.name.slice(1, 2).toLowerCase() : first(p);
  // Whose turn it is: their corner is lit. And what has come home shines.
  for (const p of g.players) {
    const q = corner(g, p), [x, y] = grass(q), [lx, ly] = lantern(q), home = p.lights.filter((n, i) => n === HOME && !(k < 1 && f.seat === p.seat && f.i === i)).length;
    if (g.turn === p && g.phase === "play") { c.strokeStyle = p.color; c.lineWidth = 4; c.beginPath(); c.arc(x, y, 37, 0, 7); c.stroke(); c.strokeStyle = p.color + "/30"; c.lineWidth = 9; c.beginPath(); c.arc(x, y, 42, 0, 7); c.stroke(); }
    if (home) { const r = 42 + home * 9, glow = c.createRadialGradient(lx, ly, 8, lx, ly, r); glow.addColorStop(0, p.color + "/" + (20 + home * 14)); glow.addColorStop(1, p.color + "/0"); c.fillStyle = glow; c.beginPath(); c.arc(lx, ly, r, 0, 7); c.fill(); }
  }
  // Where those that can go would come to.
  const all = turn && g.step === "go" && rolling >= 1 ? choices(g, turn) : [], meant = all.length ? aim(g, turn, turn.at.x, turn.at.y) : null;
  for (const o of all) {
    const on = meant?.n === o.n, points = [];
    for (let n = o.n; n <= o.to; n++) points.push(n ? spot(g, turn, o.i, n) : grass(corner(g, turn)));
    c.strokeStyle = turn.color + (on ? "" : "/45"); c.lineWidth = on ? 6 : 3; c.lineCap = c.lineJoin = "round"; c.setLineDash(on ? [] : [1, 8]);
    c.beginPath(); points.forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y))); c.stroke(); c.setLineDash([]);
    const [x, y] = points[points.length - 1];
    c.fillStyle = turn.color + (on ? "/55" : "/20"); c.beginPath(); c.arc(x, y, on ? 23 : 20, 0, 7); c.fill();
    c.strokeStyle = on ? "#ffffff" : turn.color; c.lineWidth = on ? 3.5 : 2.5; c.stroke();
    if (o.hits.length) { c.strokeStyle = "#ff5a68"; c.lineWidth = 3.5; c.beginPath(); c.arc(x, y, on ? 27 : 24, 0, 7); c.stroke(); } // (somebody is there)
  }
  // Everybody’s lights: those on the same leaf beside each other.
  const places = new Map();
  for (const p of g.players) p.lights.forEach((n, i) => {
    if (k < 1 && f.seat === p.seat && f.i === i) return;
    const hit = f?.hits.find((h) => h.seat === p.seat && h.i === i);
    if (hit && back < 1 && k >= 1) return;
    const [x, y] = spot(g, p, i, n), key = `${Math.round(x)} ${Math.round(y)}`;
    if (!places.has(key)) places.set(key, []);
    places.get(key).push({ p, i, n, x, y });
  });
  for (const list of places.values()) list.forEach(({ p, i, n, x, y }, at) => {
    const many = list.length, [dx, dy] = many < 2 ? [0, 0] : many === 2 ? [at ? 10 : -10, at ? 5 : -5] : four(at % 4, 11), size = n === HOME ? 0.62 : n === 0 ? 0.8 : many > 1 ? 0.82 : 1;
    const can = turn === p && all.some((o) => o.n === n);
    if (can) { c.fillStyle = "#ffffff"; c.beginPath(); c.arc(x + dx, y + dy, 14 * size + (meant?.n === n ? 5.5 : 3), 0, 7); c.fill(); }
    fly(c, p, x + dx, y + dy, size, { letter: n !== HOME });
  });
  if (f && k < 1) { // on its way
    const p = by(f.seat), points = [];
    for (let n = f.from; n <= f.to; n++) points.push(spot(g, p, f.i, n));
    for (let t = 5; t > 0; t--) { const [x, y] = along(points, smooth(Math.max(k - t * 0.05, 0))); c.fillStyle = `${p.color}/${34 - t * 6}`; c.beginPath(); c.arc(x, y - 8 * Math.sin(Math.PI * k), 11 - t * 1.3, 0, 7); c.fill(); }
    const [x, y] = along(points, smooth(k)), high = Math.sin(Math.PI * k);
    fly(c, p, x, y - 8 * high, 1 + 0.3 * high, { up: Math.sin(g.now / 22) * 0.45 });
  }
  if (f && k >= 1 && back < 1) for (const h of f.hits) { // back to the grass, in the dark
    const p = by(h.seat), [x1, y1] = spot(g, p, h.i, h.n), [x2, y2] = spot(g, p, h.i, 0), t = smooth(back);
    fly(c, p, x1 + (x2 - x1) * t, y1 + (y2 - y1) * t - Math.sin(Math.PI * t) * 46, 1, { dark: 1, up: Math.sin(g.now / 22) * 0.45 });
  }
  for (const p of g.players) { const [x, y] = grass(corner(g, p)); g.name(c, p, x, y + (y > MY ? 49 : -49)); }
  // The die, in the colour of who has it.
  const has = g.step === "roll" ? g.turn : by(g.die?.seat) ?? g.turn;
  if (!has) return;
  const held = turn && g.step === "roll" && turn.down, [fx, fy] = lantern(corner(g, has));
  let x = MX, y = MY - 6, n = g.die?.n ?? 6, spin = turnZ(0), high = 0;
  if (held) { const t = g.now - g.shaken; x += Math.sin(t / 31) * 5; y += Math.cos(t / 23) * 5; high = 12; spin = times(turnZ(Math.sin(t / 60) * 0.5), turnX(Math.sin(t / 47) * 0.6)); } else if (rolling < 1 && g.step !== "roll") {
    const t = rolling, left = (1 - t) ** 2;
    x = fx + (MX - fx) * (1 - left); y = fy + (MY - 6 - fy) * (1 - left);
    high = Math.abs(Math.cos(t * Math.PI * 2.5)) * 46 * (1 - t);
    spin = times(turnZ(left * (3 + g.die.turn)), times(turnX(left * 11), turnY(left * (5 + g.die.turn))));
  }
  c.fillStyle = `#000000/${Math.round(34 - high * 0.4)}`; c.beginPath(); c.ellipse(x + 2, y + 27, 27 + high * 0.15, 10, 0, 0, 7); c.fill();
  die(c, x, y - high, 20, n, spin, has.color, has.ink, 1);
  const say = !turn ? "" : g.step === "roll" ? (held ? "Let go" : "Press to throw") : g.step === "go" && rolling >= 1 && all.length > 1 ? "Who flies?" : "";
  if (say) { c.fillStyle = "#ffffff/85"; c.font = "600 14px sans"; c.textAlign = "center"; c.textBaseline = "middle"; c.fillText(say, MX, MY + 46); }
}

export default function Fireflies({ settings }) {
  const game = useGame({
    players: [2, 4],
    bots: Number(settings.least),
    turns: true,
    field: [WIDE, TALL],
    start(g) {
      for (const p of g.players) p.lights = Array(LIGHTS).fill(0);
      Object.assign(g, { step: "roll", die: null, flown: null, shaken: 0 });
    },
    press,
    release,
    way,
    bot,
  });
  return <Game of={game} how="Throw the die, then choose who flies. Land on somebody, and they begin again. First with all four home wins." back={ground} draw={draw} />;
}
