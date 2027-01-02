export const widget = {
  name: "Night watch",
  about: "Keep the moths away from the town’s lights until morning. All together, for one to four.",
  icon: "moon-star",
  kind: "Games",
  size: [480, 580],
  accent: "#ffcf70",
  settings: { ships: { label: "Ships at least, with the computer’s", type: "number", value: 2 } },
  sample: { players: [{ name: "Ana", color: "#ff9429", points: 410 }, { name: "Kim", color: "#4299ff", points: 380 }, { name: "Robin", color: "#4dd173", points: 290 }], run: 21 },
};

const LIGHTS = 10, GROUND = 56;     // houses with a light, and how high the town is
const FIRE = 0.17, SHOT = 640;      // seconds from one shot to the next, and how fast they are
const SHIELD = 3, NEAR = 68, ROOM = 46;        // what a ship can take; two that are so near shoot together
const WAVES = [ // (n: how many they are, and a little more every night)
  ["Moths", (g, n) => some(g, 8 + 12 * n, 12, "moth")],
  ["From both sides", (g, n) => { for (let i = 0; i < 2 + Math.round(n * 0.7); i++) chain(g, i * 2.6, 7 + Math.round(n), i % 2 ? 1 : -1); some(g, 4 * n, 8, "moth", 2); }],
  ["Thick shells", (g, n) => { some(g, 3 + 3 * n, 11, "beetle"); some(g, 4 + 9 * n, 12, "moth", 2); }],
  ["A big one", (g, n) => come(g, 0, "giant", { hp: 30 + 50 * n })],
  ["They spit", (g, n) => { const all = Math.round(1.4 + 1.6 * n); for (let i = 0; i < all; i++) come(g, i * 1.2, "spitter", { from: (0.5 + i) / all }); some(g, 5 + 9 * n, 12, "moth", 2); }],
  ["Mind your heads", (g, n) => { some(g, 12 + 6 * n, 13, "hail"); some(g, 3 + 4 * n, 12, "puff", 1); }],
  ["All at once", (g, n) => { for (let i = 0; i < 2 + Math.round(n * 0.7); i++) chain(g, i * 3, 6 + Math.round(n), i % 2 ? 1 : -1); some(g, 2 + 2 * n, 10, "beetle", 1); some(g, 1 + 2.5 * n, 10, "puff", 4); some(g, 0.5 + n * 0.8, 6, "spitter", 6); }],
  ["The biggest of them", (g, n) => come(g, 0, "giant", { hp: 44 + 76 * n, queen: true })],
];
// What comes down: how big it is, what it takes, what it is worth.
const MANY = [0, 0.65, 2.3, 4, 6]; // how strong they come for one, two, three and four (who are more than twice as good as two)
const MORE = [0, 0, 1, 1, 0];        // four are everywhere at once: for two and three, more of the small ones and quicker ones make it close
const KIND = { moth: [13, 1, 10], swift: [12, 1, 15], beetle: [19, 5, 40], spitter: [17, 3, 30], puff: [20, 3, 20], fluff: [10, 1, 5], hail: [8, 1, 5], giant: [50, 60, 300] };
const GIFTS = {
  three: ["sparkles", "#ffd45e", "Three at a time"],
  light: ["lightbulb", "#ffb454", "A light is on again"],
  shield: ["shield", "#7fd6ff", "Shields for all"],
  slow: ["snail", "#b9f08a", "They get slow"],
  wind: ["wind", "#e3d4ff", "A gust of wind"],
};

const clamp = (v, low, high) => Math.min(Math.max(v, low), high);
const roll = (list) => list[Math.floor(Math.random() * list.length)];
const mix = (a, b, k) => "#" + [1, 3, 5].map((i) => { const x = parseInt(a.slice(i, i + 2), 16), y = parseInt(b.slice(i, i + 2), 16); return Math.round(x + (y - x) * k).toString(16).padStart(2, "0"); }).join("");
const house = (g, i) => ((i + 0.5) * g.w) / LIGHTS;
const spread = (g, i) => 0.1 + 0.8 * ((i * 0.618 + g.wave * 0.27) % 1); // (here and there, and never twice in the same place)
const flying = (g) => g.players.filter((p) => !p.out);

/* ---- the waves ---- */

function come(g, after, kind, more) {
  const [r, hp, worth] = KIND[kind];
  g.plan.push({ kind, r, hp, worth, at: g.t + after, t: 0, x: (more.from ?? Math.random()) * g.w, y: -30, turn: Math.random() * 6.28, lit: 0, in: kind === "moth" ? 40 + Math.random() * 170 : kind === "beetle" || kind === "puff" ? 50 + Math.random() * 60 : 0, ...more, full: more.hp ?? hp });
}
function some(g, many, long, kind, after = 0) { // so many of them, one after the other, in so many seconds
  many = Math.round(many * (1 + (0.2 + 0.05 * g.wave) * MORE[clamp(g.players.length, 1, 4)]));
  for (let i = 0; i < many; i++) come(g, after + (i * long) / many, kind, kind === "hail" ? {} : { from: spread(g, i) });
}
function chain(g, after, many, side) { // one behind the other, in loops
  const id = (g.chains = (g.chains ?? 0) + 1);
  g.left[id] = many;
  for (let i = 0; i < many; i++) come(g, after + i * 0.27, "swift", { side, chain: id });
}
function next(g) {
  // (So many of them as there are people, and a few more every night.)
  const n = MANY[clamp(g.players.length, 1, 4)] * (0.75 + 0.25 * g.night), [name, make] = WAVES[g.wave];
  g.wave++;
  g.left = {};
  g.lost = false;
  make(g, n);
  g.say = { text: name, t: 0 };
  g.fire = 2.5;
  g.repaint();
}

