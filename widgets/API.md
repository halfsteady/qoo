# Writing a qoo widget

A widget is one JSX file. It lives on a desktop, is seen by everybody who may see that
desktop, and is drawn by qoo's own small engine: this is not a browser. There is no DOM, no
HTML, no CSS, no `className`, no `import`, no npm. Everything below is already in scope.

```jsx
export const widget = {
  name: "Water",                 // short, 1 to 3 words
  about: "Glasses of water today, with a goal.",
  icon: "droplet",               // a Lucide icon name
  size: [260, 180],              // width, height it opens with, in points
  accent: "#4cc2ff",             // the one colour that is its own
  settings: { goal: { label: "Glasses a day", type: "number", value: 8 } }, // type: text number boolean choice color
};

export default function Water({ settings, width, height }) {
  const [log, setLog] = useStore("log", {});       // saved; everybody sees the same
  const day = useNow("day").toDateString();        // draws again when the day changes
  const n = log[day] ?? 0;
  const add = (by) => setLog({ ...log, [day]: Math.max(0, n + by) });
  return (
    <Col p={16} gap={12}>
      <Row gap={8} align="center">
        <Icon name="droplet" color="accent" />
        <Text weight="semibold">Water</Text>
        <Spacer />
        <Text color="dim">{n} of {settings.goal}</Text>
      </Row>
      <Progress value={n / settings.goal} />
      <Spacer />
      <Row gap={8}>
        <Button icon="minus" onClick={() => add(-1)} />
        <Button flex={1} kind="primary" icon="plus" onClick={() => add(1)}>A glass</Button>
      </Row>
    </Col>
  );
}
```

## Elements

Layout is flexbox, as in React Native. The root fills the widget.

- `Col`, `Row`: children under or beside each other. `gap`, `align` (start center end stretch),
  `justify` (start center end between), `wrap`.
- `Box`: children on top of each other, each filling it unless it has `align`/`justify` or a
  place (`top` `left` `right` `bottom`). For something in the middle of a ring, a badge.
- `Grid cols={3} gap={8}`: equal columns.
- `Scroll`: a column that scrolls. Give it `flex={1}`. Use it for every list that can grow.
- `Spacer`: takes the room that is left. `Divider`: a thin line.
- `Text`: `size` (xs sm md lg xl 2xl 3xl 4xl, or points), `weight` (normal medium semibold bold),
  `color`, `font` (sans mono serif), `align` (left center right), `lines={2}` (cut off with …),
  `strike`, `italic`, `upper`. Numbers that change: `tabular`. Text may be nested in Text.
- `Icon name="cloud-rain" size={20} color="dim" stroke={2}`: any Lucide icon.
- `Image src={url} fit="cover" radius={8}`: needs w/h or flex.
- `Button`: `icon`, `kind` ("plain", "primary", "quiet", "danger"), `size` ("sm", "md"),
  `disabled`, `tip`, `onClick`. Children are its label.
- A part of a text that can be pressed: `<Text>See <Text color="accent" onClick={…}>this</Text></Text>`.
- `Input placeholder onSubmit={(text, e) => }`: a line to add something with. Without `value` everybody
  writes a text of their own in it, also at the same time, and it is empty again after Enter. Use
  this for adding to a list. With `value onChange={(text) => }` all write in the same text.
- `TextArea value placeholder onChange={(text) => }`, the same for
  several lines (`hug`: as high as what is in it). Both take `focus`, `icon`, `size`, `weight`, `color`,
  `align`, `font="mono"`, and `plain` for one without a box around it. `Checkbox value onChange={(on) => }`, `Switch` the same.
  `Slider value min max step onChange`. `Choice options={["Day","Week"]} value onChange`.
- `Progress value={0.4}`, `Ring value={0.4} size={96} thickness={10}` (its children are in the middle).
- `Chart type="line|area|bar" data={[3,5,4]} labels={["Mo","Tu","We"]}`: `min`, `max`, `color`,
  `height`, `axis` (true: numbers at the side), `format={(v) => v + "°"}`. Several series:
  `series={[{ name, data, color }]}`. `Sparkline data` is one without anything around it.
