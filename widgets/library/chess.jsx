export const widget = {
  name: "Chess",
  about: "For two, at one screen or at two, or against the computer. A game goes on tomorrow where you left it.",
  icon: "chess-knight",
  kind: "Games",
  size: [470, 590],
  accent: "#e9c98f",
  settings: { level: { label: "The computer plays", type: "choice", options: ["Gently", "Well"], value: "Gently" } },
  sample: { players: [{ name: "Ana", color: "#ff9429" }, { name: "Kim", color: "#4299ff" }], run: 1 },
};

/* ---- the rules ----
   The board is 16 wide, of which 8 are used: what is off it can be told by one bit. a1 is 0, h8 is 119. */

const P = 1, N = 2, B = 3, R = 4, Q = 5, K = 6, BLACK = 8;
const LEAPS = [-33, -31, -18, -14, 14, 18, 31, 33], LINES = [-16, 16, -1, 1, -17, 17, -15, 15]; // (straight ones first)
const LETTERS = " PNBRQK", START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const KEEPS = Array(128).fill(15); // what is left of the rights to castle when something leaves or comes to a square
KEEPS[0] = 13; KEEPS[4] = 12; KEEPS[7] = 14; KEEPS[112] = 7; KEEPS[116] = 3; KEEPS[119] = 11;
const SQUARES = Array.from({ length: 64 }, (_, i) => (i >> 3) * 16 + (i & 7));
const square = (s) => "abcdefgh"[s & 7] + ((s >> 4) + 1);
const FROM = (m) => m & 127, TO = (m) => (m >> 7) & 127, INTO = (m) => (m >> 14) & 7, PASSING = 1 << 17, CASTLING = 1 << 18, TWO = 1 << 19;

/* A position, from the usual way to write one down. */
function read(text) {
  const [rows, side, castle, ep, half, full] = text.split(" "), b = Array(128).fill(0), kings = [0, 0];
  rows.split("/").forEach((row, i) => {
    let s = (7 - i) * 16;
    for (const c of row) {
      if (c > "0" && c < "9") { s += Number(c); continue; }
      const kind = LETTERS.indexOf(c.toUpperCase()), black = c === c.toLowerCase() ? BLACK : 0;
      if (kind === K) kings[black >> 3] = s;
      b[s++] = kind | black;
    }
  });
  const pos = { b, side: side === "b" ? BLACK : 0, castle: [..."KQkq"].reduce((a, c, i) => a | (castle.includes(c) ? 1 << i : 0), 0), ep: ep === "-" ? -1 : (Number(ep[1]) - 1) * 16 + "abcdefgh".indexOf(ep[0]), half: Number(half), full: Number(full), kings, sum: 0, heavy: 0, was: [] };
  for (const s of SQUARES) if (b[s]) { pos.sum += VALUE[b[s]][s]; pos.heavy += HEAVY[b[s] & 7]; }
  return pos;
}
function write(pos) {
  const rows = [];
  for (let r = 7; r >= 0; r--) {
    let row = "", gap = 0;
    for (let f = 0; f < 8; f++) {
      const v = pos.b[r * 16 + f], c = LETTERS[v & 7];
      if (!v) { gap++; continue; }
      row += (gap || "") + (v & BLACK ? c.toLowerCase() : c);
      gap = 0;
    }
    rows.push(row + (gap || ""));
  }
  // (Taking in passing is only written down if it can be done: two positions are the same if the same can be done in them.)
  const ep = pos.ep >= 0 && legal(pos).some((m) => m & PASSING) ? square(pos.ep) : "-";
  return `${rows.join("/")} ${pos.side ? "b" : "w"} ${[..."KQkq"].filter((_, i) => pos.castle & (1 << i)).join("") || "-"} ${ep} ${pos.half} ${pos.full}`;
}

function attacked(b, s, by) {
  const back = by ? 16 : -16;
  for (const d of [back - 1, back + 1]) if (!((s + d) & 136) && b[s + d] === (P | by)) return true;
  for (const d of LEAPS) if (!((s + d) & 136) && b[s + d] === (N | by)) return true;
  for (let i = 0; i < 8; i++) {
    const d = LINES[i];
    for (let t = s + d, far = 0; !(t & 136); t += d, far++) {
      const v = b[t];
      if (!v) continue;
      if ((v & BLACK) === by) { const kind = v & 7; if (kind === Q || kind === (i < 4 ? R : B) || (kind === K && !far)) return true; }
      break;
    }
  }
  return false;
}
const inCheck = (pos) => attacked(pos.b, pos.kings[pos.side >> 3], pos.side ^ BLACK);

/* All moves, also those that would leave the king to be taken. (`takes`: only those that take something, or make a queen.) */
function moves(pos, takes) {
  const all = [], { b, side } = pos, ahead = side ? -16 : 16, first = side ? 6 : 1, last = side ? 0 : 7;
  for (let s = 0; s < 120; s++) {
    if (s & 8) { s += 7; continue; }
    const v = b[s], kind = v & 7;
    if (!v || (v & BLACK) !== side) continue;
    if (kind === P) {
      const pawn = (t, more) => { const m = s | (t << 7) | more; if (t >> 4 !== last) all.push(m); else { all.push(m | (Q << 14)); if (!takes) all.push(m | (N << 14), m | (R << 14), m | (B << 14)); } };
      if (!b[s + ahead]) {
        if (!takes || (s + ahead) >> 4 === last) pawn(s + ahead, 0);
        if (!takes && s >> 4 === first && !b[s + 2 * ahead]) pawn(s + 2 * ahead, TWO);
      }
      for (const t of [s + ahead - 1, s + ahead + 1]) if (!(t & 136)) { if (b[t] ? (b[t] & BLACK) !== side : t === pos.ep) pawn(t, b[t] ? 0 : PASSING); }
      continue;
    }
    if (kind === N) {
      for (const d of LEAPS) { const t = s + d; if (!(t & 136) && (b[t] ? (b[t] & BLACK) !== side : !takes)) all.push(s | (t << 7)); }
      continue;
    }
    for (let i = kind === B ? 4 : 0, to = kind === R ? 4 : 8; i < to; i++) {
      for (let d = LINES[i], t = s + d; !(t & 136); t += d) {
        if (b[t] ? (b[t] & BLACK) !== side : !takes) all.push(s | (t << 7));
        if (b[t] || kind === K) break;
      }
    }
    if (kind === K && !takes) {
      const may = pos.castle >> (side ? 2 : 0), them = side ^ BLACK;
      if ((may & 1) && !b[s + 1] && !b[s + 2] && !attacked(b, s, them) && !attacked(b, s + 1, them)) all.push(s | ((s + 2) << 7) | CASTLING);
      if ((may & 2) && !b[s - 1] && !b[s - 2] && !b[s - 3] && !attacked(b, s, them) && !attacked(b, s - 1, them)) all.push(s | ((s - 2) << 7) | CASTLING);
    }
  }
  return all;
}

