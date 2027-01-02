export const widget = {
  name: "Draw",
  about: "A sheet to draw on, for everybody at the same time. Each has a pen of their own.",
  icon: "pencil",
  kind: "Together",
  size: [460, 340],
  accent: "#ff6f91",
  settings: { paper: { label: "Paper", type: "choice", options: ["Dark", "White", "Squares", "Dots"], value: "Dark" } },
  sample: {
    settings: { paper: "White" },
    store: {
      strokes: [
        { c: "#2f80ed", s: 4, p: [40, 224, 70, 214, 100, 224, 130, 234, 160, 224, 190, 214, 220, 224, 250, 234, 280, 224, 310, 214, 340, 224, 370, 234, 400, 224, 424, 216] },
        { c: "#1d2433", s: 4, p: [150, 186, 156, 202, 168, 212, 190, 216, 220, 217, 250, 214, 264, 204, 272, 188, 270, 186, 240, 187, 200, 187, 152, 186] },
        { c: "#1d2433", s: 4, p: [208, 184, 209, 140, 208, 78] },
        { c: "#eb5757", s: 4, p: [216, 84, 238, 112, 252, 142, 258, 168, 256, 170, 236, 171, 217, 170, 216, 168, 215, 130, 216, 86] },
        { c: "#f2994a", s: 9, p: [340, 70, 356, 62, 374, 68, 380, 84, 372, 100, 354, 104, 340, 94, 336, 80, 342, 69] },
        { c: "#9b51e0", s: 2, p: [70, 84, 80, 74, 90, 80, 96, 86, 102, 78, 114, 72, 122, 80] },
        { c: "#9b51e0", s: 2, p: [108, 118, 116, 110, 124, 114, 129, 119, 134, 113, 143, 108, 150, 114] },
      ],
    },
  },
};

const INKS = ["#f4f6fb", "#eb5757", "#f2994a", "#f2c94c", "#27ae60", "#2f80ed", "#9b51e0", "#1d2433"];
const SIZES = [2, 4, 9, 20];

function line(c, s) {
  const p = s.p;
  c.strokeStyle = c.fillStyle = s.c;
  c.lineWidth = s.s;
  c.beginPath();
  if (p.length < 4) { // (one place)
    c.arc(p[0], p[1], s.s / 2, 0, 7);
    c.fill();
    return;
  }
  c.moveTo(p[0], p[1]);
  for (let i = 2; i < p.length - 3; i += 2) c.quadraticCurveTo(p[i], p[i + 1], (p[i] + p[i + 2]) / 2, (p[i + 1] + p[i + 3]) / 2);
  c.lineTo(p[p.length - 2], p[p.length - 1]);
  c.stroke();
}
const lines = (c, all) => { c.lineCap = c.lineJoin = "round"; for (const s of all) line(c, s); };

function near(s, x, y, by) { // does it pass there?
  for (let i = 0; i < s.p.length; i += 2) {
    const ax = s.p[i], ay = s.p[i + 1], bx = s.p[i + 2] ?? ax, by_ = s.p[i + 3] ?? ay;
    const l = (bx - ax) ** 2 + (by_ - ay) ** 2, t = l ? Math.max(0, Math.min(1, ((x - ax) * (bx - ax) + (y - ay) * (by_ - ay)) / l)) : 0;
    if (Math.hypot(ax + t * (bx - ax) - x, ay + t * (by_ - ay) - y) < by + s.s / 2) return true;
  }
  return false;
}

