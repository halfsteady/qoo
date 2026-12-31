// Where widgets are found and asked for, and those that are there already; and for admins, how
// they are made and what was asked for.
export const widget = { name: "Widgets", size: [860, 640] };

const IDEAS = ["A countdown to Friday 5 pm", "Rain in the next two hours", "Flights over my city", "A habit tracker with streaks", "The exchange rate CAD to EUR",
  "World clocks for my team", "What Hacker News is reading", "A whiteboard for all of us", "The moon tonight", "Water I drank today"];

const says = (w) => (w.name + " " + (w.about ?? "") + " " + w.id).toLowerCase();

function cardWidth(width, minimum) {
  const cols = Math.max(1, Math.floor((width + 14) / (minimum + 14)));
  return Math.floor((width - (cols - 1) * 14) / cols);
}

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

function Brought({ b, width }) {
  const narrow = width < 620, Layout = narrow ? Col : Row, wide = Math.min(320, width - 32), tall = narrow ? 140 : 240;
  const k = Math.min((wide - 20) / b.size[0], (tall - 20) / b.size[1], 1);
  return (
    <Layout gap={18} p={16} radius={16} bg="text/6" border="accent/40">
      <Box w={wide} h={tall} radius={12} bg={["#2b3a5e", "#54416f"]} angle={135} align="center" justify="center"><Image src={b.picture} w={b.size[0] * k} h={b.size[1] * k} fit="contain" /></Box>
      <Col flex={narrow ? 0 : 1} gap={8}>
        <Text size="lg" weight="semibold">{b.name}</Text><Text color="dim">{b.about}</Text>
        <Divider />
        {b.hosts.length ? <Row gap={8} align="start"><Icon name="globe" size={16} color="warn" /><Text flex={1}>It reads from {b.hosts.join(", ")}. Anything else it has to ask for.</Text></Row>
          : <Row gap={8} align="center"><Icon name="shield-check" size={16} color="good" /><Text flex={1}>It reads nothing from the network.</Text></Row>}
        {b.qoo && <Row gap={8} align="start"><Icon name="app-window" size={16} color="warn" /><Text flex={1}>It reads the names of the windows open on its desktop, and who is here{b.hosts.length ? `, and could tell ${b.hosts.length > 1 ? "them" : b.hosts[0]}` : ""}.</Text></Row>}
        <Text size="sm" color="faint" lines={2}>{b.link ?? "From what you pasted"}</Text>
        <Spacer />
        <Row gap={8}><Button kind="primary" icon="plus" onClick={() => hub({ op: "add-link" })}>Add it</Button></Row>
      </Col>
    </Layout>
  );
}

// What it takes before one can be made, and to look whether it is there now.
function Needs({ needs, compact }) {
  const Layout = compact ? Col : Row;
  return <Layout gap={compact ? 8 : 12} align="start">
    <Row flex={compact ? 0 : 1} gap={8} align="start"><Icon name={needs.try === undefined ? "lock" : "unplug"} size={15} color="warn" mt={1} /><Text size="sm" color="dim" flex={1} lines={6}>{needs.text}</Text></Row>
    {needs.look && <Button size="sm" icon="rotate-cw" onClick={() => hub({ op: "check" })}>Check again</Button>}
  </Layout>;
}

