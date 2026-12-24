# What changed in qoo

## Unreleased

- **Change screens and keep your place.** A new main screen can take over the old one’s desktops and views. Apps from a missing screen are offered on the main screen and keep their limits. The Lend page shows the main screen if the usual one is missing.
- **Limits on a window outlive a restart.** Whoever could only look at a window still can only look when it opens again. A window hidden from somebody stays hidden. Extra permissions end with the session.
- **Accounts for this and that.** With a sign-in, whoever the machine belongs to can come in as somebody else: type a name, and there is an account with a screen and rights of its own, such as one for work that has only the desktops for that. *Qooers* says what each of them may do, and renames, makes and removes them. Nobody else can come in as one.
- **An admin may do everything, and nobody can limit that.** Until now an admin could be kept off a desktop or a window by name, even by mistake. What was said of them before counts again once they are no admin. Menus and Qooers no longer offer it: to limit somebody, turn off *Admin* first. For anybody but the first one at the main screen that is remembered after a restart.
- **Full screen from an infinite desktop**, in the window’s menu. The menu says what happens: the app gets a desktop of its own, and *Leave full screen* puts it back in its place.
- **The monitor can go dark** when nobody has touched the mouse or keyboard at the machine for 5, 10 or 30 minutes (*Settings → General*; off until you choose). Desktops, windows and everybody who works from elsewhere go on as they were. The key or click that wakes it does nothing else.
- qoo remembers 64 people instead of 32, and as many rules for each desktop and window. *Qooers* says when such a list is full. An older qoo would forget those after the 32nd: keep a copy of the settings before going back to one.
- **Quicker from far away.** To a browser on a slower line the picture goes packed: up to half as much is sent while windows move, and it arrives sooner. Moving a pointer on the main screen copies only what is new, as on a screen of your own.
- A screen of your own that is a little larger than the desktop shows it at its real size, with a narrow margin: the letters are sharp, and drawing it costs less. It was enlarged by a few percent.
- An app that draws all the time costs less than half as much on a screen of your own, and on a desktop that nobody has before them: nothing is painted there that nobody looks at.
- The admin screen is called *Main screen* everywhere until you give it a name. The bar and the menus showed it as “1”.
- **Qooers, an app of its own.** Who wants to come in, who is here and where, and what each of them may do: in general, on each desktop, with small pictures of the desktops as they see them, and with single windows. *Who may what* has everybody and every desktop in one table, *Somebody new* what others may do when they come, and *Invite…* the address to give them. It is in Apps, for admins, and behind *Admin* in the bar of the main screen. On a phone held upright the list comes first. The page in Settings leads there; for others it says who is here.
- Taking two screenshots in the same second now saves both in Pictures. The second gets a suffix so the first stays intact.
- **The main screen is the admin screen, and only yours.** With a sign-in only whoever the machine belongs to can join it; other admins manage qooers from a screen of their own. *Admin* in its bar says so and opens the list of all qooers. The owner stays an admin, whatever another admin says.
- **Clipboard and Type on the admin screen**, as on a screen of your own: any letter there is, and your own clipboard there. Typing unlocks the screen, too.
- On a phone, held upright or sideways, the choices in Settings and menus and the buttons on a question are easier to tap. A name and its explanation have room of their own. Turn the phone sideways and the list of permissions stays a list.
- **Keep your place on an infinite desktop.** After a restart, the main screen and each person's own screen remember their position and zoom. Reopening an app leaves your view where it is.
- Windows waiting to reopen keep their places across desktop changes and another restart. If an app takes more than 30 seconds, you can try again from Apps. A slow app can finish opening after you leave without taking anyone else's focus. Qoo also keeps the last pan before shutdown and a finished copy from an app that just closed.
- Removing a desktop now moves its windows to the nearest ordinary desktop, skipping those reserved for full-screen windows.
- **Open again what was open.** After a restart, qoo shows you what was open: each desktop with its windows where they were, and whose they are. Open everything, only your own, or one window. It asks once, and until you decide it is also at the top of Apps. This is for apps picked in Apps, and terminals. What others had open is still theirs when an admin opens it. Settings → General has *Ask*, *In Apps* and *Off*.
- Scrolling costs less when others watch on screens of their own: the top left corner of the screen was sent along each time.
- Fixed: qoo told to stop from outside, as when the machine is turned off, was killed on the spot instead of ending in order. And after it had died, `./dev host` could find its port taken by the sign-in of the session before.

