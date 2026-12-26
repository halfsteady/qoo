# qoo

A Wayland compositor (window manager) in which **every cursor has its own
focus**. Several mice and keyboards — or programs — each drive their own
cursor, and what one of them clicks or types never disturbs the others.

![Two cursors at work: one in its launcher, one typing in a terminal](docs/desktop.png)

*Cursor 1 (blue) is searching its launcher while a scripted agent (orange)
types in its own terminal. Window frames and panel buttons take the colour of
the cursor focused on them.*

## Try it

Everything is built in a container, and the demo runs in one: for that the machine
needs only Docker.

    ./dev image        # once, and after an update: build the container image
    ./dev demo         # a desktop to play with (1 below); ./dev demo stop ends it

**To have it for yourself**, on a Linux machine that runs Docker, Python and
Tailscale, from your other devices:

    ./dev image
    ./dev host

1. Open the printed link (by default `http://<this-machine>:6082/`) on another device
   that is signed in to your Tailscale as you: a laptop, a phone. (On the machine itself, use a
   VNC viewer at `localhost:5902`: who comes from there cannot be told apart.)
2. You are an admin. Choose a screen of your own, or the main one. The windows are the
   same on both: each screen looks at them for itself.
3. Give the link to somebody on your tailnet, and *Let Alex in?* is asked on the main
   screen. Until you answer they wait. What each may do is in **Qooers**, behind *Admin*
   in the bar, and *Invite…* there has the link.
4. `./dev host stop` ends it. That closes the apps, and so does `./dev host` typed again:
   save your work first.

qoo runs on this machine. The launcher offers local apps and some that run in
a container. Both can see your real files. More about it is under 2 and 5.

    ./dev test         # end-to-end tests, headless

To share the end-to-end tests among isolated containers, see
[tests/parts.py](tests/parts.py). Each takes the next test as it finishes.

### 1. From another computer (browser or VNC)

    ./dev demo

then open `http://<this-machine>:6080/vnc.html?autoconnect=1&resize=scale`
(or point a VNC viewer at `<this-machine>:5900`).

**Every browser tab or viewer that connects gets its own cursor.** Open the
link twice — or once on a laptop and once on a phone or tablet — and each one
has its own pointer and its own keyboard focus. It listens only on localhost
and the machine's Tailscale address, with no password.

Click **Apps** in the panel, or right-click the desktop, to open your
launcher. Shortcuts use Alt in the demo. In a browser on a Mac that means the
**left ⌘ key** (the viewer maps it to Alt), and macOS keeps ⌘Q, ⌘Tab and
⌘Space for itself, so there the mouse is the dependable way to do everything.

One computer has one physical pointer, so two tabs on the same Mac take turns.
To see two cursors working *simultaneously*, use a second device, or:

    ./dev agent        # a scripted cursor opens its launcher, starts a terminal, types for a minute

and click and type with your own cursor while it works.

macOS's built-in Screen Sharing refuses password-less VNC servers; use the
browser link, or TigerVNC.

`./dev demo 2` runs it with two screens side by side, each on its own
address (the second on ports 6081 and 5901). Open one in each of two browser
windows and you have two monitors: each has its own desktops, and a viewer's
cursor lives on the screen it is looking at.

### 2. On this machine's own screen, with real mice and keyboards

    ./dev bundle       # once: collect qoo and its libraries into ./dist
    ./dev hw           # take over the screen

Log in on the machine's own text console and keep that console on screen.
qoo uses `loginctl` and logind to borrow the display and input devices from
that login, without root. Quit with `Mod+Shift+E` on the attached keyboard
or Ctrl+C in the terminal that started qoo.

To load a new bundle without logging out, open **Quit qoo** in the launcher
and choose **Restart qoo**, or run `qooctl quit restart`. This closes everyone's
windows. Save your work first. Restart is available with `./dev hw` and
`scripts/qoo-at-login` while the screen is unlocked. With the login script,
the browser page can reconnect after checking access again. If startup fails,
the script shows the log and returns to the console.

The compositor and the terminal find their bundled libraries themselves.
The standard bundle still uses the host's glibc, PAM and systemd libraries.
The launcher adds the bundle to the program and app search paths and sets
the font configuration. It lists local apps with a `.desktop` file, plus the dev container's
file manager, text editor, image viewer and calculator. Those run from the
container (`qoo-app thunar`) with your home directory mounted, so they show
your real files and keep their settings in your real `~/.config`. Their
notifications reach the desktop too, though without a cursor's colour: the
container hides which program sent them.
`./dev hw --headless` runs the same bundle with no screen, for checking it.

No screen free, or you are somewhere else? `./dev host` runs that bundle on
the machine with no screen at all and serves it to a browser (port 6082)
or a VNC viewer (5902), the way the demo is served. You get the same mix
of local and container apps as on the machine's own screen, with access to
your real files. The default browser address is `http://<this-machine>:6082/`.
Everybody has **a screen of their own**, or, as an admin, joins the main one (see 5 below). It listens on
the machine's Tailscale address, and Tailscale says who somebody is: you come
in as an admin, and anybody else is asked about on the main screen first.
Whoever you let in may do everything until you say otherwise, which includes a
terminal as you. `./dev host stop` ends it. Typed again, `./dev host` starts a new
one, and what was open in the old one closes. It looks first whether all is there
that the new one takes (Docker and its image, Tailscale, the ports): if not, it
says so and leaves the old one running. After an update of qoo, `./dev image`
comes before it. (`QOO_HOST_SIGNIN=off ./dev host` does
without a sign-in: then anyone on your tailnet has all of that, by the VNC port
too. With one, that port is for this machine only.)

Only one monitor, and you want a second screen, or someone else wants to
work beside you? From a terminal inside qoo:

    qoo-share                 # adds a virtual screen and prints its address
    qoo-share --tailnet       # ...reachable from your other machines too
    qoo-share --door HDMI-A-1 # everybody with a screen of their own (see 5 below)
    qoo-share --door --tailnet HDMI-A-1 # ...who sign in through Tailscale
    qoo-share stop

The virtual screen sits to the right of the real one. Open the address in a
browser on another computer: that viewer gets its own cursor, which stays on
that screen, with that screen's own desktops. (No password; without
`--tailnet` only this machine can connect, e.g. through an SSH tunnel.)

Plug in two mice and two keyboards:

- each mouse gets its own cursor the first time it moves;
- each keyboard joins a cursor the first time it types — the cursor whose
  mouse moved most recently and has no keyboard yet. **Wiggle your mouse, then
  type**, and the two are paired.

If a pairing comes out crossed, `Super+2` on a keyboard sends that keyboard to
cursor 2 (see below).

### 3. From a script or an agent

    ./dev ctl cursor-new agent      # → {"cursor": {"id": 2, ...}}
    ./dev ctl spawn 2 foot          # its window opens focused for cursor 2 only
    ./dev ctl type 2 'echo hi\n'
    ./dev ctl move 2 400 300
    ./dev ctl button 2 left

    ./dev ctl shot cursor 2 look.png    # what is on the screen cursor 2 is at

`./dev ctl help` lists everything. `./dev ctl` talks to the running demo;
`tools/qooctl` is the same tool for any qoo (it finds `$QOO_SOCKET`).

### 4. Lending a cursor to an agent

The control socket can do anything, so it is not what you hand to a program
you only half trust. Lend it a cursor instead:

    qooctl share new claude      # → {"share": {"id": 1, "cursor": 3, "token": "9f2c…"}}

A connection that starts with `as <token>` (or `QOO_SHARE=<token> qooctl …`)
**is that cursor and nothing else**. It can move, click, type, start
programs, handle windows, switch desktops, and ask for pictures of the
screen (`shot`, returned in the reply). It cannot act as another cursor,
make or remove cursors, change screens, lock or quit qoo (not by a command
and not with the keys for it), write files through `shot`, or see or end
shares. While the screen is locked it can do nothing but ask about itself (`me`).

