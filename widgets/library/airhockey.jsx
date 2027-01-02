export const widget = {
  name: "Air hockey",
  about: "Hit the puck into the goals of the others and keep it out of yours. For two to four.",
  icon: "disc",
  kind: "Games",
  size: [480, 560],
  accent: "#6fd3ff",
  settings: {
    goals: { label: "Goals to win", type: "number", value: 5 },
    others: { label: "Players at least, with the computer’s", type: "number", value: 2 },
  },
  sample: { players: [{ name: "Ana", color: "#ff9429", points: 3 }, { name: "Kim", color: "#4299ff", points: 4 }, { name: "Robin", color: "#f561ad", points: 2 }, { name: "Alex", color: "#4dd173", points: 2 }], run: 7 },
};

const PUCK = 17, HAND = 33, BOTH = PUCK + HAND, RAIL = 17;
const FASTEST = 760, EASY = 380;   // a second: what the puck never exceeds, and up to where it takes all of a hit
const REACH = 1500;                // the same for a hand: no pointer makes it jump
const SLIP = 130;                  // how far off the computer can be about where the puck will come
const LOOSE = 2.5;                // seconds that nobody has touched it, and it goes into a goal by itself
const CALM = 11;                   // seconds without a goal, and there is one more puck

const clamp = (v, low, high) => Math.min(Math.max(v, low), high);

/* ---- the table ---- */

/* Its edge, once around, and for each side who defends it. With two it is a long table. With more, or
   when the two who are left sit at a corner, it has four sides and the corners cut off: a puck that
   comes to one of those goes back to the middle. */
function lay(g) {
  const two = g.players.every((p) => p.seat < 2), wide = g.w > g.h, cx = g.w / 2, cy = g.h / 2;
  let hw = g.w / 2 - RAIL, hh = g.h / 2 - RAIL; // (half of it)
  if (!two) hw = hh = Math.min(hw, hh);
  else if (wide) { hw = Math.min(hw, hh * 1.9); hh = Math.min(hh, hw / 1.15); } else { hh = Math.min(hh, hw * 1.9); hw = Math.min(hw, hh / 1.15); }
  const cut = two ? 62 : hw * 0.5, points = [];
  for (const [sx, sy, from] of [[1, -1, -0.5], [1, 1, 0], [-1, 1, 0.5], [-1, -1, 1]]) { // (from the right of the top on, as a clock goes)
    if (two) for (let i = 0; i <= 5; i++) { const a = (from + i / 10) * Math.PI; points.push([cx + sx * (hw - cut) + Math.cos(a) * cut, cy + sy * (hh - cut) + Math.sin(a) * cut]); }
    else points.push(...(sx === sy ? [[cx + sx * hw, cy + sy * (hh - cut)], [cx + sx * (hw - cut), cy + sy * hh]] : [[cx + sx * (hw - cut), cy + sy * hh], [cx + sx * hw, cy + sy * (hh - cut)]]));
  }
  // Who sits where: the first two face each other.
  const sides = (wide ? [[1, 0], [-1, 0], [0, 1], [0, -1]] : [[0, -1], [0, 1], [1, 0], [-1, 0]]).slice(0, two ? 2 : 4).map(([nx, ny], seat) =>
    ({ seat, nx, ny, tx: -ny, ty: nx, x: cx - nx * hw, y: cy - ny * hh, half: two ? Math.min(hw, hh) * 0.41 : hw * 0.36 }));
  const edges = points.map(([x, y], i) => {
    const [x2, y2] = points[(i + 1) % points.length], d = Math.hypot(x2 - x, y2 - y), nx = -(y2 - y) / d, ny = (x2 - x) / d;
    const side = sides.find((s) => s.nx * nx + s.ny * ny > 0.999 && Math.abs((s.x - x) * nx + (s.y - y) * ny) < 1);
    return { x, y, nx, ny, side };
  }).filter((e) => e.nx === e.nx);
  for (const s of sides) { // what its hand can reach: so far from the edge, and up to the middle or to the next one's part
    const far = two ? [[s.nx, s.ny, HAND]] : [[s.nx + s.tx, s.ny + s.ty, HAND * 0.84], [s.nx - s.tx, s.ny - s.ty, HAND * 0.84]];
    s.part = [[0, 0], [g.w, 0], [g.w, g.h], [0, g.h]];
    for (const e of edges) s.part = less(s.part, e.nx, e.ny, e.x * e.nx + e.y * e.ny + HAND);
    for (const [x, y, more] of far) { const d = Math.hypot(x, y); s.part = less(s.part, -x / d, -y / d, -(cx * x + cy * y) / d + more); }
  }
  g.table = { two, cx, cy, hw, hh, points, edges, sides };
  g.seats = seats(g);
  g.repaint();
}
const seats = (g) => g.players.map((p) => p.seat).join();
const place = (g, p) => g.table.sides[p.seat];
const owner = (g, side) => g.players.find((p) => p.seat === side.seat);
/* Whose part that is in. */
const partOf = (g, x, y) => g.table.sides.reduce((a, s) => ((x - g.table.cx) * s.nx + (y - g.table.cy) * s.ny < (x - g.table.cx) * a.nx + (y - g.table.cy) * a.ny ? s : a));
/* What is left of a shape on one side of a line. */
function less(shape, nx, ny, d) {
  const out = [], deep = ([x, y]) => x * nx + y * ny - d;
  shape.forEach((a, i) => {
    const b = shape[(i + 1) % shape.length], da = deep(a), db = deep(b);
    if (da >= 0) out.push(a);
    if (da >= 0 !== db >= 0) { const k = da / (da - db); out.push([a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k]); }
  });
  return out;
}
/* The same place, or the nearest one that is in the shape. */
function within(shape, x, y) {
  let best = null, least = 1e9, out = false;
  for (let i = 0; i < shape.length; i++) {
    const [ax, ay] = shape[i], [bx, by] = shape[(i + 1) % shape.length], ex = bx - ax, ey = by - ay;
    if (ex * (y - ay) - ey * (x - ax) < 0) out = true;
    const k = clamp(((x - ax) * ex + (y - ay) * ey) / (ex * ex + ey * ey || 1), 0, 1), px = ax + ex * k, py = ay + ey * k, d = (px - x) ** 2 + (py - y) ** 2;
    if (d < least) { least = d; best = [px, py]; }
  }
  return out ? best : [x, y];
}