- `Canvas w={200} h={200} draw={(ctx, { w, h }) => { … }}`: the usual 2D context (paths, arc,
  roundRect, fillText, gradients, transforms, setLineDash). It is drawn again when the widget is.
  Colours there may be names from below. No getImageData, no drawImage. With a lot in it, keep
  `draw` the same function with `useCallback`: then it is only drawn again when that changes.

Everything also takes: `w` `h` `minW` `maxW` `minH` `maxH` (points or "50%"), `flex={1}`, `p` `px` `py`
`pt` `pr` `pb` `pl`, `m` `mx` `my` `mt` `mr` `mb` `ml`, `bg`, `radius`, `border` (a colour), `opacity`, `shadow`,
`onClick`, `onHover={(over) => }`, `tip="…"`, `cursor` ("grab", "crosshair", …), `key`. What has an onClick
lights up when pointed at (`quiet`: it does not). `onDrag={(e) => }` for what is dragged or drawn: `e` has
`phase` ("start", "move", "end"), `x` `y` in it, `w` `h` its size, `dx` `dy` since the start, `button` (0 or 2), and
`path` all places since the last time, `[[x, y], …]` (for drawing: take these), and
`cancelled` when it was taken away in the middle. `onMove={(e) => }`: pointed at, `x` `y`; null when no more.

**Colours**: `text` `dim` `faint` `accent` `surface` `raised` `line` `good` `warn` `bad` `white` `black`,
or "#rrggbb", or either with an alpha: "accent/20", "#ff8800/50". A gradient: `bg={["#223", "#446"]}`.
The widget is already a card with a background, rounded corners and an edge, on a dark desktop:
do not draw another card around everything. `look: "clear"` in `widget` leaves the card out.

## Hooks

- `useState`, `useEffect(fn, deps)`, `useMemo`, `useRef`, `useCallback`: as in React.
- `useStore(key, initial)`: like useState, but kept for good and the same for everybody who sees
  the widget. Use it for whatever somebody would be sorry to lose.
- `useNow("second" | "minute" | "hour" | "day")`: a Date, drawn again when that changes. Never set a
  timer for a clock. For anything else: `useInterval(fn, ms)`; null stops it.
- `useFetch(url, { every: 600, as: "json" })` → `{ data, error, loading, refresh }`. `every` in
  seconds. `as`: "json", "text" or "feed" (RSS or Atom: `{ title, items: [{ title, link, date,
  summary, image, source }] }`). GET only, no keys. A null url fetches nothing.
- `useSystem(2)` → `{ cpu, cores: [], memory: { used, total }, disk: { used, total }, net: { down, up },
  load, battery: { level, charging } | null, temperature, uptime, host }`, every so many seconds. Shares are 0
  to 1, sizes are bytes, net is bytes a second. Null until the first is there.
