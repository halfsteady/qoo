# Mac apps inside qoo (alpha)

> **This is an alpha.** Mac windows are off by default. Windows of a real Mac
> can be looked at. Typing and clicking in them is for TextEdit only so far: every other
> app is for looking. The wire can still change from one day to the next.

| | |
|---|---|
| Showing Mac windows in qoo: open, close, size, full screen, menus, dialogs | works, with a pretend Mac |
| Pointer, keyboard, dragging a title bar, focus for each cursor | works, with a pretend Mac |
| Choosing apps by name, listing them | works, with a pretend Mac |
| Mac apps in the launcher here, with their icons; one connection for all of them | works, with a pretend Mac |
| "Mac windows" in the launcher: waits until something is shared at the Mac | works, with a pretend Mac |
| When the line breaks: windows turn grey, and go on where they were | works, with a pretend Mac |
| Windows of a real Mac: one picked there, or all those of an app | works, for looking |
| Typing and clicking in a real Mac's windows | works in TextEdit; no other app takes it yet |
| Two people, or a person and an agent, in two Mac apps of one login | an open question: see Turns |
| Clipboard, pointers an app draws itself | not yet |
| Sound, the Mac's menu bar, files, dragging between apps | later |

To build and test the Linux half: `./dev image`, then `./dev mac test`.

### Setting it up

1. **At the Mac**: `make -C mac/host install` builds the host and puts it into
   `~/Applications` (see [`host/README.md`](host/README.md)). Switch on Remote Login
   (System Settings, General, Sharing).
2. **Here**: `./dev mac bundle`, then `./dev mac setup NAME USER@ADDRESS`. NAME is
   what the Mac is to be called here. It shows the Mac's key, to be compared with
   what the Mac itself says, and prints one line for `~/.ssh/authorized_keys` there.
   With that line this machine can start the host and do nothing else on the Mac.
3. **At the Mac**: open Qoo Mac Host and add the apps. In its menu: **More**, **Share My
   Apps via SSH**.
4. **In qoo**: pick **Mac windows** in the Apps menu. Steps 3 and 4 may come in
   either order: it waits ten minutes. The apps shared there then join it in the
   menu, each with its own icon.

How to get to the Mac is kept in `~/.config/qoo/mac.ssh`, in the way ssh writes such
things down, with the key of the Mac beside it. ssh reads that in place of
`~/.ssh/config`, which stays as it is. `qoo-mac --no-launcher NAME` takes everything
out of the menu again.

### Connecting a Mac from the browser's page (a trial)

Without ssh: the Mac comes to qoo's own address, by https, and nothing listens on
the Mac. Off by default, and tried so far with pretend windows only.

1. **Here**: `sh mac/get-app.sh` if the page is to hand out the finished app for the Mac
   (GitHub builds it from the same source, see below), `./dev mac bundle`, then share with
   `qoo-share --door --tailnet --macs` (or write `macs` into `~/.config/qoo/share`,
   which counts each time). That turns on https as well: the machine's name is
   public then, as that of every machine with a certificate.
2. In the Mac's browser, as the owner of this machine: **Connect a Mac**. The page has
   the app to download and says the rest. Without a finished app it says how to build
   one: `make -C mac/host install`, whose last line says **pairing and SSH**.

The finished app comes from [a workflow](../.github/workflows/mac-app.yml): each push that
changes `mac/host` is built, checked and packed on GitHub's macOS 27. `get-app.sh`
takes the one that was built from exactly the `mac/host` you have, checks its sum and
leaves it for the bundle. It is for Apple silicon. Its signature is an ad hoc one, so a
Mac asks before it opens the app for the first time (**System Settings → Privacy &
Security → Open Anyway**), and wants its permissions given again after each new version.

With a Developer ID both end. On the Mac whose keychain has that certificate, and what
`xcrun notarytool store-credentials qoo` has put there, `sh mac/sign-app.sh` signs the
app that GitHub built on main, has Apple check it, and leaves it as a draft among the
releases on GitHub. From then on `get-app.sh` takes that one. macOS asks before the key
is used: choose *Allow*, not *Always Allow*, and nothing is signed without you.

The Mac's side of the talk is in [door.md](door.md). Here `qoo-share` starts a
second `qoo-door` for Macs, beside `qoo-gate` and outside of the container:
`qoo-door --gate SOCKET --macs /absolute/path/to/qoo-mac`. The gate sends it what
Macs and their page ask for, and says who asks. It runs as the user who has qoo,
with the same runtime, settings and data directories as the viewer. The owner can
compare codes, approve, deny and remove Macs. It stores IDs, names, owner IDs and
credential hashes in a private `macs.json` beside qoo's settings. Only one door
can use that file at a time.

