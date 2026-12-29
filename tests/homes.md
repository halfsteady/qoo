# Home desktop tests

The tests in [cases/home.py](cases/home.py) start isolated qoo sessions. Select them with
`python3 tests/run.py test_homes_` in the test container. Each name below
has the prefix `test_homes_`. Use `Own(..., home=True)` to observe where qoo
actually started a person. For a new arrival, plain `Own(...)` goes to the
shared desktop and clears any focus acquired on the way. Older tests can
then arrange several people around the same windows.

## Who gets a home and who can visit

| Test | What it checks |
| --- | --- |
| `first_visit` | A new person starts at home. A second tab joins the same screen. Reconnecting returns to the last desktop. A borrowed pointer, an agent and a guest get no home. The monitor stays on its original desktop. |
| `already_known` | A name from settings that predate homes gets a home without being moved there. |
| `accounts` | The machine owner, a named account and an admitted sign-in get homes on their own screens. A pending person and the main screen have none. |
| `sharing` | Owners and admins have access. Invitations to one person or everyone, a personal exception and the opener's sharing limit affect what a visitor can see and use. Revocation takes effect during the visit. |
| `kept_and_customized` | The home has its own name, colour and infinite setting. It cannot be removed. “Only here” on a monitor keeps its owner off it too. |
| `invited_people_stay` | Filling the list of remembered people preserves a customized home, the invited person and the visit. |
| `archive` | Forget sends visitors away. Only an admin may return for a live window and send it to a monitor. A namesake starts empty. |
| `signed_again` | Renaming a signed-in owner preserves the home across restart. Forgetting and admitting the same account creates a fresh home on its next visit. |
| `reopen_namesake` | A reused name inherits neither a saved view nor an offer to reopen an app. |

## Pictures and windows

| Test | What it checks |
| --- | --- |
| `twenty` | Twenty homes and three simultaneous pictures still leave just one monitor. Ending the pictures preserves the homes. |
| `change_of_screen` | Resizing a visit, adding and removing a monitor, locking, unlocking and reconnecting preserve the visit. Removing admin rights ends it. A monitor cannot claim a reserved name. |
| `sleep` | The private app keeps painting while the physical monitor sleeps. A pixel check verifies the result. |
| `backdrop` | A built-in style follows a visitor and survives restart. The public desktop retains its background. The owner can return to the usual style. |
| `full_and_pinned` | A pin stays inside the home. Full screen adds and removes its temporary row there. Explicit sends move windows between home and a monitor. |
| `slow_start` | An ordinary first window arriving after its owner left or disconnected stays at home. |
| `foreign` | Waybar receives no private window title. Sending the window out publishes a handle and sending it back closes it. |
| `lending` | A loan in a home can see, capture, launch and drag there. It cannot change screens or send windows out. A monitor loan cannot enter. Forget ends the home loan. |
| `notifications` | Private messages stay out of monitor banners, lists and pictures, even after disconnect or hotplug. The owner can read the history. |
| `notices_from_apps` | A D-Bus notification follows the app even when its sender leaves. Losing access removes it from a visitor's history. |

## Saving and opening again

| Test | What it checks |
| --- | --- |
| `reopen_and_views` | The private file has mode 0600. A renamed visitor retains the invitation and the window's own limit. Zoom and pan return. The monitor offers only the public app. Public settings, views and offers omit private details. |
| `reopen_after_leaving` | Opening the same app on a monitor leaves the home offer intact. A slow restore stays home after its owner leaves. |
| `move_offer` | An explicit send updates both offer files immediately, in both directions. After restart the app reopens at its last destination. |
| `unreadable` | A newer, truncated, altered or overly readable file is left untouched. No saved app is offered in public or to a new home. |
| `unbound` | A missing owner leaves an archive even if everyone was invited. A replacement name gets no old app. A reserved connector in the public settings is ignored. |

## Cases added after the first review