function Add({ now, width, compact }) {
  const [text, setText] = useState(""), [tab, setTab] = useState("All");
  const ideas = useMemo(() => IDEAS.map((t) => [Math.random(), t]).sort((a, b) => a[0] - b[0]).map((x) => x[1]).slice(0, 3), []);
  const shared = /^https?:\/\/\S+$|export default/.test(text.trim());
  const none = now.maker === false, ready = text.trim() && (shared || !none); // (as long as nobody knows yet, it can be asked for)
  const go = () => { if (ready) hub({ op: "ask", text }); };
  const words = shared ? [] : text.toLowerCase().split(/\s+/).filter(Boolean);
  const mine = now.widgets.filter((w) => w.mine), all = tab === "All" ? now.widgets : tab === "Yours" ? mine : now.widgets.filter((w) => w.kind === tab);
  const tabs = ["All", ...(mine.length ? ["Yours"] : []), ...new Set(now.widgets.filter((w) => !w.mine && w.kind).map((w) => w.kind))];
  const found = words.length ? all.filter((w) => words.some((x) => x.length > 2 && says(w).includes(x))) : all;
  const wide = cardWidth(width, 250);
  const Categories = compact ? Col : Row;
  return (
    <Col flex={1} gap={16}>
      <Col gap={12} p={4}>
        <Text size="2xl" weight="semibold">What do you want here?</Text>
        <Field focus size={16} h={52} minH={52} px={16} radius={16} icon={none ? "search" : "sparkles"} value={text} onChange={setText} onSubmit={go} border={none ? "text/16" : "accent/55"}
          placeholder={none ? (width < 650 ? "Find or paste one" : "Find one below, or paste one that somebody shared") : width < 650 ? "Describe or paste" : "Say it in your own words, or paste one that somebody shared"}>
          {(shared || !none) && <Button kind="primary" icon="arrow-up" disabled={!ready} onClick={go}>{shared ? "Preview" : "Make it"}</Button>}
        </Field>
        {now.trouble ? <Text color="warn">{now.trouble}</Text>
          : shared ? <Text size="sm" color="dim">Review the widget before adding it.</Text>
          : none ? <Needs needs={now.needs} compact={compact} />
          : now.maker === undefined || now.maker === null ? <Box h={26} />
          : <Row gap={8} align="center" clip><Text size="sm" color="faint">Such as</Text>{ideas.slice(0, Math.max(1, Math.floor((width - 58) / 215))).map((t) => <Row key={t} h={26} px={11} radius={13} bg="text/7" align="center" onClick={() => setText(t)}><Text size="sm" color="dim" lines={1}>{t}</Text></Row>)}</Row>}
      </Col>
      {now.page && <Row gap={14} p={16} radius={16} bg="text/6" border="accent/40" align="center">
        <Icon name="panel-top" size={22} color="accent" /><Col flex={1} gap={2}><Text weight="semibold">{now.page.host} is a page, not a widget</Text><Text size="sm" color="dim">It can lie on the desktop as it is, in a browser without anything around it.</Text></Col>
        <Button kind="primary" icon="plus" onClick={() => hub({ op: "add-page" })}>Put it there</Button></Row>}
      {now.brought ? <Scroll flex={1} pb={24}><Brought b={now.brought} width={width} /></Scroll> : <>
        <Categories align={compact ? "start" : "center"} gap={compact ? 6 : 2}><Text weight="semibold">{words.length && found.length ? "Or one of these" : "Ready to use"}</Text>{!compact && <Spacer />}
          <Row wrap gap={2}>
            {tabs.map((t) => <Row key={t} h={27} px={compact ? 7 : 11} radius={14} align="center" bg={t === tab ? "accent/26" : undefined} onClick={() => setTab(t)}><Text size="sm" weight="medium" color={t === tab ? "accent" : "dim"}>{t}</Text></Row>)}
          </Row>
        </Categories>
        <Scroll flex={1} pb={24}>
          {found.length === 0 && !now.waiting && <Text color="dim">{!words.length ? "No widgets in this category." : none ? "No matches. Try another search or clear the field to see all widgets." : "No matches. Press Enter to request a new widget."}</Text>}
          <Row wrap gap={14}>{found.map((w) => <Card key={w.id} w={w} width={wide} />)}</Row>
        </Scroll></>}
    </Col>
  );
}

const Head = ({ children, more }) => <Row align="baseline" gap={8} pt={4}><Text weight="semibold">{children}</Text>{more && <Text size="sm" color="faint">{more}</Text>}</Row>;
const Pill = ({ on, icon, children, onClick, compact }) => <Row h={32} px={compact ? 9 : 13} gap={7} radius={16} align="center" bg={on ? "accent/22" : undefined} onClick={onClick}>
  {!compact && <Icon name={icon} size={15} color={on ? "accent" : "dim"} />}<Text size={13} weight="medium" color={on ? "accent" : "dim"} lines={1}>{children}</Text></Row>;

// ---- those that are on the desktops

const STATES = { making: ["being made", "accent"], trial: ["on trial", "accent"], broken: ["does not work", "bad"] };

