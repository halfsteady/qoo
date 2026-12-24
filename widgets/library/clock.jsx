export const widget = {
  name: "Clock",
  about: "The time, on a face you choose.",
  icon: "clock",
  kind: "Everyday",
  size: [240, 270],
  accent: "#ff9f5a",
  look: "clear",
  settings: {
    face: { label: "Face", type: "choice", options: ["Modern", "Roman", "Digits"], value: "Modern" },
    seconds: { label: "Second hand", value: true },
    zone: { label: "Time zone, if another (Europe/Paris)", value: "" },
  },
  sample: {},
};

function hand(c, turn, from, to, wide, color) {
  const a = turn * Math.PI * 2, s = Math.sin(a), k = -Math.cos(a);
  c.lineCap = "round";
  c.lineWidth = wide;
  c.strokeStyle = color;
  c.beginPath();
  c.moveTo(s * from, k * from);
  c.lineTo(s * to, k * to);
  c.stroke();
}

function plate(c, r, inner, outer) {
  const g = c.createRadialGradient(0, -r * 0.5, 0, 0, 0, r * 1.05);
  g.addColorStop(0, inner);
  g.addColorStop(1, outer);
  c.fillStyle = g;
  c.beginPath();
  c.arc(0, 0, r - 1, 0, 7);
  c.fill();
  c.strokeStyle = "white/16";
  c.lineWidth = 1.2;
  c.beginPath();
  c.arc(0, 0, r - 1, 0, 7);
  c.stroke();
}

const HOURS = { Modern: ["12", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11"], Roman: ["XII", "I", "II", "III", "IIII", "V", "VI", "VII", "VIII", "IX", "X", "XI"] };

function draw(c, w, h, t, face, seconds) {
  const r = Math.min(w, h) / 2, roman = face === "Roman", ink = roman ? "#f3ead8" : "#f4f6fb";
  c.translate(w / 2, h / 2);
  plate(c, r, roman ? "#2f2a26" : "#2a3040", roman ? "#15120f" : "#11141c");
  for (let i = 0; i < 60; i++) {
    const big = i % 5 === 0;
    hand(c, i / 60, r * (big ? 0.88 : 0.905), r * 0.93, big ? r * 0.018 : r * 0.008, big ? ink + "/80" : "white/28");
  }
  c.textAlign = "center";
  c.textBaseline = "middle";
  c.fillStyle = ink;
  c.font = `${roman ? 500 : 600} ${r * (roman ? 0.14 : 0.165)}px ${roman ? "serif" : "sans"}`;
  HOURS[face].forEach((n, i) => {
    const a = (i / 12) * Math.PI * 2;
    if (roman) { // (they stand on the rim, as on an old one)
      c.save();
      c.rotate(a);
      c.fillText(n, 0, -r * 0.755);
      c.restore();
    } else {
      c.fillText(n, Math.sin(a) * r * 0.735, -Math.cos(a) * r * 0.735);
    }
  });
  const s = t.getSeconds(), m = t.getMinutes() + (seconds ? s / 60 : 0), H = (t.getHours() % 12) + m / 60;
  hand(c, H / 12, 0, r * 0.18, r * 0.03, ink);
  hand(c, H / 12, r * 0.18, r * 0.47, r * 0.068, ink);
  hand(c, m / 60, 0, r * 0.18, r * 0.03, ink);
  hand(c, m / 60, r * 0.18, r * 0.76, r * 0.055, ink);
  if (seconds) hand(c, s / 60, -r * 0.16, r * 0.84, r * 0.016, "accent");
  c.fillStyle = "accent";
  c.beginPath();
  c.arc(0, 0, r * 0.045, 0, 7);
  c.fill();
  c.fillStyle = "#11141c";
  c.beginPath();
  c.arc(0, 0, r * 0.016, 0, 7);
  c.fill();
}

export default function Clock({ settings, width, height }) {
  const now = useNow(settings.seconds ? "second" : "minute");
  const t = inZone(now, settings.zone);
  const place = settings.zone ? settings.zone.split("/").pop().replaceAll("_", " ") + ", " : "";
  if (settings.face === "Digits") {
    const size = Math.min(width / (settings.seconds ? 4.7 : 3), height * 0.62);
    return (
      <Col p={12} align="center" justify="center" gap={2}>
        <Text size={size} weight="bold" tabular lines={1} shadow>{format.date(t, "HH:mm")}{settings.seconds && <Text weight="light" color="white/60">{format.date(t, ":ss")}</Text>}</Text>
        <Text size={Math.max(12, size * 0.21)} weight="medium" color="white/75" lines={1}>{place + format.date(t, "EEEE d MMMM")}</Text>
      </Col>
    );
  }
  const d = Math.max(60, Math.min(width, height - 30));
  return (
    <Col align="center" justify="center" gap={8}>
      <Canvas w={d} h={d} draw={(c, { w, h }) => draw(c, w, h, t, HOURS[settings.face] ? settings.face : "Modern", settings.seconds)} />
      <Text size={Math.max(12, d * 0.057)} weight="medium" color="white/78" lines={1}>{place + format.date(t, "EEEE d MMMM")}</Text>
    </Col>
  );
}
