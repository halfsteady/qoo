export const widget = {
  name: "Pairs",
  about: "Turn two cards over. Do they match, they are yours and you go on. For one to six.",
  icon: "copy",
  kind: "Games",
  size: [480, 560],
  accent: "#ff9db0",
  settings: {
    cards: { label: "Cards", type: "choice", options: ["As many play", "20", "30", "42"], value: "As many play" },
    computer: { label: "Alone: play against the computer", value: true },
  },
  sample: { players: [{ name: "Ana", color: "#ff9429" }, { name: "Kim", color: "#4299ff" }, { name: "Robin", color: "#4dd173" }], run: 39 },
};

// No two of them in one colour that look alike.
const PICTURES = [["cat", "#e8622c"], ["fish", "#1f84d6"], ["bird", "#d8405f"], ["flower-2", "#cf4aa0"], ["tree-pine", "#27924c"], ["sun", "#eb9c0c"], ["moon", "#5a58c9"], ["heart", "#e2354b"], ["umbrella", "#8b46c7"], ["anchor", "#26599f"],
  ["rocket", "#dd4f6e"], ["car", "#c93434"], ["sailboat", "#14929f"], ["key", "#a87c08"], ["gift", "#b53aa0"], ["bell", "#dd9207"], ["cherry", "#cc2440"], ["apple", "#559f28"], ["carrot", "#ee7414"], ["ice-cream-cone", "#d45f97"],
  ["snowflake", "#2f9fd8"], ["crown", "#cf9200"], ["guitar", "#a3532a"], ["house", "#3c74c4"], ["tent", "#35855a"], ["clover", "#2f9a40"], ["turtle", "#158a68"], ["snail", "#946330"], ["ghost", "#7476cf"], ["tree-palm", "#1f9673"]];
const TURN = 280, LOOK = 1350;   // ms: to turn one over, and to look at two that do not match
const SIZES = { 20: [4, 5], 30: [5, 6], 42: [6, 7] };

const shuffled = (list) => { const all = [...list]; for (let i = all.length - 1; i > 0; i--) { const k = Math.floor(Math.random() * (i + 1)); [all[i], all[k]] = [all[k], all[i]]; } return all; };
const mix = (a, b, k) => "#" + [1, 3, 5].map((i) => { const x = parseInt(a.slice(i, i + 2), 16), y = parseInt(b.slice(i, i + 2), 16); return Math.round(x + (y - x) * k).toString(16).padStart(2, "0"); }).join("");

/* ---- the rules ---- */

function start(g, wanted) {
  const n = g.players.length, many = SIZES[wanted] ? Number(wanted) : n < 3 ? 20 : n < 5 ? 30 : 42, [a, b] = SIZES[many];
  // (More of them beside or under each other, as it fits better.)
  const side = (cols, rows) => Math.min((g.w - 16) / cols, (g.h - 16) / rows / 1.06), turned = side(b, a) > side(a, b);
  g.cols = turned ? b : a;
  g.rows = turned ? a : b;
  const some = shuffled(PICTURES.map((_, i) => i)).slice(0, many / 2);
  g.cards = shuffled([...some, ...some]).map((what) => ({ what, by: -1 }));
  g.open = []; // what is turned over: { i, at, back (when it was turned back) }
  g.seen = {}; // which have been looked at, so that the computer knows no more than others do
}
function flip(g, p, i) {
  const card = g.cards[i];
  if (!card || card.by >= 0 || g.open.length > 1 || g.open.some((o) => o.i === i)) return;
  g.open.push({ i, at: g.now });
  for (const o of g.players) { o.knows ??= {}; if (Math.random() < 0.66) o.knows[i] = true; }
  g.animate(TURN + 60);
  g.repaint();
  if (g.open.length < 2) return;
  const [first, second] = g.open.map((o) => g.cards[o.i]);
  if (first.what === second.what) g.later(TURN + 260, () => found(g, p));
  else g.later(LOOK, () => {
    for (const o of g.open) o.back = g.now;
    g.animate(TURN + 60);
    g.later(TURN, () => { g.open = []; g.repaint(); g.next(); });
  });
}
function found(g, p) {
  for (const { i } of g.open) {
    const [x, y] = place(g, i);
    g.cards[i].by = p.seat;
    g.burst(x, y, p.color, 16);
    g.burst(x, y, PICTURES[g.cards[i].what][1], 8);
  }
  p.points++;
  const [x, y] = place(g, g.open[1].i);
  g.float(x, y - 20, "A pair", "#ffffff");
  g.won = { at: g.now, all: g.open.map((o) => o.i) };
  g.animate(420);
  g.open = [];
  g.repaint();
  if (g.cards.some((c) => c.by < 0)) return;
  const most = Math.max(...g.players.map((o) => o.points));
  g.later(900, () => (g.players.length > 1 ? g.end(g.players.filter((o) => o.points === most)) : g.end("All found")));
}

