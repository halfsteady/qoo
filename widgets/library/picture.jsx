export const widget = {
  name: "Picture",
  about: "A picture on the desktop, or several, one after the other.",
  icon: "image",
  kind: "Everyday",
  size: [340, 240],
  accent: "#ffb38a",
  settings: { every: { label: "The next one after (minutes)", type: "number", value: 10, min: 1, max: 1440 }, fit: { label: "Fill all of it", value: true } },
  sample: {},
};

function dusk(c, { w, h }) { // while there is none
  const g = c.createLinearGradient(0, 0, 0, h);
  for (const [at, color] of [[0, "#27305c"], [0.45, "#8b5f8f"], [0.72, "#f09a78"], [1, "#ffd9a0"]]) g.addColorStop(at, color);
  c.fillStyle = g;
  c.fillRect(0, 0, w, h);
  c.fillStyle = "#fff3d6";
  c.beginPath(); c.arc(w * 0.68, h * 0.56, h * 0.09, 0, 7); c.fill();
  for (const [base, tall, color, k] of [[0.7, 0.2, "#6c4d7c", 1.3], [0.8, 0.16, "#463a66", 2.1], [0.92, 0.12, "#262747", 3.2]]) {
    c.fillStyle = color;
    c.beginPath();
    c.moveTo(0, h);
    for (let x = 0; x <= w + 8; x += 8) c.lineTo(x, h * (base - tall * (0.5 + 0.5 * Math.sin((x / w) * 5 * k + k * 4)) * (0.65 + 0.35 * Math.sin((x / w) * 13 + k))));
    c.lineTo(w, h);
    c.fill();
  }
}

export default function Picture({ settings, width, height }) {
  const [urls, setUrls] = useStore("urls", []);
  const [at, setAt] = useStore("at", 0);
  const [text, setText] = useState(""), [over, setOver] = useState(false), [adding, setAdding] = useState(false);
  useInterval(() => setAt((n) => (n + 1) % urls.length), urls.length > 1 ? Math.max(1, settings.every) * 60000 : null);
  const url = urls[at % (urls.length || 1)];
  const add = (t) => { const all = t.split(/\s+/).filter((u) => /^(https?:\/\/|data:image\/)/.test(u)); if (all.length) { setUrls([...urls, ...all]); setAt(urls.length); setText(""); setAdding(false); } };
  const asks = adding || (!urls.length && over);
  return (
    <Box onHover={setOver}>
      {url ? <Image src={url} w={width} h={height} fit={settings.fit ? "cover" : "contain"} /> : <Canvas draw={dusk} />}
      {(over || adding) && (
        <Col justify="end" p={10} gap={8}>
          {asks && <Input focus icon="link" bg="#1b1e27" border="white/14" value={text} onChange={setText} onSubmit={add} placeholder="The address of a picture" />}
          {urls.length > 0 && (
            <Row justify="center"><Row bg="#1b1e27" border="white/14" radius={12} p={4} gap={2} shadow>
              {urls.length > 1 && <Button size="sm" kind="quiet" icon="chevron-left" onClick={() => setAt((at + urls.length - 1) % urls.length)} />}
              {urls.length > 1 && <Button size="sm" kind="quiet" icon="chevron-right" onClick={() => setAt((at + 1) % urls.length)} />}
              <Button size="sm" kind="quiet" icon="plus" tip="Another one" onClick={() => setAdding(!adding)} />
              <Button size="sm" kind="quiet" icon="trash-2" tip="Take this one away" onClick={() => { setUrls(urls.filter((u) => u !== url)); setAt(0); }} />
            </Row></Row>
          )}
        </Col>
      )}
    </Box>
  );
}
