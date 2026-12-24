export const widget = {
  name: "Focus",
  about: "Work a while, rest a while. Everybody here sees the same clock.",
  icon: "timer",
  kind: "Everyday",
  size: [250, 290],
  accent: "#ff7d6b",
  settings: {
    work: { label: "Work, minutes", type: "number", value: 25, min: 1, max: 180 },
    rest: { label: "Rest, minutes", type: "number", value: 5, min: 1, max: 60 },
    say: { label: "Say so when it is over", value: true },
  },
  sample: { store: { mode: "work", left: 1068, done: { [new Date().toDateString()]: 3 } } },
};

export default function Focus({ settings, width, height }) {
  const [mode, setMode] = useStore("mode", "work");
  const [end, setEnd] = useStore("end", null);     // when it is over, if it runs
  const [left, setLeft] = useStore("left", null);  // what was left, if it was stopped (s)
  const [done, setDone] = useStore("done", {});    // how often, by day
  const [by, setBy] = useStore("by", null);
  const now = useNow(end ? "second" : "day"), today = now.toDateString();
  const full = settings[mode] * 60, s = Math.max(0, end ? Math.round((end - Date.now()) / 1000) : left ?? full);
  const go = (to) => { setMode(to); setLeft(null); setEnd(null); };

  useEffect(() => {
    if (!end || end - Date.now() > 500) return;
    if (mode === "work") setDone({ [today]: (done[today] ?? 0) + 1 });
    if (settings.say) notify(mode === "work" ? "Time for a rest" : "Back to work", mode === "work" ? `${settings.rest} minutes, away from the screen.` : "");
    go(mode === "work" ? "rest" : "work");
  }, [s]);
  const press = (e) => {
    if (end) { setLeft(s); setEnd(null); } else { setEnd(Date.now() + s * 1000); setLeft(null); setBy({ name: e.by.name, color: e.by.color }); }
  };
  const d = Math.max(90, Math.min(width - 40, height - 118)), color = mode === "work" ? "accent" : "teal", n = done[today] ?? 0;
  return (
    <Col p={16} gap={12} align="center" justify="between">
      <Choice size="sm" self="stretch" value={mode} onChange={go} options={[{ value: "work", label: "Work" }, { value: "rest", label: "Rest" }]} />
      <Ring value={s / full} size={d} thickness={d * 0.055} color={color}>
        <Text size={d * 0.25} weight="semibold" tabular>{Math.floor(s / 60)}:{String(s % 60).padStart(2, "0")}</Text>
        <Text size="sm" color="dim" lines={1}>{end && by ? `Started by ${by.name}` : n ? `${n} done today` : mode === "work" ? "Ready" : "Take a break"}</Text>
      </Ring>
      <Row gap={8}>
        <Button kind="primary" color={color} icon={end ? "pause" : "play"} w={108} onClick={press}>{end ? "Pause" : left ? "Go on" : "Start"}</Button>
        <Button icon="rotate-ccw" tip="From the start" onClick={() => go(mode)} />
      </Row>
    </Col>
  );
}
