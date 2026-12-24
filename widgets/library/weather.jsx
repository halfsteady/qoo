export const widget = {
  name: "Weather",
  about: "The sky now, the hours to come and the week, for any place.",
  icon: "cloud-sun",
  kind: "Everyday",
  size: [340, 340],
  accent: "#ffc65c",
  settings: { units: { label: "Degrees", type: "choice", options: ["C", "F"], value: "C" } },
  sample: {
    store: { place: { name: "Lisbon", lat: 38.7, lon: -9.1 } },
    fetch: () => {
      const day = new Date(), at = (h) => new Date(day.getFullYear(), day.getMonth(), day.getDate(), day.getHours() + h).toISOString().slice(0, 16);
      const iso = (n) => format.date(new Date(+day + n * 864e5), "yyyy-MM-dd");
      return {
        current: { temperature_2m: 19.4, apparent_temperature: 18.6, weather_code: 2, is_day: 1, wind_speed_10m: 14 },
        hourly: { time: Array.from({ length: 48 }, (_, i) => at(i)), temperature_2m: Array.from({ length: 48 }, (_, i) => 17 + 4 * Math.sin(i / 4 + 0.6)), weather_code: Array.from({ length: 48 }, (_, i) => [2, 2, 1, 0, 0, 3, 61, 61][i % 8]), precipitation_probability: Array(48).fill(0), is_day: Array.from({ length: 48 }, (_, i) => +(i < 9)) },
        daily: { time: [0, 1, 2, 3, 4, 5].map(iso), weather_code: [2, 61, 3, 0, 1, 80], temperature_2m_max: [21, 18, 17, 20, 22, 19], temperature_2m_min: [13, 12, 11, 12, 14, 13] },
      };
    },
  },
};

const sky = (code, day = 1) =>
  code === 0 ? ["Clear", day ? "sun" : "moon"] : code === 1 ? ["Mostly clear", day ? "sun" : "moon"] : code === 2 ? ["Some clouds", day ? "cloud-sun" : "cloud-moon"] : code === 3 ? ["Cloudy", "cloud"]
  : code <= 48 ? ["Fog", "cloud-fog"] : code <= 57 ? ["Drizzle", "cloud-drizzle"] : code <= 67 ? ["Rain", "cloud-rain"] : code <= 77 ? ["Snow", "cloud-snow"]
  : code <= 82 ? ["Showers", "cloud-rain-wind"] : code <= 86 ? ["Snow showers", "cloud-snow"] : ["Thunder", "cloud-lightning"];
const tint = (icon) => (icon === "sun" || icon === "cloud-sun" ? "#ffc65c" : /rain|drizzle|snow/.test(icon) ? "#7cc4ff" : icon === "cloud-lightning" ? "#ffd75e" : "text/75");

function Where({ choose, cancel }) {
  const [text, setText] = useState(""), [look, setLook] = useState("");
  const { data, error, loading } = useFetch(look && `https://geocoding-api.open-meteo.com/v1/search?count=4&name=${encodeURIComponent(look)}`);
  return (
    <Col p={18} gap={10}>
      <Row gap={9} align="center"><Icon name="map-pin" color="accent" size={18} /><Text weight="semibold" flex={1}>Weather for where?</Text>{cancel && <Button size="sm" kind="quiet" icon="x" onClick={cancel} />}</Row>
      <Input focus icon="search" value={text} onChange={setText} onSubmit={(t) => setLook(t.trim())} placeholder="A town, then Enter" />
      <Scroll flex={1} gap={2}>
        {error && <Text color="dim">That could not be looked up just now.</Text>}
        {data && !data.results && <Text color="dim">There is no such place in the list.</Text>}
        {(data?.results ?? []).map((r) => (
          <Row key={r.id} px={10} py={8} radius={9} gap={8} align="center" onClick={() => choose({ name: r.name, lat: r.latitude, lon: r.longitude })}>
            <Text weight="medium" lines={1}>{r.name}</Text><Text size="sm" color="dim" lines={1} flex={1}>{[r.admin1, r.country].filter(Boolean).join(", ")}</Text>
          </Row>
        ))}
        {look && loading && <Text color="dim">Looking…</Text>}
      </Scroll>
    </Col>
  );
}

