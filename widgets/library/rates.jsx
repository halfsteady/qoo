export const widget = {
  name: "Exchange rates",
  about: "What one currency is worth in others, and how that went this month.",
  icon: "arrow-left-right",
  kind: "Numbers",
  size: [320, 270],
  accent: "#6fd8a8",
  settings: { base: { label: "From", value: "EUR" }, to: { label: "To", value: "USD, GBP, CAD, JPY" }, amount: { label: "How much", type: "number", value: 1 } },
  sample: {
    fetch: () => ({ base: "EUR", rates: Object.fromEntries(Array.from({ length: 24 }, (_, i) => ["d" + String(i).padStart(2, "0"), { USD: 1.16 + 0.02 * Math.sin(i / 4), GBP: 0.86 - 0.006 * Math.sin(i / 3), CAD: 1.61 + i * 0.0012, JPY: 171 + 3 * Math.sin(i / 5 + 2) }])) }),
  },
};

export default function Rates({ settings }) {
  const day = useNow("day"), from = format.date(new Date(+day - 32 * 864e5), "yyyy-MM-dd");
  const base = settings.base.trim().toUpperCase(), to = settings.to.toUpperCase().split(/[\s,]+/).filter((c) => /^[A-Z]{3}$/.test(c) && c !== base);
  const { data, error, loading } = useFetch(/^[A-Z]{3}$/.test(base) && to.length ? `https://api.frankfurter.dev/v1/${from}..?base=${base}&symbols=${to.join(",")}` : null, { every: 3600 });
  const days = data?.rates ? Object.keys(data.rates).sort() : [];
  return (
    <Col p={18} gap={8}>
      <Row gap={9} align="center"><Icon name="arrow-left-right" size={18} color="accent" /><Text weight="semibold" flex={1}>{format.number(settings.amount, settings.amount % 1 ? 2 : 0)} {base}</Text><Text size="xs" color="faint">A month</Text></Row>
      {!days.length && <Text color="dim">{loading ? "Looking it up…" : error ? "No rates just now" : "Set the currencies in the settings"}</Text>}
      <Scroll flex={1} gap={0}>
        {days.length > 0 && to.map((c) => {
          const past = days.map((d) => data.rates[d][c]).filter(Number.isFinite), now = past[past.length - 1], change = now / past[0] - 1;
          if (!past.length) return <Text key={c} size="sm" color="faint">{c} is not known</Text>;
          const up = change >= 0, v = now * settings.amount;
          return (
            <Row key={c} h={48} align="center" gap={12}>
              <Col w={52} gap={1}><Text weight="semibold">{c}</Text><Text size="xs" tabular color={Math.abs(change) < 0.0005 ? "faint" : up ? "good" : "bad"}>{up ? "+" : "−"}{format.number(Math.abs(change) * 100, 1)}%</Text></Col>
              <Sparkline flex={1} h={28} data={past} color={up ? "good" : "bad"} />
              <Text size={18} weight="medium" tabular>{format.number(v, v >= 100 ? 2 : v >= 10 ? 3 : 4)}</Text>
            </Row>
          );
        })}
      </Scroll>
    </Col>
  );
}
