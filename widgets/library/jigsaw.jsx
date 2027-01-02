export const widget = {
  name: "Jigsaw",
  about: "Put a picture together, everybody at the same time. It stays until it is done. For one to eight.",
  icon: "puzzle",
  kind: "Games",
  size: [780, 600],
  accent: "#8fd0ff",
  settings: {
    picture: { label: "Picture", type: "choice", options: ["Another each time", "Balloons", "Harbour", "Garden", "Dusk", "Reef"], value: "Another each time" },
    pieces: { label: "Pieces", type: "choice", options: ["As it fits", "24", "48", "96"], value: "As it fits" },
    hint: { label: "Show the picture faintly on the table", value: true },
  },
  sample: { players: [{ name: "Ana", color: "#ff9429" }, { name: "Kim", color: "#4299ff" }, { name: "Robin", color: "#4dd173" }], run: 9 },
};

const W = 480, H = 360;                                              // a picture, in the units of the field
const SIZES = { 24: [6, 4], 48: [8, 6], 96: [12, 8] };
const clamp = (v, low, high) => Math.min(Math.max(v, low), high);
const clock = (s) => (s < 60 ? `${Math.round(s)} seconds` : `${Math.round(s / 60)} minutes`);
const random = (k) => (a = 1, b) => { k = (k * 48271) % 2147483647; const v = k / 2147483647; return b === undefined ? v * a : a + v * (b - a); };

/* ---- the pictures: shapes that know how far they reach, so that a piece only draws what is on it ---- */

const r1 = (n) => Math.round(n * 10) / 10;
function picture(seed, make) {
  const all = [], rnd = random(seed), put = (fill, d, box, line = 0) => all.push({ fill, d, line, box: [box[0] - line, box[1] - line, box[2] + line, box[3] + line] });
  const around = (pts) => [Math.min(...pts.map((p) => p[0])), Math.min(...pts.map((p) => p[1])), Math.max(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[1]))];
  const through = (pts) => { // a soft line through them
    let d = `M${r1(pts[0][0])} ${r1(pts[0][1])}`;
    for (let i = 0; i < pts.length - 1; i++) {
      const [a, b, c, e] = [pts[Math.max(i - 1, 0)], pts[i], pts[i + 1], pts[Math.min(i + 2, pts.length - 1)]];
      d += `C${r1(b[0] + (c[0] - a[0]) / 6)} ${r1(b[1] + (c[1] - a[1]) / 6)} ${r1(c[0] - (e[0] - b[0]) / 6)} ${r1(c[1] - (e[1] - b[1]) / 6)} ${r1(c[0])} ${r1(c[1])}`;
    }
    return d;
  };
  const t = {
    rnd, pick: (list) => list[Math.floor(rnd() * list.length)],
    poly: (fill, ...pts) => put(fill, "M" + pts.map(([x, y]) => `${r1(x)} ${r1(y)}`).join("L") + "Z", around(pts)),
    rect: (fill, x, y, w, h) => t.poly(fill, [x, y], [x + w, y], [x + w, y + h], [x, y + h]),
    oval(fill, x, y, a, b = a, line = 0) {
      const k = 0.5523, p = (...n) => n.map(r1).join(" ");
      put(fill, `M${p(x - a, y)}C${p(x - a, y - b * k, x - a * k, y - b, x, y - b)}C${p(x + a * k, y - b, x + a, y - b * k, x + a, y)}C${p(x + a, y + b * k, x + a * k, y + b, x, y + b)}C${p(x - a * k, y + b, x - a, y + b * k, x - a, y)}Z`, [x - a, y - b, x + a, y + b], line);
    },
    line: (color, wide, ...pts) => put(color, through(pts), around(pts).map((v, i) => v + (i < 2 ? -3 : 3)), wide),
    blob: (fill, ...pts) => put(fill, through([...pts, pts[0]]) + "Z", around(pts).map((v, i) => v + (i < 2 ? -6 : 6))),
    ground: (fill, ...pts) => put(fill, through(pts) + `L${W} ${H}L0 ${H}Z`, [0, Math.min(...pts.map((p) => p[1])) - 4, W, H]), // everything under a line
    path: (fill, d, ...box) => put(fill, d, box),
  };
  make(t, rnd);
  return all;
}

function cloud(t, x, y, s, color = "#ffffff/85") {
  for (const [a, b, r] of [[-22, 3, 11], [-8, -4, 15], [10, -7, 17], [25, 2, 12]]) t.oval(color, x + a * s, y + b * s, r * s, r * s * 0.8);
  t.oval(color, x, y + 7 * s, 34 * s, 8 * s);
}
function gull(t, x, y, s, color) { t.line(color, 1.6, [x - 9 * s, y - 3 * s], [x - 4 * s, y - 5 * s], [x, y], [x + 4 * s, y - 5 * s], [x + 9 * s, y - 3 * s]); }

