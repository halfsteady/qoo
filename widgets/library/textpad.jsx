export const widget = {
  name: "Textpad",
  about: "Pages of plain text. Several people can write in one at the same time.",
  icon: "notebook-pen",
  kind: "Together",
  size: [380, 400],
  accent: "#f2c86b",
  settings: {
    font: { label: "Letters", type: "choice", options: ["Plain", "Code"], value: "Plain" },
    size: { label: "Size", type: "choice", options: [13, 15, 18], value: 15 },
  },
  keeps: {
    pages: { example: [{ id: "kit", text: "Packing list\nLantern and matches" }, { id: "route", text: "Route\nFollow the river to the bridge." }], about: "Each page has a unique id and takes its title from the first nonblank line." },
    at: { example: "route", about: "The id of the open page." },
  },
  sample: {
    store: {
      at: "a",
      pages: [
        { id: "a", text: "Trip to the coast\n\nLeave Friday after lunch, back on Monday.\n\nBring\n– the big tent\n– cards and the blue lamp\n– coffee, really\n\nMia has the keys. Theo asks about the dog on Thursday." },
        { id: "b", text: "Recipes" }, { id: "c", text: "Ideas" },
      ],
    },
  },
};

const title = (text) => text.split("\n").find((l) => l.trim())?.trim().replace(/^#+\s*/, "") || "New page";
const fresh = () => Date.now().toString(36);

export default function Textpad({ settings, width }) {
  const [saved, setPages] = useStore("pages", [{ id: "first", text: "" }]);
  const [at, setAt] = useStore("at", "first");
  const [sure, setSure] = useState(null);
  const pages = useMemo(() => {
    const list = Array.isArray(saved) ? saved.filter((p) => p != null) : [];
    if (!list.length) return [{ id: "first", text: "" }];
    const ids = new Set(list.map((p) => p.id));
    return list.map((p, i) => {
      let id = p.id;
      if (id == null || id === "") {
        id = `page-${i}`;
        while (ids.has(id)) id += "-";
      }
      const page = typeof p === "object" ? p : { text: p };
      return { ...page, id, text: String(page.text ?? "") };
    });
  }, [saved]);
  const page = pages.find((p) => p.id === at) ?? pages[0];
  const count = page.text.trim() ? page.text.trim().split(/\s+/).length : 0;

  const add = () => { const id = fresh(); setPages([...pages, { id, text: "" }]); setAt(id); };
  // Changing pages or editing the text requires a fresh confirmation.
  useEffect(() => { setSure(null); }, [page]);
  useEffect(() => {
    if (!sure) return;
    const timer = setTimeout(() => setSure(null), 3000);
    return () => clearTimeout(timer);
  }, [sure]);
  const remove = (e) => {
    if (page.text.trim() && sure !== e.by.id) { setSure(e.by.id); return; }
    const rest = pages.filter((p) => p !== page), next = rest.length ? rest : [{ id: fresh(), text: "" }];
    setPages(next);
    setAt(next[Math.max(0, pages.indexOf(page) - 1)]?.id ?? next[0].id);
  };

  return (
    <Col>
      <Row px={10} pt={10} gap={4} align="center">
        <Row flex={1} gap={3} clip align="center">
          {pages.map((p) => (
            <Row key={p.id} h={28} px={10} maxW={pages.length > 1 ? 130 : 240} shrink={1} radius={9} align="center" bg={p === page ? "text/12" : undefined} onClick={() => setAt(p.id)}>
              <Text size="sm" weight="medium" lines={1} color={p === page ? "text" : "dim"}>{title(p.text)}</Text>
            </Row>
          ))}
        </Row>
        <Button size="sm" kind="quiet" icon="plus" tip="Another page" onClick={add} />
      </Row>
      <TextArea key={page.id} focus plain flex={1} px={18} py={12} size={settings.size} mono={settings.font === "Code"} placeholder="Write something" value={page.text}
        onChange={(text) => setPages(pages.map((p) => (p === page ? { ...p, text } : p)))} />
      <Row px={10} pb={8} pt={4} align="center" gap={2}>
        <Text pl={8} size="xs" color="faint" tabular flex={1}>{count === 1 ? "1 word" : `${format.number(count)} words`}</Text>
        <Button size="sm" kind="quiet" icon="copy" tip="Copy all of it" disabled={!page.text} onClick={() => copy(page.text)} />
        <Button size="sm" kind={sure ? "danger" : "quiet"} icon="trash-2" tip={sure ? "Press again: this page goes" : "Remove this page"} onClick={remove} />
      </Row>
    </Col>
  );
}
