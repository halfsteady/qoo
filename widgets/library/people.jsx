export const widget = {
  name: "Who is here",
  about: "Everybody on this qoo, people and agents, and the desktop each is on.",
  icon: "users",
  kind: "Together",
  size: [280, 270],
  accent: "#8ab4ff",
  settings: {},
  sample: {
    qoo: {
      people: [{ name: "Mia", color: "#ff8a5c", here: true, desktop: 1 }, { name: "Theo", color: "#5cc8ff", here: true, desktop: 3 }, { name: "Finch", color: "#d99bff", here: true, agent: true, desktop: 2, doing: { state: "working", text: "Running tests", since: Date.now() - 60000 } }, { name: "Ada", color: "#8be08b", here: false }],
      desktops: [{ name: "Home", index: 1, windows: 3 }, { name: "Work", index: 2, windows: 5 }, { name: "Plans", index: 3, windows: 1 }], windows: [],
    },
  },
};

const first = (name) => (/^\d+$/.test(name) ? name : [...name][0].toUpperCase());

export default function People() {
  const { people, desktops } = useQoo();
  const here = people.filter((p) => p.here), away = people.filter((p) => !p.here);
  const called = (n) => { const d = desktops.find((d) => d.index === n); return d ? (/^\d+$/.test(d.name) ? `Desktop ${d.name}` : d.name) : null; };
  const One = ({ p }) => {
    const on = p.here && called(p.desktop);
    const status = p.agent && p.doing?.text;
    const detail = status ? status + (on ? ` · ${on}` : "") : (p.agent ? "Agent" : "Here") + (on ? `, on ${on}` : "");
    return (
      <Row h={46} px={8} mx={-8} gap={12} radius={11} align="center" opacity={p.here ? 1 : 0.5} onClick={on ? () => goTo({ desktop: p.desktop }) : undefined} tip={on ? "Go there" : undefined}>
        <Box w={32} h={32} radius={16} bg={p.color + "/26"} border={p.color} borderW={1.5} align="center" justify="center">
          {p.agent ? <Icon name="bot" size={17} color={p.color} /> : <Text weight="semibold" color={p.color}>{first(p.name)}</Text>}
        </Box>
        <Col flex={1} gap={1}><Text weight="medium" lines={1}>{p.name}</Text><Text size="xs" color="dim" lines={1}>{p.here ? detail : "Away"}</Text></Col>
        {on && <Icon name="chevron-right" size={15} color="faint" />}
      </Row>
    );
  };
  return (
    <Col p={18} pb={10} gap={8}>
      <Row gap={9} align="center"><Icon name="users" size={18} color="accent" /><Text weight="semibold" flex={1}>Who is here</Text><Text size="sm" color="dim" tabular>{here.length}</Text></Row>
      <Scroll flex={1} gap={0}>{[...here, ...away].map((p, i) => <One key={p.name + i} p={p} />)}</Scroll>
    </Col>
  );
}
