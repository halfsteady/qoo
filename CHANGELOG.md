# What changed in qoo

## 0.5.0 — unreleased

- A Settings page (in the launcher, or Mod+comma): shortcut key, terminal, wallpaper, locking, desktops, windows, qooers, agents, and this history. What you choose is kept in ~/.config/qoo/settings.
- Right-click menus: on a desktop in the bar (rename, add, remove, share), on a title bar or a window's button (snap, pin, move, close), on a qooer's pill (rename, colour, pause or end a loan), and on the bar itself.
- Every screen has its own row of desktops, which can be named, added and removed while qoo runs.
- A full-screen app gets a desktop of its own, as on a Mac, and the desktop goes when it leaves full screen. Push the pointer against the top edge to get the bar back.
- Windows snap to quarters as well as halves: drag to a corner, or Mod+Up and Mod+Down from a half.
- Pinning: Mod+P keeps a window on top of the others, Mod+Shift+P shows it on every desktop.
- The people and programs at the desk are called qooers. Each can be given a name and a colour, which are remembered.
- The Agents page keeps a list of Controlplaine installs, typed in or found through the Controlplaine on this machine. Lending the desktop to a task asks the install for its tasks at that moment; each install has its own connection, and the page shows what is lent.
- A drag made for an agent (`drag` on the control socket) takes about a quarter of a second, like a hand's, so it can move a window by a title bar the app draws itself, and start a drag-and-drop. A window moved that way is held by the spot that was pressed.

## 0.4.0 — 2026-12-21

- A cursor can be lent to a program over the control socket: to look, or to act, with a question on screen first, and kept to one screen if you like.
- Full-screen windows (Mod+Shift+F, or when the app asks).
- qoo draws its own pointer images, so they look right in a browser too.
- `./dev host` runs qoo on this machine, with your own apps, to use from a browser.

## 0.3.0 — 2026-12-20

- Desktops, and more than one screen, each with its own.
- Notifications, a lock screen, display settings, and bars and launchers from other programs (layer-shell).
- Virtual screens to view remotely.

## 0.2.0 — 2026-12-20

- A desktop shell drawn by qoo: the bar, a launcher for each cursor, window buttons, snapping to halves.

## 0.1.0 — 2026-12-20

- qoo: a Wayland compositor where every cursor has its own keyboard focus.