function start(g, night) {
  Object.assign(g, { t: 0, wave: 0, rest: 1.4, night, foes: [], plan: [], shots: [], dust: [], gifts: [], rings: [], left: {}, lit: Array(LIGHTS).fill(true), glow: [], three: 0, slow: 0, count: 0, say: null, dawn: 0, over: 0 });
  g.players.forEach((p, i) => { p.at.x = ((i + 1) * g.w) / (g.players.length + 1); p.at.y = g.h - 90; });
}
function join(g, p) {
  p.x = p.at.x;
  p.y = clamp(p.at.y - 40, g.h * 0.5, g.h - GROUND - 36);
  Object.assign(p, { shield: SHIELD, safe: 2, load: Math.random() * FIRE, lean: 0, mate: null, wait: 0, aim: null, off: 0 });
}

/* ---- what happens ---- */

function hurt(g, p) {
  if (p.out || p.safe > 0) return;
  p.shield--;
  p.safe = 1.6;
  g.burst(p.x, p.y, p.color, 14);
  if (p.shield > 0) return;
  p.out = true; // (not g.out: once all of them are, there is a moment to see it)
  g.burst(p.x, p.y, "#ffffff", 16);
  g.float(p.x, p.y - 30, `${p.name} is out`, p.color);
}
function darken(g, x) { // the nearest light goes out
  let best = -1;
  g.lit.forEach((on, i) => { if (on && (best < 0 || Math.abs(house(g, i) - x) < Math.abs(house(g, best) - x))) best = i; });
  if (best < 0) return;
  g.lit[best] = false;
  g.lost = true;
  g.glow.push({ x: house(g, best), t: 0 });
  g.burst(house(g, best), g.h - 30, "#ffcf70", 8);
  g.repaint();
}
function hit(g, f, much, p) {
  f.hp -= much;
  f.lit = 0.1;
  if (f.hp > 0 || f.gone) return;
  f.gone = true;
  if (p) p.points += f.worth;
  g.points += f.worth;
  const big = f.kind === "giant";
  g.burst(f.x, f.y, "#e9e2ff", big ? 40 : 6);
  if (p) g.burst(f.x, f.y, p.color, big ? 30 : 5);
  if (f.worth >= 30) g.float(f.x, f.y, "+" + f.worth, p?.color ?? "#ffffff");
  if (f.kind === "puff") for (const s of [-1, 0, 1]) g.foes.push({ kind: "fluff", r: KIND.fluff[0], hp: 1, full: 1, worth: 5, t: 0, x: f.x + s * 12, y: f.y, vx: s * 62, turn: Math.random() * 6, lit: 0 });
  if (big) { g.dust = []; for (let i = 0; i < 2; i++) gift(g, f.x - 30 + 60 * i, f.y); return; }
  // Something to catch: for the last of a chain, and now and then.
  g.count++;
  if (f.chain && --g.left[f.chain] === 0) { g.float(f.x, f.y - 16, "All of them", "#ffffff"); gift(g, f.x, f.y); g.count = 0; } else if (g.count >= 15 + 4 * g.players.length) { gift(g, f.x, f.y); g.count = 0; }
}
function gift(g, x, y) {
  const dark = g.lit.filter((on) => !on).length, weak = flying(g).some((p) => p.shield < SHIELD);
  const kind = roll(["three", "three", "slow", "wind", ...(dark ? Array(Math.min(dark, 4)).fill("light") : []), ...(weak ? ["shield", "shield"] : [])]);
  g.gifts.push({ kind, x: clamp(x, 24, g.w - 24), y, t: 0 });
}
function take(g, p, kind) {
  const [, color, text] = GIFTS[kind];
  g.float(p.x, p.y - 34, text, color);
  g.burst(p.x, p.y, color, 16);
  g.points += 25;
  p.points += 25;
  if (kind === "three") g.three = 9;
  if (kind === "slow") g.slow = 7;
  if (kind === "shield") for (const o of g.players) o.shield = Math.min(SHIELD, o.shield + 1);
  if (kind === "light") { const off = g.lit.map((on, i) => (on ? -1 : i)).filter((i) => i >= 0), i = roll(off); if (i !== undefined) { g.lit[i] = true; g.burst(house(g, i), g.h - 34, "#ffcf70", 14); g.repaint(); } }
  if (kind === "wind") g.rings.push({ x: p.x, y: p.y, r: 20, p });
}
function spit(g, f, dx, dy, speed) {
  const d = Math.hypot(dx, dy) || 1;
  g.dust.push({ x: f.x, y: f.y + f.r * 0.5, vx: (dx / d) * speed, vy: (dy / d) * speed });
}

function ships(g, dt, lift) {
  const all = flying(g);
  for (const p of g.players) {
    // It flies a little over the pointer: a finger would cover it.
    const x = clamp(p.at.x, 16, g.w - 16), y = clamp(p.at.y - lift, g.h * 0.3, g.h - GROUND - 34), k = 1 - Math.exp(-17 * dt), most = 820 * dt, was = p.x;
    p.x += clamp((x - p.x) * k, -most, most);
    p.y += clamp((y - p.y) * k, -most, most);
    p.lean += (clamp((p.x - was) / dt / 900, -0.45, 0.45) - p.lean) * Math.min(1, 12 * dt);
    p.safe = Math.max(0, p.safe - dt);
    p.mate = null;
  }
  for (const p of all) for (const o of all) { // (they do not lie on each other: one could not tell them apart)
    const dx = p.x - o.x || p.seat - o.seat;
    if (o !== p && Math.abs(dx) < ROOM && Math.abs(p.y - o.y) < ROOM) p.x = clamp(p.x + (Math.sign(dx) * (ROOM - Math.abs(dx)) * Math.min(1, 16 * dt)) / 2, 16, g.w - 16);
  }
  for (const p of all) for (const o of all) if (o !== p && !p.mate && Math.hypot(o.x - p.x, o.y - p.y) < NEAR) p.mate = o;
  if (!g.foes.length && !g.plan.length) return;
  for (const p of all) {
    if ((p.load -= dt) > 0) continue;
    p.load += FIRE;
    const strong = !!p.mate;
    for (const a of g.three > 0 ? [-0.17, 0, 0.17] : [0]) g.shots.push({ x: p.x, y: p.y - 18, vx: a * SHOT, p, strong });
  }
}

