export const widget = {
  name: "Links",
  about: "The pages you go to every day, one click away.",
  icon: "bookmark",
  kind: "To read",
  size: [320, 244],
  accent: "#ffb45c",
  settings: { title: { label: "What they are for", value: "Links" } },
  keeps: {
    links: { example: [{ name: "Trail map", url: "https://example.org/map" }, { name: "Campsites", url: "https://example.org/camps" }], about: "Bookmarks in display order, each with a name and a full web address." },
  },
  sample: { store: { links: [["Mail", "https://mail.example"], ["Calendar", "https://calendar.example"], ["Repository", "https://code.example"], ["Radio", "https://radio.example"], ["Maps", "https://maps.example"], ["Recipes", "https://cook.example"], ["Library", "https://library.example"]].map(([name, url]) => ({ name, url })) } },
};

const HUES = ["#ff8a5c", "#5cc8ff", "#8be08b", "#d99bff", "#ffd75e", "#ff8fb4", "#6fd8c9", "#8fa2ff"];
const host = (url) => url.replace(/^https?:\/\/(www\.)?/, "").split(/[/?#]/)[0];
const hue = (s) => HUES[[...s].reduce((n, c) => (n * 31 + c.charCodeAt(0)) >>> 0, 7) % HUES.length];

export default function Links({ settings, width }) {
  const [saved, setLinks] = useStore("links", []);
  const links = (Array.isArray(saved) ? saved : []).flatMap((link) => {
    const url = typeof link === "string" ? link : link?.url;
    if (typeof url !== "string" || !url.trim()) return [];
    return [{ url, name: String(link.name ?? "").trim() || host(url) || url }];
  });
  const [editing, setEditing] = useState(false);
  const add = (t) => { // "Name https://…", or only the address
    const m = /^(.*?)\s*((?:https?:\/\/|(?=[\w-]+(?:\.[\w-]+)+))\S+)\s*$/.exec(t.trim());
    if (!m) return;
    const url = /^https?:/.test(m[2]) ? m[2] : "https://" + m[2], h = host(url).split(".");
    setLinks([...links, { url, name: m[1] || h[Math.max(0, h.length - 2)].replace(/^./, (c) => c.toUpperCase()) }]);
  };
  const cols = Math.max(2, Math.floor((width - 28) / 72)), busy = editing || !links.length;
  return (
    <Col p={16} gap={12}>
      <Row gap={9} align="center">
        <Icon name="bookmark" size={18} color="accent" /><Text weight="semibold" flex={1} lines={1}>{settings.title}</Text>
        {links.length > 0 && <Button size="sm" kind="quiet" icon={editing ? "check" : "pencil"} tip={editing ? "Done" : "Add and remove"} onClick={() => setEditing(!editing)} />}
      </Row>
      <Scroll flex={1}>
        <Grid cols={cols} gap={4}>
          {links.map((l, i) => {
            const color = hue(l.name + host(l.url));
            return (
              <Col key={l.url + i} align="center" gap={6} py={8} radius={12} tip={editing ? "Take it away" : host(l.url)} onClick={() => (editing ? setLinks(links.filter((x) => x !== l)) : open(l.url))}>
                <Box w={42} h={42} radius={13} bg={[color + "/44", color + "/22"]} angle={150} border={color + "/40"} align="center" justify="center">
                  {editing ? <Icon name="x" size={18} color="bad" /> : <Text size={18} weight="bold" color={color}>{[...l.name][0].toUpperCase()}</Text>}
                </Box>
                <Text size="xs" color="dim" lines={1}>{l.name}</Text>
              </Col>
            );
          })}
        </Grid>
        {!links.length && <Text size="sm" color="dim">Paste an address below, with a name before it if you like.</Text>}
      </Scroll>
      {busy && <Input focus icon="link" onSubmit={add} placeholder="Radio https://…" />}
    </Col>
  );
}