| Test | What it checks |
| --- | --- |
| `admitted_later` | Waiting and admission survive restarts. The first visit creates the home. Keeping a person out ends their visit. Letting them back in restores access to their named home. |
| `invitation_after_forget` | A new person with the same name cannot use the old invitation. Even a grant on a particular window cannot open the home. |
| `switches` | After two renames and a restart, the general rule allows moving and a personal exception allows closing instead. Both visitors are denied clicks inside the app. |
| `reopen_full_and_pinned` | Both apps reopen at home. The pin stays pinned and the full-screen app returns to the ordinary row. Neither appears on a monitor. |
| `atomic_save` | An open reader keeps the previous file. A new reader sees the replacement with mode 0600. The last completed change survives a crash. |
| `single_writer` | A second session cannot read or replace a locked home file. The first session's name survives a restart. |
| `reserved_records` | A saved public view and offer naming a reserved connector are ignored and removed. |
| `widget_page` | A marked page opens on the requesting person's home even when launched from the main screen. It is absent from the monitor and another person's picture. The requester can leave and return to it. |
| `limit_leaving` | Moving an app to a monitor before a crash keeps its view-only rule on restart. A new visitor can see the window but cannot click in it. |
| `limit_arriving` | A personal restriction follows a window into a closed home, through a crash and back to a monitor. Removing it makes the window visible again. |
| `limit_after_revoke` | After an invitation is withdrawn and qoo restarts, inviting the visitor back restores the window’s general view-only rule. The old personal grant is gone. |
| `unwatched` | A monitor window continues to paint while an unattended home holds a pending frame callback. The home app resumes on return without another request. |

Two tests outside this group also exercise the transition to a monitor.
`test_a_screen_goes_from_under_an_agent` checks that a visitor denied
the first monitor can go straight to an allowed desktop on another one.
`test_coming_in_as_somebody_else` checks the starting homes of two accounts
before they visit public desktops.

## Checks outside this suite

The menu controls for owners and admins need checks with the UI integrated.
The [widget tests](../widgets/tests/run.py) cover the service separately.
`test_home_page` checks a browser page across restarts and moves.
`test_home` and `test_home_moves` check the switch between `home.json` and
`about.json`. The service keeps the enrollment in the home record. The
widget itself gets only an indication that it is at home.

The crash in `atomic_save` comes after a successful command. It does not
simulate a disk error or a crash in the middle of a write.

## Measuring idle homes

In the test image, run `python3 -Bu tests/homes-cost.py`. The six JSON
rows cover 1, 10 and 40 people with either no windows or five foot
terminals on one unattended home. One person is viewing the monitor.
Use a normal build and run without other tests for comparable figures.

- `rss_kib` and `private_kib` are for qoo alone. `idle_cpu_percent` is
  the percentage of one CPU used by qoo over 30 seconds, excluding children.
- `first_ms` is the median time from starting the session to receiving
  the first monitor PNG over three launches. `ready_ms` measures the last
  launch through connecting the viewer, opening any terminals at home
  and receiving the first viewer picture back on the monitor.
- `round_trip_ms` is the median of 11 trips home and back by command.
  `pictured_trip_ms` is the median of five trips with a PNG at each stop.
- `hidden` and `visible` count completed Wayland frame callbacks per
  terminal during separate bursts of 80 lines at 25 ms intervals. These
  bursts come after the idle and travel measurements.

## Checking an older version

Use a disposable copy. In a new version, give a home a distinctive name,
pan its infinite desktop and open an app from Apps. Stop qoo and copy the
entire test profile. Start the older executable on the copy. Check that
the name and view have not appeared on the monitor and that neither the
main screen nor the same person gets the private offer. Stop it and compare
the private file with the original byte for byte. Start the new executable
on that copy and check that the view and app return only at home.

This needs a separate old executable. The automated tests use the selected
build. An old version cannot record that it forgot and recreated an identical
person. See [the downgrade instructions](../README.md) before going back.

## As large as the owner's screen