/* Makes a move (→ false: that leaves the king to be taken). `undo` takes it back in any case. */
function make(pos, m) {
  const { b, side } = pos, from = FROM(m), to = TO(m), into = INTO(m), v = b[from], taken = b[to];
  pos.was.push(m, taken, pos.castle, pos.ep, pos.half, pos.sum, pos.heavy);
  b[from] = 0;
  pos.sum -= VALUE[v][from];
  if (taken) { pos.sum -= VALUE[taken][to]; pos.heavy -= HEAVY[taken & 7]; }
  const now = into ? into | side : v;
  b[to] = now;
  pos.sum += VALUE[now][to];
  if (into) pos.heavy += HEAVY[into];
  if (m & PASSING) { const s = to + (side ? 16 : -16); pos.sum -= VALUE[b[s]][s]; b[s] = 0; }
  if (m & CASTLING) {
    const [a, z] = to > from ? [to + 1, to - 1] : [to - 2, to + 1];
    b[z] = b[a];
    b[a] = 0;
    pos.sum += VALUE[b[z]][z] - VALUE[b[z]][a];
  }
  if ((v & 7) === K) pos.kings[side >> 3] = to;
  pos.castle &= KEEPS[from] & KEEPS[to];
  pos.ep = m & TWO ? (from + to) >> 1 : -1;
  pos.half = taken || (v & 7) === P ? 0 : pos.half + 1;
  if (side) pos.full++;
  pos.side = side ^ BLACK;
  return !attacked(b, pos.kings[side >> 3], pos.side);
}
function undo(pos) {
  const { b, was } = pos, side = pos.side ^ BLACK;
  pos.heavy = was.pop(); pos.sum = was.pop(); pos.half = was.pop(); pos.ep = was.pop(); pos.castle = was.pop();
  const taken = was.pop(), m = was.pop(), from = FROM(m), to = TO(m);
  b[from] = INTO(m) ? P | side : b[to];
  b[to] = taken;
  if (m & PASSING) b[to + (side ? 16 : -16)] = P | pos.side;
  if (m & CASTLING) { const [a, z] = to > from ? [to + 1, to - 1] : [to - 2, to + 1]; b[a] = b[z]; b[z] = 0; }
  if ((b[from] & 7) === K) pos.kings[side >> 3] = from;
  if (side) pos.full--;
  pos.side = side;
}
const can = (pos, m) => { const ok = make(pos, m); undo(pos); return ok; };
const legal = (pos) => moves(pos).filter((m) => can(pos, m));

/* The usual short way to write a move. */
function called(pos, m) {
  const from = FROM(m), to = TO(m), kind = pos.b[from] & 7, all = legal(pos);
  let text = "";
  if (m & CASTLING) text = to > from ? "O-O" : "O-O-O";
  else {
    const takes = pos.b[to] || m & PASSING, others = all.filter((o) => TO(o) === to && FROM(o) !== from && (pos.b[FROM(o)] & 7) === kind);
    if (kind === P) text = takes ? square(from)[0] : "";
    else text = LETTERS[kind] + (!others.length ? "" : others.every((o) => (FROM(o) & 7) !== (from & 7)) ? square(from)[0] : others.every((o) => FROM(o) >> 4 !== from >> 4) ? square(from)[1] : square(from));
    text += (takes ? "x" : "") + square(to) + (INTO(m) ? "=" + LETTERS[INTO(m)] : "");
  }
  make(pos, m);
  if (inCheck(pos)) text += legal(pos).length ? "+" : "#";
  undo(pos);
  return text;
}

/* Is it over? `past` is every position so far, this one last. → null, "mate", or why nobody has won. */
function over(pos, past) {
  if (!legal(pos).length) return inCheck(pos) ? "mate" : "A draw: no move is left";
  const left = SQUARES.filter((s) => pos.b[s] && (pos.b[s] & 7) !== K), small = left.every((s) => (pos.b[s] & 7) === B || (pos.b[s] & 7) === N);
  const shade = (s) => ((s >> 4) + s) & 1, bishops = left.every((s) => (pos.b[s] & 7) === B && shade(s) === shade(left[0]));
  if (small && (left.length < 2 || bishops)) return "A draw: too little is left to win";
  const same = (text) => text.split(" ").slice(0, 4).join(" "), now = same(past[past.length - 1]);
  if (past.filter((text) => same(text) === now).length > 2) return "A draw: the same position three times";
  return pos.half >= 100 ? "A draw: fifty moves with nothing taken" : null;
}

/* ---- the computer ---- */