function There({ w, width }) {
  const [over, setOver] = useState(false), state = STATES[w.state];
  return (
    <Col w={width} radius={14} bg={over ? "text/9" : "text/5"} border={over ? "accent/60" : "text/8"} onHover={setOver} onClick={() => hub({ op: "go", window: w.window })} quiet>
      <Box h={132} radius={[14, 14, 0, 0]} bg={["#2b3a5e", "#54416f"]} angle={135} align="center" justify="center" clip>
        {w.picture ? <Image src={"now:" + w.id} w={width - 24} h={114} fit="contain" /> : <Icon name={w.icon} size={34} color="white/60" />}
        {over && <Row top={48} left={(width - 92) / 2} w={92} h={34} radius={17} bg="accent" gap={6} align="center" justify="center"><Icon name="arrow-up-right" size={15} color="#10131a" /><Text size="sm" weight="semibold" color="#10131a">Go to it</Text></Row>}
      </Box>
      <Row pl={12} pr={6} h={40} gap={7} align="center">
        <Icon name={w.icon} size={15} color="accent" />
        <Col flex={1}>
          <Text weight="medium" lines={1}>{w.name}</Text>
          {w.agent && <Text size="xs" color="dim" lines={1} tip={"Made by agent " + w.agent}>by {w.agent}</Text>}
        </Col>
        {state && <Text size="xs" color={state[1]} lines={1}>{state[0]}</Text>}
        {w.all && !w.here && <Button size="sm" kind="quiet" icon="log-in" tip="Bring it here" onClick={() => hub({ op: "bring", window: w.window })} />}
        {w.all && w.id && <Button size="sm" kind="quiet" icon="trash-2" tip="Take it away. It can be put back for a week" onClick={() => hub({ op: "take", window: w.window, id: w.id })} />}
      </Row>
    </Col>
  );
}

function On({ now, width }) {
  const [text, setText] = useState(""), all = now.on, words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const found = (all ?? []).filter((w) => words.every((x) => (w.name + " " + w.where).toLowerCase().includes(x)));
  const wide = cardWidth(width, 200);
  const places = [...new Set(found.map((w) => w.where))], named = (w) => words.every((x) => w.name.toLowerCase().includes(x)), gone = (now.gone ?? []).filter(named), held = (now.held ?? []).filter(named);
  return (
    <Col flex={1} gap={12}>
      <Field focus h={40} minH={40} px={14} radius={13} icon="search" value={text} onChange={setText} onSubmit={() => found[0] && hub({ op: "go", window: found[0].window })} placeholder="Find one by its name, or by its desktop" />
      {now.trouble && <Text color="warn">{now.trouble}</Text>}
      <Scroll flex={1} pb={24} gap={10}>
        {all && !found.length && <Text color="dim">{words.length ? "There is none called that on a desktop you can see." : "There are none on the desktops yet."}</Text>}
        {places.map((p) => {
          const those = found.filter((w) => w.where === p);
          return <Col key={p} gap={8}><Head more={those[0].here ? "you are here" : undefined}>{p}</Head>
            <Row wrap gap={14}>{those.map((w) => <There key={w.window} w={w} width={wide} />)}</Row></Col>;
        })}
        {held.length > 0 && <Col gap={2} pt={6}><Head more="the desktop they were on is not known here">Kept back</Head>
          {held.map((w) => <Row key={w.id} h={36} gap={9} px={8} align="center"><Icon name={w.icon} size={15} color="dim" /><Text lines={1} color="dim" flex={1}>{w.name}</Text>
            <Button size="sm" icon="arrow-down-to-line" onClick={() => hub({ op: "put-here", id: w.id })}>Put it here</Button></Row>)}</Col>}
        {gone.length > 0 && <Col gap={2} pt={6}><Head more="kept for a week">Taken away</Head>
          {gone.map((w) => <Row key={w.id} h={36} gap={9} px={8} align="center"><Icon name={w.icon} size={15} color="dim" /><Text lines={1} color="dim">{w.name}</Text><Text size="sm" color="faint" flex={1}>{format.ago(w.at * 1000)}</Text>
            <Button size="sm" icon="undo-2" onClick={() => hub({ op: "put-back", id: w.id })}>Put it back</Button></Row>)}</Col>}
      </Scroll>
    </Col>
  );
}

