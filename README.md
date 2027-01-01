# qoo

qoo is a Linux desktop (a Wayland compositor) where **each cursor has its own
keyboard focus**. Two people can type in different apps at once. An agent
can work on another desktop while you keep yours in view.

## Try it

The demo needs Docker and a browser or VNC viewer. It runs in a container
with this checkout mounted read-only. It listens on localhost and, if
available, your Tailscale address. **Anyone who can reach it can use it
without a password.** Run it only where you trust everyone with access.

In the [qoo checkout](https://github.com/halfsteady/qoo), run

    ./dev image        # once, and again after updates
    ./dev demo

1. Open the printed browser link. Click **Apps** in the bar or right-click
   an empty spot on the desktop. Type `terminal` and press Enter.
2. Drag the new terminal by its title bar to the left edge of the screen.
   It fills the left half.
3. Open the same link in a second tab. Open another terminal there and
   drag it to the right edge. Type a few words in each tab. Switch back
   and keep typing without clicking. Each cursor remembers its own window.

![Blue searches Apps while an orange agent types in another window](docs/desktop.png)

To see both cursors work at once, use a second device. Or run `./dev agent`
where you started the demo and keep typing while a scripted cursor types
in its own terminal for a minute. You can also
[drive a cursor yourself](#3-from-a-script-or-an-agent).

If you lock the demo, type `qoo` and press Enter to unlock it. Run
`./dev demo stop` when you're done. Starting another demo also closes
this one's windows.

For your own files and apps, see [hosting a session](#5-everybody-with-a-screen-of-their-own).
[Mac windows](mac/README.md) are experimental. See [hardware coverage and other
limits](#what-is-not-there-yet) before using qoo as your everyday desktop.

### 1. From another computer (browser or VNC)

Use the printed address from another device on your tailnet. If the name
doesn't work, use the demo machine's Tailscale IPv4 address. On the host, open
`http://localhost:6080/vnc.html?autoconnect=1&resize=scale` or point a VNC
viewer at `localhost:5900`.

Shortcuts use Alt in the demo. In a browser on a Mac that's the **left ⌘ key**.
macOS keeps ⌘Q, ⌘Tab and ⌘Space for itself, so use the mouse there. The
Mac's built-in Screen Sharing refuses passwordless VNC. Use the browser
or TigerVNC.

For two screens side by side, run `./dev demo 2` and open each link in its
own browser window. The second screen uses ports 6081 and 5901. Each has
its own desktops, and each cursor stays on its viewer's screen.

### 2. On this machine's own screen, with real mice and keyboards

Run `./dev image` if you skipped the demo, then `./dev bundle` to collect
qoo and its libraries in `./dist`.

Log in on the machine's text console and run `./dev hw` from this checkout
with that console on screen. qoo uses `loginctl` and logind to borrow the
display and input devices from your login, without root.

With two mice and keyboards, **move your mouse, then type**. Repeat with
the other pair. A new mouse can have its own cursor or share yours. A keyboard
joins the most recently moved cursor without a keyboard. If the pairings
are crossed, `Super+2` sends that keyboard to cursor 2, and
`Ctrl+Alt+Super+2` does so even if there is no cursor 2 yet. If a shortcut
creates a pointer by mistake, choose *Put it back* on the card. See
[Keys and mouse](#keys-and-mouse).

With a second mouse a card asks **whether that is yours too**. *It is mine*:
both move the same pointer. *Somebody else’s*: each keeps its own. qoo
remembers that for those mice. It does not ask about what is part of the
machine: a laptop's touchpad and stick are one person's, and so are the
tablet and the mouse that a virtual machine gets from the window it is in
(UTM changes from one to the other when it captures the mouse). A mouse or
keyboard that comes back, after it was unplugged or you were at another
console, moves the pointer it moved before.

Everybody's page in *Qooers* names their mouse and keyboard. *Own pointer*
there parts a mouse from the others that move the same pointer.

**To remove a pointer**, right-click its name in the bar and choose
*Remove*, or press that on its page in *Qooers*. Its mouse, keyboard and
windows are yours from then on. An admin can do that, and the last pointer at
the machine stays.

**Save your work first.** Quitting or restarting closes everyone's windows.

- To quit, press `Super+Shift+E`. With windows open, confirm with **Quit**
  or **Quit qoo**. With none open, qoo quits straight away.
- To load a new bundle, choose **Apps → Quit → Restart qoo** or run
  `qooctl quit restart`. Searching for `quit` in Apps finds **Quit qoo**.
- To switch the computer off, choose **Apps → Quit → Shut down the computer**.
  To turn it off and on again, choose **Restart the computer**. In Apps you
  can also search for `shut down` or `reboot`, respectively. Both ask first
  and count any open windows. Only admins have these choices, never agents,
  and only on the computer's own screen where logind allows it.

Restart is available with `./dev hw` and `scripts/qoo-at-login` while the
screen is unlocked. With the login script, the browser page can reconnect
after checking access again. If startup fails, the script shows the log
and returns to the console.

When you confirm, qoo saves the layout and asks local apps to close. A
program may ask you to save a document. **Show** takes you to its window.
Choose **Not now** to stay in qoo. It also stays open after a minute without
a click or key in a window it is waiting for. To get back apps that already
closed, choose **Reopen apps** in Apps if reopening is enabled. This can
restore where an app was, but only the app can save your work.

Closing a terminal can stop a running job. Qoo asks terminals to close
last, when the exit can no longer be cancelled. It waits at most two
seconds for them. It recognizes foot and apps whose desktop entry lists
`TerminalEmulator` as a category. Mac windows shown through the viewer
stay open on the Mac.

`qooctl quit` and `qooctl quit restart` ask apps to close their windows.
They return 0 when qoo ends. If qoo stays open, they return 1 and say why,
naming only the apps you may see. To check progress from another terminal,
run `qooctl quit status`. To close everything immediately, use
`qooctl quit now` or `qooctl quit restart now`. **Unsaved work will be lost.**

The bundle uses the host's glibc, PAM and systemd libraries. To check it
without taking over the display, run `./dev hw --headless` and press
Ctrl+C in that terminal to stop it.

**Apps** lists local programs with a `.desktop` file, plus *Thunar File
Manager*, *Mousepad*, *Ristretto Image Viewer*, *Galculator* and *Displays*.
Those five run in the dev container with your home directory mounted.
They see your real files and keep settings in your `~/.config`. Their
notifications have no cursor colour because the container hides the sender.

**Adding a screen.** In a terminal inside qoo, run one of these (Python 3 required).
Each adds a screen to the right of the real one and prints its address.
Anyone who can reach it can connect without a password.

    qoo-share              # this machine only
    qoo-share --tailnet    # also reachable from your other devices on Tailscale

In a browser, open it at `localhost` (an SSH tunnel may use another port), at an
IP address of this machine or at its Tailscale name. Pages from anywhere else
can't connect to it.

To share an existing screen, find its name with `qooctl outputs`. For
example, if it's `HDMI-A-1`, choose one of these for
[a view of your own](#5-everybody-with-a-screen-of-their-own).

    qoo-share --door HDMI-A-1              # this machine only, no sign-in
    qoo-share --door --tailnet HDMI-A-1    # visitors sign in through Tailscale

`qoo-share stop` ends all screen shares for this session.

Without Docker, `qoo-share` uses wayvnc and noVNC as they are installed on the machine
(`sudo apt install --no-install-recommends wayvnc novnc`). What it starts then runs as you,
and `--tailnet` works only together with `--door` and its sign-in.

### 3. From a script or an agent

In the terminal where you started the demo, create a cursor.

    ./dev ctl cursor-new agent

Use the `id` from the reply in place of `2` throughout this example.

    ./dev ctl spawn 2 foot

Once the new window appears, continue in the original terminal.

    ./dev ctl type 2 'echo hi\n'
    ./dev ctl move 2 400 300
    ./dev ctl button 2 left
    ./dev shot look.png         # save a picture of the demo in this checkout
    ./dev ctl cursor-remove 2

`./dev ctl help` lists all commands. For a session outside the demo,
`tools/qooctl` is the same tool. It uses `$QOO_SOCKET` or finds the only
qoo socket in `$XDG_RUNTIME_DIR`.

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

An agent can say what it is doing: `doing 3 working Running the tests`, `doing 3 waiting May
I merge it?` when it waits for a person, or `doing 3 idle`; `doing 3` takes it back. That is
read in *Qooers*, over its name in the bar and in widgets, by whoever may see the desktop it is
on. Nobody checks it, and nothing depends on it. It works while the share is paused, too.

It can also put **widgets** on the desktop where it may open apps. `widget-way 3` says where the
program that runs them is found (and starts it if need be). That one takes a line of JSON and
answers with one; `as` is the secret of the share, and what may be done is what qoo says of it
at that moment:

    {"as": "9f2c…", "op": "add", "id": "todo", "store": {"items": [{"id": "1", "text": "Read the plan"}]}}
    {"as": "9f2c…", "op": "new", "source": "export const widget = …"}

| | |
|---|---|
| `library`, with an `id` more about that one; `api` | what there is, and how a widget is written (`api` and `source` give a part of the text with `from` and `chars`, and say where the `next` one starts) |
| `list` | those it can see: which are its own, what it may do with each, what went wrong in one |
| `check`, `new`, `change` with a `source` | run one out of sight, show it, show another version of it |
| `add` with an `id` | one from the library. `new` and `add` take `settings` and a `store`, too |
| `put` with `store` or `settings` | put values in. With `was`, only if they are still as they were |
| `read` | what is in it. With `changes` from the answer before and `wait` (60 s at most) it answers when somebody has done something there: that is how a question gets its answer. It says `unchanged` when the time is over, and ends within about a second when the share is paused, changed or ended or the screen is locked. `keys` names the values that are wanted |
| `source`, `remove` | its file; take it away (for a week it can be brought back) |

What it may do with a widget is what it may do with its window: `put` and `read` need the right
to type there, `source`, `change` and `remove` the right to do everything. It has that for what
it made itself, until its share ends or somebody says otherwise. A later share does not have
it, whatever its name. With `most` an answer has no more bytes than that: what was only asked
for is refused then, with `"code": "too_large"` and how long it is, and of what was done the
longer parts are left out (`"cut": true`). There are eight widgets of one agent at most, and
they stay when its share ends. What an agent wrote, or put something in, asks before it reads
from an address or is told what is open here, and a yes to that counts only from a person.
`QOO_SHARE=<token> qoo-widgets add todo` does the same from a shell.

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
asked is still connected. The first reply is always `pending`; `share asked` on the same
connection then says how it went, with the share once it is allowed. That also holds for a
program started by *Lend*, where you have said yes already and no question comes.
After a no, or no answer, `share ask` with that *NAME* is refused for a minute (`busy`), and so
it is after three questions in a row that were taken back unanswered. It goes by the name alone,
so a program with another name can ask at once, and two with the same name wait for each other:
any program of yours can have a name refused for a minute by asking with it and hanging up. What you
lend yourself, by *Lend*, does not wait.
`qooctl share ask-view NAME` asks for less: to
**watch only**. Such a share gets pictures, and is told which windows, desktops and
screens there are. It cannot click or type. A program that sends `bind` on its
connection ties the share to it: if the program dies, the share ends and
its cursor goes.

**Claude Code, Codex and others that speak MCP** ask for a cursor by themselves, with
`tools/qoo-mcp` (`qoo-mcp` in the bundle). Tell them about it once, from this checkout:

    claude mcp add --scope user qoo -- "$PWD/tools/qoo-mcp"
    codex mcp add qoo -- "$PWD/tools/qoo-mcp"

Then ask for something on the desktop: *open the calculator and show me 12 × 34*. The first
time in each session qoo asks you whether to lend it a cursor. After *Allow* the agent can
`look` (a picture, and where the windows are), `act` (click, type, press keys, open an app and
so on), `ask_for_window` and `leave`. It has what every agent has here, set in *Qooers →
Somebody new*, and its cursor goes when its session ends. If you say no, or don't answer, qoo
doesn't ask you about it again for a minute, even if it is started anew. That goes by the name it
gives: it keeps an eager agent from nagging, and doesn't stop one that means to. Two sessions of
the same agent have one name, so a no to one of them holds for both. Until an agent uses one
of these, nothing happens in qoo. Like anything in a terminal of yours, the agent's own program
still runs as you: this gives it a pointer, and is no wall.

A picture can be asked for in a smaller size: `shot cursor 3 most=1568` has no more pixels than
that on its longer side, and `scale` in the answer says how many there are to a point.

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

    WAYLAND_DISPLAY="<socket returned by qooctl>" wayvnc -d 127.0.0.1 5910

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
for *Show out*. A window they may use has *Seen by Robin (may use it)* in its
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
time marked. Pick a task, choose permissions, desktops and where programs run,
then press *Lend to* followed by the task name. There is no second prompt.
*Save as the usual permissions* keeps these choices for the next loan.
Choose *Lend a cursor to an agent…* from a desktop's menu to offer that
desktop. A loan goes to every terminal in the task. Each install has its own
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

Agents start with the usual [permissions](#who-may-do-what). To let an agent
work in its own windows and only look at yours, leave just *See* and *Open apps*
on under *Qooers → Somebody new → Default permissions for agents*. For one
loan use *See* and *Open* under *It may*. Agents cannot use your notifications,
third-party bars or launchers, qoo's settings or permission controls. Their full-screen
windows get separate desktops without switching yours.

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

On Linux with Docker, Python and Tailscale, run `./dev image` once and after
updates, then `./dev host`. **Apps in this session can read your real files.**
Someone allowed to open a terminal can run commands as you. Check
[permissions](#who-may-do-what) before inviting anyone.

**Or turn it on in a session that runs already**, on the machine's own screen: *Settings →
Qooers → People can join from a browser*, or *Invite…* in *Qooers*. It is off until an admin
at the machine turns it on. The address to give to others is there, or what is missing
for it, such as `sudo tailscale up`. This does what `qoo-share --door --tailnet` does, with the
same sign-in, now and each time qoo starts, and follows a new Tailscale address. Turning it
off ends all sharing of this session, as `qoo-share stop` does, also what was begun by hand, and
whoever came by it has to leave: if somebody is here, qoo asks first and says who. So it is for
who is at the machine: somebody who looks at its screen in a browser cannot press it, also where
they share a cursor with you. From a script: `qooctl set joining on` (or `off`, which does not
ask), and `qooctl address` says how it stands. It works without Docker too, with wayvnc and noVNC
installed. One session of a machine can have it on at a time: the address is the same for all of
them, and another that has it on waits for it.

Open the printed link (normally `http://<this-machine>:6082/`) from another
device signed in to Tailscale as you. On the host itself use a VNC viewer at
`localhost:5902`. Save your work before `./dev host stop` or another `./dev host`.
Both close the apps. If the startup checks fail, the previous session keeps running.

Choose *Open my view* or, if you've been here before, *Return to my view*.
New visitors start on [Home](#home-a-desktop-of-your-own).
You get your own bar and can switch desktops or zoom without
moving anyone else's view. On a shared desktop you can see each other's pointers
and work in the same windows. Click a name in the bar to visit a desktop you
have access to. Only the owner can choose *Open the admin screen* to share the main
view with whoever is there.

You can also serve an existing session by hand with wayvnc and noVNC.
These commands omit sign-in. Anyone who can connect can choose *Join the main
screen* and act as admin.

    qoo-door                          # http://127.0.0.1:6100, for this machine only
    qoo-door --listen 192.0.2.7:6100  # `qoo-door --help` has the rest

On a phone or tablet, tap a text field in the app, then *Type* to open the keyboard.
This sends text in any alphabet on both kinds of screen. The extra keys include
*Esc*, *Tab*, the arrows and *Ctrl*, which goes with the next key you press.

Tap the desktop name in the bar to list desktops, or the window name to list
windows on this desktop, newest first. Tap *More* beside a window or **…** for
the current one to find *Share this window…*, *Move to…*, *Maximize*
and *Close*. With a window open on a narrow screen, tap the nine dots for
*Apps*. Turning the phone keeps menus open and preserves what you've typed.

In your own view on a phone, opening an app from the whole desktop brings
its new window up close. *Fit* does the same for the current window. Only
you see it in front. A tall window starts at the top. Press near the top
or bottom to see more. Opening or closing the keyboard keeps the place
you tapped in sight. Switch windows to fit the next one. *Back* restores
your view even after rotating the phone. On a wider screen use *Fit to my
screen* and *Restore previous view* in the window menu.

A phone has two or three points where its browser counts one. The page says so
(`scale=3` as it comes in, `size 390x750@3` later), and the picture is made as sharp as
that, as long as it stays below six million points (`qoo-door --points`) and there
is the memory for it. By hand: `qooctl audience 1 size 390x750@3`.
On a phone with three, two are used at first: text is clear, and typing and scrolling
stay quick. *High-res picture*, below the button that opens your view, uses all
three on that device.

When a window is visible only in personal views, qoo asks the app to
draw more detail for the sharpest view, up to three pixels per point.
This includes the window's menus. A monitor showing that desktop takes
precedence. Apps can ignore the request. The standard foot terminal
keeps its usual scale so its grid stays the same size.

After a reload or a short absence the page checks the connection and your
access before accepting input. Held keys and buttons are released. Your
screen returns to the same desktop. A screen of your own has no overview or
map. Tap the bell or the clock, or choose *Notifications…* in the desktop list,
to catch up. *Running…* below it says what is open and who is here. Admins have
*Sound…* there too, for the machine that qoo runs on.

Open *Clipboard* to move text between your device and qoo. Over HTTPS,
choose *Paste from this device* or *Copy to this device* if your browser
allows it. On HTTP, use *Transfer by hand*.

You can have your screen open on a laptop and on a phone. The first one you look at
decides how big it is, and the other shows that as large as it can. Put that one away,
or go to another tab there, and it is the other one's turn. If only the picture stops
while you look at it, because the program that sends it has ended, the page fetches it
again by itself; if that happens twice in a row, or while you are away, it asks you first.
(The main screen it opens again only when you say so.)

**Signing in.** `./dev host` and `qoo-share --door --tailnet` use the Tailscale
account of the connecting device. Anyone at your unlocked laptop can come in
as you. Permissions follow the account across devices, which share one screen.
A name used before sign-in has separate permissions.

- The owner is always an admin. *Admin* in the main screen's bar opens *Qooers*.
- New visitors press *Ask to come in* and wait. The question *Let Alex in?*
  appears on the main screen for two minutes. You can also answer in *Qooers*,
  including after unlocking. Visitors can ask again after a minute.
- Use *Show out* on a person's page to end their visit. To admit new arrivals
  automatically, choose *Somebody new → Let them in*.
- Only the owner sees *Named accounts* on the browser page and can enter as
  one. Choose an account or fill in *New account* and press *Create*. You can
  also use *New…* in *Qooers*. Each account has its own screen and permissions
  and uses the same files. qoo remembers up to 64 people including named
  accounts and keeps a place for the owner.
- Tagged and unknown devices cannot sign in. A browser on the host cannot
  identify a visitor either. The local VNC port is available there.

**HTTPS.** `qoo-share --door --tailnet --secure` (or `QOO_SECURE=1`) offers
HTTPS on the printed browser port, using a certificate for the machine's
Tailscale name. HTTPS certificates have to be on in Tailscale's admin
page, and that name is then in the public list of certificates, as for any website. What goes
over Tailscale is encrypted either way; but browsers keep their clipboard and some keys for
pages that came by https. Plain `http://` stays, by address and by name. A newer certificate
is taken on by itself. If there is none, only `http://` is there, and qoo says why.

To **invite somebody** who is not on your tailnet, [share this machine with
them](https://tailscale.com/docs/features/sharing) in Tailscale: only this one, and
an invitation that is used once. Copy the link from *Invite…* in *Qooers*. It uses
https when the certificate and name are ready at sharing time. They open the link
and ask to come in. Sharing is about the whole machine, so look at your access rules
first. They need only the printed browser port (6082 by default for `./dev host`).
To end access, stop sharing in Tailscale and choose *Show out* if present or
*Keep out* if away in *Qooers*.

**Going back to an older qoo** — before updating, keep a copy of
`~/.config/qoo/settings` and the files beside it, including `settings.homes`
if present. Put the matching settings back when you go back. A version that
predates sign-in treats every person in the file as a name anybody can use,
including people you have kept out.

A version that predates homes leaves `settings.homes` alone. If it forgets
someone and adds the same name or account again, a newer qoo cannot tell
the two people apart. It may give the new person the old home and its
invitations. Before reusing a name or account, return to the newer version
with the matching files and choose *Forget them* (or *Remove this account*
for a named account) in *Qooers* first.

**Without sign-in** (`qoo-door` by itself, `qoo-share --door --tailnet --no-signin`
or `QOO_HOST_SIGNIN=off ./dev host`), anyone can use any name and its permissions.
The last command also opens the VNC port to the tailnet.
One name (up to 39 UTF-8 bytes) opens one screen. `qoo-door --no-main`
leaves out the main screen. Listen only where you trust everyone who can connect.

The door checks the host name and browser origin in both modes.

A program can do the same over the control socket, and put its own way in
before it. The screen is an *audience* (above) that has everything a screen has:

    qooctl audience new screen=1600x900 Alex     # → its "socket", its "cursor"
    qooctl audience 1 size 1280x720
    qooctl panel 2 ; qooctl move 2 100 12        # (of theirs: places are in their picture)

### Who may do what

A **qooer** is a person or agent behind a cursor. The first cursor on the main
screen starts as an admin, as does the machine's owner in a signed-in browser.
qoo remembers the choice for others. Admins have full access and set permissions
for others. Turn off *Admin* before limiting someone. The owner stays an admin. Agents cannot be admins.

For everyone else you can combine these switches.

| Switch | What it allows |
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

**What somebody opens runs as you.** It has your files and the network, like an app that
you open. These switches are about qoo's windows. They are no wall around somebody who may
open a terminal. So leave *Open apps* on only for people whom you would let sit down at your
computer. For anybody else turn it off, and open for them what they are to work in.

By default people and agents can see, use and move windows on shared desktops,
open apps and close their own windows. To change that, choose where the rule applies.

- Open a person's page in **Qooers** or right-click their pill for general permissions.
- Right-click a desktop in the bar to change access for everyone or by person.
  Anyone who loses access goes to another available desktop, then Home if they
  have one. Someone with no desktop available waits.
- To restrict someone to the current desktop, choose *Keep them to* followed by
  its name (*Keep it to* for an agent). This excludes even new desktops on other
  screens until you choose *Remove this limit*.
- Right-click a window title for rules about that window.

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
  where they are, change their name or colour, pause a loan, or have them go.
- *Permissions*: everybody and every desktop in one table. Press a square to change
  it; one with a frame was chosen for that desktop.
  With ten people or more there is a field here and above the list to find them by name.
- *Somebody new*: whether they are asked about, and what new people and agents may do.

On a phone held upright the list comes first, and somebody's page after it. Who is no admin finds
who is here, and their own name and colour, in *Settings → Who is here*.

### What is mine, and who else may use it

Open *Apps → Mine → Open now* for live pictures of your windows. On a
shared monitor, personal desktops may be hidden. Select a window with the
arrow keys and press Enter or double-click it to go there. You can
also choose *Go to it*, *Bring it here* (*Bring* on narrow screens), *Share…*
or *Close*. Filter by *Widgets* or *Apps* if you have both. Search appears at
ten items. Admins also have *Everybody’s*, with *Who may use it…* for someone
else's window (*Share…* on narrow screens).

*Share…* or *Share this window…* in the window menu sets permissions for
everyone or by person. *Stop sharing* keeps the window between you and admins.
On a shared Home the button is *Stop sharing this window*. *What I open*
sets defaults for new windows. To change existing windows as well, choose
*Apply to open windows too* (*Apply to open windows* on narrow screens).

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
    qooctl person 2 sends open                     # out of their Home without a grey box first (box: with one)
    qooctl sheet 2 mine ; qooctl sheet 2 mine 5    # the page; the switches for window 5

A hidden window is left out of counts. A hidden desktop is called “another desktop”.
Permissions follow a person through a rename and a desktop by its position.

![An earlier version of Qooers showing a person's desktops and windows](docs/people.png)

*The table is now called Permissions. Individual switches replace the presets shown here.*

### Home: a desktop of your own

New visitors with a remembered account or name start on **Home**, the first
desktop in their bar. By default only they and admins can see it.

Right-click *Home* to change its name, colour or background, make it infinite,
or choose *Share this desktop*. Invited people can visit from *Notifications*
or the two houses at the end of the row.

To share one window from a private Home, choose *Share this window… → Move
just this window…* and pick a destination. Others there see a grey box, without
its title, until you say more: press *Share…* there, then *Share with everyone* or
choose one person at a time. *Share the whole desktop…* includes widgets. In the window
menu, choose *Move to…* then *Home* or the name of a shared desktop. The shortcuts
are `Mod+Ctrl+Shift+0` and `Mod+Ctrl+Shift+1`…`9`.
After a move from Home in the window menu, a card on your own screen offers
*Go to it* and, if you can share that window, *Share…*.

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
- What you move out of your Home is a grey box to other people and agents at first; admins
  see it. Back at Home it is as it was. If you had already said what everyone may do with
  that window, or one person, that counts there from the start. *Share with everyone* is for
  that time: if it goes Home and out again, it is a grey box first. If you would rather have others see it at once, turn off *Show a grey box first* on
  *What I open*, in *Mine*. Windows you open on a shared desktop are not affected.
- A window at home is for those who may come there. *Share…* on it can keep it from them, and
  not let others see it: for that, move it to a desktop for all.
- An app that goes full screen there has its desktop beside *Home*, not in anybody else's bar.
- When somebody is forgotten, their windows are not: an admin finds them in the same list, as
  *Left behind*.

qoo saves Home settings in `~/.config/qoo/settings.homes`. The same
[limits on access to files](#5-everybody-with-a-screen-of-their-own) apply here.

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
  *Infinite: no edges, zoom in and out*. Windows can lie anywhere, and the screen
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
  goes away by itself at 100% (*The map in the corner* in Settings → Desktops
  keeps it, or leaves it out). You cannot get lost: the view stops where the
  last window would go out of sight, and going to a window, from the panel
  or with `Mod+Tab`, brings it into view. Any desktop can be infinite, or
  all of them (*Settings → Desktops → Every desktop is infinite*). Turn it
  off to put the windows back on screen. Infinite desktops have no edge or
  keyboard snapping and no maximize command. Full screen still gives a window
  a desktop of its own by default. It returns to its place afterwards. People
  at the same screen share the view. A lent cursor can only move the view
  on an infinite desktop nobody is watching.

  ![An infinite desktop seen from further away, with the map in the corner](docs/infinite.png)

  *Six windows on one infinite desktop, at half size. The map shows what is
  in view, and what is not.*
- **Swiping.** Three fingers sideways on a touchpad pull the next desktop in,
  as far and as fast as the fingers go; let go early and it slides back.
- **Movement.** Desktops slide past, windows grow and fade in and out, one
  that fills the screen is seen to get there, and a minimized window goes
  into its button. Menus fade in and out where they are, and notifications
  come in from the side. It is quick, and only for show: a window is where
  it is going from the first moment, for clicks and keys and for programs,
  and a program's picture waits until things have come to rest. You can
  change your mind half-way: it turns around where it is. *Speed* in
  Settings → Appearance makes it faster or slower, or switches it off
  (`animations = off`). With *Reduce motion* (`motion = less`) things fade
  in place instead of moving. A screen that cannot keep up gets that by
  itself for a minute, and no movement at all if that is too much as well.
- **A qooer is on one desktop.** Whoever turns the screen to another
  desktop goes there, with anyone holding a window or typing in one that
  goes too; everybody else stays on the desktop they were on, out of sight,
  and small dots on each desktop in the panel show who is where. A person
  who stayed behind comes over as soon as they touch their mouse or
  keyboard. A [lent cursor](#4-lending-a-cursor-to-an-agent) keeps working
  out of sight. Right-click its pill to change desktop permissions or visit it.

  ![Two pictures taken at the same moment: the desktop on the screen, and the one an agent is working on out of sight](docs/background.png)

  *The same moment, twice. Left: what is on the screen, Ann's desktop.
  Right: the desktop the agent is working on, which no screen is showing.*

  ![An agent's cursor kept to one desktop, ringed because someone is pointing at its name in the panel](docs/qooers.png)

  *Hovering over the agent's pill highlights its pointer. The wording of the
  note has changed since this screenshot.*
- **Right-click menus.** On a desktop in the panel; on a title bar or a
  window's button in the panel (snap, full screen, pin, move to another
  desktop or screen, minimize, close); on a qooer's pill (rename, colour,
  pause or end a loan); and on the empty part of the panel (what is running,
  notifications, sound, keyboard layout, new desktop, Settings, lock). Windows that have no room for a
  button are in a list at the end of the others (**+3**), and so are the desktops, if their names
  would take half of the panel. A menu belongs to the cursor that opened it, in that
  cursor's colour, and works from the keyboard too: arrows, Enter, Escape.

  ![Two menus open at once, one in each cursor's colour](docs/menus.png)

  *Two cursors using different menus in an earlier build. For the desktop on
  the left, the lending command is now Lend a cursor to an agent…*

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
  sharp at any screen scale or size (`cursor_size`). A remote viewer and
  `qooctl shot screen` show the pointers. A viewer draws no extra pointer
  of its own. [Screenshots taken with Print](#pictures-of-the-screen)
  leave the pointers out. Apps that paint
  their own pointer rather than asking for one by name get the same
  drawings as a theme, in a neutral dark ink.

  In a virtual machine, the pointer of its own mouse is handed to the
  window that shows the machine, which draws it where your hand is. So it
  does not wait for a picture, and moving it costs next to nothing. Its
  name goes while it moves and is back when it rests. While somebody
  watches that screen from elsewhere, or records it, it is part of the
  picture like all the others.
  `hardware_pointer = off` puts it back in the picture for good. `on` tries
  the same on a real graphics card.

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
  Before the clock are the bell of the [notifications](#notifications-and-what-is-running),
  the button for what is running, a speaker that says
  [how loud it is](#sound-and-brightness), on the monitor of a machine that has one
  how full the battery is and, where there is more than one,
  [the layout](#mouse-and-keyboard) that is typed with. A bar less than 800 wide has only the bell of those,
  and a phone's has it if there is room.
- **Launcher**, one per cursor, opening where that cursor is. Type to search
  installed apps; Enter starts the top match. What is typed can also be a
  command: *Run …* is then the last row, or the first when it is the name of
  a program and not of an app. While it is open it takes that cursor's keys and
  nobody else's, and what it starts opens focused for that cursor only. Two
  people can each have theirs open at once.
  Before you type, the buttons above the list are Widgets, Desktops, Mine,
  Qooers, Settings, Lock and Quit (those that you may use). Search shows the
  full names *Lock screen* and *Quit qoo*. Click *Shortcuts* beside the
  search field to see your keys. Type `running`, `do not disturb` or `volume`
  to find *Running*, *Notifications* or *Sound* (if there is a sound output).
  Find a Settings page by typing what you want to change, such as
  `resolution`, `mouse speed`, `keyboard layout`, `default terminal`, `startup`,
  `window size` or `wallpaper`. Choose the page to open it.
  Beside the list are **categories** (Internet, Utilities, Office and so on), if there
  are more apps than fit. Click one, or press Left or Right. *All apps* has them one
  after the other, and first the four you start most: each person has their
  own, in `settings.often` beside the settings, and *Often used apps first* in
  *Settings → General* turns that off and forgets them. Programs that run in a terminal are
  under *In a terminal*. Parts of another app (*Foot Client*, *Bulk Rename*) are found
  by typing, and so is the terminal that *Terminal* already stands for. An app
  that is for some desktops only (`OnlyShowIn`, `NotShowIn`) counts qoo as
  `qoo` or `wlroots`.
- **Windows** have minimize, maximize and close buttons. Drag a title bar to
  the left or right screen edge to fill that half, **into a corner for that
  quarter**, to the top to maximize; drag it away again to restore.
  `Mod+Left/Right` take a half, and from a half `Mod+Up/Down` take its
  quarters, and pressed again **all of the top or bottom**. If the usable
  area is at least 1800 pixels wide and at least twice as wide as it is high,
  the key that gave a half makes that **a third**, and `Mod+Left/Right`
  then go from third to third. The
  menu of a window has all of them as one click. Double-click a title bar to
  maximize. An app that asks to open maximized, as a browser does that was
  closed like that, opens so (on an infinite desktop at its own size), and one
  that asks to start minimized waits in the panel.
- **Title bars.** qoo draws the same one on every app that leaves it to qoo:
  terminals, Qt apps, GTK 3 apps such as *Mousepad* and *Galculator*, Ghostty,
  Chromium. At its left is a mark for everybody who is in the window, in their
  colour, and then what others should know of it: who started it, who may use
  it, *On top*. An app that puts buttons and tabs of its own up there, as
  GNOME's do, keeps its title bar. It has the marks and the words on a small
  tab above its top left corner. A right-click on the tab opens the window's
  menu; on the app's own bar it does too in GTK apps, while VS Code has a menu
  of its own there. Some apps have a setting for it: `window-decoration` in Ghostty's
  configuration (leave it at `auto`), *Use system title bar and borders* in
  Chromium, and `"window.titleBarStyle": "native"` in VS Code, which draws a
  bar of its own until you set that.
- **Dialogs.** What a window asks opens in the middle of that window, on its
  screen and desktop, wherever the pointer is by then. Its keys are for the
  cursor that works in that window; who has gone on to something else keeps
  typing there. If the app says that it has to be answered first
  (`xdg-dialog`), a click in the window leads to it.
- **Apps that hang.** When you go to a window, press something in it or close
  it, qoo asks its app whether it still answers. If it has not after five seconds, its
  windows are dimmed and say *Not responding*. You can still move them and put
  them away. Clicks do not reach the app, so they are not all done at once
  when it is back. Then the state ends by itself. The close button, `Mod+Q`
  and *Force quit…* in the menu ask first, and say how many windows go along. That is for
  whoever may close all of them, and never for an agent.
  `qooctl windows` has `"responding":false` for these.
- **Pinning.** *Keep on top* in a window's menu, `Mod+P` and `qooctl pin 5 top`
  toggle whether it stays above other windows. To show window 5 on every desktop
  of its screen use `qooctl pin 5 desktops on`. Untick *On every desktop* or
  press `Mod+Shift+P` to return it to one desktop.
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
- **Qooers.** Right-click a pill or open the person's page in
  [Qooers](#who-may-do-what) to change their name or colour, or to have them
  go. What that is called says what it is: *Remove* for somebody at this
  machine, *End the loan* for an agent, and *Show out* for somebody who looks
  from elsewhere. A line there says what comes of it: a guest's link stops
  working, somebody who signed in stays out until you choose *Let in*, and
  others can come back by the same address.
- **Background**: one of eight generated styles (`backdrop = ocean`), or a
  picture, PNG or JPEG, scaled to cover each screen (`wallpaper =
  ~/Pictures/hills.jpg`). Both are in Settings → Appearance, which lists
  the pictures in `~/Pictures`.
- <a id="notifications-and-what-is-running"></a>**Notifications** appear top
  right, on the screen of the cursor they belong to and marked with its
  colour. qoo is the desktop's notification service, so `notify-send` and anything using libnotify just works; a notification
  from a program belongs to the cursor that started it. Click one to put it
  away (and to tell the app, if it asked to hear about clicks). From a
  script: `qooctl notify 2 'Build finished' 'All tests passed'`. A program that is
  connected to the control socket itself can say `notify self` and what it has to say:
  that goes to whoever its window is for, and takes the place of what it said before.
  Click the bell or the clock for the recent ones, or choose *Notifications…*
  in the desktop list on a narrow bar. Each person has up to 20 in memory.
  The bell says how many you have not read, in your colour. On a monitor
  that several people are at it has a dot for each of them who has new ones.
  Where a narrow bar has no room for it there is a dot by the clock, or on
  the desktop list button. Opening the list clears that and dismisses
  banners on your own screen; pressing a banner counts as having read it.
  Click a live message to use its default action.
  A faded message can take you to its window if you still have access.
  The cross or Delete puts one away. *Clear all* removes your history up to
  the moment you opened the list.
  ***Do not disturb***, at the top of the list, is for you alone: your messages
  go to the list without a banner until you switch it off or qoo ends. What an
  app calls critical, questions, and what qoo has to say about something you
  did are still shown.
  Each entry shows when it arrived. If an app has several windows on
  the same connection you must be able to see them all then and now,
  and still have access to the original desktops. You can visit a window
  from an old message only when one original window remains and no
  other window is open on that connection.
  Messages addressed to a cursor alone stay with that person. Agents have
  only their own. What a service of the system sends is for the admins at the
  monitors. Qoo skips questions and ambiguous senders. What arrives while
  the screen is locked is in the list after unlock, and earlier messages are
  checked again then.
- **What is running.** The button beside the bell lists the windows on every
  desktop, the widgets, the agents with what each is doing, the people and where
  they are, and the programs that go on without a window: those started with
  qoo and those that somebody has started. Over it are the processor, the
  memory, the battery and the network. Click a window to go there, also when it is
  minimized or on another desktop; the cross, or Delete, closes it. It is in the
  menu of the bar too, in the desktop list on a phone, and in *Apps* when you
  type *running*, *tasks* or *activity*. It has what you may see elsewhere and
  no more: what others have started without a window is for admins, and an agent
  that asks with `qooctl running` finds itself and the windows that it may see.
  The machine is looked at while the list is open, every two seconds, and
  otherwise not at all but for the battery, once a minute.
- <a id="sound-and-brightness"></a>**Sound and brightness.** The keys for louder, softer
  and mute do what they say, for whoever presses them and whatever is open, and
  show the level on that screen for a moment. So does the key that mutes the
  microphone, and those for a brighter or darker screen where there is a
  backlight to change. The keys for play, pause, next and previous go to what is playing, or else to
  what last was, in any program that tells the desktop about it (as browsers and
  music players do); if nothing is, the app you are in gets them.
  Turn the wheel over the speaker in the bar to change the volume. A click on it
  has a slider, *Mute*, which output to use, the microphone, and what is playing with its
  buttons. *Sound…* is also in the menu of the bar and found by typing *sound* or
  *volume* in *Apps*. Everybody at the machine hears the same, so everybody there
  may change it, and admins from a screen of their own. Others elsewhere, and
  agents with a cursor on loan, cannot. What somebody plays is named only for those who may see
  its window. On the lock screen the keys for volume, mute and brightness work, and the
  others do not. For scripts there are `qooctl volume`, `mute` and `media`.
  qoo needs PipeWire (with `pipewire-pulse`) or PulseAudio for this. Without a sound
  output there is no speaker in the bar, and all else is the same.
- **Lock the screen** with `Mod+L`, *Apps → Lock* (search for *Lock screen*) or
  `qooctl lock`. Automatic locking is off by default. Set `lock_after` to a
  positive number of idle minutes to enable it. Activity on a screen of
  someone's own can also keep the session awake. The lock covers every
  screen and stops every cursor. No app hears a key or a click from anyone
  until the password is typed, on any keyboard. The password is your login
  password, checked through PAM. The demo password is `qoo`.
- **Monitor sleep** is off by default. In *Settings → General*, choose
  5, 10 or 30 minutes after the last input at the machine. From a script,
  use `qooctl set sleep_after 10` for ten minutes or `qooctl set sleep_after 0`
  to turn it off. The monitor stays on while someone watches the main
  screen remotely or a visible app asks to keep it awake. People on
  screens of their own can keep working while the monitor sleeps.
  Move the mouse, click or press a key to wake it. The waking click or
  key never reaches an app. On the lock screen the first key can start
  your password. Automatic locking follows its own schedule.
- **Displays**. Open *Settings → Screens* and find your monitor. Choose
  *Resolution…*, *Scale* (including fractional scaling for HiDPI) or *Rotation*.
  Hover over a scale to see how much will fit. *Refresh rate* appears when
  there is a choice. Press *Keep it* within ten seconds to keep a change
  across restarts. Otherwise qoo puts it back. The panel, title bars,
  launcher and cursors stay sharp at the new scale.

  To arrange displays or switch one off, open *Displays* (wdisplays) in Apps.
  Leave one on. A disabled screen has *Switch it on* in *Settings → Screens*.
  You can also use `wlr-randr` or another wlr-output-management program, or
  find the name with `qooctl outputs` and run a command such as
  `qooctl output HDMI-A-1 mode 2560x1440 scale 1.5`. Changes made with these
  tools survive a switch to another console and last until qoo ends.
- **In a virtual machine the screen follows its window**: make the window
  larger and there is more room, not a larger picture. The program that shows
  the machine has to tell it about its size (in UTM, *Resize display to window
  size automatically*, and [`tools/qoo-spice`](#in-a-virtual-machine) in the machine). *Settings →
  Screens* says whether the screen follows, and lets you choose a size of its
  own instead. It is drawn 60 times a second, also where the window asks for
  more. On a Mac with a sharp display, *Retina mode* in UTM and a scale of
  200% here give the sharpest text.

![Notifications in two cursors' colours, a display-settings window, and a third-party bar](docs/pieces.png)

*Each notification carries the colour of the cursor whose program sent it.
The orange cursor has opened wdisplays; the bar along the bottom is waybar,
listing qoo's windows.*

### Widgets

A clock, a to-do list, the news or a drawing can lie on the desktop itself, under the windows.
Open *Apps → Widgets* or right-click the desktop button in the bar and choose
*Add a widget…*. Pick an existing widget or describe one to make. Try it, have it
changed, and keep it or dismiss it. Everybody on that desktop can use a widget at
the same time, each with a pointer of their own.

Making and changing widgets requires Claude Code (the `claude` command). If it
is missing or signed out, Widgets explains what to do. Ready-made widgets still
work. Once setup is complete, you can make one without restarting qoo. If a
change fails, choose *Try again* when offered, or *Leave it* to keep the widget
you were trying.

Widgets are built separately. `./dev widgets bundle` puts them where qoo finds
them at its next start. See [`widgets/README.md`](widgets/README.md).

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

### Pictures of the screen

In *Apps*, type `screenshot` and choose *Take a screenshot…* to do the same as
`Print`. Apps closes before you take the picture. To look up the keys, type
`screenshot` in *Apps → Shortcuts*.

`Print` or `Mod+Shift+S` darkens the screen of whoever pressed it. Drag over an area,
click a window, or press Enter for all of it. Esc cancels. The picture goes on your own
clipboard. If you can open apps, it also goes into `~/Pictures`. Click the notification
to open the file. On a machine without `xdg-open`, the notification shows the folder
and file name instead. `Shift+Print`
takes the whole screen at once. An open menu stays open and can be in it.

Everybody chooses for themselves, two at one monitor included, and on a screen of your own
it works the same. On a phone, tap the desktop name in the bar and choose *Take a screenshot…*.
On a wider screen of your own, right-click an empty part of the bar for the same choice.
Drag with a finger or a mouse to select an area.
There are no pointers in the picture, and a window you may not see is a
grey box. A window is as it shows, with whatever is over it.

    qooctl screenshot 1                  # what Print does, for cursor 1: says the file
    qooctl screenshot 1 whole            # at once; or: window 5 | area X Y WIDTH HEIGHT

To run a command instead, enter it in *Settings → General → Screenshot* or set
`screenshot =` in the config file.

### What apps may ask for

Apps ask the desktop for a file, a picture of the screen or a screen to share through
`xdg-desktop-portal`. qoo comes with the settings for it
([qoo-portals.conf](share/xdg-desktop-portal/qoo-portals.conf)). The machine needs
`xdg-desktop-portal`, `xdg-desktop-portal-gtk`, and for sharing a screen
`xdg-desktop-portal-wlr` and PipeWire.

- **A file**: the dialog opens as one of the app's window, for whoever asked.
- **A picture of the screen**: qoo asks first, and then you choose as with `Print`. The app
  gets what you chose. For a colour you click it.
- **A screen to share**, in a call: qoo asks, and with several monitors you click the one.
  All of that monitor is shared, until you stop it in the app. One window cannot be shared yet.
- **Light or dark** comes from `gsettings` (`org.gnome.desktop.interface color-scheme`); qoo
  has no setting for it.

Only a person at the desk can answer, never an agent. An app that asks waits a minute.

### What starts with qoo

qoo starts what the machine and its apps have in `/etc/xdg/autostart`, and what you put
in `~/.config/autostart`, as other desktops do: an agent that asks for your password, a
program that keeps files in step. A file of yours stands in for the system's of the same
name. What is only for another desktop is left out, and so is `spice-vdagent`, which in a
virtual machine would add a pointer of its own. They belong to cursor 1, like what
`autostart =` in the config file starts. After *Restart qoo* they start again, unless one
is still running.

*Settings → General* lists them, with a switch for each. `autostart_apps = off` in the
config file leaves all of them alone.

Programs see `XDG_CURRENT_DESKTOP=qoo:wlroots`, so `OnlyShowIn=qoo;` in a desktop file
means this desktop. `scripts/hw.sh` gives the same to the session bus and to systemd, which
start some programs by themselves, and takes it back when qoo ends.

### Settings

**Settings** is in the launcher (and on `Mod+,`): a page drawn by qoo, for
the cursor that opened it.

- *General* has *Your shortcuts* (qoo's or a [Mac's](#a-macs-shortcuts)), the
  *Shortcut key*, *Terminal*, *Reopen apps*, *Often used apps first*,
  *Screenshot*, *Lock the screen* when nobody is here, *Monitor sleep* and,
  where available, *Share the clipboard* and *Start with qoo*. *Your
  shortcuts* is for your own keyboard alone; who is no admin has it on the
  page with who is here.
- *Appearance*: how windows look (see [below](#how-windows-look)), how fast
  things move and whether they move at all, the size of the pointers, the
  clock (12 or 24 hours, with or without the date), and the background (a
  style or a picture). All of it is seen at once.
- *Screens* has each display's resolution, scale, rotation and refresh rate.
  Type `resolution` in Apps to go straight there. On a screen of your own, the
  page says that its size follows your browser.
- *Mouse and keyboard*: how each mouse and touchpad moves, scrolls and clicks,
  what the keyboard writes and how fast a key repeats. See
  [below](#mouse-and-keyboard).
- *Desktops*: every screen's desktops, to name, colour, add and remove, and
  which of them are infinite.
- *Windows* has *Apps open at the size they last had*, the choice of a
  separate desktop for full-screen apps and the keys for snapping and pinning.
- *Qooers* offers *Open Qooers* and *Lend a cursor to an agent…*.
  Non-admins have just *Who is here* and *About*, *Screens* on a screen of
  their own, and *Mouse and keyboard* if they type on another computer, to say
  what is on its keys.
- *About* starts with what’s new. Choose *All changes by section…* for
  the rest of this version, or *Earlier releases…* for older ones. Type
  `what's new` in Apps to get here. The same notes are in
  [CHANGELOG.md](CHANGELOG.md).

![The Appearance page: how windows look, and how they move](docs/appearance.png)

What you choose takes effect at once and is kept in `~/.config/qoo/settings`
(or `$QOO_SETTINGS`), a file qoo writes. `qooctl set terminal kitty` does the
same from a script, and `qooctl settings` lists what has been set.

After a restart, *Welcome back* shows saved apps by desktop. Choose an app,
reopen everything or choose *Only mine* if offered. Windows return to their
previous positions where they fit. Choose *Not now* to decide later. Open **Apps**
and choose *Reopen apps* before typing to bring back the card. Its ×
forgets the list. Only admins can see and reopen other people's apps.
The apps still belong to whoever opened them originally. What comes back inside
each app is up to that app. Limits on a window come back with it, and an
admin can undo them in **Qooers**.

In *Settings → General* you can choose *Ask*, *In Apps* (it is there, and
nobody is asked) or *Off*. Every few seconds, if anything changed, qoo saves
the person, desktop, position and app ID in `settings.reopen` beside the
settings file (`settings.homes` for Home). Only apps picked by desktop entry
and terminals are saved. Commands, file names, window titles and the apps of agents
and guests are left out. *Off* clears the list.

If a screen is missing at startup, its apps are offered on the main screen,
on the same desktop number or the first one you can use. Limits from the
old desktop follow each window. If only one saved screen is missing and the
main screen is the only new one, it gets a copy of that screen’s desktops
and views. The original screen keeps its own settings for when it returns.

Each infinite desktop remembers where you were looking and how far you
had zoomed in or out. The main screen and each person's own screen keep
their views separately in `settings.views` (`settings.homes` for Home),
even with the offer to reopen apps turned off. If you move before an app comes back, its window returns
to its place on the desktop and your view stays where you put it.

An app opens as large as you last had it: with the size you gave its window, or
filling the screen. It opens where you ask for it, as ever. An app that remembers
its own size, or was started with one (`foot -w 900x600`), has that, and what
*Welcome back* brings goes to its old place. The sizes are in `settings.sizes`, by
person and app ID, for the last 200. Windows of agents and guests, dialogs, and
windows at Home or on a phone have no part in it. Turn off *Apps open at the size
they last had* in *Settings → Windows* (`qooctl set window_sizes off`) to stop that
and clear the list.

Your own file is `~/.config/qoo/config` (or `$QOO_CONFIG`), read at startup:

    # comment
    mod = super                  # or alt
    shortcuts = qoo              # or mac: what people start with. Each of
                                 # them can choose the other one in Settings
    terminals = my.terminal      # app ids of terminals that qoo does not know
                                 # as such (for a Mac's shortcuts)
    terminal = ghostty           # without this: the best that is installed
    wallpaper = ~/Pictures/wall.jpg   # a PNG or JPEG; or, without one:
    backdrop = ocean             # dusk ocean forest ember plum slate mist night
    clock = 24                   # or 12
    clock_date = on              # or off: the time alone
    animations = on              # or fast, or relaxed; or off: nothing
                                 # slides, grows or fades
    motion = full                # or less: things fade in place instead
    title_bars = regular         # or compact, or large
    title_buttons = right        # or left, the one that closes it first
    corners = round              # or slight, or square
    accent = regular             # the line in your colour around a window:
                                 # or subtle, or strong
    shadows = on                 # or off
    panel = on                   # or off
    pointers = separate          # or shared: every mouse drives cursor 1
    hardware_pointer = auto      # the monitor draws your pointer itself: in a
                                 # virtual machine; or on, or off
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
    keyboard_model = pc105       # XKB model of the keyboard
    keyboard_layout = us,de
    keyboard_options = grp:alt_shift_toggle
    keyboard_repeat = 30         # a second, of a key that is held; or off
    keyboard_delay = 400         # and after so many milliseconds
    output HDMI-A-1 mode 1920x1080@60 scale 1.5 pos 0 0
    output * scale 2             # every screen
    output Virtual-1 mode auto   # what the screen asks for itself (mode auto@120)
    autostart = waybar           # one line per program
    autostart_apps = on          # or off: nothing from ~/.config/autostart
                                 # and /etc/xdg/autostart
    share_clipboard = on         # in a virtual machine, with the computer that
                                 # shows it; or off
    joining = off                # or on: people can join from a browser, signed
                                 # in to Tailscale

`qoo -h` lists common environment variables. The environment
wins over what Settings kept, which wins over the config file, so
`QOO_MOD=alt qoo` does what it says. A script that only means to propose
something puts it in `QOO_DEFAULT_MOD` (or the same for any other setting),
which counts where nobody has chosen; `./dev host` proposes Alt that way.
For screens it goes by the word: with `scale` chosen in Settings, the `mode` of an
`output` line still holds. `qooctl set output.HDMI-A-1 "scale 1.5"` keeps the same
from a script, and without a value it is forgotten.

**To choose the default terminal**, go to *Settings → General → Terminal*.
If several are installed, pick one or type your own *Terminal command*.
Otherwise type the command in *Terminal*. Press Enter to save a command.
The same terminal opens from Apps, with `Mod+Enter` and for apps that need one.

Without a choice, qoo looks for the first installed terminal it recognizes in
`~/.config/qoo-xdg-terminals.list`, then `~/.config/xdg-terminals.list`.
Otherwise it tries Ghostty, kitty, Alacritty, WezTerm, foot, Ptyxis, GNOME
Terminal, Console, Konsole, Xfce Terminal, XTerm (with an X display) and
Debian's `x-terminal-emulator`, in that order. Where the terminal
has an option for it (Ghostty, WezTerm, Ptyxis, Xfce Terminal), every window
qoo opens is a process of its own: one process has one keyboard, so two people could not type
in two windows of it at once.

## How windows look

Around a window is a line in the colour of whoever is in it. If two people are
in it, each has a part of that line. A window nobody is in has a fine grey
one. Its corners are round, except where it fills a part of the screen, and it
has a soft shadow, a darker one if somebody is in it. An app that draws its own
title bar has its own corners, and the line goes around those.

*Settings → Appearance* has what somebody may want otherwise:

| | | in the config file |
|---|---|---|
| *Title bars* | *Compact*, *Regular*, *Large* | `title_bars` |
| *Buttons in them* | *Left*, as on a Mac, or *Right* | `title_buttons` |
| *Corners* | *Square*, *Slight*, *Round* | `corners` |
| *Line in your colour* | *Subtle*, *Regular*, *Strong* | `accent` |
| *Shadows* | on or off | `shadows` |

They count for everybody on the machine. What is in a window stays as large as
it was when title bars get higher or lower.

## Mouse and keyboard

**To change mouse speed**, open *Settings → Mouse and keyboard*, choose your device
under *Mice and touchpads* and adjust *Pointer speed*. Changes take effect at once.
Only supported options appear. Turn off *Acceleration* to move the pointer the same
distance however fast you move your hand. You can also change natural scrolling,
scroll speed and left-handed use, or press both buttons together for a middle click. A touchpad has *Tap to click*, where a right click is, and
*Off while typing* too. qoo remembers it by what the device is and where it is plugged in.
As they come, a touchpad scrolls the way your fingers go, as on a Mac, and a tap is a
click; the rest is as libinput has it. From a script it is
`qooctl device ID natural on speed 0.5`, and `qooctl devices` has the numbers.

In a virtual machine the pointer comes from the computer around it, which has seen to
speed and direction already. What you choose in qoo comes on top. The mouse of
somebody who looks from another computer is set there, and is not on the page.

**To add a keyboard layout**, open *Settings → Mouse and keyboard*. Under *Keyboard*,
choose *+ Add a layout…* and search by country or language. The keyboards at this
machine share up to four layouts. Each starts with the first and can switch separately. `Mod+Shift+Space` turns yours to the next
(`Ctrl+Cmd+Shift+Space` or `Ctrl+Option+Space` with a Mac's shortcuts), also on the lock
screen, and *Also switch with* adds `Ctrl+Space`, `Alt+Shift` or Caps Lock. Apps do not
get that key then, and some want `Ctrl+Space`, so it is not taken unless you say so.
With more than one layout the bar says which one is in use: a click turns to the next, a
right-click opens the page. With two people at one machine it goes by who typed last,
and is in their colour while their layouts differ.

Caps Lock can be Ctrl, Escape or nothing, and one key can be *Compose* (press it, then `'`
and `e` for é; not in qoo's own fields). A key that is held repeats 30 times a second
after 0.4 seconds. Change *Repeat a key after* and *How fast it repeats* on the same
page and hold a key down in *Try it here*.

Shortcuts work with any layout: with Ctrl or Command held, a key means what it does on
the first of your layouts with Latin letters, or on an American keyboard.

`keyboard_layout` (`us,gr` or `us,gr(polytonic)`), `keyboard_variant`, `keyboard_options`,
`keyboard_repeat` and `keyboard_delay` are the same settings in the config file and for
`qooctl set`. The page changes only the options it has a row for and leaves others alone.
You can also give the XKB model in the config file or with `qooctl set keyboard_model pc105`.
At startup, `XKB_DEFAULT_MODEL`, `XKB_DEFAULT_LAYOUT` and the like in the environment
come first, then what was chosen in Settings, then the config file.

**On another computer** the keys are those of that one. VNC viewers send which key it was,
and it is read as on an American keyboard. If the wrong letters come, choose *Your
keyboard* on the page, or `qooctl person ID layouts de` (`default`: as it comes). That is
for your own keys and kept with your name. Leave it alone if the letters are right:
some viewers, and the keyboard on a phone's screen, already send the letter itself.

What is plugged into the machine is for admins to set, like its screens.

## Keys and mouse

`Mod` is **Super** on real hardware and **Alt** in the demo (`QOO_MOD=super|alt`).
A shortcut acts for the cursor whose keyboard pressed it. While that writes another
alphabet, its letters are where the keyboard's other layout has them, or an American one. With a Mac in your hands, choose [a Mac's shortcuts](#a-macs-shortcuts).

**Finding a window.** Type part of what it or its app is called into *Apps*: up to
five open windows are among what is found, each with its app and its desktop, and
**Enter** goes there. What starts an app goes on doing that: the start of an app's
name, or of a word in it, keeps the apps first, and so does a command. `foot` opens
a terminal; `invoice` goes to the invoice that is open.

On a screen of your own you find what you may see on any desktop that is open to
you, and only your view moves. *view only* marks a window you cannot type
into; *put away* is one that comes back when you go there. Whoever may open no
apps where they are can still search with the shortcut. *Apps* on a monitor is
before everybody who looks at that: what is not on the desktop that is showing
is found there only if nothing was said of who may see it, or its desktop.
A row stays put if a window changes name. If it closes, the row reads
*This window is not there any more* and does nothing.

In `qooctl launcher CURSOR`, `windows` has them (`gone` for a closed window) and
`results` the apps. `categories` are those beside the list, `category` the one that is
chosen, and `sections` says at which row each begins in *All apps*. `first_window` is
the row of the first window (−1: there is none); it, `selected` and `run_row`
count all rows from zero.

**Going from window to window.** Hold `Mod` or `Alt` and press `Tab`: after a moment
the windows come up as small live pictures, in the order you last used them. `Tab`
goes forward. `Shift+Tab` and `` ` `` go back. You can also choose a window with
the arrows, the wheel or the pointer. Release the modifier to switch to it.
`Escape` leaves things as they were. Minimized windows are among them and come back,
and those on other desktops of the screen come last, under a line of their own. A
quick tap shows nothing and takes you to the window before this one, and back.
Each cursor has an order of its own, and two people can both have theirs open. On a
screen of your own it has the windows at Home and those on the shared desktops.
`qooctl launcher CURSOR` says what is in it (`"kind":"switcher"`).

| | |
|---|---|
| `Mod+Space` or `Mod+D`, or right-click the desktop | my launcher |
| `Mod+Enter`, or double-click the desktop | open a terminal |
| `Mod+Q` | close my focused window |
| `Mod+Tab`, or `Alt+Tab` | the window I was in before. Held: all my windows, the last used first |
| ``Mod+` `` | the same among the windows of the app I am in |
| `Mod+Ctrl+Left`, `Mod+Ctrl+Right` | the desktop before / after, on the screen my cursor is on |
| `Mod+Ctrl+1` … `9` | go to that desktop |
| `Mod+Ctrl+0` | on a screen of my own: home. (`Left` from the first desktop leads there, too) |
| the same with `Shift` | …and bring the window I am in |
| `Mod+Ctrl+Up` or `Mod+W` | all desktops at once; again, `Mod+Ctrl+Down` or Escape to go back |
| three fingers on a touchpad | sideways: the desktop before / after; up: all desktops; down: back |
| `Mod+Shift+Left` / `Right` / `Up` / `Down` | send my window to the next screen that way; on an infinite desktop, move the view |
| on an infinite desktop: drag its empty part, or the wheel there | move the view |
| `Mod`+wheel, `Mod+plus`, `Mod+minus`, or a pinch | zoom in and out |
| `Ctrl`+wheel or a browser pinch starting on empty space | zoom the infinite desktop at the pointer |
| `Mod+0` | see everything; again for 100% |
| `Mod+Up` or `Mod+F` | maximize / restore |
| `Mod+Shift+F` | full screen, on a desktop of its own; again to go back |
| `Mod+Left`, `Mod+Right` | fill the left / right half. Repeat to restore unless there is room for thirds |
| `Mod+Up`, `Mod+Down` from a half | the top / bottom quarter on that side, then all of the top / bottom; back the other way |
| `Mod+Left`, `Mod+Right` again, on a wide screen | a third instead of the half, then the next one |
| `Mod+P` | keep my window on top of the others; again to stop |
| `Mod+Shift+P` | stop showing my window on every desktop |
| `Mod+,` | Settings |
| `Mod+Shift+Space` | the next keyboard layout, if there is more than one |
| right-click a desktop button, title bar, panel button or pill | its menu |
| `Mod+Down` | restore; if already floating, minimize (`Mod+M` always minimizes) |
| drag a title bar, or `Mod`+drag anywhere | move a window |
| drag a window edge, or `Mod`+right-drag | resize |
| `Mod+1` … `Mod+9` | send **this keyboard** to cursor N. With no such cursor here the app gets the key |
| `Mod+Shift+1` … `9` | send **the mouse I last used** to cursor N |
| `Ctrl+Alt+Super+1` … `9` | send this keyboard to cursor N, creating one if needed. Add `Shift` to send the mouse instead |
| `Print` or `Mod+Shift+S` | [take a screenshot](#pictures-of-the-screen) of an area, a window or the screen |
| `Shift+Print` | the same of the whole screen, at once |
| the keys for volume, mute, brightness and play | [the machine's](#sound-and-brightness), whoever presses them |
| `Mod+L` | lock the screen |
| `Mod+Shift+E` | quit qoo (with windows open, it asks first) |
| `Ctrl+Alt+F1` … | switch virtual terminal (real hardware; not while locked) |

### A Mac's shortcuts

With *Settings → General → Your shortcuts* on **Mac**, a keyboard does what
somebody coming from a Mac expects. It is each person's own choice, for their
keyboard: two people at one machine can differ. `shortcuts = mac` (or
`QOO_DEFAULT_SHORTCUTS=mac`) has everybody start with it, and
`qooctl person ID shortcuts mac` (`qoo`, `default`) sets it for somebody. What a
program types with `qooctl key` stays what it says. *Command* is the key that
elsewhere is called Super or has a window on it, and *Option* is Alt.

**In apps, Command does what Ctrl does elsewhere**: `Cmd+C`, `V`, `X`, `Z`, `A`, `S`,
`F`, `T`, `N`, `W`, `R`, `P`, `Cmd+plus`, a click with `Cmd` and so on. To the app
it is a Ctrl key that goes down and comes up, so a link in Ghostty or VS Code lights
up as soon as `Cmd` is held. Control stays Control. And beyond that:

| | |
|---|---|
| `Cmd+Left`, `Cmd+Right` | the start / end of the line (`Home`, `End`) |
| `Cmd+Up`, `Cmd+Down` | the start / end of everything (`Ctrl+Home`, `Ctrl+End`) |
| `Option+Left`, `Option+Right` | a word back / on (`Ctrl+Left`, `Ctrl+Right`) |
| the same with `Shift` | …and select |
| `Option+Backspace`, `Cmd+Backspace` | delete the word / the line up to here |
| `Cmd+Shift+[`, `Cmd+Shift+]`, `Cmd+Option+Left` / `Right` | the tab before / after (`Ctrl+PageUp`, `PageDown`) |
| in a browser: `Cmd+1` … `9`, `Cmd+[`, `Cmd+]`, `Cmd+Option+I` | that tab, back, forward, the developer tools |

**In a terminal** `Cmd+C` and `Cmd+V` copy and paste (`Ctrl+Shift+C`, `Ctrl+Shift+V`),
and `Ctrl+C` still ends what runs there. `Cmd+T`, `N`, `W`, `F`, `A` are that
terminal's own (`Ctrl+Shift` with the letter), `Cmd+plus`, `minus` and `0` size the
text, `Cmd+1` … `9` pick a tab, `Cmd+K` clears the screen and `Cmd+Backspace`
the line. In foot, which has no tabs, `Cmd+T` opens a window and `Cmd+W` closes it.
Any other chord with `Cmd` does nothing there: with Ctrl it would be for what
runs in the terminal, and `Ctrl+D` ends a shell. qoo knows terminals by their app
id (foot, Ghostty, kitty, Alacritty, WezTerm, GNOME Terminal, Console, Ptyxis,
Konsole, Xfce's and more); `terminals =` in the config file adds others, with
spaces between them.

**qoo's own** are where macOS has them, and else on `Ctrl+Cmd`:

| | |
|---|---|
| `Cmd+Space` | *Apps* |
| `Cmd+Tab`, or `Option+Tab` | the window before this one, or all of them while held |
| ``Cmd+` `` | the same among the windows of this app |
| `Cmd+Q` | close this window. (Not the whole app: some of its windows may be somebody else's) |
| `Cmd+M`, `Cmd+H` | minimize |
| `Cmd+,` | *Settings*, of qoo |
| `Cmd+Shift+3` | a picture of the whole screen, at once |
| `Cmd+Shift+4`, `5` | a picture of an area, a window or the screen |
| `Ctrl+Cmd+F` | full screen; with `Shift` as large as the screen |
| `Ctrl+Cmd+Left`, `Right`, `Up`, `Down` | halves, quarters, maximize, restore |
| `Ctrl+Left`, `Ctrl+Right`, `Ctrl+1` … `9` | desktops; with `Shift` this window comes along |
| `Ctrl+Up`, `Ctrl+Down` | all desktops at once, and back |
| `Ctrl+Option` with the same keys | the same, where something else takes those |
| `Ctrl+Cmd+Q` | lock the screen |
| `Ctrl+Cmd+Shift+Space`, `Ctrl+Option+Space` | the next keyboard layout, if there is more than one |
| `Cmd+Shift+Q` | quit qoo |
| `Ctrl+Cmd`+drag, right-drag, wheel | move a window, resize it, zoom |
| `Ctrl+Option+Cmd+1` … `9` | send this keyboard to cursor N |
| `Ctrl+Cmd` with any other key of the list above | what `Mod` with that key does |

**In a virtual machine on a Mac**, macOS and the app around the machine see each
key first. In UTM, as long as the machine has not captured the input, macOS keeps
`Cmd+Tab`, `Cmd+Space` and `Ctrl` with an arrow, and UTM's own menu may take
`Cmd+Q`, `W`, `H` and `M`. Once it has, all of them arrive. `Ctrl+Option` captures and
lets go; *Settings → Input* in UTM can have it happen in full screen or whenever
the window is in front, and can move that to `Cmd+Option`, which you need for the
chords with `Ctrl+Option` here. Leave *Control, Option and Command keys* there as
they are: qoo tells them apart itself.

**In a browser on a Mac**, macOS keeps `Cmd+Tab` and `Cmd+Space`, and the browser
keeps `Cmd+Q`, `W`, `T`, `N` and some more. The others arrive. `Option+Tab` switches
windows there, and a window's buttons and menus do the rest.

## In a virtual machine

UTM, virt-manager and GNOME Boxes show a machine in a window by way of SPICE, and need a
program in the machine for what goes beyond a picture and keys. For qoo that is
`tools/qoo-spice`, in place of `spice-vdagent`. Run this in the machine:

    sudo scripts/install-spice

What runs is a copy that belongs to root, so an update of qoo does not replace it. When there is
a newer one, a notification says so, with the command: the same one again. Until you run it, the
older copy goes on working with the newer qoo. The other way round works too.

From then on the screen can follow the window, and there is **one clipboard with the
computer around it**. Copy on the Mac and paste in qoo, or the other way round: text, exactly
as it is, and pictures. In UTM, *Enable Clipboard Sharing* has to be on (the machine's
settings, *Sharing*). UTM looks once a second whether something was copied on the Mac, so
give it that second.

- It is the clipboard of whoever has the keyboard and mouse of that window. If you have sent
  the two to different cursors, it is that of the one with the keyboard. Anybody else, in
  a browser, with a mouse of their own, or an agent, keeps theirs: what they copy does not go
  to the Mac, and what comes from the Mac is not on it.
- There is nothing of this on a machine with a screen of its own: qoo refuses it unless the
  keyboard or the mouse is that of a virtual machine (QEMU, VirtualBox, VMware, Parallels, Apple).
- What is copied on the Mac is fetched when somebody pastes it here. What is copied here is
  sent at once, since UTM asks for it at once. So whatever you copy in qoo is on the
  Mac's clipboard as well.
- What a password manager here marks as a password does not go to the Mac. Nothing
  goes either way while the screen is locked.
- Files are not copied, only text and pictures, up to 100 MB. Of a copy that has both, text goes.
- *Settings → General → Share the clipboard* turns it off, and so does
  `qooctl set share_clipboard off`. The switch is there while something is there to share with.
  The pointer does not depend on it.

The window says where your hand is in pixels of its picture. How large that picture is,
`qoo-spice` hears from qoo, and again at once when it changes: with the window, or when you choose
another size in Settings. If the machine has several monitors, that pointer moves on the first. A
second qoo that runs in a window in the machine has no part in this.

**Somebody else, or you from the Mac's browser,** comes in as on any other machine: with
Tailscale in the virtual machine and on the device they use, and *Settings → Qooers → People can
join from a browser* ([more](#5-everybody-with-a-screen-of-their-own)). The address is the
virtual machine's own in Tailscale. So it stays the same when UTM gives the machine another one,
and it does not matter whether UTM's network is *Shared* or *Bridged*.

`qoo-spice` is a user's program and not root's, and needs nothing but Python. If it stops, the
pointer goes on as QEMU's own, and it is started again. `journalctl -u qoo-spice` has what it says.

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

Remote viewers plug into the same model: qoo implements the standard
virtual-pointer, virtual-keyboard, screen-capture and transient-seat
protocols, so `wayvnc -t` gives each viewer a seat of its own, which qoo turns
into a cursor.

## Why this foundation

qoo is written in C using **wlroots 0.19**. It provides a headless backend
for tests, screen capture and synthetic input. For more background, see
[this survey of multi-seat Wayland](https://blinry.org/multi-seat-wayland/).

## What is not there yet

- **[Mac windows](mac/README.md)** are an opt-in alpha. See the test table
  for what has been tried on a real Mac.
- **Xwayland** (X11-only apps), touch, tablets, input methods.
- **Third-party screen lockers** (swaylock and others use a separate
  protocol). Only the built-in lock is supported. Of an app's notification
  actions only the default action (a click) is offered.
- **Settings** reads the pointer theme and whether the panel is on from the
  config file at startup only. A picture background is a PNG or JPEG (no
  WebP or SVG), one for every screen and desktop. Screen mirroring is
  unavailable. In a Settings text box, type, use Backspace and press Enter.
  Cursor keys and paste are unavailable.
- **Desktops**: no dragging a window onto a desktop in the panel (in the view
  of all desktops, yes), no reordering, and third-party bars cannot show or
  switch them (they can list the windows on the desktop that is showing).
  Desktops made for full-screen windows are not remembered between runs.
- **Touchpad gestures** are qoo's own: apps are not told of swipes and
  pinches. Both have been tried by command (`qooctl swipe`, `qooctl pinch`),
  not yet on a real touchpad.
- **Infinite desktops** above 100% enlarge the existing picture. Apps
  draw at the same resolution.
- **Two people at one monitor** or on one VNC share see the same desktop.
  Use [a screen of your own](#5-everybody-with-a-screen-of-their-own) for
  separate views. Those screens have their own notifications and panel but
  lack third-party bars and drag-and-drop between desktops.
- **Icons** that are only there as SVG are drawn by `rsvg-convert` (`librsvg2-bin`),
  once each, into `~/.cache/qoo/icons`. Without that program, those apps
  get a lettered tile.
- **Software rendering** is the default for `./dev hw`. It uses Pixman
  unless you set `WLR_RENDERER`, and also when what you set does not start.
  With `gles2` on an Intel card, opening the overview took less than half the
  processor time. But people watching a changing window on screens of their
  own got 32 pictures a second instead of 57, and the limit on memory for
  pictures does not count there.
  Two cores share the largest pictures (all desktops, an infinite one);
  `QOO_CORES` says how many there are to be.
  The graphics card is given only what is new in each picture. In a virtual
  machine (virtio-gpu) Linux before 7.4 still sends all of it on to the
  host each time.
- **Hardware coverage.** qoo has run on a real monitor from a console login.
  The automated tests drive cursors through the control socket and VNC,
  with virtual screens. They do not exercise physical mice, keyboards or
  multiple physical monitors.
- The buttons on a title bar that an app draws are the app's, and look and lie as
  it wants them (GNOME's apps, VS Code until it is told otherwise). qoo adds a
  frame and a tab with who is in it; it cannot take the app's bar away.
- Two people can type in two windows of one program at once, and most programs
  keep them apart (Firefox, Chromium, GNOME's Files and LibreOffice Writer do).
  LibreOffice Calc can put the first letter after a change of person in the other
  one's cell. A script that changes windows and presses a shortcut in the same
  moment should wait a few milliseconds between the two.
- With screens of different scales, the shell is drawn for the densest one
  and scaled down on the others.

Two things to know about the lock screen. It is as strong as the session
around it: under `./dev hw` the text console qoo was started from is still
logged in behind it, so treat it as a privacy curtain rather than a vault
until qoo is started by a login manager. And if the password cannot be
checked (an account with no password, say), the way out is `qooctl quit now`
from an SSH session. That loses unsaved work.

## Layout

Run the headless end-to-end tests with `./dev test`. To select tests, give
part of a name, as in `./dev test test_homes_first_visit`. Inside the dev
container the same command is `python3 tests/run.py test_homes_first_visit`.
To split a run among containers, see [tests/parts.py](tests/parts.py).
GitHub runs them for every push and pull request, and those of the widgets, the
Mac viewer and the browser page beside them: [.github/workflows/check.yml](.github/workflows/check.yml).

Add a test to the file for its subject in [tests/cases/](tests/cases/).
Import it in [tests/run.py](tests/run.py) and add it to `TESTS` there, in
the order it should run. Keep helpers beside the tests that use them.
Helpers used by several subjects go in [tests/support.py](tests/support.py).

Before and after a change to how something is drawn, or to what is kept:

- [tests/speed.py](tests/speed.py) does the same scenes each time (typing, carrying a
  window, the view of all desktops, lists) and says what they cost: processor time, how
  many pictures, how much of each was new, how much went to the graphics card. Keep the
  numbers with `--save`, and see them beside the next ones with `--against`.
- [tests/scenes.py](tests/scenes.py) takes pictures of the same scenes and says how they
  differ from those of another version, or of another renderer.
- [tests/growth.py](tests/growth.py) lets everything come and go hundreds of times and
  says what is left of it. With `ASAN_OPTIONS=detect_leaks=1` and
  `LSAN_OPTIONS=suppressions=tests/leaks.supp`, every test on the sanitizer build also
  fails if memory was lost.
- [tests/long-life.py](tests/long-life.py) follows one session through repeated visits,
  window changes and widget removals. Each round it measures qoo, the widgets hub,
  the door and the gate. Build qoo and the widgets in `qoo-widgets-dev`, then run
  `python3 -Bu tests/long-life.py` there. Compare later rounds once the caches have
  filled. Use `--skip visitor`, for example, to leave out the visits.

All four go by `qooctl stats`. Whoever sets something in motion can ask
`qoo_output_slow()` whether that screen keeps up.

A graphics card can refuse a picture, being busy still, and is asked again soon. For each
screen, `refused` says how often, and for those `taken` later how many milliseconds that
was. `after_flip` says how soon after the monitor had the picture before the card was
asked, for the pictures that it took and those that it refused. If only the soonest were
refused, it was not done yet with the one before.

### The compositor

    src/main.c       starting the compositor, running the event loop and shutting down
    src/qoo.h        the server, its screens, cursors and windows, and how they fit together
    src/config.c     the config file and settings kept between sessions
    src/ipc.c        control socket
    src/log.c        keeping the logs of qoo and its adapters within size limits
    src/text.c       JSON strings, and numbers and names from outside
    src/stats.c      what there is of everything, and what drawing costs (qooctl stats)

### Cursors and input

    src/cseat.c      private seat per app; the registry filter that hides them
    src/cursor.c     cursors: pointer routing, focus, move/resize, edge snapping
    src/input.c      devices → cursors, shortcuts, synthetic keyboards
    src/devices.c    which mouse is whose, and what comes back after it was unplugged
    src/hands.c      telling an app whose cursor sent it input
    src/keys.c       what a key means
    src/layouts.c    what the keyboards write, the layout each is at, and how fast they repeat
    src/mice.c       how each mouse and touchpad moves, scrolls and clicks
    src/mackeys.c    a Mac's shortcuts, for whoever has chosen them
    src/vkbd.c       keyboards that a program is, such as a VNC server's
    src/pointer.c    the pointer images, and the theme written from them
    src/hwcursor.c   the pointer a monitor draws itself
    src/clipboard.c  per-cursor clipboards
    src/cliplink.c   one clipboard with the computer that shows this one in a window, and
                     how big the screen is that it shows
    src/drag.c       dragging from one app to another across their private seats

### Windows and desktops

    src/toplevel.c   windows, frames, tiling, who a new window belongs to
    src/sizes.c      how large each person last made the windows of an app
    src/hang.c       detecting apps that stop answering and offering to force them to quit
    src/frame.c      title bars, edges and corners of windows, and who is in
                     one whose app draws its own title bar
    src/shade.c      the shadows of windows, menus and notifications
    src/ring.c       a line around something that is chosen, and where a window would go
    src/switcher.c   from window to window with Tab
    src/layer.c      layer-shell clients: third-party bars, wallpapers, launchers
    src/foreign.c    window list for taskbars, focus requests, dialogs of other programs, idling
    src/desktop.c    desktops, and which screen a window belongs to
    src/view.c       desktops kept going out of sight, for programs working there
    src/plane.c      infinite desktops: the view, zoom, and the map
    src/overview.c   all desktops at once, previews of one, touchpad swipes
    src/anim.c       animations, and the live copies of windows they move
    src/wallpaper.c  desktop background
    src/widget.c     widgets: windows that lie on the desktop, and the door they come by

### Screens, drawing and pictures

    src/output.c     screens: modes, scale, position; virtual screens
    src/screens.c    what is chosen for each screen, and following the window of a machine
    src/sleep.c      putting monitors to sleep and waking them while the desktop keeps running
    src/draw.c       text, canvases
    src/buffers.c    memory for the pictures of screens
    src/paint.c      drawing them with the processor, on several of its cores
    src/shot.c       pictures of a screen: drawing them, and what must not be in them
    src/pick.c       pictures people take: choosing an area, a window or a screen
    src/portal.c     apps that ask for a picture, a colour or a screen to share

### Apps and the desktop shell

    src/shell.h      what the panel and launcher share
    src/panel.c      the panel
    src/launcher.c   per-cursor launchers
    src/apps.c       installed apps (.desktop files), categories, search, icons
    src/svg.c        icons that are drawings, made into pictures by another program
    src/often.c      which apps somebody starts most
    src/terminal.c   the terminal that qoo opens, and how each is told what to run
    src/autostart.c  what starts with qoo
    src/exit.c       asking apps to close before qoo quits or restarts, and waiting for them
    src/exitnote.c   the note in the corner that says what it is waiting for
    src/reopen.c     remembering which apps and terminals to offer to reopen after a restart
    src/back.c       pictures of the desktops as they were before a restart
    src/notify.c     notifications (the org.freedesktop.Notifications service)
    src/running.c    what is running: windows, agents, people, programs, the machine

### Menus and settings

    src/sheet.c      opening sheets, building rows, handling input and reporting to the control socket
    src/sheet.h      rows and other definitions shared by the sheet files
    src/sheetdraw.c  measuring and drawing sheets, including where a click lands
    src/sheetact.c   checks and actions when someone chooses a row
    src/menus.c      right-click menus, lists from the bar and the Reopen apps card
    src/settings.c   Settings pages and what their controls change
    src/inputs.c     the Mouse and keyboard page of Settings
    src/lend.c       Lend to an agent, Controlplaine installs and adapters
    src/qooers.c     the Qooers app: who is here, and what each of them may do
    src/qooers.h     controls and drawing shared by Qooers and Mine
    src/mine.c       Mine: what somebody has open, and who else may use it

### Sound, power and locking

    src/sound.c      volume, mute and media keys, the Sound sheet, qooctl volume
    src/sound.h      what the sound controls, sound server and media players share
    src/pulse.c      talking to the sound server, without waiting for it
    src/media.c      what is playing, and telling it to pause or go on (MPRIS)
    src/level.c      how loud or bright it is, over the screen for a moment
    src/power.c      switching the computer off, and how bright its screen is, by logind
    src/lock.c       the lock screen

### People and shared screens

    src/people.c     qooers: who is here, who has been, what they are called
    src/signin.c     matching a signed-in account to a person
    src/access.c     who may do what with which window
    src/showout.c    showing somebody out, or removing them, whoever they are
    src/home.c       a person's own desktop, independent of the monitors
    src/homestore.c  keeping track of who has a home between sessions
    src/visit.c      visiting somebody's home from a monitor
    src/audience.c   a desktop as somebody else sees it
    src/audience.h   what a viewer sees, shared by audience.c and own.c
    src/guest.c      the pointer and keys of somebody who may use windows there
    src/joining.c    the switch for coming in from a browser
    src/own.c        a screen of somebody's own: where they look from, its bar
    src/capture.c    copying just what changed on a viewer's screen for VNC

### Agents

    src/grant.c      cursors lent to programs: what such a connection may do
    src/door.c       the socket (or container) that an agent's programs run behind
    src/launched.c   which window came of a program an agent started
    src/after.c      what changed after an agent's action

### Tools, tests and scripts

    tools/qooctl     control-socket client (also a Python module)
    tools/qoo-mcp    a cursor for Claude Code, Codex and others that speak MCP
    tools/qoo-spice  in a virtual machine: the size, the pointer and the clipboard of its window
    tests/run.py     test list and runner, with screenshots in tests/out/
    tests/support.py shared sessions, clients and helpers
    tests/cases/     end-to-end tests by subject
    share/           settings for the machine's own services, part of the bundle
    scripts/         demo, agent, bundle and real-hardware launchers
    scripts/qoo_origin.py  checks that a connection to qoo-share or the demo came from its own page
    scripts/qoo-door the one address: a web server that gives everybody a screen
    scripts/qoo-gate the way in to it from other machines, which knows who comes
    collaboration/   the page it serves
    widgets/         widgets: what runs them, the library, and what makes new ones

## Licence

MIT. See [LICENSE](LICENSE).
