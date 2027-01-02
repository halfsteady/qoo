# qoo

qoo is a Linux desktop where **each cursor has its own keyboard focus**.
Two people can type in different windows at once. An agent can work on
another desktop while you keep yours in view.

[Try the demo](#try-it) · [Run locally](#2-on-this-machines-own-screen-with-real-mice-and-keyboards) · [Host a session](#5-everybody-with-a-screen-of-their-own) · [Shortcuts](#keys-and-mouse) · [Agents](#4-lending-a-cursor-to-an-agent) · [Development](#layout)

**Before sharing your own session**, remember that apps run under your
Linux account. They can use your files and browser sign-ins. Separate
qoo Homes can share the same browser profile. Read
[Who may do what](#who-may-do-what) before inviting anyone.

## Try it

Start on a machine with Docker running and a browser or VNC viewer.
Use an account that can run `docker info` without sudo. To get a writable
checkout, use Git from a directory whose path contains no spaces. Skip
these commands if you’re already in the checkout.

    git clone https://github.com/halfsteady/qoo.git
    cd qoo

**The demo has no password.** It listens on localhost and, if available,
your Tailscale address. Anyone who can reach it can use it. Run it only
where you trust everyone with access.

    ./dev image        # once, and again after updates
    ./dev demo

The build writes to `build/` in your checkout. The running demo mounts
the checkout read-only.

1. Follow the printed browser link. Click **Apps** or right-click an empty
   spot on the desktop. Type `terminal` and press Enter.
2. Drag the terminal by its title bar to the left edge. It fills the left half.
3. Open the same link in a second tab. Open another terminal there and
   drag it to the right edge. Type in each tab. Switch back and keep typing
   without clicking. Each cursor remembers its own window.

![Blue searches Apps while an orange agent types in another window](docs/desktop.png)

To see both cursors work at once, use a second device or run `./dev agent`
in the original terminal. A scripted cursor types in its own terminal for
a minute. You can also [drive a cursor yourself](#3-from-a-script-or-an-agent).

Unlock the demo with `qoo` and Enter. Run `./dev demo stop` when done.
Starting another demo closes this one’s windows too.

In the examples below, run `./dev` commands from the checkout. For
`qooctl` commands use a terminal inside a bundled session (Python 3
required), or replace `qooctl` with `./dev ctl` to control the running demo.
Some commands need a local screen or admin permissions.

For your own files and apps see [hosting a session](#5-everybody-with-a-screen-of-their-own).
[Mac windows](mac/README.md) are experimental. See [hardware coverage and
other limits](#what-is-not-there-yet) before using qoo as your everyday desktop.

<a id="1-from-another-computer-browser-or-vnc"></a>

### From another computer (browser or VNC)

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

<a id="2-on-this-machines-own-screen-with-real-mice-and-keyboards"></a>

### On this machine's own screen, with real mice and keyboards

**Check the host first.** Both `./dev hw` and `./dev host` run the bundle
directly on Linux. The current image builds it on Ubuntu 26.04. It needs
the host’s glibc, PAM and systemd libraries. On Debian 13 the bundle fails
with `GLIBC_2.43` missing. Use the Docker demo there.

On minimal Ubuntu, install Python 3, keyboard layouts and Compose data.
Omit `sudo` for the package commands if already root.

    sudo apt update
    sudo apt install python3 xkb-data libx11-data

Log in as your regular user with a writable `$XDG_RUNTIME_DIR`. Run
`./dev image` if you skipped the demo. Check the bundle without taking
over the display. Press Ctrl+C to stop.

    ./dev bundle
    ./dev hw --headless

Log in on the machine's text console and run `./dev hw` from this checkout
with that console on screen. You need an active local session on `seat0`
with `loginctl` and systemd-logind. Run qoo as the logged-in user.

With two mice and keyboards, **move your mouse, then type**. Repeat with
the other pair. A new mouse can have its own cursor or share yours. A keyboard
joins the most recently moved cursor without a keyboard. If the pairings
are crossed, `Super+2` sends that keyboard to cursor 2, and
`Ctrl+Alt+Super+2` does so even if there is no cursor 2 yet. If a shortcut
creates a pointer by mistake, choose *Put it back* on the card. See
[Keys and mouse](#keys-and-mouse).

For a second mouse, choose *It is mine* to share a pointer or *Somebody
else’s* for a separate one. qoo remembers the choice. A laptop’s built-in
touchpad and pointing stick share a pointer, as do a virtual machine’s
tablet and mouse. In *Qooers*, a person’s page lists their devices.
*Own pointer* gives a mouse its own cursor.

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

Closing a terminal can stop a running job. qoo asks terminals to close
last, when the exit can no longer be cancelled. It waits at most two
seconds for them. It recognizes foot and apps whose desktop entry lists
`TerminalEmulator` as a category. Mac windows shown through the viewer
stay open on the Mac.

`qooctl quit` and `qooctl quit restart` ask apps to close their windows.
They return 0 when qoo ends. If qoo stays open, they return 1 and say why,
naming only the apps you may see. To check progress from another terminal,
run `qooctl quit status`. To close everything immediately, use
`qooctl quit now` or `qooctl quit restart now`. **Unsaved work will be lost.**

**Apps** lists local programs with a `.desktop` file, plus *Thunar File
Manager*, *Mousepad*, *Ristretto Image Viewer*, *Galculator* and *Displays*.
Those five run in the dev container with your home directory mounted.
They see your real files and keep settings in your `~/.config`. Their
notifications have no cursor colour because the container hides the sender.

**Adding a screen.** In a terminal inside qoo, run one of these commands.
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

When Docker is absent, `qoo-share` uses local wayvnc and noVNC. On Ubuntu
or Debian, install them from an account with package installation rights.
Run the commands as root if `sudo` is unavailable, omitting `sudo`.

    sudo apt update
    sudo apt install --no-install-recommends wayvnc novnc

These packages provide the VNC server and browser client. You still need
a working qoo session. Without Docker, `--tailnet` requires `--door` and
sign-in.

<a id="5-everybody-with-a-screen-of-their-own"></a>

### Everybody with a screen of their own

**Invite only people you trust with your computer.** Apps run as you, with
your files and network access. Two people who open the same browser profile
share its sign-ins, even on separate qoo desktops. A terminal lets someone
run commands as you. Read [Who may do what](#who-may-do-what) before inviting
anyone.

**Start a session without a monitor.** On Linux with Docker, Python 3 and
Tailscale and a [compatible host](#2-on-this-machines-own-screen-with-real-mice-and-keyboards),
run `./dev image` once and after updates, then `./dev host`.
Save your work before running `./dev host stop` or starting another
`./dev host`. Both close your apps. If the bundle or sharing checks fail
before the old session stops, it keeps running.

**Share a session already on your screen.** In a bundled session with
`qoo-at-login` and `qoo-share` on the path, an admin at the machine can
turn on *Settings → Qooers → People can join from a browser* or use
*Qooers → Invite…*. The switch starts off. Once enabled, it follows changes
to your Tailscale address and stays on after a restart. Only one session
can use the default ports at a time. With no Docker installed, this uses
the machine’s wayvnc and noVNC. In that case signed-in sharing has
no local VNC port.

- Open *Qooers → Invite…* for the address and *Copy it*. If sharing cannot
  start, the page explains what’s missing.
- Turning the switch off ends **all** sharing of this session, including
  shares started by hand. qoo asks first if anyone is connected. Even an
  admin using the main screen from a browser cannot operate the switch.
- From a script, `qooctl address` reports the address or problem.
  `qooctl set joining on` starts sharing and `qooctl set joining off` stops
  it **without confirmation**.

**Connect.** On another device signed in to Tailscale as you, open the
printed browser link (port 6082 by default). The host’s own browser
cannot identify a visitor. With `./dev host`, you can use a VNC viewer
on the host at `localhost:5902` without a password.

Choose *Open my view* or *Return to my view*. New visitors start on
[Home](#home-a-desktop-of-your-own). Pick a desktop in the bar to visit it.
You can switch desktops and zoom independently. On a shared desktop you
see each other’s pointers and can work in the same windows. Only the
owner can choose *Open the admin screen* to share the main view.

**Signing in and inviting someone.** `./dev host` and
`qoo-share --door --tailnet` identify people by the Tailscale account of
the connecting device. Anyone using your unlocked laptop can enter as
you. Tagged and unidentified devices cannot sign in. An earlier visit
under a name alone has separate permissions.

1. To invite someone outside your tailnet, first check your access rules.
   [Share this machine](https://tailscale.com/docs/features/sharing) in
   Tailscale. That shares access to the machine, beyond qoo. For qoo they
   need only its browser port.
2. Send the browser link from *Qooers → Invite…*. A new visitor clicks
   *Ask to come in*. A question appears on the main screen for two minutes.
   You can also answer in *Qooers → People*, including after unlocking.
   They can ask again after a minute. *Somebody new → Let them in*
   admits new arrivals automatically.
3. To end access, choose *Show out* on the person’s page, or *Keep out*
   if they’re away. Stop sharing the machine with them in Tailscale too.

Devices using the same account share one screen and pointer. The first
active page sets the screen size. When you put it away or switch tabs,
another active page takes over. Reloading checks your access and releases
held buttons and keys. If the picture sender stops, an active personal
view retries once. The main view waits for you to reconnect.

The owner can also open *Named accounts* on the browser page, choose
one or fill in *New account* and click *Create*. Once the owner has
signed in, *Qooers → New…* can also create a named account. Each has a
separate screen and permissions but uses the same files. qoo remembers
up to 64 people, including named accounts, and reserves room for the owner.

**On a phone or tablet.**

- Tap a text field, then *Type* to open the keyboard. It accepts text in
  any alphabet. Extra keys include *Esc*, *Tab*, arrows and *Ctrl*,
  which applies to the next key. With the phone on its side the picture
  keeps its full width, and the line you type in slides into sight
  above the keyboard. Move it with two fingers. *Done* goes back.
  Upright, with *Fit*, the window moves just as far as that line needs.
- Tap the desktop name for desktops. *3 windows*, or the name of a single
  window, lists the windows, newest first: the app, and under it the
  window’s title. *Actions* beside a window or **…** for the current one
  opens its menu. The nine dots open *Apps*. Rotating the phone keeps
  menus open and preserves what you’ve typed.
- In your own view, opening an app from the whole desktop brings its
  window close. So does adding a widget or going to one. *Fit* does this for the current window. Press near the
  top or bottom of a tall window to see more. Of a widget it shows all,
  also with the phone on its side. *Undo fit*, in the same
  place, restores your view. On a wider screen use *Fit to my screen* and
  *Restore previous view* in the window menu.
- Personal views have no overview or map. In the desktop list, choose
  *Notifications…* or *Running…*. Admins can also use *Sound…* when the
  host has audio controls.
- Open *Clipboard → Transfer by hand* to move text. On HTTPS you can
  also choose *Paste from this device* or *Copy to this device* if the
  browser allows it. *Send a picture…* puts a photo on your clipboard in
  qoo. Then paste it in an app. A picture you copied in qoo, a screenshot
  for example, can be copied or saved to your device there.
- A phone with three pixels per point starts at two. *High-res picture*
  on the join page requests all three. The default limit for extra
  detail is six million pixels (`qoo-door --points 6`). Available memory
  can lower it further. For windows visible only in personal views,
  qoo asks apps to draw for the sharpest view. A physical monitor takes
  precedence. Apps can ignore the request. The foot terminal keeps its
  usual scale to preserve its grid.

**HTTPS.** When sharing by hand, use `qoo-share --door --tailnet --secure`
or set `QOO_SECURE=1`. Enable HTTPS certificates in Tailscale first. The
machine’s Tailscale name then appears in public certificate records. qoo
uses the certificate on the same port, checks for renewal and continues
to serve HTTP. If no certificate is available, it explains why. The
invitation link uses HTTPS if the certificate and name are ready when
sharing starts.

**Without sign-in**, anyone who can connect can reuse a visitor’s unsigned
name and permissions. Names tied to signed-in accounts are reserved.
Anyone able to choose *Join the main screen* can act as admin.
Use this only where you trust everyone with access. In a terminal inside
qoo with wayvnc and noVNC installed, `qoo-door` serves the current session
at `http://127.0.0.1:6100/`. Use `qoo-door --no-main` for personal views
only or `qoo-door --help` for other options. Each name (up to 39 UTF-8
bytes) identifies a single screen.

With Docker, `qoo-share --door --tailnet --no-signin` and
`QOO_HOST_SIGNIN=off ./dev host` also expose passwordless VNC to the
tailnet. The browser service checks the host name and origin in both modes.

**Going back to an older qoo.** Before updating, back up
`~/.config/qoo/settings` and its companion files, including
`settings.homes` if present. Restore the matching files if you go back.
Versions before sign-in treat accounts as names anybody can use, even
people you’ve kept out. Versions before Home leave `settings.homes`
untouched. Reusing a name or account there can give someone the previous
Home and invitations when you upgrade again. First return to the newer
version with matching files and choose *Forget them* or *Remove this
account* in *Qooers*.

### Who may do what

A **qooer** is a person or agent behind a cursor. The first cursor on the
main screen starts as an admin. The machine’s owner is always an admin
when signed in. Admins have full access. Turn off *Admin* before limiting
another admin. Agents cannot be admins.

**Permissions govern windows.** On shared desktops people and agents can
normally see, use and move windows, open apps and close their own windows.
A person with access to their own Home has full permissions there, including
opening apps, even if you turn off *Open apps* in their general permissions.

Open **Qooers** in Apps or click *Admin* in the main screen’s bar.

- *People* lists requests and current and previous visitors. Select a
  person to see their desktops, windows and permissions, change their name
  or colour, visit them, pause a loan or end a visit. On a narrow screen
  the list comes first. Non-admins can use *Settings → Who is here*.
- *Permissions* shows people and desktops in a table. Press a square to
  change it. A frame marks an explicit desktop rule. At ten people you
  can search by name in both the table and the list.
- *Somebody new* controls admission and defaults for new people and agents.

| Switch | What it allows |
|---|---|
| *See* | See a window’s contents and position |
| *Move & resize* | Move, resize, tile, minimize, pin or send a window to another desktop |
| *Click & type* | Click, type, scroll or drop things into a window |
| *Close* | Close a window through qoo |
| *Open apps* | Launch apps and control their windows on this desktop |

Moving, using or closing a window requires *See*. Switching *See* off
clears those permissions and hides the window. *Show a grey box* reveals
its position without showing its contents. With permission to move but
not click, drag anywhere in the window. Anyone allowed to click can still
choose an app’s own *Quit* command.

Set general permissions on a person’s page or by right-clicking their
name. Right-click a desktop or window title to set rules there. *Open apps*
applies to a person or desktop. To let someone work in their own apps and
only watch the rest, leave just *See* and *Open apps* on.

A window rule takes priority over a desktop rule, which takes priority
over a general rule. At each level a rule for one person takes priority
over *Everyone*. Whoever opened a window controls it where they may open
apps, unless an admin sets a specific window rule for them. *Reset* removes
a rule. Changes take effect immediately.

To restrict someone to their current shared desktop, choose *Keep them to*
followed by its name (*Keep it to* for an agent). This excludes Home and
new desktops until you choose *Remove this limit*. Someone who loses access
to a desktop goes to another available one or waits if none is available.

### What is mine, and who else may use it

Open *Apps → Mine → Open now* for live pictures of your windows. A shared
monitor may hide personal desktops. Select a window and press Enter or
double-click it to go there. You can also choose *Go to it*, *Bring it
here* (*Bring* on narrow screens), *Share…* or *Close*. Filter by *Widgets*
or *Apps* if you have both. Search appears at ten items. Admins can open
*Everybody’s* and choose *Who may use it…* for someone else’s window
(*Share…* on narrow screens).

Use *Share…* or the window menu’s *Share this window…* to say who may use
it. The people who are here come first. Choose *Grey box*, *View only* or
*Click & type* for each of them, and for *Everyone else* below. *More* has
each permission by itself, such as moving and closing, and the way back to
the default for this window. What applies now is marked. If it is none of
the three, its name stands in place of *More*. Changes apply immediately.

*Stop sharing* keeps a window between you and admins. On a shared Home
choose *Stop sharing this window*. *What I open* sets defaults for new
windows. Choose *Apply to open windows too* (*Apply to open windows* on
narrow screens) to update existing windows.

- You can restrict access others already have. If they can click and
  type, you can also let them move and close the window.
- Admin rules take priority. Admins can grant extra access to their own
  windows until qoo ends.
- Dialogs follow their parent window. Sharing follows a window that qoo
  reopens after a restart. Personal permissions survive renames. Desktop
  rules follow the desktop’s position.

![Robin's permissions in Qooers, including the rules for each desktop](docs/people.png)

### Home: a desktop of your own

New visitors with a remembered account or name start on **Home**, the
first desktop in their bar. Only they and admins can see it by default.
Right-click *Home* to rename it, change its colour or background, or make
it infinite. Only you see your custom name. Others see your name.

**Share the desktop.** Under *Share this desktop*, choose a person or
*Everyone*. On a phone, open the desktop list and choose *Settings and
sharing…*. Sharing includes widgets. Invited people can visit through
*Notifications…*, the two houses in the bar or *Desktops of others…* in
the desktop list. You can restrict individual windows further. Sharing a
window alone cannot invite somebody into your Home.

**Share one window.** From a private Home, choose *Share this window… →
Move just this window…* and pick a shared desktop. You can also use
*Move to…* in the window menu. The card offers *Go to it* and, when
available, *Share…*. Use `Mod+Ctrl+Shift+0` to take a window Home or
`Mod+Ctrl+Shift+1` through `9` to take it to a numbered desktop.

Others usually see a grey box at first. Choose *Share…* and then *Share
with everyone* or *Share as usual*, or choose individuals. Explicit sharing
rules already on the window still apply. Bringing the window Home restores
its previous settings. To skip the grey box for future moves, turn off
*Show a grey box first* under *Mine → What I open*.

Admins can visit any Home from *Qooers* or the bar. **Visiting on the
main screen shows that Home to everyone looking at the monitor.** Choose
*Back to the main screen* in the desktop menu to return. Agents and
guests have no Home, but an admin can lend a cursor in one. If somebody
is forgotten, admins can still find their windows under *Left behind*.

qoo remembers Home settings in `~/.config/qoo/settings.homes`. A phone
can show the desktop you left on a larger screen without permanently
rearranging its windows.

See [Scripting people, Homes and permissions](#scripting-people-homes-and-permissions)
for control socket examples.

## The desktop

**Apps** opens a menu for your cursor. Type part of an app or window name
and press Enter to open the first match. Another person can search and type
at the same time. See [Keys and mouse](#keys-and-mouse) for the search order
and shortcuts. In this guide, `Mod` is usually Super at the machine and Alt
in the demo.

- Before you type, the buttons can include *Widgets*, *Desktops*, *Mine*,
  *Qooers*, *Settings*, *Lock* and *Quit*. What you see depends on your
  permissions, the screen and what's installed.
- Choose *Shortcuts* beside the search field or type `keys` to find it on
  a narrow screen. Try `resolution`, `mouse speed`, `keyboard layout`,
  `default terminal`, `startup`, `window size` or `wallpaper` in Apps to
  jump to a Settings page.
- If there are enough apps and room for categories, select one beside the
  list or press Left or Right. *All apps* starts with up to four of your
  most used apps. Turn off *Settings → General → Often used apps first* to
  clear this history (`settings.often`). Look under *In a terminal* for
  programs that need one. Search also finds entries missing from the list,
  such as the terminal behind *Terminal*.
- You can also type a command. *Run …* comes first for an installed program
  with no matching app name. Check which row is selected before pressing Enter.
- Type a site's address, such as `mail.example.com`, to open it in your
  default browser. The row shows the whole address, and nothing is sent before
  you choose it. With Chromium and browsers made from it, *How to add this
  site to Apps* says where to find *Install* in the browser's menu. The site
  then gets its own window, name and icon, and everybody who can open apps
  finds it in Apps. This needs `xdg-utils`. Everybody uses the browser
  sign-in of the computer's owner. Remove the app from the browser to remove
  it from Apps.

**The bar** shows the current desktop's windows. The lines under a window's
button show who's working in it. Click to focus it, click again to minimize
or middle-click to close. A button like **+3** lists windows that didn't fit.
On the right, each person's pill shows their colour, name and devices. Rest
your pointer on a pill to highlight that person's pointer. A faint pill
shows where someone is working out of sight.

Right-click a desktop button, a window button, a title bar, a pill or a
blank part of the bar for its menu. Navigate with arrows, Enter and Escape.
Each cursor has its own menu in its own colour.

![Two menus open at once, one in each cursor's colour](docs/menus.png)

**Desktops.** Each screen starts with four. Click a number beside *Apps*
to switch, or hover for a live preview. A dot marks desktops with windows.
Right-click to rename a desktop, change its colour, set permissions, add a
desktop or remove one. Windows move to a neighbouring desktop when you
remove theirs. The last ordinary desktop stays.

Switching affects everyone looking at that screen. Each cursor remembers
its focused window on each desktop. Others stay on their desktop until
they use their mouse or keyboard, unless they're carrying a window along
with you. A [lent cursor](#4-lending-a-cursor-to-an-agent) can keep working
out of sight. Right-click its pill to visit or change its permissions.

![The same moment on the visible desktop and an agent's hidden desktop](docs/background.png)

![Hovering over an agent's pill highlights its pointer](docs/qooers.png)

**Overview.** On a monitor press `Mod+W` or `Mod+Ctrl+Up`, click the button
after the last desktop, press Mission Control or swipe up with three fingers.
The top row previews all desktops on that screen. The windows below belong
to the selected desktop.

- Use Left, Right, the wheel or a three-finger swipe to browse desktops.
  Click a desktop or window to go there. Tab and Enter also select a window.
- Drag a window onto a desktop or onto **+** to create one. The × on a
  desktop removes it. Middle-click a window to close it.
- Press Escape or click empty space to go back. Lent cursors can still
  work underneath, but requests for a picture of that screen return `away`
  while the overview is open.

![The live desktop previews above four windows on desktop 1](docs/overview.png)

**Infinite desktops.** Right-click a desktop in the bar and choose
*Infinite: no edges, zoom in and out*. For the default, use
*Settings → Desktops → Every desktop is infinite*. Look for ∞ in the bar.

- Drag or scroll on empty space to move the view. You can also middle-drag
  with `Mod`, press `Mod+Shift` and an arrow or hold a window at the edge.
- Pinch, turn the wheel with `Mod` or press `Mod+plus` or `Mod+minus` to
  zoom. Press `Mod+0` to see everything, then again for 100%. Windows work
  at any zoom. Selecting one in the bar or with `Mod+Tab` brings it into view.
- On a monitor, click or drag in the corner map to navigate. At 100% the map fades after
  you stop moving. Change *The map in the corner* under *Settings → Desktops*.
  On a screen of your own, tap the percentage in the bar. *Zoom in* and
  *Zoom out* allow repeated taps. *100%* and *Show all* leave a close view
  and dismiss the menu.
- People at the same monitor share a view. A person with a screen of their
  own can zoom independently. A lent cursor can move the view only on a
  desktop nobody is watching.
- Turn off infinite mode to bring windows back onto the screen and restore
  snapping and maximizing.

![Six windows on an infinite desktop at half size with the map in the corner](docs/infinite.png)

**Several screens.** Each has its own bar, desktops and background. New
windows open on the screen of the cursor that started them. Drag a window
across or use `Mod+Shift` and an arrow on an ordinary desktop. When a screen
goes away, its windows move to a remaining screen and can return when it
comes back. `qooctl output-add 1920x1080` adds a virtual screen for remote use.

![Two screens, showing desktop 1 on the left and desktop 3 on the right](docs/screens.png)

**Pointers.** qoo draws each pointer and its name in the person's colour.
Apps that draw their own can use qoo's neutral theme. Remote views and
`qooctl shot screen HEADLESS-1` include pointers. Substitute a name from
`qooctl outputs`. [Print](#pictures-of-the-screen) leaves them out.

On a virtual machine with virtio graphics, the viewer can draw the local
pointer without waiting for a new frame. Its name returns when it stops.
Watching or recording the screen puts it back in the picture.
`hardware_pointer = off` keeps it there. `on` tries hardware drawing on
physical displays too.

![Pointer shapes in different cursor colours](docs/pointers.png)

**Windows.** Drag a title bar to a side to fill half the screen, into a
corner for a quarter or to the top to maximize. Drag away to restore.
Double-click the title bar to toggle maximize. Thirds are available when
the usable area is at least 1800 pixels wide and twice as wide as it is
high. See the [keyboard shortcuts](#keys-and-mouse) for each size.

- qoo's title bar marks who's in a window, who opened it and who can use
  it. Apps with their own title bar have a small tab at the top left.
  Right-click it for qoo's window menu. For system decorations use
  `window-decoration = auto` in Ghostty, *Use system title bar and borders*
  in Chromium or `"window.titleBarStyle": "native"` in VS Code.
- Dialogs open over their parent window. If an app marks a dialog as
  required, clicking the parent takes you to the dialog.
- If an app stops answering for about five seconds after an interaction,
  its windows dim and show *Not responding*. You can move or minimize them.
  Clicks inside them are blocked until the app answers. Closing one offers
  *Force quit…* with a count of affected windows. You must be allowed to
  close them all. Agents cannot force-quit. `qooctl windows` reports
  `"responding":false` for these windows.
- *Keep on top*, `Mod+P` and `qooctl pin 5 top` toggle whether a window
  stays above others. Use a window ID from `qooctl windows` in place of
  `5`. Choose *On every desktop* or use `qooctl pin 5 desktops on` to pin
  it across that screen's desktops. `Mod+Shift+P` unpins it.
- For full screen use `Mod+Shift+F`, the app's own controls or
  `qooctl fullscreen 5`. By default the window gets a temporary desktop
  beside its original one. Move the pointer to the top edge to reveal
  the bar. With `fullscreen = window` it covers the current desktop instead,
  except on infinite desktops. A window pinned to all desktops or a screen
  already at the 12-desktop limit uses the current desktop.

**Qooers.** Right-click a person's pill or open their page in
[Qooers](#who-may-do-what) to change their name or colour. Admins can
choose *Remove* for a local pointer, *End the loan* for an agent or
*Show out* for a remote viewer. Check the explanation first. A guest link
stops working and someone shown out of a signed-in account may need
*Let in* before they can return.

<a id="notifications-and-what-is-running"></a>
**Notifications.** Open the bell or clock, choose *Notifications…* from
the desktop list on a narrow bar or type `do not disturb` in Apps.
The bell counts unread messages. On a shared monitor, coloured dots
identify people with unread messages. On a narrow bar look by the clock
or on the desktop list button.

- Each person has up to 20 recent messages. Opening the list marks them
  read and dismisses banners on your own screen. Click a live message for
  its default action. Use × or Delete to dismiss one. *Clear all* removes
  messages received up to the time you opened the list.
- *Open* takes you to the app’s window, even on another desktop or when
  minimized. If several windows share the same connection, the app can
  choose which of its original windows to show. Your current access still
  applies. If you can only look, the window gets no keyboard input.
- *Do not disturb* sends your messages straight to the list until you
  turn it off or qoo ends. Critical messages, questions and feedback from
  qoo can still appear.
- An app's notifications follow the cursor that started it. If several
  windows share a connection, you must have access to all of them at the
  time and now, and still have access to the original desktops. A faded
  message can return you to a window only if a single original window
  remains and no other window shares its connection.
- Personal messages stay with the recipient. Agents have only their own.
  System messages go to admins at the monitors. qoo omits questions and
  ambiguous senders from history and checks access again after unlocking.
- On a session bus, apps can use `notify-send` or libnotify. To address a
  cursor directly, use `qooctl notify 2 'Build finished' 'All tests passed'`
  with its ID. An app connected to the control socket can use `notify self`
  followed by its message to update its previous notification.

**Running.** Click the button by the bell, choose *Running…* in the
desktop list on a phone or search Apps for `running`, `tasks` or `activity`.
Click a window to go there, even if minimized. Use × or Delete to close it.
The list also shows widgets, agents, people, background programs and
machine activity. Only admins can see other people's background programs.
`qooctl running` respects those limits.

<a id="sound-and-brightness"></a>
**Sound and brightness.** Use the volume, mute, microphone and brightness
keys where supported. Turn the wheel over the speaker to change volume.
Click it or search Apps for `volume` to select an output, mute the
microphone or control playback. Media keys go to the current player or
the last active player. With no player they go to the focused app.

Volume affects everyone. People at the machine and remote admins can
change it. On the lock screen the volume, speaker mute and brightness keys
still work. Try `qooctl volume` to inspect sound, `qooctl mute toggle` to
toggle the output or `qooctl media play-pause` to control an active player.
Sound needs PulseAudio or PipeWire with `pipewire-pulse`.

**Lock and sleep.** Both timers are off by default. They work independently.

- `Mod+L`, *Apps → Lock* and `qooctl lock` cover every screen. Unlock with
  the login password checked through PAM, or `qoo` in the demo. Use
  *Settings → General → Lock the screen* or `lock_after` for idle minutes.
  Activity on a person's own screen can keep the session awake.
- *Settings → General → Monitor sleep* offers 5, 10 or 30 minutes since
  the last local input. Use `qooctl set sleep_after 10` for ten minutes
  or `qooctl set sleep_after 0` to turn it off. Watching the main screen
  remotely or a visible app requesting wakefulness can keep it on.
  Other people can still work on their own screens. Move the mouse, click
  or press a key to wake a monitor. The waking click or key never reaches
  an app. On the lock screen that first key can start your password.

**Displays.** In *Settings → Screens*, choose a monitor and change
*Resolution…*, *Scale*, *Rotation* or, where available, *Refresh rate*.
Hover over a scale to preview it. Choose *Keep it* within ten seconds or
qoo undoes the change.

To arrange displays or turn one off, use *Displays* (`wdisplays`) if
installed. Leave one on. *Switch it on* in *Settings → Screens* brings
a disabled display back. `wlr-randr` and qoo’s output command change a screen
for this session. For example, substituting a connector and mode from
`qooctl outputs`, run `qooctl output HDMI-A-1 mode 2560x1440 scale 1.5`.

In a [virtual machine](#in-a-virtual-machine), choose *Follow the window*
under *Resolution…* when the viewer can report its size. Choose a fixed
resolution to stop following it.

![Notifications in two cursor colours above wdisplays and a third-party bar](docs/pieces.png)

### Widgets

Open *Apps → Widgets* or right-click a desktop button in the bar and
choose *Add a widget…*. Pick a clock, a to-do list, a drawing, a game or
another ready-made widget. People allowed to use it can work together with
separate pointers.

Right-click a widget and choose *Name and picture…* to call it what you
like, or give it another icon or picture in the lists, such as one you copied.
*Duplicate* makes a copy with a name of its own, and *Save to my widgets*
keeps it for later. What you take away can be put back for a week.

Describing a new widget or asking for changes requires Claude Code
(`claude`) and uses the account configured for Widgets. Ready-made widgets
work without it. If a change fails, choose *Try again* when available or
*Leave it* to keep the previous version.

Run `./dev widgets bundle` before starting qoo to add widget support.
See [Widgets](widgets/README.md) for setup and permissions.

### Using other people's desktop pieces

qoo supports layer-shell tools such as `waybar`, `swaybg` and `fuzzel`.
A bar can reserve space at a screen edge and a taskbar can focus, minimize
and close windows. A launcher that requests a keyboard gets the keyboard
of the cursor that started it or clicked it.

To replace the built-in bar with Waybar, install it and put these lines
in your [config file](#settings).

    panel = off
    # autostart = waybar

### Pictures of the screen

Press `Print` or `Mod+Shift+S`, or search Apps for `screenshot` and choose
*Take a screenshot…*. On a phone, tap the desktop name in the bar for the
same option. On a wider screen of your own, right-click the blank part of
the bar.

- Drag over an area with a finger or mouse, click a window or press Enter
  for the whole screen. Escape cancels. `Shift+Print` captures the whole
  screen immediately, including open menus.
- Each person selects independently. Pictures omit pointers and hide
  windows you can't see behind grey boxes. A window capture includes
  anything covering that window.
- The picture goes to your clipboard. If you can open apps, qoo also tries
  to save a PNG in your Pictures folder (usually `~/Pictures`). Click the
  notification to open it. Without `xdg-open` the notification shows the
  folder and filename.

From a script, use the cursor ID. The reply includes the dimensions and
the saved path, or `null` for the path if there's no file.

    qooctl screenshot 1          # wait for cursor 1 to choose
    qooctl screenshot 1 whole    # capture immediately

For the screenshot keys on a monitor, you can choose a command in
*Settings → General → Screenshot* or set `screenshot` in the config file.
Screens of your own still use the built-in picker.

### What apps may ask for

Apps can use `xdg-desktop-portal` and `xdg-desktop-portal-gtk`. For screen
sharing, install `xdg-desktop-portal-wlr` and PipeWire too. qoo supplies
[the portal configuration](share/xdg-desktop-portal/qoo-portals.conf).

- A file picker opens as a window of the requesting app.
- For a screenshot, approve the request and select an area as with `Print`.
  For a colour, click a point.
- For a screen share, choose *Share* and, if prompted, click a monitor.
  The app sees the **whole monitor** until you stop sharing in the app.
  Single-window sharing is unavailable.
- Light or dark mode comes from `org.gnome.desktop.interface color-scheme`
  in `gsettings`.

Only a person at the desk can approve a screenshot or screen share.
The question expires after one minute.

### What starts with qoo

qoo reads application entries in `~/.config/autostart` and
`/etc/xdg/autostart` by default. Your file overrides a system entry of the
same name. qoo skips entries for other desktops, `spice-vdagent` and
programs it detects are still running after a restart.

Under *Settings → General → Start with qoo*, switch individual entries
on or off for the next start. `autostart_apps = off` skips all these
entries. Separate `autostart =` commands in your config file still run.
Both kinds start under cursor 1.

Apps see `XDG_CURRENT_DESKTOP=qoo:wlroots`. For instance, an entry with
`OnlyShowIn=qoo;` applies here. On hardware, if you have another desktop
session running, `./dev hw` leaves the session bus with that desktop and
defaults to skipping the autostart entries.

### Settings

Open *Apps → Settings* or press `Mod+,`. Choose a page or search Apps for
what you want to change. Admins have these pages.

- *General* includes *Your shortcuts*, *Shortcut key*, *Terminal*,
  *Often used apps first*, *Reopen apps*, *Screenshot*, *Lock the screen*
  and *Monitor sleep*. *Share the clipboard*, *Use windows on this Mac* and
  *Start with qoo* appear when available. *Your shortcuts* is personal.
  *Use windows on this Mac* is never saved: it is off whenever qoo starts.
- *Appearance* controls [how windows look](#how-windows-look), movement,
  pointer size, the clock and background. Change *Speed* or enable *Reduce
  motion* to fade in place. Choose a style or a PNG or JPEG. qoo lists
  pictures in `~/Pictures` and `~/Pictures/Wallpapers` and scales them
  to cover the screen.
- *Screens* controls resolution, scale, rotation and refresh rate. A screen
  of your own follows the size of your viewer.
- [Mouse and keyboard](#mouse-and-keyboard) controls pointer speed, scrolling,
  clicks, layouts and key repeat, and shows which keys reach qoo.
- *Desktops* controls desktop names, colours, number and infinite mode.
- *Windows* controls remembered window sizes and separate desktops for
  full-screen apps. It also lists snapping and pinning shortcuts.
- *Qooers* includes *Open Qooers*, *People can join from a browser*,
  *Lend a cursor to an agent…* and *Connect a Mac* when available.
- *About* shows what's new. Choose *All changes by section…* or *Earlier
  releases…* for more. You can also type `what's new` in Apps or read the
  [changelog](CHANGELOG.md).

Other people have *Who is here*, including *Your shortcuts*, and *About*.
They also have *Screens* on a screen of their own and *Mouse and keyboard*
when typing remotely.

![The Appearance page for window styles and movement](docs/appearance.png)

**Reopen apps.** After restarting, use *Welcome back* to reopen a single
app, all of them or *Only mine* when offered. Choose *Not now* to decide
later. Open *Apps* and select *Reopen apps* before typing to see the list
again. Its × forgets the list. Only admins can reopen other people's apps.
Windows keep their original owners and access limits. Apps decide which
documents and tabs to restore.

Choose *Settings → General → Reopen apps* and select *Ask*, *In Apps*
(show the list without prompting) or *Off* (clear the list). qoo saves
terminals and apps started through a desktop entry in Apps. Commands,
filenames, window titles and apps of agents and guests are excluded.

Missing screens' apps are offered on the main screen, on the same desktop
number or the first one you can use. If one monitor is missing and the main
screen is the only new one, it gets a copy of the old desktops and views.
The original settings stay available if the monitor returns.

Each infinite desktop remembers its view, even with *Reopen apps* off.
The main screen and each person's own screen remember views independently.
If you move the view before an app returns, the window still goes to its
saved position. The files are `settings.reopen` for apps, `settings.views`
for views and `settings.homes` for [Home](#home-a-desktop-of-your-own).

**Window sizes.** qoo remembers sizes you set, including maximized windows.
An app choosing a different size or a restored window takes precedence.
`settings.sizes` holds the last 200 app and person combinations. It skips
dialogs, agents, guests, Home and phone windows. To clear it, turn off
*Settings → Windows → Apps open at the size they last had* or use
`qooctl set window_sizes off`.

**Default terminal.** In *Settings → General → Terminal*, pick an installed
terminal or type a command in *Terminal command* (just *Terminal* if there's
no list). Press Enter to save. Apps, `Mod+Enter` and programs that need
a terminal use this choice.

Without a usable choice, qoo looks for a recognized installed terminal in
`~/.config/qoo-xdg-terminals.list`, then `~/.config/xdg-terminals.list`.
Otherwise it tries Ghostty, kitty, Alacritty, WezTerm, foot, Ptyxis,
GNOME Terminal, Console, Konsole, Xfce Terminal, XTerm (requires X) and
Debian's `x-terminal-emulator` in order. Where supported, qoo opens
each terminal in a separate process so each can use its own keyboard.

**Configuration files.** qoo saves choices in `~/.config/qoo/settings`.
Use `qooctl settings` to list them or, with kitty installed, try
`qooctl set terminal kitty`. Put your own defaults in `~/.config/qoo/config`.
Both files follow `XDG_CONFIG_HOME`. `QOO_SETTINGS` and `QOO_CONFIG` can
override their paths.

At startup, explicit environment variables take precedence over saved
choices, then the config file, then defaults such as `QOO_DEFAULT_MOD`.
For example, `QOO_MOD=alt qoo` selects Alt, while `./dev host` suggests
Alt only if you have no other preference. `qoo -h` lists common variables.

Use just the lines you need from these examples. Uncomment the lines
for your own apps, picture and screen after replacing the sample names.

    mod = super                  # or alt
    shortcuts = qoo              # or mac
    # terminals = my.terminal      # extra terminal app IDs for Mac shortcuts
    # terminal = ghostty
    # wallpaper = ~/Pictures/wall.jpg
    backdrop = ocean             # dusk ocean forest ember plum slate mist night
    clock = 24                   # or 12
    clock_date = on
    animations = on              # fast, relaxed or off
    motion = full                # less for fades
    title_bars = regular         # compact or large
    title_buttons = right        # or left
    corners = round              # slight or square
    accent = regular             # subtle or strong
    shadows = on
    panel = on
    pointers = separate          # shared for one cursor
    hardware_pointer = auto      # on or off
    cursor_size = 24
    cursor_theme = Adwaita
    desktops = 4                 # 1 to 12 on each screen
    infinite = off
    minimap = auto               # on or off
    fullscreen = desktop         # window for the current desktop
    virtual_screens = 1920x1080
    lock_after = 10              # idle minutes, 0 to disable
    keyboard_model = pc105
    keyboard_layout = us,de
    keyboard_options = grp:alt_shift_toggle
    keyboard_repeat = 30         # per second, or off
    keyboard_delay = 400         # milliseconds
    # output HDMI-A-1 mode 1920x1080@60 scale 1.5 pos 0 0
    # output * scale 2             # every screen
    # output Virtual-1 mode auto
    # autostart = waybar           # one line per program
    autostart_apps = on
    share_clipboard = on         # virtual machines
    joining = off                # browser access with Tailscale sign-in

Screen choices apply independently. A saved scale still allows a mode
from the config file. For example, `qooctl set output.HDMI-A-1 "scale 1.5"`
saves a scale for that connector. Omit the value to clear its saved rule.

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

**To change mouse speed**, open *Settings → Mouse and keyboard*, choose a
device under *Mice and touchpads* and adjust *Pointer speed*. Turn off
*Acceleration* for a constant speed. Only supported options appear.
Changes take effect at once. qoo remembers each device and port.

You can change scroll speed and direction, swap the buttons or press both
for a middle click. Touchpads start with natural scrolling and tap to click.
You can also choose where to right-click and turn on *Off while typing*.
For scripts, find the device ID with `qooctl devices` and substitute it in
`qooctl device ID natural on speed 0.5`.

In a virtual machine these settings apply on top of the host’s pointer
settings. Remote viewers adjust mouse speed on their own devices.

**To add a keyboard layout**, open *Settings → Mouse and keyboard*. Under
*Keyboard*, choose *+ Add a layout…* (*Choose a layout…* for the first)
and search by country or language. Local keyboards share up to four
layouts. Each starts with the first and switches independently.

- Press `Mod+Shift+Space` to cycle layouts, even on the lock screen.
  With Mac shortcuts, use `Ctrl+Cmd+Shift+Space` or `Ctrl+Option+Space`.
  *Also switch with* lets you reserve `Ctrl+Space`, `Alt+Shift` or Caps Lock.
  Apps then stop receiving that shortcut.
- With several layouts the bar shows the last typist’s layout, in their
  colour if the layouts differ. Click to switch or right-click for settings.
- Reassign Caps Lock to Ctrl, Escape or nothing. Set a *Compose* key,
  then press it followed by `'` and `e` for é in apps that support Compose.
  qoo’s own fields don’t.
- A held key repeats 30 times a second after 0.4 seconds. Adjust *Repeat
  a key after* and *How fast it repeats* and test in *Try it here*.

With Ctrl or Command held, shortcuts use your first layout with Latin
letters, falling back to US keys.

**If a shortcut does nothing**, open *Settings → Mouse and keyboard*, choose
*Try your keys and mouse…* and press it. You see what reaches qoo, what it
is for and which keyboard it came from. If nothing appears, something before
qoo kept the keys, such as the computer around a virtual machine. Move the
mouse and click to see which device does each. Your keys do nothing else
meanwhile. Press Escape to go back. Only you see the page. `qooctl` isn’t
told which keys you press, and qoo doesn’t keep them.

`keyboard_layout` (`us,gr` or `us,gr(polytonic)`), `keyboard_variant`, `keyboard_options`,
`keyboard_repeat` and `keyboard_delay` are the same settings in the config file and for
`qooctl set keyboard_layout us,gr` and similar commands. Settings preserves
options it doesn’t display.
You can also give the XKB model in the config file or with `qooctl set keyboard_model pc105`.
At startup, `XKB_DEFAULT_MODEL`, `XKB_DEFAULT_LAYOUT` and the like in the environment
come first, then what was chosen in Settings, then the config file.

**On another computer**, change *Your keyboard* only if you get the wrong
letters. Some VNC viewers send key positions, which qoo reads as US keys by
default. Others send the letters themselves. To select German, for example,
use `qooctl person ID layouts de` with a person ID from `qooctl people`.
Use `default` to reset it.

What is plugged into the machine is for admins to set, like its screens.

## Keys and mouse

`Mod` is **Super** on real hardware and **Alt** in the demo (`QOO_MOD=super|alt`).
A shortcut acts for the cursor whose keyboard pressed it. While that writes another
alphabet, its letters are where the keyboard's other layout has them, or an American one. With a Mac in your hands, choose [a Mac's shortcuts](#a-macs-shortcuts).

**Editing text.** In Apps, Settings, Qooers and Mine, click to place the
caret. Double-click a word to select it, or drag to select any part of
the line. Hold Shift with the arrows to select from the keyboard. Home
and End go to either end. Ctrl with Left or Right moves by words. Use
Ctrl+A to select all and Ctrl+X, C or V to cut, copy or paste on your
own cursor. With Mac shortcuts use Command for those letters, Option
with the arrows for words and Command with the arrows for the ends.

Pasting drops line breaks at the start and end and replaces those in
between with spaces. Press Enter to run a command or confirm a name.
In an empty Apps search the arrows still move through the menu.
In Settings, Right at the end of an address or desktop name can reach
*Remove*. The lock screen keeps its own password entry.

**Finding a window.** Type part of its title or app name into *Apps*.
Up to five matching windows appear with their apps and desktops. A command
or the beginning of a word in an app name keeps launch results first.
For example, `foot` opens a terminal. Select an open invoice by title
and press Enter to return to it.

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
count all rows from zero. If a site's address is typed, `site` has the `address`,
the `browser` ("": there is none), the `row` that opens it and the `add_row` about
adding it to Apps (−1: that browser cannot).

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
| `Mod+U`, then `Return` | on the Mac around a virtual machine: [use this window of that Mac there](mac/README.md#using-a-window-on-the-mac-itself), if that is switched on |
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

Choose **Mac** in *Settings → General → Your shortcuts*. Each person can
choose independently. Command maps to the Super or Windows key and
Option to Alt. Set `shortcuts = mac` or `QOO_DEFAULT_SHORTCUTS=mac` for
the initial choice. To change one person’s shortcuts, find their ID in
`qooctl people` and use `qooctl person ID shortcuts mac` (or `qoo` or
`default`). Scripted input such as `qooctl key 2 ctrl+c` stays Ctrl+C.

**Apps receive Ctrl when you hold Command.** Try `Cmd+C`, `Cmd+V`,
`Cmd+plus` or a Command-click. Links in Ghostty and VS Code light up
as soon as you hold Command. Control stays Control.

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

**In the windows of [a Mac's own apps](mac/README.md)** all keys are what they are on a
Mac, `Cmd` too, so none of the above is needed there. On the Mac around a virtual machine,
`Ctrl+Cmd+U` (`Mod+U` with qoo's shortcuts) and then `Return`
[uses such a window there](mac/README.md#using-a-window-on-the-mac-itself), if that is switched on.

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
releases the keyboard. UTM’s *Input* settings can do this in full screen or when
the window is in front, and can move that to `Cmd+Option`, which you need for the
chords with `Ctrl+Option` here. Leave *Control, Option and Command keys* there as
they are: qoo tells them apart itself. To see which keys arrive, open *Settings →
Mouse and keyboard* and choose *Try your keys and mouse…*.

**In a browser on a Mac**, macOS keeps `Cmd+Tab` and `Cmd+Space`, and the browser
keeps `Cmd+Q`, `W`, `T`, `N` and some more. The others arrive. `Option+Tab` switches
windows there, and a window's buttons and menus do the rest.

## In a virtual machine

UTM, virt-manager and GNOME Boxes show a machine in a window by way of SPICE, and need a
program in the machine for what goes beyond a picture and keys. For qoo that is
`tools/qoo-spice`, in place of `spice-vdagent`. The guest needs
Python 3 and systemd 254 or later. In the guest, run

    sudo scripts/install-spice

The installer copies the program and disables the competing SPICE service.
Repeat the command when an update notification appears. To uninstall, run
`sudo scripts/install-spice --remove`.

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

To join through a browser, set up [browser sharing](#5-everybody-with-a-screen-of-their-own)
inside the guest using its own Tailscale address.

The service runs as your user. Check `journalctl -u qoo-spice` for its log.

## What is not there yet

- **[Mac windows](mac/README.md)** are an opt-in alpha. See the test table
  for what has been tried on a real Mac.
- **Xwayland** (X11-only apps), local touchscreen and tablet input,
  and input methods. Browser touch controls work on phones and tablets.
- **Third-party screen lockers** (swaylock and others use a separate
  protocol). Only the built-in lock is supported. Of an app's notification
  actions only the default action (a click) is offered.
- **Settings** reads the pointer theme and whether the panel is on from the
  config file at startup only. A picture background is a PNG or JPEG (no
  WebP or SVG), one for every screen and desktop. Screen mirroring is
  unavailable.
- **Desktops**: no dragging a window onto a desktop in the panel (in the view
  of all desktops, yes), no reordering, and third-party bars cannot show or
  switch them (they can list the windows on the desktop that is showing).
  Desktops made for full-screen windows are not remembered between runs.
- **Touchpad gestures** are qoo's own: apps are not told of swipes and
  pinches. Tests simulate both. A real touchpad is still untested.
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

**Locking a console session.** With `./dev hw`, the console behind the
desktop stays logged in. The lock only protects the running desktop.
If qoo cannot verify the password, for example on an account without
one, `qooctl quit now` from a separate login ends the session and
discards unsaved work.

## Scripting and agents

<a id="3-from-a-script-or-an-agent"></a>

### From a script or an agent

In the terminal where you started the demo, create a cursor.

    ./dev ctl cursor-new agent

Replace `2` below with `cursor.id` from the reply. Start a terminal in the demo.

    ./dev ctl spawn 2 foot

When the new window appears, continue in the original terminal.

    ./dev ctl type 2 'echo hi\n'
    ./dev ctl move 2 400 300
    ./dev ctl button 2 left
    ./dev shot look.png
    ./dev ctl cursor-remove 2

The picture is in `look.png` in this checkout. `./dev ctl help` shows examples.
Outside the demo, use `tools/qooctl` from the checkout or `qooctl` from
the bundle. It uses `$QOO_SOCKET` if set. Otherwise it looks for a single
live `qoo-*.sock` in `$XDG_RUNTIME_DIR` (or `/tmp` if unset).

In `qooctl launcher CURSOR`, the active text field reports `caret` and
`anchor` as UTF-8 byte offsets. The text between them is selected.
Look beside `query` in Apps or on the field’s row in a sheet.

### Scripting people, Homes and permissions

Run these in a terminal inside qoo. Choose
the commands you need and substitute actual audience, cursor, person,
screen and window IDs. Cursor numbers and person IDs can differ.

    qooctl audience new screen=1600x900 Alex     # returns an audience ID, socket and cursor
    qooctl audience 1 size 390x750@3
    qooctl panel 2
    qooctl move 2 100 12                          # coordinates in that cursor’s view
    qooctl audience 1 end

    qooctl people
    qooctl person everyone window 5 see
    qooctl person 3 window 5 see+move
    qooctl person 3 desktop HEADLESS-1 2 nothing
    qooctl person 3 level use+move                # use = see + type + open

    qooctl person everyone shared 5 see           # window owner’s sharing rule
    qooctl person 3 shared 5 use+move
    qooctl person 2 gives everyone nothing        # defaults for new windows
    qooctl person 2 gives now                     # apply to existing windows too
    qooctl person 2 sends open                    # skip the grey box, or use box to restore it
    qooctl sheet 2 mine
    qooctl sheet 2 mine 5

    qooctl homes
    qooctl homes 3                                # Homes cursor 3 may visit
    qooctl desktop 3 home
    qooctl desktop 3 home 5                       # visit person 5’s Home
    qooctl person everyone desktop home:5 1 see
    qooctl send 7 screen home:5

Combine `see`, `move`, `type`, `close` and `open` with `+`, or choose
`nothing`, `box` or `all`. Use `default` to clear an explicit window or
desktop rule. In replies from `people`, `shares` and an agent’s `windows`,
`can` lists the individual permissions. The older `level` field reports the
highest complete preset, from `nothing` through `box`, `see`, `use` and `all`.

<a id="4-lending-a-cursor-to-an-agent"></a>

### Lending a cursor to an agent

**The control socket gives full control of qoo.** A loan lets a program
use one cursor with the [permissions](#who-may-do-what) you choose.
An agent can work on another desktop while yours stays in view.

**By default, programs it starts run as you, with your files, sign-ins
and network access.** Limiting a cursor to one window or screen helps
prevent mistakes. A program running under your account can still reach
your files and other windows. So can an agent using your terminal.
In a browser, it can use sites you are signed in to.
The default Wayland socket for the loan lets qoo identify its programs
and limits what they can do through that connection.

**Lend from Qooers.** Open *Apps → Qooers → Lend to an agent…* for
Controlplaine. Choose an install, then a task. The local install is
there to start with if it is running. Add others by address, typed or
pasted from your browser, or find those the local install knows. If
`controlplaine-qoo` is missing, the page says so and continues as soon as
it is in `~/.local/bin`. Choose permissions, desktops and where programs
run. *Save as the usual permissions* keeps your choices for future
loans. Press *Lend to* followed by the task name. This gives the loan
to every terminal in the task without a second prompt. To start with
a particular desktop, choose *Lend a cursor to an agent…* from its menu.

- To let the agent work in its own windows and only look at yours, leave
  *See* and *Open* on under *It may* and turn the other switches off.
  For future loans, choose *See* and *Open apps* under
  *Qooers → Somebody new → Default permissions for agents*.
- To limit an agent to a desktop, right-click its name in the bar and
  choose *Keep it to* followed by the desktop name. You can also
  turn off access to individual desktops.
- To isolate the programs it starts through qoo, choose *In a container*.
  This requires Docker and the image built by `./dev image`. The loan gets
  a folder, a Wayland socket and the apps in `qoo-dev`, with no external
  network or access to your home directory or the control socket. This
  setting does not isolate the agent service itself or any app you let it
  use outside the container.

**Pause or end a loan.** As an admin, click the agent's name in the bar
to pause or resume it, middle-click to end the loan, or right-click for
the menu. The agent also appears in Qooers. Ending a loan removes the
agent's cursor. Its windows and programs can keep running. A container
ends shortly after its last window closes and the loan has ended.
Its folder stays.

**Claude Code, Codex and other MCP clients.** Register the qoo MCP server
once from this checkout. Use the command for your client.

    claude mcp add --scope user qoo -- "$PWD/tools/qoo-mcp"
    codex mcp add qoo -- "$PWD/tools/qoo-mcp"

Try asking the agent to open the calculator and show you 12 × 34. The
first time it needs a cursor, qoo asks you to *Allow* or *Refuse*.
The tools are `look`, `act`, `ask_for_window` and `leave`. The cursor goes
when the agent leaves or disconnects. The bundle includes `qoo-mcp`.

**Lend from a terminal.** Run one of these as the person at the desk.

    qooctl share new helper
    qooctl share new apart=on helper
    qooctl share new apart=on folder=site helper

The second command puts new programs in a container. The third reuses
the folder named `site` across loans. If Docker or the image is missing,
the agent cannot start those programs.

The reply includes `share.id`, `share.cursor` and a secret `share.token`.
Keep the token private. In the examples below, the share is 1 and the
cursor is 3. Use the numbers from your reply.

    qooctl shares
    qooctl share-pause 1 on
    qooctl share-pause 1 off
    qooctl unshare 1

For a separate screen, use the name returned by the first command
in the second.

    qooctl output-add 1600x900
    qooctl share new screen=HEADLESS-2 helper

To restrict an existing loan use `qooctl share-screen 1 HEADLESS-2`.
Use `qooctl share-screen 1 any` to remove the restriction. The agent
can see and act only on its assigned screen. Removing that screen ends
the loan. To keep cursor 3 off desktop 2 of one screen, use
`qooctl desktop-open HEADLESS-1 2 3 off`.

A dedicated cursor takes no physical devices. It stays on its desktop
when you switch to another one. The agent can switch with `desktop` or
focus a window elsewhere without switching your screen. Its full-screen
windows get separate desktops. Its `windows` and `shot` replies describe
its own view. In `me`, `"here": false, "live": true` means the cursor
is working out of sight. `desktops` marks these desktops as `background`.

A window the agent opens can belong to it even in an app you started.
When both of you use one app, qoo uses recent clicks and keystrokes to
work out who opened a window. Check its title or button in the bar.
If you lend your own cursor with `qooctl share 1 helper`, qoo cannot
tell your clicks apart. The cursor follows your screen and may receive
`away` when its desktop is out of view.

**Ask before borrowing.** A bridge can run `qooctl share ask helper` or
`qooctl share ask-view helper` for a view-only loan. Both wait for the
answer. On approval the share is in `request.share`. Only a person's
click on *Allow* counts. The first half second is ignored. No answer
within 45 seconds means refusal. After a refusal or three withdrawn
requests, the same name must wait a minute. The limit applies across
sessions with the same name.

The Controlplaine bridge is `controlplaine-qoo`. qoo starts one per
install with `-server`, `-name`, `-screen`, `-control` and `QOO_SOCKET`.
To use another compatible bridge, run `qooctl set agent.command my-bridge`.
qoo uses `curl` to check an install at `/api/health` and find others
through the local install's `/api/federation/peers`. Use HTTPS, or HTTP
only for this machine.

#### Commands on a lent cursor

A client using `qooctl` sets `QOO_SHARE` to the token for each invocation.
Set the shell variable `token` to the returned secret before running
these commands. Without a token, the tool has full control.

    QOO_SHARE="${token:?}" qooctl me
    QOO_SHARE="${token:?}" qooctl shot cursor 3 most=1568

The second command returns a base64 PNG in the reply, up to 1568 pixels
on its longer side. `scale` gives the pixels per point. A share cannot
save pictures to files through `shot`, act as another cursor, manage
shares or screens, lock or quit qoo, or use your notifications, settings
or permission controls.

A socket client sends one command per line and reads one JSON reply
per command.
Start with `as TOKEN` to act as the loan for the rest of the connection.
Send `bind` to end the loan on disconnect. To request a loan directly
over the socket, send `share ask NAME` or `share ask-view NAME` first.
While the reply is `pending`, poll `share asked` on the same connection.
Disconnecting withdraws the request. This also works for a bridge that
you already approved on the Lend page.

The following examples are socket commands. Replace the sample IDs and
references with those in your replies.

- **Check focus and position.** `me` reports `focus`, `focus_ref` and
  `keys_to` (`window`, `launcher`, `panel` or `nothing`). A picture includes
  a `frame` reference for that screen. Use either or both references in
  `guard frame=F… focus=K… type 3 hello`. A stale reference gives
  `stale_ref`. Check `about` to see what changed. A frame tracks window
  layout and notifications. Changes to the bar or qoo menus matter for
  clicks there. It cannot tell whether content inside an app changed.
- **Move and act together.** Use `click 3 X Y [left|right|middle [COUNT]]`,
  `drag 3 X Y TO_X TO_Y` or `scroll-at 3 X Y DOWN [RIGHT]`.
- **Check what happened.** Use `guard focus=K… after 800 click 3 420 180`
  to wait up to 800 ms for a stable change. `after` accepts 0 to 2000 ms.
  Zero checks immediately. The reply reports `changed`, `unchanged` or
  `unknown` if the share changed or the screen locked. Look for `appeared`,
  `hidden`, `gone`, title changes in `titles`, and changes to keyboard
  focus. A window reopened with the same ID can appear under both `gone`
  and `appeared`. After a desktop switch, check `output` and `desktop` and
  look again. A change can have another cause, and `unchanged` can miss
  changes inside an app. Never repeat an action on that basis alone.
- **Handle interruptions.** Check `ok` and read the error. Refusals can
  include `denied`, `paused`, `ended`, `locked`, `away`, `stale_ref` or
  `busy`. If `dispatched` is true, part of an action may have happened.
  Check `pressed` for a double-click and `typed` for text that stopped when
  focus changed. A refused or interrupted action has no `after` result.
  Discard incomplete pictures and stale references when the loan changes,
  pauses or ends, or the screen locks. Read replies promptly. A stalled
  reader can lose its connection after ten seconds.
- **Wait for an app.** A launch from `spawn` or the launcher can return
  `"launch": "L…", "state": "started"`, even when typing was interrupted.
  Ask once with `launched 3 L…`, without `guard`. It waits up to ten seconds
  from launch for a window the agent may see with that activation token. A
  `matched` reply includes the window ID. Check focus again before typing.
  `unconfirmed` can mean the app omitted its token. Look before starting
  it again. Other connections may continue while this one waits.
  References expire after 30 seconds or a share change, pause or lock.
  With 16 outstanding launches the next can still start with
  `"launch": null, "tracking": "unavailable"`.
- **Ask for a window.** `ask-window 41 use To fill in the address` asks
  about a window in `windows`, even one shown as a box. Options include
  `see`, `use` (the default), `all` and combinations such as `see+move`.
  View-only agents may ask only to see. Give a reason of at most 120
  bytes. Use the request ID in `window-answer W…` to wait for
  `allowed` or `refused`. Collect the answer once within a minute. A yes
  applies only to that open window, until revoked or the loan ends.
  A pause, lock or window close cancels a pending request. No answer
  counts as refusal. After a refusal wait a minute for that window.
  Three refusals in a minute block new requests until the count drops.
- **Use the clipboard.** An acting agent with its own cursor can send
  `clip 3 set hello`, paste with the app's keyboard shortcut and read
  `clip 3`. An empty `set` clears it. Reads can take 15 seconds. They
  return the agent's own text or text it just copied in an app if the
  agent can use all its windows. Other contents appear empty. An admin can
  see usage counts. For long text, send `clip 3 more TEXT` repeatedly on
  one connection, then `clip 3 set LAST`. Use the escapes of `type`.
  Keep each line under 16 KiB and the text within 1 MiB. Restart after
  any refused part. The CLI splits long `clip 3 set` arguments itself.
- **Report status.** Use `doing 3 working Running the tests`,
  `doing 3 waiting May I merge it?`, `doing 3 idle` or `doing 3` to clear.
  This self-reported status appears in Qooers, the bar and widgets.
  During a pause or screen lock, `me`, `bind` and status updates remain
  available.

#### Widgets for agents

An agent can add [widgets](widgets/README.md) where it may open apps.
`QOO_SHARE="${token:?}" qoo-widgets add todo` adds a list. For direct access,
`widget-way 3` starts the widget service if needed and returns its socket.
Send one JSON object per line, replacing `TOKEN` with the share token.

    {"as":"TOKEN","op":"add","id":"todo","store":{"items":[{"id":"1","text":"Read the plan"}]}}

| Operation | Purpose |
|---|---|
| `library`, `api`, `list` | Browse the library, read the [API](widgets/API.md), or list visible widgets and permissions. |
| `check`, `new`, `change` | Test, show or replace a widget from `source`. |
| `add` | Choose a library entry by `id`. Both `add` and `new` accept `settings` and `store`. |
| `put` | Update `store` or `settings`. Use `was` to check old store values. |
| `read` | Get values, optionally selected by `keys`. Supply the last `changes` and a `wait` of up to 60 seconds to wait for changes. |
| `source`, `remove` | Read the file or remove the widget. Removed widgets can be restored for a week. |

Use `from` and `chars` to page through `api` or `source` and continue at
`next`. Set `most` to limit response size in bytes. A large read can give
`too_large`. A change can succeed with a shortened reply marked `cut`.

Reading or updating values requires permission to type in the widget.
Reading or replacing source and removing a widget require full control.
A loan can have up to eight widgets. They stay when the loan ends.
A later loan with the same name does not inherit control. A widget an
agent writes or supplies data to needs a person's approval to fetch data
or see what is open.

#### Show selected windows to a guest

An *audience* shows a desktop with only the windows you choose. Use
`qooctl outputs` and `qooctl windows` to find your screen name and window
ID. This example uses desktop 1 on `HEADLESS-1` and window 5. Replace
the audience number after `new` with the returned `audience.id`.

    qooctl audience new HEADLESS-1 1 Robin
    qooctl audience 1 window 5 shown
    qooctl audience 1 view fit
    qooctl audience 1 see
    qooctl shot audience 1 robin.png
    qooctl audiences

Windows start `hidden`. Use `box` for a grey rectangle or `shown` for
the contents. Right-click a window's title to change *See* or *Grey box*
for Robin. The frame can say *Seen by Robin* and the bar shows an eye.
Use `others` in place of a window ID for the default, including future
windows. This is also on Robin's page in Qooers. A window's menus go
with it. Dialogs have their own permissions. The guest sees no bar,
notifications or pointers. For the view, use `home`, `fit` or `X Y ZOOM`.

For a live view, set the shell variable `socket` to the returned
`audience.socket` and start the VNC server. Keep it local unless you have arranged
access control. Anyone who can open the socket can use this view.

    WAYLAND_DISPLAY="${socket:?}" wayvnc -d 127.0.0.1 5910

End the view with *Show out* in Qooers or `qooctl audience 1 end`.
An audience number and socket are never reused in a session. A persistent client
can use `new-bound` to end the view on disconnect. With `new-strict`,
reducing access or locking the screen also disconnects viewers. Get
the new socket from `audiences`. Both modes need a persistent connection,
so a one-shot `qooctl` command would end the view immediately.

**Let a guest click and type.** Start a new audience with input, then
run wayvnc on its new socket without `-d`. Replace `2` with the new
audience ID.

    qooctl audience new input=on HEADLESS-1 1 Robin
    qooctl audience 2 window 5 use

You can also choose *Type* in the window menu. Grant use one window at
a time. The guest can click, scroll and type in that window and its menus,
even when another window covers it on your screen. They cannot use qoo's
frame controls, shortcuts or lock screen. New windows need permission of
their own. Click the guest's name to pause input, even across reconnects,
or right-click for *Show out*. Guest activity does not prevent automatic
locking.

**Letting someone use a window gives them access to the app.** They
can open other files in an editor, use your sign-ins in a browser,
run commands in a terminal or press a close button the app draws
itself. An app can remember text copied in another of its windows.
Only grant use to someone you would trust at that app.

## How it works

Many Wayland apps expect one seat with one pointer and one keyboard.
Some ignore extra seats or miss a seat added after startup. **qoo gives
each app one private seat** and manages the cursors in the compositor.

- **A cursor** has a position, input devices and a focused window.
- **Pointer.** The most recent cursor over the app drives its pointer.
  A click or drag keeps control until it ends.
- **Keyboard.** Each cursor types into its focused window. Cursors in
  separate apps work independently. Two cursors in the same app share
  that app’s keyboard.
- **New windows** take focus for the cursor that launched them, even
  when another cursor is using the same program. To avoid opening a tab
  in somebody else’s window, Apps requests a new window through the
  desktop file’s `new-window` action or an app-specific command in
  [src/apps.c](src/apps.c). Programs launched from a terminal make
  their own choice.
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
- **Menus and popups** take input from the cursor that opened them.
  qoo draws the panel, launchers and notifications so each can respond
  to the right cursor. Third-party bars get one seat like other apps.
- **Locking** covers the whole session.

For remote viewers, `wayvnc -t` requests a separate seat per viewer.
qoo gives each one a cursor.

## Why this foundation

qoo is written in C using **wlroots 0.19**. It provides a headless backend
for tests, screen capture and synthetic input. For more background, see
[this survey of multi-seat Wayland](https://blinry.org/multi-seat-wayland/).

## Layout

Run the headless end-to-end tests with `./dev test`. To select tests, give
part of a name, as in `./dev test test_homes_first_visit`. Inside the dev
container the same command is `python3 tests/run.py test_homes_first_visit`.
To split a run among containers, see [tests/parts.py](tests/parts.py).
[GitHub Actions](.github/workflows/check.yml) also tests the widgets, Mac
viewer and browser page on pushes and pull requests.

Add a test to the file for its subject in [tests/cases/](tests/cases/).
Import it in [tests/run.py](tests/run.py) and add it to `TESTS` there, in
the order it should run. Keep helpers beside the tests that use them.
Helpers used by several subjects go in [tests/support.py](tests/support.py).

Before and after a change to how something is drawn, or to what is kept:

- [tests/speed.py](tests/speed.py) does the same scenes each time (typing, carrying a
  window, the view of all desktops, lists) and says what they cost: processor time, how
  many pictures, how much of each was new, how much went to the graphics card. Keep the
  numbers with `--save`, and see them beside the next ones with `--against`.
- In the dev container, run [`python3 tests/pictures.py docs`](tests/pictures.py) to remake the README pictures. Append scene names such as `people menus` to choose just those.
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

All four read `qooctl stats`. Code that starts an animation can check
`qoo_output_slow()` to see if the screen is keeping up.

A busy graphics card can refuse a frame. qoo retries it. For each screen,
`refused` counts refusals and `taken` tracks how long retries took to
succeed. Compare `after_flip` for accepted and refused frames to see
whether the card was still displaying the previous frame.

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
    src/handoff.c    windows of the Mac around this machine: where they are, and who goes over to them
    src/match.c      a number on this machine's own screen, to compare with the one on that Mac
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
    src/field.c      the shared text field, selection and clipboard
    src/launcher.c   per-cursor launchers
    src/apps.c       installed apps (.desktop files), categories, search, icons
    src/svg.c        icons that are drawings, made into pictures by another program
    src/often.c      which apps somebody starts most
    src/site.c       a site's address typed in Apps: what is one, its browser, how to add it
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
    src/trying.c     trying keys and mouse there: what arrives, and from which device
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
    src/typing.c     where in their picture somebody types, for a phone's keyboard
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