// ---- what was asked for (admins)

const DID = { made: ["sparkles", "asked for"], changed: ["pencil", "had it changed"], repaired: ["wrench", "had it repaired"], added: ["plus", "added"], removed: ["trash-2", "took away"], back: ["undo-2", "put back"],
  saved: ["bookmark", "saved"], forgotten: ["bookmark-x", "took off the list"], shared: ["share-2", "shared"], allowed: ["shield-check", "allowed"], refused: ["shield-x", "refused"], settings: ["settings", "changed the settings"] };
const ENDS = { kept: ["Kept", "good"], trial: ["On trial", "accent"], dismissed: ["Dismissed", "faint"], undone: ["Undone", "faint"], stopped: ["Stopped", "faint"], failed: ["Did not work", "bad"], making: ["Being made", "accent"] };
const money = (c) => (c >= 0.1 ? "$" + c.toFixed(2) : "$" + c.toFixed(3));
const Sum = ({ children, label, tip }) => <Col px={10} py={10} radius={12} bg="text/5" gap={1} tip={tip}><Text size="lg" weight="semibold" tabular lines={1}>{children}</Text><Text size="sm" color="dim" lines={1}>{label}</Text></Col>;

function Entry({ a, there, open, onOpen }) {
  const [icon, did] = DID[a.what] ?? ["circle", a.what], asked = a.model !== undefined, end = ENDS[a.end];
  const facts = asked ? [a.waited && a.waited + " s", a.model + ", " + a.effort, a.cost > 0 && money(a.cost), a.times > 1 && `took ${a.times} tries`].filter(Boolean).join("  ·  ") : "";
  return (
    <Col radius={10} bg={open ? "text/6" : undefined} onClick={onOpen} px={10} py={8} gap={6} quiet={open}>
      <Row gap={11} align="center">
        <Icon name={icon} size={16} color={asked ? "accent" : "dim"} />
        <Col flex={1} gap={1}>
          <Text lines={open ? 12 : 1}>{asked ? a.text : `${a.name ?? "Widgets"}${a.text ? ": " + a.text : ""}`}</Text>
          <Text size="sm" color="dim" lines={1}>{[(a.who ?? "The command line") + " " + did + (asked && a.name ? " “" + a.name + "”" : ""), format.ago(a.at * 1000)].join("  ·  ")}</Text>
        </Col>
        {end && <Text size="sm" weight="medium" color={end[1]}>{end[0]}</Text>}
      </Row>
      {open && (facts || a.why || there) && <Row gap={10} pl={27} align="center"><Col flex={1} gap={2}>{a.why && <Text size="sm" color="bad" lines={4}>{a.why}</Text>}{facts && <Text size="sm" color="dim" lines={2}>{facts}</Text>}</Col>
        {there && <Button size="sm" icon="arrow-up-right" onClick={() => hub({ op: "go", window: there })}>Go to it</Button>}</Row>}
    </Col>
  );
}

function Past({ now, width }) {
  const [only, setOnly] = useState("Everything"), [open, setOpen] = useState(null), [sure, setSure] = useState(false), all = now.history, sums = now.sums ?? {};
  const shown = (all ?? []).filter((a) => only === "Everything" || a.model !== undefined);
  return (
    <Col flex={1} gap={12}>
      <Grid cols={width < 680 ? 2 : 4} gap={10}>
        <Sum label="asked for">{sums.asked ?? "…"}</Sum><Sum label="kept">{sums.kept ?? "…"}</Sum><Sum label="the usual wait">{sums.seconds ? sums.seconds + " s" : "…"}</Sum>
        <Sum label="at the prices of the API" tip="With an account that claude is signed in to it is not charged: it counts on what that account may use">{sums.cost === undefined ? "…" : money(sums.cost)}</Sum>
      </Grid>
      <Row align="center"><Choice size="sm" w={200} options={["Everything", "Asked for"]} value={only} onChange={setOnly} /><Spacer />
        {shown.length > 0 && <Button size="sm" kind={sure ? "danger" : "quiet"} onClick={() => { if (sure) hub({ op: "forget-history" }); setSure(!sure); }}>{sure ? "Forget all of it" : "Clear…"}</Button>}</Row>
      <Scroll flex={1} pb={24} gap={1}>
        {all && !shown.length && <Text color="dim">Nothing yet. What is asked for from now on is here, with who it was and what became of it.</Text>}
        {shown.map((a) => <Entry key={a.n} a={a} there={(now.there ?? {})[a.id]} open={open === a.n} onOpen={() => setOpen(open === a.n ? null : a.n)} />)}
      </Scroll>
    </Col>
  );
}

