export const widget = {
  name: "Moon",
  about: "The moon tonight, and when it is full again.",
  icon: "moon-star",
  kind: "Everyday",
  size: [220, 250],
  accent: "#e8e2cf",
  look: "clear",
  settings: { south: { label: "Seen from the southern half", value: false } },
  sample: {},
};

const MONTH = 29.530588853, NEW = Date.UTC(2000, 0, 6, 18, 14);
const SEAS = [[-0.3, -0.42, 0.27], [0.12, -0.38, 0.19], [0.34, -0.12, 0.2], [0.5, 0.12, 0.14], [-0.48, -0.02, 0.24], [-0.2, 0.3, 0.17], [0.62, -0.34, 0.09], [-0.52, 0.34, 0.1]];
const PITS = [[-0.12, 0.72, 0.07], [0.3, 0.52, 0.05], [0.1, 0.12, 0.035], [-0.72, 0.08, 0.04], [0.42, 0.72, 0.04], [-0.38, 0.6, 0.045]];

function draw(c, w, h, age, south) {
  const r = Math.min(w, h) / 2 - 10, t = age / MONTH, k = Math.cos(t * Math.PI * 2);
  c.translate(w / 2, h / 2);
  if (south) c.rotate(Math.PI);
  const glow = c.createRadialGradient(0, 0, r * 0.9, 0, 0, r + 10);
  glow.addColorStop(0, "#fff6da/" + Math.round(24 * (1 - k)));
  glow.addColorStop(1, "#fff6da/0");
  c.fillStyle = glow;
  c.beginPath(); c.arc(0, 0, r + 10, 0, 7); c.fill();
  const disc = (light) => {
    const g = c.createRadialGradient(-r * 0.2, -r * 0.2, 0, 0, 0, r * 1.05);
    g.addColorStop(0, light ? "#fbf6e6" : "#2c3040");
    g.addColorStop(1, light ? "#cfc7b0" : "#1a1d28");
    c.fillStyle = g;
    c.fill();
  };
  c.beginPath(); c.arc(0, 0, r, 0, 7); disc(false);
  /* The lit part: half a circle on the side of the sun, and the edge of the shadow. */
  c.save();
  c.beginPath();
  const side = t < 0.5 ? 1 : -1, n = 48;
  for (let i = 0; i <= n; i++) { const a = -Math.PI / 2 + (Math.PI * i) / n; c[i ? "lineTo" : "moveTo"](side * Math.cos(a) * r, Math.sin(a) * r); }
  for (let i = n; i >= 0; i--) { const a = -Math.PI / 2 + (Math.PI * i) / n; c.lineTo(side * k * Math.cos(a) * r, Math.sin(a) * r); }
  c.closePath();
  c.clip();
  c.beginPath(); c.arc(0, 0, r, 0, 7); disc(true);
  c.fillStyle = "#8f8a7e/34";
  for (const [x, y, s] of SEAS) { c.beginPath(); c.ellipse(x * r, y * r, s * r, s * r * 0.86, x, 0, Math.PI * 2); c.fill(); }
  c.fillStyle = "#fffdf4/70";
  for (const [x, y, s] of PITS) { c.beginPath(); c.arc(x * r, y * r, s * r, 0, 7); c.fill(); }
  c.restore();
}

export default function Moon({ settings, width, height }) {
  const now = useNow("hour"), days = (now - NEW) / 864e5, age = ((days % MONTH) + MONTH) % MONTH, t = age / MONTH;
  const name = t < 0.03 || t > 0.97 ? "New moon" : t < 0.22 ? "Waxing crescent" : t < 0.28 ? "First quarter" : t < 0.47 ? "Waxing gibbous" : t < 0.53 ? "Full moon" : t < 0.72 ? "Waning gibbous" : t < 0.78 ? "Last quarter" : "Waning crescent";
  const full = Math.round(((MONTH * 1.5 - age) % MONTH) + 0), d = Math.max(60, Math.min(width, height - 50));
  return (
    <Col align="center" justify="center" gap={6}>
      <Canvas w={d} h={d} draw={(c, { w, h }) => draw(c, w, h, age, settings.south)} />
      <Text weight="semibold" color="white" lines={1}>{name}</Text>
      <Text size="sm" color="white/65" lines={1}>{t >= 0.47 && t < 0.53 ? "Tonight" : full <= 1 ? "Full tomorrow" : `Full in ${full} days`}</Text>
    </Col>
  );
}
