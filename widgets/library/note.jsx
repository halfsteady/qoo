export const widget = {
  name: "Sticky note",
  about: "A few words, where everybody sees them.",
  icon: "sticky-note",
  kind: "Together",
  size: [230, 220],
  accent: "#ffd65c",
  look: "clear",
  settings: {},
  keeps: {
    text: { example: "Meet at the west gate at six.\nBring a lantern!", about: "The words on the note, including line breaks." },
    paper: { example: 4, about: "Choose a paper colour from 0 (yellow) to 6 (white)." },
    by: { example: { name: "Lina", color: "#678bea" }, about: "The signature shows the last editor, or null hides it." },
  },
  sample: { store: { text: "The spare key is with Ada, two doors down.\n\nBack at 6!", paper: 0, by: { name: "Mia", color: "#e0663a" } } },
};

const PAPERS = [["#ffe27a", "#ffd257"], ["#ffc3a8", "#ffab8a"], ["#ffb8d2", "#fb9dc0"], ["#cdbcff", "#b8a2fb"], ["#a9dcff", "#8bcbfa"], ["#b6ecbf", "#98dfa6"], ["#f6f4ee", "#e9e6dc"]];

export default function Note({ width, height }) {
  const [words, setText] = useStore("text", "");
  const [index, setPaper] = useStore("paper", 0);
  const [by, setBy] = useStore("by", null);
  const [over, setOver] = useState(false);
  const text = String(words ?? ""), paper = PAPERS[+index] ? +index : 0;
  const [a, b] = PAPERS[paper], long = text.length > 160 ? 14 : text.length > 60 ? 16.5 : 20;
  const fold = 26;
  const draw = (c, { w, h }) => {
    const g = c.createLinearGradient(0, 0, 0, h), r = 5;
    g.addColorStop(0, a);
    g.addColorStop(1, b);
    c.fillStyle = "black/16";
    c.beginPath();
    c.roundRect(3, 6, w - 6, h - 7, r);
    c.fill();
    c.fillStyle = g;
    c.beginPath();
    c.moveTo(r, 0);
    c.lineTo(w - r, 0);
    c.quadraticCurveTo(w, 0, w, r);
    c.lineTo(w, h - fold - 3);
    c.lineTo(w - fold, h - 3);
    c.lineTo(r, h - 3);
    c.quadraticCurveTo(0, h - 3, 0, h - 3 - r);
    c.lineTo(0, r);
    c.quadraticCurveTo(0, 0, r, 0);
    c.fill();
    c.fillStyle = "black/14";
    c.beginPath();
    c.moveTo(w, h - fold - 3);
    c.lineTo(w - fold, h - 3);
    c.lineTo(w - fold + 3, h - fold);
    c.closePath();
    c.fill();
  };
  return (
    <Box onHover={setOver}>
      <Canvas draw={draw} />
      <Col p={16} pb={12} gap={6}>
        <TextArea plain focus flex={1} size={long} weight="medium" color="#2b2618" placeholder="Write a note" value={text} onChange={(t, e) => { setText(t); if (e?.by) setBy({ name: e.by.name, color: e.by.color }); }} />
        <Row h={20} align="center" gap={6}>
          {over ? PAPERS.map((p, i) => <Box key={i} w={15} h={15} radius={8} bg={p[1]} border={i === paper ? "#2b2618" : "#2b2618/30"} borderW={i === paper ? 2 : 1} onClick={() => setPaper(i)} />)
            : by != null && text && <Text size="sm" weight="medium" color="#2b2618/55">{String(typeof by === "string" ? by : by.name ?? "")}</Text>}
        </Row>
      </Col>
    </Box>
  );
}