// ---- how they are made (admins)

const ABOUT = { "claude-sonnet-5-6": "For everyday widgets", "claude-opus-5-6": "For complex widgets", "claude-fable-5-2": "For demanding tasks", "claude-haiku-5-5": "For simple widgets" };
const EFFORT = { low: "A quick response for most widgets.", medium: "Allows more time for planning.", high: "Useful for widgets with several parts.", xhigh: "Complex requests may take several minutes.", max: "The longest wait and the highest usage." };
function Part({ name, about, children, narrow }) {
  const Layout = narrow ? Col : Row;
  return <Layout gap={narrow ? 8 : 20} py={13} align={narrow ? "stretch" : "start"}>
    <Col w={narrow ? undefined : 190} gap={3} pt={5}><Text weight="medium">{name}</Text>{about && <Text size="sm" color="dim" lines={5}>{about}</Text>}</Col>
    <Col flex={narrow ? 0 : 1} gap={8}>{children}</Col>
  </Layout>;
}

function account(s) { // what `claude` said of itself
  if (s === undefined) return ["loader-circle", "dim", "Checking your account…"];
  if (s === null) return ["circle-alert", "warn", "Claude Code does not say whether it is signed in. Try it below."];
  if (!s.signed) return ["unplug", "warn", "Claude Code is not signed in."];
  if (s.how === "api_key") return ["key-round", "good", "Requests use the API key from the environment where qoo started."];
  if (s.how === "claude.ai") return ["circle-check", "good", `Signed in${s.plan ? " with a " + s.plan[0].toUpperCase() + s.plan.slice(1) + " plan" : ""}. Requests count toward your plan’s usage limits.`];
  return ["circle-check", "good", "Signed in (" + s.how + ")."];
}