const PICTURES = {
  Balloons: picture(7, (t, rnd) => {
    t.rect(["#4f9fe0", "#d6edf5"], 0, 0, W, 262);
    t.oval("#fff3c4/40", 92, 62, 46); t.oval("#fff0b0/70", 92, 62, 32); t.oval("#ffe27a", 92, 62, 22);
    cloud(t, 196, 46, 0.9); cloud(t, 420, 104, 1.1, "#ffffff/75"); cloud(t, 40, 158, 0.8, "#ffffff/70"); cloud(t, 300, 168, 0.7, "#ffffff/60");
    t.ground("#8fb7cf", [0, 232], [60, 214], [130, 228], [210, 205], [290, 226], [380, 208], [480, 226]);
    t.ground("#6fa58f", [0, 246], [80, 236], [170, 244], [260, 232], [350, 245], [480, 236]);
    // The fields, smaller the further away they are.
    const colors = ["#8fbf4d", "#d9c24a", "#5f9e45", "#e3a548", "#a9cc62", "#9b7fc4", "#6fae58", "#c9d468", "#c98a4b", "#4f8f4c"], deep = [250, 264, 284, 314, 360];
    for (let j = 0; j < 4; j++) {
      const n = 11 - j * 2, at = (i, y) => 240 + (i - n / 2) * (92 + j * 22) * (0.52 + (y - 250) / 130);
      let last = -1;
      for (let i = -2; i < n + 2; i++) {
        let k; do k = Math.floor(rnd() * colors.length); while (k === last);
        last = k;
        const p = [[at(i, deep[j]), deep[j]], [at(i + 1, deep[j]), deep[j]], [at(i + 1, deep[j + 1]), deep[j + 1]], [at(i, deep[j + 1]), deep[j + 1]]];
        if (p[2][0] < 0 || p[3][0] > W) continue;
        t.poly(colors[k], ...p);
        if (k % 2) for (let s = 1; s < 5; s++) t.line("#3c4a1e/22", 1, [p[0][0] + ((p[1][0] - p[0][0]) * s) / 5, deep[j]], [p[3][0] + ((p[2][0] - p[3][0]) * s) / 5, deep[j + 1]]);
      }
      t.line("#49692f/60", 1.4, [0, deep[j + 1]], [240, deep[j + 1]], [480, deep[j + 1]]);
    }
    t.blob("#79bfe6", [196, 250], [206, 250], [222, 266], [214, 284], [262, 312], [256, 340], [300, 362], [236, 362], [214, 336], [222, 312], [184, 286], [204, 266]);
    t.line("#d8f0fb", 1.5, [206, 262], [209, 272], [198, 286], [236, 312], [234, 334], [262, 356]);
    for (let i = 0; i < 46; i++) { const y = 252 + rnd() * rnd() * 100, x = rnd(W), s = 1.6 + (y - 250) * 0.055; if (x > 180 && x < 290) continue; t.oval("#2c5f34", x, y, s * 1.1, s * 1.3); t.oval("#4b8a46", x - s * 0.3, y - s * 0.4, s * 0.6, s * 0.7); }
    for (const [x, y, s, c] of [[64, 292, 1, "#c8503c"], [90, 298, 0.8, "#b5452f"], [398, 276, 0.8, "#c8503c"], [350, 336, 1.5, "#a93f30"], [420, 286, 0.7, "#d06a40"]]) {
      t.rect("#f5ead2", x, y, 20 * s, 12 * s); t.poly(c, [x - 2 * s, y], [x + 4 * s, y - 9 * s], [x + 16 * s, y - 9 * s], [x + 22 * s, y]); t.rect("#5b4a3c", x + 8 * s, y + 4 * s, 4 * s, 8 * s); t.rect("#7fb6d6", x + 2.5 * s, y + 3.5 * s, 3 * s, 3.5 * s); t.rect("#7fb6d6", x + 14.5 * s, y + 3.5 * s, 3 * s, 3.5 * s);
    }
    const balloon = (x, y, r, a, b, band) => {
      const body = (f) => `M${r1(x - f * r)} ${r1(y)}C${r1(x - f * r)} ${r1(y - 1.34 * r)} ${r1(x + f * r)} ${r1(y - 1.34 * r)} ${r1(x + f * r)} ${r1(y)}C${r1(x + f * r)} ${r1(y + 0.62 * r)} ${r1(x + f * 0.42 * r)} ${r1(y + 0.95 * r)} ${r1(x + f * 0.24 * r)} ${r1(y + 1.4 * r)}L${r1(x - f * 0.24 * r)} ${r1(y + 1.4 * r)}C${r1(x - f * 0.42 * r)} ${r1(y + 0.95 * r)} ${r1(x - f * r)} ${r1(y + 0.62 * r)} ${r1(x - f * r)} ${r1(y)}Z`, box = [x - r, y - r, x + r, y + 1.4 * r];
      t.line("#4a3a2c", r * 0.03 + 0.4, [x - r * 0.22, y + r * 1.4], [x - r * 0.15, y + r * 1.75]); t.line("#4a3a2c", r * 0.03 + 0.4, [x + r * 0.22, y + r * 1.4], [x + r * 0.15, y + r * 1.75]);
      t.rect("#9a6a3c", x - r * 0.18, y + r * 1.72, r * 0.36, r * 0.27); t.rect("#c38f56", x - r * 0.2, y + r * 1.7, r * 0.4, r * 0.08);
      [1, 0.8, 0.5, 0.17].forEach((f, i) => t.path(i % 2 ? b : a, body(f), ...box));
      if (band) for (let i = -4; i < 4; i++) { const u = (i + 0.5) / 4, w = r / 4, yy = y + r * 0.12; t.poly(band, [x + u * r * 0.98 - w * 0.48, yy], [x + u * r * 0.98, yy - w * 0.7], [x + u * r * 0.98 + w * 0.48, yy], [x + u * r * 0.98, yy + w * 0.7]); }
      t.path("#ffffff/16", `M${r1(x - r * 0.72)} ${r1(y)}C${r1(x - r * 0.7)} ${r1(y - r * 0.62)} ${r1(x - r * 0.4)} ${r1(y - r * 0.84)} ${r1(x - r * 0.1)} ${r1(y - r * 0.9)}C${r1(x - r * 0.36)} ${r1(y - r * 0.6)} ${r1(x - r * 0.46)} ${r1(y - r * 0.3)} ${r1(x - r * 0.46)} ${r1(y + r * 0.1)}Z`, ...box);
    };
    balloon(262, 92, 11, "#f2f2ee", "#d8574b"); balloon(136, 128, 15, "#7d5bb5", "#f3d25a"); balloon(446, 48, 17, "#2c9c8f", "#f5f0dc");
    balloon(366, 96, 42, "#e2483d", "#fbe9c6", "#2f6fb2"); balloon(206, 128, 36, "#f2b233", "#2f7fc4", "#ffffff"); balloon(66, 196, 24, "#e0609a", "#fbe3ee"); balloon(316, 196, 19, "#4aa85a", "#f6e36a"); balloon(440, 190, 26, "#3d66b8", "#f08a3c");
  }),

  Harbour: picture(21, (t, rnd) => {
    t.rect(["#6db6df", "#fdebcf"], 0, 0, W, 226);
    cloud(t, 86, 42, 1.1, "#ffffff/80"); cloud(t, 268, 30, 0.8, "#ffffff/75"); cloud(t, 372, 62, 1, "#fff6e6/80");
    t.ground("#8db58a", [0, 124], [70, 92], [150, 108], [230, 78], [310, 104], [400, 84], [480, 116]);
    t.ground("#72a077", [0, 150], [90, 126], [180, 140], [280, 118], [380, 138], [480, 130]);
    for (let i = 0; i < 26; i++) { const x = rnd(W), y = 116 + rnd(26); t.oval(t.pick(["#4f8158", "#5d9163", "#457550"]), x, y, 6 + rnd(4), 7 + rnd(5)); }
    const walls = ["#e9a13b", "#d8604a", "#f0dcb4", "#4f9aa8", "#e58aa0", "#7fae63", "#f3c85a", "#5e7fc0", "#f4efe2", "#c9774a", "#8e6fb0", "#e9a13b"], roofs = ["#8f3f33", "#5b4a52", "#a5523c", "#6b5a4a"];
    const houses = [];
    for (let x = -6, i = 0; x < 410; i++) { const w = 30 + rnd(17), h = 62 + rnd(54); houses.push([x, w, h, walls[i % walls.length], roofs[i % roofs.length], i]); x += w; }
    for (const [x, w, h, wall, roof, i] of houses) {
      const y = 224 - h;
      if (i % 3 === 0) t.poly(roof, [x - 2, y], [x + w / 2, y - 17], [x + w + 2, y]);
      else if (i % 3 === 1) t.poly(roof, [x - 1, y], [x + 5, y - 13], [x + w - 5, y - 13], [x + w + 1, y]);
      else { t.rect(wall, x + w * 0.2, y - 11, w * 0.6, 12); t.poly(roof, [x + w * 0.14, y - 11], [x + w / 2, y - 21], [x + w * 0.86, y - 11]); t.oval("#4a5b6b", x + w / 2, y - 4, 3.4); }
      if (i % 2) { t.rect("#6b5248", x + w * 0.68, y - 24, 5, 14); t.rect("#8b6a5c", x + w * 0.68 - 1, y - 26, 7, 3); }
      t.rect(wall, x, y, w, h);
      t.rect("#000000/14", x + w - 3, y, 3, h); t.rect("#ffffff/35", x, y, w, 2.5);
      const cols = w > 38 ? 3 : 2, rows = Math.floor((h - 30) / 20), shutter = t.pick(["#2f6b5c", "#39598f", "#8a3b35", "#f7f2e6"]);
      for (let b = 0; b < rows; b++) for (let a = 0; a < cols; a++) {
        const wx = x + (w * (a + 0.5)) / cols - 3.5, wy = y + 8 + b * 20;
        t.rect(shutter, wx - 2.6, wy, 12.2, 11); t.rect("#f9f6ec", wx - 0.6, wy - 0.6, 8.2, 12.2); t.rect(rnd() < 0.2 ? "#ffe08a" : "#47647c", wx + 0.5, wy + 0.5, 6, 10);
        if (rnd() < 0.3) { t.rect("#7a4a34", wx - 2, wy + 11.6, 11, 2.4); for (let k = 0; k < 4; k++) t.oval(t.pick(["#e2483d", "#f08ab0", "#f6d24a"]), wx - 0.6 + k * 2.8, wy + 10.8, 1.7); }
      }
      t.rect(t.pick(["#7b3f2e", "#2f5d73", "#3f6b45", "#5b4034"]), x + w * 0.16, 204, 9, 20); t.oval("#f3d48a", x + w * 0.16 + 7, 214, 0.9);
      if (w > 34) { const s = ["#d8483d", "#2f7fa8", "#3f9a62"][i % 3], ax = x + w * 0.45, aw = w * 0.5; t.rect("#3d5261", ax + 1, 207, aw - 2, 12); for (let k = 0; k < 6; k++) t.poly(k % 2 ? "#fbf6ea" : s, [ax + (aw * k) / 6, 200], [ax + (aw * (k + 1)) / 6, 200], [ax + (aw * (k + 1)) / 6 - 1, 207], [ax + (aw * k) / 6 - 1, 207]); }
    }
    // The lighthouse on its rock.
    t.blob("#7b746b", [404, 226], [414, 204], [436, 196], [466, 200], [486, 214], [486, 246], [404, 246]); t.blob("#938b80", [420, 214], [436, 203], [456, 206], [450, 220], [430, 224]);
    t.poly("#f6f1e6", [430, 206], [436, 92], [458, 92], [464, 206]);
    for (const y of [108, 140, 172]) { const a = (y - 92) / 19, b = (y + 16 - 92) / 19; t.poly("#d8483d", [436 - a, y], [458 + a, y], [458 + b, y + 16], [436 - b, y + 16]); }
    t.rect("#3b4a57", 432, 88, 30, 5); t.rect("#ffe48a", 438, 72, 18, 16); t.line("#3b4a57", 1.4, [438, 72], [438, 88]); t.line("#3b4a57", 1.4, [447, 72], [447, 88]); t.line("#3b4a57", 1.4, [456, 72], [456, 88]);
    t.poly("#b83c33", [435, 72], [447, 58], [459, 72]); t.oval("#b83c33", 447, 57, 2.4); t.rect("#4a5b6b", 444, 192, 7, 13);
    // The quay and the water.
    t.rect("#b7a88f", 0, 222, 410, 7); t.rect("#8d806c", 0, 229, 410, 17);
    for (let i = 0; i < 44; i++) { const x = (i % 22) * 19 + (i > 21 ? 9 : 0), y = i > 21 ? 238 : 230; t.rect(t.pick(["#9c8f7a", "#7f735f", "#a79a84"]), x, y, 17, 7); }
    t.rect(["#3f93b5", "#174c6e"], 0, 245, W, 115);
    for (const [x, w, h, wall] of houses) for (let k = 0; k < 4; k++) t.oval(wall + `/${34 - k * 7}`, x + w / 2 + (k % 2 ? 2 : -2), 252 + k * (h / 15), w * (0.44 - k * 0.05), 2.4);
    for (let k = 0; k < 7; k++) t.oval(k % 2 ? "#d8483d/40" : "#f6f1e6/45", 447 + (k % 3) - 1, 252 + k * 7, 13 - k, 2.4);
    for (let i = 0; i < 80; i++) { const y = 252 + rnd(106), s = 4 + (y - 246) * 0.12, x = rnd(W); t.line(t.pick(["#bfe6f2/55", "#8fcbe0/60", "#0f3d5a/50"]), 1 + (y - 246) * 0.008, [x - s, y], [x - s / 3, y - 1.4], [x + s / 3, y + 1.2], [x + s, y]); }
    const sailing = (x, y, s, hull, stripe, sail, flag) => {
      t.oval("#0d3550/45", x, y + 9 * s, 30 * s, 4 * s);
      t.line("#6b4a30", 1.8 * s, [x, y - 2 * s], [x, y - 58 * s]);
      t.poly(sail, [x + 2 * s, y - 55 * s], [x + 2 * s, y - 8 * s], [x + 27 * s, y - 8 * s]); t.poly("#ffffff/30", [x + 2 * s, y - 55 * s], [x + 2 * s, y - 8 * s], [x + 9 * s, y - 8 * s]); t.poly("#f8f3e6", [x - 2 * s, y - 50 * s], [x - 2 * s, y - 8 * s], [x - 20 * s, y - 8 * s]);
      t.line("#000000/25", 0.9 * s, [x + 2 * s, y - 30 * s], [x + 15 * s, y - 30 * s]);
      t.poly(flag, [x, y - 58 * s], [x - 11 * s, y - 55 * s], [x, y - 52 * s]);
      t.poly(hull, [x - 28 * s, y - 4 * s], [x + 31 * s, y - 4 * s], [x + 21 * s, y + 9 * s], [x - 20 * s, y + 9 * s]); t.poly(stripe, [x - 27 * s, y - 2 * s], [x + 30 * s, y - 2 * s], [x + 28 * s, y + 1 * s], [x - 25 * s, y + 1 * s]);
    };
    sailing(100, 290, 0.95, "#c8453a", "#fbf3e0", "#f3b640", "#2f6fb2"); sailing(300, 276, 0.72, "#2f6b9a", "#f6d565", "#e9667a", "#f6d565"); sailing(214, 330, 1.25, "#f4ede0", "#2c7f78", "#3f9c94", "#d8483d");
    // A boat that fishes, and a small one.
    t.oval("#0d3550/45", 396, 330, 48, 5); t.poly("#2f7d5b", [346, 306], [448, 302], [434, 330], [360, 330]); t.poly("#f6efdc", [347, 308], [447, 304.5], [445, 309], [349, 312.5]); t.rect("#f6efdc", 388, 282, 30, 23); t.rect("#c8453a", 385, 277, 36, 6); t.rect("#4b6c86", 392, 287, 9, 9); t.rect("#4b6c86", 405, 287, 9, 9);
    t.line("#5b4034", 2, [374, 306], [374, 262]); t.line("#5b4034", 1.2, [374, 264], [350, 300]); t.line("#5b4034", 1.2, [374, 264], [388, 280]); t.rect("#e9a13b", 424, 292, 10, 10); t.rect("#d8604a", 434, 294, 8, 8);
    for (let k = 0; k < 4; k++) t.oval("#f08a3c", 360 + k * 7, 312 + (k % 2) * 2, 2.6);
    t.poly("#a5683c", [18, 334], [72, 330], [64, 346], [28, 347]); t.poly("#d19a63", [18, 334], [72, 330], [70, 335], [20, 338.5]); t.line("#e9cfa0", 2, [40, 334], [10, 350]);
    for (const [x, y, s] of [[166, 74, 1], [188, 62, 0.8], [330, 36, 0.9], [34, 84, 0.8], [392, 108, 0.7]]) gull(t, x, y, s, "#ffffff");
  }),

  Garden: picture(5, (t, rnd) => {
    t.rect(["#7cc3ea", "#e4f3ee"], 0, 0, W, 190);
    cloud(t, 250, 36, 1); cloud(t, 372, 66, 0.7, "#ffffff/70"); t.oval("#ffe88a", 330, 32, 15); t.oval("#fff0b4/40", 330, 32, 24);
    t.ground("#93c28a", [0, 142], [110, 122], [220, 138], [330, 120], [480, 136]);
    for (let i = 0; i < 20; i++) t.oval(t.pick(["#4f8f55", "#5fa162", "#427f4b"]), i * 26 - 4 + rnd(10), 150 + rnd(10), 19 + rnd(6), 19 + rnd(8));
    // The shed.
    t.rect("#b5613f", 352, 92, 96, 92); for (let k = 0; k < 7; k++) t.line("#8f4730", 1.2, [352, 104 + k * 12], [400, 104 + k * 12], [448, 104 + k * 12]);
    t.poly("#54616f", [340, 96], [368, 54], [432, 54], [460, 96]); for (let k = 0; k < 4; k++) t.line("#3f4a57", 1.2, [343 + k * 7, 92 - k * 10], [400, 92 - k * 10], [457 - k * 7, 92 - k * 10]);
    t.rect("#f2e7cf", 362, 110, 32, 30); t.rect("#8ecbe0", 365, 113, 12, 11); t.rect("#8ecbe0", 379, 113, 12, 11); t.rect("#6fb2cc", 365, 126, 12, 11); t.rect("#6fb2cc", 379, 126, 12, 11); t.rect("#3f7f5c", 408, 118, 28, 66); t.rect("#4f956e", 412, 123, 20, 24); t.rect("#4f956e", 412, 152, 20, 26); t.oval("#f3d48a", 431, 152, 1.8);
    t.rect("#7a4a34", 360, 140, 36, 6); for (let k = 0; k < 9; k++) t.oval(t.pick(["#e2483d", "#f08ab0", "#f6d24a", "#ffffff"]), 363 + k * 3.8, 138 - (k % 2) * 3, 2.9);
    // The tree, with apples and a bird house.
    t.path("#7b5236", "M78 220C84 176 82 150 72 120L82 116C88 130 90 134 93 138C96 126 100 116 108 106L117 111C106 130 104 168 114 220Z", 66, 100, 120, 222);
    for (let i = 0; i < 30; i++) { const a = rnd(6.28), d = Math.sqrt(rnd()) * 62; t.oval(t.pick(["#3f8a47", "#57a352", "#6bb75c", "#347a42"]), 95 + Math.cos(a) * d * 1.15, 74 + Math.sin(a) * d * 0.85, 17 + rnd(7), 15 + rnd(6)); }
    for (let i = 0; i < 17; i++) { const a = i * 2.4, d = 12 + i * 2.7, x = 95 + Math.cos(a) * d, y = 74 + Math.sin(a) * d * 0.8; t.oval("#d8352f", x, y, 4.4, 4.2); t.oval("#ff9a86", x - 1.3, y - 1.4, 1.2); t.line("#4a3524", 0.9, [x, y - 4], [x + 1, y - 6.5]); }
    t.rect("#e9b04a", 122, 128, 18, 20); t.poly("#a53f35", [118, 129], [131, 116], [144, 129]); t.oval("#4a3524", 131, 138, 3.6); t.line("#7b5236", 2.4, [131, 148], [131, 200]);
    // Fence, lawn, path.
    t.rect(["#8fcf63", "#5da34a"], 0, 184, W, 176);
    for (let x = -4; x < 350; x += 13) { if (x > 196 && x < 262) continue; t.poly("#fbf8ef", [x, 200], [x, 168], [x + 4, 162], [x + 8, 168], [x + 8, 200]); t.line("#cfc8b6", 0.8, [x + 8, 168], [x + 8, 200]); }
    for (const y of [174, 188]) { t.rect("#f0ebdc", 0, y, 198, 4.5); t.rect("#f0ebdc", 269, y, 79, 4.5); }
    t.path(["#ead9b2", "#d3b884"], "M205 186L230 186C236 220 306 236 292 276C282 306 214 320 220 360L330 360C330 330 372 306 366 262C358 222 262 216 262 186Z", 200, 186, 370, 360);
    t.path(["#ead9b2", "#d8bf8e"], "M204 184L234 184C230 214 322 226 318 268C314 308 240 318 246 360L160 360C158 312 250 300 250 268C250 240 196 226 204 184Z", 156, 184, 322, 360);
    for (let i = 0; i < 46; i++) { const y = 200 + rnd(158), x = 190 + rnd(150); t.oval(t.pick(["#c4a878", "#f3e6c8", "#b79a68"]), x, y, 1.6 + rnd(3), 1.1 + rnd(1.5)); }
    for (let i = 0; i < 70; i++) { const x = rnd(W), y = 206 + rnd(150); if (x > 150 && x < 375) continue; t.line(t.pick(["#3f8a3c", "#a6dd78"]), 1.2, [x, y], [x + 1, y - 6], [x + 3, y - 9]); }
    // The pond.
    t.oval("#a39a89", 408, 232, 58, 22); t.oval(["#5bb3d6", "#2f7fa8"], 408, 231, 52, 18); for (const [x, y] of [[384, 226], [420, 238], [436, 226]]) { t.oval("#3f9a5a", x, y, 9, 3.6); t.oval("#f6b3cf", x + 1, y - 2.4, 3.4, 2.6); t.oval("#ffffff", x + 1, y - 3, 1.5); }
    t.line("#d8f2fb", 1.3, [396, 236], [404, 234.5], [412, 236]); t.oval("#f0e6d2", 404, 218, 9, 5); t.oval("#f0e6d2", 396, 211, 4); t.poly("#f08a3c", [392.5, 210], [387, 212], [392.5, 213]); t.oval("#26303a", 395, 210, 0.8); t.poly("#d9cbb0", [405, 215], [415, 213], [411, 220]);
    // Beds with flowers: each bed has its own.
    const stem = (x, y, h, c = "#2f7a3a") => t.line(c, 1.8, [x, y], [x + 1, y - h / 2], [x, y - h]);
    t.blob("#6f4a33", [-8, 246], [60, 236], [140, 246], [158, 262], [130, 284], [60, 290], [-8, 284]); t.blob("#6f4a33", [-8, 312], [70, 304], [150, 316], [156, 344], [120, 366], [-8, 366]); t.blob("#6f4a33", [366, 282], [420, 270], [488, 276], [488, 366], [352, 366], [346, 320]);
    for (let i = 0; i < 7; i++) { const x = 10 + i * 21, y = 274 - (i % 2) * 8; stem(x, y, 52); t.oval("#3f8f45", x + 6, y - 22, 6, 2.8); t.oval("#3f8f45", x - 6, y - 30, 6, 2.8); for (let k = 0; k < 10; k++) t.oval("#f8b91e", x + Math.cos(k * 0.628) * 7.6, y - 54 + Math.sin(k * 0.628) * 7.6, 3.6); t.oval("#6b4023", x, y - 54, 5.4); t.oval("#8a5a34", x - 1, y - 55, 2.4); }
    for (let i = 0; i < 12; i++) { const x = 4 + i * 12.6, y = 292 - (i % 3) * 3, c = ["#e2483d", "#f6a6c4", "#f9d84a", "#b05ac2"][i % 4]; stem(x, y, 15); t.path(c, `M${x - 5} ${y - 24}L${x - 2} ${y - 20}L${x} ${y - 25}L${x + 2} ${y - 20}L${x + 5} ${y - 24}C${x + 6} ${y - 12} ${x - 6} ${y - 12} ${x - 5} ${y - 24}Z`, x - 6, y - 25, x + 6, y - 12); }
    for (let i = 0; i < 26; i++) { const x = 2 + (i % 13) * 11.6 + (i > 12 ? 5 : 0), y = i > 12 ? 356 : 334; stem(x, y, 13); for (let k = 0; k < 6; k++) t.oval("#ffffff", x + Math.cos(k * 1.047) * 3.6, y - 15 + Math.sin(k * 1.047) * 3.6, 2.1); t.oval("#f6c12e", x, y - 15, 2); }
    for (let i = 0; i < 13; i++) { const x = 372 + i * 8.8, y = 304 - (i % 2) * 5; t.line("#4f8a5a", 1.3, [x, y], [x + 1, y - 26]); for (let k = 0; k < 6; k++) t.oval(k % 2 ? "#8a63c9" : "#a680e0", x + 1 + (k % 2 ? 1.6 : -1.4), y - 13 - k * 3.2, 2.5, 2.1); }
    for (let i = 0; i < 17; i++) { const x = 360 + (i % 9) * 14.4 + (i > 8 ? 7 : 0), y = i > 8 ? 352 : 330; stem(x, y, 13); t.oval("#e5392f", x - 3, y - 15, 4.4, 4); t.oval("#f0554a", x + 3, y - 15, 4.4, 4); t.oval("#c92a24", x, y - 12.6, 4, 3); t.oval("#2b1a1a", x, y - 14.6, 1.6); }
    // What flies, and a can.
    for (const [x, y, c] of [[178, 232, "#f08a3c"], [322, 196, "#4f86d8"], [286, 148, "#f6d24a"]]) { t.oval(c, x - 5, y - 3, 5, 4.2); t.oval(c, x + 5, y - 3, 5, 4.2); t.oval(c, x - 4, y + 3.4, 3.4, 3); t.oval(c, x + 4, y + 3.4, 3.4, 3); t.line("#2b2a30", 1.6, [x, y - 5], [x, y + 6]); t.oval("#ffffff/80", x - 6, y - 3.6, 1.4); t.oval("#ffffff/80", x + 6, y - 3.6, 1.4); }
    t.rect("#4f7fb0", 176, 322, 28, 24); t.oval("#6b9acb", 190, 322, 14, 4); t.line("#4f7fb0", 4, [203, 340], [214, 326], [222, 318]); t.oval("#4f7fb0", 223, 316.5, 4.6, 3); t.line("#3b6490", 3, [178, 326], [164, 326], [166, 342], [177, 342]);
  }),

  Dusk: picture(13, (t, rnd) => {
    t.rect(["#1d2358", "#6a3f86"], 0, 0, W, 96); t.rect(["#6a3f86", "#e0687a"], 0, 95, W, 62); t.rect(["#e0687a", "#ffc46b"], 0, 156, W, 62);
    for (let i = 0; i < 60; i++) { const y = rnd() * rnd() * 110; t.oval(`#ffffff/${Math.round(90 - y * 0.6)}`, rnd(W), y, 0.6 + rnd(0.9)); }
    t.path("#f8efd2", "M102 35C76 35 72 70 98 70C106 70 112 66 114 61C98 64 88 48 102 35Z", 76, 34, 115, 71);
    t.oval("#ffd98a/25", 300, 206, 74); t.oval("#ffe2a0/35", 300, 206, 52); t.oval("#fff0c0", 300, 206, 33);
    for (const [x, y, w, c] of [[190, 104, 86, "#f2899a"], [250, 116, 110, "#ffb27a"], [392, 92, 84, "#d9708f"], [420, 132, 70, "#ffc98a"], [64, 130, 74, "#c75f8c"], [130, 152, 92, "#ff9f7a"], [356, 160, 60, "#ffe0a0"], [22, 96, 48, "#8f4f93"]]) t.blob(c + "/80", [x - w / 2, y + 2], [x - w / 4, y - 5], [x, y - 3], [x + w / 4, y - 7], [x + w / 2, y + 1], [x + w / 4, y + 4], [x - w / 5, y + 5]);
    const ridge = (color, high, low, n) => { const pts = []; for (let i = 0; i <= n; i++) pts.push([(W * i) / n, (i % 2 ? high : low) + rnd(-9, 9)]); t.poly(color, [0, 250], ...pts, [W, 250]); return pts; };
    const far = ridge("#a25a92", 150, 190, 11); for (let i = 1; i < 11; i += 2) { const [x, y] = far[i]; t.poly("#f3c3c8/75", [x, y], [x - 11, y + 12], [x - 4, y + 9], [x + 1, y + 15], [x + 6, y + 9], [x + 12, y + 13]); }
    ridge("#74417f", 178, 206, 8); ridge("#4d2f68", 200, 222, 13);
    for (let i = 0; i < 64; i++) { const x = i * 7.7, h = 9 + rnd(10); t.poly("#33234f", [x - 5, 234], [x, 232 - h], [x + 5, 234]); }
    // The lake, with the sun and the hills in it.
    t.rect(["#c9607f", "#2a2358"], 0, 231, W, 129);
    for (let i = 0; i < 64; i++) { const x = i * 7.7, h = 6 + rnd(8); t.poly("#3a2858/70", [x - 5, 231], [x, 233 + h], [x + 5, 231]); }
    for (let k = 0; k < 15; k++) { const y = 236 + k * 6.6; t.oval(k % 2 ? "#ffd98a/75" : "#ffb870/70", 300 + Math.sin(k * 2.3) * 7, y, 30 - k * 1.1 + Math.cos(k * 3) * 6, 2); }
    for (let i = 0; i < 70; i++) { const x = rnd(W), y = 240 + rnd(104), s = 6 + (y - 236) * 0.14; t.line(t.pick(["#f2a0a6/45", "#1f1b4a/50", "#8f5aa8/55"]), 1.3, [x - s, y], [x, y - 1], [x + s, y]); }
    for (let k = 0; k < 4; k++) t.oval("#f8efd2/50", 92 + Math.sin(k * 2) * 4, 258 + k * 8, 13 - k * 2, 1.6);
    // The jetty with a canoe.
    t.poly("#2b1d33", [196, 318], [352, 292], [360, 297], [210, 327]); for (let k = 0; k < 11; k++) t.line("#6a4a58", 1.2, [202 + k * 14, 318 - k * 2.3], [212 + k * 14, 323.4 - k * 2.5]); for (const [x, y] of [[226, 320], [268, 312], [310, 305], [348, 297]]) t.rect("#1d1428", x, y, 4, 19);
    t.path("#d8503f", "M318 322C336 334 394 332 416 314C410 338 336 346 318 322Z", 316, 312, 418, 342); t.path("#ff8a66", "M318 322C336 330 394 328 416 314C396 324 340 326 318 322Z", 316, 312, 418, 332); t.line("#f3d48a", 2, [352, 322], [392, 300]);
    // The shore: pines, and a cabin with light in it.
    t.ground("#1c1733", [0, 292], [60, 296], [120, 308], [190, 320], [230, 342], [300, 352], [390, 346], [440, 330], [480, 322]);
    t.ground("#261d3f", [0, 306], [70, 308], [150, 326], [210, 350], [300, 358], [400, 356], [480, 340]);
    t.rect("#4a2f3c", 98, 258, 66, 52); for (let k = 0; k < 6; k++) t.line("#35202d", 1.4, [98, 265 + k * 8], [131, 265 + k * 8], [164, 265 + k * 8]); t.poly("#2a1a2c", [88, 262], [131, 228], [174, 262]); t.poly("#5b3a4a", [88, 262], [131, 228], [174, 262], [168, 262], [131, 234], [94, 262]); t.rect("#3a2432", 146, 228, 9, 20);
    t.oval("#ffd070/14", 116, 280, 18); t.oval("#ffd070/16", 116, 280, 13); t.rect("#ffd873", 107, 271, 18, 16); t.line("#4a2f3c", 1.6, [116, 271], [116, 287]); t.line("#4a2f3c", 1.6, [107, 279], [125, 279]); t.rect("#ffb14a", 141, 276, 14, 34); t.oval("#4a2f3c", 152, 294, 1.3);
    for (let k = 0; k < 4; k++) t.oval(`#b8a0c8/${34 - k * 7}`, 152 + k * 6, 220 - k * 13, 5 + k * 3, 4 + k * 2);
    const pine = (x, y, h, c, l) => { t.rect("#1a1020", x - h * 0.03, y - h * 0.1, h * 0.06, h * 0.12); for (let k = 0; k < 5; k++) { const w = h * (0.25 - k * 0.042), b = y - h * (0.06 + k * 0.17); t.poly(c, [x - w, b], [x, b - h * 0.28], [x + w, b]); t.poly(l, [x - w * 0.1, b - h * 0.22], [x, b - h * 0.28], [x + w * 0.8, b - h * 0.02], [x + w * 0.3, b - h * 0.05]); } };
    pine(22, 316, 128, "#17182f", "#3b3160"); pine(62, 322, 98, "#1b1b36", "#443668"); pine(196, 334, 66, "#1d1a38", "#4a3a6c"); pine(440, 346, 118, "#17182f", "#3b3160"); pine(470, 352, 148, "#131428", "#352c58"); pine(408, 354, 72, "#1b1b36", "#443668"); pine(0, 330, 88, "#131428", "#352c58");
    for (let i = 0; i < 26; i++) { const x = rnd(W), y = 322 + rnd(32); t.oval("#ffe88a/30", x, y, 3); t.oval("#fff4b0", x, y, 1.1); }
    for (let k = 0; k < 7; k++) gull(t, 196 + Math.abs(k - 3) * 11 + (k > 3 ? 22 : 0), 62 + Math.abs(k - 3) * 6 + (k > 3 ? 3 : 0) - 12, 0.6, "#2b1f4a");
  }),

  Reef: picture(31, (t, rnd) => {
    t.rect(["#4fc3dc", "#1d7fb0"], 0, 0, W, 150); t.rect(["#1d7fb0", "#0f4a7c"], 0, 149, W, 211);
    for (const [x, w, l] of [[40, 34, -60], [130, 22, -40], [210, 44, -20], [310, 26, 20], [392, 46, 50]]) t.poly("#dffaff/13", [x, 0], [x + w, 0], [x + w * 1.9 + l, 290], [x - w * 0.6 + l, 290]);
    for (let i = 0; i < 9; i++) t.line("#e8fcff/60", 1.6, [i * 56 - 10, 7 + (i % 2) * 5], [i * 56 + 8, 4 + (i % 2) * 5], [i * 56 + 30, 9 + (i % 2) * 5]);
    t.ground("#1b6a96", [0, 224], [50, 200], [110, 226], [170, 214], [230, 240], [300, 212], [370, 232], [430, 196], [480, 216]);
    t.ground("#14557f", [0, 256], [70, 240], [150, 262], [240, 250], [330, 266], [410, 244], [480, 258]);
    t.ground(["#f0d9a0", "#c79d62"], [0, 306], [80, 296], [170, 312], [260, 300], [350, 314], [480, 298]);
    for (let i = 0; i < 70; i++) t.oval(t.pick(["#b98d55/60", "#fff0c8/70", "#a67c4a/50"]), rnd(W), 316 + rnd(42), 0.9 + rnd(1.5), 0.7 + rnd(0.8));
    for (let k = 0; k < 7; k++) t.line("#d9b878", 1.4, [k * 74 - 20, 330 + (k % 3) * 9], [k * 74 + 14, 326 + (k % 3) * 9], [k * 74 + 48, 331 + (k % 3) * 9]);
    // What grows there.
    const kelp = (x, y, h, c, l) => { const pts = []; for (let k = 0; k <= 6; k++) pts.push([x + Math.sin(k * 1.2 + x) * 6, y - (h * k) / 6]); t.line(c, 4, ...pts); pts.forEach(([a, b], k) => { if (k) { t.oval(l, a + 6, b + 4, 7, 3); t.oval(c, a - 6, b + 9, 7, 3); } }); };
    kelp(16, 312, 150, "#2f8a4c", "#58b55c"); kelp(36, 316, 112, "#3f9a4a", "#77c660"); kelp(466, 308, 168, "#2f8a4c", "#58b55c"); kelp(446, 312, 118, "#3f9a4a", "#77c660");
    const branch = (x, y, h, a, c, w) => { const ex = x + Math.sin(a) * h, ey = y - Math.cos(a) * h; t.line(c, w, [x, y], [(x + ex) / 2 + Math.cos(a) * 2, (y + ey) / 2], [ex, ey]); if (h > 9) { branch(ex, ey, h * 0.72, a - 0.5, c, w * 0.78); branch(ex, ey, h * 0.72, a + 0.42, c, w * 0.78); } else t.oval(c, ex, ey, w * 0.8); };
    branch(92, 314, 28, -0.1, "#f0586a", 6.5); branch(392, 318, 26, 0.12, "#f59a3a", 6); branch(250, 308, 19, 0.05, "#c65fc4", 5);
    t.blob("#8a7f92", [128, 326], [136, 300], [164, 288], [196, 296], [210, 326]); t.blob("#a094a8", [146, 306], [162, 294], [184, 299], [176, 308]);
    for (const [x, y, r] of [[152, 290, 13], [178, 286, 16], [200, 300, 12]]) { t.oval("#f2c94a", x, y, r, r * 0.84); for (let k = 0; k < 4; k++) t.line("#c8932a", 1.5, [x - r * 0.8 + k * r * 0.4, y - r * 0.3], [x - r * 0.5 + k * r * 0.4, y + r * 0.1], [x - r * 0.8 + k * r * 0.4, y + r * 0.5]); }
    t.blob("#6f6a86", [306, 330], [312, 306], [340, 296], [366, 308], [372, 330]); for (let k = 0; k < 11; k++) { const a = -1.5 + k * 0.3, x = 338 + Math.sin(a) * 8; t.line(k % 2 ? "#ff8fb4" : "#ffc0d4", 3.6, [x, 300], [x + Math.sin(a) * 12, 286], [x + Math.sin(a) * 15 + Math.sin(k) * 4, 272 + Math.abs(a) * 7]); t.oval("#fff0f5", x + Math.sin(a) * 15 + Math.sin(k) * 4, 271 + Math.abs(a) * 7, 2.3); }
    for (let k = 0; k < 5; k++) { t.oval("#4fb8a8", 284 + k * 5, 312 - k * 3, 4.2, 20 - k * 2); t.oval("#1f6f6a", 284 + k * 5, 295 - k, 2.3, 1.7); }
    // Who lives there.
    const fish = (x, y, s, d, a, b, c, wide = 1) => {
      t.poly(c, [x - d * 15 * s, y], [x - d * 27 * s, y - 10 * s * wide], [x - d * 23 * s, y], [x - d * 27 * s, y + 10 * s * wide]);
      t.path(c, `M${r1(x - d * 7 * s)} ${r1(y - 8 * s * wide)}L${r1(x + d * 1 * s)} ${r1(y - 17 * s * wide)}L${r1(x + d * 8 * s)} ${r1(y - 7 * s * wide)}Z`, x - 9 * s, y - 17 * s * wide, x + 9 * s, y);
      t.path(c, `M${r1(x - d * 5 * s)} ${r1(y + 8 * s * wide)}L${r1(x - d * 3 * s)} ${r1(y + 15 * s * wide)}L${r1(x + d * 5 * s)} ${r1(y + 8 * s * wide)}Z`, x - 6 * s, y, x + 6 * s, y + 15 * s * wide);
      t.oval(a, x, y, 18 * s, 10.5 * s * wide);
      for (const k of [-8, 0]) t.path(b, `M${r1(x + d * (k - 2.6) * s)} ${r1(y - 8.6 * s * wide)}C${r1(x + d * (k + 2) * s)} ${r1(y - 4 * s)} ${r1(x + d * (k + 2) * s)} ${r1(y + 4 * s)} ${r1(x + d * (k - 2.6) * s)} ${r1(y + 8.6 * s * wide)}L${r1(x + d * (k + 1.8) * s)} ${r1(y + 9.4 * s * wide)}C${r1(x + d * (k + 6.4) * s)} ${r1(y + 4 * s)} ${r1(x + d * (k + 6.4) * s)} ${r1(y - 4 * s)} ${r1(x + d * (k + 1.8) * s)} ${r1(y - 9.4 * s * wide)}Z`, x - 12 * s, y - 10 * s * wide, x + 12 * s, y + 10 * s * wide);
      t.oval("#ffffff", x + d * 11.5 * s, y - 2.4 * s, 3.1 * s); t.oval("#1a2430", x + d * 12.3 * s, y - 2.4 * s, 1.7 * s); t.line("#1a2430/60", 0.9 * s, [x + d * 17 * s, y + 1.6 * s], [x + d * 14.6 * s, y + 4.3 * s], [x + d * 12 * s, y + 3.8 * s]);
    };
    for (let i = 0; i < 15; i++) fish(216 + (i % 5) * 25 + (i % 2) * 9, 54 + Math.floor(i / 5) * 17 + (i % 3) * 4, 0.34, 1, "#ffe27a", "#f0a53a", "#f6c34a");
    fish(132, 122, 1.25, 1, "#ff8a2e", "#ffffff", "#e8661f"); fish(206, 176, 0.95, 1, "#ff8a2e", "#ffffff", "#e8661f"); fish(376, 150, 1.5, -1, "#3f6fe0", "#ffe15a", "#f6c12e", 1.15); fish(300, 222, 0.9, -1, "#f4e9ff", "#8a4fc0", "#b07ad8", 1.3); fish(82, 212, 0.8, 1, "#e8485c", "#ffd0d6", "#b52f48"); fish(428, 262, 0.75, -1, "#4fd0a0", "#1f7f6a", "#2fa884"); fish(232, 268, 0.6, 1, "#ffd84a", "#3a3f52", "#f0a53a");
    // A turtle, and two that drift.
    t.oval("#5fae6a", 56, 78, 13, 6); t.oval("#5fae6a", 62, 98, 12, 5.4); t.oval("#5fae6a", 24, 84, 8, 4); t.oval("#74c27a", 84, 82, 9, 6.6); t.oval("#1a2430", 88, 80, 1.3); t.oval("#3f7f4a", 50, 86, 25, 14.5); t.oval("#8a6a3a", 50, 84.5, 22, 12); for (const [x, y] of [[50, 84], [37, 82], [63, 82], [43, 91], [57, 91], [44, 76.5], [56, 76.5]]) t.oval("#b08f54", x, y, 5, 3.3);
    for (const [x, y, s, c] of [[436, 76, 1, "#f2a8dc"], [338, 34, 0.6, "#c9b4ff"]]) { for (let k = 0; k < 5; k++) t.line(c + "/75", 2 * s, [x - 12 * s + k * 6 * s, y], [x - 15 * s + k * 7 * s, y + 14 * s], [x - 11 * s + k * 6 * s, y + 26 * s], [x - 14 * s + k * 7 * s, y + 38 * s]); t.path(c + "/90", `M${x - 18 * s} ${y + 2 * s}C${x - 18 * s} ${y - 24 * s} ${x + 18 * s} ${y - 24 * s} ${x + 18 * s} ${y + 2 * s}C${x + 9 * s} ${y + 7 * s} ${x - 9 * s} ${y + 7 * s} ${x - 18 * s} ${y + 2 * s}Z`, x - 19 * s, y - 20 * s, x + 19 * s, y + 8 * s); t.oval("#ffffff/45", x - 6 * s, y - 8 * s, 5 * s, 3.4 * s); }
    for (const [x, y, c] of [[226, 332, "#f0643c"], [426, 338, "#e8485c"], [60, 342, "#f59a3a"]]) { const p = []; for (let k = 0; k < 10; k++) { const a = k * 0.628 - 1.57, r = k % 2 ? 5 : 12; p.push([x + Math.cos(a) * r, y + Math.sin(a) * r * 0.8]); } t.poly(c, ...p); t.oval("#ffd9b8", x, y, 2); for (let k = 0; k < 5; k++) t.oval("#ffd9b8", x + Math.cos(k * 1.257 - 1.57) * 6, y + Math.sin(k * 1.257 - 1.57) * 4.8, 1.1); }
    t.path("#ffe6cf", "M112 346C104 330 128 322 140 334C146 340 142 350 134 350Z", 106, 324, 146, 352); for (let k = 0; k < 4; k++) t.line("#e0a888", 1.1, [124 + k * 2, 349], [116 + k * 6, 332]);
    for (let i = 0; i < 34; i++) { const g = [110, 246, 350, 470][i % 4], x = g + Math.sin(i * 1.7) * 9, y = 270 - Math.floor(i / 4) * 30 - rnd(14), r = 1.6 + rnd(3); t.oval("#e8fcff/28", x, y, r); t.oval("#ffffff/80", x - r * 0.35, y - r * 0.35, r * 0.3); }
  }),
};