const WORTH = [0, 100, 320, 330, 500, 950, 0], HEAVY = [0, 0, 3, 3, 5, 9, 0];
/* What each piece is worth on each square, for white; the other way round for black. */
const VALUE = Array.from({ length: 16 }, (_, v) => Array.from({ length: 128 }, (_, s) => {
  const kind = v & 7, f = s & 7, r = v & BLACK ? 7 - (s >> 4) : s >> 4, out = Math.abs(f - 3.5) + Math.abs(r - 3.5); // (1 in the middle, 7 in a corner)
  if (!kind || kind > K || s & 8) return 0;
  const good = kind === P ? [0, 0, 4, 10, 20, 38, 70, 0][r] + (f > 2 && f < 5 ? [0, -14, 6, 18, 12, 0, 0, 0][r] : f < 2 || f > 5 ? -4 * Math.min(r - 1, 2) : 0)
    : kind === N ? 26 - 9 * out : kind === B ? 14 - 4 * out + (r ? 6 : -8) : kind === R ? (r === 6 ? 18 : 0) + (f > 2 && f < 5 ? 5 : 0)
    : kind === Q ? 4 - 2 * out - (r > 1 && r < 4 ? 4 : 0) : (r ? -14 * r : [22, 30, 10, -4, 0, -2, 32, 20][f]);
  return (v & BLACK ? -1 : 1) * (WORTH[kind] + good);
}));
const MATE = 20000;

function worth(pos) { // for the one whose move it is
  let sum = pos.sum;
  if (pos.heavy < 26) { // towards the end the kings come out; and who is far ahead drives the other one to the edge
    const [w, k] = pos.kings, out = (s) => Math.abs((s & 7) - 3.5) + Math.abs((s >> 4) - 3.5), part = (26 - pos.heavy) / 26;
    sum += part * (VALUE[K | BLACK][k] * -1 - VALUE[K][w] + 11 * (out(k) - out(w)));
    if (Math.abs(sum) > 250) { const near = Math.max(Math.abs((w & 7) - (k & 7)), Math.abs((w >> 4) - (k >> 4))); sum += Math.sign(sum) * part * (9 * out(sum > 0 ? k : w) - 7 * near); }
    for (const s of SQUARES) { const v = pos.b[s]; if ((v & 7) === P) sum += v & BLACK ? -part * (7 - (s >> 4)) * 7 : part * (s >> 4) * 7; }
  }
  return pos.side ? -sum : sum;
}

let looked = 0, enough = Infinity; // how many positions it has looked at, and when it has to come up for air
/* What looks best first: to take much with little. */
function sorted(pos, list, first) {
  const { b } = pos, key = list.map((m) => (m === first ? 1e6 : (b[TO(m)] ? 1000 + WORTH[b[TO(m)] & 7] - WORTH[b[FROM(m)] & 7] / 20 : 0) + (INTO(m) === Q ? 900 : 0)));
  for (let i = 1; i < list.length; i++) {
    const m = list[i], k = key[i];
    let j = i - 1;
    for (; j >= 0 && key[j] < k; j--) { list[j + 1] = list[j]; key[j + 1] = key[j]; }
    list[j + 1] = m;
    key[j + 1] = k;
  }
  return list;
}
function quiet(pos, low, high) { // on until nothing more is taken
  if (looked++ > enough) return low;
  const now = worth(pos);
  if (now >= high) return now;
  if (now > low) low = now;
  for (const m of sorted(pos, moves(pos, true))) {
    if (now + WORTH[pos.b[TO(m)] & 7] + 150 < low && !INTO(m)) continue;
    const v = make(pos, m) ? -quiet(pos, -high, -low) : -Infinity;
    undo(pos);
    if (v > low) { low = v; if (low >= high) break; }
  }
  return low;
}
const killers = [];
function search(pos, deep, low, high, ply) {
  const check = inCheck(pos);
  if (check && ply < 9) deep++;
  if (deep <= 0) return quiet(pos, low, high);
  if (looked++ > enough) return low;
  let best = -MATE + ply, any = false;
  for (const m of sorted(pos, moves(pos), killers[ply])) {
    const ok = make(pos, m), v = ok ? -search(pos, deep - 1, -high, -Math.max(low, best), ply + 1) : 0;
    undo(pos);
    if (!ok) continue;
    any = true;
    if (v > best) best = v;
    if (best >= high) { if (!pos.b[TO(m)]) killers[ply] = m; break; }
  }
  return any || check ? best : 0;
}

/* It thinks in small steps, and can be stopped after each: what it says last is the best so far. (A step
   that would take long is given up, and with it the thought it belongs to.) */
function* think(pos, past, { deepest, most, slack }) {
  const start = looked, same = (text) => text.split(" ").slice(0, 4).join(" "), before = new Set(past.map(same));
  let list = legal(pos).map((m) => ({ m, v: 0, luck: Math.random() * slack })).sort(() => Math.random() - 0.5), choice = list[0].m;
  for (const o of list) { make(pos, o.m); o.again = before.has(same(write(pos))) ? 70 : 0; undo(pos); }
  for (let deep = 1; deep <= deepest; deep++) {
    let low = -Infinity;
    for (const o of list) {
      // (A little below the best they still count: it does not always play the very best.)
      const high = low - slack;
      make(pos, o.m);
      let worst = -MATE + 1, any = false;
      enough = looked + 2500;
      if (deep === 1) worst = quiet(pos, -Infinity, -high);
      else {
        for (const r of sorted(pos, moves(pos), o.answer)) {
          enough = looked + 2500;
          const ok = make(pos, r), v = ok ? -search(pos, deep - 2, high, -worst, 2) : 0;
          undo(pos);
          if (looked > enough) return choice;
          if (!ok) continue;
          any = true;
          if (v > worst) { worst = v; o.answer = r; }
          if (worst >= -high) break;
          yield choice;
        }
        if (!any && !inCheck(pos)) worst = 0;
      }
      undo(pos);
      o.next = -worst - (-worst > 60 ? o.again : 0);
      if (o.next > low) low = o.next;
      yield choice;
      if (looked - start > most && deep > 1) return choice;
    }
    for (const o of list) o.v = o.next;
    list.sort((a, b) => b.v - a.v);
    const best = list[0].v;
    choice = Math.abs(best) > MATE / 2 ? list[0].m : list.filter((o) => o.v >= best - slack).reduce((a, b) => (b.v + b.luck > a.v + a.luck ? b : a)).m;
    if (best > MATE / 2 || list.length === 1) return choice;
  }
  return choice;
}
const LEVELS = { Gently: () => ({ deepest: Math.random() < 0.15 ? 1 : 2, most: 5000, slack: 45 }), Well: () => ({ deepest: 4, most: 15000, slack: 12 }) };

