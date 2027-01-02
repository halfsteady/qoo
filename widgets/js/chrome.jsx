// What is around a widget while something is to be decided about it. qoo's own, and apart
// from the widget: it cannot draw here, or press anything. `now` comes from the hub.
export const widget = { name: "Around a widget" };

const PLATE = "#14161c";

function Bar({ now, height, children, tall }) {
  return (
    <Box left={0} right={0} top={height - now.below + 8} h={now.below - 8}>
      <Col self="stretch" bg={PLATE} border="white/14" radius={14} px={7} py={tall && !now.tap ? 10 : 6} gap={8} justify={tall ? "start" : "center"}>{children}</Col>
    </Box>
  );
}
const Line = ({ children, ...p }) => <Row align="center" gap={6} {...p}>{children}</Row>;

const Action = ({ now, ...p }) => <Button size="sm" h={now.tap ?? 26} minW={now.tap} {...p} />;

function Dots() {
  const [n, setN] = useState(0);
  useInterval(() => setN((n + 1) % 3), 320);
  return <Row gap={5} align="center">{[0, 1, 2].map((i) => <Box key={i} w={6} h={6} radius={3} bg={i === n ? "accent" : "text/25"} />)}</Row>;
}

function useSeconds() {
  const start = useRef(Date.now()), [n, setN] = useState(0);
  useInterval(() => setN(Math.round((Date.now() - start.current) / 1000)), 1000);
  return n;
}

function Making({ now, width, height }) {
  const seconds = useSeconds();
  return (
    <Col left={0} top={0} w={width} h={height} bg={PLATE + "/97"} border="accent/45" radius={18} p={18} gap={10}>
      <Row gap={10} align="center"><Icon name="sparkles" size={18} color="accent" /><Text weight="semibold" lines={1} flex={1}>{now.step}</Text><Dots /></Row>
      <Text color="dim" lines={3}>{now.text}</Text>
      <Spacer />
      {now.lines > 0 && <Col gap={5} h={height > 200 ? 58 : 34} clip>
        {Array.from({ length: height > 200 ? 5 : 3 }, (_, i) => {
          const k = now.lines + i; // (as many lines as it has, and no two the same)
          return <Box key={i} h={6} radius={3} w={24 + ((k * 37) % 60) + "%"} ml={(k * 13) % 3 * 12} bg={i ? "text/9" : "accent/50"} />;
        })}
      </Col>}
      <Row align="center"><Text size="sm" color="faint" flex={1} tabular lines={1}>{[now.lines > 0 && now.lines + " lines", seconds > 1 && seconds + " s"].filter(Boolean).join("  ·  ")}</Text>
        <Button size="sm" kind="quiet" onClick={() => hub({ op: "stop" })}>Stop</Button></Row>
    </Col>
  );
}

// What it takes before a model can be asked for anything, and what can be done about it from here.
const Look = () => <Button size="sm" icon="rotate-cw" onClick={() => hub({ op: "check" })}>Check again</Button>;
const SetUp = () => <Button size="sm" kind="quiet" icon="settings" onClick={() => hub({ op: "set-up" })}>Settings</Button>;

function Few({ now, height, text, icon, children }) {
  return (
    <Bar now={now} height={height} tall>
      <Row flex={1} px={5} gap={8} align="start"><Icon name={icon} size={16} color="warn" mt={1} /><Text flex={1} size="sm" lines={6}>{text}</Text></Row>
      <Line>{children}</Line>
    </Bar>
  );
}

const Needs = ({ now, height }) => <Few now={now} height={height} text={now.needs.text} icon="unplug">
  <Button size="sm" kind="quiet" onClick={() => hub({ op: "back" })}>Back</Button><Spacer />{now.needs.settings && <SetUp />}{now.needs.look && <Look />}
</Few>;

function Ask({ now, height }) {
  const [text, setText] = useState(now.first ?? "");
  const go = (t) => { if (t.trim()) hub({ op: "ask", text: t }); };
  return (
    <Bar now={now} height={height} tall>
      <Field focus value={text} onChange={setText} onSubmit={go} placeholder="What should be different?" h={now.tap ?? 36} minH={now.tap ?? 36} />
      <Line><Action now={now} kind="quiet" onClick={() => hub({ op: "back" })}>Back</Action><Spacer />
        <Action now={now} kind="primary" icon="arrow-up" disabled={!text.trim()} onClick={() => go(text)}>Change it</Action></Line>
    </Bar>
  );
}

