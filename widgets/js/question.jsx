// Whether a widget may have something: a window of its own, and not a part of that widget, so
// that nothing it does can answer it. `now` comes from the hub, which knows how high this is.
export const widget = { name: "A question", size: [360, 124] };

const cut = (host) => (host.length > 38 ? "…" + host.slice(-37) : host); // (the end of it says whose it is)

function says({ what, places, home, knows, address }) {
  if (what === "qoo") return ["know what is open here", "The names of the windows on this desktop, and who is here." + (places.length ? " It could tell that to these." : ""), "app-window"];
  if (what === "page") return [address ? "open a real page" : "show a page", "In a browser." + (address ? "" : places.length ? " It can reach these and nothing else." : " It reads nothing from the network."), "panel-top"];
  return ["reach", (home.length ? "It is in your own network." : "It is out on the internet.") + (knows ? " It knows what is open here, and could tell that." : ""), home.length ? "house" : "globe"];
}

export default function Question({ settings }) {
  const now = settings.now, [read, setRead] = useState(null), [again, setAgain] = useState(0), id = now && JSON.stringify(now);
  // A yes counts once this has been there for a moment, and nobody was just pressing away in it:
  // it can have come up under the pointer of somebody who was busy with something else.
  useEffect(() => {
    setRead(null);
    const t = setTimeout(() => setRead(id), 900);
    return () => clearTimeout(t);
  }, [id, again]);
  if (!now) return null;
  const { places, home } = now, [wants, more, icon] = says(now), few = places.length > 4 ? places.slice(0, 3) : places, ready = read === id;
  const answer = (yes) => (yes && !ready ? setAgain((n) => n + 1) : hub({ op: "answer", name: now.name, yes }));
  return (
    <Col flex={1} px={14} py={12} gap={8} bg="#14161c" border="warn/45" radius={18}>
      <Row gap={10} align="start" flex={1}>
        <Icon name={icon} size={18} color="warn" mt={1} />
        <Col flex={1} gap={3}>
          <Text weight="semibold" lines={2}>“{now.widget}” wants to {wants}</Text>
          {few.map((p) => <Row key={p} h={16} gap={6} align="center" tip={p}><Text font="mono" size={12} lines={1}>{cut(p)}</Text>{now.what === "page" && home.includes(p) && <Icon name="house" size={12} color="warn" />}</Row>)}
          {places.length > 4 && <Text size="sm" color="dim" h={16} lines={1} tip={places.slice(3).join(", ")}>and {places.length - 3} more</Text>}
          <Text size="sm" color="dim" lines={2}>{more + (now.what === "page" && home.length ? (places.length === 1 ? " It is in your own network." : " The house: in your own network.") : "")}</Text>
        </Col>
      </Row>
      <Row gap={8} align="center">
        {now.agent ? (
          <Row flex={1} gap={6} align="center" tip={"Made by agent " + now.agent}>
            <Icon name="bot" size={16} color="warn" />
            <Text size="sm" lines={1} flex={1}>Made by agent {now.agent}</Text>
          </Row>
        ) : <Spacer />}
        <Button size="sm" kind="quiet" onClick={() => answer(false)}>No</Button>
        <Button size="sm" kind={ready ? "primary" : "plain"} color={ready ? undefined : "dim"} opacity={ready ? 1 : 0.55} onClick={() => answer(true)}>Allow</Button>
      </Row>
    </Col>
  );
}