export default function Draw({ settings, width }) {
  const [strokes, setStrokes] = useStore("strokes", []);
  const [pens, setPens] = useState({});  // by person: { c, s, rub, color }
  const [live, setLive] = useState({});  // what each is drawing just now
  const [sure, setSure] = useState(false);
  const white = settings.paper !== "Dark", inks = white ? [INKS[7], ...INKS.slice(1, 7)] : INKS.slice(0, 7);
  const pen = (by) => pens[by.id] ?? { c: by.color, s: 4, rub: false, color: by.color };
  const take = (what) => (e) => setPens({ ...pens, [e.by.id]: { ...pen(e.by), ...what } });

  const draw = (e) => {
    const p = pen(e.by), [x, y] = [e.x, e.y].map((v) => Math.round(v * 10) / 10);
    if (p.rub || e.button === 2) {
      const next = strokes.filter((s) => !e.path.some(([a, b]) => near(s, a, b, 7)));
      if (next.length !== strokes.length) setStrokes(next);
      return;
    }
    if (e.phase === "start") return setLive((l) => ({ ...l, [e.by.id]: { c: p.c, s: p.s, by: e.by.id, p: [x, y] } }));
    const s = live[e.by.id];
    if (!s) return;
    const way = [...s.p], n = way.length;
    for (const [a, b] of e.path) if (Math.hypot(way[way.length - 2] - a, way[way.length - 1] - b) >= 2) way.push(Math.round(a * 10) / 10, Math.round(b * 10) / 10);
    const far = way.length > n, now = far ? { ...s, p: way } : s;
    if (e.phase === "end") {
      setStrokes((all) => [...all, now]);
      setLive(({ [e.by.id]: _, ...rest }) => rest);
    } else if (far) {
      setLive((l) => ({ ...l, [e.by.id]: now }));
    }
  };
  const undo = (e) => { // the last that was theirs
    const i = strokes.findLastIndex((s) => s.by === e.by.id);
    if (i >= 0) setStrokes(strokes.filter((_, k) => k !== i));
  };

  const kept = useCallback((c) => lines(c, strokes), [strokes]);
  const paper = useCallback((c, { w, h }) => {
    c.fillStyle = white ? "#fbfbf8" : "#12141b";
    c.fillRect(0, 0, w, h);
    c.fillStyle = c.strokeStyle = "#4a6a9a/28";
    c.lineWidth = 1;
    if (settings.paper === "Squares") for (let i = 20.5; i < Math.max(w, h); i += 20) { c.beginPath(); c.moveTo(i, 0); c.lineTo(i, h); c.moveTo(0, i); c.lineTo(w, i); c.stroke(); }
    if (settings.paper === "Dots") for (let x = 20; x < w; x += 20) for (let y = 20; y < h; y += 20) c.fillRect(x - 0.9, y - 0.9, 1.8, 1.8);
  }, [settings.paper]);

  const holds = (test) => Object.values(pens).filter(test);
  const small = width < 440;
  return (
    <Box>
      <Canvas draw={paper} />
      <Canvas draw={kept} />
      <Canvas draw={(c) => lines(c, Object.values(live))} />
      <Box cursor="crosshair" onDrag={draw} />
      {!strokes.length && !Object.keys(live).length && <Col align="center" justify="center"><Text color={white ? "#1d2433/40" : "faint"}>Draw something</Text></Col>}
      <Col left={0} right={0} bottom={10} align="center">
        <Row bg="#1b1e27" border="white/12" radius={16} px={small ? 5 : 7} h={40} gap={small ? 2 : 5} align="center" shadow>
          {inks.map((ink) => {
            const who = holds((p) => p.c === ink && !p.rub);
            return (
              <Box key={ink} w={small ? 21 : 24} h={24} radius={12} align="center" justify="center" border={who.length ? who[who.length - 1].color : undefined} borderW={2} onClick={take({ c: ink, rub: false })}>
                <Box w={15} h={15} radius={8} bg={ink} border="white/25" />
              </Box>
            );
          })}
          <Divider vertical my={9} mx={3} />
          {(width < 380 ? SIZES.slice(0, 3) : SIZES).map((s) => (
            <Box key={s} w={small ? 20 : 22} h={26} radius={8} align="center" justify="center" bg={holds((p) => p.s === s && !p.rub).length ? "white/14" : undefined} onClick={take({ s, rub: false })}>
              <Box w={Math.min(s + 2, 15)} h={Math.min(s + 2, 15)} radius={8} bg="white/85" />
            </Box>
          ))}
          <Divider vertical my={9} mx={3} />
          <Button size="sm" kind="quiet" icon="eraser" tip="Rub out" active={holds((p) => p.rub).length > 0} onClick={(e) => take({ rub: !pen(e.by).rub })(e)} />
          <Button size="sm" kind="quiet" icon="undo-2" tip="Undo my last line" onClick={undo} />
          <Button size="sm" kind={sure ? "danger" : "quiet"} icon="trash-2" tip={sure ? "Press again: all of it goes" : "Clear the sheet"}
            onClick={() => { if (sure) setStrokes([]); setSure(!sure && strokes.length > 0); if (!sure) setTimeout(() => setSure(false), 3000); }} />
        </Row>
      </Col>
    </Box>
  );
}
