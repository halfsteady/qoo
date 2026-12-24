export const widget = {
  name: "Page",
  about: "Paste HTML, or give it an address: to read here, or as the real page.",
  icon: "file-code",
  kind: "To read",
  size: [440, 460],
  accent: "#ff9466",
  settings: { big: { label: "Large letters", value: false } },
  sample: {
    store: {
      page: { html: `<title>The lighthouse</title><h1>The lighthouse on the point</h1><p>Built in <b>1861</b>, it was lit by <i>oil</i> until 1922. The keeper's log is kept in the <a href="https://museum.example">harbour museum</a>.</p>
<h2>Before you go</h2><ul><li>The stairs have <code>214</code> steps</li><li>Bring a coat: it is windy up there</li></ul><table><tr><th>Season</th><th>Open</th></tr><tr><td>Summer</td><td>10 to 18</td></tr><tr><td>Winter</td><td>11 to 15</td></tr></table><blockquote>On a clear day you can see three countries.</blockquote>` },
    },
  },
};

/* ---- from HTML to what can be read ---- */

const NAMED = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: "\u00a0", copy: "©", reg: "®", trade: "™", hellip: "…", mdash: "—", ndash: "–", lsquo: "‘", rsquo: "’", ldquo: "“", rdquo: "”", bull: "•", middot: "·", times: "×", euro: "€", pound: "£", deg: "°", laquo: "«", raquo: "»", rarr: "→", larr: "←", shy: "", zwnj: "", eacute: "é", egrave: "è", agrave: "à", ccedil: "ç", ouml: "ö", uuml: "ü", auml: "ä", szlig: "ß" };
const plain = (s) => s.replace(/&(#x[0-9a-f]+|#\d+|\w+);/gi, (all, n) => { if (n[0] !== "#") return NAMED[n] ?? all; const c = /^#x/i.test(n) ? parseInt(n.slice(2), 16) : +n.slice(1); return c > 0 && c < 0x110000 ? String.fromCodePoint(c) : all; });
const VOID = new Set(["br", "hr", "img", "input", "meta", "link", "source", "wbr", "area", "base", "col", "embed", "track"]);
const SKIP = new Set(["script", "style", "noscript", "template", "svg", "head", "iframe", "object", "select", "textarea", "math", "canvas", "video", "audio"]);
const INLINE = new Set(["a", "abbr", "b", "bdi", "cite", "code", "data", "del", "dfn", "em", "font", "i", "ins", "kbd", "label", "mark", "q", "s", "samp", "small", "span", "strong", "sub", "sup", "time", "u", "var", "wbr", "br", "#text"]);
const SHUTS = { li: ["li"], p: ["p"], tr: ["tr", "td", "th"], td: ["td", "th"], th: ["td", "th"], dt: ["dt", "dd"], dd: ["dt", "dd"], option: ["option"] };

function parse(html) {
  const root = { tag: "root", at: {}, kids: [] }, open_ = [root], re = /<!--[\s\S]*?(?:-->|$)|<!\[CDATA\[([\s\S]*?)\]\]>|<[!?][^>]*>|<\/([a-z][\w-]*)[^>]*>|<([a-z][\w-]*)((?:"[^"]*"|'[^']*'|[^"'>])*)>|[^<]+|</gi;
  let title = "", m, n = 0;
  while ((m = re.exec(html)) && n++ < 60000) {
    const top = open_[open_.length - 1], tag = (m[3] ?? "").toLowerCase();
    if (tag) {
      const at = {};
      for (const a of (m[4] ?? "").matchAll(/([\w:-]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g)) at[a[1].toLowerCase()] = plain(a[2] ?? a[3] ?? a[4] ?? "");
      if (SKIP.has(tag) && tag !== "head" || tag === "title") {
        const end = html.toLowerCase().indexOf("</" + tag, re.lastIndex);
        if (tag === "title" && end > 0) title ||= plain(html.slice(re.lastIndex, end)).trim();
        if (!/\/\s*$/.test(m[4] ?? "")) re.lastIndex = end < 0 ? html.length : html.indexOf(">", end) + 1 || html.length;
        continue;
      }
      while (SHUTS[tag]?.includes(open_[open_.length - 1].tag) || (open_[open_.length - 1].tag === "p" && !INLINE.has(tag) && tag !== "img")) open_.pop();
      const node = { tag, at, kids: [] };
      open_[open_.length - 1].kids.push(node);
      if (!VOID.has(tag) && open_.length < 200) open_.push(node);
    } else if (m[2]) {
      const k = open_.findLastIndex((x) => x.tag === m[2].toLowerCase());
      if (k > 0) open_.length = k;
    } else if (m[1] !== undefined || (m[0][0] !== "<" || m[0] === "<")) {
      top.kids.push({ tag: "#text", text: m[1] ?? plain(m[0]) });
    }
  }
  return { root, title };
}
const hidden = (n) => n.at && ("hidden" in n.at || n.at["aria-hidden"] === "true" || /display:\s*none/.test(n.at.style ?? ""));
const find = (n, tag) => { for (const k of n.kids ?? []) { if (k.tag === tag) return k; const f = find(k, tag); if (f) return f; } return null; };
const words = (n) => (n.tag === "#text" ? n.text : (n.kids ?? []).map(words).join(""));

/* ---- and to what is drawn ---- */

const full = (url, base) => {
  if (!url || /^(https?:|data:image|mailto:)/.test(url)) return url;
  const m = /^(https?:)(\/\/[^/?#]+)([^?#]*)/.exec(base ?? "");
  if (!m || /^[a-z]+:/i.test(url) || url[0] === "#") return null;
  if (url.startsWith("//")) return m[1] + url;
  const path = (url[0] === "/" ? url : (m[3].replace(/[^/]*$/, "") || "/") + url).split("/"), out = [];
  for (const p of path) if (p === "..") out.length > 1 && out.pop(); else if (p !== ".") out.push(p);
  return m[1] + m[2] + out.join("/");
};
const LOOKS = { b: { weight: "bold" }, strong: { weight: "bold" }, th: { weight: "semibold" }, i: { italic: true }, em: { italic: true }, cite: { italic: true }, var: { italic: true }, u: { underline: true }, ins: { underline: true }, s: { strike: true }, del: { strike: true }, code: { font: "mono", color: "accent" }, kbd: { font: "mono" }, samp: { font: "mono" }, small: { color: "dim" }, mark: { color: "#ffe08a" } };

function inline(n, s, i) {
  if (n.tag === "#text") return n.text.replace(/[ \t\r\n]+/g, " ");
  if (n.tag === "br") return "\n";
  if (hidden(n)) return null;
  const kids = n.kids.map((k, i) => inline(k, s, i)), to = n.tag === "a" && full(n.at.href, s.base);
  if (to) return <Text key={i} color="accent" underline onClick={() => s.go(to)}>{kids}</Text>;
  return LOOKS[n.tag] ? <Text key={i} {...LOOKS[n.tag]}>{kids}</Text> : kids;
}

/* Things that go on in a line, together; everything else by itself. */
function Blocks({ kids, s, p = {} }) {
  const out = [];
  let line = [];
  const flush = () => { if (line.some((n) => words(n).trim())) out.push(<Text key={out.length} size={s.size} lineHeight={1.45} {...p}>{line.map((n, i) => inline(n, s, i))}</Text>); line = []; };
  for (const n of kids) {
    if (n.tag !== "#text" && hidden(n)) continue;
    if (INLINE.has(n.tag) && !find(n, "img") && !find(n, "div") && !find(n, "p")) line.push(n);
    else { flush(); out.push(<Block key={out.length} n={n} s={s} p={p} />); }
  }
  flush();
  return out;
}

function Block({ n, s, p }) {
  const inner = (more) => <Blocks kids={n.kids} s={{ ...s, ...more }} p={p} />;
  const h = /^h([1-6])$/.exec(n.tag);
  if (h) return <Text size={s.size * [1.75, 1.4, 1.2, 1.05, 1, 0.95][h[1] - 1]} weight="semibold" lineHeight={1.25} mt={+h[1] < 4 ? 8 : 2}>{n.kids.map((k, i) => inline(k, s, i))}</Text>;
  switch (n.tag) {
    case "hr": return <Divider my={4} />;
    case "img": { const src = full(n.at.src || n.at["data-src"], s.base); return src ? <Image src={src} radius={8} fit="contain" h={Math.min(+n.at.height || 180, 260)} w={+n.at.width && +n.at.width < s.wide ? +n.at.width : undefined} /> : null; }
    case "ul": case "ol": {
      let at = +n.at.start || 1;
      return <Col gap={5}>{n.kids.filter((k) => k.tag === "li" && !hidden(k)).map((k, i) => (
        <Row key={i} gap={9}><Text size={s.size} color="dim" minW={n.tag === "ol" ? 20 : 8} align="right" tabular lineHeight={1.45}>{n.tag === "ol" ? `${at++}.` : "•"}</Text><Col flex={1} gap={5}><Blocks kids={k.kids} s={s} p={p} /></Col></Row>))}</Col>;
    }
    case "blockquote": return <Row gap={12}><Box w={3} radius={2} bg="accent/60" /><Col flex={1} gap={8}><Blocks kids={n.kids} s={s} p={{ ...p, color: "dim", italic: true }} /></Col></Row>;
    case "pre": return <Box p={12} radius={10} bg="text/7"><Text font="mono" size={s.size * 0.88} lineHeight={1.4}>{words(n).replace(/^\n|\s+$/g, "")}</Text></Box>;
    case "table": {
      const rows = [], look = (x) => x.kids?.forEach((k) => (k.tag === "tr" ? rows.push(k.kids.filter((c) => c.tag === "td" || c.tag === "th")) : k.tag !== "table" && look(k)));
      look(n);
      const cols = Math.max(0, ...rows.map((r) => r.length));
      if (cols < 2 || rows.some((r) => r.some((c) => find(c, "table") || find(c, "div")))) return <>{rows.flat().map((c, i) => <Blocks key={i} kids={c.kids} s={s} p={p} />)}</>;
      return <Col radius={10} border="line" clip>{rows.slice(0, 200).map((r, i) => <Row key={i} bg={i % 2 ? undefined : "text/5"} px={6}>{r.map((c, j) => <Col key={j} flex={1} px={6} py={7}><Blocks kids={c.kids} s={{ ...s, size: s.size * 0.94 }} p={{ ...p, ...LOOKS[c.tag] }} /></Col>)}</Row>)}</Col>;
    }
    case "button": case "input": case "form": case "nav": return n.tag === "form" ? inner() : null;
    case "figcaption": return <Text size={s.size * 0.88} color="dim">{n.kids.map((k, i) => inline(k, s, i))}</Text>;
    case "dt": return <Text size={s.size} weight="semibold">{n.kids.map((k, i) => inline(k, s, i))}</Text>;
    case "dd": return <Col pl={14} gap={6}>{inner()}</Col>;
    case "p": case "li": return inner();
  }
  return <Col gap={10}>{inner()}</Col>;
}

/* ---- the widget ---- */

const isPage = (t) => /<[a-z!][\s\S]*>/i.test(t);

export default function Page({ settings, width }) {
  const [page, setPage] = useStore("page", null); // { url } or { html }: everybody reads the same one
  const [past, setPast] = useStore("past", []);
  const [text, setText] = useState(""), [editing, setEditing] = useState(false), [said, setSaid] = useState("");
  const { data, error, loading } = useFetch(page?.url ?? null, { as: "text", every: 3600 });
  const html = page?.html ?? data, base = page?.url;
  const doc = useMemo(() => { if (!html) return null; const d = parse(html); return { ...d, body: find(d.root, "article") ?? find(d.root, "main") ?? find(d.root, "body") ?? d.root }; }, [html]);
  const go = (next) => { if (page) setPast([...past.slice(-20), page]); setPage(next); setEditing(false); setText(""); setSaid(""); };
  const enter = (t) => {
    t = t.trim();
    if (isPage(t)) return go({ html: t });
    if (/^[^\s/]+\.[^\s]+$/.test(t.replace(/^https?:\/\//, ""))) return go({ url: /^https?:/.test(t) ? t : "https://" + t });
    if (t) setSaid("That is no address, and there is no HTML in it");
  };
  const s = { base, size: settings.big ? 17 : 14.5, wide: width - 40, go: (url) => (url.startsWith("mailto:") ? open(url) : go({ url })) };
  if (!page || editing) return (
    <Col p={18} gap={12}>
      <Row gap={9} align="center"><Icon name="file-code" size={18} color="accent" /><Text weight="semibold" flex={1}>A page</Text>{page && <Button size="sm" kind="quiet" icon="x" onClick={() => setEditing(false)} />}</Row>
      <TextArea focus font="mono" size={13} value={text} onChange={(t) => (/^[^\s<]+\.[^\s<]+\n$/.test(t) ? enter(t) : setText(t))} onSubmit={enter} placeholder={"<h1>Paste HTML here</h1>\n\nor an address: example.com/news"} />
      <Row gap={8} align="center"><Text flex={1} size="sm" color={said ? "warn" : "faint"} lines={2}>{said || "Everybody here sees it"}</Text>
        <Button icon="panel-top" disabled={!text.trim()} tip="In a browser, with everything the page does" onClick={() => asPage(text)}>Real page</Button><Button kind="primary" disabled={!text.trim()} onClick={() => enter(text)}>Read</Button></Row>
    </Col>
  );
  return (
    <Col gap={0}>
      <Row pl={16} pr={10} h={44} gap={4} align="center" bg="text/5">
        {past.length > 0 && <Button size="sm" kind="quiet" icon="arrow-left" ml={-8} onClick={() => { setPage(past[past.length - 1]); setPast(past.slice(0, -1)); }} />}
        <Text flex={1} size="sm" weight="medium" color="dim" lines={1} tip={page.url}>{doc?.title || (page.url ?? "Pasted").replace(/^https?:\/\/(www\.)?/, "")}</Text>
        <Button size="sm" kind="quiet" icon="panel-top" tip="As the real page, in a browser" onClick={() => asPage(page.url ?? page.html)} />
        <Button size="sm" kind="quiet" icon="pencil" tip="Another one" onClick={() => { setText(page.url ?? page.html); setEditing(true); }} />
      </Row>
      <Scroll flex={1} gap={11} px={20} py={16}>
        {!doc && <Text color="dim">{loading ? "Fetching it…" : error ? `It does not come: ${error}` : ""}</Text>}
        {doc && <Blocks kids={doc.body.kids} s={s} />}
        {doc && !words(doc.body).trim() && <Text color="dim">There is nothing to read in it by itself: try it as the real page, with the button above.</Text>}
      </Scroll>
    </Col>
  );
}