function foes(g, dt) {
  const slow = g.slow > 0 ? dt * 0.42 : dt, n = g.players.length, low = g.h - GROUND + 6, hard = 1 + (g.night - 1) * 0.15;
  while (g.plan.length) { // (they are not all in order)
    const i = g.plan.findIndex((f) => f.at <= g.t);
    if (i < 0) break;
    const [f] = g.plan.splice(i, 1);
    if (f.kind === "hail") { const p = roll(flying(g)); f.x = clamp(Math.random() < 0.45 && p ? p.x : Math.random() * g.w, 12, g.w - 12); }
    g.foes.push(f);
  }
  // Now and then one of the small ones lets something fall.
  if ((g.fire -= slow) < 0) {
    g.fire = (1.5 - 0.1 * g.wave) / (0.45 + 0.55 * MANY[n]) / hard;
    const f = roll(g.foes.filter((f) => (f.kind === "moth" || f.kind === "swift") && f.y > 20 && f.y < g.h * 0.55)), p = roll(flying(g));
    if (f && p) spit(g, f, (p.x - f.x) * 0.5, g.h - f.y, 135 * hard);
  }
  for (const f of g.foes) {
    const t = (f.t += slow);
    f.lit -= dt;
    if (f.in && f.y < f.in) f.y += Math.min(210, 60 + (f.in - f.y) * 2.2) * slow; // (they are quick to come, and then take their time)
    if (f.kind === "moth") {
      f.y += (46 + (4 + 2 * MORE[n]) * g.wave) * hard * slow;
      if (f.y < g.h * 0.62) f.x = clamp(f.from * g.w + Math.sin(t * 1.5 + f.turn) * 46, 14, g.w - 14);
      else { f.to ??= lamp(g, f.x); f.x += clamp(f.to - f.x, -80 * slow, 80 * slow); f.y += 46 * slow; }
    } else if (f.kind === "swift") {
      const a = t * 2.1, x = g.w / 2 + f.side * g.w * 0.4 * Math.cos(a * 0.62), y = -24 + a * 30 + 44 * Math.sin(a * 1.24);
      if (y < g.h * 0.66 && !f.to) { f.x = x; f.y = y; } else { f.to ??= lamp(g, f.x); f.x += clamp(f.to - f.x, -120 * slow, 120 * slow); f.y += 120 * slow; }
    } else if (f.kind === "beetle") {
      f.y += 36 * hard * slow;
      f.x = clamp(f.from * g.w + Math.sin(t * 0.7 + f.turn) * 20, 20, g.w - 20);
    } else if (f.kind === "spitter") {
      f.stay ??= 54 + Math.random() * 70;
      f.y += t < 15 ? (f.stay + Math.sin(t * 2) * 8 - f.y) * 1.6 * slow : 60 * slow;
      f.x = clamp(f.from * g.w + Math.sin(t * 0.8 + f.turn) * 54, 20, g.w - 20);
      if ((f.load = (f.load ?? 1.6) - slow) < 0 && t < 15) {
        f.load = 2.3 / hard;
        const p = roll(flying(g));
        if (p) for (const s of [-46, 46]) spit(g, f, p.x + s - f.x, p.y - f.y, 150 * hard);
      }
    } else if (f.kind === "puff") {
      f.y += 42 * hard * slow;
      f.x = clamp(f.from * g.w + Math.sin(t * 1.1 + f.turn) * 30, 22, g.w - 22);
    } else if (f.kind === "fluff") {
      f.vx *= 1 - 1.4 * slow;
      f.x = clamp(f.x + f.vx * slow, 12, g.w - 12);
      f.y += 74 * hard * slow;
    } else if (f.kind === "hail") {
      f.y = t < 0.8 ? -20 : f.y + 300 * slow; // (first it is seen where it will fall)
    } else giant(g, f, t, slow, hard);
    if (f.y > low && !f.gone) {
      f.gone = true;
      if (f.kind !== "hail") darken(g, f.x);
    }
  }
}
const lamp = (g, x) => { let best = null; g.lit.forEach((on, i) => { if (on && (best === null || Math.abs(house(g, i) - x) < Math.abs(best - x))) best = house(g, i); }); return best ?? x; };
function giant(g, f, t, dt, hard) {
  const calm = t < 40;
  f.x = g.w / 2 + g.w * 0.31 * Math.sin(t * 0.55);
  f.y = calm ? Math.min(f.y + 60 * dt, 92 + 20 * Math.sin(t * 1.1)) : f.y + 26 * dt;
  if (t < 2.4 || (f.load = (f.load ?? 0) - dt) > 0) return;
  f.step = (f.step ?? -1) + 1;
  f.load = (f.queen ? 1.9 : 2.4) / hard;
  const p = roll(flying(g)), n = g.players.length, what = f.step % (f.queen ? 4 : 3);
  if (what === 0 && p) for (let i = -2; i <= 2; i++) { const a = Math.atan2(p.y - f.y, p.x - f.x) + i * 0.24; spit(g, f, Math.cos(a), Math.sin(a), 140 * hard); }
  if (what === 1) for (let i = 0; i < 2 + n; i++) g.foes.push({ kind: "moth", r: 13, hp: 1, full: 1, worth: 10, t: 0, x: f.x, y: f.y + 20, from: clamp(f.x / g.w + (i - (1 + n) / 2) * 0.17, 0.08, 0.92), turn: 0, lit: 0 });
  if (what === 2) for (let i = 0; i < 11; i++) { const a = 0.25 + (i * (Math.PI - 0.5)) / 10 + (f.step % 2) * 0.13; spit(g, f, Math.cos(a), Math.sin(a), 112 * hard); }
  if (what === 3) for (let i = 0; i < 3 + n; i++) come(g, i * 0.35, "hail", {});
}

