export const widget = {
  name: "Snakes",
  about: "Everybody’s snake follows their own pointer. Eat, grow and cut the others off. For one to eight.",
  icon: "worm",
  kind: "Games",
  size: [480, 560],
  accent: "#7be38b",
  settings: {
    minutes: { label: "Minutes a round", type: "number", value: 2 },
    others: { label: "Snakes at least, with the computer’s", type: "number", value: 5 },
  },
  sample: { players: [{ name: "Ana", color: "#ff9429", points: 41 }, { name: "Kim", color: "#4299ff", points: 36 }, { name: "Robin", color: "#f561ad", points: 27 }, { name: "Alex", color: "#4dd173", points: 18 }], run: 40 },
};

const R = 9.5, GAP = 9;          // how thick a snake is, and how far apart its points are
const SPEED = 148, TURN = 5.2;   // a second: how far, and how much it can turn (radians)
const SLOW = 0.86;               // the computer's are to be caught
const FOOD = ["#ffd166", "#ff8fa3", "#9be7ff", "#c8b6ff", "#b8f2a0", "#ffb37a"];

const thick = (p) => R + Math.min(p.size / 130, 4.5); // (it shows who has grown)
const between = (a, b) => Math.atan2(Math.sin(b - a), Math.cos(b - a)); // the shorter way round from one direction to another
const somewhere = (g) => ({ x: 20 + Math.random() * (g.w - 40), y: 20 + Math.random() * (g.h - 40), color: FOOD[Math.floor(Math.random() * FOOD.length)], worth: 1 });

/* A new one starts where there is most room, and looks to the middle. */
function hatch(g, p) {
  let best = null;
  for (let i = 0; i < 12; i++) {
    const x = 60 + Math.random() * (g.w - 120), y = 60 + Math.random() * (g.h - 120);
    let room = 1e9;
    for (const o of g.players) if (o !== p && o.body) for (const q of o.body) room = Math.min(room, Math.hypot(q[0] - x, q[1] - y));
    if (!best || room > best.room) best = { x, y, room };
  }
  p.x = best.x;
  p.y = best.y;
  p.dir = Math.atan2(g.h / 2 - p.y, g.w / 2 - p.x) + (Math.random() - 0.5);
  p.body = [[p.x, p.y]];
  p.size = 60;
  p.back = p.wait = p.age = 0;
  if (!p.at.x && !p.at.y) { p.at.x = g.w / 2; p.at.y = g.h / 2; }
}

function burst(g, p, by) {
  p.body.forEach(([x, y], i) => { if (i % 3 === 0) { g.food.push({ x: x + Math.random() * 8 - 4, y: y + Math.random() * 8 - 4, color: p.color, worth: 1 }); if (i % 6 === 0) g.burst(x, y, p.color, 3); } });
  g.burst(p.x, p.y, "#ffffff", 8);
  if (by) { by.points += 10; g.float(p.x, p.y - 16, `${by.name} +10`, by.color); }
  p.body = [];
  p.back = 1.6;
}