/* ---- the rules ---- */

const near = (g, x, y, far) => g.pucks.some((b) => Math.hypot(b.x - x, b.y - y) < far);
const home = (s, far = 80) => [s.x + s.nx * far, s.y + s.ny * far];
function join(g, p) {
  if (g.seats !== seats(g)) lay(g);
  const s = place(g, p);
  [p.x, p.y] = home(s, [80, 135, 40].find((far) => !near(g, ...home(s, far), BOTH)));
  if (p.bot) [p.at.x, p.at.y] = [p.x, p.y];
  p.vx = p.vy = p.wait = 0;
  p.slip = 0;
  if (g.left?.seat === p.seat) p.points = g.left.points; // (they go on for somebody)
  g.left = null;
}
/* Where a new one comes in: in the middle, or as near to it as no hand, pointer or other puck is. */
function room(g) {
  const { cx, cy, hw, hh } = g.table;
  for (let far = 0; far < 170; far += 12) for (let i = 0; i < 16; i++) {
    const x = cx + Math.cos(i * 0.3927) * far, y = cy + Math.sin(i * 0.3927) * far;
    if (Math.abs(x - cx) > hw - 40 || Math.abs(y - cy) > hh - 40 || near(g, x, y, PUCK * 2 + 10)) continue;
    if (!g.players.some((p) => Math.hypot(p.x - x, p.y - y) < BOTH + 12 || Math.hypot(p.at.x - x, p.at.y - y) < BOTH)) return { x, y };
  }
  return { x: cx, y: cy };
}
function serve(g, to) {
  const s = to ?? g.table.sides[g.players[Math.floor(Math.random() * g.players.length)].seat], a = Math.atan2(-s.ny, -s.nx) + (Math.random() - 0.5) * 0.9;
  g.pucks.push({ ...room(g), vx: Math.cos(a) * 130, vy: Math.sin(a) * 130, wait: 0.8, by: null, before: null, idle: 0, to: null, part: null, stay: 0, held: 0, free: 0, trail: [] });
}
function start(g) {
  g.pucks = [];
  g.calm = g.pause = 0;
  g.left = null;
  lay(g);
  for (const p of g.players) p.x = NaN; // (they are about to go home, and not in its way)
  serve(g);
}