/* The computer's: it has seen what the others have, but does not remember all of it. */
function think(g, p) {
  const left = g.cards.map((c, i) => i).filter((i) => g.cards[i].by < 0 && !g.open.some((o) => o.i === i)), knows = (p.knows ??= {});
  const pick = (list) => list[Math.floor(Math.random() * list.length)], what = (i) => g.cards[i].what;
  if (g.open.length) {
    const same = left.find((i) => knows[i] && what(i) === what(g.open[0].i));
    return flip(g, p, same ?? pick(left.filter((i) => !knows[i])) ?? pick(left));
  }
  for (const i of Object.keys(knows)) if (Math.random() < 0.07) delete knows[i];
  const pair = left.find((i) => knows[i] && left.some((k) => k !== i && knows[k] && what(k) === what(i)));
  flip(g, p, pair ?? pick(left.filter((i) => !knows[i])) ?? pick(left));
}

/* ---- where they lie ---- */

function card(g) { // how big one is
  const w = Math.min((g.w - 16) / g.cols, (g.h - 16) / g.rows / 1.06), h = w * 1.06;
  return { w, h, x: (g.w - w * g.cols) / 2, y: (g.h - h * g.rows) / 2 };
}
function place(g, i) {
  const { w, h, x, y } = card(g);
  return [x + ((i % g.cols) + 0.5) * w, y + (Math.floor(i / g.cols) + 0.5) * h];
}
function under(g, x, y) {
  const k = card(g), col = Math.floor((x - k.x) / k.w), row = Math.floor((y - k.y) / k.h);
  return col < 0 || col >= g.cols || row < 0 || row >= g.rows ? -1 : row * g.cols + col;
}

/* ---- how it looks ---- */

function back(c, w, h, light) {
  const r = w * 0.16, sky = c.createLinearGradient(0, -h / 2, 0, h / 2);
  sky.addColorStop(0, light ? "#8f9ee6" : "#6c7cc4");
  sky.addColorStop(1, light ? "#6474bd" : "#45528f");
  c.fillStyle = sky;
  c.beginPath(); c.roundRect(-w / 2, -h / 2, w, h, r); c.fill();
  c.strokeStyle = "#ffffff/26"; c.lineWidth = 1.6;
  c.beginPath(); c.roundRect(-w / 2 + w * 0.08, -h / 2 + w * 0.08, w * 0.84, h - w * 0.16, r * 0.7); c.stroke();
  c.fillStyle = "#ffdcae/42"; // two, one over the other
  const s = w * 0.15;
  c.beginPath(); c.moveTo(-s * 0.6, -s * 1.5); c.lineTo(s * 0.9, 0); c.lineTo(-s * 0.6, s * 1.5); c.lineTo(-s * 2.1, 0); c.fill();
  c.beginPath(); c.moveTo(s * 0.6, -s * 1.5); c.lineTo(s * 2.1, 0); c.lineTo(s * 0.6, s * 1.5); c.lineTo(-s * 0.9, 0); c.fill();
}
function face(c, g, what, w, h) {
  const [icon, color] = PICTURES[what], size = w * 0.64;
  c.fillStyle = "#fbf7ee";
  c.beginPath(); c.roundRect(-w / 2, -h / 2, w, h, w * 0.16); c.fill();
  c.fillStyle = mix(color, "#fbf7ee", 0.82);
  c.beginPath(); c.arc(0, 0, w * 0.42, 0, 7); c.fill();
  g.icon(c, icon, 0, 0, size, mix(color, "#fbf7ee", 0.5), true);
  g.icon(c, icon, 0, 0, size, color);
}

