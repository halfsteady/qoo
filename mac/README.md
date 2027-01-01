# Mac apps inside qoo (alpha)

Mac windows are off by default. The app runs on the Mac and sends video to a
Wayland window in qoo. The protocol may change. Sharing needs macOS 15.2 or
later and a graphical login. Start with [one disposable window](host/first-try.md)
after [enabling browser pairing](#connecting-a-mac-from-the-browsers-page-a-trial).

| What has been tried | Coverage |
|---|---|
| Windows, menus, dialogs, resize, full screen, dragging and focus per cursor | Simulated Mac |
| Listing and launching apps, icons, one connection, waiting and reconnecting | Simulated Mac |
| Viewing a chosen window or all windows of a shared app | Real Mac over SSH |
| Browser pairing | Tested with simulated windows. Typing and clicking through pairing have not been tried on a real Mac |
| [Typing and clicking](host/README.md#optional-textedit-input-under-review) | *Let qoo type and click* is experimental and limited to background TextEdit documents in *My apps*. *One window* is view only |
| [The Mac around a virtual machine](#the-mac-that-this-machine-runs-on): setting up, pictures, clicks, keys | Simulated Mac, in a virtual machine with a real ssh |
| [Going over to the real window](#using-a-window-on-the-mac-itself) on the Mac around a virtual machine | Simulated Mac. Not tried on a real Mac |
| Two cursors in two apps on one Mac login | Open question (see Turns below) |
| [Clipboard](#the-clipboard) | Viewer paste tested with a simulated Mac |
| App-drawn pointers, sound, Mac menu bar, files and dragging between apps | Future work |

To build and test the Linux half: `./dev image`, then `./dev mac test`.

### Setting it up

For SSH, enable *Remote Login* in *System Settings → General → Sharing* on the Mac.

1. On the Mac, `make -C mac/host install` puts **Qoo Mac Host** in `~/Applications`.
2. On Linux, run `./dev mac bundle`, then `./dev mac setup NAME USER@ADDRESS`.
   Choose a short name for this Mac. Compare the key with the one on the Mac
   and put the printed line in `~/.ssh/authorized_keys` there to allow that key
   to run only the SSH relay.
3. In **Qoo Mac Host**, use **Add Apps…** and switch on the apps to share.
   Choose **Qoo → More → Share My Apps via SSH…**.
4. Open **Apps → Mac windows** on the intended qoo desktop. The viewer waits
   up to ten minutes if opened first. Shared apps then appear in Apps.

How to get to the Mac is kept in `~/.config/qoo/mac.ssh`, in the way ssh writes such
things down, with the key of the Mac beside it. ssh reads that in place of
`~/.ssh/config`, which stays as it is. `qoo-mac --no-launcher NAME` takes everything
out of the menu again.

### The Mac that this machine runs on

For a qoo in a virtual machine (UTM) that is to show the windows of the Mac around it. At
the Mac, install and open **Qoo Mac Host** and enable *Remote Login*. Then, in a terminal
in qoo:

    sh ~/qoo/mac/this-mac.sh

It asks for your user name at the Mac, shows the Mac's key for you to compare, and has ssh
ask for your password there once, to put the line of step 2 in its place. Every other line
in that file stays as it is. If there is no `qoo-mac` yet it is built on this machine
(`mac/build-here.sh`, with three more packages of Ubuntu's). Steps 3 and 4 are as above. It
can be run again at any time, and asks for the password only if that line is missing or
starts nothing. To put the line there yourself, leave the password empty: it says which one.
*Mac windows* is in Apps once the line is there.

It finds the Mac by the name `_gateway`: in UTM's *Shared Network* and *Emulated VLAN* that
is the Mac, whatever its address is today. With *Bridged*, say where the Mac is:
`this-mac.sh USER@ADDRESS`.

The real windows stay open on the Mac. Do not minimize them there: of a minimized window
macOS makes no picture. Do not put the virtual machine into macOS's own full screen: all
other windows are on another Space then, where the host passes on no clicks or keys. Whether
there are new pictures of a window while the virtual machine's window covers it, or while it
is on another Space, has not been measured yet. Browsers and apps made like them are known to
stop drawing when they are covered.

### Using a window on the Mac itself

Where qoo runs in a virtual machine on that very Mac, a picture of a Mac window can have a
button, **Use on this Mac**. It has the Mac bring the real window to the front, and from
then on you use it there, with the Mac's own keyboard and mouse. This has not been tried on
a real Mac or in UTM yet, and needs a host that can do it.

**It is for a virtual machine whose programs you trust.** qoo sees which device a click or a
key comes from, and takes only those of the virtual machine's own window for yours. So
nobody in a browser or on a screen of their own can do this, no agent, and nothing at the
control socket. But a program that runs as the same person as qoo and means to cheat can do
more than that: call itself `qoo-mac`, say. The name of that program, its mount namespace and
the six digits below do not prove that one request is yours. Where that is not good enough,
leave it off; and the Mac must not bring windows to the front by itself ("automatic focus")
for any other machine.

It is off on both sides until somebody switches it on. In qoo that is *Settings → General →
Use windows on this Mac*, for an admin at that Mac, and it holds until qoo ends. **Each time
qoo starts it is off again.** qoo saves it nowhere, and does not go by a `mac_handoff = on` in
its settings, in your config file or in the environment (`QOO_MAC_HANDOFF`): any program could
have put that there. A line in qoo's log says so.

Switching it on takes the mouse or the keyboard of the virtual machine's window, from opening
Settings to that row. With `qoo-spice` running only the keyboard will do: press *Super+,*
(*Cmd+,* with a Mac's shortcuts), go down to the row with the arrow keys, and press *Return*.
Off is always possible, also with `qooctl set mac_handoff off`.

- **With the mouse**, click the button. This works while the pointer is the virtual
  machine's own. With `qoo-spice` running it comes by way of that program, and qoo does not
  take it for a mouse at the Mac. (So it is with QEMU's SPICE viewer. In UTM nobody has looked
  yet, with or without clipboard sharing.)
- **With the keyboard**, press *Super+U* in that window, let go of it, and press *Return*.
  This works either way. With a Mac's shortcuts it is *Ctrl+Cmd+U* for now: whether UTM lets
  that through has not been tried. *Settings → Mouse and keyboard → Try your keys and mouse…*
  in qoo shows whether it arrives.

The button has to be in sight, with the keyboard all of it. Anything else that you do before
it is done calls it off: another key, a key that is still held, the wheel, the mouse that goes
elsewhere, *Escape* or six seconds. So does what comes to lie over the button, and a window or
screen that changes.

While the window is in use there, its picture in qoo is dark and says *In use on the Mac*.
Nothing you type or click in qoo goes to it. **To come back to qoo**, click in the
virtual machine's window, or choose UTM with the Mac's app switcher (*Cmd+Tab*) if the
real window covers it. Then click or type in the picture again: qoo does not take that up
by itself.

Before the first time, the Mac has to know which of its windows is this qoo. You choose it
there, and both show a number of six digits for a minute at most. Say yes at the Mac only if
it is the same. qoo shows that number on this machine's own screen only, never in a
browser, a screenshot or a shared screen. While anybody takes pictures of the screen, it says so
in place of the number. It cannot hide the number from what takes pictures on the Mac itself.

### Connecting a Mac from the browser's page (a trial)

The Mac connects to qoo over HTTPS without SSH. Enabling this publishes
the machine's certificate name. See [signing in and HTTPS](../README.md#5-everybody-with-a-screen-of-their-own).

1. On Linux, to offer a download, sign in to `gh` and run `sh mac/get-app.sh`.
   It fetches the matching Apple silicon build from the [Mac app workflow](../.github/workflows/mac-app.yml)
   and verifies its checksum. Run `./dev mac bundle` with or without a download,
   then `qoo-share --door --tailnet --macs`. To keep this choice, add `macs`
   to `~/.config/qoo/share`.
2. On the Mac, open the HTTPS site as the machine owner. Choose **Connect a Mac**
   and follow the page. It offers **Download for Mac** or a local build command.
   Until it is signed (see below), macOS may ask for permission again after updates.
3. Choose **Approve** only if the site, Mac name and six digits match.
   See [pairing and sharing](host/README.md#pairing-and-sharing-over-https)
   for the Mac controls.

**Signing it.** GitHub's build has an ad hoc signature. A Mac asks before it opens that
for the first time (**System Settings → Privacy & Security → Open Anyway**), and wants its
permissions given again after each new version. A Developer ID ends both. On the Mac whose
keychain has that certificate, and what `xcrun notarytool store-credentials qoo` has put
there, `sh mac/sign-app.sh` signs the app that GitHub built on main, has Apple check it,
and leaves it as a draft among the releases on GitHub. From then on `get-app.sh` takes
that one. macOS asks before the key is used: choose *Allow*, not *Always Allow*, and
nothing is signed without you.

[door.md](door.md) describes the pairing protocol. Outside the container,
`qoo-share` starts a second `qoo-door --gate SOCKET --macs /absolute/path/to/qoo-mac`
as the user running qoo. It shares the viewer's runtime, settings and data
directories. `qoo-gate` passes it Mac requests and the caller's identity.
Only one door at a time can use the private `macs.json` beside qoo's settings.
It holds IDs, names, owner IDs and credential hashes.

Approval adds **Mac windows** in Apps with the short ID and name. Only the owner
can manage pairings. The launcher entry uses ordinary desktop permissions.
People on that desktop may see what you share. **Remove** disconnects the Mac
and removes its entries, leaving SSH entries and `mac.ssh` alone.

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

```text
qoo (Linux)                                      macOS, someone's login
┌──────────────────────────────┐                ┌─────────────────────────────┐
│ window ◄─ connection, Safari │                │ mac host (an app)           │
│ window ◄─ connection, Notes  │ ◄── pictures ──│  windows, capture, encoder  │
│            └── qoo-mac ──────┼── one stream ──┼─►turns, input, clipboard    │
└──────────────────────────────┘    keys ──►    └─────────────────────────────┘
```

- **`viewer/`** is `qoo-mac`, a Wayland client in C. It can use qoo's
  [hands protocol](../protocol/qoo-hands-v1.xml) to identify cursors.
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

This section describes the design. See the [coverage table](#mac-apps-inside-qoo-alpha)
for what has been tried.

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
is what the Mac app gets. Who has [a Mac's shortcuts](../README.md#a-macs-shortcuts) in qoo
has ⌘, ⌥ and ⌃ where they are on a Mac, and the app hears of them as they are. What is a
shortcut of qoo's own (⌘Space, ⌘Tab, ⌘Q) stays that. For everybody else, and for what a
program types, ⌘ is a setting (`--command alt | super | ctrl`), because qoo's own shortcuts
and ⌘ want the same key on many keyboards.

**As sharp as the screen.** The viewer asks for as many pixels for each point as the screen
has where the window is, and again when that changes. `--scale N` asks for N everywhere,
for a slow line or a machine with little to spare.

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
that closes its line normally (1000) without a BYE counts as stopped too.
Lock or sleep ends sharing on the Mac. The viewer can retain grey windows.
Start sharing again on the Mac. For **One window**, choose the window again.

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
  minor version can add fields there. (Not so for the four messages of
  [going over to the Mac](#going-over-to-the-mac).)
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
| `0x001` HELLO | `u32 magic` "QMAC", `u16 major` 1, `u16 minor` 0, `str` program and version, `u32 features` (left out: 0). Bit 0: [going over to the Mac](#going-over-to-the-mac) |
| `0x101` HELLO | the same, then `f32 width, height` of the qoo screen (0, 0 = not known, as it is so far), `f32 scale` pixels per point, `u8 n`, `n × u8 codec` it can show (1 = H.264), `u32 features` (left out: 0) |
| `0x002`, `0x102` BYE | the last message; nothing after it is read. `u8 reason`, `str text`. 0 done (somebody chose Stop Sharing), 1 wrong version, 2 bad message, 3 not now: nothing is shared, another viewer is connected, or the Mac was locked and somebody has to start again there, 4 replaced by another viewer. After 3, and after a stream that just ends, a viewer that was connected before tries again; after the others it does not |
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
| `0x8021` HANDOFF_STATE | window | `u8 state`, `u32 sequence`: see [Going over to the Mac](#going-over-to-the-mac) |
| `0x8022` MATCH | 0 | `u32 generation`, `u8 show`, and 6 digits if that is 1: see the same |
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

### Going over to the Mac

For a viewer whose screen is a window of the very Mac that the host is on: somebody there
goes on in the real window. Each side says with bit 0 of `features` that it can do this. If
either does not, none of these messages is sent, and everything is as without them. The
viewer leaves the bit out when its qoo has nothing of the kind. All four kinds have the top
bit set, and a side looks for the ones it knows before it skips those it does not.

These four are **exactly as long as the table says**, unlike all others: bytes left over at
the end, also after a MATCH that clears, are as wrong as missing ones, and end the
connection. Nothing of such a message is done, nor does it count as input. To make one of
them longer takes another bit in `features`.

| Kind | id | Body |
|---|---|---|
| `0x8126` PLACE | window | `u32 revision`, `u8 valid`; if that is 1 also `u32 output`, `u32 geometry`, `f32 x, y, width, height`, `f32` width and height of the output, `f32 scale` of the output: 41 bytes, or 5 |
| `0x8136` HANDOFF | window | `u32 cursor`, `u8 who` (always 1), `u32 sequence`, `u32 revision`, `u32 geometry`, `u32 number`, `f32 x, y`: 29 bytes |
| `0x8021` HANDOFF_STATE | window | `u8 state` 0 not possible, 1 possible, 2 asked for, 3 in use at the Mac; `u32 sequence` of the HANDOFF it comes from, or 0: 5 bytes |
| `0x8022` MATCH | 0 | `u32 generation`, `u8 show`; if that is 1 also six ASCII digits: 11 bytes, or 5 |

- **PLACE** says where the picture of that window is on the viewer's screen, in that screen's
  logical points from its top left corner. It is the picture that is displayed, with the title
  bar the Mac drew, and nothing of what qoo draws around it. `revision` is counted
  for each window, from 1. It is valid only while qoo is certain: one screen, not turned or zoomed, and
  all of the picture on it, at rest. And it has been displayed there since it came to rest, or
  since the Mac was unlocked. That another window of qoo lies over it later does not make
  it invalid: it says where the picture is, not what can be seen of it. It is
  said again when something about it changes, and once more just before a HANDOFF, never
  for each picture. PLACE moves and raises nothing.
- **HANDOFF** is a completed press of the button by whoever is at that Mac. `number` is the
  last picture of it that was displayed, not one that was only decoded. `x, y` are as in
  BUTTON; for the keyboard they are the middle of the button, which can be half a point. They
  are inside of the picture, and say nothing about the Mac's own pointer. The click is not sent as
  BUTTON as well, nor the key as KEY. `who` proves nothing; qoo has seen to it that it is so.
- It gets **one RESULT**: 0 the window is in front at the Mac, 1 no turn for it, 2 the
  picture or the place was old, 3 this window cannot, 4 called off. The viewer waits as
  long as that takes, and has a line of its own to say for each from 1 to 4.
- **HANDOFF_STATE** 1 does not depend on whether the window takes input from qoo. From its
  HANDOFF on, and while the state is 2 or 3, the viewer sends no input for that window: it has let go of
  all that was held, and throws away what comes. Nothing is sent later. When the state is
  0 or 1 again, input begins with the next fresh key or press.
- A state with a sequence counts only for **the one request there is**. It and the RESULT may
  come in either order. After a 3 that request can still get 1 or 0, after a 1 only 0. A state
  for any other sequence is ignored, and so are a 2 and a 3 without one. A 0 without a sequence
  counts at any time: nothing is waited for then, and no state or RESULT that comes later for
  that request changes anything. A 1 without a sequence is ignored while a request has had no
  answer at all: it was said before the host knew of that.
- **MATCH** has the viewer show six digits on that screen, also while no window is open. The
  Mac shows the same, and somebody there compares them. Generations go up from 1. One that was cleared, replaced or is
  older than 60 seconds is not shown again, and clearing an old one leaves a newer one. There is no answer. The viewer shows them only
  where nobody else can see them, and keeps them nowhere.
- From a MATCH with digits until it is cleared, or its time is over, states are 0: a new number
  ends all that was offered or asked for before, and a 1 that comes meanwhile is ignored.
- When the Mac is locked or the connection ends, all of this is over: states are 0, and places
  and the digits are gone. After a lock the host says 1 anew, and the viewer a place, once it has
  displayed a picture that is of after it. With a new connection revisions and generations
  start anew, too.

qoo tells the viewer where its windows are and who pressed the button by `qoo_handoff_manager_v1`
in `protocol/qoo-hands-v1.xml`. qoo gives that to `qoo-mac` and to no other program.

### The clipboard

*Proposed. The viewer implements the paste request. The Mac host has no
clipboard support yet.*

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
- The Mac's menu bar, sound, files and dragging between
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