Approval adds **Mac windows** in Apps with the short ID and name. Open it
on the desktop you want. The same rules for launching apps and sharing a
desktop apply as with SSH. The viewer waits up to ten minutes if opened
first. The Mac controls which apps or window to share and whether to allow
input. Removal disconnects the Mac and takes its launcher entries away.
SSH entries and `mac.ssh` stay separate.

### By hand

    qoo-mac --list MAC                     # which apps it has
    qoo-mac MAC Notes "Google Chrome"      # their windows; starts them if need be
    qoo-mac MAC                            # the windows of every app
    qoo-mac --launcher MAC                 # its apps in the launcher here
    qoo-mac --menu MAC                     # one entry, for whatever it shares

`./dev mac bundle` puts a `qoo-mac` into `dist-mac/bin` that runs on this
machine without the container; launcher entries start the one that made them.

`MAC` is a name ssh knows (from `~/.config/qoo/mac.ssh`, if that is there). ssh
has to find `qoo-mac-host` on the Mac, or be told where it is with
`--program PATH`.

Each window of a Mac app becomes an ordinary window in qoo. The app keeps
running on macOS. Its picture comes over as video, and what qoo's cursors do
in it goes back. Tiling, desktops, the overview, lending a window to an agent
and all the rest then work on it without knowing that it is a Mac window.

```text
qoo (Linux)                                      macOS, someone's login
┌──────────────────────────────┐                ┌─────────────────────────────┐
│ window ◄─ connection, Safari │                │ mac host (an app)           │
│ window ◄─ connection, Notes  │ ◄── pictures ──│  windows, capture, encoder  │
│            └── qoo-mac ──────┼── one stream ──┼─►turns, input, clipboard    │
└──────────────────────────────┘    keys ──►    └─────────────────────────────┘
```

- **`viewer/`** is `qoo-mac`, a Wayland client in C. It runs beside qoo and
  needs nothing from it but standard protocols.
- **`host/`** is the host, in Swift: a small signed app in the Mac's login
  session, because macOS gives Screen Recording and Accessibility to an app.
- **This file** is what the two agree on. Change it first, then the code.

## Why our own

Two open projects do much of this. We ran one, read both, and kept the ideas.