const within = (shapes, box) => shapes.filter((s) => s.box[0] <= box[2] && s.box[1] <= box[3] && s.box[2] >= box[0] && s.box[3] >= box[1]);
function paint(c, shapes) {
  c.lineCap = "round";
  for (const s of shapes) {
    if (s.line) { c.strokeStyle = s.fill; c.lineWidth = s.line; c.stroke(s.d); continue; }
    if (typeof s.fill === "string") c.fillStyle = s.fill;
    else { const g = c.createLinearGradient(0, s.box[1], 0, s.box[3]); g.addColorStop(0, s.fill[0]); g.addColorStop(1, s.fill[1]); c.fillStyle = g; }
    c.fill(s.d);
  }
}

/* ---- how it is cut ---- */

const cuts = new Map();
function cutOf(seed, cols, rows) {
  const key = [seed, cols, rows].join();
  if (!cuts.has(key)) { cuts.clear(); cuts.set(key, cut(seed, cols, rows)); }
  return cuts.get(key);
}
/* Every edge is a list of curves [x1, y1, x2, y2, x, y] from its start to its end, and both who share it use the same. */
function cut(seed, cols, rows) {
  const rnd = random(seed), w = W / cols, h = H / rows, size = Math.min(w, h) * 1.02, edges = {};
  const edge = (x, y, dx, dy, flat) => {
    if (flat) return { x, y, all: [[x, y, x + dx, y + dy, x + dx, y + dy]] };
    const long = Math.hypot(dx, dy), [tx, ty] = [dx / long, dy / long], side = rnd() < 0.5 ? 1 : -1, off = rnd(-0.06, 0.06) * long, a = rnd(-0.05, 0.05), b = rnd(-0.05, 0.05), k = size * rnd(0.92, 1.06);
    const at = (u, v) => { const s = u === 0 ? 0 : u === 1 ? long : long / 2 + off + (u - 0.5) * k, d = v * k * side; return [x + tx * s - ty * d, y + ty * s + tx * d]; };
    const all = [[0.14, a, 0.38, -0.02, 0.405, 0.035], [0.43, 0.09, 0.365, 0.1, 0.365, 0.165], [0.365, 0.235, 0.43, 0.27, 0.5, 0.27], [0.57, 0.27, 0.635, 0.235, 0.635, 0.165], [0.635, 0.1, 0.57, 0.09, 0.595, 0.035], [0.62, -0.02, 0.86, b, 1, 0]];
    return { x, y, all: all.map(([p, q, r, s, e, f]) => [...at(p, q), ...at(r, s), ...at(e, f)].map(r1)) };
  };
  for (let j = 0; j <= rows; j++) for (let i = 0; i < cols; i++) edges[`h${i} ${j}`] = edge(i * w, j * h, w, 0, j === 0 || j === rows);
  for (let j = 0; j < rows; j++) for (let i = 0; i <= cols; i++) edges[`v${i} ${j}`] = edge(i * w, j * h, 0, h, i === 0 || i === cols);
  const turned = (e) => { const all = []; let end = [e.all[e.all.length - 1][4], e.all[e.all.length - 1][5]]; const first = end; for (let i = e.all.length - 1; i >= 0; i--) { const q = e.all[i], to = i ? [e.all[i - 1][4], e.all[i - 1][5]] : [e.x, e.y]; all.push([q[2], q[3], q[0], q[1], ...to]); end = to; } return { x: first[0], y: first[1], all }; };
  const next = (i) => { const x = i % cols, y = Math.floor(i / cols); return [y ? i - cols : -1, x < cols - 1 ? i + 1 : -1, y < rows - 1 ? i + cols : -1, x ? i - 1 : -1]; }; // over, right, under, left
  const ring = (i) => { const x = i % cols, y = Math.floor(i / cols); return [edges[`h${x} ${y}`], edges[`v${x + 1} ${y}`], turned(edges[`h${x} ${y + 1}`]), turned(edges[`v${x} ${y}`])]; };
  const known = new Map();
  /* What lies around some of them together, and the lines between them. */
  const shape = (pieces) => {
    const key = pieces.join();
    if (known.has(key)) return known.get(key);
    const has = new Set(pieces), from = new Map(), inner = [], box = [1e9, 1e9, -1e9, -1e9];
    for (const i of pieces) {
      const sides = ring(i), by = next(i);
      sides.forEach((e, k) => {
        if (has.has(by[k])) { if (k === 1 || k === 2) inner.push(e); return; }
        const at = `${Math.round(e.x)} ${Math.round(e.y)}`;
        from.has(at) ? from.get(at).push(e) : from.set(at, [e]);
        for (const q of e.all) for (let n = 0; n < 6; n += 2) { box[0] = Math.min(box[0], q[n]); box[1] = Math.min(box[1], q[n + 1]); box[2] = Math.max(box[2], q[n]); box[3] = Math.max(box[3], q[n + 1]); }
      });
    }
    const loops = [];
    for (const list of from.values()) while (list.length) {
      const loop = [];
      for (let e = list.pop(); e; ) { loop.push(e); const q = e.all[e.all.length - 1], more = from.get(`${Math.round(q[4])} ${Math.round(q[5])}`); e = more?.pop(); }
      loops.push(loop);
    }
    const all = { loops, inner, box };
    if (known.size > 400) known.clear();
    known.set(key, all);
    return all;
  };
  const polygons = new Map(), polygon = (i) => {
    if (!polygons.has(i)) polygons.set(i, ring(i).flatMap((e) => { let [x, y] = [e.x, e.y]; return e.all.flatMap(([a, b, c, d, u, v]) => { const pts = [0.25, 0.5, 0.75, 1].map((t) => { const s = 1 - t; return [s * s * s * x + 3 * s * s * t * a + 3 * s * t * t * c + t * t * t * u, s * s * s * y + 3 * s * s * t * b + 3 * s * t * t * d + t * t * t * v]; }); x = u; y = v; return pts; }); }));
    return polygons.get(i);
  };
  return { cols, rows, w, h, n: cols * rows, next, shape, polygon, seed };
}
function trace(c, loops) {
  c.beginPath();
  for (const loop of loops) {
    c.moveTo(loop[0].x, loop[0].y);
    for (const e of loop) for (const q of e.all) c.bezierCurveTo(...q);
    c.closePath();
  }
}
/* Some pieces that hang together, with what is on them. In a hand they have its colour around them. */
function pieces(c, cut, shapes, list, { done, hand }) {
  const s = cut.shape(list), { loops, inner } = s;
  if (s.of !== shapes) { s.of = shapes; s.on = within(shapes, s.box); }
  c.save();
  c.lineJoin = "round";
  trace(c, loops);
  if (hand) { // (this is drawn with every move: the outline only once, and the picture over its inner half)
    c.strokeStyle = "#05070c/38"; c.lineWidth = 12; c.stroke();
    c.strokeStyle = hand; c.lineWidth = 5.6; c.stroke();
  }
  c.clip();
  paint(c, s.on);
  if (!done && inner.length) {
    c.beginPath(); for (const e of inner) { c.moveTo(e.x, e.y); for (const q of e.all) c.bezierCurveTo(...q); }
    c.strokeStyle = "#000000/34"; c.lineWidth = 1.1; c.stroke();
  }
  if (!done && !hand) {
    c.save(); c.translate(1, 1); trace(c, loops); c.strokeStyle = "#ffffff/42"; c.lineWidth = 2; c.stroke(); c.restore();
    c.save(); c.translate(-1, -1); trace(c, loops); c.strokeStyle = "#000000/38"; c.lineWidth = 2; c.stroke(); c.restore();
  }
  c.restore();
}

