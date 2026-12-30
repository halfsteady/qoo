export const widget = {
  name: "Poll",
  about: "Ask everybody here something: each has one vote.",
  icon: "vote",
  kind: "Together",
  size: [310, 300],
  accent: "#9a8cff",
  settings: { many: { label: "More than one choice each", value: false } },
  keeps: {
    question: { example: "What should we cook?", about: "The question above the choices." },
    options: {
      example: [{ id: 1, text: "Tacos", votes: { Mia: "#ff8a5c" } }, { id: 2, text: "Noodles", votes: {} }],
      about: "Give each choice a unique id and text, with votes mapping voter names to colours or {} for none.",
    },
  },
  sample: {
    store: {
      question: "Where shall we eat on Friday?",
      options: [{ id: 1, text: "The noodle place", votes: { Mia: "#ff8a5c", Theo: "#5cc8ff", Ada: "#8be08b" } }, { id: 2, text: "Pizza at the canal", votes: { Kai: "#ffd75e" } }, { id: 3, text: "We cook ourselves", votes: { Noor: "#d99bff", Sam: "#ff9fc0" } }],
    },
  },
};

export default function Poll({ settings }) {
  const [question, setQuestion] = useStore("question", "");
  const [saved, setOptions] = useStore("options", []);
  const options = (Array.isArray(saved) ? saved : []).filter((x) => x != null).map((x, i) => {
    const o = typeof x === "object" ? x : { text: x };
    const votes = o.votes && typeof o.votes === "object" && !Array.isArray(o.votes) ? o.votes : {};
    return { ...o, id: o.id ?? "option-" + i, text: String(o.text ?? ""), votes };
  });
  const all = options.reduce((n, o) => n + Object.keys(o.votes).length, 0), most = Math.max(1, ...options.map((o) => Object.keys(o.votes).length));
  const vote = (choice) => ({ by }) => setOptions(options.map((o) => {
    const { [by.name]: had, ...others } = o.votes;
    if (o === choice) return { ...o, votes: had ? others : { ...o.votes, [by.name]: by.color } };
    return settings.many ? o : { ...o, votes: others };
  }));
  const add = (t) => { if (t.trim()) { setOptions([...options, { id: Date.now(), text: t.trim(), votes: {} }]); } };
  return (
    <Col p={18} gap={11}>
      <TextArea plain hug size={17} weight="semibold" value={String(question ?? "")} onChange={setQuestion} placeholder="What do you want to know?" />
      <Scroll flex={1} gap={7}>
        {options.map((o) => {
          const who = Object.entries(o.votes), n = who.length;
          return (
            <Box key={o.id} minH={42} radius={11} bg="text/7" clip onClick={vote(o)}>
              <Bar share={n / most} strong={n === most && all > 0} />
              <Row px={12} align="center" gap={8}>
                <Text flex={1} weight="medium" lines={2}>{o.text}</Text>
                <Row gap={-5}>{who.slice(0, 5).map(([name, color]) => <Box key={name} w={17} h={17} radius={9} bg={color} border="#1b1e27" borderW={2} tip={name} />)}</Row>
                {n > 0 && <Text size="sm" weight="semibold" tabular>{n}</Text>}
                {!n && <Button size="sm" kind="quiet" icon="x" tip="Take it off" onClick={() => setOptions(options.filter((x) => x !== o))} />}
              </Row>
            </Box>
          );
        })}
        {options.length === 0 && <Text size="sm" color="dim">Add what there is to choose from. Everybody votes with a click.</Text>}
      </Scroll>
      <Input icon="plus" onSubmit={add} placeholder="Another choice" />
    </Col>
  );
}

function Bar({ share, strong }) {
  const k = useSmooth(share, 300);
  return <Row>{k > 0.01 && <Box w={k * 100 + "%"} bg={strong ? "accent/42" : "accent/20"} />}</Row>;
}