/* As fast as it was hit, but less and less of it the faster it gets. */
function tame(b) {
  const v = Math.hypot(b.vx, b.vy);
  if (v <= EASY) return;
  const to = EASY + (FASTEST - EASY) * (1 - Math.exp(-(v - EASY) / (FASTEST - EASY)));
  b.vx *= to / v;
  b.vy *= to / v;
}
function touched(b, p) {
  if (b.by !== p) { b.before = b.by; b.by = p; }
  b.idle = 0;
  b.to = null;
}
/* A hand and a puck: it goes off as from something heavy that moves. */
function hit(g, p, b) {
  let nx = b.x - p.x, ny = b.y - p.y, d = Math.hypot(nx, ny);
  if (d >= BOTH) return;
  if (d < 0.01) { nx = place(g, p).nx; ny = place(g, p).ny; d = 1; }
  nx /= d;
  ny /= d;
  b.x = p.x + nx * BOTH;
  b.y = p.y + ny * BOTH;
  const into = (b.vx - p.vx) * nx + (b.vy - p.vy) * ny;
  if (into < 0) {
    b.vx -= 1.8 * into * nx;
    b.vy -= 1.8 * into * ny;
    tame(b);
    if (into < -160) { p.lit = g.now; p.hard = clamp(-into / 900, 0.3, 1); }
    if (into < -420) g.burst(b.x - nx * PUCK, b.y - ny * PUCK, p.color, 5);
  }
  touched(b, p);
}
/* Where a puck cannot give way, because of the edge or of another hand, the hand does; and it always does for one that
   is waiting or that the air takes along. So they are never in each other. */
function yields(g, p, b) {
  let nx = b.x - p.x, ny = b.y - p.y;
  const d = Math.hypot(nx, ny), gap = BOTH - d;
  if (gap < 0.01) return;
  if (d < 0.01) { nx = place(g, p).nx; ny = place(g, p).ny; } else { nx /= d; ny /= d; }
  p.x -= nx * gap;
  p.y -= ny * gap;
  if (gap < 0.5 || b.wait > 0 || b.free > 0) return;
  // Held: it slips out to the side where there is more room.
  b.jam = true;
  const { cx, cy } = g.table, side = (cx - b.x) * -ny + (cy - b.y) * nx >= 0 ? 1 : -1, along = (b.vx * -ny + b.vy * nx) * side;
  if (along < 230) { b.vx += -ny * side * (230 - along); b.vy += nx * side * (230 - along); }
}
/* Two pucks. (One that waits stays where it is.) */
function knock(a, b) {
  const d = Math.hypot(a.x - b.x, a.y - b.y) || 1, nx = (a.x - b.x) / d, ny = (a.y - b.y) / d, deep = PUCK * 2 - d;
  if (deep <= 0 || (a.wait > 0 && b.wait > 0)) return;
  const k = a.wait > 0 ? 0 : b.wait > 0 ? 1 : 0.5, v = Math.min(0, (a.vx - b.vx) * nx + (a.vy - b.vy) * ny);
  a.x += nx * deep * k; a.y += ny * deep * k; b.x -= nx * deep * (1 - k); b.y -= ny * deep * (1 - k);
  if (k) { a.vx -= v * nx; a.vy -= v * ny; }
  if (k < 1) { b.vx += v * nx; b.vy += v * ny; }
}
/* Back from the edge. Says whether it was there. In a goal there is none, only its two posts. */
function walls(g, b) {
  let any = false;
  for (const e of g.table.edges) {
    const d = (b.x - e.x) * e.nx + (b.y - e.y) * e.ny - PUCK;
    if (d >= 0) continue;
    let nx = e.nx, ny = e.ny, deep = -d;
    if (e.side && owner(g, e.side)) {
      const s = e.side, t = (b.x - s.x) * s.tx + (b.y - s.y) * s.ty, post = t > 0 ? s.half : -s.half;
      if (Math.abs(t) < s.half) {
        nx = b.x - s.x - s.tx * post;
        ny = b.y - s.y - s.ty * post;
        const far = Math.hypot(nx, ny);
        if (far >= PUCK || far < 0.01) continue;
        nx /= far;
        ny /= far;
        deep = PUCK - far;
      }
    }
    b.x += nx * deep;
    b.y += ny * deep;
    const into = b.vx * nx + b.vy * ny;
    if (into < 0) {
      b.vx -= 1.9 * into * nx;
      b.vy -= 1.9 * into * ny;
      if (into < -300) g.burst(b.x - nx * PUCK, b.y - ny * PUCK, "#cfeaff", 4);
    }
    any = true;
  }
  return any;
}
function goal(g, b, s) {
  const p = owner(g, s), by = b.by && b.by !== p ? b.by : b.before && b.before !== p ? b.before : null;
  const won = (by && g.players.includes(by) ? [by] : g.players.filter((o) => o !== p)), most = g.goals;
  g.pucks = g.pucks.filter((o) => o !== b);
  s.lit = { at: g.now, color: won.length === 1 ? won[0].color : "#ffffff" };
  g.burst(s.x + s.nx * 8, s.y + s.ny * 8, won.length === 1 ? won[0].color : "#ffffff", 30);
  for (const o of won) { o.points++; if (!o.bot || won.length === 1) g.float(s.x + s.nx * (s.half + 40), s.y + s.ny * (s.half + 40), `${o.name} +1`, o.color); }
  g.calm = 0;
  const first = won.filter((o) => o.points >= most);
  if (first.length) return g.end(first);
  if (!g.pucks.length) serve(g, s);
}

