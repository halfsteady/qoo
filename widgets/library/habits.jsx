export const widget = {
  name: "Habits",
  about: "A tick a day, and how many days in a row.",
  icon: "calendar-check",
  kind: "Everyday",
  size: [360, 250],
  accent: "#6fdc8c",
  settings: {},
  keeps: {
    habits: {
      example: [{ id: 1, name: "Walk outside", days: {} }, { id: 2, name: "Read a chapter", days: { [format.date(new Date(), "yyyy-MM-dd")]: 1 } }],
      about: "Give each habit a unique id and name, with days mapping each completed YYYY-MM-DD date to 1.",
    },
  },
  sample: {
    store: {
      habits: [["Walk outside", [0, 1, 2, 3, 4, 6, 7]], ["Read a chapter", [1, 2, 4, 5]], ["Play the piano", [0, 1, 2]], ["No sugar", [1, 3, 4, 5, 6]]].map(([name, days], id) => ({ id, name, days: Object.fromEntries(days.map((n) => [format.date(new Date(Date.now() - n * 864e5), "yyyy-MM-dd"), 1])) })),
    },
  },
};

const key = (d) => format.date(d, "yyyy-MM-dd");
const back = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() - n, 12);
function row(days, today) { // how many in a row, up to today or yesterday
  let n = 0, i = days[key(today)] ? 0 : 1;
  while (days[key(back(today, i))]) { n++; i++; }
  return n;
}

export default function Habits({ width }) {
  const today = useNow("day");
  const [saved, setHabits] = useStore("habits", []);
  const habits = (Array.isArray(saved) ? saved : []).filter((x) => x != null).map((x, i) => {
    const h = typeof x === "object" ? x : { name: x };
    const days = h.days && typeof h.days === "object" && !Array.isArray(h.days) ? h.days : {};
    return { ...h, id: h.id ?? "habit-" + i, name: String(h.name ?? ""), days };
  });
  const [over, setOver] = useState(null);
  const days = Array.from({ length: Math.max(4, Math.min(14, Math.floor((width - 190) / 25))) }, (_, i) => i).reverse().map((i) => back(today, i));
  const flip = (h, k) => setHabits(habits.map((x) => { if (x !== h) return x; const { [k]: had, ...rest } = x.days; return { ...x, days: had ? rest : { ...x.days, [k]: 1 } }; }));
  const add = (t) => { if (t.trim()) { setHabits([...habits, { id: Date.now(), name: t.trim(), days: {} }]); } };
  return (
    <Col p={18} gap={8}>
      <Row align="center" gap={9}>
        <Icon name="calendar-check" size={18} color="accent" /><Text weight="semibold" flex={1}>Habits</Text>
        {habits.length > 0 && <Row gap={5} pr={40}>{days.map((d, i) => <Text key={i} w={20} align="center" size="xs" color={i === days.length - 1 ? "text" : "faint"} weight="medium">{format.date(d, "EEE")[0]}</Text>)}</Row>}
      </Row>
      <Scroll flex={1} gap={0}>
        {habits.map((h) => {
          const n = row(h.days, today);
          return (
            <Row key={h.id} h={33} align="center" onHover={(on) => setOver(on ? h.id : null)}>
              <Text flex={1} lines={1} size={13.5} weight="medium">{h.name}</Text>
              <Row gap={5}>
                {days.map((d) => { const k = key(d), on = h.days[k]; return <Box key={k} w={20} h={20} radius={7} bg={on ? "accent" : "text/9"} align="center" justify="center" onClick={() => flip(h, k)}>{on && <Icon name="check" size={13} stroke={3} color="#0d2414" />}</Box>; })}
              </Row>
              <Row w={40} justify="end" align="center" gap={3}>
                {over === h.id ? <Button size="sm" h={22} w={22} kind="quiet" icon="x" tip="Stop with this one" onClick={() => setHabits(habits.filter((x) => x !== h))} />
                  : n > 1 && <><Icon name="flame" size={13} color="#ff9d4d" /><Text size="sm" weight="semibold" tabular color="#ff9d4d">{n}</Text></>}
              </Row>
            </Row>
          );
        })}
        {!habits.length && <Text size="sm" color="dim">What would you like to do every day?</Text>}
      </Scroll>
      <Input icon="plus" onSubmit={add} placeholder="Another habit" />
    </Col>
  );
}
