export const widget = {
  name: "Coins",
  about: "Prices of cryptocurrencies, with the last seven days.",
  icon: "bitcoin",
  kind: "Numbers",
  size: [320, 260],
  accent: "#ffb547",
  settings: { ids: { label: "Which (as CoinGecko calls them)", value: "bitcoin, ethereum, solana" }, money: { label: "In", value: "usd" } },
  sample: {
    fetch: () => [["bitcoin", "Bitcoin", 104230, 1.8, "btc"], ["ethereum", "Ethereum", 3912.4, -0.9, "eth"], ["solana", "Solana", 214.77, 4.2, "sol"]].map(([id, name, current_price, change, symbol], k) => ({ id, name, symbol, current_price, price_change_percentage_24h: change, sparkline_in_7d: { price: Array.from({ length: 60 }, (_, i) => current_price * (1 + (change / 100) * (i / 60) + 0.02 * Math.sin(i / 5 + k * 2) + 0.01 * Math.sin(i / 2 + k))) } })),
  },
};

const SIGNS = { usd: "$", eur: "€", gbp: "£", jpy: "¥", cad: "$", aud: "$" };

export default function Coins({ settings }) {
  const ids = settings.ids.toLowerCase().split(/[\s,]+/).filter(Boolean).join(","), money = settings.money.trim().toLowerCase();
  const { data, error, loading } = useFetch(ids && `https://api.coingecko.com/api/v3/coins/markets?vs_currency=${encodeURIComponent(money)}&ids=${encodeURIComponent(ids)}&sparkline=true`, { every: 180 });
  const all = Array.isArray(data) ? data : [];
  return (
    <Col p={18} gap={6}>
      <Row gap={9} align="center"><Icon name="bitcoin" size={18} color="accent" /><Text weight="semibold" flex={1}>Coins</Text><Text size="xs" color="faint">7 days</Text></Row>
      {!all.length && <Text color="dim">{loading ? "Looking them up…" : error ? "No prices just now" : "None of those are known"}</Text>}
      <Scroll flex={1} gap={0}>
        {all.map((c) => {
          const up = (c.price_change_percentage_24h ?? 0) >= 0, week = c.sparkline_in_7d?.price ?? [];
          return (
            <Row key={c.id} h={56} align="center" gap={12} px={8} mx={-8} radius={10} onClick={() => open(`https://www.coingecko.com/en/coins/${c.id}`)}>
              <Col w={84} gap={1}><Text weight="semibold" lines={1}>{c.name}</Text><Text size="xs" color="dim" upper>{c.symbol}</Text></Col>
              <Sparkline flex={1} h={32} data={week.filter((_, i) => i % 3 === 0)} color={up ? "good" : "bad"} />
              <Col align="end" gap={1}><Text weight="medium" tabular>{SIGNS[money] ?? ""}{format.number(c.current_price, c.current_price >= 1000 ? 0 : 2)}</Text>
                <Text size="xs" tabular color={up ? "good" : "bad"}>{up ? "+" : "−"}{format.number(Math.abs(c.price_change_percentage_24h ?? 0), 1)}%</Text></Col>
            </Row>
          );
        })}
      </Scroll>
    </Col>
  );
}