function step(g, dt) {
  for (const p of g.players) {
    if (p.back > 0) { if ((p.back -= dt) <= 0) { hatch(g, p); g.burst(p.x, p.y, p.color, 12); } continue; }
    p.age += dt;
    // Where they want to go: to the pointer, or as the arrows say.
    const keys = p.way.x || p.way.y, far = Math.hypot(p.at.x - p.x, p.at.y - p.y);
    const want = keys ? Math.atan2(p.way.y, p.way.x) : far > 12 ? Math.atan2(p.at.y - p.y, p.at.x - p.x) : p.dir;
    const turn = between(p.dir, want), most = TURN * dt;
    p.dir += Math.max(-most, Math.min(most, turn));
    const way = SPEED * (p.bot ? SLOW : 1) * dt;
    p.x = Math.max(R, Math.min(g.w - R, p.x + Math.cos(p.dir) * way));
    p.y = Math.max(R, Math.min(g.h - R, p.y + Math.sin(p.dir) * way));
    const neck = p.body[0];
    if (!neck || Math.hypot(neck[0] - p.x, neck[1] - p.y) >= GAP) p.body.unshift([p.x, p.y]);
    while (p.body.length > p.size / GAP) p.body.pop();
    p.near = false;
    for (let i = g.food.length - 1; i >= 0; i--) {
      const f = g.food[i], d = Math.hypot(f.x - p.x, f.y - p.y);
      if (d < 34) { // (it comes the last bit by itself)
        p.near = true;
        f.x += ((p.x - f.x) / d) * 190 * dt || 0;
        f.y += ((p.y - f.y) / d) * 190 * dt || 0;
      }
      if (d > thick(p) + 6) continue;
      p.points += f.worth;
      p.size = Math.min(p.size + 9 * f.worth, 620);
      if (f.worth > 1) { g.burst(f.x, f.y, "#ffd23f", 14); g.float(p.x, p.y - 20, "+" + f.worth, "#ffd23f"); }
      g.food.splice(i, 1);
    }
  }
  // A head that runs into another one's body: that was it for now.
  for (const p of g.players) {
    if (p.back > 0) continue;
    for (const o of g.players) {
      if (o === p || o.back > 0) continue;
      const near = thick(o) + thick(p) * 0.6;
      const hit = o.body.some((q, i) => i > 0 && Math.abs(q[0] - p.x) < near && Math.abs(q[1] - p.y) < near && Math.hypot(q[0] - p.x, q[1] - p.y) < near);
      if (hit) { burst(g, p, o); break; }
    }
  }
  while (g.food.length < 34) g.food.push(somewhere(g));
  if ((g.gold -= dt) < 0) { g.gold = 11; g.food.push({ ...somewhere(g), worth: 5 }); }
}

/* The computer's: to what is good and near, and out of the way of what is not. */
function think(g, p, dt) {
  if (p.back > 0 || !p.body.length) return;
  p.wait -= dt;
  const ahead = [p.x + Math.cos(p.dir) * 46, p.y + Math.sin(p.dir) * 46];
  for (const o of g.players) if (o !== p && o.body) for (let i = 0; i < o.body.length; i += 2) {
    const [x, y] = o.body[i];
    if (Math.abs(x - ahead[0]) > 36 || Math.abs(y - ahead[1]) > 36) continue;
    const side = between(p.dir, Math.atan2(y - p.y, x - p.x)) > 0 ? -1.7 : 1.7;
    p.at.x = p.x + Math.cos(p.dir + side) * 90;
    p.at.y = p.y + Math.sin(p.dir + side) * 90;
    p.wait = 0.25;
    return;
  }
  if (p.wait > 0) return;
  p.wait = 0.5;
  let best = null, least = 1e9;
  for (const f of g.food) {
    const d = Math.hypot(f.x - p.x, f.y - p.y) + Math.abs(between(p.dir, Math.atan2(f.y - p.y, f.x - p.x))) * 60 - f.worth * 30;
    if (d < least) { least = d; best = f; }
  }
  if (best) { p.at.x = best.x; p.at.y = best.y; }
}

function ground(c, g) {
  const sky = c.createLinearGradient(0, 0, g.w, g.h);
  sky.addColorStop(0, "#12312f");
  sky.addColorStop(1, "#0e1f2e");
  c.fillStyle = sky;
  c.fillRect(0, 0, g.w, g.h);
  c.fillStyle = "#ffffff/5";
  for (let y = 18, odd = 0; y < g.h + 18; y += 31, odd ^= 1) for (let x = odd ? 36 : 18; x < g.w + 18; x += 36) { c.beginPath(); c.arc(x, y, 2.2, 0, 7); c.fill(); }
}