function step(g, dt) {
  if (g.seats !== seats(g)) lay(g); // (somebody has left)
  const { cx, cy } = g.table;
  let far = 0;
  for (const p of g.players) { // where the hands go
    const [x, y] = within(place(g, p).part, p.at.x, p.at.y), k = 1 - Math.exp(-dt * 32);
    let mx = (x - p.x) * k, my = (y - p.y) * k;
    const d = Math.hypot(mx, my), most = (p.bot ? 620 : REACH) * dt;
    if (d > most) { mx *= most / d; my *= most / d; }
    p.mx = mx;
    p.my = my;
    // (A pointer comes in jumps: what counts for a hit is how fast it has been for a moment.)
    const s = 1 - Math.exp(-dt * 30);
    p.vx += (mx / dt - p.vx) * s;
    p.vy += (my / dt - p.vy) * s;
    far = Math.max(far, Math.hypot(mx, my));
  }
  // In steps so small that nothing can pass through anything.
  const n = Math.ceil((far + FASTEST * dt) / 9), h = dt / n;
  for (let i = 0; i < n; i++) {
    const { pucks } = g, hands = i % 2 ? [...g.players].reverse() : g.players; // (so that no hand is the stronger one)
    for (const p of hands) { p.x += p.mx / n; p.y += p.my / n; }
    for (const b of pucks) {
      if (b.wait > 0) { b.wait -= h; continue; }
      b.free -= h;
      b.x += b.vx * h;
      b.y += b.vy * h;
    }
    for (let k = 0; k < 3; k++) {
      pucks.forEach((a, j) => { for (const b of pucks.slice(0, j)) knock(a, b); });
      for (const b of pucks) if (b.wait <= 0) { if (b.free <= 0) for (const p of hands) hit(g, p, b); walls(g, b); }
    }
    for (let k = 0; k < 2; k++) for (const b of pucks) for (const p of hands) yields(g, p, b);
    for (const b of pucks) {
      const s = b.wait <= 0 && g.table.sides.find((s) => (b.x - s.x) * s.nx + (b.y - s.y) * s.ny < -3);
      if (s) { goal(g, b, s); if (g.phase !== "play") return; }
    }
  }
  for (const b of g.pucks) {
    b.trail.unshift([b.x, b.y]);
    if (b.trail.length > 15) b.trail.pop();
    if (b.wait > 0) continue;
    const slow = Math.min(Math.exp(-dt * 0.3), FASTEST / (Math.hypot(b.vx, b.vy) || 1));
    b.vx *= slow;
    b.vy *= slow;
    // Where nobody can get at it, it is not to stay, and nobody is to keep it for long: the air takes it to the middle.
    const s = partOf(g, b.x, b.y), free = !owner(g, s), out = Math.hypot(cx - b.x, cy - b.y) || 1;
    if (free) { b.vx += ((cx - b.x) / out) * 160 * dt; b.vy += ((cy - b.y) / out) * 160 * dt; }
    b.stay = s === b.part ? b.stay + dt : 0;
    b.part = s;
    b.held = b.jam ? b.held + dt : 0;
    b.jam = false;
    if (b.stay > 7 || b.held > 0.6) {
      const a = out > 30 ? Math.atan2(cy - b.y, cx - b.x) + (Math.random() - 0.5) * 0.5 : Math.random() * 7;
      b.vx = Math.cos(a) * 330;
      b.vy = Math.sin(a) * 330;
      b.stay = b.held = 0;
      b.free = 0.3; // (and hands give way to it)
      g.burst(b.x, b.y, "#cfeaff", 12);
    }
    // Where nobody touches it, it goes into the goal on whose side it is. (It could roll past them for a minute, and no new one comes until then.)
    if ((b.idle += dt) < LOOSE) continue;
    if (!b.to || !owner(g, b.to) || !g.table.sides.includes(b.to)) {
      if (!b.to) g.burst(b.x, b.y, "#cfeaff", 12);
      b.to = g.table.sides.filter((s) => owner(g, s)).reduce((a, s) => (Math.hypot(b.x - s.x, b.y - s.y) < Math.hypot(b.x - a.x, b.y - a.y) ? s : a));
    }
    const dx = b.to.x - b.to.nx * 20 - b.x, dy = b.to.y - b.to.ny * 20 - b.y, d = Math.hypot(dx, dy) || 1, k = 1 - Math.exp(-dt * 3.5);
    b.vx += ((dx / d) * 280 - b.vx) * k;
    b.vy += ((dy / d) * 280 - b.vy) * k;
  }
  g.calm += dt;
  if (g.calm > CALM && g.pucks.length < 3) { g.calm = 0; serve(g); g.float(cx, cy - 44, "One more puck", "#ffffff"); }
}

