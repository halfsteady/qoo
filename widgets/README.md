# Widgets

Small things that lie on the desktop: a clock, a to-do list, the news, a drawing that several
people work on. You take one from the library, or say in a sentence what you want and it is
made while you watch. Keep it, have it changed, or send it away.

A widget lies under all windows, has no frame, and is not in the bar. It belongs to a desktop,
so whoever may see that desktop sees it, and whoever may use it there can use it, at the same
time as you. On an infinite desktop it moves and zooms along.

## Set it up

    ./dev image             # if that was not done yet
    ./dev widgets bundle    # into ./dist-widgets, where qoo finds it at its next start
    ./dev widgets test      # its tests, with a pretend model and no network

Without this, qoo has nothing of it: no menu shows a widget. To switch them off later, put
`widgets = off` in the config file.

Asking for a widget, or for a change to one, uses the `claude` command, signed in as whoever
runs qoo. Everybody who may do everything with a widget can have it changed, agents too, and
that counts on that account. `widgets_ask = admins` in the config file leaves it to admins.

Without the command, or while nobody is signed in to it, the library works all the same: only what
needs a model is not offered. Where you would describe a widget or a change to one, it says what is
missing and, to an admin, what to do about that: get [Claude Code](https://claude.com/claude-code),
then run `claude` in a terminal in qoo and sign in. It looks again when you open the Widgets app or
have something changed, and with *Check again*, so nothing has to be started anew. `claude` is
found in the `PATH` that qoo was started with, and where its installers put it.

Admins have *Settings* in the Widgets app for this: with which account widgets are made (the one
`claude` is signed in to, or an API key), which model writes them, how long it thinks, who may
ask, and a button to try whether it answers. A key is kept in a file of its own that only whoever
runs qoo can read; of it nothing but the last four characters is shown again. From a terminal:

    qoo-widgets settings model=claude-opus-5-6 effort=medium
    qoo-widgets settings key=-     # reads it from the standard input

## Use them

- **Add one**: right-click the desktop, *Add a widget…*, or *Widgets* in Apps. Pick one, or
  write what you want. An address of a page puts that page on the desktop; a widget that
  somebody shared can be pasted whole, or as a link to it.
- **Try it**: what was made is there to be used. *Keep it*, *Change…* or *Dismiss*. A change is
  tried the same way, and what is not kept goes back to how it was, with everything in it.
- **Move it** by any empty part of it, and make it larger at its edges.
- **Right-click it** for its settings, a change, its name and picture, earlier versions, a copy,
  sharing, and to take it away. *Undo* is in its place for ten seconds then, and it can be put
  back for a week.
- **Call it what you like**: *Name and picture…* in its menu, or *…* on its card in the lists, is
  the page of a widget. Its name, a description and its icon are kept as you type; cleared, they
  are what its file says. Its picture is how it looks, unless you take one now, choose your own
  (PNG, JPEG or WebP, up to 24 MB) or ask for one. That is for whoever may have it changed.
- **Save it** to add it again, here or on another desktop, without what is in it. Everybody can
  add what was saved. To rename one or take it off the list is for whoever saved it, and for
  admins; one from before that was written down is for admins.
- **Find them**: *Widgets* in Apps, *On the desktops*, has every one that you may see, with a
  picture of how it looks now. Go to one and it comes before the windows until you turn to
  something else; bring it to the desktop you are on; take it away, or put back what was taken
  away in the last week: each says where it was, if you may know that desktop, who took it and
  when. What you type finds them by name, desktop or person, and a name that fits comes first; if
  it is only that of one that was taken away, that one does. In *Add one*, Enter adds the one that
  is called exactly that, and *Make it* makes a new one. The search in Apps finds them by name,
  too. That window is for whoever opened it: on the screens of others it is not there, except for
  admins. (At the main screen, whoever stands before it sees what is on it.)
- **On a desktop of your own** a widget is there for you, and for whoever you let in; it comes back
  there and nowhere else, and what it has to say (`notify`) is for you and them. In the lists that
  admins have, one on somebody's own desktop has no name. If somebody is forgotten, theirs
  wait where they are, for admins. One whose desktop cannot be told any more is not shown on
  another in its place: it is under *Kept back*, for an admin to put somewhere.
- **What was done**, by whom and when, is in *History* there, by day, for admins. It is searched by
  name, by person and by what was done. *Asked for* has what became of that, how long it took and
  what it cost. (With an account that is what it would be with a key.)
- **Any window** can lie on the desktop like a widget, such as a terminal with a log:
  `qooctl widget WINDOW on`. *A window again* in its menu undoes that.
- **A game** is for several people at once, each with their own pointer: who takes part, colours and
  names, turns, points and the result are the same in all of them, and come with the widgets
  ([`js/game.jsx`](js/game.jsx)). Whoever writes one, a person or a model, only writes its rules and
  its field: see *Games* in [`API.md`](API.md).

`qoo-widgets help` lists what a terminal or a script can do. Agents write widgets by
[`API.md`](API.md), and see what theirs looks like with `qoo-widgets check FILE PICTURE.png`.

## The library

| | |
|---|---|
| Every day | clock, weather, calendar, countdown, focus timer, habits, world clocks, picture, moon |
| Together | to-do, drawing, note, text pad, shapes and callouts, poll, board, score, who is here |
| Games | snakes, four in a row, dots and boxes, chess, fireflies (a race with a die), air hockey, painting the floor, out of the ring, light trails, pairs, minefield, word search, a jigsaw, night watch (all together) |
| To read | news and feeds, Hacker News, on this day, links, a page of HTML |
| Numbers | this computer, currencies, coins, a repository |

Each is one file in [`library/`](library), and a good place to start your own from.

## How it works

    protocol/qoo-widget-v1.xml   what qoo and a widget say to each other
    src/widget.c                 qoo's side: where they lie, who may do what, the door
    widgets/src/                 qoo-widget: runs one widget, and draws it
    widgets/js/                  what a widget is written with; what games have in common; its frame; the place to add one
    widgets/hub/                 qoo-widgets: the library, what is saved, the network, the model
    widgets/library/             those that come with it
    widgets/tests/run.py         tests, from asking for one to two people in it at once

- **Its own window, not a browser.** Each widget is a process of its own: a small JavaScript
  engine, a layout like that of React Native, and a picture drawn by the processor. It starts in
  a few milliseconds and does nothing while nothing changes. One that hangs or breaks takes
  nothing else with it.
- **Everybody has a pointer of their own.** A widget hears who pressed, drew or typed
  (`e.by`), and everybody has a place of their own in a text. What it saves is the same for all.
- **It gets only what it is given.** A widget's process can open no file and no connection. The
  hub fetches for it, from the hosts it names. One that came from somebody else asks first,
  host by host; addresses at home are always asked for, whatever a name out there is made to
  mean. Whose a widget is, and who may use it, is between qoo and the hub; the widget has a
  ticket for it, good for one window, and without one it does not come in.
- **What is open here is told with care.** A widget can ask for the names of the windows on its
  desktop and who is here. One that somebody shared gets that only after a yes, and any that
  gets it asks for each address from then on, before the name is even looked up. Windows and
  desktops that are kept from somebody are left out: that person may be the one who reads it.
- **It does not ask its own questions.** They come in a small window beside it, a process of its
  own with nothing of the widget in it. Only who may do everything with the widget can answer,
  and a yes counts once the question has been there for a moment.
- **HTML as a real page** reaches the hosts that are written in it and no others, so that it
  cannot look around in the network at home, nor tell anybody anything. It has a browser of its
  own for that, whose way to everything else ends at a proxy that is not there. An address opened
  as a page is a page like any other, and that browser is signed in where somebody signed in.
- **There is a lid on it.** A widget is one window, of a limited size, and never above the others
  by itself. Where there is systemd, each has 512 MB at most, with what it shares and keeps in
  memory counted, and all of them a quarter of the machine; the hub has 1 GB, and what makes
  widgets 2 GB. If memory runs out the widgets go first. There are 60 of them at most.
  Without systemd only the limits a process has by itself count, which are weaker.
- **They live as long as the hub, and the hub as long as qoo.** If something stops the hub, its
  widgets go with it, and it is started again: they are back within a second or two, with what was
  saved. The same if it fails by itself. After three times in a row they come back when somebody
  opens the widgets, or with the next qoo. One whose files are damaged is left out, and its files
  are left as they are: the others come.
- **What only somebody who pressed something may do** (open an address, choose from its menu,
  have it changed) the hub asks qoo about, and does not take the widget's word for. One press is
  good for one thing.
- **qoo decides who may use one**, with the rights of the desktop and of that widget, for each
  press and each key. It says nothing to a widget of somebody who may not use it.
- **It is known beforehand whether a model can be asked**: is `claude` there, and what does `claude
  auth status` say, which takes a tenth of a second and asks no model anything. A sign-in or a key
  that turns out not to be accepted is remembered until it is another one, for a quarter of an hour
  at most, so that nobody writes down a wish only to be sent away. What may come right the next time
  (the line, a busy model, an answer that does not work) keeps its *Try again*.
- **What is made is checked** before it is shown: it is run out of sight, and what goes wrong is
  put right first. A version that does not run never replaces one that does.
- **Sharing gives the file**, never what is in it. What it is called here is written into the copy
  (its picture is not).
- **Nobody but the process that draws looks into a picture.** The hub reads how large one says it is,
  and hands it to a process like that of a widget, which can open nothing; what comes back is a
  new, small PNG, and that is what is kept. So nothing of a file stays that is not to be seen, such
  as where a photo was taken. The pictures in Pictures and Downloads, and paths, are for admins
  who sit there themselves. Everybody can give an address (one in the network at home is refused)
  or use what they have copied. That is the clipboard of whoever presses, also on a page that
  somebody else has open. Nothing is read from it before, and an agent cannot do it.

What is saved is in `~/.local/share/qoo/widgets`: a folder for each widget with its versions and
its data (`on`, and `gone` for a week), those to be added again (`mine`, and `off` for a week), what
was set for making them, and the history. What somebody called one is `own` in its `about.json`,
beside what older versions read, and its picture is `picture.png`.

A picture from somewhere else comes by the hub's socket: `{"op": "picture", "id": ID, "data":
BASE64}`, one line of at most 8 MB, or `qoo-widgets picture ID FILE`. That socket is for whoever
runs qoo. From a phone one comes by the clipboard: *Clipboard → Send a picture…* in the browser puts
it there, and *Use what you copied*, under *Your own…* on the page of a widget, takes it. The hub asks
qoo whether there is one (`clip CURSOR formats`), and for its pieces once somebody has pressed
(`png-read`, then `png-next`; 8 MB, at most). A qoo that does not know these has no such button.

| Variable | |
|---|---|
| `QOO_WIDGETS_MODEL`, `QOO_WIDGETS_EFFORT` | which model writes them, and how long it thinks, until that is chosen in the settings |
| `QOO_WIDGETS_MAKER` | another program in place of `claude`. If it answers to `auth status` as that does, it is known beforehand whether it is signed in |
| `QOO_WIDGETS_BROWSER` | the browser for pages, if it is not one of the usual ones |
| `QOO_WIDGETS_DATA` | where things are saved |
| `QOO_WIDGETS_MOST` | how many widgets there can be, if not 60 |

## Not there yet

Sound, video and 3D; light colours chosen by themselves; a page of the network where shared
widgets can be looked through; one widget that several machines have at the same time; a picture that
is dropped on a page; a copied picture in a widget itself (what is copied reaches one as text).

## Licences

The widgets are MIT, as the rest of qoo. In the bundle there are also
[quickjs-ng](licences/quickjs-ng.txt) (MIT), the [Lucide](licences/lucide.txt) icons (ISC, some
MIT) and the typeface [Inter](licences/inter.txt) (OFL).