function How({ now, width }) {
  const narrow = width < 680;
  const [key, setKey] = useState(""), [other, setOther] = useState(false), m = now.making;
  if (!m) return <Text color="dim">…</Text>;
  const needs = now.needs, with_key = m.account === "key", [icon, color, says] = account(now.signed_in), tried = now.tried, put = () => { if (key.trim()) { hub({ op: "key", value: key }); setKey(""); setOther(false); } };
  return (
    <Scroll flex={1} pb={24}>
      {now.trouble && <Text color="warn">{now.trouble}</Text>}
      <Part narrow={narrow} name="Account" about="Claude Code makes custom widgets on this computer.">
        <Choice options={[{ value: "claude", label: "Signed-in account" }, { value: "key", label: "An API key" }]} value={with_key || other ? "key" : "claude"}
          onChange={(v) => { if (v === "key" && !m.key) return setOther(true); setOther(false); if (v !== m.account) hub({ op: "making", account: v }); }} />
        {needs?.try !== undefined && <Needs needs={needs} compact={narrow} />}
        {!with_key && !other && !needs && <Row gap={8} align="start"><Icon name={icon} size={15} color={color} mt={1} /><Text size="sm" color="dim" flex={1} lines={3}>{says}</Text></Row>}
        {(with_key || other) && (m.key ? <Row gap={10} align="center"><Icon name="key-round" size={15} color="good" /><Text size="sm" font="mono" flex={1}>{m.key}</Text><Button size="sm" kind="quiet" onClick={() => { setOther(false); hub({ op: "key", value: "" }); }}>Take it out</Button></Row>
          : <Field secret focus icon="key-round" value={key} onChange={setKey} onSubmit={put} placeholder="Paste a key: sk-ant-…"><Button size="sm" kind="primary" disabled={!key.trim()} onClick={put}>Use it</Button></Field>)}
        {(with_key || other) && <Text size="sm" color="faint" lines={narrow ? 4 : 2}>It stays on this computer, in a file that only whoever runs qoo can read. What is asked for is charged to that key.</Text>}
      </Part>
      <Divider />
      <Part narrow={narrow} name="Model" about="Choose a model for custom widgets.">
        <Grid cols={width < 480 ? 1 : 2} gap={8}>{m.models.map(([id, name]) => <Row key={id} px={12} py={9} gap={10} radius={11} align="center" bg={id === m.model ? "accent/16" : "text/5"} border={id === m.model ? "accent/70" : "text/8"} onClick={() => id !== m.model && hub({ op: "making", model: id })}>
          <Col flex={1} gap={1}><Text weight="medium" lines={1}>{name}</Text><Text size="sm" color="dim" lines={1}>{ABOUT[id] ?? "Chosen by its name"}</Text></Col>{id === m.model && <Icon name="check" size={16} color="accent" />}</Row>)}</Grid>
      </Part>
      <Divider />
      <Part narrow={narrow} name="Effort" about="How much time to spend on a request.">
        <Choice size={narrow ? "sm" : "md"} options={m.efforts.map((e) => ({ value: e, label: e === "xhigh" ? "Very high" : e[0].toUpperCase() + e.slice(1) }))} value={m.effort} onChange={(effort) => effort !== m.effort && hub({ op: "making", effort })} />
        <Text size="sm" color="dim" lines={2}>{EFFORT[m.effort]}</Text>
      </Part>
      <Divider />
      <Part narrow={narrow} name="Who may ask" about="Adding a ready one is for everybody who may open things here.">
        <Choice options={["Everybody", "Admins only"]} value={now.only_admins ? "Admins only" : "Everybody"} onChange={(v) => hub({ op: "who-may-ask", value: v === "Everybody" ? "all" : "admins" })} />
      </Part>
      <Divider />
      <Part narrow={narrow} name="Does it work?" about="Ask for a one-word reply using these settings.">
        <Row gap={12} align="center"><Button icon="zap" disabled={!!now.trying || needs?.try === false} onClick={() => hub({ op: "try-out" })}>{now.trying ? "Asking…" : "Try it"}</Button>
          {needs?.try === false ? <Text size="sm" color="dim" flex={1} lines={2}>Not before the account is set up.</Text> : tried && <Text size="sm" color={tried.well ? "good" : "bad"} flex={1} lines={6}>{tried.well ? `It answered in ${tried.seconds} s.` : needs ? "It was not let in: see Account." : tried.why}</Text>}</Row>
      </Part>
    </Scroll>
  );
}

export default function Gallery({ settings, width }) {
  const now = settings.now ?? { widgets: [], waiting: true }; // (one can type at once, before it is known what there is)
  const [want, setWant] = useState(null), view = want && want.over === settings.now ? want.view : now.view ?? "add"; // (until it is there)
  const go = (v) => { if (v !== view) { setWant({ view: v, over: settings.now }); hub({ op: "view", view: v }); } };
  const compact = width < 600, pad = compact ? 14 : 24;
  const View = { on: On, history: Past, settings: How }[view] ?? Add;
  return (
    <Col flex={1} px={pad} pt={14} gap={14}>
      <Row gap={4} align="center">
        <Pill compact={compact} icon="plus" on={view === "add"} onClick={() => go("add")}>{compact ? "Add" : "Add one"}</Pill>
        <Pill compact={compact} icon="layout-grid" on={view === "on"} onClick={() => go("on")}>{(compact ? "Desktops" : "On the desktops") + (now.count ? "  " + now.count : "")}</Pill>
        <Spacer />
        {now.admin && <Pill compact={compact} icon="history" on={view === "history"} onClick={() => go("history")}>History</Pill>}
        {now.admin && <Pill compact={compact} icon="settings" on={view === "settings"} onClick={() => go("settings")}>Settings</Pill>}
      </Row>
      <View now={view === (now.view ?? "add") ? now : { widgets: now.widgets }} width={width - 2 * pad} compact={compact} />
    </Col>
  );
}