- **Everybody with a screen of their own.** One address (`./dev host`, or `qoo-door`): whoever opens it in a browser says what they are called, and has the same desktops and windows as everybody on a screen that is theirs. They go to another desktop, and look about an infinite one, without turning anybody else's. Or they join the main screen. Reload the page and it is as it was. On a phone there is a field to type in.
- **Signing in, through Tailscale.** `./dev host`, and `qoo-share --door --tailnet`, know whose machine somebody comes from. You are an admin at once; anybody else is asked about on the main screen before they see anything, and can be shown out again in Settings → Qooers. What you say of somebody goes with their account. The main screen is for admins, and its VNC port only for this machine. `QOO_HOST_SIGNIN=off` and `--no-signin` do without.
- `./dev host` looks first whether Docker and Tailscale are there and the ports are free, and leaves the session that runs alone if not. It used to end that one, with all that was open in it, and then find out. `QOO_HOST_SIGNIN` takes *yes* and *1* for *on*, and refuses what it does not know. `qoo-share` that comes to nothing takes away all that it began.
- On a screen of somebody's own, and in a guest's view, only what an app has drawn anew is painted and sent. It was the whole window for every letter: for a small thing that moves in a large window, twenty times as much. The same on an infinite desktop that is seen from further away.
- **On a phone** every window and desktop can be reached from the bar: there is a list of each, and a menu for the window you are in. Names used to run into the clock there, and there was no room for any window. On a wider screen, windows that have no button are in a list as well. The lists follow what happens while they are open, what Enter is for is always in sight, and Right opens the menu beside a window. When there is little room, the date goes first and the clock last.
- **Fit** in the bar of a phone, or *Fit to my screen* in a window's menu on any screen of one's own: the window you are in is as wide as your screen, and *Back*, in the bar however the phone is held, is where you were. Only you see it like that; the window stays as it is. It goes with you to another window, stays put while you press, keeps the place you pressed in sight when the phone's keyboard comes up, is before whatever others put over it, and ends when the window is closed or put away. (`qooctl view 3 near 5`, `qooctl view 3 back`.)
- A screen of somebody's own can be as sharp as the display it is on (`qooctl audience 1 size 390x750@3`, or `scale=3` at `qoo-door`): two or three points of the picture for each one, each way. On a phone the text of a whole desktop can be read then. `qoo-door --points` says how large a picture may get by it, and if there is not the memory for one it is less sharp instead of refused, until the page says again how big it is and there is. Nothing changes on anybody else's screen.
- A screen of somebody's own costs about half of what it did while somebody points or an app draws a little: only what is new is copied for whoever looks at it, and not the whole picture each time.
- Fixed: an agent that is kept to one screen, or off a desktop, sees no part of a window from there that hangs over the edge: it is grey in its pictures. It could not be clicked or read about, but was in the picture.
- Fixed: a dialog that a guest's window opens is not theirs to use, or to see, until that is said of it. It went with its window, as it does for people with a screen of their own; but a dialog to open a file shows a guest all the files there are.
- Whoever watches an audience that is `new-strict` is disconnected by the lock screen, too.
- Fixed: two people in one app each paste what they have copied themselves. An app that had copied something for one of them pasted that for the other, too. And what an app is slow to copy goes to whoever asked for it, not to the one who has clicked there since.
- On an infinite desktop the percentage in the bar of a screen of one's own opens a small menu: *Zoom in*, *Zoom out*, *100%* and *Show all*. On a phone there was no other way to go nearer by steps. 100% shows the window you are in.
- On a phone what somebody may do is chosen from a list, with a line on each of what it means and, where it cannot be, why not. It was six small buttons side by side.
- Lending: above the button it says in one sentence who gets what, where, and what the programs it starts can reach. A desktop, a screen or a task that has gone meanwhile has to be chosen again: it was the one you are on, without a word.
- What you copy can still be pasted once the app has been closed: its text, formatting, files or picture. Not what a password manager marks as not to be kept, and nothing of what agents copy.
- **Middle-click paste for each cursor**, between apps too. What somebody selects is theirs: another person who comes to that app does not take it away, and pastes their own.
- **Dragging from one app to another**: text, links and files, as from the file manager into a page, an editor or a terminal. It is copied, where you may use both windows. What you carry is shown at your pointer; whoever may not see the window it comes from does not see that either. Several people can do that at the same time. Not to or from an agent's program yet, nor into an app that somebody else is using just then.
- **To a window that is covered, or on another desktop:** hold what you drag over its button in the bar, or over the desktop's number, for half a second. In the lists of a narrow bar too. The keys that change desktops take along what you drag.
- Fixed: a key that was let go of in the middle of a drag, such as Ctrl, stayed down for the app it came from: the next letter was a shortcut there.
- **Recent notifications.** A click on the clock, or *Notifications* in the list of desktops on a phone, shows the last 20 messages: to each only what they could see when it came and may still see. They are kept in memory only, and *Clear* empties one's own list. On a screen of one's own a dot at the clock says that something has come, and a message that has faded still leads to the window it came from.
- **Find a window by its name.** *Apps* finds open windows too, by title or app, on every desktop that is open to you: Enter goes there, on a screen of your own without taking anybody along. An app's name or a command does what it did.
- An agent does not see what somebody types into their *Apps*, nor how much was found: that menu is a grey box in its pictures, it cannot press there, and typing in it does not send the agent to look again.
- Fixed: what a desktop is called that is closed to an agent was left out of what the agent is told, but was in its pictures: in the bar, beside a pointer, and in a menu or a list that somebody had open. It is grey there now, and so is a list that counts windows it does not know of.
- An agent is not sent to look again for what it could not see: a picture of one screen stays good while somebody opens a launcher, moves a window or has a panel on another, or something changes on a desktop that is not showing; and a list while a row that is out of sight in it is called something else.
- Notifications: an app that sends a great many pushes out its own first, and not what somebody else's app said and nobody has seen; the time to answer a question runs while it can be read; and a notification makes pictures of its own screen old, and no others.
- `after MS COMMAND` waits for what stays, and not for something that came and went; answers at once when a menu has opened, or for a command that says where the keys go; and names the screen when the cursor is on another desktop.
- An agent has a clipboard of its own to use: it can paste a long text in one go, and take out what it has copied in a window that it may use. It never gets what a person copied, and an admin sees how often it did either.
- Whoever presses a window that they may only look at is told so beside the pointer, and where what they type goes; the same for its button in the bar, and for *Apps* where they may open none. A click on somebody's name goes to the desktop that they are on. On a screen of one's own, a window's menu says which of it is for everyone, notes speak to you as you, and the lock says whose password it wants.
- The clipboard, to and from outside: a text that keeps coming for ever ends after 15 seconds; one from an app that writes it and is gone at once arrives; what is no text says so; and pastes into programs that do not read keep no more than 8 MB, however many there are.
- An agent can ask for a window: `ask-window 41 use To fill in the address`. Whoever is at the main screen is asked on the desktop, with what it could do then and what it says for itself, and a yes is for that window only. `window-answer` says what came of it. Until now it was refused, and its person had to find the menu.
- Questions appear on the screen where a person was last, and not where an agent has just clicked.
- `after`: where a click took the keys to another window and they came back, what the click was for is still waited for; and if there is no memory or timer for the wait, the answer says that it is not known.
- A picture is old too when a launcher that came into sight with its desktop closes again, and when a window that reaches over from the next screen goes behind or before another.
- `qoo-share`: a virtual screen that was made for a viewer is not forgotten when the next viewer does not start, or qoo does not answer just then.
- All desktops at once, with several people: three fingers belong to the screen they came down on, and are let go when the pointer leaves it; two who scroll do not add up; a window that closes while it is carried is out of that hand; and while the row is moving, a click below it waits until things are where they are drawn.
- The log of `./dev host` is in memory, and has all that the apps say: past 16 MB it is cut to its beginning and its end.
- `./dev host` and `qoo-share` look first at every port that the new one takes, also those the running one does not have; and a virtual screen that `qoo-share` added goes with `qoo-share stop` though its viewer has ended by itself.
- Notifications show the picture that an app sends with them (`notify-send -i` of today sends it another way than it used to), or else its own icon.
- Fixed: with two programs asking for a cursor one after the other, the first could be told of the other's; a page that came back over a new line was turned away if it was full, though its old one was dead; who waited at the door could be forgotten for somebody newer; what an agent had started was not known any more after 64 other programs; large icons were kept as large as they came, up to 16 MB each.
- An agent can be told what is different after something it did: `after 800 click 3 420 180` answers which windows are there now, or not any more, and where its keys go, as soon as that has come to rest. It takes a picture less to find that a dialog has opened.
- Fixed: the note under the bar goes on saying what is so: when a window is called something else, and when somebody comes or goes and the bar moves under a pointer that rests. It used to be about what was there before, until somebody moved.
- Fixed: a desktop that is filled by a window of no known app is called after that window in every bar at once, also when the name changes.
- Fixed: a screen that is switched off has no bar any more. With another screen put where it was, the old bar lay there and took the clicks.
- Fixed: `./dev host` ends no session of yours for a port that another program has, also when the viewer of that session has stopped; and what is left of that viewer is not taken for another program.
- Fixed: a page that is closed takes only what it holds itself. A tab closed with Ctrl+W took the window, and whatever was being dragged, out of somebody's hand at their other device.
- Fixed: `qoo-door` does not wait for a qoo that hangs. Who comes in waits 15 seconds in all (`--slow`), and not for every step; when the picture stops they hear of it at once; and what they do is not kept to be done much later.
- With their screen open on two devices, the first that somebody looks at decides how big it is. `qoo-door` hears from a page that it is out of sight (`away`), and then it is the other one's turn; a phone that comes back over another network has its place again; and a page is told (with 1012) when only what sends the picture has stopped, so that it can go on by itself.
- Somebody who has their screen open twice, on two devices or in two tabs, can close one of them while they drag or type in the other.
- Whoever goes away before their screen has opened takes up no place at the door, and leaves no screen behind. When qoo does not answer they are told so after 15 seconds, and a viewer that hangs is ended and not left running.
- Others still see where somebody's pointer is while an app hides it from them, also when qoo draws its pointers anew. And with a graphics card, "Locked" on a screen of somebody's own stays in the middle.
- On a sharp screen of somebody's own, and with *Fit*, the titles and buttons of windows, names and pointers are drawn as sharp as the screen is, and no longer made larger.
- Fixed: with a graphics card at work (`WLR_RENDERER=gles2`), the names of others were missing on a screen of somebody's own.
- Fixed: the dialog of an app no longer disappears behind its own window when that is clicked. It stays on top with a window that is pinned on top; one that is on another desktop is left where it is there; and one that comes back to its window is before that again.
- The page on a phone: the picture is as sharp as the phone is, the screen fits above the keyboard, and there is a row of keys a phone does not have (*Esc*, *Tab*, *Ctrl*, the arrows). It says which screen one is at (*My screen*, or *Main, shared*), has a tip for the first time, and fetches the picture again by itself when only that has stopped.
- For agents: whoever starts an app is given a name for that (`"launch"`), and can ask which window came of it: `launched CURSOR LAUNCH`.
- For agents: a click goes by the picture in more cases: a row of the launcher that says something else by then, a window that has grown over from the next screen, a panel of another program that has moved. The second press of a double click is not made when the first has put away what was there (`"pressed"`); it went to whatever was behind that. A text, a drag or a picture that is cut short says why, too (`"about"`).
- Several people and agents at once cost less: a pointer is drawn only for those who are on the same desktop, a bar only when something in it is another, and for the picture of one window only that part of the screen is read.
- For agents: a refusal as `stale_ref` says what to look at again (`"about"`), and `me` where the keys go (`"keys_to"`). A picture is good for its own screen only, and not for a button of the bar that has another meaning by then, nor for the bar that comes out from the edge as the pointer gets there. When a screen shows nothing new there is no picture, and not an old one that looks new.
- For agents: what happens on one desktop no longer makes the picture of another out of date. A key that a menu keeps from its app, and a click on somebody else's launcher, are refused as `busy`, and no longer answered with `ok`. A text that starts an app from the launcher stops there, and does not go on in the window behind it.
- Fixed: at the door, a picture that never comes no longer takes up a place, and one that breaks off is no longer taken for the end of qoo.
- Fixed: somebody who comes to a desktop where the window in front is not theirs to use is given the next one to type in.
- `./dev host` looks at more before it stops the session that runs: that the image is there and is not from before the update, that Tailscale answers, and that this machine has the address. It says that qoo is up only when qoo answers. It waits 20 seconds for that and no longer, also when qoo hangs.
- Fixed: whoever watches a desktop all day no longer has every window that ever was there kept for them; and `qooctl minimize` says so when it is told something it does not know.
- For somebody who is new: on an empty desktop the button of the apps says *Apps* on a phone too, and *Apps off* where they may open none; beside the name of the window they are in it says *3 windows* if there is room, and not only *3*; the way to who else is here is called *This desktop and people…*; and the question whether to let somebody in says that it can be answered later.
- Fixed: turning a phone could end its picture. The library that wayvnc sends it with (neatvnc 0.9.1, as Ubuntu 26.04 has it) reads past the end of a picture that got smaller while a slow viewer still waited for the one before. The image has 0.9.6 now, which does not.
- Fixed: whoever changes desktop, or loses the window they were in, is given the one in front to type in. It could be the one behind it, where a window that is pinned on top came together with a dialog of its own.
- Fixed: a window that comes back, or that an app opens late, is drawn in front when it is the one in front. One that turns out to be a dialog of another later on is put before it then, also when what is between the two is on another desktop.
- Fixed: a window that is carried about the overview goes where it is let go of, also when desktops are taken away meanwhile. And what a menu says of a desktop is not done any more once the screen it is on has been turned off.
- Fixed: a window that opens for nobody in particular is not put over one that is pinned on top.
- Fixed: a window that is carried from an infinite desktop to a screen with edges has its title where it can be reached.
- Fixed: when the screen gets narrower while a question is there, *Allow* could come to be where *Refuse* was, under a click that was on its way. Such a click is no answer now.
- Fixed: a window that is carried in the overview by somebody who leaves, or by a program that ends, stays where it was, and others can carry it. One that is sent to another screen or desktop meanwhile stays there.
- Fixed: something dragged out of a window is not dropped where it happens to be when somebody goes to another desktop by the keys. Another button does nothing meanwhile.
- Fixed: something dragged from one window of an app to another is no longer dropped on the way, over the desktop or somebody else's window between them.
- Fixed, in the overview: a window goes to the desktop where whoever carries it lets go, whatever somebody else points at meanwhile. Enter is only for a window that is on the desktop shown. It no longer closes after a minute because somebody has a screen of their own.
- Fixed: a question to the main screen that there is no room for is refused in time, as any other, and does not keep others from asking. Notifications are as wide as a small screen has room for.
- Fixed, in the lists of a narrow bar: a list stays with the screen it was opened on, a list or menu closes when that screen is gone or off, what is picked stays in sight when others come before it, and *New desktop* stays picked when desktops go. In Settings and the other menus, scrolling no longer changes what is picked.
- Fixed: with a name of middling length, the buttons of a narrow bar could lie on each other.
- Fixed: the frame of a window that is shown small lay over the first letter of every line in it, and its corners could be open. A window that fills the screen has none over its first column either.
- Fixed: a click on the frame below the last app in a short *Apps* started the one after it. Stopping somebody for a while also stops a key they hold down in *Apps* or a menu.
- *Apps* is as wide as there is room for, and stays open with what was typed when a phone is turned or its keyboard comes up; so do menus, Settings and a name that is being typed.
- A menu that is closed is gone at once from an infinite desktop that is seen from further away, also when its app draws nothing after that.
- **The page for a screen of one's own** has *Clipboard*, to take text there and back, and *Type* sends what is written as it is, in any alphabet. Whoever comes back to it goes on where they were, or is told within five seconds that the line is gone and can resume with one click. A key that was held when they left no longer stays down.
- A page can ask `qoo-door` whether its line is still alive (`here`), and hears at once, and whether this is the screen it had before. For a phone that was in a pocket.
- Screens of one's own and infinite desktops:
  - When the window somebody types in is closed, their keys go on to another one only if they can see it. On an infinite desktop it could be one that was screens away.
  - An infinite desktop that becomes an ordinary one ends a resize that is going on there, as that window has been moved. Whoever was far out looks at what there is when it is infinite again. Moving about another desktop is not interrupted.
  - A window on every desktop stays on the glass on a screen of one's own too, and is moved and made bigger as far as the hand goes, at the main screen as well.
  - When a desktop goes, or a new one comes in between, whoever comes back is on the one they left, and whoever moves about one goes on doing so.
  - What was fitted into view is fitted again when a phone is turned; otherwise something of what one saw stays in view, as big as it was.
  - A window that is closed while it is carried to **+** in the overview leaves no empty desktop behind.