function Setting({ f, value, set }) {
  const [text, setText] = useState(value === undefined || value === null ? "" : String(value));
  const put = (t) => { setText(t); if (f.type !== "number") set(t); else if (t.trim() !== "" && Number.isFinite(Number(t))) set(Number(t)); };
  if (f.type === "boolean") return <Switch h={42} value={!!value} onChange={set}>{f.label}</Switch>;
  return (
    <Col gap={4}>
      <Text size="sm" color="dim" lines={1}>{f.label}</Text>
      {f.type === "choice" && f.options ? <Choice size="sm" options={f.options} value={value} onChange={set} />
        : f.type === "color" ? <Row gap={6}>{["#6b9eff", "#4cc2ff", "#3ccf91", "#ffb347", "#ff6b6b", "#ff85bd", "#b38cff", "#f4d35e"].map((c) =>
          <Box key={c} w={24} h={24} radius={12} bg={c} border={value === c ? "white" : undefined} borderW={2} onClick={() => set(c)} />)}</Row>
        : <Field h={30} minH={30} value={text} onChange={put} />}
    </Col>
  );
}

function Settings({ now, height }) {
  const [values, setValues] = useState(now.values ?? {});
  return (
    <Bar now={now} height={height} tall>
      <Scroll flex={1} gap={10} px={5}>
        {now.fields.length === 0 && <Text color="dim">There is nothing to set. Ask for a change instead.</Text>}
        {now.fields.map((f) => <Setting key={f.key} f={f} value={values[f.key] ?? f.value} set={(value) => { setValues((v) => ({ ...v, [f.key]: value })); hub({ op: "set", key: f.key, value }); }} />)}
      </Scroll>
      <Line><Button size="sm" kind="quiet" icon="sparkles" onClick={() => hub({ op: "change" })}>Change…</Button><Spacer /><Button size="sm" kind="primary" onClick={() => hub({ op: "back" })}>Done</Button></Line>
    </Bar>
  );
}

// It was duplicated, and this is the other one. What it is called can be said here, or not at all.
function Copy({ now, height }) {
  const [name, setName] = useState(now.name), [at, setAt] = useState(0);
  useEffect(() => { const t = setTimeout(() => hub({ op: "done" }), at ? 30000 : 12000); return () => clearTimeout(t); }, [at]);
  return <Bar now={now} height={height}><Line pl={6}><Text color="dim" lines={1}>Copied as</Text>
    <Field flex={1} h={now.tap ?? 30} minH={now.tap ?? 30} weight="medium" value={name} onChange={(t) => { setName(t.slice(0, 40)); setAt(at + 1); hub({ op: "call", name: t.slice(0, 40) }); }} onSubmit={() => hub({ op: "done" })} placeholder="What is it called?" />
    <Action now={now} kind="quiet" icon="ellipsis" tip="Name, picture and more" onClick={() => hub({ op: "name" })} /><Action now={now} onClick={() => hub({ op: "done" })}>Done</Action></Line></Bar>;
}

// There is one of that name among those that were saved.
function Same({ now, height }) {
  const [name, setName] = useState(now.free), go = () => name.trim() && hub({ op: "save", as: name });
  return (
    <Bar now={now} height={height} tall>
      <Text px={5} h={now.tap && 24} weight="medium" lines={1}>“{now.name}” is saved already{now.by ? ", by " + now.by : ""}</Text>
      <Field value={name} onChange={(t) => setName(t.slice(0, 40))} onSubmit={go} h={now.tap ?? 34} minH={now.tap ?? 34} placeholder="Another name" />
      <Line><Action now={now} kind="quiet" onClick={() => hub({ op: "done" })}>Back</Action><Spacer />
        {now.may && <Action now={now} tip="The one before can be put back for a week" onClick={() => hub({ op: "save", replace: true })}>Replace it</Action>}
        <Action now={now} kind="primary" icon="bookmark-plus" disabled={!name.trim()} onClick={go}>Save as new</Action></Line>
    </Bar>
  );
}

function Said({ now, height, icon = "check", text, children }) {
  useEffect(() => { const t = setTimeout(() => hub({ op: "done" }), 8000); return () => clearTimeout(t); }, [text]);
  return <Bar now={now} height={height}><Line pl={6}><Icon name={icon} size={16} color={icon === "check" ? "good" : "warn"} /><Text flex={1} lines={1} weight="medium">{text}</Text>{children}</Line></Bar>;
}