| | [passover](https://github.com/lubabs770/passover) (MIT) | [Frostlight](https://github.com/bgub/frostlight) (MPL-2.0) |
|---|---|---|
| Size | 2,500 lines | 21,000 lines |
| In qoo | tried: windows open, tile, go full screen, take keys | read only |
| Shape | one Wayland client for every Mac window | one process, SSH stream and encoder for each window |
| Missing for us | menus, clipboard, encryption, tests; looks for new windows once a second | windows sharing one stream; menus are drawn into the window's own picture, so they end at its edge |

The reason that decides it: **qoo gives focus per Wayland client.** With one
client for everything, all Mac apps are one app to qoo. When two cursors typed
five letters each into two windows, the Mac's front window changed 14 times.

What they learned, and we keep:

- A window on a small Mac screen cannot grow past it. Frostlight puts its
  windows on a **virtual display** as large as they need. On a MacBook that
  should also keep them out from in front of qoo. macOS has no public way to
  make one, so there has to be a way without it as well. To be tried.
- Bound the queue **before** the encoder, by letting only a few pictures be on
  their way. Dropping encoded pictures breaks the ones after them.
- Say which size a picture belongs to, or a click made on the old picture lands
  in the wrong place on the new one.
- End every picture so that it can be decoded the moment it is there.
- Let SSH do identity and encryption. No port, no token, no crypto of our own.
- macOS ignores made-up clicks on its own permission questions. Those have to
  be answered at the Mac.

## How it is to behave

This is the aim, not a report. On a real Mac none of it has been seen yet; the
table at the top says what works, and with what.

**One connection per running app.** `qoo-mac` is one process, but it opens a
Wayland connection for each running Mac app (each *instance*, so an app started
twice has two). qoo gives each its own seat, so a cursor in Notes and a cursor
in Safari each have their own focus and pointer, as in any two Linux apps. Two
cursors inside one app count as one user, which is also what macOS thinks.

**One qoo-mac for each Mac.** A second one started for the same Mac hands over
what it was asked to the one that is running and ends, so picking Notes and
then Safari in the launcher makes one connection. The new window belongs to
whoever picked it, also when somebody else started the first (qoo's launch
token goes along, xdg-activation). Started with names of apps, it ends by
itself a minute after their last window has gone. Which key is Command, the
scale and so on are those of the first.

**The launcher.** `--launcher` writes a `.desktop` file and an icon for each app
the Mac names, into `~/.local/share`, and takes out those it no longer has;
`--no-launcher` takes them all out. A name or bundle id from the Mac that could
mean anything special in such a file is left out.

**Turns.** A Mac login has one keyboard focus, and someone may be sitting at
that Mac. So:

1. FOCUS says what someone here is typing in. It never brings an app to the
   front by itself.
2. The host uses ways that work in the background, for the apps and controls
   where they have been shown to work.
3. Bringing an app to the front is off until it is allowed at the Mac. When it
   is, apps take turns: one gives way once nothing is held and it has been
   quiet for a moment, a person goes before an agent, and an agent's turn ends
   early for a person. Quiet alone is never a reason to take the focus from
   somebody at the Mac.
4. Just before input goes in, the host looks again whether it is the right
   window and process. What had to wait is dropped, not delivered late, when
   the focus moves on, the window goes, the Mac is locked or the connection
   ends. Text meant for one window never lands in another.
5. Input nobody vouches for (`who` 0) is treated like an agent's.

**The picture.** The qoo frame has no title bar of its own here: the Mac window
brings one. Of the Mac's own three buttons the yellow one is to minimise the
window in qoo, and the green one to make it full screen in qoo, not on the Mac.
Dragging moves the window in qoo where the host is sure that the press was on a
plain title bar (ASK 1). A host that has never sent an ASK about this app on
this connection does not know: until it does, the top 28 points of a window are
taken for its title bar. A press there waits in the viewer; dragged further than
4 points it moves the window and the Mac hears nothing of it, let go before that
it is sent as a whole click. So a host that knows the title bars of an app says
so when it names that app's first window, with an ASK 1 for `sequence` 0 about
it. Everywhere else, qoo's own way of moving windows (Mod and drag) works as
with any window.

**Size.** qoo decides. If the app cannot be that size, its picture is centred
on a plain background, never stretched. The host tells the smallest and largest
size it knows.

**Menus, popovers, sheets and helper windows.** A window that belongs to
another says so, and menus and popovers become Wayland popups that may reach
past the window's edge. The host takes a window for somebody's child only if
Accessibility or the window list says so, never because it is near or opened
at the right time. One it is not sure of it does not show; it sends NOTICE, and
that window has to be used at the Mac.

**Keys** follow the keyboard layout in qoo: what you would type in a Linux app
is what the Mac app gets. ⌘ is a setting (`--command alt | super | ctrl`),
because qoo's own shortcuts and ⌘ want the same key on many keyboards.

**Hidden windows cost next to nothing.** `qoo-mac` tells the host when a picture
has waited a second for its window to be on some screen, and when it is again.
In between no picture is made, sent or decoded; the window's capture and decoder
may stay. A desktop that only an agent is looking at counts as a screen.
A window minimised in qoo is not minimised on the Mac: there it would give no
pictures at all, as a first try on a real one showed.

**When something is wrong**, say it in words: Screen Recording not allowed,
Accessibility not allowed, the Mac is locked, the Mac is asleep. What is started
from a launcher has no terminal to say it in, so it says it in a notification in
qoo (`--notify`, which launcher entries have). There is one at a time, as what was
said before is often no longer so, and it is for whoever has that window: of windows
on somebody's own desktop nothing is said on a monitor.

**When the line breaks, the windows stay.** They turn grey where they are, and
their titles say that the Mac cannot be reached. `qoo-mac` tries again after one
second, then after two, four and so on up to thirty, for as long as there is a
grey window, and for half an hour at most: then the windows close here, and it says
so. When the Mac is back, each window goes on in its place, with its
size and its focus. What was typed meanwhile is lost, not sent later. Closing a
grey window closes it here only.

After a new connection the host's numbers are new, so `qoo-mac` finds out which
window is which: one of the same app and role, and of the same title or number.
What the host has not named again after five seconds has been closed at the Mac,
and goes. After a minute, if it does not name the app either: somebody there may
be choosing. (Time while the Mac is locked, or may not see windows yet, does not
count.)

The first connection is not tried again, and neither is one that ended for a
reason that will not pass: see BYE. With `--stay` (which launcher entries have)
there is one exception: if nothing is shared at the Mac yet, `qoo-mac` says what to
do there and looks again every five seconds for ten minutes. It knows by what the
host's end of the line, `qoo-mac-host --stdio`, exits with: **1 when nothing is
shared**, 2 for what waiting does not mend (ssh itself exits with 255). When sharing is stopped at the Mac (BYE 0) the
windows go at once, and so does `qoo-mac`; with `--stay` it waits ten minutes for
sharing to be started again there, and then shows what is shared then. A paired Mac
that closes its line in good order (1000) without a BYE counts as stopped, too. When the Mac is
locked or goes to sleep, the windows of its apps turn grey in the same way as when
the line breaks; a single window that somebody chose goes, since it has to be
chosen again.

## The wire, version 1

One reliable stream of bytes in each direction, such as
`ssh -T MAC qoo-mac-host --stdio`, which joins its input and output to the host
app through a Unix socket that only that user can open. In a virtual machine on
the same Mac it can be a vsock. The wire does not care.

Numbers are big-endian. `f32` is IEEE and always finite. `str` is a `u16`
length and that many bytes of UTF-8. Sizes and places are in Mac points from
the top left corner of the window; pixels are called pixels.

### Messages

Every message is a 12-byte head and a body:

| Bytes | Field | |
|---|---|---|
| 0–3 | `u32 size` | of the body, at most 1 MiB |
| 4–5 | `u16 kind` | below |
| 6–7 | `u16 flags` | bit 0, MORE: the body goes on in the next message with this kind and id |
| 8–11 | `u32 id` | the window, app or instance it is about, or 0 |

- A long body (a picture, an icon) is sent in parts of at most 64 KiB. Messages
  of another kind or id may come between the parts; a second message of the
  same kind and id may not. The parts put together may be at most 32 MiB, and
  all unfinished messages of a connection at most 64 MiB.
- An unknown kind with the top bit (`0x8000`) set is skipped. Any other unknown
  kind, a body that is too short, or a number out of range ends the connection
  with BYE. Bytes left over at the end of a known body are ignored, so a later
  minor version can add fields there.
- Kinds below `0x100` come from the host, the others from the viewer.
- Ids are never 0, belong to one connection, and are not used twice in it. If a
  host can give a window the number it had in an earlier connection, it should:
  that tells two windows of the same title apart.
  Counters (sequence, serial, geometry, number) start at 1 and only go up; 0
  means none. A connection ends before one of them would start again. After a
  new connection everything is new: nothing said before it
  counts, and no input is taken for a window before the host has named it.

- What cannot be ends the connection, with BYE 2: a string that is not UTF-8, a
  counter or an id of 0 where one is needed, a value that is not in the lists
  below. So does a number past these limits:

| | from | to |
|---|---|---|
| width, height in points, and the limits of a window (where 0 = not known) | 1 | 32768 |
| places | −65536 | 65536 |
| scale of SIZE | 0.5 | 4 |
| a side of a pointer's picture, in pixels; its scale | 1; 0.5 | 512; 8 |

- These are no mistakes: a message about a window that has gone, a late SHOWN,
  an old geometry, and a yes-or-no byte that is neither 0 nor 1 (it is a yes).

### Start

Each side sends HELLO first and reads nothing else before the other's.

| Kind | Body |
|---|---|
| `0x001` HELLO | `u32 magic` "QMAC", `u16 major` 1, `u16 minor` 0, `str` program and version |
| `0x101` HELLO | the same, then `f32 width, height` of the qoo screen (0, 0 = not known, as it is so far), `f32 scale` pixels per point, `u8 n`, `n × u8 codec` it can show (1 = H.264) |
| `0x002`, `0x102` BYE | the last message; nothing after it is read. `u8 reason`, `str text`. 0 done (somebody pressed Stop), 1 wrong version, 2 bad message, 3 not now: nothing is shared, another viewer is connected, or the Mac was locked and somebody has to start again there, 4 replaced by another viewer. After 3, and after a stream that just ends, a viewer that was connected before tries again; after the others it does not |
| `0x003` STATUS | `u8 capture`, `u8 input` (0 = macOS does not allow it, 1 = it does, 2 = this host is only for looking, or somebody at the Mac has it so for now), `u8 session` 0 in use, 1 locked, 2 asleep, `u8 front` (1 = apps may be brought to the front). Sent after HELLO and on each change. While `session` is not 0 the viewer shows the windows grey. When it is 0 again, the next picture of each live window is a key picture. As it stops being 0 the viewer lets go of buttons and keys (LEAVE, FOCUS 0) and sends no input until it is 0 again; then FOCUS 1. The host lets go of everything by itself all the same. When `input` becomes 1 the viewer sends FOCUS 1 once more |

### Apps and windows

| Kind | id | Body |
|---|---|---|
| `0x010` APP | app | `str bundle id`, `str name`, `u8 running`. After HELLO every app that may be shown, running or not (where apps are chosen at the Mac: those that are), then changes |
| `0x011` APP_ICON | app | PNG, only after ICON asks for it |
| `0x012` APP_GONE | app | no longer installed, or no longer allowed. The windows it has go with it |
| `0x020` WINDOW | window | see below. Sent again, whole, when anything in it changes |
| `0x021` WINDOW_GONE | window | |
| `0x022` PICTURE | window | see below |
| `0x023` ASK | window | `u8 what`, `u32 sequence` of the BUTTON it comes from, or 0. 1 move, 2 minimise, 3 full screen, 4 leave full screen, 5 zoom, 6 come to the front, 7 look here |
| `0x024` POINTER | instance | `u8 shape`: a number from `wp_cursor_shape_v1`, 0 none, 255 a picture: `u16 w, h, hot x, hot y` in pixels (at most 512 each way, and the hot spot is in it), `f32 scale` in pixels for each point (0.5 to 8), then `w × h` times RGBA, the colours already multiplied by the alpha, as a Mac bitmap has them. What an agent points with is drawn by qoo all the same |
| `0x025` NOTICE | window or 0 | `u8 what`, `str text` for people. 1: something opened that can only be used at the Mac. 2: too much is being shown for the Mac to keep up |
| `0x026` RESULT | window | `u32 sequence`, `u8 result`: what became of a piece of input, see Input |
| `0x8020` CARET | window | `f32 x, y, height` in the window's points, `u32 geometry`: where the next letter goes, the top of a line that high. Optional, see Input |
| `0x110` SHOW | app | `u8 on`. Send this app's windows, or stop. id 0: every app. It holds while the app quits and starts again |
| `0x111` OPEN | app | What a click on it in the Dock does: start it, or have it open a window if it has none. The host asks macOS not to bring it to the front; the app itself may do so all the same, and it decides whether it opens a window. Implies SHOW, and brings back windows that were closed here only (see CLOSE) or could not be shown |
| `0x112` ICON | app | |
| `0x120` SIZE | window | `u32 serial`, `f32 width, height`, `f32 scale`: please be this large. Newer ones replace older ones |
| `0x121` CLOSE | window | press its close button. The window may stay, to ask something. A host that is only for looking leaves the window open at the Mac: it sends WINDOW_GONE, and the window again under a new number after the next SHOW 1 or OPEN for its app |
| `0x122` SHOWN | window | `u32 number`, `u32` microseconds it took to decode. Every picture up to this number is done with, seen or not |
| `0x123` DISMISS | window | put this menu or popover away |
| `0x124` REDRAW | window | the last picture could not be used, see below |
| `0x125` LIVE | window | `u8 on`. 0: nobody sees it, send nothing. 1: again. A window starts live |

An app is an entry in the catalogue, one for each bundle. An instance is one
running process of it; a relaunch is a new instance even if macOS gives it the
old process number. A helper process that shows a window for an app (the Open
dialog is one) counts as the instance it was opened for. The host alone knows
which process and Mac window an id stands for.

WINDOW: `u32 app`, `u32 instance`, `u32 geometry`, `u32 parent` (0 none; else a
window of the same instance, named before), `u8 role`, `u8 can` (1 resize,
2 close, 4 minimise, 8 only for looking: this window takes no input from qoo
whatever is switched on at the Mac), `f32 x, y` from the parent's corner, `f32 width, height`,
`f32` least width, least height, most width, most height (0 = not known),
`f32 corner` (radius of its round corners, 0 to half the shorter side; 0 = square
or not known), `str title`. Roles: 0 window, 1 dialog or sheet, 2 menu,
3 popover, 4 tooltip, 5 floating panel.

A window keeps its instance, its role and its parent for as long as it has its
id; if the host learns better, it takes the window away and brings a new one. A
parent that has gone counts as none, but the window goes on naming it: a 0 there
would be a change.

`geometry` is the host's own count of how the window's content lies: it goes up
with every change of size or scale, whoever caused it. WINDOW, PICTURE and what
the pointer does all carry it.

PICTURE: `u32 number`, `u32 geometry`, `u32 serial` of the last SIZE it follows
(0 none), `u8 codec`, `u8 key` (1 = decodable by itself), `u16 width, height` in
pixels, `f32 width, height` in points, `u64` capture time in the host's
microseconds, then one whole H.264 access unit in Annex B, in any number of
slices. 4:2:0, no reordering. At most 16384 pixels a side and 36 million in all.

The colours are sRGB, turned into YCbCr with the matrix of BT.709 in video range.
The viewer turns them back and applies no curve. So the host must not let the
encoder convert to the transfer curve of BT.709 on the way: that makes a middle
grey of 128 a darker 115. It marks the stream with the curve of sRGB instead.

A picture may have fewer pixels than its points times the scale of SIZE, and has
to where the encoder takes no more: the one Mac measured so far (macOS 27,
H.264, low latency) stops at 4096 pixels a side and at 34560 blocks of 16 by 16,
about 8.8 million pixels. The size in points stays what it is, and the viewer
stretches the picture to it. Another size in pixels starts with a key picture.

The encoder takes even sides only. Squeezing a window of 621 points into 620
pixels would blur all of its text, so a picture may have a column more on the
right and a row more at the bottom. Its size in points then counts them too: 622
pixels at scale 1 are 622 points. Where a picture is larger than the WINDOW of
its geometry by less than two of its own pixels, the viewer shows the part that is
the window. Make the spare ones a copy of their neighbours: they are cut off, but
4:2:0 shares colour between the two, and where qoo stretches the picture, for a
screen of another scale for instance, they mix a little.

- A picture carries the geometry and serial it was captured with, not newer
  ones that came while it was being encoded.
- The first picture is a key picture with its parameter sets, and so is the
  first after a change of size, after REDRAW and after LIVE 1.
- At most two pictures of a window may be on their way (sent and not yet SHOWN).
  Meanwhile the host keeps only the newest capture, and encodes that when there
  is room. It may set a limit for all windows together, and says so with NOTICE.
- REDRAW and LIVE 1 clear the count: what was on its way no longer counts, and a
  late SHOWN for it means nothing. The host sends the window as it is now, even
  if nothing in it moves. After REDRAW the viewer skips pictures until a key
  picture comes, and does not ask twice. If that one is of no use either, it asks
  again, but waits longer each time, up to 8 seconds.
- A picture has to be of the size in pixels that it says it is.

### Input

Every input message starts with `u32 cursor` and `u8 who`: which qoo cursor it
is (0 = not known), and 0 not known, 1 a person, 2 an agent. `held` is what is
held down besides the key or button itself: 1 shift, 2 control, 4 option,
8 command, and 16 when the light of caps lock is on.

qoo tells the viewer whose hands these are by `protocol/qoo-hands-v1.xml`. Somebody
on a screen of their own or a guest is a person; a cursor that is lent is an
agent's, also when it is a person's own, for as long as it is lent. An older qoo
does not say, nor does qoo to a viewer that an agent has started: both are 0 then.
When somebody else goes on in the same window, whoever was there lets go first
(LEAVE, or FOCUS 0), in their name.

| Kind | id | Rest of the body |
|---|---|---|
| `0x130` FOCUS | window | `u8 on` |
| `0x131` MOTION | window | `f32 x, y`, `u32 geometry`, `u8 held` |
| `0x132` BUTTON | window | `u32 sequence`, `f32 x, y`, `u32 geometry`, `u8 held`, `u8 button` 0 left, 1 right, 2 middle, `u8 down` |
| `0x133` SCROLL | window | `u32 sequence`, `f32 x, y`, `u32 geometry`, `u8 held`, `f32 dx, dy` in points, `u8 finger`, `u8 end` |
| `0x134` KEY | window | `u32 sequence`, `u16 key`, `u32 letter`, `u8 down`, `u8 repeat`, `u8 held`, `str text` |
| `0x135` LEAVE | window | the pointer is gone from it |

- `geometry` is that of the picture that was on screen. A press or a scroll with
  an old one is refused; a release always goes through.
- FOCUS 0 lets go of keys, not of buttons: a drag goes on without the keyboard.
  LEAVE lets go of buttons. The end of the connection lets go of everything.
  Only what the host really pressed is let go of, and in the same window.
- **KEY with text** types exactly that text, once for each `down`, repeats
  included, whatever `key` and `held` say: an agent's capital Z comes with
  text "Z" and no shift. The host sends no key of its own besides, and the
  release types nothing. There is text only if control, option and command are
  not held.
- **KEY without text** is a shortcut, a modifier or a key such as Return.
  `key` is the Mac virtual key on an American keyboard (`0xffff` none).
  `letter` is the character the key stands for in qoo's layout (0 none): for a
  shortcut the host looks up which key makes that letter in the Mac's own
  layout, and uses `key` if none does. Without it, ⌘C on a Mac with a Dvorak
  layout would be ⌘J. It is what the key says with nothing held, as one
  Unicode character: a small c, also with shift.
- The host keeps the key it chose when it went down for its repeats and its
  release, whatever the layout is by then.
- Dead keys and compose sequences are put together in qoo; only the finished
  text comes over.
- The host counts double clicks, as only it knows the Mac's setting.
- Every message with a `sequence` gets exactly one RESULT, when it is decided:
  0 passed on, 1 no turn for it, 2 the picture was old, 3 this app or control
  cannot do that, 4 dropped while it waited. "Passed on" means given to macOS;
  what the app made of it nobody can promise. A press that the host answers with
  an ASK, and the release that follows it, get 0 as well: they are dealt with,
  though macOS never sees them.

- `dy` of SCROLL is towards the end of the document where it is more than 0, as
  in Wayland, whatever the Mac's own setting for the direction is.
- An app that is not in front on the Mac does not draw the line where the next
  letter goes, and somebody types in it from qoo all the same. So the host says
  with CARET where it is, after each piece of input that it passed on and that
  may have moved it, and the viewer draws it while its window has the keyboard.
  A height of 0 is none: something is selected, it is scrolled out of sight, the
  keys go nowhere in this window, or the host cannot tell. There is no clock
  behind it, so nothing is sent while nobody types. The viewer forgets it when
  the window gets another geometry or the Mac is locked. A viewer that does not
  know this message skips it.

### The clipboard

*(To be agreed. The viewer can paste on the Mac; the host has none of it yet, and
nobody has written copying to qoo.)*

In qoo every cursor has a clipboard of its own. A Mac has one, the pasteboard,
for all its apps. The two are not kept the same. What a cursor has copied goes to
the Mac when it pastes there, and what it copies there comes to its clipboard.

| Kind | id | Body |
|---|---|---|
| `0x030` CLIP | instance | `u32 serial`, `u8 what`: this app has copied something, asked to from qoo. 1 = plain text, 2 = something that can be pasted only on the Mac |
| `0x140` CLIP | instance | `u32 serial`, `u8 what`, `u32 instance, u32 copy`: this is what would be pasted in this app now. 0 = nothing, 1 = plain text, 2 = only what was copied on the Mac. The last two say which copy that was, by its instance and the serial of its CLIP; 0, 0: it comes from elsewhere |
| `0x031`, `0x141` CLIP_GET | instance | `u32 serial`, of a CLIP with `what` 1 that the other side has sent for it: let me have it |
| `0x032`, `0x142` CLIP_DATA | instance | `u32 serial`, `u8 result` (0 here it is, 1 no longer there, 2 too large), then UTF-8 to the end of the body |

A CLIP says that there is something, not what. **No text travels until somebody
pastes**: a password copied in qoo does not go to the Mac because a Mac app has
the focus.

- Somebody at the Mac switches it on, each way for itself; at first both are off.
  STATUS gets one more byte at its end, `u8 clipboard`: bit 0, pasting from qoo;
  bit 1, copying to qoo. A host that does not send it has neither.

  | | ⌘V from qoo | CLIP from the host |
  |---|---|---|
  | neither | a key like others: the Mac's own pasteboard | none |
  | pasting only | as below | `what` is always 2: that something was copied, and no text |
  | copying only | a key like others | as below |
  | both | as below | as below |

- Every CLIP has a new `serial`, counted for each direction. Every CLIP_GET gets
  exactly one CLIP_DATA. One with an old serial gets result 1, not what is newer.
- At most 1 MiB of text. CLIP_DATA goes behind everything else that waits, in
  parts of 64 KiB, so that a key never waits for it. So a newer CLIP can come
  before the CLIP_DATA of an older one.
- The viewer does not take the host's word for it that somebody has asked. A ⌘V it
  has sent is good for one CLIP_GET, for the CLIP that was the newest as the key
  went down, and for two seconds, in which the text has to be there as well. A ⌘C
  or ⌘X is good for one CLIP, for three seconds. Both end at once, also for text
  that is on its way, when the keys go to another window, when the clipboard
  changes, when the switch is turned off and when the Mac is locked. Whatever is
  asked for after that gets result 1; a CLIP is ignored.
- So a copy that takes the app longer than the cursor stays in its window is lost.
- A new connection starts with nothing. The viewer sends CLIP again for an
  instance that has the keys.

**Pasting on the Mac.** This is ⌘V from qoo only, also with Shift and Option, not
the app's own Paste menu.
It pastes what the cursor has copied, or nothing. **It never falls back on what
else is on the Mac's pasteboard.** (What the host cannot rule out is said at the
end of each of these two parts.)