export default function Weather({ settings, width, height }) {
  const [place, setPlace] = useStore("place", null);
  const [moving, setMoving] = useState(false);
  const { data, error } = useFetch(place && `https://api.open-meteo.com/v1/forecast?latitude=${place.lat}&longitude=${place.lon}&current=temperature_2m,apparent_temperature,weather_code,is_day,wind_speed_10m&hourly=temperature_2m,weather_code,precipitation_probability,is_day&daily=weather_code,temperature_2m_max,temperature_2m_min&forecast_days=7&timezone=auto&temperature_unit=${settings.units === "F" ? "fahrenheit" : "celsius"}`, { every: 900 });
  const now = useNow("hour");
  if (!place || moving) return <Where choose={(p) => { setPlace(p); setMoving(false); }} cancel={place && (() => setMoving(false))} />;
  const deg = (v) => (v === undefined || v === null ? "–" : Math.round(v) + "°");
  if (!data) return <Col p={18} gap={6}><Text weight="semibold">{place.name}</Text><Text size="5xl" weight="light" color="faint">–°</Text><Text color="dim">{error ? "No forecast just now" : "Looking at the sky…"}</Text></Col>;
  const c = data.current, [words, icon] = sky(c.weather_code, c.is_day), d = data.daily;
  const from = Math.max(0, data.hourly.time.findIndex((t) => t >= (c.time ?? data.hourly.time[0]).slice(0, 13)));
  const hours = Array.from({ length: Math.max(4, Math.min(8, Math.floor((width - 24) / 46))) }, (_, i) => from + i);
  const low = Math.min(...d.temperature_2m_min.slice(0, 5)), high = Math.max(...d.temperature_2m_max.slice(0, 5));
  const wet = hours.some((i) => data.hourly.precipitation_probability[i] >= 25);
  const days = Math.max(0, Math.min(6, Math.floor((height - (wet ? 224 : 206)) / 26)));
  return (
    <Col p={18} gap={12} bg={c.is_day ? ["#2c4a7a/70", "#1a2233/10"] : ["#1b2140/80", "#12141d/10"]} angle={180}>
      <Row align="start">
        <Col flex={1} gap={0}>
          <Row gap={6} align="center" radius={7} onClick={() => setMoving(true)} tip="Another place"><Text weight="semibold" lines={1}>{place.name}</Text></Row>
          <Text size={52} weight="light" tabular lineHeight={1.1}>{deg(c.temperature_2m)}</Text>
        </Col>
        <Col align="end" gap={3}>
          <Icon name={icon} size={40} color={tint(icon)} stroke={1.7} />
          <Text weight="medium">{words}</Text>
          <Text size="sm" color="text/70">{deg(d.temperature_2m_max[0])} / {deg(d.temperature_2m_min[0])}, feels {deg(c.apparent_temperature)}</Text>
        </Col>
      </Row>
      <Row justify="between">
        {hours.map((i, k) => {
          const [, icon] = sky(data.hourly.weather_code[i], data.hourly.is_day[i]), wet = data.hourly.precipitation_probability[i];
          return (
            <Col key={i} align="center" gap={5} w={42}>
              <Text size="xs" color="text/65" tabular>{k ? data.hourly.time[i]?.slice(11, 13) : "Now"}</Text>
              <Icon name={icon} size={18} color={tint(icon)} />
              <Text size="sm" weight="medium" tabular>{deg(data.hourly.temperature_2m[i])}</Text>
              {wet >= 25 && <Text size={10} color="#7cc4ff" tabular>{wet}%</Text>}
            </Col>
          );
        })}
      </Row>
      {days > 0 && <Divider color="text/10" />}
      {days > 0 && (
        <Col gap={0} flex={1} justify="between">
          {d.time.slice(1, days + 1).map((t, k) => {
            const i = k + 1, [, icon] = sky(d.weather_code[i]), a = (d.temperature_2m_min[i] - low) / (high - low || 1), b = (d.temperature_2m_max[i] - low) / (high - low || 1);
            return (
              <Row key={t} h={25} align="center" gap={10}>
                <Text size="sm" w={36} weight="medium">{format.date(t + "T12:00", "EEE")}</Text>
                <Icon name={icon} size={17} color={tint(icon)} />
                <Text size="sm" w={28} align="right" color="text/60" tabular>{deg(d.temperature_2m_min[i])}</Text>
                <Box flex={1} h={4} radius={2} bg="text/12"><Box h={4} radius={2} left={Math.max(0, Math.min(94, a * 100)) + "%"} w={Math.max(6, (Math.min(b, 1) - Math.max(a, 0)) * 100) + "%"} bg={["#7cc4ff", "#ffc65c"]} angle={90} /></Box>
                <Text size="sm" w={28} align="right" tabular>{deg(d.temperature_2m_max[i])}</Text>
              </Row>
            );
          })}
        </Col>
      )}
    </Col>
  );
}
