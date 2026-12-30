export const widget = {
  name: "Calendar",
  about: "The month, what you all write in it, and what is in a calendar you subscribe to.",
  icon: "calendar-days",
  kind: "Everyday",
  size: [340, 440],
  accent: "#ff6f6f",
  settings: {
    monday: { label: "Weeks begin on Monday", value: true },
    feed: { label: "Address of a calendar (.ics)", value: "" },
  },
  keeps: {
    days: {
      example: { [format.date(new Date(), "yyyy-MM-dd")]: [
        { id: 1, text: "Pick up the cake", by: "Mia", color: "#ff8a5c" },
        { id: 2, text: "Dinner at Theo’s", by: "Theo", color: "#5cc8ff" },
      ] },
      about: "Map each local YYYY-MM-DD date to a list of entries with unique ids and text.",
    },
  },
  sample: {
    store: Object.fromEntries([[0, "Dinner at Ada's", "#8be08b"], [0, "Send the parcel", "#ff8a5c"], [2, "Swimming", "#5cc8ff"], [5, "Dentist", "#ff8a5c"], [-3, "x", "#5cc8ff"]].reduce((all, [n, text, color], i) => {
      const day = format.date(new Date(Date.now() + n * 864e5), "yyyy-MM-dd");
      (all[0][1][day] ??= []).push({ id: i, text, color, by: "" });
      return all;
    }, [["days", {}]])),
  },
};

const key = (d) => format.date(d, "yyyy-MM-dd");
const day0 = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());

/* What an .ics file says, from one day to another: with what comes back every so often. */
function events(text, from, to) {
  const found = {}, put = (d, e) => (found[key(d)] ??= []).push(e);
  const time = (v) => { const m = /(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)(Z)?)?/.exec(v); return !m ? null : m[7] ? new Date(Date.UTC(+m[1], m[2] - 1, +m[3], +m[4], +m[5])) : new Date(+m[1], m[2] - 1, +m[3], +(m[4] ?? 0), +(m[5] ?? 0)); };
  for (const block of text.replace(/\r?\n[ \t]/g, "").split("BEGIN:VEVENT").slice(1)) {
    const get = (name) => new RegExp(`^${name}[^:\\n]*:(.*)$`, "m").exec(block)?.[1].trim();
    const start = time(get("DTSTART") ?? ""), rule = Object.fromEntries((get("RRULE") ?? "").split(";").map((x) => x.split("=")));
    if (!start) continue;
    const e = { text: (get("SUMMARY") ?? "Busy").replace(/\\([,;\\])/g, "$1").replace(/\\n/gi, " "), at: /DTSTART[^:\n]*:\d{8}T/.test(block) ? format.date(start, "HH:mm") : null, fed: true };
    const until = rule.UNTIL ? time(rule.UNTIL) : to, every = Number(rule.INTERVAL ?? 1), skip = new Set((block.match(/^EXDATE.*$/gm) ?? []).map((l) => key(time(l.split(":").pop()) ?? 0)));
    const days = rule.BYDAY?.split(",").map((d) => ["SU", "MO", "TU", "WE", "TH", "FR", "SA"].indexOf(d.slice(-2)));
    let d = start, n = 0;
    for (let i = 0; i < 4000 && d <= to && d <= until && n < Number(rule.COUNT ?? 1e9); i++) {
      const week = Math.round((day0(d) - day0(start)) / 864e5 + ((start.getDay() + 6) % 7)) / 7 | 0;
      if (rule.FREQ !== "WEEKLY" || !days || (days.includes(d.getDay()) && week % every === 0)) { n++; if (d >= from && !skip.has(key(d))) put(d, e); }
      if (!rule.FREQ) break;
      const step = new Date(d);
      if (rule.FREQ === "DAILY") step.setDate(d.getDate() + every);
      else if (rule.FREQ === "WEEKLY") step.setDate(d.getDate() + (days ? 1 : 7 * every));
      else if (rule.FREQ === "MONTHLY") step.setMonth(d.getMonth() + every);
      else step.setFullYear(d.getFullYear() + every);
      d = step;
    }
  }
  return found;
}