- As the key goes down the host notes the serial, the instance, the window and
  whose turn it is. It looks again whether they are still the same before it
  changes the pasteboard, and once more before the keys go in.
- If `instance, copy` name a CLIP this host has sent in this same connection, and
  the pasteboard has not changed since (`changeCount`), ⌘V goes in as it is. So
  between two Mac apps nothing is lost, and pictures and files work too.
- Whoever types ⌘C and at once ⌘V means that copy, before anybody has been told of
  it. So if ⌘C or ⌘X went in less than a second ago, in the same turn, and the
  pasteboard has not changed since, the host waits for that first. And a CLIP it
  has sent counts as what is to be pasted in that instance until the viewer sends
  one.
- Otherwise, with `what` 1, the host asks for the text. It holds ⌘V with all of its
  keys, and everything after it for that instance, until the text is there. The
  rest of the host goes on meanwhile. Then it puts the text on the pasteboard, and
  lets the keys go in.
- Nothing is pasted if there has been no CLIP, or it says there is nothing, or only
  something on the Mac that is no longer there; if the text is too large, not
  UTF-8 or gone; if a newer CLIP has come since; if it takes more than a second;
  or if the window, the turn, the permission or the connection has gone. What was
  held gets RESULT 4, and there is a NOTICE. Keys and buttons that went down before
  are let go of as always.