let mind = null; // what it is thinking about. (Not kept: after a pause it begins anew.)
function ponder(g, p, level) {
  const text = now(g);
  if (!p.bot && !p.away) { for (const m of SHOWN) play(g, g.turn, legal(read(now(g))).find((o) => FROM(o) === m[0] && TO(o) === m[1])); return; } // (for a picture of it)
  if (mind && mind.text === text && mind.round === g.round) return;
  const mine = (mind = { text, round: g.round }), since = Date.now(), steps = think(read(text), g.past, LEVELS[level]?.() ?? LEVELS.Gently());
  const go = () => {
    if (mind !== mine) return;
    if (g.phase !== "play" || g.turn !== p || !(p.bot || p.away) || now(g) !== text) { mind = null; return; }
    const until = Date.now() + 9;
    let step;
    do step = steps.next(); while (!step.done && Date.now() < until);
    if (!step.done && Date.now() - since < 450) { setTimeout(go, 4); return; }
    mind = null;
    g.later(0, () => { if (g.turn === p && now(g) === text) play(g, p, step.value); });
  };
  go();
}
const SHOWN = [["e2", "e4"], ["e7", "e5"], ["g1", "f3"], ["b8", "c6"], ["f1", "c4"], ["f8", "c5"], ["c2", "c3"], ["g8", "f6"], ["d2", "d4"], ["e5", "d4"], ["c3", "d4"], ["c5", "b4"], ["b1", "c3"], ["f6", "e4"], ["e1", "g1"], ["e4", "c3"], ["b2", "c3"], ["d7", "d5"], ["c3", "b4"], ["d5", "c4"]]
  .map((m) => m.map((s) => "abcdefgh".indexOf(s[0]) + (Number(s[1]) - 1) * 16));

/* ---- a game ---- */

/* (Below the board is more room: what is pressed there has to be large enough on a phone held sideways, which shows all of it at six tenths.) */
const CELL = 60, TOP = 44, LOW = 70, WIDE = CELL * 8, TALL = TOP + WIDE + LOW, MID = TOP + WIDE / 2;
const now = (g) => g.past[g.past.length - 1];
/* What can be done now, worked out once for each position. */
let seen = { text: "" };
function state(g) {
  const text = now(g);
  if (seen.text !== text) { const pos = read(text); seen = { text, pos, list: legal(pos), check: inCheck(pos) }; }
  return seen;
}
const sideOf = (g, p) => (p.seat === g.white ? 0 : BLACK);
const playing = (g, side) => g.players.find((p) => sideOf(g, p) === side);

/* Who came first sits at the bottom, whatever they play: all see the same picture. */
const turned = (g) => g.white !== 0;
function spot(g, s) { // the middle of a square
  const f = s & 7, r = s >> 4;
  return [((turned(g) ? 7 - f : f) + 0.5) * CELL, TOP + ((turned(g) ? r : 7 - r) + 0.5) * CELL];
}
function under(g, x, y) { // the square at a place, or −1
  const c = Math.floor(x / CELL), r = Math.floor((y - TOP) / CELL);
  return c < 0 || c > 7 || r < 0 || r > 7 ? -1 : turned(g) ? r * 16 + 7 - c : (7 - r) * 16 + c;
}

function play(g, p, m, from) {
  const pos = read(now(g)), side = pos.side, taken = m & PASSING ? P | (side ^ BLACK) : pos.b[TO(m)], text = called(pos, m);
  make(pos, m);
  g.past.push(write(pos));
  g.list.push({ from: FROM(m), to: TO(m), taken, text });
  g.pick = -1;
  g.choice = null;
  if (g.ask && g.ask.seat !== p.seat) refuse(g, p); // (who just goes on has said no)
  if (g.ask?.what === "back") g.ask = null;
  const rook = m & CASTLING ? (TO(m) > FROM(m) ? [TO(m) + 1, TO(m) - 1] : [TO(m) - 2, TO(m) + 1]) : null;
  g.moving = { to: TO(m), at: from ?? spot(g, FROM(m)), rook, taken, on: m & PASSING ? TO(m) + (side ? 16 : -16) : TO(m), since: g.now, ms: from ? 90 : p.bot ? 300 : 200 };
  g.animate(700);
  if (taken) { const [x, y] = spot(g, g.moving.on); g.burst(x, y, g.players.find((o) => o !== p).color, 9); }
  const end = over(pos, g.past);
  if (!end) return g.next(playing(g, pos.side));
  g.over = { mate: end === "mate" ? pos.side : -1, since: g.now + 350, text: end === "mate" ? "Checkmate" : "" };
  g.animate(1600);
  g.later(1400, () => g.end(end === "mate" ? p : end));
}

/* A no is told to who asked, for a moment. (`said` is not kept: it is no part of the game.) */
let said = null;
function refuse(g, p) {
  const text = g.ask.what === "draw" ? "would rather play on" : "would rather leave it as it is";
  if (!p.bot && !p.away) said = { text: `${p.name} ${text}`, color: p.color };
  g.ask = null;
}

const mine = (g, p, s) => { const v = s < 0 ? 0 : state(g).pos.b[s]; return v && (v & BLACK) === sideOf(g, p) && state(g).pos.side === sideOf(g, p); };
const ways = (g, from, to) => state(g).list.filter((m) => FROM(m) === from && (to === undefined || TO(m) === to));

/* When a pawn has come to the other side: what it becomes. */
const CHOICES = [Q, R, B, N];
function choice(x, y) {
  const i = Math.floor((x - WIDE / 2 + 208) / 104);
  return Math.abs(y - MID) < 66 && i >= 0 && i < 4 ? i : -1;
}