- `useQoo()` → `{ people: [{ name, color, here, agent, desktop }], desktops: [{ name, index, windows,
  showing, here }], windows: [{ id, title, app, desktop }] }`: who is here, the desktops of its screen (on
  somebody's own desktop: that one), and
  the windows on its own. Only if that is what it is about: from then on they are asked about every
  address it fetches. Only offer to go to a desktop in `desktops`.
  Agents also have `paused` (boolean) and `doing`, either null (nothing said or visible here)
  or `{ state: "working" | "waiting" | "idle", text, since }`. Waiting means waiting for a person.
  Show the agent’s words as plain text (up to 120 characters). `since` is milliseconds since 1970.
- `useSmooth(value, ms)`: the value, going to a new one little by little. `useKeys((key, e) => )`: a key goes down
  ("ArrowLeft", "a", "Enter"), while somebody has clicked in the widget. `const held = useHeld()`:
  `held("ArrowLeft")` while anybody holds it down, `held("a", e.by)` for one person (letters are small ones, also with Shift).
- `useFrame((dt) => { … }, 30)`: is called up to so many times a second (at most 60), `dt` in seconds, and not
  while nobody can see the widget. After it only canvases with `live` are drawn again
  (`<Canvas live draw={…} />`), which costs much less than a new state. Null instead of the function stops it:
  do that whenever nothing moves. `pointers()` → `[{ by, x, y, down }]`, where everybody points, in the widget.
- `useSize()` → `{ width, height }`; show less when small, more when large.

Functions: `open(url)`, `copy(text)`, `notify(title, text)`, `goTo({ desktop } | { window })`,
`format.date(d, "HH:mm")` (yyyy MM MMM MMMM dd d EEE EEEE HH H hh h mm ss a), `format.ago(d)`,
`format.bytes(n)`, `format.number(n, digits)`. An event has `by`: `onClick={(e) => e.by.name}`,
`{ id, name, color, agent, who }` of whoever did it. `e.by.agent` is true for an agent. Other events
have it too, including `onChange={(v, e) => }`. `id` is for while they are here. `who` stays the same when they
go and come back: use that for what is kept by person.
`inZone(date, "Asia/Tokyo")`: that Date with its hours as they are there; `format.date(d, how, zone)` too.
`asPage(url or html)`, only when pressed (one press is good for one of `open`, `goTo` and `asPage`): the widget gives its place to that web page in a real browser.
Such HTML reaches only the hosts that are written in it, and links in it lead nowhere. `notify` is one at a time, every ten seconds.
The rest of JavaScript is there (Date, Math, JSON, Map, async; no Intl, and no fetch: useFetch).
There is no sound, no camera, no microphone, no video and no 3D: if that is what they ask for, make
what can be made of it, and do not pretend.

Free sources without a key: open-meteo.com (weather, air, geocoding), hn.algolia.com,
hacker-news.firebaseio.com, api.github.com, en.wikipedia.org/api/rest_v1, api.frankfurter.dev (exchange
rates), api.coingecko.com, any RSS or Atom feed.

## For agents

Show a status, a short list or one question with buttons. Keep the answer and who pressed
it in `useStore` so you can read it back. When only a person should answer, check each press,
for example `onClick={({ by }) => { if (!by.agent) setAnswer({ choice: "Yes", by: by.name }); }}`.

For each store key you want others to fill in, give a JSON example and one line in
`widget.keeps`, e.g. `keeps: { text: { example: "Ready", about: "The status line." } }`.
These are examples only. Values can arrive while the widget is open, one key at a time.

## What makes it good

- One idea, seen at a glance from a metre away: one thing is large, the rest is quiet (`dim`).
- 16 points around, 8 or 12 between. Few boxes, few lines, one accent colour. Real icons, no emoji.
- It works at its size and larger, and at three quarters of it. For a `size` of `[320, 160]`,
  check that it also fits at 240 × 120. Count the outer padding, gaps, icons and padding
  inside each button. Leave room for the full label of every button and choice. When
  `width` is short, use a `<Row wrap>` or a `<Col>` of buttons in place of a single row
  or a `Choice`. `Scroll` only scrolls vertically. Long prose can have `lines`.
- Something to see at once: when empty say in a few words what to do; when loading show the
  frame with "…"; when a fetch fails say so quietly and keep what was there.
- Everything somebody types in or ticks is in useStore.
- Several people have it before them at the same time, each with a cursor of their own, and all see
  the same. What belongs to all is in useStore; what only shows how one looks at it (a tab, a page, an
  unfinished text) is in useState, or by person: `useState({})`, with `e.by.id` for the key. Where it matters who
  did something, show it: a dot in `e.by.color`, a name. Change what is there now, not what was there
  when you drew it: `setList((now) => [...now, item])`. Two people can drag at once: keep what is held by `e.by.id`.
