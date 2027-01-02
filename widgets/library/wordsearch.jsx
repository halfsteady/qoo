export const widget = {
  name: "Word search",
  about: "Find the words among the letters and mark them in your colour, each on their own or all together. For one to eight.",
  icon: "text-search",
  kind: "Games",
  size: [480, 580],
  accent: "#ffd76a",
  settings: {
    about: { label: "Words about", type: "choice", options: ["Something else each time", "Animals", "Food", "Space", "The sea", "The garden", "Music", "The weather", "At home", "On the way", "Sport", "Winter"], value: "Something else each time" },
    ways: { label: "They go", type: "choice", options: ["Across and down", "Aslant, too", "Backwards, too"], value: "Aslant, too" },
  },
  sample: { players: [{ name: "Ana", color: "#ff9429" }, { name: "Kim", color: "#4299ff" }, { name: "Robin", color: "#4dd173" }], run: 7 },
};

// Four to eight letters, and none that has a word in it that is not kind, also not read backwards.
const WORDS = {
  "Animals": "TIGER ZEBRA RABBIT TURTLE OTTER PANDA KOALA CAMEL MOUSE HORSE SHEEP GOOSE LLAMA BEAVER BADGER FERRET GIRAFFE HAMSTER HEDGEHOG SQUIRREL ELEPHANT PENGUIN OSTRICH PARROT FALCON LIZARD GECKO MOOSE BISON LEOPARD ROBIN",
  "Food": "BREAD CHEESE TOMATO CARROT BANANA CHERRY PASTA PIZZA SALAD HONEY LEMON ORANGE PEACH WAFFLE PANCAKE NOODLES POTATO PEPPER ONION OLIVE ALMOND BUTTER YOGURT COOKIE MANGO MELON PAPRIKA OMELETTE BROCCOLI PUMPKIN SOUP",
  "Space": "PLANET COMET ROCKET GALAXY SATURN JUPITER VENUS EARTH MERCURY NEPTUNE ORBIT METEOR SUNRISE ECLIPSE CRATER GRAVITY COSMOS NEBULA LANDER SHUTTLE MOONWALK STARS LIGHT ROVER CAPSULE MARS PLUTO SPARKLE HELMET",
  "The sea": "WHALE DOLPHIN CORAL OYSTER LOBSTER SEAHORSE OCTOPUS WAVES BEACH ISLAND ANCHOR SAILOR HARBOUR LAGOON PEARL TURTLE SEAGULL PELICAN CAPTAIN FERRY CANOE SHRIMP STARFISH CURRENT HORIZON BREEZE SALMON MERMAID PIER TIDE",
  "The garden": "TULIP DAISY ROSES LAVENDER VIOLET POPPY SNAIL WORM SPADE BUCKET HEDGE PEBBLE POND LADYBIRD BEETLE FOUNTAIN ORCHARD CLOVER MAPLE BLOSSOM BASIL MINT PARSLEY RADISH LETTUCE SWING BENCH FLOWER SEEDS SUNSHINE",
  "Music": "PIANO VIOLIN GUITAR DRUMS FLUTE TRUMPET CELLO HARP ORGAN BANJO CHORUS MELODY RHYTHM TEMPO OPERA BALLET SONG CONCERT UKULELE TROMBONE CLARINET BALLAD WALTZ TANGO SINGER NOTES LYRICS MAESTRO WHISTLE",
  "The weather": "CLOUD THUNDER RAINBOW DRIZZLE SUNSHINE BREEZE STORM FROST SNOW HAIL MIST SUMMER AUTUMN WINTER SPRING PUDDLE UMBRELLA SHOWER FORECAST WARM COLD SUNNY WINDY ICICLE BLIZZARD HUMID MONSOON TORNADO DEGREES",
  "At home": "KITCHEN WINDOW PILLOW BLANKET TABLE CHAIR LAMP CARPET MIRROR KETTLE TEAPOT SPOON FORK PLATE SHELF CURTAIN CANDLE DRAWER STAIRS GARDEN BATHTUB SOFA CUSHION LADDER TOASTER BALCONY DOOR ATTIC FRIDGE",
  "On the way": "TRAIN BICYCLE TRAM FERRY PLANE SCOOTER TICKET SUITCASE STATION BRIDGE TUNNEL AIRPORT JOURNEY HOTEL CAMPING BACKPACK POSTCARD EXPLORER CARAVAN ROAD RIVER MOUNTAIN VALLEY VILLAGE HOLIDAY LUGGAGE CAMERA BORDER",
  "Sport": "TENNIS HOCKEY SOCCER RUGBY SKIING SURFING ROWING SWIMMING CYCLING KARATE JUDO FENCING ARCHERY BOWLING CRICKET SAILING CLIMBING MARATHON REFEREE TROPHY MEDAL RACKET WHISTLE STADIUM TEAM GOAL SCORE SPRINT HANDBALL",
  "Winter": "SNOWMAN SCARF GLOVES MITTENS SLEDGE ICICLE FROST BLANKET COCOA CANDLE CHIMNEY SKATES SKIING IGLOO PENGUIN REINDEER MUFFIN SWEATER BOOTS CINNAMON SNOWBALL SHOVEL HOLIDAY LANTERN STARS CABIN ROBIN JANUARY",
};
// What must not come about by chance, turned around a little so that nobody has to read it here.
const NOT = "nff gvg snt phz frk shx shp spx jgs xxx phag qvpx pbpx fuvg fyhg jube cvff nefr gheq gjng jnax nahf nany cbea encr anmv ubzb qlxr fcvp xvxr pbba penc qnza chxr xvyy qrnq ungr htyl qhzo cbbc oybj fhpx obbo sneg cvzc oyrrq onfgneq ergneq fghcvq vqvbg zbeba tha".split(" ")
  .map((w) => w.replace(/[a-z]/g, (l) => String.fromCharCode(((l.charCodeAt(0) - 97 + 13) % 26) + 65)));