- **Text to and from a cursor's clipboard**: `qooctl clip 2`, and `qooctl clip 2 set TEXT`. A page at `qoo-door` can have text typed as it is, whatever letters it has, and put it on, or get it from, the clipboard of whoever has that screen, and of nobody else.
- **One kind of qooer.** People and agents are in one list, with the same settings; an agent has that written beside it. One page, *Qooers*, for all of them. Whoever is at the main screen is an admin, and can make somebody else one.
- **Who may do what, in five steps**: nothing, a grey box, look, use (click and type), all (move, resize, close). For somebody in general, for a desktop and for a window; for one of them or for everybody, chosen in one row instead of ticked. As it comes, everybody may do everything, agents too: the limit to their own windows is now a choice, *Own apps*.
- **Lending is a step of its own**: *Lend a cursor to an agent…*, choose the install and the task, see what it will be able to do, and lend. It is no longer in the settings, and nothing is asked twice. What you choose is for that loan, unless you save it as the usual permissions.
- On an infinite desktop a window's menu has no full screen, pinning or tiling, and its frame no maximize button: they mean nothing there.
- Somebody who is kept off the desktop they are on is taken to one they may use. They used to be stuck there. If none is open to them, a screen of their own says so until one is.
- *Keep them to* a desktop, in somebody's menu, is for a while: *Remove this limit* brings back what was said before, also that they were not to be on some other one at all. It is about all screens, also one that is plugged in later, and all desktops, also new ones; and it holds for somebody who has left and comes again.
- Somebody with a new name or colour is still who they were: what was said of them goes with them, also on screens that are not plugged in just now.
- A name under a pointer no longer lies over a menu: it fades there.
- What a qooer may not see is not in the pictures they are given, nor in what the bar, a note or a list says, down to the name of a desktop that is closed to them.
- Fixed: qoo could end when a screen was added after the one an agent, or somebody with a screen of their own, was on had gone.
- Fixed: qoo could hang or end some time after a screen without a display got another size or went away. The pictures of such screens are now in memory of qoo's own, and one that there is no room for is refused instead of ending qoo.
- **Infinite desktops**: right-click a desktop in the bar and tick *Infinite*, and it has no edges any more (all of them at once: Settings → Desktops). Drag its empty part, or use the wheel or two fingers there, to move about; Mod+wheel, Mod+plus and Mod+minus or a pinch to zoom, Mod+0 to see everything and to come back. Windows work at any size. A map in the corner shows where things are and takes you there. You cannot get lost: the view stops at the outermost windows. Untick it, and its windows are all put back on the screen.
- **All desktops at once** (Mod+Ctrl+Up or Mod+W, the new button in the bar, the Mission Control key, or three fingers up): a live picture of every desktop of the screen, and the windows of the one showing side by side. Go through them with the arrows, the wheel or a swipe; click a window or a desktop to go there; drag a window onto a desktop, or onto + for a new one.
- **Swipe** with three fingers sideways to pull the next desktop in.
- **Point at a desktop in the bar** and it is shown in small, live, and says when something is full screen.
- **Animations**: desktops slide, windows grow, shrink and fade, minimized ones go into their button. Settings → Appearance → Animations switches them off.
- The desktop a full-screen app gets is called what the app is called, not what its window is titled at the moment.
- A window whose screen is unplugged goes back to it, to its desktop and its place, when the screen returns.
- The question whether to lend a cursor has buttons, Allow and Refuse, and only a person's click on Allow counts. Nothing else can answer or reword it.
- Lent cursors: what one is kept off can no longer be reached by a picture, the panel, Tab, a pinned window or a screen added later, nor by going on typing there from another screen when the desktop is closed to it; a program an agent started never gets a person's keys; an agent whose only desktop is removed waits, and qoo says so.
- **An agent can be kept to its own windows**, and let into yours one by one, by desktop, or all of them. Take it back and it is out at once. A window says who started it.
- What a lent cursor starts can show windows, and nothing else on the screen. *In a container*, when you lend, or `share new apart=on`, goes further: they run in a container of that agent's own, with a folder of its own and without your files or a network. It needs Docker. Without it they run as you, as they did.
- What you have copied reaches an agent's program when you paste there, not when you click on it.
- **A desktop as somebody else sees it** (`qooctl audience`): one more picture of a desktop, for somebody who may not see all of it. Each window is hidden from them, which it is until you say otherwise, a grey box, or shown; a window's menu says so for that one, and the desktop's for all the others. Watch it live with a VNC server at that audience's own socket.
- **Guests** (`audience new input=on`): they can also use the windows you let them, with a cursor of their own that you can pause or show out from the bar. They click on what is in their own picture and reach nothing else.
- A program that has a keyboard or a mouse of its own can no longer bring qoo down by what it says of them.
- A key that is held down when a cursor leaves a window goes up, also when somebody else is in that window too. It used to go on there, as if it were theirs.
- What a right click pastes is what the one who clicked has copied, also when somebody else has typed in that app meanwhile.
- An agent's window that goes full screen gets its desktop without turning your screen to it. Before, what you were typing could end up in it. An agent presses no notification of yours, its keys do not go to a menu you have open in another window of the same app, and one that is stopped halfway does not finish its click.
- When several are in one app, the window that opens is for whoever has just clicked there or pressed a key that does something, not for whoever typed last. What a qooer that has gone had started is not taken for the next one's.
- A picture on its way to a program when its share is ended, paused or shut out of something, or when the screen is locked, does not arrive any more. Before, that one still did. The same goes for any other long answer, and for a drag or a long text, also when the pause or the lock was a short one.
- Nothing waits for a program any more: pictures are made in the background (the desktop stood still for 135 ms for each), a program that does not read its answers holds up nobody, and long texts are typed at a pace the app can follow (they used to end it). Accents, dashes and € are typed as they are.
- Going to a desktop with a big background picture, the lock screen, and changing a screen's scale take a fraction of the time.
- The launcher runs what you type as a command when that is what it is, and says when there is no such program. Quitting asks first if windows are open. The lock screen warns of Caps Lock.
- `./dev host` and `./dev hw` leave the shortcut key and the terminal to Settings, clean up after themselves only, and say so when a build fails. `qoo-share stop` takes away the virtual screen it added.
- For programs with a lent cursor: what is not theirs to use is refused with the code `denied` and says how a person can open it, `windows` says which are `usable`, and typing while in no window is refused rather than lost. For people: `window-open`, `desktop-use`, `share-windows`, `share new windows=own|all`.
- For programs on the control socket: numbers and names are checked, a line that is too long is refused, an answer nobody reads for ten seconds ends the connection, `notifications` lists `buttons`, `launcher` says which row runs a command, and there are `overview` and `swipe`.
- Fixed: qoo stopped when a screen was removed while something on it was full screen, maximized or being dragged, or while a pointer rested on its bar; when it was given a place that is not a number; and when keys or buttons were held as their cursor went, they stayed held. A window kept the colour of a cursor that was no longer in it when its screen had gone.
- Picking an app that is already running from a launcher opens a new window for whoever picked it, on their desktop. Before, an app such as Mousepad added a tab to a window it already had, which could be someone else's, on a desktop the picker was not looking at. qoo uses the app's `new-window` desktop action, and knows the way for a few apps that have none.