export default function Calendar({ settings, height }) {
  const today = useNow("day");
  const [saved, setDays] = useStore("days", {});
  const days = saved && typeof saved === "object" && !Array.isArray(saved) ? saved : {};
  const entries = (k) => (Array.isArray(days[k]) ? days[k] : []).filter((x) => x != null);
  const [month, setMonth] = useState(0);  // from this one
  const [chosen, setChosen] = useState(null);
  const { data: ics, error } = useFetch(settings.feed ? settings.feed.replace(/^webcal:/, "https:") : null, { as: "text", every: 900 });
  const first = new Date(today.getFullYear(), today.getMonth() + month, 1);
  const lead = (first.getDay() + (settings.monday ? 6 : 0)) % 7;
  const cells = Array.from({ length: 42 }, (_, i) => new Date(first.getFullYear(), first.getMonth(), 1 - lead + i));
  const weeks = cells[35].getMonth() === first.getMonth() ? 6 : 5;
  const fed = useMemo(() => (ics ? events(ics, cells[0], new Date(+cells[41] + 864e5)) : {}), [ics, key(first)]);
  const names = settings.monday ? "MTWTFSS" : "SMTWTFS";
  const at = chosen ?? key(today);
  const local = entries(at).map((x) => typeof x === "object" ? x : { text: String(x) });
  const list = [...(fed[at] ?? []).sort((a, b) => (a.at ?? "").localeCompare(b.at ?? "")), ...local];
  const add = (t, e) => { if (t.trim()) { setDays({ ...days, [at]: [...local, { id: Date.now(), text: t.trim(), by: e.by.name, color: e.by.color }] }); } };
  const remove = (entry) => { const rest = local.filter((x) => x !== entry), { [at]: _, ...other } = days; setDays(rest.length ? { ...other, [at]: rest } : other); };
  return (
    <Col p={16} gap={8}>
      <Row align="center">
        <Text size={17} weight="semibold" flex={1} px={4}>{format.date(first, "MMMM")} <Text color="dim" weight="normal">{first.getFullYear()}</Text></Text>
        {month !== 0 && <Button size="sm" kind="quiet" onClick={() => { setMonth(0); setChosen(null); }}>Today</Button>}
        <Button size="sm" kind="quiet" icon="chevron-left" onClick={() => setMonth(month - 1)} />
        <Button size="sm" kind="quiet" icon="chevron-right" onClick={() => setMonth(month + 1)} />
      </Row>
      <Grid cols={7} gap={0}>
        {[...names].map((n, i) => <Text key={"n" + i} align="center" size="xs" weight="medium" color="faint" py={3}>{n}</Text>)}
        {cells.slice(0, weeks * 7).map((d) => {
          const k = key(d), now = k === key(today), dots = [...(fed[k] ?? []).map(() => "accent"), ...entries(k).map((x) => x.color ?? "accent")].slice(0, 3);
          return (
            <Col key={k} h={39} align="center" justify="center" gap={3} radius={10} bg={k === at && !now ? "text/10" : undefined} onClick={() => setChosen(k)} quiet>
              <Box w={26} h={24} radius={12} align="center" justify="center" bg={now ? "accent" : undefined}>
                <Text size={13.5} weight={now ? "bold" : "medium"} tabular color={now ? "#241012" : d.getMonth() !== first.getMonth() ? "faint" : "text"}>{d.getDate()}</Text>
              </Box>
              <Row h={4} gap={3}>{dots.map((c, i) => <Box key={i} w={4} h={4} radius={2} bg={c} />)}</Row>
            </Col>
          );
        })}
      </Grid>
      <Divider />
      <Row align="center" px={4}><Text size="sm" weight="semibold" flex={1}>{at === key(today) ? "Today" : format.date(at + "T12:00", "EEEE d MMMM")}</Text>{error && <Text size="xs" color="faint">Calendar not reached</Text>}</Row>
      <Scroll flex={1} gap={3}>
        {!list.length && <Text size="sm" color="faint" px={4}>Nothing written down</Text>}
        {list.map((e, i) => (
          <Row key={e.id ?? "f" + i} gap={9} px={4} align="center">
            <Box w={3} h={16} radius={2} bg={e.fed ? "accent" : e.color ?? "accent"} tip={e.by} />
            {e.at && <Text size="sm" color="dim" tabular>{e.at}</Text>}
            <Text size={13.5} flex={1} lines={1}>{String(e.text ?? "")}</Text>
            {!e.fed && <Button size="sm" h={20} w={20} kind="quiet" icon="x" onClick={() => remove(e)} />}
          </Row>
        ))}
      </Scroll>
      <Input icon="plus" onSubmit={add} placeholder="Write it down" />
    </Col>
  );
}