/* ---- the computer ---- */

/* It looks a few times a second, and its hand goes there as one would. It lets up when it is far ahead. */
function think(g, p, dt) {
  const s = place(g, p), { cx, cy } = g.table;
  const ahead = p.points - Math.max(0, ...g.players.filter((o) => o !== p && !o.bot).map((o) => o.points)), lazy = p.bot ? clamp(ahead / 4, 0, 1) : 0;
  if ((p.wait -= dt) <= 0) {
    p.wait = 0.11 + Math.random() * 0.1 + lazy * 0.12;
    let most = -1e9, b = null;
    for (const q of g.pucks) { // the one that is nearest to its goal, or soon will be
      const deep = (q.x - s.x) * s.nx + (q.y - s.y) * s.ny, v = q.vx * s.nx + q.vy * s.ny, need = -deep - v * 0.5;
      if (need > most) { most = need; b = q; }
    }
    if (!b) { p.aim = home(s, 90); p.fast = 260; return; }
    const deep = (b.x - s.x) * s.nx + (b.y - s.y) * s.ny, off = (b.x - s.x) * s.tx + (b.y - s.y) * s.ty;
    const v = b.vx * s.nx + b.vy * s.ny, w = b.vx * s.tx + b.vy * s.ty, mine = partOf(g, b.x, b.y) === s && b.wait <= 0;
    if (mine && v > -240 && Math.hypot(b.vx, b.vy) < 420) { // it strikes: from behind, towards somebody's goal
      const others = g.table.sides.filter((o) => o !== s && owner(g, o));
      if (!others.includes(p.at2) || Math.random() < 0.1) { p.at2 = others[Math.floor(Math.random() * others.length)]; p.miss = (Math.random() - 0.5) * 2.1; }
      const to = p.at2, x = b.x + b.vx * 0.1, y = b.y + b.vy * 0.1, gx = to.x + to.tx * to.half * p.miss - x, gy = to.y + to.ty * to.half * p.miss - y, d = Math.hypot(gx, gy);
      const ax = gx / d, ay = gy / d, bx = x - p.x, by = y - p.y, away = Math.hypot(bx, by) || 1, straight = (bx * ax + by * ay) / away;
      if (straight > 0.86) { p.aim = [x + ax * 46, y + ay * 46]; p.fast = 560 - lazy * 200; }
      else {
        const side = bx * -ay + by * ax > 0 ? -1 : 1, round = straight < 0.1 ? 1 : 0; // (not through it: around it)
        p.aim = [x - ax * (BOTH + 16) + -ay * side * round * BOTH, y - ay * (BOTH + 16) + ax * side * round * BOTH];
        p.fast = 430 - lazy * 150;
      }
    } else if (v < -40) { // it comes: between it and the goal, as well as it can tell
      if (p.saw !== b.by || p.from !== b.part) { p.saw = b.by; p.from = b.part; p.slip = (Math.random() + Math.random() - 1) * SLIP; }
      const line = 62, t = Math.max(0, (deep - line) / -v), where = off + w * Math.min(t, 1.2), most = s.half + 12;
      const at = clamp(where + p.slip * (1 + lazy), -most, most);
      p.aim = [s.x + s.nx * line + s.tx * at, s.y + s.ny * line + s.ty * at];
      p.fast = 330 - lazy * 120;
    } else {
      const at = clamp(off * 0.4, -s.half, s.half);
      p.aim = [s.x + s.nx * 84 + s.tx * at, s.y + s.ny * 84 + s.ty * at];
      p.fast = 240;
    }
  }
  if (!p.aim) return;
  const dx = p.aim[0] - p.at.x, dy = p.aim[1] - p.at.y, d = Math.hypot(dx, dy), k = d > p.fast * dt ? (p.fast * dt) / d : 1;
  p.at.x += dx * k;
  p.at.y += dy * k;
}

