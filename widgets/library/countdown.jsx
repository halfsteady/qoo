export const widget = {
  name: "Countdown",
  about: "How long until the day you are waiting for.",
  icon: "hourglass",
  kind: "Everyday",
  size: [320, 170],
  accent: "#c79bff",
  settings: {
    title: { label: "What for", value: "New Year" },
    date: { label: "When (2027-06-30 18:00)", value: "" },
  },
  keeps: {
    event: { example: { title: "Opening night", date: "2027-06-30 18:00" }, about: "A title and local YYYY-MM-DD date with optional HH:mm. A date in settings takes precedence." },
  },
  sample: {},
};

function when(text, now) {
  const m = /^\s*(\d{4})-(\d\d?)-(\d\d?)(?:[ T]+(\d\d?):(\d\d))?/.exec(text ?? "");
  return m ? new Date(+m[1], +m[2] - 1, +m[3], +(m[4] ?? 0), +(m[5] ?? 0)) : new Date(now.getFullYear() + 1, 0, 1);
}

export default function Countdown({ settings, width, height }) {
  const [event] = useStore("event", null);
  const target = settings.date || !event?.date ? settings : event;
  const now = useNow("second"), to = when(target.date, now), gone = to <= now;
  let s = Math.floor(Math.abs(to - now) / 1000);
  const parts = [["days", Math.floor(s / 86400)], ["hours", Math.floor(s / 3600) % 24], ["min", Math.floor(s / 60) % 60], ["sec", s % 60]];
  const shown = parts[0][1] > 999 || width < 230 ? parts.slice(0, 2) : parts[0][1] ? parts : parts.slice(1);
  const size = Math.max(20, Math.min((width - 36) / shown.length / 2.1, height * 0.3));
  return (
    <Col p={18} gap={10} justify="between" bg={["accent/20", "accent/3"]} angle={145}>
      <Row gap={8} align="center"><Icon name="hourglass" size={17} color="accent" /><Text weight="semibold" flex={1} lines={1}>{String(target.title ?? settings.title)}</Text></Row>
      <Row gap={8}>
        {shown.map(([name, n]) => (
          <Col key={name} flex={1} align="center" gap={1} py={8} radius={12} bg="text/7">
            <Text size={size} weight="semibold" tabular lineHeight={1.1}>{n}</Text>
            <Text size="xs" color="dim">{n === 1 && name !== "min" && name !== "sec" ? name.slice(0, -1) : name}</Text>
          </Col>
        ))}
      </Row>
      <Text size="sm" color="dim" lines={1}>{gone ? "Since " : ""}{format.date(to, to.getHours() || to.getMinutes() ? "EEEE d MMMM yyyy, HH:mm" : "EEEE d MMMM yyyy")}</Text>
    </Col>
  );
}