const CELL = 40, PAD = 12, SIDE = 178, UNDER = 132, INK = "#2c2a3c";   // (the list is beside the letters or under them)
const BIG = 23, ROW = 30, LINES = 3;   // the words under the letters: large, as they are also read on a phone, where all of it is a lot smaller
const HELP = 50000; // ms without a word, until a letter lights up
const WAYS = { "Across and down": [[1, 0], [0, 1]], "Aslant, too": [[1, 0], [0, 1], [1, 1], [1, -1]] };
const ALL = [[1, 0], [0, 1], [1, 1], [1, -1], [-1, 0], [0, -1], [-1, -1], [-1, 1]];

const clamp = (v, low, high) => Math.min(Math.max(v, low), high);
const pick = (list) => list[Math.floor(Math.random() * list.length)];
const shuffled = (list) => { const all = [...list]; for (let i = all.length - 1; i > 0; i--) { const k = Math.floor(Math.random() * (i + 1)); [all[i], all[k]] = [all[k], all[i]]; } return all; };
const turned = (word) => [...word].reverse().join("");
const clock = (s) => Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0");

/* ---- laying it out ---- */

function start(g, about, ways) {
  g.wide = (g.w - 2 * PAD) % CELL !== 0;
  g.cols = Math.floor((g.w - 2 * PAD - (g.wide ? SIDE : 0)) / CELL);
  g.rows = Math.floor((g.h - 2 * PAD - (g.wide ? 0 : UNDER)) / CELL);
  const subjects = Object.keys(WORDS), most = Math.min(Math.round((g.cols * g.rows) / 7.5), g.wide ? Math.floor((g.rows * CELL - 30) / 27) : 99);
  g.subject = WORDS[about] ? about : subjects[(Math.floor(Date.now() / 864e5) * 4 + g.round) % subjects.length];
  for (let t = 0; t < 80; t++) if (lay(g, Math.max(4, most - Math.floor(t / 8)), WAYS[ways] ?? ALL) && fill(g)) break; // (and if so many do not fit, fewer)
  g.words.sort(az);
  g.hint = -1;
}
/* The words of the list one after the other, in as many lines as they need. */
function flow(g, wide) {
  const room = g.cols * CELL - 6, lines = [];
  for (const w of g.words) {
    const last = lines[lines.length - 1], own = wide(w.text);
    if (last && last.long + 16 + own <= room) { last.long += 16 + own; last.all.push([w, own]); } else lines.push({ long: own, all: [[w, own]] });
  }
  for (const l of lines) l.gap = Math.min(34, 16 + (room - l.long) / Math.max(l.all.length - 1, 1));
  return lines;
}
const length = (text) => [...text].reduce((sum, l) => sum + (l === "I" ? 0.32 : l === "M" || l === "W" ? 0.96 : 0.71), 0) * BIG; // how wide it will be
const az = (a, b) => (a.text < b.text ? -1 : 1);
function lay(g, most, ways) {
  const { cols, rows } = g, grid = Array(cols * rows).fill(""), words = [];
  for (const text of shuffled(WORDS[g.subject].split(" ")).filter((w) => w.length <= Math.max(cols, rows))) {
    if (words.length === most) break;
    if (words.some((w) => w.text.includes(text) || text.includes(w.text) || w.text.includes(turned(text)) || text.includes(turned(w.text)))) continue;
    words.push({ text, by: null });
    if (!g.wide && flow({ cols, words: [...words].sort(az) }, length).length > LINES) words.pop();
  }
  words.sort((a, b) => b.text.length - a.text.length);
  for (const w of words) {
    let best = null;
    for (let t = 0; t < 90; t++) {
      const [dx, dy] = ways[(words.indexOf(w) + t) % ways.length], n = w.text.length - 1, x = Math.floor(Math.random() * cols), y = Math.floor(Math.random() * rows);
      if (x + dx * n < 0 || x + dx * n >= cols || y + dy * n < 0 || y + dy * n >= rows) continue;
      let same = 0;
      for (let k = 0; k <= n && same >= 0; k++) { const there = grid[(y + dy * k) * cols + x + dx * k]; same = there === w.text[k] ? same + 1 : there ? -1 : same; }
      if (same < 0 || same > n) continue;
      if (!best || same > best.same) best = { same, x, y, dx, dy };
      if (t > 24 && best) break;
    }
    if (!best) return false;
    for (let k = 0; k < w.text.length; k++) grid[(best.y + best.dy * k) * cols + best.x + best.dx * k] = w.text[k];
    w.from = best.y * cols + best.x;
    w.to = (best.y + best.dy * (w.text.length - 1)) * cols + best.x + best.dx * (w.text.length - 1);
  }
  g.letters = grid;
  g.words = words;
  return true;
}
function* lines(g) { // every row, column and slant: which cells
  const { cols, rows } = g;
  for (const [dx, dy] of ALL.slice(0, 4)) for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
    if (x - dx >= 0 && x - dx < cols && y - dy >= 0 && y - dy < rows) continue; // (not its first)
    const line = [];
    for (let a = x, b = y; a >= 0 && a < cols && b >= 0 && b < rows; a += dx, b += dy) line.push(b * cols + a);
    if (line.length > 2) yield line;
  }
}
function fill(g) {
  const own = g.letters.map(Boolean), some = g.words.map((w) => w.text).join("") + "AEIOULNRSTDMPBCGH";
  own.forEach((is, i) => { if (!is) g.letters[i] = pick(some); });
  for (let t = 0; t < 60; t++) {
    let bad = false;
    for (const line of lines(g)) {
      const text = line.map((i) => g.letters[i]).join(""), back = turned(text);
      for (const w of NOT) for (const [s, at] of [[text, (k) => line[k]], [back, (k) => line[line.length - 1 - k]]]) {
        const k = s.indexOf(w);
        if (k < 0) continue;
        const free = [...w].map((_, j) => at(k + j)).filter((i) => !own[i]);
        if (!free.length) return false; // (two of the words together: once more from the start)
        g.letters[pick(free)] = pick(some);
        bad = true;
      }
    }
    if (!bad) return true;
  }
  return false;
}