/* ---- how it looks ---- */

/* Their letter, and the next one too where somebody else has the same. */
const first = (p) => (Array.from(p.name.trim())[0] ?? "?").toUpperCase();
const sign = (g, p) => first(p) + (g.players.some((o) => o !== p && first(o) === first(p)) ? (Array.from(p.name.trim())[1] ?? "").toLowerCase() : "");

function outline(c, points, more = 0, g) {
  c.beginPath();
  points.forEach(([x, y], i) => { const { cx, cy, hw, hh } = g.table, px = cx + (x - cx) * (1 + more / hw), py = cy + (y - cy) * (1 + more / hh); if (i) c.lineTo(px, py); else c.moveTo(px, py); });
  c.closePath();
}
function ground(c, g) {
  const { points, sides, two, cx, cy, hw, hh } = g.table;
  c.lineJoin = "round";
  outline(c, points, RAIL - 5, g);
  c.fillStyle = "#39425a";
  c.fill();
  c.strokeStyle = "#39425a";
  c.lineWidth = 8;
  c.stroke();
  const ice = c.createRadialGradient(cx, cy, 20, cx, cy, Math.max(hw, hh) * 1.15);
  ice.addColorStop(0, "#1c2c49");
  ice.addColorStop(1, "#111a2e");
  outline(c, points, 0, g);
  c.fillStyle = ice;
  c.fill();
  c.save();
  outline(c, points, 0, g);
  c.clip();
  for (const s of sides) { // the light from each goal, in their colour
    const p = owner(g, s);
    if (!p) continue;
    const light = c.createRadialGradient(s.x, s.y, 10, s.x, s.y, two ? hh * 0.95 : hw * 0.9);
    light.addColorStop(0, p.color + "/52");
    light.addColorStop(0.45, p.color + "/17");
    light.addColorStop(1, p.color + "/0");
    c.fillStyle = light;
    c.fillRect(0, 0, g.w, g.h);
  }
  c.fillStyle = "#ffffff/8";
  c.beginPath();
  for (let y = cy % 24; y < g.h; y += 24) for (let x = cx % 24; x < g.w; x += 24) { c.moveTo(x + 1.5, y); c.arc(x, y, 1.5, 0, 7); }
  c.fill();
  c.strokeStyle = "#ffffff/22";
  c.lineWidth = 2.5;
  c.beginPath();
  if (two) { const [s] = sides; c.moveTo(cx - s.tx * 900, cy - s.ty * 900); c.lineTo(cx + s.tx * 900, cy + s.ty * 900); } else for (const [x, y] of [[1, 1], [1, -1]]) { c.moveTo(cx - x * 900, cy - y * 900); c.lineTo(cx + x * 900, cy + y * 900); }
  c.stroke();
  c.fillStyle = "#172440";
  c.beginPath(); c.arc(cx, cy, 44, 0, 7); c.fill(); c.stroke();
  for (const s of sides) {
    const p = owner(g, s), a = Math.atan2(s.ny, s.nx);
    if (!p) continue;
    c.strokeStyle = p.color + "/60";
    c.beginPath(); c.arc(s.x, s.y, s.half + 8, a - 1.5708, a + 1.5708); c.stroke();
    c.font = "700 19px sans";
    c.textBaseline = "middle";
    c.textAlign = s.nx ? (s.nx > 0 ? "left" : "right") : "center";
    c.fillStyle = p.color + "/75";
    c.fillText(p.name, s.x + s.nx * 12, s.y + s.ny * 20);
  }
  c.restore();
  outline(c, points, 0, g);
  c.strokeStyle = "#0b101c";
  c.lineWidth = 3;
  c.stroke();
  for (const s of sides) {
    const p = owner(g, s), at = (t, n) => [s.x + s.tx * t + s.nx * n, s.y + s.ty * t + s.ny * n];
    if (!p) continue;
    c.fillStyle = "#070a12";
    c.beginPath(); c.moveTo(...at(-s.half, 2)); c.lineTo(...at(-s.half + 5, -RAIL + 4)); c.lineTo(...at(s.half - 5, -RAIL + 4)); c.lineTo(...at(s.half, 2)); c.closePath(); c.fill();
    c.strokeStyle = p.color;
    c.lineWidth = 4;
    c.lineCap = "round";
    c.beginPath(); c.moveTo(...at(-s.half + 5, -RAIL + 5)); c.lineTo(...at(s.half - 5, -RAIL + 5)); c.stroke();
    for (const t of [-s.half, s.half]) { c.fillStyle = "#e8eefb"; c.beginPath(); c.arc(...at(t, -1), 4.5, 0, 7); c.fill(); }
  }
}