function press(g, p, x, y) {
  if (g.choice) return;
  const s = under(g, x, y);
  p.held = -1;
  if (g.pick >= 0 && ways(g, g.pick, s).length) return; // (a second press, on where it goes)
  p.again = s >= 0 && s === g.pick;
  g.pick = mine(g, p, s) ? s : -1;
  if (g.pick >= 0) { p.held = s; p.grip = [x, y]; p.far = false; }
}
function release(g, p, x, y, e) {
  const held = p.held, s = under(g, x, y);
  p.held = -1;
  if (e.cancelled) return;
  if (g.choice) {
    const i = choice(x, y), { from, to } = g.choice;
    g.choice = null;
    if (i >= 0) play(g, p, ways(g, from, to).find((m) => INTO(m) === CHOICES[i]));
    return;
  }
  if (g.pick < 0) return;
  const list = s === g.pick ? [] : ways(g, g.pick, s);
  if (list.length > 1) { g.choice = { from: g.pick, to: s }; g.pick = -1; return; }
  if (list.length) return play(g, p, list[0], held >= 0 ? [x, y] : undefined);
  if (held < 0 || (s === held && p.again)) g.pick = -1; // (pressed once more: it is put down)
}
/* By the keys: from square to square, and the space bar presses. */
function way(g, p, x, y) {
  const at = (v) => Math.max(0, Math.min(7, v));
  if (g.choice) { p.at.x = WIDE / 2 - 156 + 104 * Math.max(0, Math.min(3, Math.max(0, choice(p.at.x, MID)) + x)); p.at.y = MID; return; }
  p.at.x = (at(Math.floor(p.at.x / CELL) + x) + 0.5) * CELL;
  p.at.y = TOP + (at(Math.floor((p.at.y - TOP) / CELL) + y) + 0.5) * CELL;
}

/* Takes back what came last; of somebody whose turn it is, theirs before that as well. */
function back(g, p) {
  const n = Math.min(g.turn === p ? 2 : 1, g.list.length);
  g.past.splice(-n);
  g.list.splice(-n);
  if (!g.past.length) g.past.push(START);
  Object.assign(g, { pick: -1, choice: null, ask: null, moving: null });
  g.next(playing(g, read(now(g)).side));
}

/* ---- how it looks ---- */

const ground = (c, g) => {
  for (let r = 0; r < 8; r++) for (let f = 0; f < 8; f++) { c.fillStyle = (r + f) & 1 ? "#6d7c9c" : "#b9c5da"; c.fillRect(f * CELL, TOP + r * CELL, CELL, CELL); }
  c.font = "600 11px sans"; c.textBaseline = "middle"; c.textAlign = "center";
  for (let i = 0; i < 8; i++) {
    c.fillStyle = i & 1 ? "#55648a" : "#c9d4e8";
    c.fillText("abcdefgh"[turned(g) ? 7 - i : i], (i + 1) * CELL - 8, TOP + WIDE - 9);
    c.fillStyle = i & 1 ? "#c9d4e8" : "#55648a";
    c.fillText(String(turned(g) ? i + 1 : 8 - i), 8, TOP + i * CELL + 10);
  }
};

/* The pieces, each in a square of 100 × 100, all on the same foot. */
const SHAPES = {
  [P](c) { c.moveTo(66, 35); c.arc(50, 35, 16, 0, 6.3); c.moveTo(42, 46); c.quadraticCurveTo(43, 62, 31, 78); c.lineTo(69, 78); c.quadraticCurveTo(57, 62, 58, 46); c.closePath(); },
  [N](c) {
    c.moveTo(73, 78); c.bezierCurveTo(80, 52, 76, 24, 52, 18); c.lineTo(48, 9); c.lineTo(40, 20);
    c.bezierCurveTo(33, 26, 25, 37, 18, 48); c.bezierCurveTo(15, 54, 19, 61, 27, 59); c.bezierCurveTo(34, 54, 41, 54, 47, 50);
    c.bezierCurveTo(47, 60, 32, 64, 31, 78); c.closePath();
  },
  [B](c) { c.moveTo(56, 14); c.arc(50, 14, 6, 0, 6.3); c.moveTo(50, 17); c.bezierCurveTo(74, 33, 74, 50, 60, 62); c.lineTo(40, 62); c.bezierCurveTo(26, 50, 26, 33, 50, 17); c.closePath(); c.roundRect(33, 59, 34, 8, 4); c.moveTo(42, 66); c.quadraticCurveTo(41, 72, 34, 78); c.lineTo(66, 78); c.quadraticCurveTo(59, 72, 58, 66); c.closePath(); },
  [R](c) {
    c.moveTo(27, 18); c.lineTo(27, 38); c.lineTo(35, 44); c.lineTo(32, 78); c.lineTo(68, 78); c.lineTo(65, 44); c.lineTo(73, 38); c.lineTo(73, 18); c.lineTo(62, 18); c.lineTo(62, 26); c.lineTo(55, 26); c.lineTo(55, 18);
    c.lineTo(45, 18); c.lineTo(45, 26); c.lineTo(38, 26); c.lineTo(38, 18); c.closePath();
  },
  [Q](c) {
    for (const [x, y] of [[15, 27], [32, 17], [50, 13], [68, 17], [85, 27]]) { c.moveTo(x + 5, y); c.arc(x, y, 5, 0, 6.3); }
    c.moveTo(31, 64); c.lineTo(15, 30); c.lineTo(31, 46); c.lineTo(32, 20); c.lineTo(43, 43); c.lineTo(50, 16); c.lineTo(57, 43); c.lineTo(68, 20); c.lineTo(69, 46); c.lineTo(85, 30); c.lineTo(69, 64);
    c.quadraticCurveTo(66, 70, 69, 78); c.lineTo(31, 78); c.quadraticCurveTo(34, 70, 31, 64); c.closePath();
  },
  [K](c) {
    c.roundRect(46, 5, 8, 24, 2); c.roundRect(39, 11, 22, 8, 2);
    c.moveTo(50, 34); c.bezierCurveTo(44, 20, 16, 23, 17, 43); c.bezierCurveTo(18, 54, 31, 60, 32, 78); c.lineTo(68, 78); c.bezierCurveTo(69, 60, 82, 54, 83, 43); c.bezierCurveTo(84, 23, 56, 20, 50, 34); c.closePath();
  },
};
const DETAILS = {
  [P](c) {}, [R](c) { c.moveTo(36, 44); c.lineTo(64, 44); },
  [N](c) { c.moveTo(58, 27); c.bezierCurveTo(68, 36, 69, 52, 66, 68); },
  [B](c) { c.moveTo(50, 30); c.lineTo(50, 50); c.moveTo(41, 40); c.lineTo(59, 40); },
  [Q](c) { c.moveTo(34, 64); c.quadraticCurveTo(50, 58, 66, 64); },
  [K](c) { c.moveTo(50, 36); c.lineTo(50, 60); c.moveTo(33, 65); c.quadraticCurveTo(50, 58, 67, 65); },
};
function piece(c, v, x, y, size, color, tilt = 0) {
  const kind = v & 7, black = v & BLACK, line = black ? "#10131d" : "#252b3c", k = size / 100;
  c.save();
  c.translate(x, y);
  if (tilt) { c.translate(0, size * 0.38); c.rotate(tilt); c.translate(0, -size * 0.38); }
  c.scale(k, k);
  c.translate(-50, -48);
  c.lineJoin = c.lineCap = "round";
  c.beginPath();
  SHAPES[kind](c);
  c.roundRect(22, 76, 56, 15, 5);
  c.strokeStyle = line; c.lineWidth = size < 30 ? 10 : 7;
  c.stroke();
  c.fillStyle = !black ? "#fdf8ec" : size < 30 ? "#7f8cb0" : "#3a4259";
  c.fill();
  if (size > 30) {
    c.strokeStyle = black ? "#a9b4d0" : "#4a5268"; c.lineWidth = 3.6;
    c.beginPath(); DETAILS[kind](c); c.stroke();
    if (kind === N) { c.fillStyle = black ? "#dfe6f6" : "#252b3c"; c.beginPath(); c.arc(41, 33, 3.4, 0, 7); c.fill(); }
    c.fillStyle = color;
    c.beginPath(); c.roundRect(25.5, 80, 49, 8, 3); c.fill();
  }
  c.restore();
}