function meet(g, dt) {
  for (const s of g.shots) {
    s.y -= SHOT * dt;
    s.x += s.vx * dt;
    if (s.y < -20) { s.gone = true; continue; }
    const r = s.strong ? 7 : 3;
    for (const f of g.foes) {
      if (f.gone || f.y < 8 || Math.abs(f.x - s.x) > f.r + r || Math.abs(f.y - s.y) > f.r + 11) continue;
      if (f.kind === "hail" && f.t < 0.8) continue;
      s.gone = true;
      hit(g, f, s.strong ? 1.5 : 1, s.p);
      break;
    }
  }
  for (const d of g.dust) {
    const k = g.slow > 0 ? dt * 0.5 : dt;
    d.x += d.vx * k;
    d.y += d.vy * k;
    if (d.x < -10 || d.x > g.w + 10 || d.y > g.h - 20) { d.gone = true; continue; }
    for (const p of g.players) if (!p.out && p.safe <= 0 && Math.abs(p.x - d.x) < 13 && Math.abs(p.y - d.y) < 13) { d.gone = true; hurt(g, p); break; }
  }
  for (const f of g.foes) for (const p of g.players) {
    if (f.gone || p.out || p.safe > 0 || Math.hypot(p.x - f.x, p.y - f.y) > f.r + 9) continue;
    hit(g, f, 4, p);
    hurt(g, p);
  }
  for (const r of g.rings) { // the gust takes everything with it
    const was = r.r;
    r.r += 520 * dt;
    for (const d of g.dust) if (Math.hypot(d.x - r.x, d.y - r.y) < r.r) d.gone = true;
    for (const f of g.foes) { const d = Math.hypot(f.x - r.x, f.y - r.y); if (d < r.r && d >= was) hit(g, f, 3, r.p); }
    if (r.r > 760) r.gone = true;
  }
  for (const q of g.gifts) {
    q.t += dt;
    q.y += 62 * dt;
    // (Whoever is out can catch them for the others.)
    const p = g.players.find((p) => Math.hypot(p.x - q.x, p.y - q.y) < 32);
    if (p) { q.gone = true; take(g, p, q.kind); } else if (q.y > g.h - 20) q.gone = true;
  }
  for (const what of ["shots", "dust", "foes", "gifts", "rings"]) if (g[what].some((x) => x.gone)) g[what] = g[what].filter((x) => !x.gone);
}

function step(g, dt, lift, won) {
  g.t += dt;
  g.three = Math.max(0, g.three - dt);
  g.slow = Math.max(0, g.slow - dt);
  if (g.say && (g.say.t += dt) > 2.2) g.say = null;
  for (const o of g.glow) o.t += dt;
  g.glow = g.glow.filter((o) => o.t < 1.2);
  ships(g, dt, lift);
  if (g.over) { // a moment to see what has happened
    if ((g.over -= dt) <= 0) { won(false); g.end(); }
    return;
  }
  if (g.dawn) {
    const was = Math.floor(g.dawn * 12);
    g.dawn += dt / 2;
    if (Math.floor(g.dawn * 12) !== was) g.repaint();
    if (g.dawn >= 1.1) { won(true); g.end(`Morning! ${format.number(g.points)} points`); }
    return;
  }
  foes(g, dt);
  meet(g, dt);
  const dark = !g.lit.includes(true), none = !flying(g).length;
  if (dark || none) {
    g.over = 1.6;
    g.say = { text: dark ? "All lights are out" : "Nobody is left", t: 0.3 };
    return;
  }
  if (g.foes.length || g.plan.length) { g.rest = 1.9; return; }
  if (g.wave && g.rest === 1.9) done(g);
  if ((g.rest -= dt) > 0) return;
  if (g.wave < WAVES.length) return next(g);
  for (const on of g.lit) if (on) g.points += 50;
  g.dawn = 0.01;
  g.say = { text: "The sun comes up", t: 0 };
}
function done(g) { // they are through a wave: whoever was out is with them again, and all others have a shield more
  for (const p of flying(g)) p.shield = Math.min(SHIELD, p.shield + 1);
  if (!g.lost) { g.points += 100; g.float(g.w / 2, g.h * 0.42, "No light went out: +100", "#ffcf70"); }
  for (const p of g.players) if (p.out) {
    p.out = false;
    Object.assign(p, { shield: 2, safe: 2.5 });
    g.burst(p.x, p.y, p.color, 20);
    g.float(p.x, p.y - 30, `${p.name} is back`, p.color);
  }
}

/* The computer's: to what is lowest and nobody else is at, and out of the way of what falls. It is not always awake. */
function think(g, p, dt, lift) {
  const base = g.h - GROUND - 48 - p.seat * 9;
  if ((p.wait -= dt) <= 0) {
    p.wait = 0.28 + Math.random() * 0.3;
    p.off = (Math.random() - 0.5) * 30 + (p.seat - (g.players.length - 1) / 2) * 14;
    p.sees = Math.random() < 0.72;
    let least = 1e9;
    p.aim = null;
    for (const f of g.foes) {
      if (f.kind === "hail" || f.y < -10) continue;
      const taken = g.players.some((o) => o !== p && !o.out && Math.abs(o.x - f.x) < 40 && Math.abs(o.x - f.x) < Math.abs(p.x - f.x));
      const cost = (g.h - f.y) * 0.7 + Math.abs(f.x - p.x) + (taken ? 190 : 0) - (f.kind === "spitter" ? 120 : 0);
      if (cost < least) { least = cost; p.aim = f; }
    }
    const q = g.gifts.find((q) => q.y > g.h * 0.3 && Math.abs(q.x - p.x) < 190);
    if (q) p.aim = q;
  }
  let x = p.aim ? p.aim.x + (p.aim.kind in GIFTS ? 0 : p.off) : g.w * (0.3 + 0.4 * (p.seat % 2)), y = base;
  if (p.aim && p.aim.kind in GIFTS && Math.abs(p.aim.x - p.x) < 50) y = clamp(p.aim.y + 10, g.h * 0.5, base);
  if (p.sees) {
    let push = 0;
    for (const d of g.dust) if (d.y < p.y + 8 && p.y - d.y < 110 && Math.abs(d.x + (d.vx * (p.y - d.y)) / Math.max(d.vy, 40) - p.x) < 26) push = p.x >= d.x ? 60 : -60;
    for (const f of g.foes) if (f.y < p.y + 20 && p.y - f.y < (f.kind === "hail" ? 300 : 70) && Math.abs(f.x - p.x) < f.r + 16) push = p.x >= f.x ? 60 : -60;
    if (push) x = p.x + (p.x + push < 20 || p.x + push > g.w - 20 ? -push : push);
  }
  const most = 430 * dt;
  p.at.x = clamp(p.at.x + clamp(x - p.at.x, -most, most), 0, g.w);
  p.at.y += clamp(y + lift - p.at.y, -most, most);
}