A program looks, thinks, then acts, and the desktop may have changed in
between. So a picture comes with a `frame` name for the arrangement it
shows, and `me` gives a `focus_ref` for where the cursor's keys go. Put
either in front of an action, `guard frame=… focus=… type 3 hello`, and it
is refused (`"code": "stale_ref"`) if a window, launcher or notification
has moved since the picture, or if its keys now go somewhere else, say
because its window closed. What happens on another desktop does not count,
nor does a bar that has changed, unless the click is in it. (What is in an
app's window is not part of that, and its own menus and tooltips are not. What
its own launcher or a menu of qoo's says is, for a click in that.) A
picture is good for the screen that it is of. The answer says what to look at
again: `"about": "frame"`, `"bar"`, `"focus"`, `"launch"` (see below), or
`"share"`: all of it, as what this share may see or do was changed. `me`
says where keys go as well: `"keys_to"` a `window` (the one in `focus`), the
`launcher`, a `panel` of some other program, or `nothing`.
Every refusal carries a `code`: `denied`, `paused`, `ended`, `locked`,
`away`, `stale_ref` or `busy` (somebody's launcher or menu is in the way
just now), and says whether anything had been done: `"dispatched": false`
when it was refused at the outset, `true` for a drag that was stopped half
way, or a click that was not made because the bar came out as the pointer got
there (look again before doing anything else). A double click ends with its first
press if that put away what was there, say a row of the launcher: `"pressed": 1`
says so. A text stops where its keys
would go somewhere else, say after a Return in the launcher: `"typed"` is
how many characters of it were typed. Pausing a share, keeping it to a screen, or closing a
desktop to it puts everything it saw before out of date as well. A picture
that is still being made or sent at that moment, or when the share ends or
the screen is locked, stops there: the answer says `"ok": false` and why.
Throw away what there is of a `png` in it: it was sent before that moment,
and is not a whole picture. Another answer that is under way then ends with
the connection, and so does one of which nothing is read for ten seconds.

A program that was started may take a while to open its window, may never open
one, or may have been running all along. So when a share starts something, with
`spawn` or from its launcher (by a key, a click or a Return in a text), the
answer has a name for it: `"launch": "L…", "state": "started"`. Read it also
when a text was cut short by that (`"ok": false, "dispatched": true`). Then ask
once, without a `guard`: `launched 3 L…` waits for its window and says which one
it is, `"state": "matched", "window": 41`, or after ten seconds `"unconfirmed"`.

- `matched` is said of a window that carries the token of that launch
  (xdg-activation), and that this share may see. It does not say that the window
  is ready, still open, or where the keys go: look again (`windows`, `me`,
  `shot`) before you type.
- `unconfirmed` means that qoo knows of no such window. The app may be there all
  the same, as not every app passes its token on. Look, and do not start it again
  because of this.
- The connection that asks waits for the answer, and does nothing else until
  then. Another connection with the same share can go on.
- The answer is given once. After that, thirty seconds after the start, and once
  the share was paused or changed or the screen was locked, the name is
  `stale_ref`.
- With sixteen that it has not asked about, the next is started all the same,
  with `"launch": null, "tracking": "unavailable"`. What the person at the desk
  starts has no name either.

An agent that may act, with a cursor of its own, has a clipboard of its own, for text.
`clip 3 set hello` puts text there, for cursor 3; pasting it in an app is a key press like
any other. A longer one goes in pieces on one connection: `clip 3 more TEXT` as often as
needed, then `clip 3 set LAST`, which is what puts it there. An empty `set` clears it.
Escapes are those of `type`; one command is less than 16 KiB, and all of it at most 1 MiB.
If a piece is refused, start again.

`clip 3` gives, in `text`, what is there: what the agent has put there itself, or what it
has just copied in an app, as long as it may use every window of that app. For anything
else the answer is the same as for nothing: what a person copied, or an app by itself, or
from a window that is closed or no longer open to the agent. It can take 15 seconds, if
the app is slow. If the share changes or the screen is locked meanwhile, it ends, even in
the middle of an answer. Who may only look, or has been lent a person's own cursor, has no
part in this. How often an agent did it is in the menu of its name, for an admin; what the
text was is written down nowhere.

An agent that may not do something with a window can ask for it, instead of sending its
person elsewhere to change that: `ask-window 41 use To fill in the address`. Whoever is at
the main screen, and may decide that, is asked on the desktop, with what the window is
called, what the agent could do then, and what it says for itself (at most 120 bytes).

- It asks to `see` it, to `use` it (to click and type in it as well; also if it says
  nothing), or for `all` of it (to move, resize and close it as well); or for some of that,
  as in `see+move`. What it may do already stays. It can be any window
  that `windows` tells it of, also one that is only a box there. An agent that only watches
  can ask to see one, and no more.
- The answer is a name for the question, at once: `"request": "W…", "state": "pending"`.
  `window-answer W…` waits for what is said and says so once: `"state": "allowed"` or
  `"refused"`. It is kept for a minute.
- A yes is for that window as it is open now, and until the share ends; dialogs of it are
  windows of their own. It can be changed in the window's menu, like everything that was
  said of it there.
- No answer is a no. After one, that window cannot be asked for again for a minute
  (`busy`), and after three of them no window can. It is `busy` too while the person is
  being asked something else.
- If the share is paused, the screen is locked or the window closes, the question goes, and
  nothing is allowed by it.

To know what came of a click there need not be a picture. With `after MS` before a
command that does something (and after a `guard`, if there is one), the answer also says
what is different when that has come to rest, or when so many milliseconds are over,
2000 at most:

    guard focus=K… after 800 click 3 420 180
    {"ok": true, "x": 420, "y": 180, "after": {"state": "changed", "ms": 124,
     "appeared": [{"id": 17, "title": "Open File", "app_id": "…"}],
     "focus": 17, "keys_to": "window", "focus_ref": "K…"}}

- `appeared`, `hidden` (put away, or on another desktop now) and `gone` are the windows
  on the desktop the cursor is on; `titles` is what the window it types in is called now;
  `focus`, `keys_to` and `focus_ref` are as in `me`, where they are others than before.
  (A `focus_ref` can be there with nothing else: the keys went elsewhere, and are back,
  and the one from before is of no use any more.) If the cursor is on another desktop
  now, there are only its `output` and `desktop`: there all is to be looked at. What is
  the same is left out, and `"state": "unchanged"` is said if all of it is.
- A window that an app takes away and shows again is another one, as it is for
  `launched`: it is among the `gone` and the `appeared`, by the same number.
- It compares, and does not say why. Something can have appeared for another reason, and
  `unchanged` does not mean that a click came to nothing, or that nothing is about to:
  what changes inside a window is not part of it. So do not do it again because of this.
- It is told of nothing here that `windows` and `me` would not tell it, and what it is
  not told of does not make the answer come sooner. `"state": "unknown"`: the share was
  paused or changed in the meantime, or the screen was locked.
- It waits for something that stays: what came and went again in the meantime is not in
  it. That a click takes the keys to the window it is in, or a Return in the launcher
  gives them back, is told, and it goes on waiting for what comes of that.
- With `after 0` there is one look, and no waiting. What was refused or cut short is
  answered at once, without an `after`.

A lent cursor is **on a desktop of its own choosing**: the one it was lent
on, until it goes to another with `desktop` (or by focusing a window that
is elsewhere). That moves the cursor and nothing else. Your screen is never
turned for it, and when you turn the screen to another desktop it does not
follow you: the desktop it is on is **kept going out of sight**, at the size
of its screen, and the program goes on clicking and typing there. Its
pictures (`shot cursor`, `shot window`, `shot screen`) are of that desktop,
with its own panel, pointer and name; `windows` says `"visible"` as the
program sees it, and `me` says `"here": false, "live": true` while nobody
is looking. Turn the screen to that desktop and there it is, mid-sentence.
`desktops` lists the ones being kept going as `"background"`. (A person's
own cursor that is shared with a program is still a person's: it is where
its person is, and if it is left behind on a desktop that is put away, its
requests are refused with the code `away` until that desktop shows again.)

Going somewhere and acting there can be one step, so that nothing moves in
between and no button is left held if the program is stopped half way:
`click 3 X Y [left|right|middle [COUNT]]`, `drag 3 X Y TO_X TO_Y` and
`scroll-at 3 X Y DOWN [RIGHT]`.

A program acting for you (a bridge to an agent service, say) need not decide
by itself that a cursor may be lent. `qooctl share ask NAME` puts the
question on the desktop as a notification with two buttons, *Allow* and
*Refuse*; leaving it alone refuses as well. Only a person's click on *Allow*
counts: not a lent cursor's, nor one in the first half second, which may have
been meant for what was there before. The question lasts only as long as the program that
asked is still connected. `qooctl share ask-view NAME` asks for less: to
**watch only**. Such a share gets pictures, and is told which windows, desktops and
screens there are; qoo refuses it everything else. A program that sends `bind` on its
connection ties the share to it: if the program dies, the share ends and
its cursor goes.

**A desktop as somebody else sees it**: an *audience* is one more picture of a
desktop, for somebody who may not see all of it. For them each window is
`hidden` (it is, until you say otherwise), a `box` in its place that says
nothing about what is in it, or `shown`. They look from where they like,
whatever the screen is showing.

    qooctl audience new HEADLESS-1 1 Robin      # desktop 1, for Robin → {"audience": {"id": 1, …
    qooctl audience 1 window 5 shown          # window 5; `others` is every other window
    qooctl audience 1 view fit                # or: home, or X Y ZOOM (the middle, how near)
    qooctl audience 1 see                     # what Robin is told is there
    qooctl shot audience 1 robin.png            # what Robin sees
    qooctl audiences ; qooctl audience 1 end

Once somebody looks at a desktop they are in the menu of each window on it
(right-click its title), with a row of what they may do with it: *See* it, or a
*Grey box* in its place, or neither. A window that is shown to somebody has *Seen by Robin* in
its title and an eye on its button in the bar. What they see of all the windows
you have not chosen for, also ones you open later, is on their page in **Qooers**
(in *Apps*), where *Show out* ends their view.

What is hidden leaves no trace in either. The bar, notifications and pointers
are not in it at all, and the frames are plain, so that they do not say who
is in which window. The menus of a shown window go with it; a dialog is a
window of its own, and like any that opens later is what you chose for all the
others: hidden, unless you said something else. (No more than its window is,
though, unless you say it of the dialog itself.) When a command is answered,
what it says is what there is to see. (A viewer on a slow line may still get
the picture from just before; see `new-strict` below.)

To watch it live, start a VNC server at its own `"socket"`: it finds one
screen there, and nothing else of qoo, and has to go when the audience ends.
No number and no socket is used twice. With `new-bound` in place of `new` an
audience ends with the connection that asked for it, so a program that looks
after them leaves none behind. `new-strict` is that, and whoever watches is
disconnected each time they are to see less, also when the screen is locked. The audience goes on, with what
you chose for it, and has another `"socket"` in `audiences`.

    WAYLAND_DISPLAY=/run/user/1000/qoo-wayland-0-audience-5f3a91c2-1-0 wayvnc -d 127.0.0.1 5910

qoo asks nobody who they are: whoever can open that socket is let in, so what
you put in front of it has to ask. And it does not keep out a program that runs
in the session, which can picture the screens for itself, so it is no
protection from somebody who can start one there. The program at the socket (the
VNC server, not whoever looks through it) can also tell from the numbers qoo
hands out how much is going on elsewhere, such as how many keys are pressed,
though not what.

**A guest who may do more than look.** Make the audience with `input=on`, and
start the VNC server without `-d`:

    qooctl audience new input=on HEADLESS-1 1 Robin   # → its "id" and "socket"
    qooctl audience 1 window 5 use                  # or, from its menu: *Type*

(`new-bound` and `new-strict` are for a program that stays connected: `qooctl`
leaves once it has its answer, and such an audience ends with that.)

There is then one more step for a window: Robin can *use* it, which is to click,
scroll and type in it and in its menus. It is not to move, resize or close it by
its frame, to bring it to the front, or to have it fill the screen, which the
app cannot do by itself either until somebody else has done something in it. You
say so of one window at a time; one that has just opened is never a guest's to
use, not even if it opened because of what they did. They see of it what you
chose for all the other windows, and that is nothing unless you said otherwise.
While somebody is connected they have a cursor with their name. Click its pill in
the bar to pause it, which it stays if they go and come again, and right-click
for *Show them out*. A window they may use has *Seen by Robin (may use it)* in its
title, also while they are paused: that takes nothing from what they may do, and
nothing they do is heard until it is over.

They click on what is in their own picture, wherever the screen is looking and
whatever lies on top there. The bar, the launcher, notifications, shortcuts, the
lock screen and what is hidden from them are out of their reach. When you take
something away they have let go of it: a button that was down is no click, and a
key does not go on. What you have copied is not theirs to paste, but for the last
thing below, and nothing they do keeps the screen from locking itself, not even
a film they start.

**To let somebody use an app is to let them use all of it.** qoo decides which
windows they are in, not what an app does there: in an editor they can open
your other files, in a browser go wherever you are signed in, and in a terminal
do all that you can. One that draws its own title bar has a close button there,
and that is the app's: they can press it. An app also remembers what was copied
in it, so what you copy in one window of it they can paste in another of the same
app. Give this to people you would let sit at that app.

The lent cursor is on the desktop like any other, with its name on its tag.
No mouse or keyboard is ever attached to a cursor made for a program.
In the panel its pill has a ring around the dot. **Click the pill to pause
it** (all it can ask then is how things stand with itself, until you click again), **middle-click
to end the loan**, right-click for a menu with both and the screen it is
kept to; `qooctl shares`, `share-pause`, `unshare` do the same.

***Lend to an agent…* in Qooers** (in *Apps*) does this without a
terminal, for Controlplaine. You add each Controlplaine **install** you use
once: type its address (and a name, or it takes the one the install gives
itself), or have qoo find the ones this machine's Controlplaine knows and pick
from those. The one on this machine is there to start with. Choose one, and it
is asked which tasks it has, there and then, with the one you lent to last
time marked. Pick a task, say what goes for this loan (what it may do, on
which desktops, how its programs run), and press *Lend*: that is the question
and the answer in one, and nothing more is asked. What you choose there is for
that loan; *Save as the usual permissions* makes it where the next one starts.
From the menu of a desktop, it is that desktop that is offered. A loan is to a
task, which means to every terminal in it. Each install has its own
connection, so there can be loans to several at once. The agent is then in the
list of qooers, with everybody else, and is ended there or from its pill. Until it
has come, or if it does not, the list says what its install says.

Behind the page is Controlplaine's bridge, `controlplaine-qoo`, which qoo
starts once per install (`-server`, `-name`, `-screen`, `-control` as
filled in, `QOO_SOCKET` in its environment) and keeps for as long as the
loan lasts; closing qoo ends them all. Another bridge that takes the same
arguments can stand in: `qooctl set agent.command my-bridge`. qoo itself
talks to a Controlplaine only when you press a button for it, with `curl`:
`GET /api/health` to ask an install who it is when you add it (one found
through this machine's Controlplaine must be who that Controlplaine says it
is, or it is not added), and `GET /api/federation/peers` of the one on
this machine to find the others. An address is `https://`, or `http://`
for this machine only.

**What it may do is what anybody may**, and is said in the same places: see
*Who may do what* below. As it comes, an agent may do everything; choose *Own
apps* for new agents (Qooers → *Somebody new*, or *It may* when you lend) and it works
in the windows it opens, and only looks at yours. Whatever it may do, some
things stay a person's: notifications for you, the bars and launchers of other
programs, qoo's settings, and what anybody may do. A window of its that fills
the screen does so on a desktop of its own, without turning yours to it.

A window it opens in an app of yours is its own as well. In an app that it
started, what you open from inside one of its windows is its; start that app
yourself, and the window you get is yours. When the two of you are in one app, a
window that opens goes to whoever has just clicked there or pressed a key such
as Enter or Ctrl+N. A window's title, or its button in the bar, says who started
it. If you lend your own cursor (`qooctl share 1 ...`) none of this applies:
whose click it is cannot be told.

To keep it from even seeing what is yours, **keep it to a desktop**:
right-click its pill in the panel and turn *See* off for the desktops it
should not use, or *Keep it to* the one it is on (`qooctl desktop-open
HEADLESS-1 2 3 off` keeps cursor 3 off desktop 2). It is then told nothing about the windows on
the others and cannot go there or send a window there; on the ones it may
use it works whether you are looking or not. Or **keep it to one screen**,
which need not be one you look at:

    qooctl output-add 1600x900                  # → {"name": "HEADLESS-2"}: a screen for it
    qooctl share new screen=HEADLESS-2 claude   # or: share ask screen=HEADLESS-2 claude

Its cursor then cannot leave that screen. It is told about that screen
only: the windows, desktops and panel there, and pictures of it and nothing
else. A window on another screen is not its to focus, close, move or look
at, even one that hangs over onto its own; it cannot send its own windows
away either. If someone takes a window of its to another screen, its keys
stop going there. `qooctl share-screen 1 NAME` puts a share that is already
running on a screen (`any` lets it go again), and the question that
`share ask` puts on the desktop says which screen it is asking for. When
the screen goes away, the shares kept to it end.

**What it starts runs as you.** Its programs have your files and the network,
like anything you start. They show their windows through a socket of that
agent's own, which is how qoo knows whose they are: through it they can take no
pictures of the screen, type nothing for others and put nothing over the
desktop. What you have copied reaches one when you paste there with the
keyboard, not by your clicking on it.

So a limit to some windows stops an agent from getting into the others by
accident. It is **not a wall** against one that means to: a program that runs as
you can find its way to your other windows, and to anything else that you can.
A terminal of yours that you open to an agent is the same: what it types there
runs as you. And any app is opened to it whole: its other files, and what you
last copied in that same app.

To shut in what it starts, choose *In a container* when you lend, or `qooctl
share new apart=on claude`. That runs in a container of its own, made when it first needs
one. In there are the apps of the `qoo-dev` image, a folder that is this loan's
(`qooctl shares` says where it is; it is kept, and `qooctl share new apart=on
folder=site claude` gives a loan one that you name and can give again), and the
socket. Your files are not in there, nor the control socket, nor any network:
with one it could reach whatever listens on this machine, a shared screen
included. It needs Docker and `./dev image`; where there is none, such an agent
starts nothing at all.

Ending a loan takes the agent's cursor away at once, and stops nothing it has
started. The windows it opened stay until you close them, and a program without
a window may go on running; its files stay where they are. Only a container
ends with all that is in it, soon after the last window from it has closed.

### 5. Everybody with a screen of their own

One address, and whoever opens it in a browser says what they are called and
has a screen: the same desktops and windows as everybody, with a bar of their
own. They go to another desktop, and nobody else's screen turns. On an infinite
one each looks from where they like, as near as they like. On the same desktop
they see each other's pointers and can work in the same windows. A click on somebody's
name in the bar goes to the desktop that they are on. It is a view of their own and
not a private one: what they do in a window is there for everybody who may see that
window. Or they choose
*Join the main screen* and have a cursor on that one, beside whoever is there.
(With a sign-in only whoever the machine belongs to can do that, and it says *Open the
admin screen*.)

`./dev host` serves it. By hand, from inside a session on a machine that has
wayvnc and noVNC:

    qoo-door                          # http://127.0.0.1:6100, for this machine only
    qoo-door --listen 192.0.2.7:6100  # `qoo-door --help` has the rest

On a phone or a tablet, *Type* at the bottom opens its keyboard for the window you
are in, and what you write arrives as it is, in any alphabet. (On the main screen:
only letters, digits and signs of an American keyboard.) While it is open there is a
row above it with the keys a phone does not have: *Esc*, *Tab*, the arrows, and *Ctrl*,
which goes with the next one you press.
The bar has two lists there: tap the name of the desktop for all of them, and the
name of the window for all windows on it, the ones opened last first. *More* beside
one, or **…** for the one you are in, is its menu, with *Close* and *Maximize*. What
is open, like *Apps* or a name you are typing, stays open when the phone is turned.

When you see the whole desktop on a phone, opening an app brings its new window
up close for you. Tap *Back* to see the desktop again.

*Fit*, in the corner of the bar, brings the window you are in up close: all of it if it
can be read like that, else as wide as the phone. *Back* returns to where you were, also
when the phone has been turned. Only your
view is another: the window stays as it is, for everybody who may see it. It is
before all others for you then, also when somebody puts
one over it. Go to another window and that one is fitted. Of one that is
higher than the screen then, press near the top or the bottom of what you see to get
to the rest. On a wider screen of your own it is in the window's menu.

A phone has two or three points where its browser counts one. The page says so
(`scale=3` as it comes in, `size 390x750@3` later), and the picture is made as sharp as
that, as long as it stays below six million points (`qoo-door --points`) and there
is the memory for it. By hand: `qooctl audience 1 size 390x750@3`.

A page that is reloaded, or a laptop that was shut for a moment, finds its
screen as it was. Who comes back later starts on the desktop they were on, and
the windows they had are still there: windows belong to the desktops. On the
own screens there is no overview of all desktops or map. Notifications from
apps appear in the corner. Tap the clock or choose *Notifications* in the
desktop list to catch up.

*Clipboard* at the bottom takes text from the device you are at to your clipboard in
qoo, and the other way, each time you say so: with one press where the page comes by
https and the browser allows it. Nothing is passed on by itself. *Type*
beside it is a field for any letter there is, whatever keyboard you have. Both are at
the main screen as well, for the cursor that is yours there.
Whoever comes back to the page, to another tab or with a phone from their pocket,
goes on where they were: the page asks first whether the line still holds and
whether they may still come in. Until it knows, nothing is typed or clicked. Keys
and buttons that were held when they left are let go.

You can have your screen open on a laptop and on a phone. The first one you look at
decides how big it is, and the other shows that as large as it can. Put that one away,
or go to another tab there, and it is the other one's turn. If only the picture stops
while you look at it, because the program that sends it has ended, the page fetches it
again by itself; if that happens twice in a row, or while you are away, it asks you first.
(The main screen it opens again only when you say so.)

**Signing in** is by Tailscale: `./dev host`, and `qoo-share --door --tailnet`,
ask it whose machine a connection comes from. Nobody types a password, and
nobody can say they are somebody else.

- You, whose machine this is, are let in at once and are an admin.
- Somebody new is asked about on the main screen: *Let Alex in?* Until that is
  answered they wait, and see nothing. *Qooers* has the same at the top of its
  list, to answer later, and *Show out* on somebody's page. Under *Somebody new*
  you can choose that they come in at once.
- **The first evening** goes like this. They open the address, press *Ask to come in*,
  and wait. You get the question on the main screen for two minutes; after that, or
  if the screen is locked, it is in *Qooers*. You answer, and they open
  their screen. (They can ask again after a minute.)
- What you say of somebody goes with their Tailscale account, whatever they are
  called and whichever device they come from. Two devices of one person share one
  screen. Somebody who was here before by name only is somebody else, as far as
  that goes: what was said of that name is not said of the account.
- **You can make named accounts** besides your own: one for work that has only the desktops
  for that, one for films, one to see what somebody with fewer rights would see. On the page
  where you choose a screen, under *Named accounts*, type a new name or choose one from
  before. Each has a screen of its own, and what it may do is up to you, in *Qooers*.
  (*New…* there makes one before anybody is in as it.) Nobody signs in to such an account:
  only you come in as one, and only you are told on that page that they are there. An app
  that is opened there still has your files, as everywhere: what an account may do is about
  desktops and windows. qoo remembers up to 64 people, these accounts among them, and always
  has a place for you.
- The main screen is yours alone: only you can join it, also when others are
  admins. *Admin* in its bar says so, and opens *Qooers*. You, and
  whoever is at that screen, stay an admin whatever another admin says.
- A machine with a tag, or one that Tailscale does not know, is nobody's, and is
  not let in. Nor is a browser on this machine itself: any program here could
  be behind that. (It has the VNC port, which is for this machine only.)

**By https as well**: `qoo-share --door --tailnet --secure` (or `QOO_SECURE=1`) has the same
port answer `https://<this-machine>.<tailnet>.ts.net:6082/` too, with the certificate that
Tailscale gets for this machine's name. HTTPS certificates have to be on in Tailscale's admin
page, and that name is then in the public list of certificates, as for any website. What goes
over Tailscale is encrypted either way; but browsers keep their clipboard and some keys for
pages that came by https. Plain `http://` stays, by address and by name. A newer certificate
is taken on by itself. If there is none, only `http://` is there, and qoo says why.

To **invite somebody** who is not on your tailnet, [share this machine with
them](https://tailscale.com/docs/features/sharing) in Tailscale: only this one, and
an invitation that is used once. Copy the link from *Invite…* in *Qooers*. It uses
https when the certificate and name are ready at sharing time. They open the link
and ask to come in. Sharing is about the whole machine, so look at your access rules
first: port 6082 is all they need. To end it, end the sharing there, and *Keep out* here.

**Going back to an older qoo** — before updating, keep a copy of
`~/.config/qoo/settings` and the files beside it, including `settings.homes`
if present. Put the matching settings back when you go back. A version that
predates sign-in treats every person in the file as a name anybody can use,
including people you have kept out.

A version that predates homes leaves `settings.homes` alone. If it forgets
someone and adds the same name or account again, a newer qoo cannot tell
the two people apart. It may give the new person the old home and its
invitations. Before reusing a name or account, return to the newer version
with the matching files and use *Forget* there first.

It is as good as Tailscale's word: whoever is at an unlocked laptop of yours is
you. And an agent that runs on this machine as you is not kept out by any of it.

**Without that, a name is what somebody says it is** (`qoo-door` by itself,
`qoo-share --door --tailnet --no-signin`): what you say about "Alex" goes for whoever calls
themselves that, and two who say the same name share one screen, which is as big
as the window of the first of them. (A name has up to 39 letters, fewer if they
are not plain ones.) And whoever can open the main screen has the run of the
session (`qoo-door --no-main` leaves it out). So listen only where everybody who
can reach it may do that.

Either way it turns away other web pages, and answers to its own names only, so
that no page somebody here has open can reach in through their browser.

A program can do the same over the control socket, and put its own way in
before it. The screen is an *audience* (above) that has everything a screen has:

    qooctl audience new screen=1600x900 Alex     # → its "socket", its "cursor"
    qooctl audience 1 size 1280x720
    qooctl panel 2 ; qooctl move 2 100 12        # (of theirs: places are in their picture)

### Who may do what

Whoever is here is a **qooer**: people at the main screen, people with one of
their own, agents (which have that written beside their name, and are the same
otherwise). Whoever sits at the main screen is an **admin**: they may do
everything, and say what the others may. Nothing that is said of everybody takes
that from an admin, and nothing can be said of them by name: to limit somebody, turn
off *Admin* first. (The first one at the main screen always starts as an admin, and
so does whoever this machine belongs to, by a browser. Of the others there it is
remembered.) For all others there are switches, each on or off, in
whatever combination you like:

| | |
|---|---|
| *See* | what is in a window, and where it is |
| *Move & resize* | also tile it, minimize it, pin it, send it to another desktop |
| *Click & type* | work in it: click, scroll, type, drop things into it |
| *Close* | close it from qoo |
| *Open apps* | open their own. Those are theirs, and they do all of this with them |

To move, use or close something one has to see it: turn one of those on and *See* comes
along, turn *See* off and they go. With *See* off it is not there for them: no window, no
name, no picture (in a picture of a screen where it is, that place is grey). Or turn on
*Show a grey box*, and they see that there is something, and nothing of what is in it.
In a window that they may move and not click in, any place of it does what its title does.
*Close* is about qoo's own ways to close a window: an app that has a *Quit* of its own can
be closed by whoever may click in it. *Open apps* is said of somebody in general or of a
desktop, not of a single window.

As it comes, everybody may do everything but **close** what others have opened. To say
something else:

- in general: on their page in **Qooers**, or right-click somebody's pill. There you
  also make somebody an admin;
- on a **desktop**: right-click it in the bar, for everybody or one of them. A
  desktop of somebody's own is one that the others do not *See*, or where that is
  all that is on. Who is on a desktop that is closed to them is taken to one that is not.
  If there is none, whoever has a desktop of their own goes there, and anybody else with
  a screen of their own waits;
- for a while: *Keep them to* the desktop they are on, in their menu: off all
  others, of every screen, also ones that are added later. *Remove this limit* is
  below it then, and what was said of those before is so again;
- for a **window**: right-click its title, for everybody or one of them.

What is nearest counts: a window before its desktop, and that before what is
said in general; somebody by name before everybody. *Reset* takes back what was said, and
then the next of these counts again. What somebody has opened is
theirs, all of it, where they may open apps. On a desktop where they may only look,
or see boxes, that goes for their own windows too, unless something else is said
of them in that very window. So for somebody to work in their own apps and only see the
rest, leave *See* and *Open apps* on for them in general, and nothing else. Take something away and it is so at
once, in the middle of a word if need be.

    qooctl people                                  # everybody, and what they may do
    qooctl person everyone window 5 see            # see, move, type, close, open: with a + between
    qooctl person 3 window 5 see+move              # or nothing, box, all; default: nothing is said
    qooctl person 3 desktop HEADLESS-1 2 nothing
    qooctl person 3 level use+move ; qooctl person 3 admin on       # (use is see+type+open)

In what `people`, `shares` and an agent's `windows` answer, `can` is the list of what is on:
`["see", "move", "type", "open"]`. `level` beside it is one word, for programs from before
there were switches: the last of *nothing*, *box*, *see*, *use* and *all* that is in it whole.

**Qooers** has all of it in one place. It is an app for admins, in *Apps* and, on
the main screen, behind *Admin* in the bar:

- *People*: who wants to come in, who is here and where, and who has been. Somebody's
  page says what they may do in general, has a small picture of each desktop as
  they get to see it with what they may do there under it, and lists the windows of
  which something else was said and those they have opened. From there you go to
  where they are, change their name or colour, pause a loan, or show them out.
- *Permissions*: everybody and every desktop in one table. Press a square to change
  it; one with a frame was chosen for that desktop.
  With ten people or more there is a field here and above the list to find them by name.
- *Somebody new*: whether they are asked about, and what new people and agents may do.

On a phone held upright the list comes first, and somebody's page after it. Who is no admin finds
who is here, and their own name and colour, in *Settings → Who is here*.

### What is mine, and who else may use it

*Mine*, in *Apps*, is for everybody. It shows all that you have open, on every desktop, with
a live picture of each window and who else may use it. Choose one (or go to it with the
arrow keys) and *Go to it*, *Bring it here*, *Share…* or *Close*; click twice, or press
Enter, and you are there. *Widgets* and *Apps* are apart if you have both, and with ten or
more there is a field to find one. Admins have *Everybody's* there as well, by whose they are.

Whoever opens a window says what others may do with it: *Share…*, or *Who else may use
it…* in its own menu. There are the switches from above, for everyone and for single people,
and *Stop sharing* keeps it to yourself. *What I open* is the same for all that you open
from then on; what is open already stays as it is until you press *Use it for what is
open, too*.

- That can only take away from what others may do where the window is, with one exception:
  whoever may click and type in it, you can also let move and close it.
- What an admin says of a window counts before what its owner says, and the owner sees that
  it does. Admins may do everything. With what they have opened themselves they are its
  owner; there they can also let somebody do more than the desktop allows, until qoo ends.
- A dialog goes with its window.
- It is remembered: with the window when it is opened again after a restart, and what you
  said of all that you open by your name.

    qooctl person everyone shared 5 see            # as whoever opened window 5 would say it
    qooctl person 3 shared 5 use+move              # default: as everyone
    qooctl person 2 gives everyone nothing         # what others may do with all that 2 opens
    qooctl person 2 gives now                      # and with what is open
    qooctl sheet 2 mine ; qooctl sheet 2 mine 5    # the page; the switches for window 5

What somebody may not see is not named to them either: a desktop that is
closed to them is "another desktop", and a window that is not there for them
is not counted. What was said of people is remembered by their name (and goes
with them to another one), and of desktops by their place; of a window, for as
long as it is there. As with agents, this keeps things tidy between people who
mean well: somebody who may open a terminal has one as you.

![Qooers: who is here, and what one of them may do, in general and on each desktop](docs/people.png)

### Home: a desktop of your own

Everybody who comes in with a screen of their own and is remembered gets a desktop that is
only theirs. It is there from their first visit on, without anybody making it, and new people start
there. **Home** is the first in their bar, before the desktops for all. What you open there
stays there: others do not see it, nor that it is there.

Right-click *Home* to give it a name, a colour or a background of its own, to make it
infinite, and to say **who else may come**, with the same switches as everywhere: everyone,
or one of them. Whoever you let in finds a note about it under *Notifications* that leads
there, and the button with the two houses at the end of the row. A window of yours goes from
one to the other in its own menu (*Move to your own desktop*, *Move to a desktop for all*),
or along with `Mod+Ctrl+Shift+0` and back with `Mod+Ctrl+Shift+1`…`9`.

- Admins can go to everybody's, from a screen of their own and from the main screen: the same
  button lists them, and so does somebody's page in *Qooers*. They can change there what the
  owner can, but for its name.
- On the main screen, that desktop is then on the monitor in place of the others, for all who
  look at it. The desktops for all go on behind it, and any of them in the bar, its key, or
  *Back to the main screen* in the desktop's menu leads back. Somebody at the main screen who
  is no admin has no such button, and can do nothing there.
- Nobody can remove one, and there is one for each. Agents and guests have none; an agent can be
  lent a cursor in yours by an admin. The main screen has none of its own.
- A window can be taken home, or away from a home, by whoever opened it, by whoever's home it
  is on, and by admins.
- What you call your home, only you see. To others it is by your name.
- It is as large as your screen, and changes with it. On a phone it stays as you left it on a
  larger one, and what a smaller screen had to move goes back afterwards.
- A window at home is for those who may come there. *Share…* on it can keep it from them, and
  not let others see it: for that, move it to a desktop for all.
- An app that goes full screen there has its desktop beside *Home*, not in anybody else's bar.
- When somebody is forgotten, their windows are not: an admin finds them in the same list, as
  *Left behind*.

What it is like is in `~/.config/qoo/settings.homes`, which only you can read. As with all of
this, it keeps things tidy between people who mean well: somebody who may open a terminal has
one as you.

    qooctl homes                                   # all of them, and their windows
    qooctl homes 3                                 # those that cursor 3 may go to
    qooctl desktop 3 home ; qooctl desktop 3 home 5      # home; to that of person 5
    qooctl person everyone desktop home:5 1 see    # who may come to it, and do what
    qooctl send 7 screen home:5                    # window 7 goes there

## The desktop

- **Desktops.** Every screen has its own row of desktops (four, unless you
  say otherwise) and shows one of them; the numbers beside *Apps* switch,
  and a dot marks the ones with windows on them. A window lives on one
  desktop of one screen. Putting a desktop away takes its windows out of
  reach, and when it comes back **every cursor is in the window it was in**,
  whoever did the switching. Because desktops belong to screens, two people
  at two screens flip through their own without moving anything on the
  other's. `Mod+Ctrl+Left/Right` goes to the desktop before or after,
  `Mod+Ctrl+1`…`9` straight to one; add `Shift` to bring the window you are
  in. Focusing a window that is put away (from a script, or because an app
  asked) brings its desktop up. **Right-click a desktop** in the panel to
  name it, add one after it or take it away (its windows move to the one
  before); a named desktop shows its name instead of its number, and the
  names are remembered for each screen. The same menu gives a desktop a
  **colour**, and says **who may do what** there.
- **Point at a desktop** in the panel and, after a moment, it is shown in
  small under the pointer, live, with its windows where they are; one that a
  full-screen app covers is shown covered, and says so.
- **All desktops at once**: `Mod+Ctrl+Up` or `Mod+W`, the button after the
  last desktop in the panel, the Mission Control key of a Mac keyboard, or
  three fingers up on a touchpad. Along the top is a live picture of each
  desktop of that screen, and below them the windows of the one that is
  showing, side by side. Left and Right, the wheel, or three fingers
  sideways go from desktop to desktop; click a window (or choose it with Tab
  and press Enter) to go to it, or a desktop to go to that. Drag a window
  onto a desktop to put it there, or onto **+** for a new one; the cross on
  a desktop takes it away; middle-click a window to close it. Escape, or a
  click beside everything, goes back. It covers that screen for the people
  at it. A lent cursor goes on working in the windows underneath, but its
  pictures of that screen are refused (`away`) until it is closed, so that
  it is not shown desktops it is kept off.

  ![All desktops of a screen at once, and the windows of the first one side by side](docs/overview.png)

  *Desktop 1 is showing, with its four windows. The second desktop was made
  for an editor in full screen and has its name; the third is called Mail.*
- **Infinite desktops.** Right-click a desktop in the panel and tick
  *Infinite*, and it has no edges: windows can lie anywhere, and the screen
  is what you see of it. It has a grid, and an ∞ in the panel. **Move about**
  by dragging its empty part (or anything, with the middle button and
  `Mod`), with the wheel or two fingers over it, or with
  `Mod+Shift`+arrows; a window held against the edge of the screen takes the
  view along. **Zoom** with `Mod`+wheel, `Mod+plus` and `Mod+minus`, or by
  pinching, from 200% down to where everything fits; `Mod+0` shows
  everything, and again goes back to 100%. On a screen of your own, tap
  the percentage in the bar. **Zoom in** and **Zoom out** stay open for
  another tap. **100%** and **Show all** leave the close view of a window
  and close the menu. Only your view changes. Windows can be clicked, typed in,
  moved and resized at any size. A **map** in the corner shows where the
  windows are and what you see of them: click or drag in it to go there. It
  goes away by itself at 100% (*Map in the corner* in Settings → Desktops
  keeps it, or leaves it out). You cannot get lost: the view stops where the
  last window would go out of sight, and going to a window, from the panel
  or with `Mod+Tab`, brings it into view. Any desktop can be infinite, or
  all of them (Settings → Desktops), and it is remembered. Untick it and the
  windows are all put back on the screen. What is different there: windows
  do not snap at the edges (the keys for halves and quarters still work, and
  mean a part of what you see), there is nothing to maximize to, and no pinning
  in a window's menu. *Full screen* gives a window a desktop of its own, and
  afterwards it is back in its place. People at the same screen share the
  view, and somebody with a screen of their own has their own; a cursor lent to
  a program cannot move yours, only that of an infinite desktop nobody is
  looking at.

  ![An infinite desktop seen from further away, with the map in the corner](docs/infinite.png)

  *Six windows on one infinite desktop, at half size. The map shows what is
  in view, and what is not.*
- **Swiping.** Three fingers sideways on a touchpad pull the next desktop in,
  as far and as fast as the fingers go; let go early and it slides back.
- **Movement.** Desktops slide past, windows grow and fade in and out, and a
  minimized window goes down into its button. It is quick, and only for
  show: a window is where it is going from the first moment, for clicks and
  keys and for programs, and a program's picture waits until things have
  come to rest. *Animations* in Settings → Appearance switches it off
  (`animations = off`).
- **A qooer is on one desktop.** Whoever turns the screen to another
  desktop goes there, with anyone holding a window or typing in one that
  goes too; everybody else stays on the desktop they were on, out of sight,
  and small dots on each desktop in the panel show who is where. A person
  who stayed behind comes over as soon as they touch their mouse or
  keyboard. A cursor lent to a program does not, and does not have to: the
  desktop it is on **carries on out of sight**, and it goes from desktop to
  desktop by itself without turning anyone's screen. So an agent can build
  something on desktop 3 while you write on desktop 1; its pill in the
  panel is faint and says where it is, and going there shows you what it
  has been doing. Right-click a qooer's pill to tick the desktops it may
  use, keep it to the one it is on, or go to where it is.

  ![Two pictures taken at the same moment: the desktop on the screen, and the one an agent is working on out of sight](docs/background.png)

  *The same moment, twice. Left: what is on the screen, Ann's desktop.
  Right: the desktop the agent is working on, which no screen is showing.*

  ![An agent's cursor kept to one desktop, ringed because someone is pointing at its name in the panel](docs/qooers.png)

  *Ann points at the agent's pill: a ring shows where its pointer is, and a
  note says what it was lent for, where it is and which desktops it is kept
  to. Nothing changes for the agent.*
- **Right-click menus.** On a desktop in the panel; on a title bar or a
  window's button in the panel (snap, full screen, pin, move to another
  desktop or screen, minimize, close); on a qooer's pill (rename, colour,
  pause or end a loan); and on the empty part of the panel (new desktop,
  Settings, lock). Windows that have no room for a button are in a list at
  the end of the others (**+3**), and so are the desktops, if their names
  would take half of the panel. A menu belongs to the cursor that opened it, in that
  cursor's colour, and works from the keyboard too: arrows, Enter, Escape.

  ![Two menus open at once, one in each cursor's colour](docs/menus.png)

  *Ann has right-clicked the desktop called Mail; Ben has right-clicked a
  title bar and is choosing a quarter of the screen for his window.*

- **Several screens.** Each has its own panel, its own desktops and its own
  wallpaper. A window opens on the screen its cursor is on, maximizes to
  that screen, and stays with it when screens are rearranged. Drag a window
  across, or press `Mod+Shift+Left/Right`, to move it to the next screen. If
  a screen is unplugged or switched off, its windows move to one that is
  left, and go back to where they were when it returns. Screens need not be real: `qooctl output-add 1920x1080` makes a
  **virtual screen** that exists only to be viewed from elsewhere.
![Two screens side by side, each showing a different one of its own desktops](docs/screens.png)

*Two screens. The left one shows its desktop 1, the right one its desktop 3;
each panel lists only what is on the desktop its screen is showing.*

- **Pointers** are qoo's own drawings, in each cursor's colour, with its
  name on a tag beside it: the arrow, and also the text beam, the hand, the
  resize arrows and the rest, whichever an app asks for. They are vectors,
  sharp at any screen scale or size (`cursor_size`). Every pointer is part
  of the picture, so a remote viewer or a screenshot shows them all, and a
  viewer is not handed a second pointer of its own to draw. Apps that paint
  their own pointer rather than asking for one by name get the same
  drawings as a theme, in a neutral dark ink.

  ![The pointer shapes, each in a different cursor's colour](docs/pointers.png)

- **Panel** along the top of each screen. *Apps* opens the launcher of the
  cursor that clicked it. Each window on the desktop that is showing has a
  button, underlined in the colours of the
  cursors working in it: click to focus it and bring it forward (for you
  only), click it again to minimize it, middle-click to close. On the right, one pill per
  cursor shows its colour, name and whether it has a mouse and a keyboard
  (faint, with where it is, when it is on a desktop that is not showing).
  Whatever a pointer rests on lights up and, after a moment, says what it
  is; resting on a qooer's pill rings that qooer's pointer on the screen.
- **Launcher**, one per cursor, opening where that cursor is. Type to search
  installed apps; Enter starts the top match. What is typed can also be a
  command: *Run …* is then the last row, or the first when it is the name of
  a program and not of an app. While it is open it takes that cursor's keys and
  nobody else's, and what it starts opens focused for that cursor only. Two
  people can each have theirs open at once.
  Over the list are qoo's own apps, until you type: Widgets, Desktops, Mine,
  Qooers, Settings, Lock and Quit (those that you may use).
- **Windows** have minimize, maximize and close buttons. Drag a title bar to
  the left or right screen edge to fill that half, **into a corner for that
  quarter**, to the top to maximize; drag it away again to restore.
  `Mod+Left/Right` take a half, and from a half `Mod+Up/Down` take its
  quarters. Double-click a title bar to maximize.
- **Pinning.** `Mod+P` keeps a window **on top** of the ones that are not
  pinned, whoever brings them forward. `Mod+Shift+P` shows it on **every
  desktop** of its screen. A pinned window says so in its title bar; both
  switches are in the window's right-click menu, and `qooctl pin 5 top`.
- **Full screen.** `Mod+Shift+F`, an app's own way of asking (F11 in a
  browser, a video's button), or `qooctl fullscreen 5`: the window takes its
  whole screen, with no frame and no panel. As on a Mac it gets **a desktop
  of its own**, next to the one it was on and called what the app is
  called, so the other
  windows stay where they were, one desktop to the left; the desktop goes
  when the window leaves full screen or closes. Push a pointer against the
  top edge and the panel comes back for as long as the pointer stays on it.
  Only that screen is affected. With `fullscreen = window` it covers the
  desktop it is on instead, and the panel is back whenever another window
  comes to the front.
- **Qooers.** That is what qoo calls whoever is behind a cursor: a person at
  the desk, someone watching from a browser, a program you lent one to.
  Each has a name and a colour, which you can change (right-click its pill,
  or their page in *Qooers*) and which are remembered. What each may do is in *Who may do
  what*, above.
- **Background**: one of eight generated styles (`backdrop = ocean`), or a
  picture, PNG or JPEG, scaled to cover each screen (`wallpaper =
  ~/Pictures/hills.jpg`). Both are in Settings → Appearance, which lists
  the pictures in `~/Pictures`.
- **Notifications** appear top right, on the screen of the cursor they belong
  to and marked with its colour. qoo is the desktop's notification service,
  so `notify-send` and anything using libnotify just works; a notification
  from a program belongs to the cursor that started it. Click one to put it
  away (and to tell the app, if it asked to hear about clicks). From a
  script: `qooctl notify 2 'Build finished' 'All tests passed'`. A program that is
  connected to the control socket itself can say `notify self` and what it has to say:
  that goes to whoever its window is for, and takes the place of what it said before.
  Click the clock or choose *Notifications* in the desktop list on a narrow
  bar. Each person has up to 20 recent messages in memory. On your own
  screen a dot marks new messages by the clock, or on the desktop list
  button if the clock is hidden. Open the list to clear the dot.
  You can click a live message to use its default action. Once it fades
  or is dismissed, click to visit the window it came from if you can
  still see it. *Clear* empties your history alone and leaves banners up.
  Each entry shows when it arrived. If an app has several windows on
  the same connection you must be able to see them all then and now,
  and still have access to the original desktops. You can visit a window
  from an old message only when one original window remains and no
  other window is open on that connection.
  Messages addressed to a cursor alone stay with that person. Agents have
  only their own. Qoo skips questions, ambiguous senders and messages that
  arrive while locked. Earlier messages are checked again after unlock.
- **Lock the screen** with `Mod+L`, *Lock screen* in the launcher or
  `qooctl lock`. Automatic locking is off by default. Set `lock_after` to a
  positive number of idle minutes to enable it. Activity on a screen of
  someone's own can also keep the session awake. The lock covers every
  screen and stops every cursor. No app hears a key or a click from anyone
  until the password is typed, on any keyboard. The password is your login
  password, checked through PAM. (In the demo container there is no login
  password, so it is `qoo`; set `QOO_LOCK_PASSWORD` to choose another.)
- **Monitor sleep** is off by default. In *Settings → General*, choose
  5, 10 or 30 minutes after the last input at the machine. The monitor
  stays on while someone watches the main screen remotely or a visible
  app asks to keep it awake. People on screens of their own can keep
  working while the monitor sleeps. Move the mouse, click or press a key
  to wake it. The waking click or key never reaches an app. On the lock
  screen the first key can start your password. Automatic locking follows
  its own schedule.
- **Displays** have their own resolution, scale (HiDPI, fractional too),
  rotation and position. You can switch a display off as long as one stays
  on. Use `qooctl outputs` to find the name for a command like
  `qooctl output HDMI-A-1 mode 2560x1440 scale 1.5`. Display settings programs
  that speak the wlr-output-management protocol work as well (`wlr-randr`, and the
  graphical *wdisplays*, which is in the launcher). The panel, title
  bars, launcher and cursors are redrawn sharp at the new scale. To make a
  setting stick, put it in the config file.

![Notifications in two cursors' colours, a display-settings window, and a third-party bar](docs/pieces.png)

*Each notification carries the colour of the cursor whose program sent it.
The orange cursor has opened wdisplays; the bar along the bottom is waybar,
listing qoo's windows.*

### Widgets

A clock, a to-do list, the news or a drawing can lie on the desktop itself, under the windows.
Right-click the desktop and choose *Add a widget…*: take one that is there, or say what you
want and it is made while you wait. Try it, have it changed, and keep it or dismiss it. Everybody
on that desktop can use a widget at the same time, each with a pointer of their own.

They are built apart from qoo: `./dev widgets bundle` puts them where qoo finds them at its next
start. Making new ones uses the `claude` command. See [`widgets/README.md`](widgets/README.md).

### Using other people's desktop pieces

qoo speaks the layer-shell protocol, so the bars, wallpaper tools and
launchers written for sway and friends run here: `waybar`, `swaybg`,
`fuzzel`, and so on. A bar that reserves an edge keeps windows out
of it. Taskbars see qoo's windows and can focus, minimize and close them.

They follow the same rule as everything else. A launcher that asks for the
keyboard gets the keyboard of **the cursor that started it** (or clicked it),
not everyone's; a click on a taskbar entry focuses that window for the cursor
that clicked. To use a third-party bar instead of the built-in panel:

    panel = off
    autostart = waybar

### Settings

**Settings** is in the launcher (and on `Mod+,`): a page drawn by qoo, for
the cursor that opened it.

- *General* has the shortcut key, terminal, screenshot command, automatic
  locking, monitor sleep, and whether to **open again what was open** after
  a restart.
- *Appearance*: the background (a style or a picture), the clock (12 or 24
  hours, with or without the date), animations, and the size of the
  pointers.
- *Desktops*: every screen's desktops, to name, colour, add and remove, and
  which of them are infinite.
- *Windows*: whether a full-screen app gets a desktop of its own, and the
  keys for snapping and pinning.
- *Qooers*: the way to the app of that name, and to lending a cursor to an agent.
  For others than admins it is *Who is here*.
- *About*: the version and what changed in each ([CHANGELOG.md](CHANGELOG.md)).

![Lending a cursor to an agent: which task, and what it may do](docs/settings.png)

![The Appearance page: background styles, pictures found in the Pictures folder, the clock](docs/appearance.png)

What you choose takes effect at once and is kept in `~/.config/qoo/settings`
(or `$QOO_SETTINGS`), a file qoo writes. `qooctl set terminal kitty` does the
same from a script, and `qooctl settings` lists what has been set.

After a restart, qoo shows whoever comes back what was open: a picture of
each desktop with every window in its place, and whose it was. Open all of
it, only your own, or click one window to open just that. They come back on
their desktops, in their old places where they fit. qoo asks once, when you
first move the pointer. Until you decide, the first row in **Apps** brings
the same card back; its × forgets it. Only an admin sees what others had
open, and it is still theirs when an admin opens it. What comes back inside
each app is up to that app. Limits on a window come back with it, and an
admin can undo them in **Qooers**.

In *Settings → General* you can choose *Ask*, *In Apps* (it is there, and
nobody is asked) or *Off*. Every few seconds, if anything changed, qoo saves
the person, desktop, position and app ID in `settings.reopen` beside the
settings file. Only apps picked from the launcher by their desktop entry
and terminals are saved. Commands, file names, window titles and the apps of agents
and guests are left out. *Off* clears the list.

If a screen is missing at startup, its apps are offered on the main screen,
on the same desktop number or the first one you can use. Limits from the
old desktop follow each window. If only one saved screen is missing and the
main screen is the only new one, it gets a copy of that screen’s desktops
and views. The original screen keeps its own settings for when it returns.

Each infinite desktop remembers where you were looking and how far you
had zoomed in or out. The main screen and each person's own screen keep
their views separately in `settings.views`, even with the offer to reopen
apps turned off. If you move before an app comes back, its window returns
to its place on the desktop and your view stays where you put it.

Your own file is `~/.config/qoo/config` (or `$QOO_CONFIG`), read at startup:

    # comment
    mod = super                  # or alt
    terminal = foot
    wallpaper = ~/Pictures/wall.jpg   # a PNG or JPEG; or, without one:
    backdrop = ocean             # dusk ocean forest ember plum slate mist night
    clock = 24                   # or 12
    clock_date = on              # or off: the time alone
    animations = on              # or off: nothing slides, grows or fades
    panel = on                   # or off
    pointers = separate          # or shared: every mouse drives cursor 1
    cursor_size = 24             # how big pointers are drawn; 48 is double
    cursor_theme = Adwaita       # for apps that paint their own pointer
                                 # (default: qoo's own drawings)
    desktops = 4                 # on each screen to start with, 1 to 12
    infinite = off               # or on: desktops have no edges, unless
                                 # you say otherwise for one of them
    minimap = auto               # the map of an infinite one: when it is of
                                 # use, or always (on), or never (off)
    fullscreen = desktop         # a full-screen window gets its own desktop
                                 # (or window: it covers the one it is on)
    virtual_screens = 1920x1080  # screens with no monitor (a list of sizes)
    lock_after = 10              # minutes without input; 0 = never
    keyboard_layout = us,de
    keyboard_options = grp:alt_shift_toggle
    output HDMI-A-1 mode 1920x1080@60 scale 1.5 pos 0 0
    output * scale 2             # every screen
    autostart = waybar           # one line per program

`qoo -h` lists the environment variable behind each setting. The environment
wins over what Settings kept, which wins over the config file, so
`QOO_MOD=alt qoo` does what it says. A script that only means to propose
something puts it in `QOO_DEFAULT_MOD` (or the same for any other setting),
which counts where nobody has chosen; `./dev host` proposes Alt that way.

## Keys and mouse

`Mod` is **Super** on real hardware and **Alt** in the demo (`QOO_MOD=super|alt`).
A shortcut acts for the cursor whose keyboard pressed it.

**Finding a window.** Type part of what it or its app is called into *Apps*: up to
five open windows are among what is found, each with its app and its desktop, and
**Enter** goes there. What starts an app goes on doing that: the start of an app's
name, or of a word in it, keeps the apps first, and so does a command. `foot` opens
a terminal; `invoice` goes to the invoice that is open.

On a screen of your own you find what you may see on any desktop that is open to
you, and only your view moves. *View only* is one you can look at and not type
into; *put away* is one that comes back when you go there. Whoever may open no
apps where they are can still search with the shortcut. *Apps* on a monitor is
before everybody who looks at that: what is not on the desktop that is showing
is found there only if nothing was said of who may see it, or its desktop. While
the list is open a row stays with its window, also when that is called something
else; if it is closed the row is empty, and does nothing.

In `qooctl launcher CURSOR`, `windows` has them (`gone` for an empty row) and
`results` the apps. `first_window` is the row of the first of them (−1: there is
none); it, `selected` and `run_row` count all rows from zero.

| | |
|---|---|
| `Mod+Space` or `Mod+D`, or right-click the desktop | my launcher |
| `Mod+Enter`, or double-click the desktop | open a terminal |
| `Mod+Q` | close my focused window |
| `Mod+Tab` | move my focus to another window on this screen |
| `Mod+Ctrl+Left`, `Mod+Ctrl+Right` | the desktop before / after, on the screen my cursor is on |
| `Mod+Ctrl+1` … `9` | go to that desktop |
| `Mod+Ctrl+0` | on a screen of my own: home. (`Left` from the first desktop leads there, too) |
| the same with `Shift` | …and bring the window I am in |
| `Mod+Ctrl+Up` or `Mod+W` | all desktops at once; again, `Mod+Ctrl+Down` or Escape to go back |
| three fingers on a touchpad | sideways: the desktop before / after; up: all desktops; down: back |
| `Mod+Shift+Left` / `Right` / `Up` / `Down` | send my window to the next screen that way; on an infinite desktop, move the view |
| on an infinite desktop: drag its empty part, or the wheel there | move the view |
| `Mod`+wheel, `Mod+plus`, `Mod+minus`, or a pinch | zoom in and out |
| `Mod+0` | see everything; again for 100% |
| `Mod+Up` or `Mod+F` | maximize / restore |
| `Mod+Shift+F` | full screen, on a desktop of its own; again to go back |
| `Mod+Left`, `Mod+Right` | fill the left / right half; again to restore |
| `Mod+Up`, `Mod+Down` from a half | the top / bottom quarter on that side; back the other way |
| `Mod+P` | keep my window on top of the others; again to stop |
| `Mod+Shift+P` | show my window on every desktop of its screen; again to stop |
| `Mod+,` | Settings |
| right-click a desktop, a title bar, a panel button or a pill | its menu |
| `Mod+Down` | restore; if already floating, minimize (`Mod+M` always minimizes) |
| drag a title bar, or `Mod`+drag anywhere | move a window |
| drag a window edge, or `Mod`+right-drag | resize |
| `Mod+1` … `Mod+9` | send **this keyboard** to cursor N (created if needed) |
| `Mod+Shift+1` … `9` | send **the mouse I last used** to cursor N |
| `Print` or `Mod+Shift+S` | screenshot into `~/Pictures` |
| `Mod+L` | lock the screen |
| `Mod+Shift+E` | quit qoo (with windows open, it asks first) |
| `Ctrl+Alt+F1` … | switch virtual terminal (real hardware; not while locked) |

## How it works

Wayland apps expect exactly one "seat": one pointer, one keyboard, one focus.
Compositors that support several users (sway, river) advertise several seats
to every app, and most apps handle that badly — Chromium and Kitty only ever
listen to the first seat, GTK4 and Firefox miss seats added later, some
toolkits lose input entirely.

qoo does the opposite. **Every app gets a private seat that only it can see**,
so each app lives in an ordinary single-user world. The cursors exist above
that, in the compositor:

- **A cursor** is a pointer position, the devices driving it, and the window
  it types into. Focus belongs to the cursor, not to the desktop.
- **Pointer.** Whichever cursor is over an app's window drives that app's
  pointer. If two cursors are over the same app, the most recent one does, and
  a cursor in the middle of a click or drag is never interrupted.
- **Keyboard.** Each cursor's keys go to its own focused window. Two cursors in
  two apps never meet. Two cursors in the *same* app share that app's single
  keyboard: inside one app, they count as one user.
- **New windows** take the focus of the cursor that caused them (it launched
  the program, or typed the command in a terminal) and of nobody else. That
  holds when the program was already running, too: many apps are one
  program however often they are started, so when one cursor starts an
  editor that another has open, the window the running editor opens is the
  second cursor's, where that cursor is, and nothing comes up in front of
  the first. Some apps answer a second start with a tab in a window they
  already have, wherever that is; so when an app picked from a launcher is
  already running, qoo asks it for a new window outright: with the
  `new-window` action of its desktop file, or, for the few apps that have
  none (Mousepad is one), in the way `src/apps.c` lists. An app started
  some other way, by a command typed in a terminal, say, does as it likes.
- **Clipboard** is per cursor. What you copy follows you into the next app.
  When you copy or cut with a standard shortcut or a click, qoo asks the
  app for a copy in the background: the text, a web page's formatting, a
  list of files, or a picture if there is no text. Even after the app
  closes you can paste what qoo received in full. It reads for up to three seconds
  and keeps up to 8 MiB in memory until you copy again or clear it.
  An agent's cursor and programs started through an agent's door skip
  this extra read. When somebody else types in the same app, qoo can
  still hold separate copies for each of you. If an app marks a copy with
  `x-kde-passwordManagerHint`, qoo never saves it and gives it up when
  another person takes over the keyboard there.
- **Middle-click paste** follows the cursor that selected the text. In
  apps that support Wayland primary selection, select in one window and
  press the middle button in another. Moving over somebody else's selection
  leaves it alone. When another person selects or middle-clicks in that app,
  qoo can hold up to 1 MiB of the first person's text while they can use
  the original window. Locking clears these selections. GTK apps have it
  switched off since GNOME 50; to have it there:
  `gsettings set org.gnome.desktop.interface gtk-enable-primary-paste true`.
- **Dragging between apps** copies what you drag when both apps support
  it and you may use both windows. An app can ask for the data as soon
  as you drag over it. Escape cancels the drag. A window in use by
  somebody else and an agent's program do not take part in these drops.
  To reach a covered window, hold the drag over its button in the bar
  for half a second. This also works for desktop numbers and for the
  lists on a narrow bar. You can switch desktops with the usual keys
  while dragging. Move into the destination window before letting go.
  If the app provides a drag icon, it follows your pointer. Anyone who
  can't see the source window's contents can't see the icon's contents either.
- **Menus and popups** opened by one cursor don't swallow anyone else's input.
- **The shell follows the same rule.** The panel is shared but acts for
  whoever clicks it; a launcher belongs to one cursor; a notification belongs
  to the cursor whose program sent it. None of these is a Wayland client:
  they are drawn by the compositor, which is what lets them know which
  cursor they are dealing with. Third-party shell programs *are* clients, so
  they get what every app gets: a private seat, driven by one cursor at a
  time.
- **Locking is the one thing that is not per cursor.** A lock that left
  another cursor free to work would not be a lock.

One consequence worth knowing: an app that puts all its windows in one process
(one browser, `foot --server`, anything under Xwayland) is one app, so two
cursors in two of its windows share a keyboard. Separate processes are
separate.

Remote viewers plug into the same model: qoo implements the standard
virtual-pointer, virtual-keyboard, screen-capture and transient-seat
protocols, so `wayvnc -t` gives each viewer a seat of its own, which qoo turns
into a cursor.

## Why this foundation

Built on **wlroots 0.19** in C (what Ubuntu 26.04 ships). It is the only stack
where everything the first milestone needs already exists: a headless backend
for tests, screen capture, synthetic input, and a small reference compositor
to start from. Smithay (Rust) would have meant writing the headless backend
and screen capture ourselves. The trade-off is visual effects: the wlroots
scene graph has no blur, rounded corners or shaders, so that will later mean
SceneFX or our own render pass. All drawing is confined to `draw.c`,
`toplevel.c` and `cursor.c` to keep that swap contained.

Prior art: X11's Multi-Pointer X (2009) had per-pointer focus but no window
manager or toolkit followed; sway and river have real multi-seat; KWin,
Mutter, Hyprland and niri are single-seat by design. Nobody appears to ship
the private-seat-per-app design. A good survey of the multi-seat state of the
art: <https://blinry.org/multi-seat-wayland/>.

## What is not there yet

- **Mac apps as windows in qoo**: an alpha, kept apart in
  [`mac/`](mac/README.md). Looking works; typing and clicking is being tried.
- **Xwayland** (X11-only apps), touch, tablets, input methods.
- **Third-party screen lockers** (swaylock and others use a separate
  protocol). Only the built-in lock is supported. Of an app's notification
  actions only the default action (a click) is offered.
- **Settings**: the keyboard layout, pointer theme, and the panel being on
  or off are still read at startup only, from the config file. A picture
  background is a PNG or JPEG (no WebP or SVG), one for every screen and
  desktop.
  Screens are set up with *wdisplays*, not the Settings page. No per-device
  input settings yet (tap-to-click, natural scrolling, pointer speed), no
  screen mirroring. A text box in Settings has no cursor keys or paste:
  type, Backspace, Enter.
- **Desktops**: no dragging a window onto a desktop in the panel (in the view
  of all desktops, yes), no reordering, and third-party bars cannot show or
  switch them (they can list the windows on the desktop that is showing).
  Desktops made for full-screen windows are not remembered between runs.
- **Touchpad gestures** are qoo's own: apps are not told of swipes and
  pinches. Both have been tried by command (`qooctl swipe`, `qooctl pinch`),
  not yet on a real touchpad.
- **Infinite desktops** seen from closer by than 100% are enlarged pictures:
  apps are not asked to draw themselves sharper. Where everything lies on one
  is kept while qoo runs, like the windows themselves.
- **Two people at one monitor** (or two viewers of one VNC share) see the same
  desktop. For another one, the second person comes in by a browser and has a
  screen of their own. Desktops that are only seen on those, or only used by a
  lent cursor, have the panel but not notifications or other apps' bars, and a
  window dragged there cannot be dropped onto another desktop.
- **On the main screen, from a phone or a tablet**, only what an American keyboard
  has can be typed. A screen of one's own takes everything.
- **Icons**: PNG only, so apps that ship only an SVG icon get a lettered tile.
- **Software rendering** is the default for `./dev hw`. It uses Pixman
  unless you set `WLR_RENDERER`.
- **Hardware coverage.** qoo has run on a real monitor from a console login.
  The automated tests drive cursors through the control socket and VNC,
  with virtual screens. They do not exercise physical mice, keyboards or
  multiple physical monitors.
- Windows from apps that draw their own title bar (GTK) get a focus-coloured
  border only; qoo draws the title bar and its buttons for apps that allow it.
- With screens of different scales, the shell is drawn for the densest one
  and scaled down on the others.

Two things to know about the lock screen. It is as strong as the session
around it: under `./dev hw` the text console qoo was started from is still
logged in behind it, so treat it as a privacy curtain rather than a vault
until qoo is started by a login manager. And if the password cannot be
checked (an account with no password, say), the way out is `qooctl quit`
from an SSH session.

## Layout

    src/cseat.c      private seat per app; the registry filter that hides them
    src/cursor.c     cursors: pointer routing, focus, move/resize, edge snapping
    src/input.c      devices → cursors, shortcuts, synthetic keyboards
    src/toplevel.c   windows, frames, tiling, who a new window belongs to
    src/clipboard.c  per-cursor clipboards
    src/pointer.c    the pointer images, and the theme written from them
    src/grant.c      cursors lent to programs: what such a connection may do
    src/shot.c       pictures of a screen for the control socket
    src/panel.c      the panel
    src/launcher.c   per-cursor launchers
    src/sheet.c      right-click menus and the Settings page
    src/qooers.c     the Qooers app: who is here, and what each of them may do
    src/mine.c       Mine: what somebody has open, and who else may use it
    src/notify.c     notifications (the org.freedesktop.Notifications service)
    src/lock.c       the lock screen
    src/output.c     screens: modes, scale, position; virtual screens
    src/desktop.c    desktops, and which screen a window belongs to
    src/view.c       desktops kept going out of sight, for programs working there
    src/vkbd.c       keyboards that a program is, such as a VNC server's
    src/plane.c      infinite desktops: the view, zoom, and the map
    src/overview.c   all desktops at once, previews of one, touchpad swipes
    src/anim.c       animations, and the live copies of windows they move
    src/layer.c      layer-shell clients: third-party bars, wallpapers, launchers
    src/foreign.c    window list for taskbars, focus requests, idle inhibition
    src/config.c     the config file
    src/apps.c       installed apps (.desktop files), search, icons
    src/audience.c   a desktop as somebody else sees it
    src/guest.c      the pointer and keys of somebody who may use windows there
    src/own.c        a screen of somebody's own: where they look from, its bar
    src/people.c     qooers: who is here, who has been, what they are called
    src/access.c     who may do what with which window
    src/door.c       the socket (or container) that an agent's programs run behind
    src/wallpaper.c  desktop background
    src/ipc.c        control socket
    src/widget.c     widgets: windows that lie on the desktop, and the door they come by
    src/draw.c       text, canvases
    src/buffers.c    memory for the pictures of screens
    src/text.c       JSON strings, and numbers and names from outside
    tools/qooctl     control-socket client (also a Python module)
    tests/run.py     end-to-end tests; screenshots in tests/out/
    scripts/         demo, agent, bundle and real-hardware launchers
    scripts/qoo-door the one address: a web server that gives everybody a screen
    scripts/qoo-gate the way in to it from other machines, which knows who comes
    collaboration/   the page it serves
    widgets/         widgets: what runs them, the library, and what makes new ones

## Licence

MIT. See [LICENSE](LICENSE).
