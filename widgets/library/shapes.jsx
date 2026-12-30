export const widget = {
  name: "Shape",
  about: "A box, a circle, a speech bubble, an arrow: with words in it, to point something out.",
  icon: "shapes",
  kind: "Together",
  size: [250, 170],
  accent: "#6ea8ff",
  look: "clear",
  settings: {},
  keeps: {
    shape: { example: "bubble", about: "Choose box, round, bubble, diamond, hexagon, arrow or line." },
    text: { example: "Start here", about: "The words inside a shape. Arrows and lines have no words." },
    color: { example: 4, about: "Palette index from 0 (white) to 6 (purple)." },
    solid: { example: true, about: "Fill the shape with its colour." },
    turn: { example: 0, about: "Arrow or line direction in eighth turns clockwise from right, 0 to 7." },
    big: { example: 1, about: "Text size from 0 (smallest) to 3 (largest)." },
  },
  sample: { store: { shape: "bubble", text: "Start here!", color: 4, solid: true } },
};

const SHAPES = [["box", "square"], ["round", "circle"], ["bubble", "message-square"], ["diamond", "diamond"], ["hexagon", "hexagon"], ["arrow", "arrow-right"], ["line", "minus"]];
const COLORS = ["#f4f6fb", "#ff6b6b", "#ffa94d", "#ffd75e", "#5ad08a", "#6ea8ff", "#b48cff"];
const EDGE = 3;

function outline(c, shape, w, h) {
  const x = EDGE, y = EDGE, r = w - EDGE, b = h - EDGE, mx = w / 2, my = h / 2;
  const through = (...p) => { c.moveTo(p[0], p[1]); for (let i = 2; i < p.length; i += 2) c.lineTo(p[i], p[i + 1]); c.closePath(); };
  c.beginPath();
  if (shape === "round") {
    c.ellipse(mx, my, mx - EDGE, my - EDGE, 0, 0, Math.PI * 2);
  } else if (shape === "diamond") {
    through(mx, y, r, my, mx, b, x, my);
  } else if (shape === "hexagon") {
    const k = Math.min(w * 0.22, h * 0.5);
    through(x + k, y, r - k, y, r, my, r - k, b, x + k, b, x, my);
  } else if (shape === "bubble") {
    const t = Math.min(26, h * 0.2), k = 18, f = b - t;
    c.moveTo(x + k, y);
    c.lineTo(r - k, y); c.quadraticCurveTo(r, y, r, y + k);
    c.lineTo(r, f - k); c.quadraticCurveTo(r, f, r - k, f);
    c.lineTo(x + 58, f); c.lineTo(x + 26, b); c.lineTo(x + 30, f);
    c.lineTo(x + k, f); c.quadraticCurveTo(x, f, x, f - k);
    c.lineTo(x, y + k); c.quadraticCurveTo(x, y, x + k, y);
  } else {
    c.roundRect(x, y, r - x, b - y, 16);
  }
}

function pointer(c, w, h, turn, color, head) { // an arrow or a line, from one side to the other
  const a = turn * Math.PI / 4, l = Math.min(Math.abs(Math.cos(a)) > 0.01 ? (w / 2 - 10) / Math.abs(Math.cos(a)) : 1e9, Math.abs(Math.sin(a)) > 0.01 ? (h / 2 - 10) / Math.abs(Math.sin(a)) : 1e9);
  const wide = Math.max(4, Math.min(w, h) * 0.05), k = wide * 3.4;
  c.translate(w / 2, h / 2);
  c.rotate(a);
  c.strokeStyle = c.fillStyle = color;
  c.lineWidth = wide;
  c.lineCap = c.lineJoin = "round";
  c.beginPath();
  c.moveTo(-l, 0);
  c.lineTo(l - (head ? wide : 0), 0);
  if (head) { c.moveTo(l - k, -k * 0.8); c.lineTo(l, 0); c.lineTo(l - k, k * 0.8); }
  c.stroke();
}

export default function Shape({ width, height }) {
  const [shape, setShape] = useStore("shape", "box");
  const [text, setText] = useStore("text", "");
  const [at, setAt] = useStore("color", 5);
  const [solid, setSolid] = useStore("solid", false);
  const [turn, setTurn] = useStore("turn", 0);
  const [big, setBig] = useStore("big", 1);
  const [over, setOver] = useState(false);
  const color = COLORS[at] ?? COLORS[5], flat = shape === "arrow" || shape === "line";
  const dark = solid && at !== 1 && at !== 5 && at !== 6, size = [14, 19, 28, 42][big] ?? 19;
  const side = shape === "diamond" ? width * 0.22 : shape === "hexagon" || shape === "round" ? width * 0.15 : 18;

  const draw = (c, { w, h }) => {
    if (flat) return pointer(c, w, h, turn, color, shape === "arrow");
    outline(c, shape, w, h);
    c.fillStyle = solid ? color : "#12151d/88";
    c.fill();
    if (!solid) {
      outline(c, shape, w, h);
      c.fillStyle = color + "/16";
      c.fill();
      c.strokeStyle = color;
      c.lineWidth = 2.5;
      c.lineJoin = "round";
      c.stroke();
    }
  };
  const Pick = ({ icon, on, ...p }) => <Box w={24} h={24} radius={7} align="center" justify="center" bg={on ? "white/18" : undefined} {...p}><Icon name={icon} size={15} color={on ? "white" : "white/65"} /></Box>;
  return (
    <Box onHover={setOver}>
      <Canvas draw={draw} />
      {!flat && (
        <Col px={side} pt={8} pb={shape === "bubble" ? Math.min(26, height * 0.2) + 8 : 8} justify="center">
          <TextArea plain hug align="center" size={size} weight="semibold" color={dark ? "#14171f" : "white"} placeholder={over ? "Write here" : ""} value={String(text ?? "")} onChange={setText} />
        </Col>
      )}
      {over && (
        <Col left={0} right={0} bottom={4} align="center">
          <Col bg="#1b1e27" border="white/14" radius={12} p={4} gap={2} shadow>
            <Row gap={1} justify="center">
              {SHAPES.map(([id, icon]) => <Pick key={id} icon={icon} on={id === shape} onClick={() => setShape(id)} />)}
            </Row>
            <Row gap={1} align="center" justify="center">
              {COLORS.map((c, i) => <Box key={c} w={19} h={22} align="center" justify="center" onClick={() => setAt(i)}><Box w={13} h={13} radius={7} bg={c} border={i === at ? "white" : undefined} borderW={2} /></Box>)}
              {flat ? <Pick icon="rotate-cw" tip="Turn it" onClick={() => setTurn((turn + 1) % 8)} />
                : <><Pick icon="paint-bucket" tip="Fill it" on={solid} onClick={() => setSolid(!solid)} /><Pick icon="a-large-small" tip="Size of the words" onClick={() => setBig((big + 1) % 4)} /></>}
            </Row>
          </Col>
        </Col>
      )}
    </Box>
  );
}
