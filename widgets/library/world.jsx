export const widget = {
  name: "World clocks",
  about: "What time it is for the people you work with, and whether they are up.",
  icon: "globe",
  kind: "Everyday",
  size: [320, 260],
  accent: "#7fd1ff",
  settings: { twelve: { label: "12-hour clock", value: false } },
  keeps: {
    places: { example: [["Lisbon", "Europe/Lisbon"], ["Kyoto", "Asia/Tokyo"]], about: "Each clock pairs a place name with its IANA time zone." },
  },
  sample: { store: { places: [["Lisbon", "Europe/Lisbon"], ["Toronto", "America/Toronto"], ["Tokyo", "Asia/Tokyo"], ["Nairobi", "Africa/Nairobi"]] } },
};

const ZONES = `Amsterdam Athens Barcelona=Madrid Belgrade Berlin Brussels Bucharest Budapest Copenhagen Dublin Edinburgh=London Geneva=Zurich Hamburg=Berlin Helsinki Istanbul Kyiv=Kiev Lisbon London Madrid Milan=Rome Moscow Munich=Berlin Oslo Paris Porto=Lisbon Prague Rome Rotterdam=Amsterdam Sofia Stockholm Vienna Warsaw Zurich;
Atlanta=New_York Austin=Chicago Bogota Boston=New_York Buenos_Aires=Argentina/Buenos_Aires Calgary=Edmonton Chicago Dallas=Chicago Denver Halifax Havana Houston=Chicago Lima Los_Angeles Mexico_City Miami=New_York Montreal=Toronto New_York Ottawa=Toronto Philadelphia=New_York Phoenix Portland=Los_Angeles Rio=Sao_Paulo San_Diego=Los_Angeles San_Francisco=Los_Angeles Santiago Sao_Paulo Seattle=Los_Angeles St_Johns Toronto Vancouver Washington=New_York Winnipeg;
Abu_Dhabi=Dubai Bangalore=Kolkata Bangkok Beijing=Shanghai Beirut Colombo Delhi=Kolkata Dhaka Dubai Hanoi=Ho_Chi_Minh Ho_Chi_Minh Hong_Kong Jakarta Jerusalem Karachi Kathmandu Kolkata Kuala_Lumpur Kyoto=Tokyo Manila Mumbai=Kolkata Osaka=Tokyo Riyadh Seoul Shanghai Singapore Taipei Tehran Tel_Aviv=Jerusalem Tokyo;
Accra Addis_Ababa Algiers Cairo Cape_Town=Johannesburg Casablanca Dakar=Abidjan Johannesburg Lagos Nairobi Tunis;
Adelaide Brisbane Canberra=Sydney Darwin Hobart Melbourne Perth Sydney;
Auckland Fiji Honolulu Wellington=Auckland`.split(";").flatMap((all, i) => all.trim().split(/\s+/).map((c) => { const [name, zone = name] = c.split("="); return [name.replaceAll("_", " "), ["Europe", "America", "Asia", "Africa", "Australia", "Pacific"][i] + "/" + zone]; }));

export default function World({ settings, height }) {
  const now = useNow("minute");
  const [saved, setPlaces] = useStore("places", [["London", "Europe/London"], ["New York", "America/New_York"], ["Tokyo", "Asia/Tokyo"]]);
  const places = (Array.isArray(saved) ? saved : []).filter((p) => Array.isArray(p) && typeof p[1] === "string" && p[1])
    .map(([name, zone]) => [String(name ?? "") || zone, zone]);
  const [adding, setAdding] = useState(false), [text, setText] = useState("");
  const found = text.trim() ? ZONES.filter(([n]) => n.toLowerCase().startsWith(text.trim().toLowerCase())).slice(0, 5) : [];
  const add = (p) => { if (p) setPlaces([...places.filter((x) => x[0] !== p[0]), p]); setText(""); setAdding(false); };
  const own = -now.getTimezoneOffset();
  const rows = places.map(([name, zone]) => {
    const t = inZone(now, zone), ahead = Math.round((t - now) / 60000), h = t.getHours();
    const day = t.toDateString() === now.toDateString() ? "Today" : t > now ? "Tomorrow" : "Yesterday";
    return { name, t, h, words: `${day}, ${ahead ? `${ahead > 0 ? "+" : "−"}${format.number(Math.abs(ahead) / 60, ahead % 60 ? 1 : 0)} h` : "as here"}`, icon: h >= 22 || h < 7 ? "moon" : h < 9 || h >= 18 ? "sunset" : "sun" };
  });
  return (
    <Col p={18} pb={10} gap={8}>
      <Row gap={9} align="center">
        <Icon name="globe" size={18} color="accent" />
        <Text weight="semibold" flex={1}>World clocks</Text>
        <Button size="sm" kind="quiet" icon={adding ? "x" : "plus"} tip={adding ? "" : "Another place"} onClick={() => { setAdding(!adding); setText(""); }} />
      </Row>
      {adding && <Input focus icon="search" value={text} placeholder="A city" onChange={setText} onSubmit={() => add(found[0])} />}
      {adding ? (
        <Scroll flex={1} gap={1}>
          {found.map((p) => <Row key={p[0]} px={10} py={7} radius={9} onClick={() => add(p)}><Text flex={1}>{p[0]}</Text><Text color="dim" tabular>{format.date(now, "HH:mm", p[1])}</Text></Row>)}
          {text.trim() && !found.length && <Text color="dim" px={10}>That one is not in the list. A larger city near it?</Text>}
        </Scroll>
      ) : (
        <Scroll flex={1} gap={0}>
          {rows.map((r, i) => <Place key={r.name} r={r} twelve={settings.twelve} remove={() => setPlaces(places.filter((_, k) => k !== i))} />)}
        </Scroll>
      )}
    </Col>
  );
}

function Place({ r, twelve, remove }) {
  const [over, setOver] = useState(false), night = r.icon === "moon";
  return (
    <Row h={48} px={8} mx={-8} radius={10} align="center" gap={12} onHover={setOver}>
      <Box w={30} h={30} radius={15} bg={night ? "#6b7bd6/22" : "#ffc65c/20"} align="center" justify="center"><Icon name={r.icon} size={16} color={night ? "#a3b0ff" : "#ffc65c"} /></Box>
      <Col flex={1} gap={1}><Text weight="medium" lines={1}>{r.name}</Text><Text size="xs" color="dim">{r.words}</Text></Col>
      {over && <Button size="sm" kind="quiet" icon="x" onClick={remove} />}
      <Text size={24} weight="medium" tabular color={night ? "dim" : "text"}>{format.date(r.t, twelve ? "h:mm" : "HH:mm")}{twelve && <Text size="xs" color="dim"> {format.date(r.t, "a")}</Text>}</Text>
    </Row>
  );
}
