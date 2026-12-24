// Where widgets are found, and asked for.
export const widget = { name: "Add a widget", size: [840, 620] };

const IDEAS = ["A countdown to Friday 5 pm", "Rain in the next two hours", "Flights over my city", "A habit tracker with streaks", "The exchange rate CAD to EUR",
  "World clocks for my team", "What Hacker News is reading", "A whiteboard for all of us", "The moon tonight", "Water I drank today"];

const says = (w) => (w.name + " " + (w.about ?? "") + " " + w.id).toLowerCase();

function Card({ w, width }) {
  const [over, setOver] = useState(false);
  const [a, b] = w.size ?? [300, 200], room = [width - 28, 134], k = Math.min(room[0] / a, room[1] / b, 1);
  return (
    <Col w={width} radius={14} bg={over ? "text/9" : "text/5"} border={over ? "accent/60" : "text/8"} onHover={setOver} onClick={() => hub({ op: "add", id: w.id })} quiet>
      <Box h={158} radius={[14, 14, 0, 0]} bg={["#2b3a5e", "#54416f"]} angle={135} align="center" justify="center" clip>
        <Image src={"preview:" + w.id} w={Math.round(a * k)} h={Math.round(b * k)} fit="contain" />
      </Box>
      <Col px={12} py={10} gap={2}>
        <Row gap={7} align="center" h={24}><Icon name={w.icon ?? "square"} size={15} color="accent" /><Text weight="semibold" lines={1} flex={1}>{w.name}</Text>
          {over && w.mine && <Button size="sm" kind="quiet" icon="trash-2" tip="Take it off this list" onClick={() => hub({ op: "forget", id: w.id })} />}
          {over && <Row h={22} px={9} radius={11} bg="accent" align="center"><Text size="xs" weight="semibold" color="#10131a">Add</Text></Row>}
        </Row>
        <Text size="sm" color="dim" lines={2} h={34}>{w.about}</Text>
      </Col>
    </Col>
  );
}

function Brought({ b }) {
  const k = Math.min(300 / b.size[0], 220 / b.size[1], 1);
  return (
    <Row gap={18} p={16} radius={16} bg="text/6" border="accent/40">
      <Box w={320} h={240} radius={12} bg={["#2b3a5e", "#54416f"]} angle={135} align="center" justify="center"><Image src={b.picture} w={b.size[0] * k} h={b.size[1] * k} fit="contain" /></Box>
      <Col flex={1} gap={8}>
        <Text size="lg" weight="semibold">{b.name}</Text><Text color="dim">{b.about}</Text>
        <Divider />
        {b.hosts.length ? <Row gap={8} align="start"><Icon name="globe" size={16} color="warn" /><Text flex={1}>It reads from {b.hosts.join(", ")}. Anything else it has to ask for.</Text></Row>
          : <Row gap={8} align="center"><Icon name="shield-check" size={16} color="good" /><Text flex={1}>It reads nothing from the network.</Text></Row>}
        {b.qoo && <Row gap={8} align="start"><Icon name="app-window" size={16} color="warn" /><Text flex={1}>It reads the names of the windows open on its desktop, and who is here{b.hosts.length ? `, and could tell ${b.hosts.length > 1 ? "them" : b.hosts[0]}` : ""}.</Text></Row>}
        <Text size="sm" color="faint" lines={2}>{b.link ?? "From what you pasted"}</Text>
        <Spacer />
        <Row gap={8}><Button kind="primary" icon="plus" onClick={() => hub({ op: "add-link" })}>Add it</Button></Row>
      </Col>
    </Row>
  );
}

export default function Gallery({ settings, width }) {
  const now = settings.now ?? { widgets: [], maker: true, waiting: true }; // (one can type at once, before it is known what there is)
  const [text, setText] = useState(""), [tab, setTab] = useState("All");
  const ideas = useMemo(() => IDEAS.map((t) => [Math.random(), t]).sort((a, b) => a[0] - b[0]).map((x) => x[1]).slice(0, 3), []);
  const go = () => { if (text.trim()) hub({ op: "ask", text }); };
  const words = /^https?:|export default/.test(text.trim()) ? [] : text.toLowerCase().split(/\s+/).filter(Boolean);
  const mine = now.widgets.filter((w) => w.mine), all = tab === "All" ? now.widgets : tab === "Yours" ? mine : now.widgets.filter((w) => w.kind === tab);
  const tabs = ["All", ...(mine.length ? ["Yours"] : []), ...new Set(now.widgets.filter((w) => !w.mine && w.kind).map((w) => w.kind))];
  const found = words.length ? all.filter((w) => words.some((x) => x.length > 2 && says(w).includes(x))) : all;
  const cols = Math.max(2, Math.floor((width - 40) / 260)), wide = Math.floor((width - 48 - (cols - 1) * 14) / cols);
  return (
    <Col flex={1} px={24} pt={24} gap={16}>
      <Col gap={12} p={4}>
        <Text size="2xl" weight="semibold">What do you want here?</Text>
        <Field focus size={16} h={52} minH={52} px={16} radius={16} icon="sparkles" value={text} onChange={setText} onSubmit={go} border="accent/55" placeholder="Say it in your own words, or paste one that somebody shared">
          <Button kind="primary" icon="arrow-up" disabled={!text.trim() || !now.maker} onClick={go} tip={now.maker ? undefined : "This needs the claude program, signed in, and may be for admins only"}>Make it</Button>
        </Field>
        {now.trouble ? <Text color="warn">{now.trouble}</Text>
          : <Row gap={8} align="center" clip><Text size="sm" color="faint">Such as</Text>{ideas.map((t) => <Row key={t} h={26} px={11} radius={13} bg="text/7" align="center" onClick={() => setText(t)}><Text size="sm" color="dim" lines={1}>{t}</Text></Row>)}</Row>}
      </Col>
      {now.page && <Row gap={14} p={16} radius={16} bg="text/6" border="accent/40" align="center">
        <Icon name="panel-top" size={22} color="accent" /><Col flex={1} gap={2}><Text weight="semibold">{now.page.host} is a page, not a widget</Text><Text size="sm" color="dim">It can lie on the desktop as it is, in a browser without anything around it.</Text></Col>
        <Button kind="primary" icon="plus" onClick={() => hub({ op: "add-page" })}>Put it there</Button></Row>}
      {now.brought ? <Brought b={now.brought} /> : <>
        <Row align="center" gap={2}><Text weight="semibold">{words.length && found.length ? "Or one of these" : "Ready to use"}</Text><Spacer />
          {tabs.map((t) => <Row key={t} h={27} px={11} radius={14} align="center" bg={t === tab ? "accent/26" : undefined} onClick={() => setTab(t)}><Text size="sm" weight="medium" color={t === tab ? "accent" : "dim"}>{t}</Text></Row>)}</Row>
        <Scroll flex={1} pb={24}>
          {found.length === 0 && !now.waiting && <Text color="dim">{words.length ? "None of those is like it. Press Enter, and it is made." : "Nothing here yet."}</Text>}
          <Row wrap gap={14}>{found.map((w) => <Card key={w.id} w={w} width={wide} />)}</Row>
        </Scroll></>}
    </Col>
  );
}
