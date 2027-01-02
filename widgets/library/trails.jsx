export const widget = {
  name: "Light trails",
  about: "Everybody draws a line behind them, and nobody may touch one. For two to six.",
  icon: "spline",
  kind: "Games",
  size: [480, 560],
  accent: "#5fe3d0",
  settings: {
    rounds: { label: "Rounds", type: "number", value: 5 },
    others: { label: "Players at least, with the computer’s", type: "number", value: 4 },
  },
  sample: { players: [{ name: "Ana", color: "#ff9429", points: 4 }, { name: "Kim", color: "#4299ff", points: 7 }, { name: "Robin", color: "#f561ad", points: 5 }, { name: "Alex", color: "#4dd173", points: 3 }], run: 11 },
};

const SPEED = 128, BEND = 27;    // a second; and how tight one can turn
const HEAD = 13, LINE = 8, HIT = 7; // how large they are drawn, and how near a line one's middle may come: nearer than it looks
const FREE = 170, ON = 250, GAP = 58; // how far one gets before the line begins, how long it is then, until it leaves a gap
const HOP = 0.5, MORE = 0.35, LOAD = 4.5; // seconds in the air, how much longer if there is a line below, and until the next time
const CLOSE = 18, IN = 9;        // seconds until the walls come in, and how fast
const CELL = 16;

const clamp = (v, low, high) => Math.min(Math.max(v, low), high);
const turn = (a) => a - Math.round(a / 6.28319) * 6.28319; // the short way round

/* ---- the lines ---- */

const cell = (g, x, y) => clamp(Math.floor(y / CELL), 0, g.rows - 1) * g.cols + clamp(Math.floor(x / CELL), 0, g.cols - 1);
/* The line that is nearer than `r` to a place. (What one has only just drawn oneself does not count.) */
function touches(g, p, x, y, r) {
  const i = clamp(Math.floor(x / CELL), 0, g.cols - 1), j = clamp(Math.floor(y / CELL), 0, g.rows - 1);
  for (let b = Math.max(0, j - 1); b <= Math.min(g.rows - 1, j + 1); b++) for (let a = Math.max(0, i - 1); a <= Math.min(g.cols - 1, i + 1); a++) for (const d of g.dots[b * g.cols + a] ?? []) {
    if (d.line.gone || (d.line === p.line && p.far - d.far < 45)) continue;
    if ((d.x - x) ** 2 + (d.y - y) ** 2 < r * r) return d.line;
  }
  return null;
}
function draws(g, p) {
  const on = !(p.air > 0) && p.far > FREE && (p.far - FREE) % (ON + GAP) < ON, { line } = p;
  if (!on) { if (line.on) line.runs.at(-1).push(p.x, p.y); line.on = false; return; }
  if (!line.on) { line.on = true; line.runs.push([p.x, p.y]); line.dir = p.dir; line.at = 0; }
  if (Math.abs(turn(p.dir - line.dir)) > 0.13) { line.runs.at(-1).push(p.x, p.y); line.dir = p.dir; }
  if (p.far - line.at >= 5) { line.at = p.far; (g.dots[cell(g, p.x, p.y)] ??= []).push({ x: p.x, y: p.y, far: p.far, line }); }
}

/* ---- the rules ---- */

const riding = (g) => g.players.filter((p) => !p.fell);
function start(g) {
  g.game = 1;
  g.cols = Math.ceil(g.w / CELL);
  g.rows = Math.ceil(g.h / CELL);
  lay(g);
}
function lay(g) { // everybody in a ring, in another order each time, and side by side with nobody
  g.t = 0;
  g.in = 0;
  g.over = 0;
  g.won = null;
  g.dots = [];
  g.lines = [];
  const n = g.players.length, from = Math.random() * 7, order = g.players.map((p) => [Math.random(), p]).sort((a, b) => a[0] - b[0]);
  order.forEach(([, p], i) => stand(g, p, from + (i / n) * 6.283));
}
function stand(g, p, a) {
  const line = { p, runs: [], on: false, gone: 0 };
  Object.assign(p, { x: g.w / 2 + Math.cos(a) * g.w * 0.33, y: g.h / 2 + Math.sin(a) * g.h * 0.33, dir: a + 2.3, line, far: 0, air: 0, more: 0, high: 0, load: 0.4, fell: 0, met: null, wait: Math.random() * 0.2, late: false });
  g.lines.push(line);
}
function join(g, p) { // (in the middle of a round: they are in for the next one)
  if (p.x !== undefined) return;
  stand(g, p, Math.random() * 7);
  if (g.clock > 0 && g.t > 1) { p.fell = 1e9; p.late = true; }
}
function leave(g, p) { if (p.line) p.line.gone ||= g.now; }