/* ---- finding them ---- */

const middle = (g, i) => [PAD + (i % g.cols + 0.5) * CELL, PAD + (Math.floor(i / g.cols) + 0.5) * CELL];
function cell(g, x, y) {
  const a = Math.floor((x - PAD) / CELL), b = Math.floor((y - PAD) / CELL);
  return a < 0 || b < 0 || a >= g.cols || b >= g.rows ? -1 : b * g.cols + a;
}
/* The line from that one in the direction of the pointer: it keeps to the eight ways, however crooked the hand is. */
function line(g, from, x, y) {
  const [fx, fy] = middle(g, from), dx = x - fx, dy = y - fy, way = (Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) + 8) % 8;
  const [a, b] = [[1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0], [-1, -1], [0, -1], [1, -1]][way], col = from % g.cols, row = Math.floor(from / g.cols);
  const room = Math.min(a > 0 ? g.cols - 1 - col : a < 0 ? col : 99, b > 0 ? g.rows - 1 - row : b < 0 ? row : 99);
  const n = clamp(Math.round((dx * a + dy * b) / (a * a + b * b) / CELL), 0, room);
  return { from, n, step: b * g.cols + a, to: from + n * (b * g.cols + a) };
}
const spelled = (g, l) => Array.from({ length: l.n + 1 }, (_, k) => g.letters[l.from + k * l.step] ?? "").join("");
function match(g, l) { // which word that is, if it is one; one letter too many or too few at an end does not matter
  for (const [a, b] of [[0, 0], [0, 1], [0, -1], [1, 0], [-1, 0], [1, 1], [-1, -1], [1, -1], [-1, 1]]) {
    const from = l.from + a * l.step, n = l.n - a + b, to = from + n * l.step;
    if (n < 2 || !inside(g, l, a) || !inside(g, l, l.n + b)) continue;
    const text = spelled(g, { from, n, step: l.step }), w = g.words.find((w) => w.text === text || w.text === turned(text));
    if (w) return { w, from, to };
  }
  return null;
}
function inside(g, l, k) { // is the k-th of that line still in the field?
  const x = l.from % g.cols, y = Math.floor(l.from / g.cols), dx = ((l.step + g.cols + 1) % g.cols + g.cols) % g.cols - 1, dy = Math.round((l.step - dx) / g.cols);
  return x + dx * k >= 0 && x + dx * k < g.cols && y + dy * k >= 0 && y + dy * k < g.rows;
}
function press(g, p, x, y) {
  const i = cell(g, x, y);
  // The first and then the last letter, each with a press of its own, is as good as a line.
  p.first = p.from >= 0 && p.from !== i ? p.from : -1;
  p.from = p.first >= 0 && i >= 0 ? p.first : i;
}
function release(g, p, x, y, e) {
  if (!(p.from >= 0) || e.cancelled) { p.from = -1; return; }
  const l = line(g, p.from, x, y), found = match(g, l);
  if (!l.n) return; // (only one letter: the next press can be the last one)
  if (!found && p.first >= 0) { p.from = cell(g, x, y); return; } // (or it was the first one of another)
  p.from = -1;
  if (!found) { g.gone = (g.gone ?? []).filter((o) => g.now - o.at < 400).concat([{ ...l, at: g.now, color: p.color }]); return g.animate(400); }
  const { w, from, to } = found;
  if (w.by) return w.by.seat === p.seat ? undefined : g.float(x, y - 30, `${w.by.name} has that`, w.by.color);
  w.by = { color: p.color, ink: p.ink, seat: p.seat, name: p.name };
  w.from = from;
  w.to = to;
  w.at = g.now;
  p.points++;
  g.hint = -1;
  const [ax, ay] = middle(g, from), [bx, by] = middle(g, to), n = w.text.length;
  for (let k = 0; k < n; k++) g.burst(ax + ((bx - ax) * k) / (n - 1), ay + ((by - ay) * k) / (n - 1), p.color, 4);
  g.float((ax + bx) / 2, Math.min(ay, by) - 16, w.text, p.color);
  g.animate(420);
  g.repaint();
  if (g.words.every((w) => w.by)) g.later(900, () => done(g));
}
/* Where nobody has found anything for a while, the first letter of one of them lights up. */
function help(g) {
  g.hint = pick(g.words.filter((w) => !w.by)).from;
  g.hinted = null;
  g.animate(900);
  g.repaint();
}
function done(g) {
  const most = Math.max(...g.players.map((p) => p.points)), best = g.players.filter((p) => p.points === most), time = g.clock < 3600 ? ` in ${clock(g.clock)}` : "";
  g.end(g.players.length < 2 || best.length > 1 ? `All ${g.words.length} found${time}` : `All found${time}, and ${most} of ${g.words.length} by ${best[0].name}`);
}