function plate(c, g, p, y, text, lead) { // who sits there, and what they have taken
  const mid = y + (p.seat ? TOP / 2 - 2 : LOW / 2), theirs = sideOf(g, p) ^ BLACK;
  c.font = "600 15px sans"; c.textAlign = "left"; c.textBaseline = "middle";
  const wide = c.measureText(p.name).width;
  c.fillStyle = p.color; c.beginPath(); c.roundRect(2, mid - 13, wide + 22, 26, 13); c.fill();
  c.fillStyle = p.ink; c.fillText(p.name, 13, mid + 0.5);
  let x = wide + 40, was = 0;
  for (const kind of text) { x += was && was !== kind ? 8 : 0; piece(c, kind | theirs, x, mid, 24, p.color); x += 12; was = kind; }
  if (lead > 0) { c.font = "700 14px sans"; c.textAlign = "left"; c.fillStyle = "#ffffff/80"; c.fillText("+" + lead, x + 8, mid + 0.5); }
}

function draw(c, g) {
  const { pos, check } = state(g), turn = g.phase === "play" && !g.over && !g.turn.bot && !g.turn.away ? g.turn : null, part = (since, ms) => { const t = g.now - since; return t < 0 || t > ms ? 1 : t / ms; };
  const tint = (s, color) => { const [x, y] = spot(g, s); c.fillStyle = color; c.fillRect(x - CELL / 2, y - CELL / 2, CELL, CELL); };
  const last = g.list[g.list.length - 1], mover = playing(g, pos.side ^ BLACK), held = turn && turn.down && turn.held >= 0 ? turn.held : -1;
  // Who sits where, and what each has taken.
  const count = (side) => g.list.filter((m) => m.taken && (m.taken & BLACK) !== side).map((m) => m.taken & 7).sort((a, b) => b - a), points = [0, 1, 3, 3, 5, 9, 0];
  const sum = SQUARES.reduce((a, s) => a + (pos.b[s] & BLACK ? -1 : 1) * points[pos.b[s] & 7], 0);
  for (const p of g.players) plate(c, g, p, p.seat ? 0 : TOP + WIDE, count(sideOf(g, p)), sideOf(g, p) ? -sum : sum);
  if (last) { tint(last.from, mover.color + "/50"); tint(last.to, mover.color + "/70"); }
  if (g.pick >= 0 && turn) tint(g.pick, turn.color + "/75");
  if (check) {
    const [x, y] = spot(g, pos.kings[pos.side >> 3]), glow = c.createRadialGradient(x, y, 4, x, y, CELL * 0.62);
    glow.addColorStop(0, "#ff2d3d"); glow.addColorStop(0.5, "#ff2d3d/80"); glow.addColorStop(1, "#ff2d3d/0");
    c.fillStyle = glow; c.fillRect(x - CELL / 2, y - CELL / 2, CELL, CELL);
  }
  // The pieces; the one that moves, and the one in somebody's hand, over the others.
  const m = g.moving, go = m ? part(m.since, m.ms) : 1, soft = 1 - (1 - go) ** 3, above = [];
  const colors = [playing(g, 0)?.color, playing(g, BLACK)?.color];
  if (m?.taken && go < 1) { const [x, y] = spot(g, m.on); c.globalAlpha = 1 - go; piece(c, m.taken, x, y, CELL * 0.9, colors[m.taken >> 3]); c.globalAlpha = 1; }
  for (const s of SQUARES) {
    const v = pos.b[s];
    if (!v) continue;
    let [x, y] = spot(g, s), from = null;
    if (go < 1 && s === m.to) from = m.at;
    if (go < 1 && m.rook && s === m.rook[1]) from = spot(g, m.rook[0]);
    if (from) { above.push([v, from[0] + (x - from[0]) * soft, from[1] + (y - from[1]) * soft]); continue; }
    if (s === held && (turn.far ||= Math.hypot(turn.at.x - turn.grip[0], turn.at.y - turn.grip[1]) > 14)) continue;
    const falls = g.over?.mate === pos.side && s === pos.kings[pos.side >> 3] ? part(g.over.since, 500) : 0;
    piece(c, v, x, y, CELL * 0.9, colors[v >> 3], g.over && g.now < g.over.since ? 0 : falls * falls * 1.45);
  }
  // Where the one that is pressed can go.
  if (g.pick >= 0 && turn) {
    const to = under(g, turn.at.x, turn.at.y);
    for (const s of new Set(ways(g, g.pick).map(TO))) {
      const [x, y] = spot(g, s), takes = pos.b[s] || ((pos.b[g.pick] & 7) === P && s === pos.ep);
      if (s === to) { c.fillStyle = turn.color + "/45"; c.fillRect(x - CELL / 2, y - CELL / 2, CELL, CELL); c.strokeStyle = "#ffffff"; c.lineWidth = 4; c.strokeRect(x - CELL / 2 + 2, y - CELL / 2 + 2, CELL - 4, CELL - 4); }
      c.beginPath();
      if (takes) { c.strokeStyle = turn.color; c.lineWidth = 6; c.arc(x, y, CELL / 2 - 5, 0, 7); c.stroke(); } else { c.fillStyle = "#1b2133/55"; c.arc(x, y, 9.5, 0, 7); c.fill(); c.fillStyle = turn.color; c.beginPath(); c.arc(x, y, 7, 0, 7); c.fill(); }
    }
  }
  for (const [v, x, y] of above) piece(c, v, x, y, CELL * 0.98, colors[v >> 3]);
  if (held >= 0 && turn.far) { // (larger and a little higher, so that it is seen over a finger)
    c.fillStyle = "#0b0e15/30"; c.beginPath(); c.ellipse(turn.at.x, turn.at.y + 20, 24, 8, 0, 0, 7); c.fill();
    piece(c, pos.b[held], turn.at.x, turn.at.y - 16, CELL * 1.3, turn.color);
  }
  if (g.choice && turn) {
    c.fillStyle = "#0b0e15/55"; c.fillRect(0, TOP, WIDE, WIDE);
    c.fillStyle = "#eef2fa"; c.beginPath(); c.roundRect(WIDE / 2 - 214, MID - 72, 428, 144, 20); c.fill();
    const at = choice(turn.at.x, turn.at.y);
    CHOICES.forEach((kind, i) => {
      const x = WIDE / 2 - 156 + i * 104;
      if (i === at) { c.fillStyle = turn.color + "/50"; c.beginPath(); c.roundRect(x - 50, MID - 64, 100, 128, 14); c.fill(); }
      piece(c, kind | pos.side, x, MID, 88, turn.color);
    });
  }
}

