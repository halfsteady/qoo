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
  `from={what}`: it begins at its top again when that changes, such as the words searched for.
- `Spacer`: takes the room that is left. `Divider`: a thin line.
- `Text`: `size` (xs sm md lg xl 2xl 3xl 4xl, or points), `weight` (normal medium semibold bold),
  `color`, `font` (sans mono serif), `align` (left center right), `lines={2}` (cut off with …),
  `cut="middle"` (one line, with the … in the middle: for names that differ at their end),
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
- An alarm: keep when it is due with `useStore`, and `notify` in an effect once `useNow` is past
  that (`>=`, not `===`). It also goes off when nobody sees the widget, then up to 5 s late.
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

## Games

For anything that is played, use `useGame` and `<Game>`. They see to who plays, in which colour and with what name,
joining by a press, people who leave and come back, the countdown, turns, time, points, the result, playing again
and who has won how often tonight. Do not build any of that yourself, and do not draw a list of players, points or a
start button: you write only the rules and the field. Everybody has a pointer of their own, all at once.

```jsx
export const widget = { name: "Stars", kind: "Games", about: "Who catches most of them?", icon: "star", size: [480, 560], accent: "#ffd23f" };

export default function Stars() {
  const game = useGame({
    players: [1, 6],              // fewest and most
    bots: 3,                      // the computer plays too until there are three
    time: 90,                     // seconds. Then whoever has most points has won
    start(g) { g.stars = Array.from({ length: 8 }, () => [Math.random() * g.w, Math.random() * g.h]); },
    join(g, p) { p.x = g.w / 2; p.y = g.h / 2; },                      // each one, also in the middle of it
    step(g, dt) {
      for (const p of g.players) {
        g.follow(p, 260 * dt);                                         // p.x, p.y go to where they point
        for (const s of g.stars) if (Math.hypot(s[0] - p.x, s[1] - p.y) < 22) {
          p.points++; g.burst(s[0], s[1], p.color); s[0] = Math.random() * g.w; s[1] = Math.random() * g.h;
        }
      }
    },
    bot(g, p) { [p.at.x, p.at.y] = g.stars[p.seat % 8]; },             // points for the computer, as a hand would
  });
  return <Game of={game} how="Move over the stars before the others do."
    draw={(c, g) => {
      c.fillStyle = "#ffd23f"; for (const [x, y] of g.stars) { c.beginPath(); c.arc(x, y, 8, 0, 7); c.fill(); }
      for (const p of g.players) { c.fillStyle = p.color; c.beginPath(); c.arc(p.x, p.y, 15, 0, 7); c.fill(); g.name(c, p, p.x, p.y - 26); }
    }} />;
}
```

**useGame({ … })**, all optional:
- `players: [min, max]`, `bots: n` (or true: up to the fewest) with `bot(g, p, dt)`, `time`, `fps` (30, or 60), `unit: "%"` what stands behind the points.
- `field`: `[w, h]` for a board of a fixed shape. Otherwise it has the shape of the widget and is about
  480 × 480 large (`field: 700`: about 700 × 700; or `(w, h) => w > h ? [600, 400] : [400, 600]`). All places are in these units and it is made to fit: never use the
  size of the widget. `g.w`, `g.h`.
- `start(g)` a round begins: put all that it needs on `g`, and on each `p` of `g.players`. `join(g, p)` after that for
  each player; with it people can come in during a round, and `leave(g, p)` is called for who goes (if too few are left the computer comes in). `step(g, dt)` moves everything.
- `press(g, p, x, y, e)`, `release(g, p, x, y, e)`: somebody who plays presses on the field and lets go of it (`e.button` 2: the right
  button; the space bar does it, too). A finger covers what it is on and has no hovering: where the place matters, show it while `p.down` and take it at
  `release`, unless `e.cancelled`. `way(g, p, x, y)`: they pressed an arrow or WASD, or, in a game without `release`, slid a finger: x, y are −1, 0 or 1.
- `turns: true`: one after the other. `g.turn` is whose turn it is, `press` comes only from them, `g.next()` goes on to the
  next one (`g.next(p)`: to p). `bot` is called once when it is the computer's turn, or that of somebody who is away and for whom it goes on (`p.bot || p.auto`; only `p.away`: they can still come back, so do nothing for them). The game says so, and asks if only one is left. No `step` is needed.
- `together: true`: all of them against the game. Count in `g.points`. The best result is remembered.
- `open: true`: no rounds and no waiting, whoever presses takes part (a puzzle, a shared board).
- With `turns` or `open` the round is kept, also when qoo starts anew: then everything you put on `g` and `p` must be plain data.

**A player p**: `name`, `color` (no two look alike), `ink` (readable on it), `seat` (0, 1, …), `points`, `bot`, `agent`, `away`, `auto` (the computer plays for them until they are back), `out`, `backIn` (seconds until they are in it again);
`p.at.x`, `p.at.y` where they point (the arrow keys move that, too), `p.down` (they press), `p.way.x`, `p.way.y` (arrows held). Put your own on it.

**g** also has: `g.end(p)` they have won (`[p, q]`: both, nothing: a draw, a text: what to say instead); `g.out(p)` is out, and the last one left has won;
`g.out(p, 2)` is out for two seconds, which the line with everybody in it counts down, and then `join(g, p)` is called again (with `step`: leave out who is `p.out`);
`g.free(edge, more)` a place `[x, y]` to begin at, with most room from every pointer and player (`p.x`, `p.y`), and from the places in `more`;
`g.ready()` 3, 2, 1 again, after a goal; `g.later(ms, fn)` in this round (with turns nobody can press until then);
`g.animate(ms)` draws for so long, for a piece that moves in a game without `step`: take the time from `g.now` (ms);
`g.by(e)` the player of an event, or null if it is not for them now (they do not play, or it is not their turn); `g.follow(p, most)`; `g.time` left, `g.clock` gone, in seconds; `g.round`.
To look at: `g.name(c, p, x, y)` their name in their colour (draw it with each one's piece: then it is not written beside their pointer as well, which would cover the field), `g.sign(p)` one or two letters to put on what is theirs (no two players have the same), `g.burst(x, y, color)`, `g.float(x, y, "+5", color)`,
`g.icon(c, "crown", x, y, size, color)` any Lucide icon (a last `true` fills it), `g.repaint()` draws `back` again.

**`<Game of={game} how="…" back={(c, g) => } draw={(c, g) => } />`**: `how` is one short sentence: what to do to win. What there is to say while they play is in the line above: the whole field is yours. `back` is what stays
the same during a round (drawn once: put the ground and the grid there), `draw` all that changes. Elements between `<Game>` and `</Game>` lie over the field, for a board
made of boxes or a line to type in: `onClick={(e) => { const p = game.by(e); if (p) … }}`. For the picture in the list:
`sample: { players: [{ name: "Ana", color: "#4299ff", points: 7 }, …], run: 8 }` plays 8 seconds with `bot`.

Good games here: understood in one sentence; the pointer alone is enough (a phone has no keys); nobody waits long; it is
plain at a glance who is who, from a metre away; something nice happens at every success.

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