/* For the picture in the list, and to try it: a hand that goes along a word. */
function think(g, p) {
  p.wait = (p.wait ?? 20 + 25 * p.seat) - 1;
  const w = g.words[p.plan];
  if (!w || w.by) {
    p.from = -1;
    p.down = false;
    const taken = g.players.map((q) => q.plan), left = g.words.map((_, i) => i).filter((i) => !g.words[i].by && !taken.includes(i));
    p.plan = p.wait > 0 || !left.length ? null : pick(left);
    p.along = 0;
    return;
  }
  const [ax, ay] = middle(g, w.from), [bx, by] = middle(g, w.to), k = Math.min(1, (p.along += 1 / 26));
  p.from = w.from;
  p.down = true;
  p.at.x = ax + (bx - ax) * k;
  p.at.y = ay + (by - ay) * k;
  if (p.along < 1.15) return;
  p.down = false;
  p.plan = null;
  p.wait = 30 + Math.random() * 70;
  release(g, p, p.at.x, p.at.y, {});
}

/* ---- how it looks: letters on paper, and a marker for everybody ---- */

function marker(c, g, l, color, alpha, wide = 30) {
  const [ax, ay] = middle(g, l.from), [bx, by] = middle(g, l.to);
  c.strokeStyle = `${color}/${alpha}`; c.lineWidth = wide; c.lineCap = "round";
  c.beginPath(); c.moveTo(ax, ay); c.lineTo(bx + 0.01, by); c.stroke();
}
function paper(c, g) {
  c.fillStyle = "#f7f1e3";
  c.fillRect(0, 0, g.w, g.h);
  c.fillStyle = "#efe6d1";
  if (g.wide) c.fillRect(g.w - SIDE, 0, SIDE, g.h); else c.fillRect(0, g.h - UNDER, g.w, UNDER);
  for (const w of g.words) if (w.by) marker(c, g, w, w.by.color, 50);
  if (g.hint >= 0) { const [x, y] = middle(g, g.hint); c.strokeStyle = "#d99a00"; c.lineWidth = 2.5; c.setLineDash([4, 4]); c.beginPath(); c.arc(x, y, 16, 0, 7); c.stroke(); c.setLineDash([]); }
  c.fillStyle = INK; c.font = "600 20px sans"; c.textAlign = "center"; c.textBaseline = "middle";
  g.letters.forEach((l, i) => { const [x, y] = middle(g, i); c.fillText(l, x, y + 0.5); });
  // The list. What it is about stands below the words: a notice of the game can lie there for a moment.
  const left = g.words.filter((w) => !w.by).length, x0 = g.wide ? g.w - SIDE + 16 : PAD + 3, y0 = g.wide ? PAD + 13 : g.h - 17;
  c.textAlign = "left"; c.font = "700 16px sans"; c.fillStyle = INK;
  c.fillText(g.subject, x0, y0);
  c.textAlign = "right"; c.fillStyle = "#7d7459"; c.font = "600 16px sans";
  c.fillText(left ? `${left} left` : "All found", g.wide ? g.w - 14 : g.w - PAD - 3, y0);
  if (g.wide) return g.words.forEach((w, i) => entry(c, w, x0, y0 + 28 + i * 27, 17));
  let size = BIG, lines;
  do { c.font = `600 ${size}px sans`; lines = flow(g, (text) => c.measureText(text).width); } while (lines.length > LINES && size-- > 12);
  lines.forEach((l, k) => { let x = x0; for (const [w, wide] of l.all) { entry(c, w, x, g.h - UNDER + 23 + k * ROW, size); x += wide + l.gap; } });
}
function entry(c, w, x, y, size) { // what is found gets smaller, and has the colour and the letter of who found it
  c.textAlign = "left";
  if (!w.by) { c.font = `600 ${size}px sans`; c.fillStyle = "#4a4658"; c.fillText(w.text, x, y + 0.5); return; }
  const small = Math.max(13, Math.round(size * 0.68)), r = small * 0.52;
  c.font = `600 ${small}px sans`;
  const wide = c.measureText(w.text).width;
  c.fillStyle = w.by.color; c.beginPath(); c.roundRect(x - 3, y - small * 0.75, wide + 2 * r + 13, small * 1.5, small * 0.75); c.fill();
  c.fillStyle = w.by.ink; c.fillText(w.text, x + 2 * r + 4, y + 0.5);
  c.beginPath(); c.arc(x + r, y, r, 0, 7); c.fill();
  c.font = `700 ${Math.round(small * 0.75)}px sans`; c.textAlign = "center";
  c.fillStyle = w.by.color; c.fillText(w.by.name.slice(0, 1).toUpperCase(), x + r, y + 0.5);
}
const said = (g, l) => { const text = spelled(g, l), back = turned(text); return g.words.some((w) => w.text === back) ? back : text; }; // (a word from its end: the right way round)
function draw(c, g) {
  for (const w of g.words) { // one that has just been found
    const k = (g.now - w.at) / 400;
    if (w.by && k >= 0 && k < 1) marker(c, g, w, w.by.color, Math.round(45 * (1 - k)), 30 + 16 * Math.sin(k * Math.PI));
  }
  for (const o of g.gone ?? []) { const k = (g.now - o.at) / 400; if (k >= 0 && k < 1) marker(c, g, o, o.color, Math.round(50 * (1 - k))); }
  if (g.hint >= 0) g.hinted ??= g.now;
  if (g.hint >= 0 && g.now - g.hinted < 900 && g.now >= g.hinted) { const [x, y] = middle(g, g.hint), k = (g.now - g.hinted) / 900; c.strokeStyle = `#d99a00/${Math.round(100 * (1 - k))}`; c.lineWidth = 3; c.beginPath(); c.arc(x, y, 16 + 26 * k, 0, 7); c.stroke(); }
  if (g.phase !== "play") return;
  for (const p of g.players) {
    if (!(p.from >= 0) || p.away) continue;
    const l = p.down ? line(g, p.from, p.at.x, p.at.y) : { from: p.from, to: p.from, n: 0, step: 1 }, [x, y] = middle(g, l.from);
    marker(c, g, l, p.color, 58);
    c.strokeStyle = p.color; c.lineWidth = 3; c.beginPath(); c.arc(x, y, 15, 0, 7); c.stroke();
    c.fillStyle = INK; c.font = "600 20px sans"; c.textAlign = "center"; c.textBaseline = "middle";
    for (let k = 0; k <= l.n; k++) { const i = l.from + k * l.step, [a, b] = middle(g, i); c.fillText(g.letters[i], a, b + 0.5); } // (not under the marker)
    if (!l.n) continue;
    // What they have so far, over the hand: a finger covers it.
    const text = said(g, l), [bx, by] = middle(g, l.to);
    c.font = "700 16px sans";
    const wide = c.measureText(text).width + 22, tx = clamp(bx, wide / 2 + 4, g.w - wide / 2 - 4), ty = by < 64 ? by + 50 : by - 44;
    c.fillStyle = p.color; c.beginPath(); c.roundRect(tx - wide / 2, ty - 14, wide, 28, 14); c.fill();
    c.fillStyle = p.ink; c.fillText(text, tx, ty + 0.5);
  }
}

