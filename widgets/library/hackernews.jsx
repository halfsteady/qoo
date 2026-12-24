export const widget = {
  name: "Hacker News",
  about: "The front page, with points and the way to the comments.",
  icon: "flame",
  kind: "To read",
  size: [370, 420],
  accent: "#ff7b39",
  settings: { least: { label: "At least this many points", type: "number", value: 0, min: 0, max: 500 } },
  sample: {
    fetch: () => ({
      hits: [["A tiny typeface for tiny screens", 412, 96, "type.example"], ["Show HN: I built a tide clock from an old barometer", 288, 71], ["How the first spreadsheets were drawn by hand", 230, 54, "museum.example"],
        ["Ask HN: What do you keep on your desk?", 187, 341], ["Writing a compositor in a weekend, and the year after", 164, 88, "blog.example"], ["The quiet return of the paper map", 121, 47, "atlas.example"], ["Rust, but for knitting patterns", 98, 33, "knit.example"]]
        .map(([title, points, num_comments, host], i) => ({ objectID: String(i), title, points, num_comments, url: host && `https://${host}/`, created_at_i: Date.now() / 1000 - (i + 1) * 5000 })),
    }),
  },
};

export default function HackerNews({ settings, width }) {
  const { data, error, loading, refresh } = useFetch("https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=40", { every: 300 });
  const [read, setRead] = useStore("read", []);
  useNow("minute");
  const all = (data?.hits ?? []).filter((h) => h.points >= settings.least).sort((a, b) => b.points - a.points);
  const go = (h, url) => { open(url); if (!read.includes(h.objectID)) setRead([...read.slice(-150), h.objectID]); };
  return (
    <Col p={18} pb={8} gap={8}>
      <Row gap={9} align="center">
        <Box w={22} h={22} radius={6} bg="accent" align="center" justify="center"><Text size={13} weight="bold" color="#1b1206">Y</Text></Box>
        <Text weight="semibold" flex={1}>Hacker News</Text>
        <Button size="sm" kind="quiet" icon="refresh-cw" tip="Look again" onClick={refresh} />
      </Row>
      {!all.length && <Col flex={1} align="center" justify="center"><Text color="dim">{loading ? "Fetching…" : error ? "It does not answer just now" : "Nothing with that many points"}</Text></Col>}
      <Scroll flex={all.length ? 1 : 0} gap={0}>
        {all.map((h) => {
          const talk = `https://news.ycombinator.com/item?id=${h.objectID}`, host = h.url && h.url.replace(/^https?:\/\/(www\.)?/, "").split("/")[0];
          return (
            <Row key={h.objectID} gap={12} pl={8} pr={12} py={7} mx={-8} radius={10} align="center" onClick={() => go(h, h.url || talk)}>
              <Text w={34} align="right" weight="semibold" tabular color={h.points > 200 ? "accent" : "dim"}>{h.points}</Text>
              <Col flex={1} gap={2}>
                <Text weight="medium" lines={2} lineHeight={1.3} color={read.includes(h.objectID) ? "dim" : "text"}>{h.title}</Text>
                <Text size="xs" color="faint" lines={1}>{[host, format.ago(h.created_at_i * 1000)].filter(Boolean).join("  ")}</Text>
              </Col>
              <Row h={26} px={8} gap={5} radius={13} bg="text/7" align="center" tip="The comments" onClick={() => go(h, talk)}><Icon name="message-circle" size={13} color="dim" /><Text size="xs" color="dim" tabular>{h.num_comments ?? 0}</Text></Row>
            </Row>
          );
        })}
      </Scroll>
    </Col>
  );
}