export default function Chrome({ settings, width, height }) {
  const now = settings.now;
  if (!now) return null;
  switch (now.state) {
    case "making":
      return <Making now={now} width={width} height={height} />;
    case "changing":
      return <Bar now={now} height={height}><Line pl={6}><Dots /><Text flex={1} lines={1} color="dim">{now.step === "Writing" ? "Changing it" : now.step}: {now.text}</Text>
        <Action now={now} kind="quiet" onClick={() => hub({ op: "stop" })}>Stop</Action></Line></Bar>;
    case "trial":
      return <Bar now={now} height={height}><Line>
        <Action now={now} kind="primary" icon="check" onClick={() => hub({ op: "keep" })}>Keep it</Action>
        <Action now={now} icon="sparkles" onClick={() => hub({ op: "change" })}>Change…</Action>
        <Spacer />
        {now.hosts.length > 0 && <Box tip={"Reads from " + now.hosts.join(", ")} w={24} h={24} align="center" justify="center" radius={8} onHover={() => {}}><Icon name="globe" size={15} color="faint" /></Box>}
        {now.undo && <Action now={now} kind="quiet" icon="undo-2" tip="As it was before the last change" onClick={() => hub({ op: "undo" })} />}
        <Action now={now} kind="quiet" onClick={() => hub({ op: "dismiss" })}>{now.change ? "Put it back" : "Dismiss"}</Action>
      </Line></Bar>;
    case "ask":
      return now.needs ? <Needs now={now} height={height} /> : <Ask now={now} height={height} />;
    case "kept":
      return <Said now={now} height={height} text="Kept"><Action now={now} icon="bookmark" onClick={() => hub({ op: "save" })}>Save</Action><Action now={now} icon="share-2" onClick={() => hub({ op: "share" })}>Give a copy…</Action></Said>;
    case "saved":
      return <Said now={now} height={height} text="Saved to your widgets"><Action now={now} icon="pencil" tip="Name, description and picture" onClick={() => hub({ op: "name-saved" })} /><Action now={now} kind="quiet" onClick={() => hub({ op: "done" })}>Done</Action></Said>;
    case "copy":
      return <Copy now={now} height={height} />;
    case "same":
      return <Same now={now} height={height} />;
    case "said":
      return <Said now={now} height={height} text={now.text} icon={now.bad ? "circle-alert" : "check"} />;
    case "share":
      return <Bar now={now} height={height} tall><Text px={5} size="sm" color="dim" lines={1}>What it is, without what is in it.</Text>
        <Line><Button size="sm" kind="primary" icon="copy" onClick={() => hub({ op: "share-copy" })}>Copy</Button><Button size="sm" icon="file-down" onClick={() => hub({ op: "share-file" })}>As a file</Button><Spacer />
          <Button size="sm" kind="quiet" onClick={() => hub({ op: "done" })}>Done</Button></Line></Bar>;
    case "settings":
      return <Settings now={now} height={height} />;
    case "versions":
      return <Bar now={now} height={height} tall><Scroll flex={1} gap={2}>
        {now.asks.map((a) => <Row key={a.version} h={36} px={8} gap={8} align="center" radius={8} bg={a.version === now.now ? "text/10" : undefined} onClick={() => hub({ op: "version", version: a.version })}>
          <Text flex={1} lines={1}>{a.text}</Text><Text size="xs" color="faint">{a.by ? a.by + ", " : ""}{format.ago(a.at * 1000)}</Text></Row>)}
      </Scroll><Line><Spacer /><Button size="sm" kind="quiet" onClick={() => hub({ op: "done" })}>Done</Button></Line></Bar>;
    case "failed":
    case "broken": {
      const broken = now.state === "broken", needs = now.needs;
      const again = needs ? needs.look && <Look /> : <Button size="sm" kind="primary" icon={broken ? "wrench" : "rotate-cw"} onClick={() => hub({ op: broken ? "fix" : "again" })}>{broken ? "Fix it" : "Try again"}</Button>;
      if (!broken && !now.new) return <Few now={now} height={height} text={now.why} icon={needs ? "unplug" : "circle-alert"}>
        <Button size="sm" kind="quiet" onClick={() => hub({ op: "back" })}>Leave it</Button><Spacer />{needs?.settings && <SetUp />}{again}</Few>;
      return <Col left={0} top={0} w={width} h={height} bg={PLATE + "/97"} border="warn/40" radius={18} p={18} gap={10}>
        <Row gap={10} align="center"><Icon name={needs && !broken ? "unplug" : "circle-alert"} size={18} color="warn" /><Text weight="semibold" flex={1} lines={1}>{broken ? "It stopped working" : needs ? "Not set up yet" : "Couldn’t make this widget"}</Text></Row>
        <Text color="dim" size="sm" lines={!broken ? 6 : needs ? 2 : 4} tip={now.why}>{now.why}</Text>
        {broken && needs && <Text size="sm" lines={6}>{needs.text}</Text>}
        <Spacer />
        <Row gap={8}>{again || needs?.settings && <SetUp />}
          <Spacer /><Button size="sm" kind="quiet" onClick={() => hub({ op: broken ? "remove" : "dismiss" })}>{broken ? "Remove" : "Dismiss"}</Button></Row>
      </Col>;
    }
  }
  return null;
}