- The text replaces what was on the pasteboard, and that is not put back. The
  switch at the Mac says so. (There is no way to put back everything that may be
  there.)
- Other programs can write to the pasteboard at any moment. The host checks its
  `changeCount` right before the keys go in and gives up if it is not its own. The
  time between that and the app reading it cannot be closed.

**Copying on the Mac.** ⌘C or ⌘X from qoo is what asks for it. What somebody
copies at the Mac is not told, nor what an app puts there by itself, as far as the
host can see the difference.

- The first change of the pasteboard within a second after that key went in, in
  the same turn, is taken for its copy.
- Copying to qoo is on: if it has plain text, the host keeps that, as the
  pasteboard may be another's a moment later, and sends `what` 1.
- `what` is 2, and the host does not read it, if copying to qoo is off, if there is
  no plain text, or if it is marked as concealed or transient
  (`org.nspasteboard.ConcealedType`, `…TransientType`: password managers do). Not
  every program marks its secrets.
- macOS does not say which program wrote it. If another one writes in just that
  second, that can be taken for the copy. With copying to qoo on, its text can get
  to qoo. With pasting only, no text does, but ⌘V in a Mac app can paste it there,
  where whoever looks at that window in qoo sees it. The switches at the Mac say so.
- The switch for pasting also says that qoo then learns that something was copied,
  and that this takes the place of what the cursor had copied before.
