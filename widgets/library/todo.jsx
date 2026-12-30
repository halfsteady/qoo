export const widget = {
  name: "To-do",
  about: "A list for everybody here: it shows who added what, and who got it done.",
  icon: "list-checks",
  kind: "Together",
  size: [300, 360],
  accent: "#7c9cff",
  settings: { title: { label: "What it is called", value: "To-do" }, sink: { label: "What is done goes to the end", value: true } },
  keeps: {
    items: {
      example: [{ id: 1, text: "Buy seeds", by: "Mia", color: "#ff8a5c" }, { id: 2, text: "Fill the pots", done: { by: "Theo", color: "#5cc8ff" } }],
      about: "Give each task a unique id and text, and omit done until someone checks it off.",
    },
  },
  sample: {
    store: {
      items: [
        { id: 1, text: "Book the train to Lisbon", by: "Mia", color: "#ff8a5c" },
        { id: 2, text: "Send Theo the drawings", by: "Theo", color: "#5cc8ff" },
        { id: 3, text: "Water the plants", by: "Mia", color: "#ff8a5c" },
        { id: 4, text: "Pick a name for the boat", by: "Ada", color: "#8be08b" },
        { id: 5, text: "Return the library books", done: { by: "Theo", color: "#5cc8ff" } },
        { id: 6, text: "Call the plumber", done: { by: "Mia", color: "#ff8a5c" } },
      ],
    },
  },
};

function Item({ item, dragged, set, remove, drag }) {
  const [over, setOver] = useState(false);
  const done = !!item.done, who = item.done || item;
  return (
    <Row gap={10} py={5} px={6} mx={-6} radius={9} align="center" bg={dragged ? "accent/22" : over ? "text/6" : undefined} onHover={setOver}>
      <Checkbox round value={done} onChange={(on, e) => set({ done: on ? { by: e.by.name, color: e.by.color, at: Date.now() } : undefined })} />
      <Text flex={1} lines={3} color={done ? "faint" : "text"} strike={done}>{item.text}</Text>
      {over || dragged ? (
        <Row align="center" gap={2}>
          <Box w={20} h={22} align="center" justify="center" cursor="grab" onDrag={drag}><Icon name="grip-vertical" size={15} color="faint" /></Box>
          <Button size="sm" h={22} w={22} kind="quiet" icon="x" tip="Take it off the list" onClick={remove} />
        </Row>
      ) : who.color && <Box w={8} h={8} mr={6} radius={4} bg={who.color} tip={(done ? "Done by " : "From ") + who.by} />}
    </Row>
  );
}

export default function Todo({ settings }) {
  const [saved, setItems] = useStore("items", []);
  const items = (Array.isArray(saved) ? saved : []).filter((x) => x != null).map((x, i) => {
    const item = typeof x === "object" ? x : { text: x };
    return { ...item, id: item.id ?? "item-" + i, text: String(item.text ?? "") };
  });
  const [held, setHeld] = useState(null); // { id, from, at }
  const left = items.filter((i) => !i.done).length;
  const shown = settings.sink ? [...items.filter((i) => !i.done), ...items.filter((i) => i.done)] : items;

  const add = (text, e) => {
    const lines = text.split("\n").map((l) => l.replace(/^\s*([-*•]|\[.?\]|\d+[.)])\s+/, "").trim()).filter(Boolean); // (a pasted list is a list)
    if (!lines.length) return;
    setItems([...items, ...lines.map((text, i) => ({ id: Date.now() + i / 100, text, by: e.by.name, color: e.by.color }))]);
  };
  const drag = (item) => (e) => {
    if (e.phase === "start") return setHeld({ id: item.id, from: shown.indexOf(item), at: shown.indexOf(item) });
    if (!held) return;
    const at = Math.max(0, Math.min(shown.length - 1, held.from + Math.round(e.dy / 34)));
    if (at !== held.at) {
      const next = shown.filter((i) => i !== item);
      next.splice(at, 0, item);
      setItems(next);
      setHeld({ ...held, at });
    }
    if (e.phase === "end") setHeld(null);
  };

  return (
    <Col p={16} gap={10}>
      <Row gap={9} align="center">
        <Icon name="list-checks" size={18} color="accent" />
        <Text size="md" weight="semibold" flex={1} lines={1}>{settings.title}</Text>
        {items.length > 0 && <Text size="sm" color="dim" tabular>{left ? `${left} left` : "All done"}</Text>}
      </Row>
      {items.length ? (
        <Scroll flex={1} gap={1}>
          {shown.map((i) => (
            <Item key={i.id} item={i} dragged={held?.id === i.id} drag={drag(i)}
              set={(v) => setItems(items.map((x) => (x === i ? { ...x, ...v } : x)))}
              remove={() => setItems(items.filter((x) => x !== i))} />
          ))}
        </Scroll>
      ) : (
        <Col flex={1} align="center" justify="center" gap={8}>
          <Icon name="circle-check-big" size={30} color="faint" stroke={1.6} />
          <Text color="dim">Nothing to do</Text>
        </Col>
      )}
      <Row gap={8} align="center">
        <Input flex={1} icon="plus" placeholder="Add something" onSubmit={add} />
        {items.length > left && <Button kind="quiet" icon="brush-cleaning" tip="Clear what is done" onClick={() => setItems(items.filter((i) => !i.done))} />}
      </Row>
    </Col>
  );
}