function trail(c, p) {
  c.beginPath();
  c.moveTo(p.x, p.y);
  const b = p.body, n = b.length;
  for (let i = 0; i < n - 1; i++) c.quadraticCurveTo(b[i][0], b[i][1], (b[i][0] + b[i + 1][0]) / 2, (b[i][1] + b[i + 1][1]) / 2);
  c.lineTo(b[n - 1][0], b[n - 1][1]);
}
function snake(c, g, p, first) {
  const r = thick(p);
  if (p.age < 1.2 && !p.bot) { // here you are
    c.strokeStyle = p.color + "/" + Math.round(90 - p.age * 70);
    c.lineWidth = 3;
    c.beginPath();
    c.arc(p.x, p.y, 20 + (1.2 - p.age) * 24, 0, 7);
    c.stroke();
  }
  c.lineCap = c.lineJoin = "round";
  trail(c, p);
  c.strokeStyle = p.color;
  c.lineWidth = r * 2;
  c.stroke();
  // Stripes that lie still on the ground it has come over, so that it seems to creep.
  c.lineCap = "butt";
  c.strokeStyle = "#ffffff/28";
  c.lineWidth = r * 1.1;
  c.setLineDash([11, 5]); // (from the head on, which is over the first)
  c.stroke();
  c.setLineDash([]);
  c.save();
  c.translate(p.x, p.y);
  c.rotate(p.dir);
  c.fillStyle = p.color;
  c.beginPath();
  c.ellipse(2, 0, r + 4, r + 2.5, 0, 0, 7);
  c.fill();
  const look = between(p.dir, Math.atan2(p.at.y - p.y, p.at.x - p.x)), lx = Math.cos(look) * 1.7, ly = Math.sin(look) * 1.7;
  for (const s of [-1, 1]) {
    c.fillStyle = "#ffffff";
    c.beginPath();
    c.arc(5, s * 5.6, 4.3, 0, 7);
    c.fill();
    c.fillStyle = "#10141c";
    c.beginPath();
    c.arc(5 + lx, s * 5.6 + ly, 2.2, 0, 7);
    c.fill();
  }
  if (p.near) { // (it has seen something)
    c.strokeStyle = "#ff5470";
    c.lineWidth = 1.8;
    c.beginPath();
    c.moveTo(12, 0);
    c.lineTo(19, 0);
    c.moveTo(19, 0);
    c.lineTo(22.5, -2.6);
    c.moveTo(19, 0);
    c.lineTo(22.5, 2.6);
    c.stroke();
  }
  c.restore();
  if (first) g.icon(c, "crown", p.x, p.y - 20, 17, "#ffd23f", true);
  g.name(c, p, p.x, p.y < 48 ? p.y + 26 : p.y - (first ? 38 : 24)); // (under it where there is no room above)
}

function draw(c, g) {
  for (const f of g.food) {
    c.fillStyle = f.worth > 1 ? "#ffd23f/28" : f.color + "/22";
    c.beginPath();
    c.arc(f.x, f.y, f.worth > 1 ? 13 : 7.5, 0, 7);
    c.fill();
    if (f.worth > 1) { g.icon(c, "star", f.x, f.y, 15, "#ffd23f", true); continue; }
    c.fillStyle = f.color;
    c.beginPath();
    c.arc(f.x, f.y, 4, 0, 7);
    c.fill();
  }
  const most = Math.max(...g.players.map((p) => p.points), 1);
  for (const p of g.players) if (p.back <= 0 && p.body.length) snake(c, g, p, p.points === most);
}

export default function Snakes({ settings }) {
  const game = useGame({
    players: [1, 8],
    bots: Math.max(1, Math.min(8, Number(settings.others) || 1)),
    time: Math.max(0.5, Number(settings.minutes) || 2) * 60,
    field: 660,
    fps: 60,
    start(g) { g.food = Array.from({ length: 34 }, () => somewhere(g)); g.gold = 6; },
    join: hatch,
    leave: (g, p) => { if (p.body?.length) burst(g, p); },
    step,
    bot: think,
  });
  return <Game of={game} how="Your snake follows your pointer. Eat to grow, and let the others run into you." back={ground} draw={draw} />;
}