- What the host itself has put there is not a copy.

### Alive

| Kind | Body |
|---|---|
| `0x150` PING | `u64` any number, once a second |
| `0x050` PONG | the same number |

The first PONG comes after the list of apps that follows HELLO: it tells the
viewer that the list is complete. The list may be empty. A host that lets
somebody at the Mac choose what is shown asks them at the first SHOW, answers
PINGs meanwhile, and names the app when it is chosen.

Eight seconds without a PONG, or without a PING, and the other side is gone.

## Not in version 1

- On the clipboard: pictures, styled text and files.
- The Mac's menu bar (its shortcuts work), sound, files and dragging between
  apps, input methods, 4:4:4 colour. Each has room in the wire.

## Testing

- `tests/wire.txt` has an example of every message in hex, with what it means,
  and messages that have to be refused. `tests/wire-examples.py` writes it from
  the text above. Both sides test against the same file.
- `viewer/wire-test.c` and `viewer/keys-test.c` test those two on their own.
- `tests/fakemac.py` is a pretend Mac: it draws windows, speaks the wire, writes
  down what it is told and fails the test if the viewer breaks the agreement.
- `tests/videotoolbox.txt` has pictures from a real Mac's encoder. The viewer's tests run against it in the usual
  headless qoo, with no Mac anywhere.
- Both readers of the wire are fed broken and random messages.
- The host has windows of its own to be tested on, and is never tested on
  somebody's open work.