export default function WordSearch({ settings }) {
  const game = useGame({
    players: [1, 8],
    open: true,
    // As many letters as there is room for a finger.
    field: (w, h) => {
      const wide = w > h * 1.15, fit = (room, most) => clamp(Math.floor((room - 24 - 2 * PAD) / 37), 7, most);
      return wide ? [fit(w - SIDE, 18) * CELL + 2 * PAD + SIDE, fit(h, 15) * CELL + 2 * PAD] : [fit(w, 16) * CELL + 2 * PAD, fit(h - UNDER, 18) * CELL + 2 * PAD + UNDER];
    },
    start: (g) => start(g, settings.about, settings.ways),
    press, release,
    way(g, p, x, y) { p.at.x = clamp((Math.floor((p.at.x - PAD) / CELL) + 0.5 + x) * CELL + PAD, PAD + CELL / 2, PAD + (g.cols - 0.5) * CELL); p.at.y = clamp((Math.floor((p.at.y - PAD) / CELL) + 0.5 + y) * CELL + PAD, PAD + CELL / 2, PAD + (g.rows - 0.5) * CELL); },
    bot: think,
  });
  const left = game.phase === "play" && game.players.some((p) => !p.away) ? game.words.filter((w) => !w.by).length : 0;
  useEffect(() => { // (not with g.later: as long as something waits there, nothing is kept)
    const id = left && setTimeout(() => help(game), HELP);
    return () => { if (id) clearTimeout(id); };
  }, [left, game.round]);
  return <Game of={game} how="Draw a line from the first letter of a word to its last." back={paper} draw={draw} />;
}
