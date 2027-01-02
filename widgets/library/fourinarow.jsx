export const widget = {
  name: "Four in a row",
  about: "Drop your pieces, four next to each other win. For two, or one against the computer.",
  icon: "grip",
  kind: "Games",
  size: [460, 530],
  accent: "#ffd05c",
  sample: { players: [{ name: "Ana", color: "#ff9429" }, { name: "Kim", color: "#4299ff" }], run: 13 },
};

const COLS = 7, ROWS = 6, CELL = 62, TOP = 62, SIDE = 13;
const WIDE = COLS * CELL + SIDE * 2, TALL = TOP + ROWS * CELL + SIDE * 2;
const FREE = -1;

/* All the places where four can lie, once and for all. */
const LINES = [];
for (let r = 0; r < ROWS; r++) for (let c = 0; c < COLS; c++) for (const [dr, dc] of [[0, 1], [1, 0], [1, 1], [1, -1]]) {
  const er = r + dr * 3, ec = c + dc * 3;
  if (er < ROWS && ec >= 0 && ec < COLS) LINES.push([0, 1, 2, 3].map((i) => (r + dr * i) * COLS + c + dc * i));
}
const THROUGH = Array.from({ length: COLS * ROWS }, (_, i) => LINES.filter((l) => l.includes(i)));
const ORDER = [3, 2, 4, 1, 5, 0, 6]; // the middle is worth most

const lowest = (b, col) => { for (let r = ROWS - 1; r >= 0; r--) if (b[r * COLS + col] === FREE) return r; return -1; };
const wins = (b, at) => THROUGH[at].find((l) => l.every((i) => b[i] === b[at]));

/* ---- the computer ---- */

function worth(b, me) { // how it stands, for the one whose turn it is
  let sum = 0;
  for (const [i, j, k, l] of LINES) {
    let mine = 0, other = 0;
    for (const v of [b[i], b[j], b[k], b[l]]) if (v === me) mine++; else if (v !== FREE) other++;
    if (mine && !other) sum += mine === 3 ? 12 : mine === 2 ? 3 : 1;
    else if (other && !mine) sum -= other === 3 ? 12 : other === 2 ? 3 : 1;
  }
  return sum;
}
function search(b, me, deep, low, high) {
  let any = false;
  for (const col of ORDER) {
    const r = lowest(b, col), at = r * COLS + col;
    if (r < 0) continue;
    any = true;
    b[at] = me;
    const v = wins(b, at) ? 1000 + deep : deep ? -search(b, 1 - me, deep - 1, -high, -low) : -worth(b, 1 - me);
    b[at] = FREE;
    if (v > low) low = v;
    if (low >= high) break;
  }
  return any ? low : 0;
}
function choose(board, me) {
  const b = [...board], all = [];
  for (const col of ORDER) {
    const r = lowest(b, col), at = r * COLS + col;
    if (r < 0) continue;
    b[at] = me;
    all.push({ col, v: wins(b, at) ? 9999 : -search(b, 1 - me, 3, -1e6, 1e6) });
    b[at] = FREE;
  }
  // (Not always the very best: of what is nearly as good it takes one or the other.)
  const best = Math.max(...all.map((a) => a.v)), good = all.filter((a) => a.v >= best - (Math.abs(best) > 500 ? 0 : 2));
  return good[Math.floor(Math.random() * good.length)]?.col;
}

/* ---- the rules ---- */

const column = (x) => Math.max(0, Math.min(COLS - 1, Math.floor((x - SIDE) / CELL)));
const middle = (col) => SIDE + (col + 0.5) * CELL;
const height = (r) => TOP + SIDE + (r + 0.5) * CELL;

function drop(g, p, col) {
  const r = lowest(g.board, col), at = r * COLS + col;
  if (r < 0) return;
  g.board[at] = p.seat;
  g.last = { at, since: g.now };
  const ms = fall(r).all;
  g.animate(ms + 60);
  const four = wins(g.board, at), full = g.board.every((v) => v !== FREE);
  if (!four && !full) return g.next();
  g.later(ms, () => {
    if (four) { g.four = four; for (const i of four) g.burst(middle(i % COLS), height(Math.floor(i / COLS)), p.color, 7); }
    g.end(four ? p : null);
  });
}
/* It falls, and springs up a little twice. */
function fall(r) {
  const far = height(r) - 30, t = Math.sqrt(far / 1900) * 1000;
  return { far, t, all: t * 1.75 };
}
function above(r, ms) { // how high over its place it is by then
  const { far, t, all } = fall(r);
  if (ms < 0 || ms >= all) return 0;
  if (ms < t) return far * (1 - (ms / t) ** 2);
  const [from, long, high] = ms < t * 1.5 ? [t, t * 0.5, 0.07] : [t * 1.5, t * 0.25, 0.018], k = (ms - from) / long;
  return far * high * 4 * k * (1 - k);
}