/* A few words on a dark ground, as a drawing: what is under it can still be pressed. */
function pill(c, x, y, text, color, size) {
  c.font = `700 ${size}px sans`; c.textAlign = "center"; c.textBaseline = "middle";
  const half = c.measureText(text).width / 2 + size, high = size * 1.05;
  c.fillStyle = "#12151e/94"; c.beginPath(); c.roundRect(x - half, y - high, 2 * half, 2 * high, high); c.fill();
  c.strokeStyle = color; c.lineWidth = 2; c.stroke();
  c.fillStyle = "#ffffff"; c.fillText(text, x, y + 0.5);
}

export default function Chess({ settings, width, height }) {
  const first = useRef(null);
  const game = useGame({
    players: [2, 2],
    bots: true,
    turns: true,
    field: [WIDE, TALL],
    start(g) {
      const again = g.players.find((p) => !p.bot && p.who === first.current); // (who had white the last time has black now)
      g.white = again ? 1 - again.seat : 0;
      g.turn = g.players.find((p) => p.seat === g.white);
      said = null;
      Object.assign(g, { past: [START], list: [], pick: -1, choice: null, ask: null, moving: null, over: null });
    },
    press,
    release,
    way,
    bot: (g, p) => ponder(g, p, settings.level),
  });
  if (game.phase === "play" && game.list.length) first.current = playing(game, 0).who;
  return <Box><Board game={game} width={width} height={height} /><Ending g={game} /></Box>;
}
function Board({ game, width, height }) {
  return <Game of={game} how="Take turns, and leave the other king no way out. Press a piece to see where it can go." back={ground} draw={draw}>
    {game.phase === "play" && !game.over && <Around g={game} width={width} height={height - 46} />}
  </Game>;
}

/* How it came to the end, in the middle of the board and then above who has won. (A draw says that itself.) */
function Ending({ g }) {
  const { text, mate } = g.over ?? {}, done = g.phase === "lobby", [late, setLate] = useState(false);
  useEffect(() => {
    if (!done) { setLate(false); return; }
    const id = setTimeout(() => setLate(true), 1500);
    return () => clearTimeout(id);
  }, [done]);
  if (!text) return null;
  const color = playing(g, mate ^ BLACK)?.color ?? "#ffffff";
  return <Canvas draw={(c, { w, h }) => pill(c, w / 2, 46 + (h - 46) / 2 - (!late ? 0 : h < 476 ? 122 : 144), text, color, late ? 18 : 26)} />;
}