/* ---- how it looks ---- */

const STARS = Array.from({ length: 46 }, (_, i) => [((i * 0.6180339) % 1), ((i * 0.7548776) % 1) * 0.72, 0.6 + ((i * 7) % 5) * 0.22, 25 + ((i * 13) % 50)]);

function sky(c, g) {
  // The night goes by: with each wave it is a little later.
  const wave = g.wave ?? 0, k = g.dawn ? clamp(0.4 + g.dawn * 0.6, 0, 1) : (Math.max(0, wave - 1) / WAVES.length) * 0.42, at = (a, b) => mix(a, b, k);
  const s = c.createLinearGradient(0, 0, 0, g.h);
  s.addColorStop(0, at("#0a1230", "#3f6fb0"));
  s.addColorStop(0.55, at("#1a1d4c", "#b58ab8"));
  s.addColorStop(0.9, at("#3a2a66", "#ffb487"));
  s.addColorStop(1, at("#4b2f6c", "#ffd59a"));
  c.fillStyle = s;
  c.fillRect(0, 0, g.w, g.h);
  for (const [x, y, r, a] of STARS) { c.fillStyle = `#ffffff/${Math.round(a * (1 - k))}`; c.beginPath(); c.arc(x * g.w, y * g.h, r, 0, 7); c.fill(); }
  const way = (wave + 0.5) / (WAVES.length + 1), mx = g.w * (0.1 + 0.8 * way), my = g.h * (0.3 - 0.2 * Math.sin(way * Math.PI)) + 8;
  const halo = c.createRadialGradient(mx, my, 8, mx, my, 80);
  halo.addColorStop(0, `#fff3cf/${Math.round(26 * (1 - k))}`);
  halo.addColorStop(1, "#fff3cf/0");
  c.fillStyle = halo;
  c.beginPath(); c.arc(mx, my, 80, 0, 7); c.fill();
  c.fillStyle = `#fff3cf/${Math.round(100 - 65 * k)}`;
  c.beginPath(); c.arc(mx, my, 19, 0.35, 5.0); c.bezierCurveTo(mx - 9, my - 9, mx - 5, my + 11, mx + 17.8, my + 6.5); c.fill();
  if (g.dawn) {
    const y = g.h - GROUND + 30 - g.dawn * 74, sun = c.createRadialGradient(g.w / 2, y, 10, g.w / 2, y, 210);
    sun.addColorStop(0, "#fff0b8/90"); sun.addColorStop(0.18, "#ffd98a/60"); sun.addColorStop(1, "#ffb870/0");
    c.fillStyle = sun;
    c.fillRect(0, 0, g.w, g.h);
    c.fillStyle = "#fff6d8"; c.beginPath(); c.arc(g.w / 2, y, 30, 0, 7); c.fill();
  }
  const hills = (y, high, wide, color) => { c.fillStyle = color; c.beginPath(); c.moveTo(0, g.h); for (let x = 0; x <= g.w + 20; x += 20) c.lineTo(x, y - high * Math.sin(x / wide) - high * 0.5 * Math.sin(x / (wide * 0.37) + 2)); c.lineTo(g.w, g.h); c.fill(); };
  hills(g.h - GROUND - 6, 15, 88, at("#241f55", "#a06a94"));
  hills(g.h - 30, 9, 61, at("#191845", "#6d4a7c"));
  town(c, g, k);
}
function town(c, g, k) {
  const wall = mix("#0d0f2a", "#3a2c50", k), roof = mix("#14163a", "#513a5f", k), wide = g.w / LIGHTS;
  for (let i = 0; i < LIGHTS; i++) { // the light around them lies behind all
    if (!g.lit?.[i]) continue;
    const x = house(g, i), y = g.h - 27, glow = c.createRadialGradient(x, y, 4, x, y, 50);
    glow.addColorStop(0, "#ffc35c/50"); glow.addColorStop(0.45, "#ffb04a/16"); glow.addColorStop(1, "#ffb04a/0");
    c.fillStyle = glow;
    c.beginPath(); c.arc(x, y, 50, 0, 7); c.fill();
  }
  for (let i = 0; i < LIGHTS; i++) {
    const x = house(g, i), w = wide * (0.62 + ((i * 7) % 4) * 0.07), h = 21 + ((i * 5) % 4) * 5, y = g.h - h, on = g.lit?.[i] ?? true, kind = (i * 3) % 4;
    c.fillStyle = wall;
    c.fillRect(x - w / 2, y, w, h);
    c.fillStyle = roof;
    c.beginPath();
    if (kind === 0) { c.moveTo(x - w / 2 - 4, y + 1); c.lineTo(x, y - 15); c.lineTo(x + w / 2 + 4, y + 1); } else if (kind === 1) { c.moveTo(x - w / 2 - 3, y + 1); c.lineTo(x - w / 2 + 6, y - 11); c.lineTo(x + w / 2 - 6, y - 11); c.lineTo(x + w / 2 + 3, y + 1); } else if (kind === 2) { c.moveTo(x - w / 2, y + 1); c.lineTo(x - w / 2, y - 7); c.lineTo(x + w / 2 + 3, y + 1); c.rect(x - 7, y - 24, 14, 26); c.moveTo(x - 10, y - 23); c.lineTo(x, y - 37); c.lineTo(x + 10, y - 23); } else { c.rect(x - w / 2 - 2, y - 4, w + 4, 6); c.rect(x + w / 2 - 12, y - 14, 6, 12); }
    c.fill();
    c.fillStyle = on ? "#ffd47c" : mix("#1d2047", "#4a3a5e", k);
    if (kind === 2) { c.beginPath(); c.roundRect(x - 3.4, y - 18, 6.8, 10, 3.4); c.fill(); }
    for (const s of w > 36 ? [-1, 0, 1] : [-0.62, 0.62]) { const wx = x + s * 11 - 3.6, wy = y + 6; c.beginPath(); c.roundRect(wx, wy, 7.2, 9, 1.6); c.fill(); }
  }
  c.fillStyle = wall;
  c.fillRect(0, g.h - 3, g.w, 3);
}