/* ---- the rules ---- */

function start(g, settings) {
  const names = Object.keys(PICTURES), fits = g.$?.view.k ?? 1;
  g.picture = PICTURES[settings.picture] ? settings.picture : names[(Math.floor(Date.now() / 864e5) + g.round) % names.length];
  const [cols, rows] = SIZES[settings.pieces] ?? [SIZES[96], SIZES[48], SIZES[24]].find(([c]) => (W / c) * fits >= 46) ?? SIZES[24];
  Object.assign(g, { cols, rows, seed: 1 + Math.floor(Math.random() * 1e6), fx: (g.w - W) / 2, fy: (g.h - H) / 2, fixed: [], loose: [], clicks: [], done: false });
  const w = W / cols, h = H / rows, spots = [];
  const order = Array.from({ length: cols * rows }, (_, i) => i).sort(() => Math.random() - 0.5);
  for (const i of order) { // spread out, and beside the frame as far as there is room
    let best = null;
    for (let t = 0; t < 40; t++) {
      const x = w * 0.7 + Math.random() * (g.w - w * 1.4), y = h * 0.7 + Math.random() * (g.h - h * 1.4);
      const over = Math.max(0, Math.min(x + w / 2, g.fx + W) - Math.max(x - w / 2, g.fx)) * Math.max(0, Math.min(y + h / 2, g.fy + H) - Math.max(y - h / 2, g.fy)) / (w * h);
      const far = spots.reduce((a, [p, q]) => Math.min(a, Math.hypot(p - x, q - y)), 2 * w) - over * w * 1.1;
      if (!best || far > best[0]) best = [far, x, y];
    }
    spots.push([best[1], best[2]]);
    g.loose.push({ id: i, x: r1(best[1] - (i % cols + 0.5) * w), y: r1(best[2] - (Math.floor(i / cols) + 0.5) * h), pieces: [i] }); // (x, y: where the corner of the whole picture would be)
  }
}
const cutIs = (g) => cutOf(g.seed, g.cols, g.rows);
const holder = (g, b) => g.players.find((q) => q.hold?.id === b.id && q.down && !q.away);
const where = (g, b, q = holder(g, b)) => (q ? { x: q.at.x - q.hold.x, y: q.at.y - q.hold.y } : b);