function tail(c, t) {
  const left = [], right = [], n = t.length;
  for (let i = 0; i < n; i++) {
    const a = t[Math.max(0, i - 1)], b = t[Math.min(n - 1, i + 1)], d = Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, w = PUCK * 0.95 * (1 - i / (n - 1));
    left.push([t[i][0] - ((a[1] - b[1]) / d) * w, t[i][1] + ((a[0] - b[0]) / d) * w]);
    right.unshift([t[i][0] + ((a[1] - b[1]) / d) * w, t[i][1] - ((a[0] - b[0]) / d) * w]);
  }
  c.beginPath();
  for (const [x, y] of [...left, ...right]) c.lineTo(x, y);
  c.closePath();
  c.fill();
}
function puck(c, g, b) {
  const color = b.by && g.players.includes(b.by) ? b.by.color : "#9fb3d1", v = Math.hypot(b.vx, b.vy), k = b.wait > 0 ? 1 - b.wait / 0.8 : 1;
  if (v > 180 && b.trail.length > 2) { // (a tail, and a shorter one in it)
    c.fillStyle = color + "/26";
    for (const n of [b.trail.length, Math.ceil(b.trail.length * 0.55)]) tail(c, b.trail.slice(0, n));
  }
  c.globalAlpha = k;
  if (b.wait > 0 || b.to) { // where it goes off to, or by itself
    const x = b.vx / (v || 1), y = b.vy / (v || 1), at = (far, side) => [b.x + x * far - y * side, b.y + y * far + x * side];
    c.fillStyle = "#ffffff";
    c.beginPath(); c.moveTo(...at(PUCK + 19, 0)); c.lineTo(...at(PUCK + 8, 8)); c.lineTo(...at(PUCK + 8, -8)); c.closePath(); c.fill();
  }
  c.fillStyle = "#050810/50";
  c.beginPath(); c.arc(b.x + 2, b.y + 4, PUCK, 0, 7); c.fill();
  c.fillStyle = color;
  c.beginPath(); c.arc(b.x, b.y, PUCK * (0.5 + 0.5 * k), 0, 7); c.fill();
  c.fillStyle = "#f6f9ff";
  c.beginPath(); c.arc(b.x, b.y, (PUCK - 4.5) * (0.5 + 0.5 * k), 0, 7); c.fill();
  c.globalAlpha = 1;
}
function hand(c, g, p) {
  const k = p.lit ? 1 - (g.now - p.lit) / 260 : 0;
  if (k > 0) { c.strokeStyle = "#ffffff"; c.globalAlpha = k * p.hard; c.lineWidth = 5 * k; c.beginPath(); c.arc(p.x, p.y, HAND + 3 + (1 - k) * 15 * p.hard, 0, 7); c.stroke(); c.globalAlpha = 1; }
  c.fillStyle = "#050810/50";
  c.beginPath(); c.arc(p.x + 3, p.y + 6, HAND, 0, 7); c.fill();
  c.fillStyle = p.color;
  c.beginPath(); c.arc(p.x, p.y, HAND, 0, 7); c.fill();
  c.strokeStyle = "#ffffff/55";
  c.lineWidth = 2.5;
  c.beginPath(); c.arc(p.x, p.y, HAND - 2.5, 0, 7); c.stroke();
  c.fillStyle = "#000000/22";
  c.beginPath(); c.arc(p.x, p.y, HAND - 9, 0, 7); c.fill();
  c.fillStyle = p.color;
  c.beginPath(); c.arc(p.x - 0.8, p.y - 1.8, HAND - 13, 0, 7); c.fill();
  c.fillStyle = p.ink;
  const text = sign(g, p);
  c.font = `700 ${text.length > 1 ? 17 : 20}px sans`;
  c.textAlign = "center";
  c.textBaseline = "middle";
  c.fillText(text, p.x - 0.8, p.y - 1);
}
function draw(c, g) {
  for (const s of g.table.sides) { // a goal that was just scored in
    const k = s.lit ? 1 - (g.now - s.lit.at) / 900 : 0;
    if (k <= 0) continue;
    c.globalAlpha = k * 0.75;
    c.fillStyle = s.lit.color;
    c.beginPath(); c.arc(s.x, s.y, (s.half + 8) * (1.35 - 0.35 * k), Math.atan2(s.ny, s.nx) - 1.5708, Math.atan2(s.ny, s.nx) + 1.5708); c.fill();
    c.globalAlpha = 1;
  }
  for (const b of g.pucks) puck(c, g, b);
  for (const p of g.players) hand(c, g, p);
}

export default function AirHockey({ settings }) {
  const goals = Math.round(clamp(Number(settings.goals) || 5, 1, 50)), others = Math.round(clamp(Number(settings.others) || 2, 2, 4));
  const game = useGame({
    players: [2, 4],
    bots: others,
    fps: 60,
    field: (w, h) => { const k = Math.sqrt(clamp((w - 24) / (h - 24), 0.5, 2)); return [Math.round(600 * k), Math.round(600 / k)]; },
    start(g) { g.goals = goals; start(g); },
    join,
    leave(g, p) { g.left = { seat: p.seat, points: p.points }; },
    step,
    bot: think,
  });
  return <Game of={game} how={`Move over your part of the table and hit the puck into a goal that is not yours. First to ${goals}.`} back={ground} draw={draw} />;
}