const HULL = ["M0-19 14 12 0 6-14 12Z", "M0-17C9-17 12-7 12 1L17 13 7 10H-7L-17 13-12 1C-12-7-9-17 0-17Z", "M-12-17-5 1H5L12-17 16 10 6 14H-6L-16 10Z", "M0-14 19 5 15 14 5 8 0 14-5 8-15 14-19 5Z"];

function ship(c, g, p) {
  const t = g.t ?? 0;
  c.save();
  c.translate(p.x, p.y);
  c.fillStyle = p.color + "/16";
  c.beginPath(); c.arc(0, 0, 29, 0, 7); c.fill();
  c.lineCap = "round";
  c.lineWidth = 3;
  c.strokeStyle = p.color; // what it can take yet
  c.beginPath(); for (let i = 0; i < p.shield; i++) { const a = Math.PI / 2 + ((i - (SHIELD - 1) / 2) * 2 * Math.PI) / SHIELD; c.moveTo(25 * Math.cos(a - 0.82), 25 * Math.sin(a - 0.82)); c.arc(0, 0, 25, a - 0.82, a + 0.82); } c.stroke();
  c.rotate(p.lean);
  c.scale(1 + Math.abs(p.lean) * -0.3, 1);
  c.globalAlpha = p.safe > 0 && p.shield < SHIELD ? 0.55 : 1;
  const long = 9 + 4 * Math.sin(t * 31 + p.seat * 2);
  c.fillStyle = "#ffe9b0/85";
  c.beginPath(); c.moveTo(-4.5, 11); c.lineTo(0, 13 + long); c.lineTo(4.5, 11); c.fill();
  c.fillStyle = p.color;
  c.fill(HULL[p.seat % 4]);
  c.strokeStyle = "#ffffff/55";
  c.lineWidth = 1.4;
  c.lineJoin = "round";
  c.stroke(HULL[p.seat % 4]);
  c.restore();
  c.fillStyle = p.ink; // (it stays upright: letters that turn have to be made anew for every picture)
  const sign = g.sign(p);
  c.font = `700 ${sign.length > 1 ? 9.5 : 11}px sans`;
  c.textAlign = "center";
  c.textBaseline = "middle";
  c.fillText(sign, Math.round(p.x), Math.round(p.y + 2));
}
function spark(c, g, p) { // somebody who is out: a small light, that can still catch something
  c.fillStyle = p.color + "/22";
  c.beginPath(); c.arc(p.x, p.y, 15, 0, 7); c.fill();
  c.strokeStyle = p.color; c.lineWidth = 1.6; c.setLineDash([3, 4]);
  c.beginPath(); c.arc(p.x, p.y, 15, 0, 7); c.stroke(); c.setLineDash([]);
  c.fillStyle = p.color;
  c.beginPath(); c.arc(p.x, p.y, 4.5, 0, 7); c.fill();
  g.name(c, p, p.x, p.y - 27);
}