function under(g, x, y) { // the one on top there; and where there is none, the nearest within reach of a finger
  const cut = cutIs(g), { w, h } = cut, reach = 17 / (g.$?.view.k ?? 1);
  let near = null;
  for (let k = g.loose.length - 1; k >= 0; k--) {
    const b = g.loose[k], at = where(g, b), px = x - at.x, py = y - at.y;
    for (const i of b.pieces) {
      const l = (i % cut.cols) * w, t = Math.floor(i / cut.cols) * h, d = Math.max(l - px, px - l - w, t - py, py - t - h, 0);
      if (d > w * 0.4) continue;
      const poly = cut.polygon(i);
      let inside = false;
      for (let a = 0, z = poly.length - 1; a < poly.length; z = a++) { const [x1, y1] = poly[a], [x2, y2] = poly[z]; if (y1 > py !== y2 > py && px < ((x2 - x1) * (py - y1)) / (y2 - y1) + x1) inside = !inside; }
      if (inside) return b;
      if (d <= reach && (!near || d < near.d)) near = { b, d };
    }
  }
  return near?.b ?? null;
}
function press(g, p, x, y) {
  p.hold = null;
  if (g.done) return;
  const b = under(g, x, y), q = b && holder(g, b);
  if (!b) return;
  if (q && q !== p) return g.float(x, y - 26, `${q.name} has that`, q.color);
  p.hold = { id: b.id, x: x - b.x, y: y - b.y };
}
/* Where it would click, held there: with the frame, or with others beside it that nobody holds. */
function fit(g, b, at) {
  const cut = cutIs(g), near = Math.max(Math.min(cut.w, cut.h) * 0.2, 9 / (g.$?.view.k ?? 1));
  let best = null;
  const look = (x, y, to, less) => { const d = Math.hypot(at.x - x, at.y - y); if (d < near && (!best || d * less < best.d)) best = { d: d * less, x, y, to }; };
  look(g.fx, g.fy, null, 0.5);
  for (const o of g.loose) {
    if (Math.abs(at.x - o.x) >= near || Math.abs(at.y - o.y) >= near || o === b || holder(g, o)) continue; // (the quickest first: this is asked with every move)
    const has = new Set(o.pieces);
    if (b.pieces.some((i) => cut.next(i).some((k) => has.has(k)))) look(o.x, o.y, o, 1);
  }
  return best;
}
function release(g, p, x, y) {
  const b = p.hold && g.loose.find((o) => o.id === p.hold.id);
  if (!b) { p.hold = null; return; }
  const box = cutIs(g).shape(b.pieces).box, mx = Math.min(40, (box[2] - box[0]) / 2), my = Math.min(40, (box[3] - box[1]) / 2);
  const at = { x: clamp(x - p.hold.x, mx - box[2], g.w - mx - box[0]), y: clamp(y - p.hold.y, my - box[3], g.h - my - box[1]) };
  p.hold = null;
  b.x = r1(at.x);
  b.y = r1(at.y);
  g.loose = [...g.loose.filter((o) => o !== b), b];
  let now = b, joined = false;
  for (let to; now && (to = fit(g, now, now)); ) { // (one can bring the next with it)
    joined = true;
    if (!to.to) { g.fixed = [...g.fixed, ...now.pieces].sort((i, k) => i - k); g.loose = g.loose.filter((o) => o !== now); now = null; break; }
    const one = { id: to.to.id, x: to.x, y: to.y, pieces: [...to.to.pieces, ...now.pieces].sort((i, k) => i - k) };
    g.loose = [...g.loose.filter((o) => o !== now && o !== to.to), one];
    now = one;
  }
  if (!joined) return;
  if (now && g.loose.length === 1 && !g.fixed.length) { g.fixed = now.pieces; g.loose = []; now = null; } // (all of it, but beside the frame)
  p.points++;
  const c = cutIs(g), px = (box[0] + box[2]) / 2 + (now ?? { x: g.fx }).x, py = (box[1] + box[3]) / 2 + (now ?? { y: g.fy }).y;
  g.clicks = g.clicks.filter((k) => g.now - k.at < 500).concat([{ pieces: b.pieces, x: now ? now.x : g.fx, y: now ? now.y : g.fy, at: g.now, color: p.color }]);
  g.burst(px, py, p.color, 9);
  g.animate(520);
  if (g.fixed.length < c.n) return;
  g.done = true;
  for (let k = 0; k < 9; k++) g.burst(g.fx + (W * (k + 0.5)) / 9, g.fy + (k % 2 ? 0 : H), g.players[k % g.players.length].color, 10);
  g.animate(1500);
  finish(g);
  g.keep();
}
function finish(g) { // (there is time to look at it)
  g.later(5000, () => g.end(`${g.fixed.length} pieces${g.clock < 36000 ? ` in ${clock(g.clock)}` : ""}`));
}