function table(c, g) { // what lies still
  const cloth = c.createLinearGradient(0, 0, g.w, g.h);
  cloth.addColorStop(0, "#2c2140");
  cloth.addColorStop(1, "#1a1a33");
  c.fillStyle = cloth;
  c.fillRect(0, 0, g.w, g.h);
  const { w, h } = card(g), fw = w - Math.max(5, w * 0.09), fh = h - Math.max(5, w * 0.09);
  g.cards.forEach(({ what, by }, i) => {
    const [x, y] = place(g, i), p = g.players.find((o) => o.seat === by);
    c.save();
    c.translate(x, y);
    if (by >= 0) { // found: it is in the colour of whoever has it
      const color = p?.color ?? "#8b92a3";
      c.fillStyle = color + "/26"; c.strokeStyle = color + "/80"; c.lineWidth = 2;
      c.beginPath(); c.roundRect(-fw / 2 + 2, -fh / 2 + 2, fw - 4, fh - 4, fw * 0.16); c.fill(); c.stroke();
      g.icon(c, PICTURES[what][0], 0, -fh * 0.05, fw * 0.5, color);
      c.fillStyle = color; c.font = `700 ${Math.round(fw * 0.17)}px sans`; c.textAlign = "right"; c.textBaseline = "middle"; // (and whose it is, for who cannot tell the colours)
      c.fillText((p?.name ?? "").slice(0, 1).toUpperCase(), fw / 2 - fw * 0.1, fh / 2 - fw * 0.16);
    } else if (g.open.some((o) => o.i === i)) {
      c.fillStyle = "#000000/22";
      c.beginPath(); c.roundRect(-fw / 2, -fh / 2, fw, fh, fw * 0.16); c.fill();
    } else {
      c.fillStyle = "#000000/26";
      c.beginPath(); c.roundRect(-fw / 2, -fh / 2 + 3, fw, fh, fw * 0.16); c.fill();
      back(c, fw, fh, false);
    }
    c.restore();
  });
}

function draw(c, g) {
  const { w, h } = card(g), fw = w - Math.max(5, w * 0.09), fh = h - Math.max(5, w * 0.09), p = g.turn;
  const at = (since) => { const ms = g.now - since; return ms < 0 || ms > TURN ? 1 : ms / TURN; }; // (also when qoo has started anew meanwhile)
  // The one it is the turn of sees which one would be turned over.
  if (g.phase === "play" && p && !p.bot && !p.away && g.open.length < 2) {
    const i = under(g, p.at.x, p.at.y), card = g.cards[i];
    if (card && card.by < 0 && !g.open.some((o) => o.i === i)) {
      const [x, y] = place(g, i);
      c.save();
      c.translate(x, y - 2);
      c.scale(1.03, 1.03);
      back(c, fw, fh, true);
      c.strokeStyle = p.color; c.lineWidth = 3.5;
      c.beginPath(); c.roundRect(-fw / 2, -fh / 2, fw, fh, fw * 0.16); c.stroke();
      c.restore();
    }
  }
  for (const o of g.open) {
    const [x, y] = place(g, o.i), k = o.back !== undefined ? 1 - at(o.back) : at(o.at), turn = Math.cos(k * Math.PI), up = Math.sin(k * Math.PI);
    c.save();
    c.translate(x, y - up * 7 - 2 * k);
    c.fillStyle = "#000000/30";
    c.beginPath(); c.roundRect((-fw / 2) * Math.abs(turn), -fh / 2 + 5 + up * 8, fw * Math.abs(turn), fh, fw * 0.14); c.fill();
    c.scale(Math.max(Math.abs(turn), 0.02) * (1 + 0.06 * k), 1 + 0.06 * k);
    if (turn > 0) back(c, fw, fh, true); else face(c, g, g.cards[o.i].what, fw, fh);
    if (p) { c.strokeStyle = p.color; c.lineWidth = 3.5; c.beginPath(); c.roundRect(-fw / 2, -fh / 2, fw, fh, fw * 0.16); c.stroke(); }
    c.restore();
  }
  if (g.won && g.now - g.won.at >= 0 && g.now - g.won.at < 400) { // both of a pair, once more
    const k = (g.now - g.won.at) / 400;
    for (const i of g.won.all) {
      const [x, y] = place(g, i), q = g.players.find((o) => o.seat === g.cards[i].by);
      c.strokeStyle = `${q?.color ?? "#ffffff"}/${Math.round(90 * (1 - k))}`; c.lineWidth = 5 * (1 - k) + 1;
      c.beginPath(); c.roundRect(x - (fw / 2) * (1 + k * 0.5), y - (fh / 2) * (1 + k * 0.5), fw * (1 + k * 0.5), fh * (1 + k * 0.5), fw * 0.2); c.stroke();
    }
  }
}

export default function Pairs({ settings }) {
  const game = useGame({
    players: [1, 6],
    bots: settings.computer ? 2 : 0,
    turns: true,
    start: (g) => start(g, settings.cards),
    release: (g, p, x, y, e) => { if (!e.cancelled) flip(g, p, under(g, x, y)); }, // (a finger can slide to the right one first)
    way(g, p, x, y) { const k = card(g), i = under(g, p.at.x, p.at.y); [p.at.x, p.at.y] = i < 0 ? place(g, 0) : [Math.min(k.x + k.w * (g.cols - 0.5), Math.max(k.x + k.w / 2, p.at.x + x * k.w)), Math.min(k.y + k.h * (g.rows - 0.5), Math.max(k.y + k.h / 2, p.at.y + y * k.h))]; },
    bot: think,
  });
  return <Game of={game} how="Find the two that are the same. Whoever finds a pair goes on." back={table} draw={draw} />;
}
