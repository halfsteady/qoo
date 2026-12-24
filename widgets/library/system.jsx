export const widget = {
  name: "This computer",
  about: "Processor, memory, disk, network and battery, as they are now.",
  icon: "cpu",
  kind: "Numbers",
  size: [380, 300],
  accent: "#54d6b4",
  settings: {},
  sample: {
    system: { cpu: 0.34, cores: [0.2, 0.6, 0.35, 0.8, 0.1, 0.4, 0.25, 0.5], memory: { used: 13.2e9, total: 33.5e9 }, disk: { used: 611e9, total: 1000e9 }, net: { down: 5.4e6, up: 7.2e5 }, load: 2.1, battery: { level: 0.82, charging: true }, temperature: 54, uptime: 273600, host: "workbench", sample: true },
  },
};

const LONG = 60;
const heat = (v) => (v > 0.9 ? "bad" : v > 0.75 ? "warn" : "accent");
const long = (s) => (s > 172800 ? `${Math.floor(s / 86400)} days` : s > 7200 ? `${Math.floor(s / 3600)} hours` : `${Math.floor(s / 60)} minutes`);

function Dial({ icon, name, value, words }) {
  return (
    <Col flex={1} align="center" gap={7}>
      <Ring value={value} size={78} thickness={8} color={heat(value)}><Text size={18} weight="semibold" tabular>{Math.round(value * 100)}<Text size={11} color="dim">%</Text></Text></Ring>
      <Col align="center" gap={1}><Text size="sm" weight="medium">{name}</Text><Text size="xs" color="dim" tabular lines={1}>{words}</Text></Col>
    </Col>
  );
}

export default function System({ height }) {
  const s = useSystem(2);
  const past = useRef({ of: null, cpu: [], down: [], up: [] });
  if (!s) return <Col p={18} align="center" justify="center"><Text color="dim">Reading the gauges…</Text></Col>;
  const p = past.current;
  if (p.of !== s) {
    if (!p.cpu.length) { const flat = (v) => Array.from({ length: LONG }, (_, i) => (s.sample ? v * (0.55 + 0.45 * Math.sin((i - LONG) / 3 + 1.4) * Math.sin((i - LONG) / 7 + 1.5)) : 0)); p.cpu = flat(s.cpu); p.down = flat(s.net.down); p.up = flat(s.net.up); }
    p.of = s;
    for (const [k, v] of [["cpu", s.cpu], ["down", s.net.down], ["up", s.net.up]]) p[k] = [...p[k].slice(1 - LONG), v];
  }
  const most = Math.max(...p.down, ...p.up, 50000), gb = (v) => format.bytes(v);
  return (
    <Col p={18} gap={14}>
      <Row gap={9} align="center">
        <Icon name="cpu" size={18} color="accent" />
        <Text weight="semibold" flex={1} lines={1}>{s.host ?? "This computer"}</Text>
        {s.temperature > 0 && <Row gap={3} align="center"><Icon name="thermometer" size={14} color={s.temperature > 85 ? "bad" : "dim"} /><Text size="sm" color="dim" tabular>{Math.round(s.temperature)}°</Text></Row>}
        {s.battery && <Row gap={4} align="center" ml={6}><Icon name={s.battery.charging ? "battery-charging" : s.battery.level < 0.2 ? "battery-low" : "battery-medium"} size={17} color={!s.battery.charging && s.battery.level < 0.2 ? "bad" : "dim"} /><Text size="sm" color="dim" tabular>{Math.round(s.battery.level * 100)}%</Text></Row>}
      </Row>
      <Row gap={8}>
        <Dial name="Processor" value={s.cpu} words={`${s.cores.length} cores`} />
        <Dial name="Memory" value={s.memory.used / s.memory.total} words={`${gb(s.memory.used)} of ${gb(s.memory.total)}`} />
        <Dial name="Disk" value={s.disk.used / s.disk.total} words={`${gb(s.disk.total - s.disk.used)} free`} />
      </Row>
      {height > 250 && (
        <Col flex={1} gap={6} minH={40}>
          <Row gap={14} align="center">
            <Text size="sm" weight="medium" flex={1}>Network</Text>
            <Row gap={4} align="center"><Icon name="arrow-down" size={13} color="accent" /><Text size="sm" color="dim" tabular>{format.bytes(s.net.down)}/s</Text></Row>
            <Row gap={4} align="center"><Icon name="arrow-up" size={13} color="purple" /><Text size="sm" color="dim" tabular>{format.bytes(s.net.up)}/s</Text></Row>
          </Row>
          <Chart bare type="area" flex={1} min={0} max={most * 1.1} thickness={1.6} series={[{ data: p.down, color: "accent" }, { data: p.up, color: "purple" }]} />
        </Col>
      )}
      {height > 350 && <Text size="xs" color="faint">On for {long(s.uptime)}, load {format.number(s.load, 1)}</Text>}
    </Col>
  );
}