/* For the picture in the list, and to try it: a hand that takes one and brings it to where it belongs. */
function think(g, p) {
  if (g.done) return;
  const cut = cutIs(g), b = p.hold && g.loose.find((o) => o.id === p.hold.id);
  if (!b) {
    p.down = false;
    p.wait = (p.wait ?? 9 * p.seat) - 1;
    const free = g.loose.filter((o) => !holder(g, o));
    if (p.wait > 0 || !free.length) return;
    const has = new Set(g.fixed), good = free.filter((o) => o.pieces.some((i) => cut.next(i).some((k) => has.has(k)))), o = (good.length && Math.random() < 0.7 ? good : free)[Math.floor(Math.random() * (good.length && Math.random() < 0.7 ? good : free).length)] ?? free[0], i = o.pieces[0];
    p.at.x = o.x + (i % cut.cols + 0.5) * cut.w;
    p.at.y = o.y + (Math.floor(i / cut.cols) + 0.5) * cut.h;
    p.hold = { id: o.id, x: p.at.x - o.x, y: p.at.y - o.y };
    p.down = true;
    const other = Math.random() < 0.25 && free.find((q) => q !== o && q.pieces.some((i) => cut.next(i).some((k) => o.pieces.includes(k))));
    p.go = { k: 0, x: p.at.x, y: p.at.y, tx: (other || { x: g.fx }).x + p.hold.x + (Math.random() - 0.5) * 8, ty: (other || { y: g.fy }).y + p.hold.y + (Math.random() - 0.5) * 8 };
    return;
  }
  const o = p.go, k = Math.min(1, (o.k += 1 / 22)), s = k * k * (3 - 2 * k);
  p.at.x = o.x + (o.tx - o.x) * s;
  p.at.y = o.y + (o.ty - o.y) * s;
  if (k < 1) return;
  p.down = false;
  p.wait = 8 + Math.random() * 30;
  release(g, p, p.at.x, p.at.y);
}