const wings = (c, f, t, long, wide) => { // (four of them, one path for all that have the same)
  const k = 0.5 + 0.5 * Math.abs(Math.sin(t * 8 + f.turn));
  for (const s of [-1, 1]) {
    c.moveTo(f.x, f.y);
    c.bezierCurveTo(f.x + s * long * 0.3 * k, f.y - wide * 1.5, f.x + s * long * 1.25 * k, f.y - wide * 1.25, f.x + s * long * k, f.y + wide * 0.1);
    c.bezierCurveTo(f.x + s * long * 0.9 * k, f.y + wide * 1.1, f.x + s * long * 0.35 * k, f.y + wide * 1.35, f.x, f.y + 2);
  }
};
function small(c, all, t, color, long, wide) { // moths and the like, all at once: that is far quicker than one by one
  if (!all.length) return;
  c.fillStyle = color;
  c.beginPath(); for (const f of all) wings(c, f, t, long, wide); c.fill();
  c.fillStyle = "#57508f";
  c.beginPath(); for (const f of all) { c.moveTo(f.x + 2.6, f.y); c.ellipse(f.x, f.y + 1, 2.6, 6.4, 0, 0, 6.3); } c.fill();
  c.fillStyle = "#ffe08a";
  c.beginPath(); for (const f of all) for (const s of [-1.9, 1.9]) { c.moveTo(f.x + s + 1.5, f.y - 5); c.arc(f.x + s, f.y - 5, 1.5, 0, 6.3); } c.fill();
}
function beetle(c, f) {
  c.fillStyle = f.lit > 0 ? "#ffffff" : "#b9c4ec";
  c.beginPath(); c.arc(f.x, f.y, f.r - 1, Math.PI, 0); c.bezierCurveTo(f.x + f.r, f.y + 12, f.x + 8, f.y + 17, f.x, f.y + 18); c.bezierCurveTo(f.x - 8, f.y + 17, f.x - f.r, f.y + 12, f.x - f.r + 1, f.y); c.fill();
  c.strokeStyle = "#5b6399"; c.lineWidth = 2;
  c.beginPath(); c.moveTo(f.x, f.y - f.r + 2); c.lineTo(f.x, f.y + 10); c.moveTo(f.x - 15, f.y - 4); c.quadraticCurveTo(f.x, f.y - 11, f.x + 15, f.y - 4); c.stroke();
  // How many it takes yet can be seen on its back.
  c.fillStyle = "#5b6399";
  c.beginPath(); for (let i = 0; i < Math.ceil(f.hp) - 1; i++) { const x = f.x + [-8, 8, -7, 7][i % 4], y = f.y + [2, 2, 9, 9][i % 4]; c.moveTo(x + 2.4, y); c.arc(x, y, 2.4, 0, 6.3); } c.fill();
  c.fillStyle = "#ffe08a";
  c.beginPath(); c.arc(f.x - 5, f.y + 14, 2, 0, 7); c.arc(f.x + 5, f.y + 14, 2, 0, 7); c.fill();
}
function spitter(c, f, t) {
  c.fillStyle = f.lit > 0 ? "#ffffff" : "#f1dcc2";
  c.beginPath(); wings(c, { x: f.x, y: f.y - 4, turn: f.turn }, t * 1.6, 25, 11); c.fill();
  c.fillStyle = "#a3566e";
  c.beginPath(); c.arc(f.x, f.y + 2, 10, 0, 7); c.fill();
  const open = f.load < 0.5 ? 5 : 2.6; // (it is seen a moment before)
  c.fillStyle = f.load < 0.5 ? "#ff6b84" : "#4b2238";
  c.beginPath(); c.arc(f.x, f.y + 7, open, 0, 7); c.fill();
  c.fillStyle = "#ffe08a";
  c.beginPath(); c.arc(f.x - 4, f.y - 1, 2.2, 0, 7); c.arc(f.x + 4, f.y - 1, 2.2, 0, 7); c.fill();
}
function puff(c, f, t) {
  const r = f.r - 4 + Math.sin(t * 3 + f.turn) * 1.2;
  c.fillStyle = f.lit > 0 ? "#ffffff" : "#cfd9ee";
  c.beginPath();
  for (let i = 0; i < 7; i++) { const a = (i / 7) * 6.283 + f.turn + t * 0.5, x = f.x + Math.cos(a) * r * 0.66, y = f.y + Math.sin(a) * r * 0.66; c.moveTo(x + r * 0.5, y); c.arc(x, y, r * 0.5, 0, 6.3); }
  c.moveTo(f.x + r * 0.7, f.y); c.arc(f.x, f.y, r * 0.7, 0, 6.3);
  c.fill();
  c.fillStyle = "#3c4572";
  c.beginPath(); c.arc(f.x - 4.5, f.y - 1, 2.3, 0, 7); c.arc(f.x + 4.5, f.y - 1, 2.3, 0, 7); c.fill();
}
function giantOne(c, g, f, t) {
  const k = 0.72 + 0.28 * Math.abs(Math.sin(t * 2.6)), pale = mix(f.queen ? "#eecbe0" : "#cfc8f0", "#ffffff", f.lit > 0 ? 0.5 : 0), deep = f.queen ? "#b0689a" : "#7d74bd";
  c.save();
  c.translate(f.x, f.y);
  c.scale(1.12, 1.12);
  c.save();
  c.scale(k, 1);
  for (const s of [-1, 1]) {
    c.fillStyle = pale;
    c.beginPath(); c.moveTo(0, -8); c.bezierCurveTo(s * 20, -52, s * 82, -50, s * 74, -8); c.bezierCurveTo(s * 70, 8, s * 40, 10, 0, 6); c.fill();
    c.beginPath(); c.moveTo(0, 2); c.bezierCurveTo(s * 40, 4, s * 62, 18, s * 50, 40); c.bezierCurveTo(s * 40, 52, s * 12, 36, 0, 14); c.fill();
    c.fillStyle = deep;
    c.beginPath(); c.arc(s * 50, -18, 11, 0, 7); c.arc(s * 36, 25, 6.5, 0, 7); c.fill();
    c.fillStyle = "#ffe08a";
    c.beginPath(); c.arc(s * 50, -18, 5, 0, 7); c.fill();
  }
  c.restore();
  c.fillStyle = deep;
  c.beginPath(); c.ellipse(0, 6, 11, 31, 0, 0, 7); c.arc(0, -22, 13, 0, 7); c.fill();
  c.strokeStyle = deep; c.lineWidth = 2.5; c.lineCap = "round";
  c.beginPath(); for (const s of [-1, 1]) { c.moveTo(s * 5, -33); c.quadraticCurveTo(s * 8, -48, s * 21, -50); } c.stroke();
  c.fillStyle = "#ffe08a";
  c.beginPath(); c.arc(-6, -22, 4.2, 0, 7); c.arc(6, -22, 4.2, 0, 7); c.fill();
  c.fillStyle = "#2c1f45";
  c.beginPath(); c.arc(-5.4, -20.6, 1.9, 0, 7); c.arc(5.4, -20.6, 1.9, 0, 7); c.fill();
  if (f.queen) g.icon(c, "crown", 0, -46, 24, "#ffcf70", true);
  c.restore();
  const w = Math.min(260, g.w * 0.6); // how much of it is left
  c.fillStyle = "#0b0e15/55"; c.beginPath(); c.roundRect(g.w / 2 - w / 2, 12, w, 8, 4); c.fill();
  c.fillStyle = "#ffcf70"; c.beginPath(); c.roundRect(g.w / 2 - w / 2, 12, Math.max(8, (w * f.hp) / f.full), 8, 4); c.fill();
}

