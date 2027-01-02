// Where widgets are found and asked for, and those that are there already; and for admins, how
// they are made and what was asked for.
export const widget = { name: "Widgets", size: [860, 640] };

const IDEAS = ["A countdown to Friday 5 pm", "Rain in the next two hours", "Flights over my city", "A habit tracker with streaks", "The exchange rate CAD to EUR",
  "World clocks for my team", "What Hacker News is reading", "A whiteboard for all of us", "The moon tonight", "Water I drank today"];

const OTHERS = "From others";

// ---- finding one by what somebody types

const plain = (text) => (text ?? "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, ""); // (with or without its accents)
const wordsOf = (text) => plain(text).split(/\s+/).filter(Boolean);
// One or two letters are the beginning of a word. (But where they are not ours they can be all of a name.)
const begins = (text, x) => (" " + text.replace(/[^\p{L}\p{N}]+/gu, " ")).includes(" " + x);
const has = (text, x) => (x.length > 2 || !/^[a-z0-9]+$/.test(x) ? text.includes(x) : begins(text, x));
const FILLING = new Set("the and for with that this what when where which who how from into over are all one some next new want would like please make show tell give have can you".split(" "));
const bare = (text) => plain(text).replace(/[^\p{L}\p{M}\p{N}]+/gu, "") || plain(text).trim(); // ("todo" is To-do)
// How well a name is what was typed: 0 it is that, 1 that is in it as it is, 2 all of the words are, 3 not.
function fit(name, text) {
  const words = wordsOf(text), n = plain(name);
  return bare(name) === bare(text) ? 0 : !words.every((x) => has(n, x)) ? 3 : n.includes(words.join(" ")) ? 1 : 2;
}
// All that have each of the words, those first whose name it is. Where there is none, and it can be a whole
// sentence that says what somebody would like: those that are nearest to that.
function search(all, text, { more = () => [], sentence } = {}) {
  const words = wordsOf(text);
  if (!words.length) return all;
  const those = all.map((w) => ({ w, name: plain(w.name), rest: plain(more(w).filter(Boolean).join(" ")), fit: fit(w.name, text) }));
  const found = those.filter((o) => o.fit < 3 || words.every((x) => has(o.name + " " + o.rest, x))).sort((a, b) => a.fit - b.fit);
  if (found.length || !sentence) return found.map((o) => o.w);
  for (const o of those) o.near = words.reduce((n, x) => n + (x.length < 3 || FILLING.has(x) ? 0 : begins(o.name, x) ? 3 : begins(o.rest, x) ? 1 : 0), 0);
  const most = Math.max(0, ...those.map((o) => o.near));
  return those.filter((o) => o.near && o.near >= most / 2).sort((a, b) => b.near - a.near).map((o) => o.w);
}

// ----

function cardWidth(width, minimum) {
  const cols = Math.max(1, Math.floor((width + 14) / (minimum + 14)));
  return Math.floor((width - (cols - 1) * 14) / cols);
}

const PLATE = ["#2b3a5e", "#54416f"];

// How one looks. (`own`: a picture that it was given. It fills the place, unless much of it would be cut off.)
function Face({ own, src, size, icon, w, h, pad = 12, radius, children }) {
  const [a, b] = own ? [own.w, own.h] : size ?? [300, 200], shape = a / b / (w / h), full = own?.fill && shape > 0.6 && shape < 1.67;
  const k = Math.min((w - 2 * pad) / a, (h - 2 * pad) / b, own ? 4 : 1);
  return (
    <Box h={h} radius={radius} bg={PLATE} angle={135} align="center" justify="center" clip>
      {full ? <Image key="full" src={own.url} w={w} h={h} radius={radius} fit="cover" />
        : own || src ? <Image key="whole" src={own ? own.url : src} w={Math.round(a * k)} h={Math.round(b * k)} fit="contain" />
        : <Icon name={icon ?? "square"} size={34} color="white/60" />}
      {children}
    </Box>
  );
}

const ago = (at) => { const t = format.ago(at * 1000); return t === "now" ? "just now" : /^\d+\w$/.test(t) ? t + " ago" : "on " + t; };
// The day, and the time as the clock in the bar has it (`twelve`: with am and pm).
const clock = (at, twelve) => format.date(at * 1000, twelve ? "h:mm a" : "HH:mm");
const daysAgo = (at) => Math.round((new Date().setHours(0, 0, 0, 0) - new Date(at * 1000).setHours(0, 0, 0, 0)) / 864e5);
const day = (at, how = "EEEE d MMMM") => ["Today", "Yesterday"][daysAgo(at)] ?? format.date(at * 1000, how + (daysAgo(at) > 300 ? " yyyy" : ""));
const when = (at, twelve) => day(at, "EEE d MMM") + (daysAgo(at) > 1 ? ", " : " ") + clock(at, twelve);
const since = (...words) => words.filter(Boolean).join("  ·  ");
// What there is to say of one: what somebody wrote of it, or else what was last asked of it.
const told = (w) => (!w.described && w.last ? "“" + w.last + "”" : w.about);

// To its page. (`tap`: what is small is missed with a finger, which cannot point at it first either.)
const More = ({ id, tap }) => <Button size="sm" h={tap ? 40 : 28} w={tap ? 40 : 28} my={-8} mr={-6} kind="quiet" icon="ellipsis" tip="Name, picture and more" onClick={() => hub({ op: "one", id })} />;

// What is about to go: what that takes along and what it does not; and one more press. (Under the
// first one is what keeps it, and the second of two quick ones is no yes either.)
function Sure({ children, more, yes, no = "Keep it", icon = "trash-2", onYes, onNo, tap }) {
  const since = useRef(Date.now());
  return (
    <Col p={14} gap={4} radius={14} bg="bad/8" border="bad/35">
      <Text weight="medium" lines={3}>{children}</Text>{more && <Text size="sm" color="dim" lines={4}>{more}</Text>}
      <Row gap={8} pt={8} maxW={380}><Button flex={1} h={tap ? 42 : 32} onClick={onNo}>{no}</Button>
        <Button flex={1} h={tap ? 42 : 32} kind="danger" icon={icon} onClick={() => Date.now() - since.current > 400 && onYes()}>{yes}</Button></Row>
    </Col>
  );
}

// What has just gone, for as long as somebody may notice that it was not meant.
function Undo({ now, tap }) {
  const [past, setPast] = useState(null), undo = now.undo;
  useEffect(() => { const t = undo && setTimeout(() => setPast(undo.n), 30000); return () => clearTimeout(t); }, [undo?.n]);
  return undo && undo.n !== past && <Row key={undo.n} minH={tap ? 52 : 44} pl={14} pr={6} gap={10} radius={12} bg="accent/12" border="accent/40" align="center">
    <Icon name="check" size={16} color="accent" /><Text lines={2} flex={1}>{undo.text}</Text>
    <Button size="sm" h={tap ? 40 : 32} icon="undo-2" onClick={() => hub({ op: "undo" })}>Undo</Button></Row>;
}

const Well = ({ children }) => <Row gap={8} align="center"><Icon name="check" size={15} color="good" /><Text size="sm" flex={1} lines={2}>{children}</Text></Row>;

// Those that have gone, and can come back. (Two can have one name: so where each was, who took it and when.
// If that is too much for the place there is, it is the desktop that gets shorter.)
function Gone({ all, tap, title, op, width, twelve }) {
  const narrow = width < 560, Facts = narrow ? Col : Row, size = narrow ? "xs" : "sm", dot = narrow ? " · " : "  ·  ";
  return all.length > 0 && <Col gap={2} pt={10}><Head more="kept for a week">{title}</Head>
    {all.map((w) => <Row key={w.id} h={narrow ? 54 : tap ? 46 : 38} gap={9} pl={8} align="center"><Icon name={w.icon} size={15} color="dim" />
      <Facts flex={1} gap={narrow ? 1 : 10} align={narrow ? undefined : "center"}><Text cut="middle" color="dim">{w.name}</Text>
        <Row shrink={narrow ? 1 : 0} maxW={narrow ? undefined : 420}>{w.where && <Text size={size} color="faint" lines={1}>{w.where}</Text>}
          <Text size={size} color="faint" lines={1} shrink={0}>{(w.where ? dot : "") + [[w.why, w.by && "by " + w.by].filter(Boolean).join(" "), when(w.at, twelve)].filter(Boolean).join(dot)}</Text></Row></Facts>
      <Button size="sm" h={tap ? 40 : 26} shrink={0} icon="undo-2" onClick={() => hub({ op, id: w.id })}>Put it back</Button></Row>)}</Col>;
}

function Card({ w, width, tap }) {
  const [over, setOver] = useState(false);
  return (
    <Col w={width} radius={14} bg={over ? "text/9" : "text/5"} border={over ? "accent/60" : "text/8"} onHover={setOver} onClick={() => hub({ op: "add", id: w.id })} quiet>
      <Face own={w.picture} src={"preview:" + w.id} size={w.size} icon={w.icon} w={width} h={158} radius={[14, 14, 0, 0]} />
      <Col px={12} py={10} gap={2}>
        <Row gap={7} align="center" h={24}><Icon name={w.icon ?? "square"} size={15} color="accent" /><Text weight="semibold" cut="middle" flex={1}>{w.name}</Text>
          {over && !tap && <Row h={22} px={9} radius={11} bg="accent" align="center"><Text size="xs" weight="semibold" color="#10131a">Add</Text></Row>}
          {w.may && <More id={w.id} tap={tap} />}
        </Row>
        {w.mine ? <Col h={34} gap={2}><Text size="sm" color="dim" lines={1}>{told(w)}</Text><Text size="xs" color="faint" lines={1}>{"Saved" + (!w.yours && w.by ? " by " + w.by : "") + (w.at ? (w.by && !w.yours ? ", " : " ") + ago(w.at) : "")}</Text></Col>
          : <Text size="sm" color="dim" lines={2} h={34}>{w.about}</Text>}
      </Col>
    </Col>
  );
}

function Brought({ b, width }) {
  const narrow = width < 620, Layout = narrow ? Col : Row, wide = Math.min(320, width - 32), tall = narrow ? 140 : 240;
  const k = Math.min((wide - 20) / b.size[0], (tall - 20) / b.size[1], 1);
  return (
    <Layout gap={18} p={16} radius={16} bg="text/6" border="accent/40">
      <Box w={wide} h={tall} radius={12} bg={PLATE} angle={135} align="center" justify="center"><Image src={b.picture} w={b.size[0] * k} h={b.size[1] * k} fit="contain" /></Box>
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

function Add({ now, width, compact, low, tap, at }) {
  const { text = "", tab = "All" } = at, setText = (text) => at.set({ text, tab }), setTab = (tab) => at.set({ text, tab });
  const ideas = useMemo(() => IDEAS.map((t) => [Math.random(), t]).sort((a, b) => a[0] - b[0]).map((x) => x[1]).slice(0, 3), []);
  const shared = /^https?:\/\/\S+$|export default/.test(text.trim());
  const none = now.maker === false, ready = text.trim() && (shared || !none); // (as long as nobody knows yet, it can be asked for)
  const go = () => { if (ready) hub({ op: "ask", text }); };
  const words = shared ? [] : wordsOf(text);
  const mine = now.widgets.filter((w) => w.yours), others = now.widgets.filter((w) => w.mine && !w.yours), off = now.off ?? [];
  const all = tab === "All" ? now.widgets : tab === "Yours" ? mine : tab === OTHERS ? others : now.widgets.filter((w) => w.kind === tab);
  const tabs = ["All", ...(mine.length || off.length ? ["Yours"] : []), ...(others.length ? [OTHERS] : []), ...new Set(now.widgets.filter((w) => !w.mine && w.kind).map((w) => w.kind))];
  const found = shared ? all : search(all, text, { more: (w) => [w.about, w.mine && w.last, w.mine && w.by, w.id], sentence: true });
  // What is there by that name already is not made again: Enter adds it.
  const called = (those) => those.filter((w) => fit(w.name, text) === 0), same = words.length ? called(found) : [], exact = same[0] ?? (words.length ? called(now.widgets)[0] : undefined);
  const [early, setEarly] = useState(false), enter = () => (now.waiting ? setEarly(true) : exact ? hub({ op: "add", id: exact.id }) : go());
  useEffect(() => { if (early && !now.waiting) { setEarly(false); enter(); } }, [early, now.waiting]); // (pressed before it was known what there is)
  const wide = cardWidth(width, 250), from = tab + " " + words.join(" ");
  const Categories = compact ? Col : Row, Page = low ? Scroll : Col, List = low ? Col : Scroll; // (on a phone's side all of it moves, and the widgets have the room)
  return (
    <Page flex={1} gap={low ? 10 : 16} from={from}>
      <Col gap={12} p={low ? 0 : 4}>
        {!low && <Text size="2xl" weight="semibold">What do you want here?</Text>}
        <Field focus size={16} h={52} minH={52} px={16} radius={16} icon={none ? "search" : "sparkles"} value={text} onChange={setText} onSubmit={enter} border={none ? "text/16" : "accent/55"}
          placeholder={none ? (width < 650 ? "Find or paste one" : "Find one below, or paste one that somebody shared") : width < 650 ? "Describe or paste" : "Say it in your own words, or paste one that somebody shared"}>
          {(shared || !none) && <Button kind="primary" icon="arrow-up" disabled={!ready} onClick={go}>{shared ? "Preview" : "Make it"}</Button>}
        </Field>
        {now.trouble ? <Text color="warn">{now.trouble}</Text>
          : shared ? <Text size="sm" color="dim">Review the widget before adding it.</Text>
          : exact ? <Row minH={26} align="center"><Text size="sm" color="dim" lines={2}>Enter adds {same.length > 1 ? "the first of these" : <Text weight="medium" color="text">{exact.name}</Text>}.{!none && " "}{!none && <Text weight="medium" color="text">Make it</Text>}{!none && " makes a new one."}</Text></Row>
          : none ? <Needs needs={now.needs} compact={compact} />
          : low ? null : now.maker === undefined || now.maker === null ? <Box h={26} />
          : <Row gap={8} align="center" clip><Text size="sm" color="faint">Such as</Text>{ideas.slice(0, Math.max(1, Math.floor((width - 58) / 215))).map((t) => <Row key={t} h={26} px={11} radius={13} bg="text/7" align="center" onClick={() => setText(t)}><Text size="sm" color="dim" lines={1}>{t}</Text></Row>)}</Row>}
      </Col>
      {now.page && <Row gap={14} p={16} radius={16} bg="text/6" border="accent/40" align="center">
        <Icon name="panel-top" size={22} color="accent" /><Col flex={1} gap={2}><Text weight="semibold">{now.page.host} is a page, not a widget</Text><Text size="sm" color="dim">It can lie on the desktop as it is, in a browser without anything around it.</Text></Col>
        <Button kind="primary" icon="plus" onClick={() => hub({ op: "add-page" })}>Put it there</Button></Row>}
      {now.brought ? <List flex={low ? undefined : 1} pb={24}><Brought b={now.brought} width={width} /></List> : <>
        <Categories align={compact ? "start" : "center"} gap={compact ? 6 : 2}><Text weight="semibold">{words.length && found.length ? "Or one of these" : "Ready to use"}</Text>{!compact && <Spacer />}
          <Row wrap gap={2}>
            {tabs.map((t) => <Row key={t} h={tap ? 34 : 27} px={compact ? 7 : 11} radius={17} align="center" bg={t === tab ? "accent/26" : undefined} onClick={() => setTab(t)}><Text size="sm" weight="medium" color={t === tab ? "accent" : "dim"}>{t}</Text></Row>)}
          </Row>
        </Categories>
        <Undo now={now} tap={tap} />
        <List flex={low ? undefined : 1} pb={24} from={from}>
          {found.length === 0 && !now.waiting && <Text color="dim">{tab === "Yours" && !mine.length ? "There are none now. “Save to my widgets” in the menu of a widget puts it here." : !words.length ? "No widgets in this category." : exact ? "It is not in this category." : none ? "No matches. Try another search or clear the field to see all widgets." : "No matches. Press Enter to request a new widget."}</Text>}
          <Row wrap gap={14}>{found.map((w) => <Card key={w.id} w={w} width={wide} tap={tap} />)}</Row>
          {now.said && <Well>{now.said}</Well>}
          {tab === "Yours" && !words.length && <Gone all={off} title="Taken off the list" op="list-again" {...{ tap, width }} twelve={now.twelve} />}
        </List></>}
    </Page>
  );
}

const Head = ({ children, more }) => <Row align="baseline" gap={8} pt={4}><Text weight="semibold">{children}</Text>{more && <Text size="sm" color="faint">{more}</Text>}</Row>;
const Pill = ({ on, icon, children, onClick, compact }) => <Row h={32} px={compact ? 9 : 13} gap={7} radius={16} align="center" bg={on ? "accent/22" : undefined} onClick={onClick}>
  {!compact && <Icon name={icon} size={15} color={on ? "accent" : "dim"} />}<Text size={13} weight="medium" color={on ? "accent" : "dim"} lines={1}>{children}</Text></Row>;

// ---- those that are on the desktops

const STATES = { making: ["being made", "accent"], trial: ["on trial", "accent"], broken: ["does not work", "bad"] };

function There({ w, width, tap }) {
  const [over, setOver] = useState(false), state = STATES[w.state], more = !w.described && w.last ? "“" + w.last + "”" : w.about;
  return (
    <Col w={width} radius={14} bg={over ? "text/9" : "text/5"} border={over ? "accent/60" : "text/8"} onHover={setOver} onClick={() => hub({ op: "go", window: w.window })} quiet>
      <Face own={w.picture} src={w.shown && "now:" + w.id} size={w.size} icon={w.icon} w={width} h={132} pad={9} radius={[14, 14, 0, 0]}>
        {over && !tap && <Row w={92} h={34} radius={17} bg="accent" gap={6} align="center" justify="center"><Icon name="arrow-up-right" size={15} color="#10131a" /><Text size="sm" weight="semibold" color="#10131a">Go to it</Text></Row>}
      </Face>
      <Row pl={12} pr={12} h={62} gap={8} align="center">
        <Icon name={w.icon} size={15} color="accent" />
        <Col flex={1} gap={1}>
          <Text weight="medium" cut="middle">{w.name}</Text>
          {more && <Text size="xs" color="dim" lines={1}>{more}</Text>}
          {(w.by || w.agent || w.at) && <Text size="xs" color="faint" lines={1} tip={w.agent && "Made by agent " + w.agent}>{(w.changed ? "Changed" : "Added") + (w.agent || w.by ? " by " + (w.agent || w.by) + "," : "") + (w.at ? " " + ago(w.at) : "")}</Text>}
        </Col>
        {state && <Text size="xs" color={state[1]} lines={1}>{state[0]}</Text>}
        {w.all && !w.here && !tap && <Button size="sm" h={28} w={28} mr={-6} kind="quiet" icon="log-in" tip="Bring it here" onClick={() => hub({ op: "bring", window: w.window })} />}
        {w.all && w.id && <More id={w.id} tap={tap} />}
      </Row>
    </Col>
  );
}

function On({ now, width, tap }) {
  const [text, setText] = useState(""), all = now.on, words = wordsOf(text), wide = cardWidth(width, 200);
  const found = search(all ?? [], text, { more: (w) => [w.where, w.agent, w.by] }), gone = search(now.gone ?? [], text, { more: (w) => [w.where, w.by] }), held = search(now.held ?? [], text);
  const isIt = (w) => words.length > 0 && fit(w.name, text) < 3, named = found.filter(isIt), others = found.filter((w) => !isIt(w));
  // It is the name of one that was taken away, and of none that is there: that one is meant, and not
  // those that are on a desktop called like that.
  const lost = !named.length && [...gone, ...held].some(isIt);
  const places = (those, more) => [...new Set(those.map((w) => w.where))].map((p) => {
    const there = those.filter((w) => w.where === p);
    return <Col key={more + p} gap={8}><Head more={named !== those && named.some((w) => w.where === p) ? more : there[0].here ? "you are here" : undefined}>{p}</Head>
      <Row wrap gap={14}>{there.map((w) => <There key={w.window} w={w} width={wide} tap={tap} />)}</Row></Col>;
  });
  const away = <>
    {held.length > 0 && <Col gap={2} pt={6}><Head more="the desktop they were on is not known here">Kept back</Head>
      {held.map((w) => <Row key={w.id} h={tap ? 46 : 36} gap={9} px={8} align="center"><Icon name={w.icon} size={15} color="dim" /><Text cut="middle" color="dim" flex={1}>{w.name}</Text>
        <Button size="sm" h={tap ? 40 : 26} shrink={0} icon="arrow-down-to-line" onClick={() => hub({ op: "put-here", id: w.id })}>Put it here</Button></Row>)}</Col>}
    <Gone all={gone} title="Taken away" op="put-back" {...{ tap, width }} twelve={now.twelve} /></>;
  return (
    <Col flex={1} gap={12}>
      <Field focus h={40} minH={40} px={14} radius={13} icon="search" value={text} onChange={setText} onSubmit={() => words.length && !lost && found[0] && hub({ op: "go", window: found[0].window })} placeholder={width < 480 ? "Name, desktop or person" : "Find one by its name, its desktop, or who made it"} />
      {now.trouble && <Text color="warn">{now.trouble}</Text>}
      <Undo now={now} tap={tap} />
      <Scroll flex={1} pb={24} gap={10} from={words.join(" ")}>
        {all && !found.length && !(words.length && (gone.length || held.length)) && <Text color="dim">{words.length ? "There is none called that on a desktop you can see." : "There are none on the desktops."}</Text>}
        {lost && away}
        {places(named, "")}
        {places(others, "the others there")}
        {!lost && away}
      </Scroll>
    </Col>
  );
}

// ---- one of them: what it is called, how it looks in the lists, and what can be done with it

// What people look for, and what the icons for it are called.
const LIKE = { game: "gamepad-2 joystick dices puzzle swords trophy ghost rocket target crown", space: "rocket satellite orbit telescope earth moon star", money: "coins banknote wallet piggy-bank credit-card receipt dollar-sign euro",
  weather: "cloud-sun sun cloud-rain snowflake wind umbrella thermometer", time: "clock timer hourglass alarm-clock calendar watch", music: "music guitar headphones disc-3 piano drum mic", food: "utensils coffee pizza apple soup cake cookie",
  people: "users user smile handshake heart", sport: "trophy dumbbell bike volleyball medal", travel: "plane train-front car map luggage tent ship", nature: "leaf flower sprout mountain trees", animal: "cat dog bird fish rabbit turtle paw-print bug",
  read: "book-open newspaper bookmark library", write: "pencil notebook-pen sticky-note feather", health: "heart-pulse activity pill droplet bed", list: "list-checks list-todo square-check clipboard-list", photo: "image camera images aperture",
  talk: "message-circle messages-square phone megaphone", idea: "lightbulb sparkles brain wand-sparkles", home: "house lamp sofa key door-open", work: "briefcase folder chart-line presentation", shop: "shopping-cart shopping-bag store gift tag", computer: "cpu monitor server wifi battery terminal" };
const USUAL = [...new Set(Object.values(LIKE).join(" ").split(" "))];

// (`all`: one that has several names is there once, with all of them.)
function icons(all, text) {
  const words = text.toLowerCase().split(/[\s-]+/).filter(Boolean);
  if (!words.length) { const names = new Set(all.join(" ").split(" ")); return USUAL.filter((n) => names.has(n)); }
  const meant = words.flatMap((x) => (x.length > 2 ? Object.keys(LIKE).filter((k) => k.startsWith(x) || x === k + "s").flatMap((k) => LIKE[k].split(" ")) : []));
  const rank = (n) => (n === words.join("-") ? 0 : words.every((x) => n.split("-").some((p) => p.startsWith(x))) ? 1 : meant.includes(n) ? 2 : words.every((x) => n.includes(x)) ? 3 : 9);
  const found = all.map((names) => names.split(" ").map((n) => [rank(n), n]).sort((a, b) => a[0] - b[0])[0]), most = found.some((x) => x[0] < 3) ? 2 : 3; // (rain is not looked for to find a brain)
  return found.filter((x) => x[0] <= most).sort((a, b) => a[0] - b[0] || (a[1] < b[1] ? -1 : 1)).map((x) => x[1]);
}

const Title = ({ children, done, tap, narrow, more }) => (narrow ? <Row align="center"><Back tap={tap} onClick={done}>{children}</Back><Spacer />{more}</Row>
  : <Row h={30} align="center" gap={6}><Text weight="semibold">{children}</Text><Spacer />{more}<Button size="sm" h={30} onClick={done}>Done</Button></Row>);
const Back = ({ children, onClick, tap }) => <Row h={tap ? 40 : 30} gap={6} align="center"><Button size="sm" h={tap ? 40 : 30} px={10} ml={-10} kind="quiet" icon="arrow-left" onClick={onClick}><Text size="md" weight="semibold">{children}</Text></Button></Row>;

function Icons({ one, all = [], width, tap, narrow, done }) {
  const [text, setText] = useState(""), found = icons(all, text), side = tap ? 46 : 42, cols = Math.floor((width - 2) / (side + 6)), most = cols * 12, gap = Math.floor((width - 8 - cols * side) / (cols - 1));
  const shown = [...(text ? [] : [one.icon]), ...found.filter((n) => text || n !== one.icon)].slice(0, most);
  const take = (icon) => { hub({ op: "call", id: one.id, icon }); done(); };
  return (
    <Col flex={1} gap={12}>
      <Title {...{ tap, narrow, done }} more={one.own.icon && <Button size="sm" h={tap ? 40 : 28} kind="quiet" icon={one.says.icon} tip="The one that the widget has by itself" onClick={() => take(null)}>As it came</Button>}>Icon</Title>
      <Field focus h={tap ? 44 : 38} icon="search" value={text} onChange={setText} onSubmit={() => text.trim() && found[0] && take(found[0])} placeholder="Game, heart, weather…" />
      <Scroll flex={1} pb={20} gap={10}>
        {!found.length && <Text color="dim">There is none called that. Try another word.</Text>}
        <Row wrap gap={gap}>{shown.map((n) => { const on = n === one.icon;
          return <Box key={n} w={side} h={side} radius={12} bg={on ? "accent/20" : "text/5"} border={on ? "accent" : undefined} borderW={1.5} align="center" justify="center" tip={n} onClick={() => take(n)}><Icon name={n} size={21} color={on ? "accent" : "text"} /></Box>; })}</Row>
        <Text size="sm" color="faint">{!text ? `These are some of them. Type a word to look through all ${format.number(all.length)}.` : found.length > most ? `There are ${found.length - most} more. Another letter or two makes it fewer.` : ""}</Text>
      </Scroll>
    </Col>
  );
}

// Back to the page when what was asked for is there. (It was there already, if it was so from the start.)
function useDone(what, done) {
  const was = useRef(what);
  useEffect(() => { if (what && what !== was.current) done(); }, [what]);
}

function Yours({ now, one, width, tap, narrow, done }) {
  const [text, setText] = useState(""), many = now.pictures, cols = width < 360 ? 2 : 3, w = Math.floor((width - (cols - 1) * 8) / cols);
  const use = (from) => from && !now.taking && hub({ op: "own-picture", id: one.id, from }), take = () => use(text.trim());
  useDone(now.took, done);
  useKeys((key, e) => { if (e.ctrl && key === "v" && now.copied !== null) use("copied"); }); // (in the field, that pastes an address)
  return (
    <Col flex={1} gap={12}>
      <Title {...{ tap, narrow, done }}>Your own picture</Title>
      {now.copied && <Button h={tap ? 46 : 40} kind="primary" icon="clipboard-paste" disabled={now.taking} onClick={() => use("copied")}>Use what you copied</Button>}
      {now.copied === false && <Row minH={tap ? 46 : 40} align="center"><Text size="sm" color="dim" lines={3} flex={1}>{"Copy a picture in an app, and you can use it here. From a phone: Clipboard\u00a0→\u00a0Send\u00a0a\u00a0picture… in the strip below the screen."}</Text></Row>}
      <Field h={tap ? 46 : 40} icon="link" value={text} onChange={setText} onSubmit={take} placeholder="Paste the address of a picture"><Button size="sm" h={tap ? 36 : 28} mr={-4} kind="primary" disabled={!text.trim() || now.taking} onClick={take}>Use it</Button></Field>
      {now.taking && <Text size="sm" color="dim">Taking it…</Text>}
      {now.trouble && now.of === "own" && <Text size="sm" color="warn" lines={3}>{now.trouble}</Text>}
      {many && <Scroll flex={1} pb={20} gap={10}>
        <Text size="sm" color="dim" lines={2}>{many.length ? "Or one of the newest in Pictures and Downloads:" : "There are no pictures in Pictures or Downloads."}</Text>
        <Row wrap gap={8}>{many.map((p) => <Box key={p.url} w={w} h={Math.round(w * 0.64)} radius={10} bg="text/7" clip tip={p.name} align="center" justify="center" onClick={() => use(p.url)}>
          <Image src={p.url} w={w} h={Math.round(w * 0.64)} radius={10} fit="cover" /></Box>)}</Row>
      </Scroll>}
    </Col>
  );
}

const DRAW = ["Simple shapes, two colours", "Like a poster from the sixties", "At night, with stars"];
function Asked({ now, one, tap, narrow, done }) {
  const [text, setText] = useState(""), busy = one.drawing, needs = now.needs; useDone(now.drawn, done);
  const go = () => !busy && !needs && hub({ op: "ask-picture", id: one.id, text });
  return (
    <Col flex={1} gap={12}>
      <Title {...{ tap, narrow, done }}>Ask for a picture</Title>
      {needs ? <Needs needs={needs} compact /> : <>
        <Field many focus minH={84} value={text} disabled={!!busy} onChange={setText} placeholder={"What should it show? Leave this empty to have it drawn from the name and the description."} />
        {!busy && <Row wrap gap={6}>{DRAW.map((t) => <Row key={t} h={tap ? 36 : 26} px={11} radius={tap ? 18 : 13} bg="text/7" align="center" onClick={() => setText(text.trim() ? text.trim() + ". " + t : t)}><Text size="sm" color="dim" lines={1}>{t}</Text></Row>)}</Row>}
        {now.trouble && now.of === "asked" && <Text size="sm" color="warn" lines={4}>{now.trouble}</Text>}
        <Row gap={10} align="center">{busy ? <><Text color="dim" flex={1} lines={1}>{busy.step}…</Text><Button h={tap ? 42 : 32} onClick={() => hub({ op: "stop-picture", id: one.id })}>Stop</Button></>
          : <><Spacer /><Button h={tap ? 42 : 32} kind="primary" icon="sparkles" onClick={go}>Draw it</Button></>}</Row>
      </>}
    </Col>
  );
}

const LOOKS = [["look", "As it looks", "app-window"], ["now", "Take one now", "camera"], ["own", "Your own…", "image"], ["asked", "Ask for one…", "sparkles"]];
function Looks({ one, width, tap, part, setPart, admin }) {
  const kind = one.picture?.kind ?? "look", w = Math.floor((width - 8) / 2);
  const said = { look: "It comes by itself, from how the widget looks.", now: "Taken " + ago(one.picture?.at ?? 0) + ".", own: "A picture of your own.", asked: one.picture?.text ? "Drawn for “" + one.picture.text + "”." : "Drawn from its name." }[kind];
  const shown = LOOKS.filter(([k]) => k !== "now" || one.takes);
  return <Col gap={8}>
    <Row wrap gap={8}>{shown.map(([k, name, icon], i) => { const on = k === (part ?? kind);
      return <Row key={k} w={i === 0 && shown.length === 3 ? width : w} h={tap ? 44 : 36} px={11} gap={8} radius={10} align="center" bg={on ? "accent/18" : "text/5"} border={on ? "accent/70" : "text/8"} onClick={() => (k === "own" || k === "asked" ? (setPart(k), k === "own" && admin && hub({ op: "pictures", id: one.id })) : (setPart(null), hub({ op: "picture", id: one.id, how: k })))}>
        <Icon name={icon} size={15} color={on ? "accent" : "dim"} /><Text size={13} weight="medium" lines={1} flex={1} color={on ? "accent" : "text"}>{name}</Text></Row>; })}</Row>
    <Text size="sm" color="faint" lines={2}>{said}</Text>
  </Col>;
}

const TWIN = "Another one has this name";
const Label = ({ children, more }) => <Row gap={8} align="baseline"><Text size="sm" weight="medium" color="dim">{children}</Text><Spacer />{more && <Text size="sm" color="faint" lines={1}>{more}</Text>}</Row>;

function Said({ one, tap, setPart, first }) { // (what is typed is kept with every letter)
  const [name, setName] = useState(one.name), [about, setAbout] = useState(one.own.about ?? one.says.about ?? "");
  const put = (what, set, most) => (t) => { t = t.replace(/\n/g, " ").slice(0, most); set(t); hub({ op: "call", id: one.id, [what]: t }); };
  return <>
    <Col gap={6}><Label more={one.twin ? TWIN : "Kept as you type"}>Name</Label>
      <Field many hug focus={!tap && first} minH={44} px={13} size={17} weight="semibold" value={name} onChange={put("name", setName, 40)} placeholder={one.says.name} /></Col>
    <Col gap={6}><Label>Description</Label>
      <Field many minH={66} px={13} value={about} onChange={put("about", setAbout, 200)} placeholder={one.says.about || "What is it for? This is in the lists, under its name."} /></Col>
    <Col gap={6}><Label>Icon</Label>
      <Row h={tap ? 52 : 48} px={6} gap={12} radius={12} bg="raised" align="center" onClick={() => setPart("icon")}>
        <Box w={36} h={36} radius={10} bg="accent/18" align="center" justify="center"><Icon name={one.icon} size={20} color="accent" /></Box>
        <Text flex={1} lines={1}>{one.icon[0].toUpperCase() + one.icon.slice(1).replace(/-\d+$/, "").replace(/-/g, " ")}</Text><Text size="sm" weight="medium" color="dim">Change…</Text><Icon name="chevron-right" size={15} color="dim" mr={6} /></Row></Col>
  </>;
}

function Deeds({ one, tap }) {
  const [sure, setSure] = useState(null), Do = ({ ...p }) => <Button h={tap ? 42 : 32} {...p} />, no = () => setSure(null);
  if (sure === "go" && one.saved) return <Sure tap={tap} yes="Take it off" icon="bookmark-x" onNo={no} onYes={() => hub({ op: "forget", id: one.id })}
    more={(one.used ? (one.used > 1 ? `The ${one.used} that are` : "The one that is") + " on the desktops stay" + (one.used > 1 ? "" : "s") + ". " : "") + "It can be put back for a week."}>Take “{one.name}” off the list?</Sure>;
  if (sure === "go") return <Sure tap={tap} yes="Take it away" onNo={no} onYes={() => hub({ op: "take", window: one.window, id: one.id })} more="What is in it goes along. It can be put back for a week.">Take “{one.name}” away from {one.where}?</Sure>;
  if (sure === "save") return <Col p={14} gap={4} radius={14} bg="accent/9" border="accent/35">
    <Row gap={8}><Text weight="medium" lines={3} flex={1}>“{one.same.name}” is in the list already{one.same.by ? ", by " + one.same.by : ""}</Text>
      <Button size="sm" h={tap ? 40 : 26} w={tap ? 40 : 26} mt={-6} mr={-6} kind="quiet" icon="x" tip="Back" onClick={no} /></Row>
    <Text size="sm" color="dim" lines={4}>{one.same.may ? "Replace that one with this, or save this beside it under another name." : "This one can be saved beside it, under another name."}</Text>
    <Row wrap gap={8} pt={8}><Do kind="primary" icon="bookmark-plus" onClick={() => { no(); hub({ op: "save", id: one.id, as: one.same.free }); }}>Save as “{one.same.free}”</Do>
      {one.same.may && <Do onClick={() => { no(); hub({ op: "save", id: one.id, replace: true }); }}>Replace it</Do>}</Row></Col>;
  return <Col gap={6} minH={tap ? 122 : 0}><Row wrap gap={8}>
    {one.saved ? <Do kind="primary" icon="plus" onClick={() => hub({ op: "add", id: one.id })}>Add it here</Do> : <Do kind="primary" icon="arrow-up-right" onClick={() => hub({ op: "go", window: one.window })}>Go to it</Do>}
    {!one.saved && !one.here && <Do icon="log-in" onClick={() => hub({ op: "bring", window: one.window })}>Bring it here</Do>}
    {!one.saved && !one.page && <><Do icon="copy" onClick={() => hub({ op: "duplicate", id: one.id })}>Duplicate</Do><Do icon="bookmark" onClick={() => (one.same ? setSure("save") : hub({ op: "save", id: one.id }))}>Save to your widgets</Do></>}
  </Row>
    <Row><Do kind="quiet" px={4} color="bad" icon={one.saved ? "bookmark-x" : "trash-2"} onClick={() => setSure("go")}>{one.saved ? "Take it off the list…" : "Take it away…"}</Do></Row></Col>;
}

function One({ now, width, tap, settings }) {
  const one = now.one, [part, go] = useState(null), first = useRef(true), setPart = (part) => { first.current = false; go(part); }, narrow = width < 560, left = narrow ? width : Math.min(330, Math.round(width * 0.42)), right = narrow ? width : width - left - 28;
  if (!one) return null;
  const done = () => setPart(null), src = one.saved ? "preview:" + one.id : "now:" + one.id;
  const Part = { icon: Icons, own: Yours, asked: Asked }[part];
  const face = <Face own={one.picture} src={src} size={one.size} icon={one.icon} w={left} h={Math.round(left * (narrow ? 0.56 : 0.64))} pad={16} radius={16}>
    {one.drawing && <Col radius={16} bg="#10131a/70" align="center" justify="center" gap={10}><Icon name="sparkles" size={24} color="accent" /><Text weight="medium">{one.drawing.step}…</Text></Col>}</Face>;
  const facts = since(!one.saved && one.where, one.at && (one.saved ? "Saved" : one.changed ? "Changed" : "Added") + (one.by ? " by " + one.by + ", " : " ") + ago(one.at), one.saved && one.used > 0 && one.used + " on the desktops", one.last && "Last asked: “" + one.last + "”");
  const part_ = Part && <Part now={now} one={one} all={settings.icons} width={right} {...{ tap, narrow, done }} />;
  const looks = <Looks one={one} width={left} tap={tap} part={part === "icon" ? null : part} setPart={setPart} admin={now.admin} />;
  const rest = <><Said key={one.id} one={one} tap={tap} setPart={setPart} first={first.current} />
    {now.said && <Well>{now.said}</Well>}
    {now.trouble && now.of !== "own" && <Text size="sm" color="warn" lines={3}>{now.trouble}</Text>}
    <Divider /><Text size="sm" color="faint" lines={2}>{facts}</Text><Deeds key={"do" + one.id} one={one} tap={tap} /></>;
  const back = <Back tap={tap} onClick={() => hub({ op: "view", view: one.saved ? "add" : "on" })}>{one.saved ? "Ready to use" : "On the desktops"}</Back>;
  if (narrow) return part ? <Col flex={1}>{part_}</Col> : <Col flex={1} gap={8}>{back}<Scroll flex={1} pb={24} gap={16} mr={-10} pr={10}>{face}{looks}{rest}</Scroll></Col>;
  return <Col flex={1} gap={12}>{back}
    <Row flex={1} gap={28} align="stretch"><Col w={left} gap={12}>{face}{looks}</Col>
      <Col w={right}>{part_ ?? <Scroll flex={1} pb={24} gap={16} mr={-10} pr={10}>{rest}</Scroll>}</Col></Row></Col>;
}

// ---- what was asked for (admins)

const DID = { made: ["sparkles", "asked for"], changed: ["pencil", "had it changed"], repaired: ["wrench", "had it repaired"], added: ["plus", "added"], removed: ["trash-2", "took away"], back: ["undo-2", "put back"],
  saved: ["bookmark", "saved"], forgotten: ["bookmark-x", "took off the list"], listed: ["undo-2", "put back on the list"], pictured: ["image", "asked for a picture of"], shared: ["share-2", "shared"], allowed: ["shield-check", "allowed"], refused: ["shield-x", "refused"], settings: ["settings", "changed the settings"] };
const ENDS = { kept: ["Kept", "good"], trial: ["On trial", "accent"], dismissed: ["Dismissed", "faint"], undone: ["Undone", "faint"], stopped: ["Stopped", "faint"], failed: ["Did not work", "bad"], making: ["Being made", "accent"] };
const money = (c) => (c >= 0.1 ? "$" + c.toFixed(2) : "$" + c.toFixed(3));
const Sum = ({ children, label, tip }) => <Col px={10} py={10} radius={12} bg="text/5" gap={1} tip={tip}><Text size="lg" weight="semibold" tabular lines={1}>{children}</Text><Text size="sm" color="dim" lines={1}>{label}</Text></Col>;

const nobody = "The command line";
function Entry({ a, there, open, onOpen, tap, twelve }) {
  const [icon, did] = DID[a.what] ?? ["circle", a.what], asked = a.model !== undefined, end = ENDS[a.end];
  const facts = asked ? [a.waited && a.waited + " s", a.model + ", " + a.effort, a.cost > 0 && money(a.cost), a.times > 1 && `took ${a.times} tries`].filter(Boolean).join("  ·  ") : "";
  return (
    <Col radius={10} bg={open ? "text/6" : undefined} onClick={onOpen} px={10} py={8} gap={6} quiet={open}>
      <Row gap={11} align="center">
        <Icon name={icon} size={16} color={asked ? "accent" : "dim"} />
        <Col flex={1} gap={1}>
          <Text {...(open ? { lines: 12 } : asked ? { lines: 1 } : { cut: "middle" })}>{asked ? a.text : `${a.name ?? "Widgets"}${a.text ? ": " + a.text : ""}`}</Text>
          <Row gap={4}><Text size="sm" color="dim" lines={1} tabular {...(asked && a.name ? { shrink: 0, maxW: "75%" } : {})}>{since(clock(a.at, twelve), (a.who ?? nobody) + " " + did)}</Text>
            {asked && a.name && <Text size="sm" color="dim" cut="middle">{"“" + a.name + "”"}</Text>}</Row>
        </Col>
        {end && <Text size="sm" weight="medium" color={end[1]}>{end[0]}</Text>}
        {a.undo && <Button size="sm" h={tap ? 40 : 26} icon="undo-2" onClick={() => hub({ op: a.undo, id: a.undo === "put-back" ? a.id : a.off })}>Put it back</Button>}
      </Row>
      {open && (facts || a.why || there) && <Row gap={10} pl={27} align="center"><Col flex={1} gap={2}>{a.why && <Text size="sm" color="bad" lines={4}>{a.why}</Text>}{facts && <Text size="sm" color="dim" lines={2}>{facts}</Text>}</Col>
        {there && <Button size="sm" icon="arrow-up-right" onClick={() => hub({ op: "go", window: there })}>Go to it</Button>}</Row>}
    </Col>
  );
}

function Past({ now, width, compact, low, tap }) {
  const [only, setOnly] = useState("Everything"), [text, setText] = useState(""), [open, setOpen] = useState(null), [sure, setSure] = useState(false), all = now.history, sums = now.sums ?? {}, words = wordsOf(text);
  const shown = search((all ?? []).filter((a) => only === "Everything" || a.model !== undefined), text, { more: (a) => [a.who ?? nobody, DID[a.what]?.[1], a.text, ENDS[a.end]?.[0]] });
  if (words.length) shown.sort((a, b) => b.n - a.n); // (it stays what came after what)
  const days = new Map(), from = only + " " + words.join(" "), Bar = compact ? Col : Row, Page = low ? Scroll : Col, List = low ? Col : Scroll;
  for (const a of shown) { const d = day(a.at); days.get(d)?.push(a) ?? days.set(d, [a]); }
  return (
    <Page flex={1} gap={low ? 10 : 12} from={from}>
      <Bar gap={compact ? 10 : 12} align={compact ? undefined : "center"}>
        <Field focus={!tap} flex={compact ? undefined : 1} h={40} minH={40} px={14} radius={13} icon="search" value={text} onChange={setText} placeholder={width < 480 ? "Name, person or what was done" : "Find it by its name, who it was, or what was done"} />
        <Row gap={6} align="center"><Choice size="sm" w={200} options={["Everything", "Asked for"]} value={only} onChange={setOnly} />{compact && <Spacer />}
          <Button size="sm" h={tap ? 40 : undefined} kind="quiet" disabled={sure || !all?.length} onClick={() => setSure(true)}>Clear…</Button></Row>
      </Bar>
      {only !== "Everything" && <Grid cols={width < 680 ? 2 : 4} gap={10}>
        <Sum label="asked for">{sums.asked ?? "…"}</Sum><Sum label="kept">{sums.kept ?? "…"}</Sum><Sum label="the usual wait">{sums.seconds ? sums.seconds + " s" : "…"}</Sum>
        <Sum label="at the prices of the API" tip="With an account that claude is signed in to it is not charged: it counts on what that account may use">{sums.cost === undefined ? "…" : money(sums.cost)}</Sum>
      </Grid>}
      {sure && <Sure tap={tap} yes="Forget it" no="Keep it" onNo={() => setSure(false)} onYes={() => { setSure(false); hub({ op: "forget-history" }); }} more="The widgets stay as they are. This cannot be undone.">Forget all that is in the history?</Sure>}
      <List flex={low ? undefined : 1} pb={24} gap={1} from={from}>
        {all && !shown.length && <Text color="dim">{words.length || now.older > 0 ? "There is nothing like that." : "Nothing yet. What is asked for from now on is here, with who it was and what became of it."}</Text>}
        {[...days].map(([d, those], i) => <Col key={d} gap={1} pt={i ? 14 : 0}><Text size="sm" weight="semibold" color="dim" px={10} pb={3}>{d}</Text>
          {those.map((a) => <Entry key={a.n} a={a} tap={tap} twelve={now.twelve} there={(now.there ?? {})[a.id]} open={open === a.n} onOpen={() => setOpen(open === a.n ? null : a.n)} />)}</Col>)}
        {now.older > 0 && <Text size="sm" color="faint" px={shown.length ? 10 : 0} pt={14}>{(now.older > 1 ? format.number(now.older) + " older ones are" : "One older one is") + (words.length ? " not looked through." : " not in this list.")}</Text>}
      </List>
    </Page>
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
  const [key, setKey] = useState(""), [other, setOther] = useState(false), [sure, setSure] = useState(false), m = now.making;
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
        {(with_key || other) && (m.key ? <Row gap={10} align="center"><Icon name="key-round" size={15} color="good" /><Text size="sm" font="mono" flex={1}>{m.key}</Text>{!sure && <Button size="sm" kind="quiet" onClick={() => setSure(true)}>Take it out…</Button>}</Row>
          : <Field secret focus icon="key-round" value={key} onChange={setKey} onSubmit={put} placeholder="Paste a key: sk-ant-…"><Button size="sm" kind="primary" disabled={!key.trim()} onClick={put}>Use it</Button></Field>)}
        {sure && m.key && <Sure yes="Take it out" onNo={() => setSure(false)} onYes={() => { setSure(false); setOther(false); hub({ op: "key", value: "" }); }} more="To use it again it has to be pasted in again. This cannot be undone.">Take the key out?</Sure>}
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

export default function Gallery({ settings, width, height }) {
  const now = settings.now ?? { widgets: [], waiting: true }; // (one can type at once, before it is known what there is)
  // Where they have pressed to go stays in sight until it is there. (Something about the one before can still be on its way.)
  const told = now.view ?? "add", [want, setWant] = useState(null), coming = want && want.over === told, view = coming ? want.view : told;
  const go = (v) => { if (v !== view) { setWant({ view: v, over: told }); hub({ op: "view", view: v }); } };
  useEffect(() => { if (want && !coming) setWant(null); }, [want, coming]);
  useEffect(() => { if (!want) return; const id = setTimeout(() => setWant(null), 5000); return () => clearTimeout(id); }, [want]);
  const compact = width < 600, pad = compact ? 14 : 24, low = !compact && height < 420, tap = compact || !!now.tap, [at, setAt] = useState({});
  const View = { on: On, one: One, history: Past, settings: How }[view] ?? Add, from = view !== "one" ? view : now.one?.saved ? "add" : "on";
  return (
    <Col flex={1} px={pad} pt={low ? 8 : 14} gap={low ? 8 : 14}>
      <Row gap={4} align="center">
        <Pill compact={compact} icon="plus" on={from === "add"} onClick={() => go("add")}>{compact ? "Add" : "Add one"}</Pill>
        <Pill compact={compact} icon="layout-grid" on={from === "on"} onClick={() => go("on")}>{(compact ? "Desktops" : "On the desktops") + (now.count ? "  " + now.count : "")}</Pill>
        <Spacer />
        {now.admin && <Pill compact={compact} icon="history" on={view === "history"} onClick={() => go("history")}>History</Pill>}
        {now.admin && <Pill compact={compact} icon="settings" on={view === "settings"} onClick={() => go("settings")}>Settings</Pill>}
      </Row>
      <View now={view === (now.view ?? "add") ? now : { widgets: now.widgets }} width={width - 2 * pad} compact={compact} low={low} tap={tap} at={{ ...at, set: setAt }} settings={settings} />
    </Col>
  );
}