/* ---- how it looks. What lies still has a canvas each, so that only what changes is painted again. ---- */

const EDGE = 5;
function Lying({ g, b, view, shapes, done, flat }) {
  const cut = cutIs(g), { box } = cut.shape(b.pieces), { k } = view;
  const draw = useCallback((c) => {
    c.scale(k, k);
    c.translate(EDGE - box[0], EDGE - box[1]);
    if (!flat) { c.save(); c.translate(1.2, 2.4); trace(c, cut.shape(b.pieces).loops); c.fillStyle = "#05070c/42"; c.fill(); c.restore(); }
    pieces(c, cut, shapes, b.pieces, { done });
  }, [cut, b.pieces.join(), k, shapes, done, flat]);
  return <Canvas left={view.x + (b.x + box[0] - EDGE) * k} top={view.y + (b.y + box[1] - EDGE) * k} w={(box[2] - box[0] + 2 * EDGE) * k} h={(box[3] - box[1] + 2 * EDGE) * k} draw={draw} />;
}
function table(c, g) {
  const cloth = c.createLinearGradient(0, 0, 0, g.h);
  cloth.addColorStop(0, "#33405a"); cloth.addColorStop(1, "#263147");
  c.fillStyle = cloth; c.fillRect(0, 0, g.w, g.h);
  c.fillStyle = "#1b2335"; c.beginPath(); c.roundRect(g.fx - 7, g.fy - 7, W + 14, H + 14, 8); c.fill();
  c.strokeStyle = "#8ea3c8/45"; c.lineWidth = 1.5; c.beginPath(); c.roundRect(g.fx - 6, g.fy - 6, W + 12, H + 12, 7); c.stroke();
  const left = g.cols * g.rows - g.fixed.length;
  // (Large, as is the letter on what is held: a phone shows all of it at half the size.)
  c.fillStyle = "#c3cfe6/75"; c.font = "600 21px sans"; c.textAlign = "right"; c.textBaseline = "alphabetic";
  c.fillText(left ? `${left} left` : "All of them", g.w - 13, g.h - 13);
}
function hands(c, g, shapes) {
  const cut = cutIs(g);
  for (const k of g.clicks ?? []) { // it has clicked
    const a = (g.now - k.at) / 480;
    if (a < 0 || a > 1) continue;
    c.save(); c.translate(k.x, k.y); trace(c, cut.shape(k.pieces).loops);
    c.fillStyle = `#ffffff/${Math.round(34 * (1 - a))}`; c.fill();
    c.strokeStyle = `${k.color}/${Math.round(100 * (1 - a))}`; c.lineWidth = 4; c.stroke(); c.restore();
  }
  for (const p of g.players) {
    const b = p.hold && p.down && !p.away && g.loose.find((o) => o.id === p.hold.id);
    if (!b) continue;
    const at = where(g, b, p), s = cut.shape(b.pieces), to = fit(g, b, at);
    if (to) { // here it would click: that can be seen beside a finger, too
      c.save(); c.translate(to.x, to.y); trace(c, s.loops); c.strokeStyle = "#ffffff/85"; c.lineWidth = 5; c.stroke(); c.restore();
    }
    c.save();
    c.translate(at.x, at.y);
    pieces(c, cut, shapes, b.pieces, { hand: p.color });
    c.restore();
    // (Their name is at the pointer. This is for who cannot tell the colours.)
    const one = s.loops[0][0], x = at.x + one.x, y = at.y + one.y;
    c.fillStyle = p.color; c.beginPath(); c.arc(x, y, 14, 0, 7); c.fill();
    c.fillStyle = p.ink; c.font = `700 ${g.sign(p).length > 1 ? 14 : 19}px sans`; c.textAlign = "center"; c.textBaseline = "middle"; c.fillText(g.sign(p), x, y + 0.5);
  }
}

