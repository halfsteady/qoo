export const widget = {
  name: "News",
  about: "What your papers and feeds say, newest first.",
  icon: "newspaper",
  kind: "To read",
  size: [380, 440],
  accent: "#ff7a70",
  settings: {
    feeds: { label: "Feeds, one on a line", type: "text", many: true, value: "https://feeds.bbci.co.uk/news/world/rss.xml\nhttps://www.theguardian.com/international/rss" },
    pictures: { label: "Pictures", value: true },
  },
  sample: {
    settings: { feeds: "one\ntwo" },
    fetch: (url) => ({
      title: url === "one" ? "The Morning Post" : "Harbour Radio",
      items: (url === "one"
        ? [["The night train to the coast is back after eleven years", 14], ["Small island votes to keep its lighthouse keeper", 95], ["What a warm winter does to the apple trees", 300]]
        : [["Two new bridges, and one of them is only for bicycles", 41], ["Old harbour hall opens as a library on Saturday", 180], ["Record number of storks seen over the delta", 420]]
      ).map(([title, ago]) => ({ title, link: "x", date: Date.now() - ago * 60000 })),
    }),
  },
};

const source = (feed, url) => (feed?.title ?? url.replace(/^https?:\/\/(www\.|feeds\.|rss\.)?/, "").split("/")[0]).split(/ [-–|»:] /)[0].slice(0, 28);

function Story({ item, first, pictures }) {
  return (
    <Row gap={12} px={10} py={first ? 10 : 8} mx={-10} radius={11} align="center" onClick={() => open(item.link)}>
      <Col flex={1} gap={4}>
        <Text size={first ? 17 : 14} weight={first ? "semibold" : "medium"} lines={first ? 3 : 2} lineHeight={1.3}>{item.title}</Text>
        <Text size="sm" color="dim" lines={1}><Text color="accent">{item.from}</Text>{item.date ? "  " + format.ago(item.date) : ""}</Text>
      </Col>
      {pictures && item.image && <Image src={item.image} w={first ? 92 : 58} h={first ? 74 : 46} radius={8} fit="cover" />}
    </Row>
  );
}

export default function News({ settings }) {
  const [only, setOnly] = useState(null);
  useNow("minute");
  const urls = settings.feeds.split(/\s+/).filter(Boolean).slice(0, 8);
  const feeds = urls.map((url) => ({ url, ...useFetch(url, { as: "feed", every: 600 }) }));
  const seen = new Set();
  const all = feeds.flatMap((f) => (f.data?.items ?? []).slice(0, 25).map((i) => ({ ...i, from: source(f.data, f.url), url: f.url })))
    .filter((i) => i.title && !seen.has(i.title) && seen.add(i.title)).sort((a, b) => (b.date ?? 0) - (a.date ?? 0));
  const shown = (only ? all.filter((i) => i.url === only) : all).slice(0, 40);
  const waiting = feeds.some((f) => f.loading), wrong = feeds.filter((f) => f.error);
  return (
    <Col p={18} pb={8} gap={8}>
      <Row gap={9} align="center">
        <Icon name="newspaper" size={18} color="accent" />
        <Text weight="semibold" flex={1}>News</Text>
        <Button size="sm" kind="quiet" icon="refresh-cw" tip="Look again" onClick={() => feeds.forEach((f) => f.refresh())} />
      </Row>
      {urls.length > 1 && (
        <Row gap={5} clip>
          {[null, ...urls].map((u) => (
            <Row key={u ?? "all"} h={25} px={10} radius={13} shrink={u ? 1 : 0} align="center" bg={only === u ? "accent/24" : "text/7"} onClick={() => setOnly(u)}>
              <Text size="sm" weight="medium" lines={1} color={only === u ? "accent" : "dim"}>{u ? source(feeds.find((f) => f.url === u)?.data, u) : "All"}</Text>
            </Row>
          ))}
        </Row>
      )}
      {shown.length ? (
        <Scroll flex={1} gap={0}>{shown.map((i, k) => <Story key={i.link + k} item={i} first={k === 0} pictures={settings.pictures} />)}</Scroll>
      ) : (
        <Col flex={1} align="center" justify="center" gap={8}>
          <Icon name={waiting ? "loader" : "wifi-off"} size={26} color="faint" />
          <Text color="dim">{waiting ? "Fetching the news…" : urls.length ? "Nothing came through" : "Add a feed in the settings"}</Text>
        </Col>
      )}
      {shown.length > 0 && wrong.length > 0 && <Text size="xs" color="faint" pb={6} lines={1}>Nothing from {wrong.map((f) => source(null, f.url)).join(", ")}</Text>}
    </Col>
  );
}