function draw(c, g) {
  const t = g.t ?? 0, of = (k) => g.foes.filter((f) => f.kind === k);
  for (const o of g.glow) { c.fillStyle = `#ff6b6b/${Math.round(38 * (1 - o.t / 1.2))}`; c.beginPath(); c.arc(o.x, g.h - 24, 18 + 26 * o.t, 0, 7); c.fill(); }
  // Where it will fall, before it does.
  const hail = of("hail");
  c.strokeStyle = "#bfe6ff/40"; c.lineWidth = 2; c.setLineDash([3, 9]);
  for (const f of hail) if (f.t < 0.8) { c.beginPath(); c.moveTo(f.x, 0); c.lineTo(f.x, g.h - GROUND); c.stroke(); }
  c.setLineDash([]);
  // Two who are near each other.
  c.lineCap = "round";
  for (const p of g.players) if (p.mate && !p.out && p.seat < p.mate.seat) { c.strokeStyle = "#fff4cf/30"; c.lineWidth = 9; c.beginPath(); c.moveTo(p.x, p.y); c.lineTo(p.mate.x, p.mate.y); c.stroke(); c.strokeStyle = "#fff4cf/85"; c.lineWidth = 2; c.stroke(); }
  for (const p of g.players) for (const strong of [false, true]) {
    const mine = g.shots.filter((s) => s.p === p && s.strong === strong);
    if (!mine.length) continue;
    c.beginPath(); for (const s of mine) { c.moveTo(s.x, s.y + 7); c.lineTo(s.x - s.vx * 0.022, s.y - 7); }
    c.strokeStyle = p.color + "/45"; c.lineWidth = strong ? 12 : 7; c.stroke();
    c.strokeStyle = strong ? "#fffbe8" : p.color; c.lineWidth = strong ? 5 : 3; c.stroke();
  }
  small(c, of("moth"), t, "#d9d3f4", 17, 8);
  small(c, of("swift"), t * 1.5, "#f4cfe2", 15, 6.5);
  small(c, of("fluff"), t, "#cfd9ee", 11, 6);
  for (const f of g.foes) if (f.kind === "beetle") beetle(c, f); else if (f.kind === "spitter") spitter(c, f, t); else if (f.kind === "puff") puff(c, f, t); else if (f.kind === "giant") giantOne(c, g, f, t);
  c.fillStyle = "#c9ecff";
  for (const f of hail) if (f.t >= 0.8) { c.beginPath(); c.moveTo(f.x, f.y + 13); c.lineTo(f.x - 6, f.y - 2); c.lineTo(f.x, f.y - 15); c.lineTo(f.x + 6, f.y - 2); c.fill(); }
  for (const q of g.gifts) {
    const [icon, color] = GIFTS[q.kind], r = 16 + Math.sin(q.t * 5) * 1.2;
    c.fillStyle = color + "/24"; c.beginPath(); c.arc(q.x, q.y, r + 7, 0, 7); c.fill();
    c.fillStyle = "#171a33"; c.strokeStyle = color; c.lineWidth = 2.5; c.beginPath(); c.arc(q.x, q.y, r, 0, 7); c.fill(); c.stroke();
    g.icon(c, icon, q.x, q.y, 19, color);
  }
  for (const r of g.rings) { const a = clamp(1 - r.r / 760, 0, 1); c.strokeStyle = `#e3d4ff/${Math.round(70 * a)}`; c.lineWidth = 10; c.beginPath(); c.arc(r.x, r.y, r.r, 0, 7); c.stroke(); c.strokeStyle = `#ffffff/${Math.round(80 * a)}`; c.lineWidth = 2; c.stroke(); }
  for (const p of g.players) if (p.out) spark(c, g, p); else { ship(c, g, p); if (p.safe > 0) g.name(c, p, p.x, p.y - 37); } // (at the start, and after something has happened to it: else its colour, shape and letter say enough)
  if (g.dust.length) {
    const dots = (r) => { c.beginPath(); for (const d of g.dust) { c.moveTo(d.x + r, d.y); c.arc(d.x, d.y, r, 0, 6.3); } c.fill(); };
    c.fillStyle = "#ff5d7a/32"; dots(9.5);
    c.fillStyle = "#ff5d7a"; dots(5.6);
    c.fillStyle = "#fff0f3"; dots(2.5);
  }
  // What helps all of them just now, and for how long.
  let x = 22;
  for (const [what, most] of [["three", 9], ["slow", 7]]) if (g[what] > 0) {
    const [icon, color] = GIFTS[what];
    c.fillStyle = "#0b0e15/50"; c.beginPath(); c.arc(x, 24, 14, 0, 7); c.fill();
    c.strokeStyle = color; c.lineWidth = 2.5; c.beginPath(); c.arc(x, 24, 14, -Math.PI / 2, -Math.PI / 2 + (6.283 * g[what]) / most); c.stroke();
    g.icon(c, icon, x, 24, 15, color);
    x += 36;
  }
  if (g.say) {
    const s = g.say, a = clamp(Math.min(s.t * 5, (2.2 - s.t) * 3), 0, 1), y = g.h * 0.3;
    c.globalAlpha = a;
    c.textAlign = "center"; c.textBaseline = "middle";
    c.fillStyle = "#ffffff"; c.font = "800 27px sans"; c.fillText(s.text, g.w / 2, y);
    if (!g.over && !g.dawn) { c.fillStyle = "#ffcf70"; c.font = "600 14px sans"; c.fillText(`${g.night > 1 ? `Night ${g.night}, wave` : "Wave"} ${g.wave} of ${WAVES.length}`, g.w / 2, y - 27); }
    c.globalAlpha = 1;
  }
}

const EVENING = 10 * 3600000;

export default function NightWatch({ settings, width }) {
  // Once they have made it to the morning the next night is harder, and after one that they have lost easier.
  const [nights, setNights] = useStore("nights", { at: 0, night: 1 }), night = Date.now() - nights.at < EVENING ? nights.night : 1;
  const won = (yes) => setNights({ at: Date.now(), night: Math.max(1, night + (yes ? 1 : -1)) });
  const lift = (g) => clamp((46 * g.w) / Math.max(width, 200), 42, 78); // (about as much as a finger covers)
  const game = useGame({
    players: [1, 4],
    bots: clamp(Number(settings.ships) || 0, 0, 4),
    together: true,
    field: 560,
    fps: 60,
    start: (g) => start(g, night),
    join,
    step: (g, dt) => step(g, dt, lift(g), won),
    bot: (g, p, dt) => think(g, p, dt, lift(g)),
  });
  return <Game of={game} how={`${night > 1 ? `Night ${night}, and more of them come. ` : ""}Move your ship. It fires by itself. Keep the moths from the lights.`} back={sky} draw={draw} />;
}