function hop(g, p) {
  if (p.fell || p.load > 0 || g.over) return;
  p.air = HOP;
  p.more = MORE;
  p.load = LOAD;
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
  if (e.key || (p.free && g.now - p.free > 80)) hop(g, p); else p.tap = { x, y, at: g.now }; // (a finger comes from nowhere)
}
function release(g, p, x, y, e) {
  const { tap } = p;
  p.tap = null;
  p.let = g.now;
  if (tap && !e.cancelled && g.now - tap.at < 220 && Math.hypot(x - tap.x, y - tap.y) < 12) hop(g, p);
}

/* Towards the pointer, but not round and round it: whoever has been there goes straight on until it moves again, and so
   does who cannot turn that tightly. */
function steer(g, p, dt) {
  let want = p.dir;
  const box = [g.in + HEAD, g.in + HEAD, g.w - g.in - HEAD, g.h - g.in - HEAD];
  if (p.way.x || p.way.y) want = Math.atan2(p.way.y, p.way.x);
  else {
    const x = clamp(p.at.x, box[0] + 2, box[2] - 2), y = clamp(p.at.y, box[1] + 2, box[3] - 2), d = Math.hypot(x - p.x, y - p.y);
    if (d < 20) p.met = [x, y];
    if (p.met && Math.hypot(x - p.met[0], y - p.met[1]) > 14) p.met = null;
    const side = Math.sign(Math.cos(p.dir) * (y - p.y) - Math.sin(p.dir) * (x - p.x)) || 1;
    const tight = Math.hypot(x - (p.x - Math.sin(p.dir) * side * BEND), y - (p.y + Math.cos(p.dir) * side * BEND)) < BEND - 3;
    if (!p.met && !tight) want = Math.atan2(y - p.y, x - p.x);
  }
  let by = turn(want - p.dir);
  if (Math.abs(by) > 2.7) by = Math.abs(by) * (Math.sign(Math.cos(p.dir) * (g.h / 2 - p.y) - Math.sin(p.dir) * (g.w / 2 - p.x)) || 1); // (right back: round the side with more room)
  p.dir += clamp(by, (-SPEED / BEND) * dt, (SPEED / BEND) * dt);
  p.x += Math.cos(p.dir) * SPEED * dt;
  p.y += Math.sin(p.dir) * SPEED * dt;
  p.far += SPEED * dt;
  // The walls do no harm: one goes along them.
  const along = (c, at, mid) => (Math.abs(c) > 0.15 ? Math.sign(c) : Math.sign(mid - at) || 1);
  if (p.x < box[0] || p.x > box[2]) {
    const out = p.x < box[0] ? -1 : 1;
    p.x = clamp(p.x, box[0], box[2]);
    if (Math.cos(p.dir) * out > 0) p.dir = (along(Math.sin(p.dir), p.y, g.h / 2) * Math.PI) / 2;
  }
  if (p.y < box[1] || p.y > box[3]) {
    const out = p.y < box[1] ? -1 : 1;
    p.y = clamp(p.y, box[1], box[3]);
    if (Math.sin(p.dir) * out > 0) p.dir = along(Math.cos(p.dir), p.x, g.w / 2) > 0 ? 0 : Math.PI;
  }
}

const above = (g, p, text) => g.float(clamp(p.x, 36, g.w - 36), Math.max(p.y - 24, 14), text, p.color); // (also of who rides along a wall)
function fall(g, p, by) {
  g.burst(p.x, p.y, p.color, 20);
  for (const run of p.line.runs) for (let i = 0; i < run.length; i += 8) g.burst(run[i], run[i + 1], p.color, 1);
  for (const o of riding(g)) { o.points++; if (o !== by) above(g, o, "+1"); }
  if (by && by !== p) { by.points++; above(g, by, by.fell ? "+1" : "+2"); } // (it was their line)
}

