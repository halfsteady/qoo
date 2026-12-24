export const widget = {
  name: "On this day",
  about: "What happened on this date, from Wikipedia. Turn the page for another year.",
  icon: "scroll-text",
  kind: "To read",
  size: [330, 250],
  accent: "#e3b873",
  settings: { language: { label: "Wikipedia in", value: "en" } },
  sample: { fetch: () => ({ selected: [{ year: 1818, text: "“Silent Night” is sung for the first time, in the village church of Oberndorf bei Salzburg.", pages: [{}] }, { year: 1, text: "", pages: [] }, { year: 2, text: "", pages: [] }] }) },
};

export default function OnThisDay({ settings }) {
  const day = useNow("day");
  const { data, error } = useFetch(`https://${settings.language.replace(/[^a-z-]/g, "") || "en"}.wikipedia.org/api/rest_v1/feed/onthisday/selected/${format.date(day, "MM/dd")}`, { every: 43200 });
  const [turn, setTurn] = useState(0);
  const all = data?.selected ?? data?.events ?? [], it = all.length ? all[((turn % all.length) + all.length) % all.length] : null;
  const page = it?.pages?.[0], picture = page?.thumbnail?.source;
  return (
    <Col p={20} pb={12} gap={8}>
      <Row align="center" gap={9}><Icon name="scroll-text" size={17} color="accent" /><Text size="sm" weight="semibold" color="dim" flex={1}>{format.date(day, "d MMMM")}</Text></Row>
      {!it ? <Text color="dim">{error ? "Wikipedia does not answer just now" : "Turning the pages…"}</Text> : (
        <Row flex={1} gap={14} align="start">
          <Col flex={1} gap={5} self="stretch">
            <Text size={34} font="serif" weight="semibold" color="accent" lineHeight={1.05}>{it.year}</Text>
            <Text font="serif" size={15.5} lineHeight={1.4} flex={1} lines={7}>{it.text}</Text>
          </Col>
          {picture && <Image src={picture} w={84} h={104} radius={9} fit="cover" mt={6} />}
        </Row>
      )}
      <Row align="center" gap={2}>
        <Text size="xs" color="faint" flex={1} tabular>{all.length > 1 ? `${(((turn % all.length) + all.length) % all.length) + 1} of ${all.length}` : ""}</Text>
        {page?.content_urls && <Button size="sm" kind="quiet" icon="external-link" tip="Read more" onClick={() => open(page.content_urls.desktop.page)} />}
        <Button size="sm" kind="quiet" icon="chevron-left" onClick={() => setTurn(turn - 1)} />
        <Button size="sm" kind="quiet" icon="chevron-right" onClick={() => setTurn(turn + 1)} />
      </Row>
    </Col>
  );
}
