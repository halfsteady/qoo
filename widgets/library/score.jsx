export const widget = {
  name: "Score",
  about: "Who has how many points. Press Join and you are in.",
  icon: "trophy",
  kind: "Together",
  size: [280, 280],
  accent: "#ffd05c",
  settings: { title: { label: "Of what", value: "Score" }, low: { label: "The fewest points win", value: false } },
  keeps: {
    players: { example: [{ name: "Lina", color: "#678bea", n: 7 }, { name: "Teo", color: "#ff8a5c", n: 6 }], about: "Each player has a name, a dot colour and a score in n." },
  },
  sample: { settings: { title: "Table tennis" }, store: { players: [{ name: "Mia", color: "#ff8a5c", n: 11 }, { name: "Theo", color: "#5cc8ff", n: 9 }, { name: "Ada", color: "#8be08b", n: 6 }] } },
};

export default function Score({ settings, width }) {
  const small = width < 244;
  const [saved, setPlayers] = useStore("players", []);
  const players = (Array.isArray(saved) ? saved : []).filter((p) => p?.name != null).map((p) => ({
    ...p, name: String(p.name), color: typeof p.color === "string" ? p.color : "accent", n: Number.isFinite(+p.n) ? +p.n : 0,
  }));
  const best = players.length > 1 && players.some((p) => p.n !== players[0].n) ? (settings.low ? Math.min : Math.max)(...players.map((p) => p.n)) : null;
  const set = (p, n) => setPlayers(players.map((x) => (x === p ? { ...p, n } : x)));
  const join = ({ by }) => { if (!players.some((p) => p.name === by.name)) setPlayers([...players, { name: by.name, color: by.color, n: 0 }]); };
  const add = (t) => { if (t.trim()) { setPlayers([...players, { name: t.trim(), color: ["#d99bff", "#ffd75e", "#ff8fb4", "#6fd8c9"][players.length % 4], n: 0 }]); } };
  return (
    <Col p={small ? 12 : 18} gap={8}>
      <Row gap={9} align="center">
        <Icon name="trophy" size={18} color="accent" /><Text weight="semibold" flex={1} lines={1}>{settings.title}</Text>
        {players.some((p) => p.n) && <Button size="sm" kind="quiet" icon="rotate-ccw" tip="Everybody back to 0" onClick={() => setPlayers(players.map((p) => ({ ...p, n: 0 })))} />}
      </Row>
      <Scroll flex={1} gap={4}>
        {players.map((p) => (
          <Row key={p.name} h={46} gap={small ? 4 : 10} px={small ? 4 : 10} radius={12} bg="text/6" align="center">
            <Box w={10} h={10} radius={5} bg={p.color} />
            <Text weight="medium" flex={1} lines={1}>{p.name}</Text>
            {p.n === best && <Icon name="crown" size={16} color="accent" />}
            <Button size="sm" kind="quiet" icon="minus" onClick={() => (p.n === 0 && !settings.low ? setPlayers(players.filter((x) => x !== p)) : set(p, p.n - 1))} tip={p.n === 0 ? "Out" : undefined} />
            <Text size={22} weight="semibold" w={34} align="center" tabular>{p.n}</Text>
            <Button size="sm" icon="plus" onClick={() => set(p, p.n + 1)} />
          </Row>
        ))}
        {!players.length && <Text size="sm" color="dim">Nobody plays yet.</Text>}
      </Scroll>
      <Row gap={8}><Input flex={1} onSubmit={add} placeholder={small ? "Name" : "Somebody else"} /><Button kind="primary" onClick={join}>Join</Button></Row>
    </Col>
  );
}