export default function Jigsaw({ settings }) {
  const game = useGame({
    players: [1, 8],
    open: true,
    // In the shape of the widget, with room for the pieces around the picture.
    field(w, h) { const k = Math.sqrt((2.45 * W * H) / (w * h)), to = Math.max(k, (W + 40) / w, (H + 60) / h); return [Math.round(w * to), Math.round(h * to)]; },
    start: (g) => start(g, settings),
    press, release,
    way(g, p, x, y) { p.at.x = clamp(p.at.x + x * 20, 0, g.w); p.at.y = clamp(p.at.y + y * 20, 0, g.h); },
    bot: think,
  });
  const e = game.$, { view } = e, shapes = PICTURES[game.picture] ?? PICTURES.Dusk, held = new Set(game.players.filter((p) => p.hold && p.down && !p.away).map((p) => p.hold.id));
  const ground = useCallback((c) => e.inField(c, (c) => table(c, game)), [view.k, view.x, view.y, game.seed, game.fixed.length]);
  const faint = useCallback((c) => e.inField(c, (c) => { c.translate(game.fx, game.fy); c.beginPath(); c.rect(0, 0, W, H); c.clip(); paint(c, shapes); }), [view.k, view.x, view.y, shapes, game.seed]);
  const live = useCallback((c) => { e.inField(c, (c) => hands(c, game, PICTURES[game.picture] ?? PICTURES.Dusk)); e.inField(c, e.drawEffects, false); }, []);
  useEffect(() => { if (game.done && game.phase === "play") finish(game); }, []); // (qoo was started anew while it was looked at)
  // The own canvases in place of back and draw: what is held has to be over what lies there.
  return <Game of={game} how="Drag the pieces together. Those that fit click.">
    <Canvas draw={ground} />
    {settings.hint && !game.done && <Canvas opacity={0.2} draw={faint} />}
    {game.fixed.length > 0 && <Lying key="fixed" g={game} b={{ x: game.fx, y: game.fy, pieces: game.fixed }} view={view} shapes={shapes} done={game.done} flat />}
    {game.loose.filter((b) => !held.has(b.id)).map((b) => <Lying key={b.id} g={game} b={b} view={view} shapes={shapes} />)}
    <Canvas live draw={live} />
  </Game>;
}