/* ---- how it looks ---- */

function piece(c, p, x, y, alpha = 1) {
  const r = CELL / 2 - 6;
  c.globalAlpha = alpha;
  c.fillStyle = p.color;
  c.beginPath(); c.arc(x, y, r, 0, 7); c.fill();
  c.strokeStyle = "#ffffff/34"; c.lineWidth = 2.5;
  c.beginPath(); c.arc(x, y, r - 5, 0, 7); c.stroke();
  c.fillStyle = p.ink + "/70"; c.font = "700 17px sans"; c.textAlign = "center"; c.textBaseline = "middle";
  c.fillText(p.name.slice(0, 1).toUpperCase(), x, y + 0.5);
  c.globalAlpha = 1;
}

function draw(c, g) {
  const ms = g.last ? g.now - g.last.since : -1;
  const turn = g.phase === "play" && !g.players.some((p) => p.seat === g.turn?.seat && p.away) ? g.turn : null, col = turn ? column(turn.at.x) : -1;
  if (turn && !turn.bot) {
    const r = lowest(g.board, col);
    c.fillStyle = turn.color + "/16";
    c.beginPath(); c.roundRect(middle(col) - CELL / 2 + 2, 2, CELL - 4, TALL - 4, 14); c.fill();
    piece(c, turn, middle(col), 30, r < 0 ? 0.3 : 1);
  }
  c.fillStyle = "#12151f";
  c.beginPath(); c.roundRect(4, TOP + 4, WIDE - 8, TALL - TOP - 8, 16); c.fill();
  g.board.forEach((v, i) => {
    const p = g.players.find((o) => o.seat === v), r = Math.floor(i / COLS);
    if (p) piece(c, p, middle(i % COLS), height(r) - (g.last?.at === i ? above(r, ms) : 0), g.four && !g.four.includes(i) ? 0.3 : 1);
  });
  // The board stands before them, with its holes.
  const wood = c.createLinearGradient(0, TOP, 0, TALL);
  wood.addColorStop(0, "#4a5370");
  wood.addColorStop(1, "#333a52");
  c.fillStyle = wood;
  c.beginPath(); c.roundRect(0, TOP, WIDE, TALL - TOP, 18);
  for (let i = 0; i < COLS * ROWS; i++) { const x = middle(i % COLS), y = height(Math.floor(i / COLS)); c.moveTo(x + CELL / 2 - 7, y); c.arc(x, y, CELL / 2 - 7, 0, 6.2832); c.closePath(); }
  c.fill("evenodd");
  if (turn && !turn.bot) { // where it would come to lie
    const r = lowest(g.board, col);
    if (r >= 0) { c.strokeStyle = turn.color; c.lineWidth = 3; c.setLineDash([6, 5]); c.beginPath(); c.arc(middle(col), height(r), CELL / 2 - 10, 0, 7); c.stroke(); c.setLineDash([]); }
  }
  if (g.four) {
    const [a, , , b] = g.four, at = (i) => [middle(i % COLS), height(Math.floor(i / COLS))];
    c.strokeStyle = "#ffffff"; c.lineWidth = 6; c.lineCap = "round";
    c.beginPath(); c.moveTo(...at(a)); c.lineTo(...at(b)); c.stroke();
  }
}

export default function FourInARow() {
  const game = useGame({
    players: [2, 2],
    bots: true,
    turns: true,
    field: [WIDE, TALL],
    start(g) { g.board = Array(COLS * ROWS).fill(FREE); },
    release: (g, p, x, y, e) => { if (!e.cancelled) drop(g, p, column(x)); }, // (a finger can slide to the right one first)
    way(g, p, x, y) { if (y > 0) drop(g, p, column(p.at.x)); else if (x) p.at.x = middle(Math.max(0, Math.min(COLS - 1, column(p.at.x) + x))); },
    bot: (g, p) => drop(g, p, choose(g.board, p.seat)),
  });
  return <Game of={game} how="Four of yours next to each other, in any direction, and you have won." draw={draw} />;
}
