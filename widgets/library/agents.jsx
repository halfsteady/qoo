export const widget = {
  name: "Agents",
  about: "See what agents are doing and who needs you. Press one to visit its desktop.",
  icon: "bot",
  kind: "Together",
  size: [352, 356],
  accent: "#98baff",
  settings: {},
  sample: {
    qoo: {
      people: [
        { name: "Finch", color: "#70dbac", agent: true, here: true, desktop: 2, doing: { state: "working", text: "Running the tests", since: Date.now() - 720000 } },
        { name: "Orchid", color: "#e4a0ff", agent: true, here: true, desktop: 1, doing: { state: "waiting", text: "Which sketch should I use?", since: Date.now() - 180000 } },
        { name: "Maple", color: "#ff9a83", agent: true, here: true, desktop: 3, paused: true, doing: { state: "working", text: "Sorting the photos", since: Date.now() - 3900000 } },
        { name: "Lumen", color: "#89baff", agent: true, here: true, desktop: 2, doing: { state: "idle", text: "Tests passed", since: Date.now() - 240000 } },
      ],
      desktops: [{ name: "Studio", index: 1 }, { name: "Work", index: 2 }, { name: "3", index: 3 }], windows: [],
    },
  },
};

function elapsed(now, since) {
  const m = Math.max(0, Math.floor((now - since) / 60000));
  if (m < 60) return m ? m + "m" : "<1m";
  if (m < 1440) return Math.floor(m / 60) + "h" + (m % 60 ? " " + m % 60 + "m" : "");
  const hours = Math.floor(m / 60) % 24;
  return Math.floor(m / 1440) + "d" + (hours ? " " + hours + "h" : "");
}

const waiting = (p) => p.doing?.state === "waiting";

export default function Agents({ width, height }) {
  const { people, desktops } = useQoo(), now = useNow("minute");
  const agents = people.filter((p) => p.agent && p.here).sort((a, b) => waiting(b) - waiting(a));
  const n = agents.filter(waiting).length, small = width < 300, pad = small ? 10 : 14;
  const single = agents.length === 1;
  const lines = single ? 7 : (height - 36 - 2 * pad) / agents.length >= 90 ? 2 : 1;
  return (
    <Col p={pad} gap={10}>
      <Row align="center" gap={9} px={4} h={26}>
        <Icon name="bot" size={21} color="accent" />
        <Text size={16} weight="semibold">Agents</Text>
        {agents.length > 0 && <Text size="sm" color="dim" tabular>{agents.length}</Text>}
        <Spacer />
        {n > 0 && <Row bg="warn" px={10} py={4} radius={12}><Text size={12} color="#261b0b" weight="bold">{n} waiting</Text></Row>}
      </Row>
      {agents.length === 0 ? (
        <Col flex={1} justify="center" align="center" gap={9} pb={22}>
          <Icon name="bot" size={34} stroke={1.5} color="faint" />
          <Text weight="medium">No agents here</Text>
          <Text size="sm" align="center" color="dim">Lend a cursor in Qooers to see{"\n"}what an agent is doing.</Text>
        </Col>
      ) : (
        <Scroll flex={1} gap={4}>
          {agents.map((p, i) => {
            const d = desktops.find((d) => d.index === p.desktop);
            const place = d && (/^\d+$/.test(d.name) ? "Desktop " + d.name : d.name);
            const doing = p.doing, ask = waiting(p), active = doing?.state === "working";
            const state = p.paused ? "Paused" : ask ? "Waiting" : active ? "Working" : doing ? "Idle" : "Here";
            const icon = p.paused ? "pause" : ask ? "message-circle-question-mark" : active ? "activity" : "bot";
            const color = p.paused ? "dim" : ask ? "warn" : active ? "good" : "dim";
            return (
              <Row key={p.name + i} px={small ? 7 : 10} py={single ? 13 : 8} gap={small ? 8 : 11} align="center" radius={12}
                bg={ask ? "warn/12" : undefined} border={ask ? "warn/35" : undefined}
                onClick={d ? () => goTo({ desktop: d.index }) : undefined} tip={[p.name, doing?.text, place].filter(Boolean).join(" · ")}>
                <Box w={32} h={32} radius={10} align="center" justify="center" bg={ask ? "warn/20" : p.color + "/18"}>
                  <Icon name={icon} size={18} color={ask ? "warn" : p.paused ? "dim" : p.color} />
                </Box>
                <Col flex={1} gap={single ? 6 : 2}>
                  <Row align="center" gap={6}>
                    <Text weight="semibold" size={single && !small ? 16 : 14} lines={single ? 2 : 1} flex={1}>{p.name}</Text>
                    {doing && <Text size="xs" color={ask ? "warn" : "dim"} tabular>{elapsed(now, doing.since)}</Text>}
                  </Row>
                  {doing?.text && <Text size={single && !small ? 15 : 13} lines={lines} color={p.paused ? "dim" : "text"}>{doing.text}</Text>}
                  <Row gap={6} align="center">
                    <Text size="xs" weight="medium" color={color}>{state}</Text>
                    {place && <Text size="xs" color="dim" lines={1} flex={1}>·  {place}</Text>}
                  </Row>
                </Col>
                {d && <Icon name="chevron-right" size={15} color={ask ? "warn" : "faint"} />}
              </Row>
            );
          })}
        </Scroll>
      )}
    </Col>
  );
}