## 0.6.0 — 2026-12-21

- A qooer is on one desktop at a time, and is seen only there. When someone else turns the screen to another desktop it stays behind: a person's comes over when they next use their mouse or keyboard.
- A cursor lent to a program works on desktops nobody is looking at. The desktop it is on is kept going out of sight, with its windows, panel and pointer, and the program's clicks, keys and pictures are of that desktop. It goes to another desktop by itself (`desktop`, or by focusing a window that is elsewhere) without turning the screen, and the screen being turned does not move it. Go to its desktop and you find it at work.
- When a qooer starts an app that someone else already has running, and the running app opens the window, that window belongs to the qooer who asked: it opens on their desktop and takes their focus, not the other person's.
- A refusal on the control socket says whether anything had been done (`"dispatched"`), and screens without a monitor keep their names (HEADLESS-2 is the second one, whatever else has gone on).
- You can say which desktops a qooer may use: tick them in its right-click menu, or *Only this desktop* / *All of them*; a desktop's own menu lists who can use it. A lent cursor kept to desktops is not told about windows on the others and cannot go or send anything there. *Keep it to the desktop that is showing*, under *When lending*, starts a loan that way.
- Desktops have colours: *Colour* in a desktop's menu or on the Desktops page. Small dots on a desktop in the bar show who is on it.
- Pointing at things in the bar lights them, and after a moment says what they are. Pointing at a qooer puts a ring round its pointer on the screen, or round the desktop it is on, without changing anything for it.
- Settings → Appearance: eight background styles, or a picture (PNG, and now JPEG) typed or picked from ~/Pictures; a 12 or 24 hour clock with or without the date; the size of the pointers, changed while qoo runs.
- A lent cursor's name on screen is the short one (the task, not the machine after it), and its pointer no longer disappears while an app hides its own.

## 0.5.0 — 2026-12-21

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
