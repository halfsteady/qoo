export const widget = {
  name: "Board",
  about: "Cards in columns, to drag from one to the next. For a project you do together.",
  icon: "square-kanban",
  kind: "Together",
  size: [600, 380],
  accent: "#5cc8ff",
  settings: { columns: { label: "Columns", value: "To do, Doing, Done" } },
  keeps: {
    cards: {
      example: [{ id: 1, col: 0, text: "Buy paint", by: "Mia", color: "#ff8a5c" }, { id: 2, col: 1, text: "Sand the bench", by: "Theo", color: "#5cc8ff" }],
      about: "Give each card a unique id, text and a column number (col) starting at 0 on the left.",
    },
  },
  sample: {
    store: {
      cards: [
        { id: 1, col: 0, text: "Find a place for the bikes", by: "Mia", color: "#ff8a5c" }, { id: 2, col: 0, text: "Ask the neighbours about the fence", by: "Theo", color: "#5cc8ff" }, { id: 3, col: 0, text: "Choose tiles", by: "Ada", color: "#8be08b" },
        { id: 4, col: 1, text: "Paint the shed", by: "Theo", color: "#5cc8ff" }, { id: 5, col: 1, text: "Fix the gutter before the rain comes", by: "Mia", color: "#ff8a5c" },
        { id: 6, col: 2, text: "Order gravel", by: "Ada", color: "#8be08b" }, { id: 7, col: 2, text: "Measure the garden", by: "Mia", color: "#ff8a5c" },
      ],
    },
  },
};

const DOTS = ["text/45", "accent", "good", "warn", "purple"];

export default function Board({ settings, width }) {
  const [saved, setCards] = useStore("cards", []);
  const cards = (Array.isArray(saved) ? saved : []).filter((x) => x != null).map((x, i) => {
    const card = typeof x === "object" ? x : { text: x };
    return { ...card, id: card.id ?? "card-" + i, text: String(card.text ?? ""), col: Math.max(0, Math.trunc(card.col) || 0) };
  });
  const [adding, setAdding] = useState(null);
  const [held, setHeld] = useState({}); // by card: where it was taken up
  const names = settings.columns.split(",").map((s) => s.trim()).filter(Boolean).slice(0, 6);
  const wide = (width - 24 - (names.length - 1) * 10) / names.length;

  const drag = (card) => (e) => {
    const from = held[card.id];
    if (e.phase === "start") {
      if (from) return;
      const row = cards.filter((c) => c.col === card.col).indexOf(card);
      setHeld({ ...held, [card.id]: { by: e.by.id, color: e.by.color, col: card.col, row, target: card.col } });
      return;
    }
    if (from?.by !== e.by.id) return;
    const col = Math.max(0, Math.min(names.length - 1, from.col + Math.round(e.dx / (wide + 10))));
    // Moving a card into another column replaces the node that is hearing the drag.
    // Show the destination now, and change columns once the pointer lets go.
    if (e.phase === "end") {
      const { [card.id]: _, ...others } = held;
      setHeld(others);
      if (e.cancelled) return;
    } else {
      if (from.target !== col) setHeld({ ...held, [card.id]: { ...from, target: col } });
      if (col !== from.col) return;
    }
    const rest = cards.filter((c) => c !== card), there = rest.filter((c) => c.col === col);
    const row = Math.max(0, Math.min(there.length, from.row + Math.round(e.dy / 58)));
    const next = [...rest], before = there[row];
    next.splice(before ? next.indexOf(before) : next.length, 0, { ...card, col });
    if (next.some((c, i) => c.id !== cards[i].id || c.col !== cards[i].col)) setCards(next);
  };
  const add = (col) => (t, e) => {
    if (t.trim()) setCards([...cards, { id: Date.now(), col, text: t.trim(), by: e.by.name, color: e.by.color }]);
    if (!t.trim()) setAdding(null);
  };
  return (
    <Row p={12} gap={10}>
      {names.map((name, col) => {
        const own = cards.filter((c) => Math.min(c.col, names.length - 1) === col);
        const target = Object.values(held).find((h) => h.target === col && h.col !== col);
        return (
          <Col key={col} w={wide} radius={13} bg="text/4" border={target?.color} p={8} gap={7}>
            <Row align="center" gap={8} px={5} h={26}>
              <Box w={8} h={8} radius={4} bg={DOTS[col % DOTS.length]} />
              <Text size={13} weight="semibold" flex={1} lines={1}>{name}</Text>
              <Text size="sm" color="faint" tabular>{own.length || ""}</Text>
              <Button size="sm" h={22} w={22} kind="quiet" icon="plus" tip="Another card" onClick={() => setAdding(adding === col ? null : col)} />
            </Row>
            <Scroll flex={1} gap={6}>
              {own.map((c) => <Card key={c.id} c={c} held={held[c.id]} drag={drag(c)} remove={() => setCards(cards.filter((x) => x !== c))} />)}
              {adding === col && <Input focus onSubmit={add(col)} placeholder="Say what, then Enter" />}
            </Scroll>
          </Col>
        );
      })}
    </Row>
  );
}

function Card({ c, held, drag, remove }) {
  const [over, setOver] = useState(false);
  return (
    <Row p={10} gap={8} minH={42} radius={10} bg={held ? "accent/20" : "text/8"} border={held ? held.color : "text/6"} align="center" cursor="grab" onHover={setOver} onDrag={drag} shadow={!!held}>
      <Box w={3} self="stretch" radius={2} bg={c.color ?? "accent"} tip={c.by && "From " + c.by} />
      <Text size={13.5} flex={1} lines={4} lineHeight={1.3}>{c.text}</Text>
      {over && !held && <Button size="sm" h={20} w={20} kind="quiet" icon="x" onClick={remove} />}
    </Row>
  );
}