function step(g, dt) {
  glides(g);
  if (g.over) { // a moment to see who it was
    if ((g.over -= dt) > 0) return;
    g.over = 0;
    if (g.game >= g.rounds) return g.end(best(g));
    g.game++;
    lay(g);
    return g.ready();
  }
  g.t += dt;
  if (g.t > CLOSE) g.in = Math.min(Math.min(g.w, g.h) / 2 - 70, g.in + IN * dt);
  const n = Math.ceil((SPEED * dt) / 4), h = dt / n;
  for (let i = 0; i < n; i++) {
    const out = [], all = riding(g);
    for (const p of all) steer(g, p, h);
    for (const p of all) { // (all of them have moved: nobody is first)
      p.load = Math.max(0, p.load - h);
      if (p.air > 0) {
        p.air -= h;
        if (p.air <= 0 && p.more > 0 && touches(g, p, p.x, p.y, HIT + 2)) { p.more -= h; p.air = 1e-4; } // (nobody comes down on a line that they are about to have crossed; but they cannot ride along on it)
      }
      draws(g, p);
    }
    for (const p of all) {
      if (p.air > 0) continue;
      const line = touches(g, p, p.x, p.y, HIT);
      if (line) out.push([p, line.p]);
    }
    for (const [p] of out) p.fell = p.line.gone = g.now; // (two at once are both out, whoever comes first in the row)
    for (const [p, by] of out) fall(g, p, by);
    if (riding(g).length < 2) break;
  }
  for (const p of g.players) p.high += ((p.air > 0.07 || (p.air > 0 && touches(g, p, p.x, p.y, HIT + 2)) ? 1 : 0) - p.high) * (1 - Math.exp(-dt * 22)); // (one sees for as long as it lasts that they are up)
  const left = riding(g);
  if (left.length < 2) {
    g.over = 1.7;
    g.won = left[0] ?? null;
    if (g.won) g.burst(g.won.x, g.won.y, g.won.color, 26);
  }
}
const best = (g) => { const most = Math.max(...g.players.map((p) => p.points)); return g.players.filter((p) => p.points === most); };

/* ---- the computer ---- */

/* How far one gets in a direction. */
function room(g, p, a, most) {
  let x = p.x, y = p.y, dir = p.dir, far = 0;
  while (far < most) {
    dir += clamp(turn(a - dir), -9 / BEND, 9 / BEND);
    x += Math.cos(dir) * 9;
    y += Math.sin(dir) * 9;
    far += 9;
    if (x < g.in + 8 || y < g.in + 8 || x > g.w - g.in - 8 || y > g.h - g.in - 8 || touches(g, p, x, y, 13)) break;
    const t = far / SPEED; // (and where the others will be by then)
    if (t < 0.9 && g.players.some((o) => o !== p && !o.fell && Math.hypot(o.x + Math.cos(o.dir) * SPEED * t - x, o.y + Math.sin(o.dir) * SPEED * t - y) < 30)) break;
  }
  return far;
}
/* It looks where there is most room, goes for the place in front of somebody when there is enough, and hops when it has to. */
function think(g, p, dt) {
  if (p.fell || (p.wait -= dt) > 0) return;
  p.wait = 0.15 + Math.random() * 0.2; // (at times it does not look for a while)
  if (Math.random() < 0.05) p.wait += 0.5;
  const near = riding(g).filter((o) => o !== p).sort((a, b) => Math.hypot(a.x - p.x, a.y - p.y) - Math.hypot(b.x - p.x, b.y - p.y))[0];
  const goal = near ? Math.atan2(near.y + Math.sin(near.dir) * 90 - p.y, near.x + Math.cos(near.dir) * 90 - p.x) : p.dir;
  let most = -1, to = p.dir, free = 0;
  for (let k = -4; k <= 4; k++) {
    const a = p.dir + k * 0.5, far = room(g, p, a, 160), worth = far * (0.85 + Math.random() * 0.3) - Math.abs(k) * 3 + (far > 110 ? 26 * Math.cos(a - goal) : 0);
    if (worth > most) { most = worth; to = a; free = far; }
  }
  p.met = null;
  p.at.x = p.x + Math.cos(to) * 120;
  p.at.y = p.y + Math.sin(to) * 120;
  if (free < 45 && !p.load && Math.random() < 0.7) hop(g, p);
}