/* What is no move: taking one back, a draw, giving up. It is there for both, at any time: in words where there is room beside the board. */
function Around({ g, width, height }) {
  const [menu, setMenu] = useState(null), [sure, setSure] = useState(null), [, again] = useState(0);
  const k = Math.min((width - 24) / WIDE, (height - 24) / TALL), left = (width - WIDE * k) / 2, top = (height - TALL * k) / 2, right = left + WIDE * k, low = top + (TOP + WIDE) * k;
  const high = Math.round(Math.max(44, Math.min((height + 46) * 0.118, 84))); // (on a phone held sideways 40 or more, whatever size this has)
  const who = (e) => g.players.find((p) => !p.bot && p.id === e.by.id), other = (p) => g.players.find((o) => o !== p), asks = g.ask && g.players.find((p) => p.seat === g.ask.seat && !p.bot);
  const moved = (p) => g.list.length > (sideOf(g, p) ? 1 : 0), mine = menu && g.players.find((p) => p.seat === menu.seat && !p.bot), alone = g.players.some((p) => p.bot);
  useEffect(() => { // (what was said is there for three seconds, and so is the question whether they are sure)
    if (!said && sure === null) return;
    const now = said, id = setTimeout(() => { if (said === now) said = null; setSure(null); again((n) => n + 1); }, 3000);
    return () => clearTimeout(id);
  }, [said, sure]);
  const agreed = (what, p) => g.later(0, () => { if (what === "back") back(g, p); else { g.ask = null; g.end("A draw, as both wanted"); } });
  const ask = (what, p) => { // (the computer does not mind)
    setMenu(null);
    if (what === "back" && !moved(p)) return;
    if (other(p).bot) agreed(what, p); else g.later(0, () => { said = null; g.ask = { what, seat: p.seat }; });
  };
  const give = (p) => {
    setMenu(null);
    g.later(0, () => {
      Object.assign(g, { over: { mate: sideOf(g, p), since: g.now, text: `${p.name} gave up` }, pick: -1, choice: null, ask: null });
      g.animate(900);
      g.later(900, () => g.end(other(p)));
    });
  };
  const by = (fn) => (e) => { const p = who(e); if (p && (!menu || p === mine)) fn(p); };
  const answer = (yes) => (e) => { const p = who(e); if (p && (!yes || p !== asks)) { if (yes) agreed(g.ask.what, asks); else g.later(0, () => { if (p !== asks) refuse(g, p); g.ask = null; }); } };
  const side = Math.min(left - 30, 190), beside = side > 120, rows = Math.floor((WIDE * k - (alone ? 2 : 3) * (high + 8) - 8) / 25), lines = [];
  for (let i = 0; i < g.list.length; i += 2) lines.push([i / 2 + 1, g.list[i].text, g.list[i + 1]?.text ?? ""]);
  const strip = Math.min(height - low - 4, 84), wide = Math.min(Math.max(WIDE * k + 24, 440), width - 8); // (what is asked and said is below the board: who wants to can just go on)
  const words = { size: "lg", h: high, px: 8 };
  return <Box>
    {beside && <Col left={right + 18} top={top + TOP * k} w={side} h={WIDE * k} gap={8}>
      <Col flex={1} gap={5}>
        {lines.slice(-rows).map(([n, a, b]) => <Row key={n} h={20} align="center"><Text w={30} size={12.5} color="faint" tabular>{n}</Text><Text flex={1} size={13.5} color={b ? "dim" : "text"}>{a}</Text><Text flex={1} size={13.5} color={n === lines.length ? "text" : "dim"}>{b}</Text></Row>)}
      </Col>
      <Button {...words} icon="undo-2" disabled={!g.list.length} onClick={by((p) => ask("back", p))}>Take back</Button>
      {!alone && <Button {...words} icon="handshake" onClick={by((p) => ask("draw", p))}>Draw</Button>}
      <Button {...words} kind="danger" icon="flag" onClick={by((p) => (sure === p.seat ? give(p) : setSure(p.seat)))}>{sure === null ? "Give up" : "Sure?"}</Button>
    </Col>}
    {!beside && <Row left={right - 84} top={low} w={84 + Math.min(left, 12)} h={Math.min(height - low, 84)} align="center" justify="center" tip="Take a move back, or give up" onClick={by((p) => setMenu(menu ? null : { seat: p.seat }))}>
      <Row w={66} h={Math.max(40, Math.min(height - low - 14, 56))} radius={14} bg="#ffffff/16" align="center" justify="center">{[0, 1, 2].map((i) => <Box key={i} w={8} h={8} m={3} radius={4} bg="white/90" />)}</Row></Row>}
    {mine && <Box bg="#0b0e15/45" align="center" justify="center" quiet onClick={() => setMenu(null)}>
      <Col w={Math.min(290, width - 40)} p={12} gap={8} radius={16} bg="#1d212c" border={mine.color} shadow={12} quiet onClick={() => {}}>
        <Button size="lg" h={high} icon="undo-2" disabled={!moved(mine)} onClick={by((p) => ask("back", p))}>Take my move back</Button>
        {!alone && <Button size="lg" h={high} icon="handshake" onClick={by((p) => ask("draw", p))}>Offer a draw</Button>}
        <Button size="lg" h={high} kind="danger" icon="flag" onClick={by(give)}>Give up</Button>
      </Col>
    </Box>}
    {asks && !mine && <Row left={(width - wide) / 2} top={low + 2} w={wide} h={strip} pl={14} pr={4} gap={6} align="center" radius={14} bg="#1d212c" border={asks.color}>
      <Text flex={1} size={15} weight="semibold" color="white" lines={2}>{g.ask.what === "back" ? `${asks.name} would like to take a move back` : `${asks.name} offers a draw`}</Text>
      <Button {...words} w={80} h={strip - 4} onClick={answer(false)}>No</Button>
      <Button {...words} w={96} h={strip - 4} kind="primary" color={other(asks).color} onClick={answer(true)}>{g.ask.what === "back" ? "Let them" : "Agree"}</Button>
    </Row>}
    {said && !asks && !mine && <Canvas draw={(c, { w }) => pill(c, w / 2, low + 2 + strip / 2, said.text, said.color, Math.max(14, Math.min(height * 0.032, 24)))} />}
  </Box>;
}