| Test | What it checks |
| --- | --- |
| `size_owner` | Only the owner's screen says how large a home is. A visitor stays and sees it change. |
| `size_restart` | On a phone it keeps its usual size, or that of the larger screen before. |
| `size_windows` | Tiles are fitted, other windows stay within reach, and one that was moved by hand stays there. |
| `size_page` | A widget moves for the time being and goes back to where it is kept. |
| `size_infinite` | An infinite home leaves windows and tiles that are far away alone. |
| `size_pixels` | On a 1920x1080 screen one pixel of an app is one of the picture. |

## What people see of it

| Test | What it checks |
| --- | --- |
| `in_the_bar` | Home is the first button of the owner's bar and leads there and back. Admins and invited people have one button more, with a list by name, and it says whose home they are on. It goes with the invitation. The main screen has only the list, for admins. |
| `menu` | The owner and admins name it, change its background, make it infinite and let people in. A visitor finds only what looking takes, and somebody who is no admin any more changes nothing, even from a menu that was open. |
| `carry` | A window goes home and back by its menu and along with the keys, past desktops that are closed. Nobody takes somebody else's window home. Whoever lives there can put a visitor's window out. |
| `shared_with_somebody` | Whoever is let in finds one note about it, on their own screen and nowhere else, that leads there and goes when the invitation does. The menu there says what they may do and has the way back. |
| `on_a_phone` | The one button of a narrow bar is of the place they are on, and its list starts with home. |
| `in_mine` | Mine starts with what is at home. Sharing leads to who may come there, and can keep a window from them again. |
| `first_hint` | An empty new Home says in a line who sees it, on its owner's screen only, until the first window. |
| `reopen_minimized` | What was minimized is so again after a restart, and the card says so. |
| `reopen_visitor` | The card names a desktop by whose it is and closes when the invitation is taken back. |
| `stay_unnamed` | What somebody calls their home, and the name qoo has for it, is in nobody else's bar, menus, pages or search results. An admin finds the windows there from the main screen as well, as long as everybody at it is an admin. |
| `left_behind` | An admin finds the windows of somebody who was forgotten in the list, and sends them out. That desktop can neither be shared nor changed. |
| `later_windows` | An app there opens more windows, a dialog and a main window after its splash screen while its owner is elsewhere or gone: all of them there, none on the monitor. |
| `and_no_shared_desktop` | Whoever is kept off every shared desktop is at home then. |
| `slow_disk` | With a disk that takes a second, nobody waits for what moves there to be written. An invitation is in the file before it is said to be done. |
| `lend_page` | A cursor lent from the menu of a home is for that home, which is called by whose it is. |

## On the main screen

These have the prefix `test_visit_`. `Desk(s)` is somebody at the monitor: it
says whose home is on it and finds buttons and windows in that picture.

| Test | What it checks |
| --- | --- |
| `from_the_main_screen` | An admin goes there by the button and the list, clicks, types, moves a window and opens an app, and comes back by the bar, a key and the menu. The owner's own screen shows the same windows. |
| `found` | A window there is found in Apps, in *Mine* and on the owner's page in *Qooers*. One can be sent back to a desktop for all. |
| `two_at_the_desk` | Two admins at one monitor share the visit. What one holds the other does not take. Each keeps their own clipboard. |
| `clipboard` | A copy made there can be pasted on the main screen, and the other way round. The owner's clipboard is untouched. |
| `leaves_others_alone` | An agent on the desktop behind works on and is not told whose home it is. New windows go to the desktop behind. Adding and removing desktops keeps the way back. |
| `only_for_admins` | Somebody at the main screen who is no admin has no way there, and their clicks and keys do nothing. The visit ends when no admin is left in it. |
| `ends` | Changes of the monitor's size, forgetting the owner, a full-screen app, and leaving with a button held. |
| `leaves_what_others_hold` | A window that somebody else at that monitor drags as it begins stays on its desktop. |
| `locked` | The lock screen covers it. The password reaches no app there. |
| `drag` | A drag between two apps there arrives. Leaving ends it. |
| `other_monitor` | With two monitors the other one stays as it was, and typing follows the click. |