/* ---- how it looks ---- */

/* Their letter, and the next one too where somebody else has the same. */
const first = (p) => (Array.from(p.name.trim())[0] ?? "?").toUpperCase();
const sign = (g, p) => first(p) + (g.players.some((o) => o !== p && first(o) === first(p)) ? (Array.from(p.name.trim())[1] ?? "").toLowerCase() : "");

function ground(c, g) {
  const deep = c.createRadialGradient(g.w / 2, g.h / 2, 40, g.w / 2, g.h / 2, Math.max(g.w, g.h) * 0.7);
  deep.addColorStop(0, "#17233a");
  deep.addColorStop(1, "#0b1120");
  c.fillStyle = deep;
  c.fillRect(0, 0, g.w, g.h);
  c.fillStyle = "#9fc4ff/26";
  for (let y = 20; y < g.h; y += 32) for (let x = 20; x < g.w; x += 32) { c.beginPath(); c.arc(x, y, 1.3, 0, 7); c.fill(); }
}

/* Who is out stays for a moment, pale, so that one sees what they ran into. */
const fades = (g, since) => (since ? 0.6 * clamp(1 - (g.now - since - 700) / 350, 0, 1) : 1);
function trail(c, g, line) {
  const k = fades(g, line.gone), { p } = line;
  if (k <= 0) return;
  c.lineCap = "round";
  c.lineJoin = "round";
  c.beginPath();
  line.runs.forEach((run, i) => {
    c.moveTo(run[0], run[1]);
    for (let j = 2; j < run.length; j += 2) c.lineTo(run[j], run[j + 1]);
    if (line.on && i === line.runs.length - 1) c.lineTo(p.x, p.y);
  });
  c.strokeStyle = p.color;
  c.globalAlpha = 0.2 * k;
  c.lineWidth = LINE + 9;
  c.stroke();
  c.globalAlpha = k;
  c.lineWidth = LINE * (line.gone ? 0.6 : 1);
  c.stroke();
  c.globalAlpha = 1;
}

function rider(c, g, p, first) {
  const k = fades(g, p.fell);
  if (k <= 0) return;
  const up = p.high, r = HEAD * (1 + up * 0.45), y = p.y - up * 9;
  c.globalAlpha = k;
  if (up > 0.02) { c.fillStyle = "#000000/45"; c.beginPath(); c.arc(p.x + 3, p.y + 7 * up, HEAD, 0, 7); c.fill(); }
  c.fillStyle = p.color;
  c.beginPath(); c.arc(p.x, y, r + 2.5, 0, 7); c.fill();
  c.fillStyle = "#0b1120";
  c.beginPath(); c.arc(p.x, y, r + 0.5, 0, 7); c.fill();
  c.fillStyle = p.color;
  c.beginPath(); c.arc(p.x, y, r - 1.5, 0, 7); c.fill();
  if (!p.fell) { // how far the next hop has loaded
    const ready = 1 - p.load / LOAD;
    c.strokeStyle = ready >= 1 ? "#ffffff" : "#ffffff/75";
    c.lineWidth = 2.2;
    c.beginPath(); c.arc(p.x, y, r + 0.5, -1.5708, -1.5708 + ready * 6.2832); c.stroke();
  }
  c.fillStyle = p.ink;
  const text = sign(g, p);
  c.font = `700 ${Math.round(r * (text.length > 1 ? 0.92 : 1.15))}px sans`;
  c.textAlign = "center";
  c.textBaseline = "middle";
  c.fillText(text, p.x, y + 0.5);
  c.globalAlpha = 1;
  if (p.fell) return;
  if (first) g.icon(c, "crown", p.x, y - 26, 18, "#ffd23f", true);
  else if (g.t < 2.5) { c.globalAlpha = clamp((2.5 - g.t) * 2, 0, 1); g.name(c, p, p.x, y - 29); c.globalAlpha = 1; } // (then it would be in the way)
}

/* Where somebody points. In the countdown too, when the game does not ask yet. */
function aimed(g, p) {
  const at = g.phase === "ready" && pointers().find((a) => a.by.id === p.id), { width, height } = g.size, k = width / g.w;
  return at ? { x: at.x / k, y: (at.y - (height - g.h * k)) / k } : p.at;
}
/* A dotted line to there before it begins. It goes on for two fingers at least: so one sees that one can point far ahead,
   where the hand does not lie on what one looks at. */
function aims(c, g) {
  const a = g.phase === "ready" ? 1 : g.phase === "play" && !g.over ? clamp((1 - g.t) / 0.6, 0, 1) : 0;
  if (a) for (const p of riding(g)) {
    if (p.bot || p.away) continue;
    const to = aimed(g, p), dx = to.x - p.x, dy = to.y - p.y, d = Math.hypot(dx, dy) || 1, far = Math.max(d, (110 * g.w) / g.size.width);
    c.fillStyle = c.strokeStyle = p.color;
    c.globalAlpha = 0.9 * a;
    for (let s = HEAD + 11; s < far; s += 13) if (Math.abs(s - d) > 11) { c.beginPath(); c.arc(p.x + (dx / d) * s, p.y + (dy / d) * s, 2.4, 0, 7); c.fill(); }
    c.lineWidth = 2.5;
    c.beginPath(); c.arc(to.x, to.y, 7, 0, 7); c.stroke();
  }
  c.globalAlpha = 1;
}

function draw(c, g) {
  const { lines } = g;
  for (const line of lines) trail(c, g, line);
  const soon = g.t > CLOSE - 2 && g.phase === "play" && !g.over, d = g.in;
  if (d > 0) { c.fillStyle = "#060912/85"; c.fillRect(0, 0, g.w, d); c.fillRect(0, g.h - d, g.w, d); c.fillRect(0, d, d, g.h - d * 2); c.fillRect(g.w - d, d, d, g.h - d * 2); }
  c.strokeStyle = soon ? "#ff8a7a" : "#9fc4ff/70";
  c.lineWidth = soon ? 3.5 : 2;
  c.beginPath(); c.roundRect(d + 1.5, d + 1.5, g.w - d * 2 - 3, g.h - d * 2 - 3, 6); c.stroke();
  aims(c, g);
  for (const p of g.players) if (p.fell && !p.late) rider(c, g, p);
  for (const p of g.players) if (!p.fell) rider(c, g, p, p === g.won);
  c.textBaseline = "middle";
  if (g.over) { // (where they are not)
    const y = g.h / 2 + (g.won?.y > g.h / 2 ? -124 : 92);
    c.globalAlpha = clamp((1.7 - g.over) * 5, 0, 1);
    c.textAlign = "center";
    c.fillStyle = "#0b1120/85"; // (a line may lie there)
    c.beginPath(); c.roundRect(g.w / 2 - 132, y - 28, 264, 76, 16); c.fill();
    c.font = "700 30px sans";
    c.fillStyle = g.won?.color ?? "#ffffff";
    c.fillText(g.won?.name ?? "Both at once", g.w / 2, y);
    c.font = "600 15px sans";
    c.fillStyle = "#ffffff/80";
    c.fillText(g.won ? `is the last one in round ${g.game}` : `Nobody is left in round ${g.game}`, g.w / 2, y + 27);
    c.globalAlpha = 1;
  }
  c.font = "600 14px sans";
  c.textAlign = "left";
  c.fillStyle = "#ffffff/60";
  c.fillText(`Round ${g.game} of ${g.rounds}`, 14, 18);
  const late = g.players.filter((p) => p.late);
  if (late.length) { c.textAlign = "right"; c.fillText(`Next round: ${late.map((p) => p.name).join(", ")}`, g.w - 14, 18); }
}

export default function Trails({ settings }) {
  const rounds = Math.round(clamp(Number(settings.rounds) || 5, 1, 20));
  const game = useGame({
    players: [2, 6],
    bots: Math.round(clamp(Number(settings.others) || 2, 2, 6)),
    fps: 60,
    field: 600,
    start(g) { g.rounds = rounds; start(g); },
    join,
    leave,
    step,
    press,
    release,
    bot: think,
  });
  game.size = useSize();
  useEffect(() => { if (game.phase === "ready") game.animate(2600); }, [game.phase]); // (so that one sees in the countdown where one points)
  return <Game of={game} how="Point or drag far ahead to steer. Do not touch a line. Tap to hop over one." back={ground} draw={draw} />;
}
