# Mac host and feasibility probes

The alpha host's Swift protocol reader and writer, H.264 encoder and
Annex B converter live in `src/`.
The local experiments in `probe/` use AppKit, SwiftUI, ScreenCaptureKit and
VideoToolbox. No network server runs here. Build on macOS 15 or later
with Swift 6 and a matching SDK.

## Mac desktop host (experimental)

Sharing requires macOS 15.2 or later and a graphical login. Choose a
single window in the system picker or share checked apps. The picker
requires no general Screen Recording grant. App mode checks existing
Screen Recording access before looking up windows. Without access it
can still list and open apps. The picker is view only. App sharing starts
view only and can allow limited TextEdit input for one connected viewer.
The SSH relay stays separate.

From the repository root on the Mac, `make -C mac/host host` builds
`qoo-mac-host` (relay) and `qoo-mac-share` (command-line picker).
`make -C mac/host host-app` also builds a desktop alternative,
`mac/host/build/Qoo Mac Host.app`, signed ad hoc by default. Its bundle
identifier is `com.halfsteady.qoo.mac-host`. The two desktop hosts share
the same socket and lock. Starting a second host leaves the first alone.

### Pairing and sharing over HTTPS

For a first test, follow [Five minutes with one Mac window](first-try.md).

The default host includes pairing and SSH. Use `make -C mac/host install`
to build and install it. `PAIRING=1` is equivalent. For SSH only use
`make -C mac/host PAIRING=0 install`. Other values of `PAIRING` are errors.
Check the final line for **pairing and SSH** or **SSH only**.
For just the pairing executable use `make -C mac/host build/QooMacHostPairing`.
To package without installing use `make -C mac/host host-app`.

Both builds open the same window each time. Reopen the app or choose
**Qoo → Open Qoo…** to bring it back. Closing the window leaves sharing
running. **Stop Sharing** is always at the top. If you already enabled
automatic SSH sharing, the first line says **SSH on launch**. Stop that
share to pair or use a saved site. SSH actions are under **Qoo → More**.
Both builds keep the same app list and SSH relay path. In either build,
a changed list or an app that fails identity verification clears
automatic sharing on launch. Review your choices before enabling it again.

1. With one saved site, check its address and Mac ID, then skip to step 4.
   With several, choose from **Saved Sites** and skip to step 4.
   The site stays visible during sharing. After you stop, the host checks
   that the site is still saved and keeps it selected. To switch sites,
   choose **Another Site** while idle. Closing the window lets a pending
   site lookup finish so you can use the menu. These lookups read only
   the attributes of this host’s Keychain items.
2. For a new site use **Paste** or ⌘V under **Connect to qoo**. Enter the
   full HTTPS site, such as `https://computer.example:6082`, without a page
   or sign-in details. Choose **Review Site**. Check the site and Mac name
   before choosing **Get Pairing Code**.
3. Compare the six digits in the app with the approval page that opens in
   your browser. Approve only if the site, name and digits match.
4. **Paired** means the identity is saved. For a single window, click
   **Choose…** beside **One window**, then **Apps → Mac windows** on the
   intended qoo desktop. Pick one window on the Mac when the viewer arrives.
   Anyone sharing that desktop can see it. The typing switch stays disabled.
5. For whole apps, use **Add Apps…**, switch on the apps to share and check
   Screen Recording under **Access on this Mac**. Click **Start** beside
   **My apps** and confirm the app list for this site. The same per-viewer
   control restrictions apply as with SSH.

The host reads the saved credential only when starting a paired share.
Qoo skips its one-time Keychain reminder when it has verified both builds
as Developer ID apps with the same signing identifier and team. macOS may
still ask for access. Check the app and site before allowing it.
If reading fails, review Keychain access and choose
**Try Again** beside the same sharing mode.
Closing setup or granting access never starts sharing.
A single session holds the account lock without a local SSH listener.
**Stop Sharing**, Quit, lock, sleep and switching users end the connection.
The host stops capture immediately. For a connected viewer it drops queued
pictures, sends the same final BYE as SSH, then requests a normal WebSocket
close. Bytes already submitted to the network may still arrive. If the
connection stalls, the host cancels the drain after 900 ms (180 ms on
sleep). A viewer that has sent no bytes gets no greeting or BYE.

A viewer leaving ends a single-window share.
App sharing waits for another viewer with input off. A network failure
retries with backoff while sharing is still on. A new single-window session
requires another picker choice. When the same paired Mac reconnects,
qoo can replace a stale connection. The old connection stops without
reconnecting or forgetting the pairing. App sessions lasting under five
seconds pause one second before reconnecting, even if the Mac spent
a long time waiting for that viewer.

The app stores one pairing per HTTPS origin in the local Keychain with
sync disabled. Review the same site and choose **Forget…** to delete the
local copy. Remove the Mac separately on the qoo site to revoke it there.
If you cancel after approving or saving fails, check for a leftover entry
on the site before retrying. Removing a connected Mac on qoo stops the
session and tells the host to forget that pairing. If the Mac was offline,
a refused connection stops sharing and leaves the local copy for review.

### Available updates

When sharing connects to a paired site, the host compares its Mac source
with the app offered there. If the site has a newer version, **Get It…**
at the bottom of the window and **Qoo → Get Newer Version…** open that
site’s `/mac` page. Download and replace the app yourself after sharing.
A locally signed build may need access again. The host never polls,
downloads, installs or interrupts a share to update.

The comparison uses the optional `Qoo-Mac-App` header on the existing
`/mac/v1` request and 101 response. It contains 40 hexadecimal digits for
the Git tree of `mac/host`, one space and 1–12 decimal digits for the last
host commit time in Unix seconds. Only a different tree with a later
time qualifies. Missing or malformed values leave the hint off. Each
successful connection replaces the result for the selected site and Mac
ID. The header never supplies a URL.

Before signing, `make host-app` writes `QooSource` and `QooSourceTime`
into the generated Info.plist. For a clean host directory with full
history, it reads the tree and time from Git. For a shallow checkout,
pass both `SOURCE` and `SOURCE_TIME` from the full history of the same
revision. Without a valid pair the app still builds and shares normally.

### Offscreen setup review

`make -C mac/host preview-setup` writes light and dark PNGs to the ignored
`mac/host/build/preview/` folder. The preview renders SwiftUI content
with invented values for each pairing step, error and sharing phase, SSH
launch, short screens and lists of up to ten apps. The renderer uses
placeholder icons and an inert Paste control and creates no window.
It checks the ⌘V menu binding and reports the outer window height for
two, five and ten apps. Live keyboard focus, clipboard behavior, VoiceOver
speech and system prompts still need a manual check.

Return reviews the address or requests a code. It never starts sharing
or confirms Forget. Use ⌘R to recheck access and ⌘W to close the window.

### Loopback door trial

Run `make -C mac/host check-door` on a Mac. The Swift trial talks to
the Python gateway and [door](../door.md) on 127.0.0.1. It uses a
simulated owner, synthetic messages and the real host wire parser.
It exercises the setup steps and Forget with an in-memory store and
records the approval URL in place of opening a browser. The live UI and
Keychain remain untested. Both WS and WSS trials compare pairing codes
and check idle pongs, split records, a multi-message response and removal.
They exercise update hints for newer, older, identical, absent and malformed
versions, including a host with no embedded source.
Sharing tests route both Mac endpoints through the separate `--macs`
socket and leave the ordinary socket absent. They exercise the menu
host with a simulated picker, synthetic frame payloads, a second viewer,
both stop directions, a new selection after a lost connection, input reset after an app disconnect,
the short-session pause, connection replacement and removal during sharing.
For both sharing modes, the gate checks the final BYE and incoming close
code 1000 for Stop, Quit, lock and sleep. The trial also covers a partial
picture, a gate that stops reading, and cancellation before and during
catalog preparation. The trial simulates HTTP 403, 409 (older doors), 429 and 503 at the door
and cancels the minute-long wait after checking its duration.

The TLS test creates temporary test certificates with OpenSSL. Only
the test client can add an anchor to a single loopback trust evaluation.
It checks refusal of a wrong hostname and an unrelated issuer. No system
trust changes, Keychain writes or GUI launch are involved. On macOS the
fixture supplies the server TLS context from temporary files, supplies
a synthetic owner instead of calling Tailscale and skips the Linux TCP
timeout option. It exercises the actual gateway protocol selection and
forwarding. Certificate renewal and a real tailnet are outside this test.

### Install for this Mac account

Quit Qoo Mac Host first. From the repository root, `make -C mac/host install`
builds, signs and verifies both programs and installs them together at
`~/Applications/Qoo Mac Host.app`. The relay has a fixed location inside
the app at `Contents/MacOS/qoo-mac-host`. Quote the full path when using
it in a shell. The installer prints the paths and both SHA-256 checksums.
It never launches the app or configures SSH.

On replacement and `make -C mac/host uninstall`, the previous copy moves
to a unique hidden directory under `~/Applications`. Keep the printed
backup path. To restore it, quit the app, uninstall any newer copy and
move the saved `host.backup` back as `~/Applications/Qoo Mac Host.app`.
Uninstall leaves preferences and system privacy settings alone.

`make -C mac/host check-install` uses a temporary home and an inert menu
executable, with simulated process and signature checks. It exercises
replacement, rollback, running-app refusal, backups and removal. It
also runs the quoted relay path through zsh. The production relay stops
at its terminal check before looking up the account socket. A test relay
then checks binary pipes and exit statuses with a local test directory.

### Set up access

Open the copy in `/Applications` or `~/Applications` before setting up access.
The window flags a copy running elsewhere. If both folders contain
Qoo Mac Host with the same bundle identifier, the window names the
Applications folder in use. **Show in Finder** selects the running bundle.
On a [translocated launch](https://developer.apple.com/forums/thread/724969)
this may be a temporary location. Quit and move the original download
to Applications yourself. Qoo never moves itself.

Choose **Qoo → Open Qoo…** and scroll to **Access on this Mac**.
The two rows stay available during sharing. The host checks access
while its window is visible. A check never starts sharing or grants input.

Choose **Set Up…** or **On** to open Privacy & Security. If Settings opens at a different
page, follow the name in the guide. Use the floating icon to drag the
running app into the list where supported. **Show in Finder** identifies
the exact copy for the Add button. Choose **Already Enabled?** for
update help. The guide opens that help automatically if a check fails
after a different recorded build had that access. If a switch already appears on, quit
and reopen Qoo Mac Host. If this copy still lacks access after a rebuild,
remove the old entry and add this one. The host cannot inspect the list
or tell whether a restart will be needed.

On macOS 27.2 the control page is **Device Control and Data Access**.
[Apple describes different controls starting in 27.3](https://developer.apple.com/news/?id=oqng0zjk).
The guide points to the app list there. A global check may not reflect
limited access to TextEdit. Per-app control on these releases is unverified.

### Keeping privacy grants across builds

[Update and reconnect notes](updates-and-consent.md) cover what the host
can tell after an update and a proposal for typing consent.

The default [ad hoc signature](https://developer.apple.com/forums/thread/751658)
can change with each build. The same install path alone cannot preserve
Screen Recording or Accessibility access. For local development, use
[Xcode’s Manage Certificates](https://developer.apple.com/documentation/xcode/sharing-your-teams-signing-certificates)
to select or create an Apple Development identity with its private key
in your keychain. Pass the same `SIGN_IDENTITY` to each build and keep
the bundle ID and [designated requirement](https://developer.apple.com/documentation/technotes/tn3127-inside-code-signing-requirements/)
compatible. Recheck both grants after switching identities. macOS may
ask again. The installer never grants access.

### Optional TextEdit input (under review)

[Typing beyond TextEdit](typing-next.md) outlines future checks. This
build still limits typing to TextEdit.

[Foreground input](foreground-proposal.md) is a proposal for review.
`make check-foreground` exercises click-to-focus decisions and the input
queue with artificial targets. Only a test double can confirm or receive
actions. The separate `build/QooMacHostForeground` compile check never
feeds the packaging or installation targets.

The local **Let qoo type and click** switch applies to the
current viewer, including its agents. It is off on launch, disconnect
and Stop Sharing. It requires a connected app viewer and existing
Accessibility access for **Qoo Mac Host**. The viewer also needs a live
shared window and Screen Recording access on the Mac. The switch covers
**all** shared TextEdit documents, including new ones. For a supervised
check, use only disposable documents. Leave it off for capture checks.

After enabling, focus the document in the viewer. Keep another app in
front on the Mac. The host rejects input when TextEdit is in front,
the window is off screen or its identity is uncertain. An action can
make a document main within background TextEdit. Focus messages alone
never change the Mac window. No global keys, pointer events or activation
are sent. Closing a window, pausing its stream, withdrawing permission
or ending sharing drops pending work. An edit already delivered to the
app cannot be recalled.

The experiment covers typing, Return, Tab, character deletion, arrows,
Home, End, Shift selection, Select All, clicking or dragging in text,
vertical scrolling and checkboxes or radio buttons. Secure fields,
ordinary buttons, menu controls, sheets and other apps stay view only.
Use `make check-text-input` for the text planner. The menu test executable
uses a simulated Accessibility tree and viewer. Real TextEdit behavior
still needs a supervised check.

A viewer supporting the optional CARET message can draw the insertion
point even if the background app hides it. The host reports window-relative
coordinates only after an action, and clears the indicator when focus
leaves, the geometry changes or the position cannot be verified. Moving
viewer focus leaves admitted edits addressed to their original document.
If a click fails, the host drops text already waiting behind that click.
Later keystrokes can use the existing focus.

### Check TextEdit before a supervised trial

With TextEdit checked in Apps, start app sharing and leave one disposable
TextEdit document open. Click in its text. Choose **Qoo → More → Check Typing…**
on the Mac, then click another app on the same desktop within three
seconds. Keep the document on that desktop. When the menu bar says
**Check ready**, reopen **Qoo → More** for the last result.

This local check works while waiting for a viewer. It looks up the
selected app and document, checks the current window and focused text
area, and asks whether the selection and text attributes can be set.
It never changes the main window, focus, selection or document. It
starts no stream, requests no permissions and leaves the typing switch
alone. A positive result describes that moment only. It cannot confirm
that a future edit will succeed. Stopping sharing or changing the app
choices cancels an outstanding check.

### Share checked apps

1. In **Qoo Mac Host** choose **Apps → Add Apps…**. The list starts
   empty. Choose one or more signed applications. **Allow These Apps**
   checks them together. **Add Without Allowing** leaves them unchecked.
   The choices persist locally. Sharing starts off by default.
   The list grows to five rows. Scroll inside the list for more apps.
   On smaller screens scroll the window to reach the access controls.
2. Choose **Qoo → More → Share My Apps via SSH…** and review the names. Viewers using this
   Mac account can list and open the checked apps. With Screen Recording
   access for **Qoo Mac Host** they can see **all windows of those apps**,
   including windows opened later. Treat covered windows and windows on
   other Spaces as shared. To limit access to one document use the picker.
   The menu bar indicates sharing even between viewers. The host accepts
   one viewer at a time and waits again after a disconnect.
3. With an app-aware viewer, `qoo-mac --list MAC` lists allowed names,
   bundle IDs and running status. `qoo-mac --launcher MAC` also requests
   icons. `qoo-mac MAC "App Name"` requests a background open.
   `qoo-mac MAC` subscribes to windows of all checked apps.
4. Uncheck an app to revoke access for the current and future viewers.
   This leaves the Mac app running. **Stop Sharing** ends the connection
   and the wait. A detected lock, sleep or session switch stops sharing
   and signals the viewer to keep its places for reconnect. Start again
   locally. Stop before leaving the Mac.

Under **More**, **Share Apps via SSH on Launch** applies to the apps
switched on in the window. The tooltip and confirmation list each app and
bundle ID. Confirm the exact apps once to start sharing in view-only
mode on each launch. Changing the checked list or failing to verify a
selected app at launch clears this choice. Stop, lock and sleep end
sharing for this run. Unlocking or waking does not restart it. Turn
off the setting to prevent sharing at the next launch. A reconnect
always requires a fresh local typing decision, even if the viewer
reports the same name.

**More → Keep Display Awake While Connected** starts off on every launch.
When enabled, the host asks macOS to prevent idle display sleep only
while a viewer is connected. This can leave the Mac visible and unlocked
longer. It uses more power. The request ends on disconnect, Stop, or
a detected lock or sleep. The option does not change Lock Screen settings.
Do not rely on it to prevent a screen saver or lock. See
[Apple's idle display assertion](https://developer.apple.com/documentation/iokit/kiopmassertiontypepreventuseridledisplaysleep)
and [Lock Screen settings](https://support.apple.com/guide/mac-help/mh11784/mac).

The host never requests Screen Recording or Accessibility in app mode.
It tells the viewer when capture is unavailable. With capture access,
it looks for windows of subscribed apps up to four times a second and
checks the owning process against the chosen bundle path and signing
requirement. The host caches the result for that process and launch
date, checks local consent during discovery, and verifies the process
again before attaching a window. A relaunch gets a new instance. Each window has its
own capture, size, stream of H.264 pictures and two-picture allowance.
Pausing a window stops its capture. Closing one on the Mac leaves the
others connected. Unchecking an app removes its queued pictures and
windows before its app listing. If a revoked picture has already started
to go out, the host disconnects to avoid sending the rest.

For app shares, each new connection prefers the current Mac window
number as its wire ID. A surviving window can therefore return to its
place across reconnects or a host restart. Scope this hint to the Mac
and app. [Window numbers](https://developer.apple.com/documentation/coregraphics/kcgwindownumber)
are local to the login session. Never use them to identify a document
or authorize input. The one-window picker always uses ID 1.

Within one connection a published ID stays spent. Reoffering a removed
window, changing owner, role or parent, or colliding with an earlier
fallback can give the same number a new ID. A fresh connection can
return to the original number. Resizing a retained window keeps its ID.

Closing a window in qoo leaves it open on the Mac. Another SHOW 1 or
OPEN for the app brings back closed or failed windows with fresh IDs.
The host keeps existing windows through brief lookup failures. After
five seconds it drops them, retries discovery and ignores late results.
Revocation and lock bypass that grace period. At most two lookups can
be outstanding across all viewers. If both calls are stuck, the host
waits for one to return. Quit and reopen the host if neither returns.

Only normal-layer windows in the verified process are candidates.
A window must first be on screen with nonzero opacity and both sides
larger than one point. Once seen, it stays eligible while hidden,
minimized or on another Space if macOS still lists it for that launch.
The host remembers this in memory across connections, pauses in sharing
and failed scans. A successful scan that no longer lists the window,
a new process, unchecking the app or quitting the host clears eligibility.
An app can retain a closed window. Real tab and close behavior is
unverified. Menus and status items are skipped silently. Warnings for
unidentified windows are limited to one per app per connection.
If a stream stops unexpectedly, the host removes it from the viewer
immediately. It suggests retrying only if a successful lookup started
after the failure still lists the same eligible window. Closing a
window during a resize can otherwise look like a capture failure.
With existing Accessibility access the host also reads window roles and
sheet relationships in those processes. It links a sheet only when
Accessibility identifies its parent and both windows match unique
bounds in that process. Ambiguous matches and unsupported overlays stay
local. Without this evidence, ordinary windows are listed independently.
Helper-process dialogs, menus and popovers are unsupported. Concurrent stream capacity
and real app window classification still need a live check.

When Accessibility is already enabled, the host holds back new normal-layer
windows up to 400 points wide and 60 points high if other window bounds
were readable for that process and none matched. This can keep the sharing
badge and correction bubbles out of the window bar. It can also hide a
small document or palette until it matches or grows past either limit.
The host checks again on each scan. A window already offered stays eligible
when it shrinks. With Accessibility off the size rule does not apply.

The Mac stores each resolved bundle path and its signing requirement.
Adding a different copy with the same bundle ID replaces the old entry
using the new choice. Re-add an app if its path or identity changes.
The viewer receives a fresh numeric ID for each listing on a connection.
It cannot supply a path or launch arguments. SHOW only subscribes to
apps, including those started later. OPEN also requests a launch. The
host checks the signature off the UI thread, including resources for a
stopped app. After one second of checking it sends a progress notice.
It verifies the selection again before calling Launch Services and
requests no activation. The app itself can still take focus or decide
whether to create a window.

### Local window diagnostics

The pairing build records fixed `trial=` stages at launch, during setup
and when sharing a single window via qoo. From the repository root,
`python3 mac/host/first_try.py` prints up to 16 recognized stages since
the last recorded launch, without timestamps or values from the session.
It may miss stages if the log rolled over or writing failed. Keep the
raw log private. App diagnostics can identify installed apps.

In app mode the host writes changes to `~/.qoo-share/windows.log` on the
Mac. Each window entry includes the time in Unix seconds, the app bundle ID,
Mac window number, layer, size in points, on-screen flag, decision,
Core Graphics sharing mode and Accessibility (AX) category.
The host records only subscribed apps with verified owners. No window
titles, contents, paths or images are logged. The log stays on the Mac.
It is readable only by the login account, starts over at 256 KiB and
may skip entries if the disk is busy. It also records lookups taking
over half a second and five-second timeouts. During optional TextEdit
input it records the action category (key, click or scroll), elapsed
milliseconds and numeric result per dispatched action. Adjacent text
or wheel actions may share one timing. No key codes, typed characters,
cursor coordinates or selection contents are logged.

During app startup, `viewer=preparing` marks the start of the app
lookup, `viewer=catalog` its handoff to the server and `viewer=ready`
a processed viewer greeting. A connection that ends during lookup may
show `left`, `cancelled`, `expired` or `unavailable`. These markers contain
no remote label or app data. They cannot confirm delivery at the viewer.

While app sharing is on, a background timer asks the main queue to
respond once a second. After two seconds without an answer it logs
`main=stalled` once. The next answer logs `main=recovered`. The
`at`, `catalog` and `scan` fields give the last operation started on
main, in an app check and in a window scan. These fixed words can
suggest where to investigate. An operation may already have finished.

A failed input action includes a fixed reason word. For example,
`result=1 why=front` means TextEdit was in front on the Mac.
`offscreen` means its window was absent from the on-screen list, which
can happen on another Space. For each window, the viewer gets one
notice for `offscreen` and one for `front` or `active` together. Each
notice explains how to retry. `twin` and `axtwin` mean duplicate window
bounds. `axmatch` means no Accessibility window matched. `main`, `focuswindow` and
`focuselement` mean missing Accessibility attributes. `othermain`,
`otherwindow` and `elementwindow` mean a window could not be confirmed
as the target. An Accessibility read failure is reported separately as
`axread`. Raw error strings never go into the input log.

**Check Typing…** writes one local `typing=ready` or `typing=<reason>`
line. Total `ms` excludes the countdown. Each `_ms` field measures time
from the start of that step until the next step or the end of the check.
If the check times out, the last field shows the step in progress.
After window and sheet checks pass, the first reads of `main`,
`focuswindow` and `focuselement` each report `value`, `missing` or `error`.
A value can still point to the wrong window. A missing field means the
step did not finish or was never reached. No attribute values are logged.

After opening and closing a second disposable document, look for its
number in the log. A change from `taken` to `gone` means the window
left the list. `kept` means macOS still lists a previously visible
window that no longer meets the initial visibility check. `unseen`
means a window has never passed that check. `layer` marks a skipped
overlay. If you want to remove the log, quit the host first.

To investigate an extra window during a resize, compare its `sharing`
and `ax` fields with those of the document and a genuine palette.
`sharing=unknown` means there was no usable mode in the visible list.
`ax=unavailable` includes the usual case with Accessibility off. Leave
it off. With existing access, `unreadable` means the host obtained no
usable window bounds for the process. A window with `verdict=held`
stays held through such a lookup while still within the size limits.
`unmatched` means the app supplied some
window bounds but none matched this window exactly. `ambiguous` means
the match was not unique. A missing AX
match, sharing mode, size or title alone cannot identify a sharing
badge. A `gone` line repeats the last observed values.

### View one picked window

1. Open **Qoo Mac Host** in the Mac login session. Stop any active share.
   Choose **Qoo → More → Share One Window via SSH…** to wait for
   one viewer. **Stop Sharing** cancels a wait or ends a connection.
   Alternatively run `mac/host/build/qoo-mac-share` in Terminal and
   press Ctrl-C to stop.
2. On the viewer machine, use `qoo-mac MAC` with an existing trusted SSH
   connection to the same account. If the relay is outside the SSH command
   path, use `qoo-mac --program /absolute/path/to/qoo-mac-host MAC`.
   The viewer starts `qoo-mac-host --stdio` over binary pipes. The relay
   has no picker or capture code. Leave Screen Recording off for sshd.
3. Choose a window in the system picker on the Mac. Cancel if you weren't
   expecting this connection. **More** shows the app and window number
   while sharing. After a disconnect the menu returns to idle and forgets
   the selection. Start again on the Mac for each new connection.

### Connection and access

In app mode the listener sends HELLO immediately after accepting a
same-account connection. The window shows **Checking shared apps** while
the host checks Screen Recording access and verifies the app list on a
background task. It can then show **Waiting for qoo to connect…**.
There is a four-second startup budget. The listener monitors disconnects
and buffers up to 128 KiB while checking apps. Timeout, Stop or a changed
selection retires that attempt. The next viewer does not need to wait for
a late lookup to return. At most two system lookups can remain outstanding.
Before handoff, the listener attempts to send BYE with a retry message
on timeout. If both checks are still outstanding, the window and BYE
suggest quitting and reopening the host.

During a connection the host renews the checked app list and Screen
Recording status in the background about once a second. Only one
renewal runs at a time. The host measures age from the start of the
last successful check. At three seconds it pauses new pictures, drops
input and refuses OPEN. The viewer keeps the same windows. If a fresh
check succeeds before ten seconds, each live stream resumes with a key
picture as soon as it has credit. At ten seconds the host withdraws the
apps and windows, sends one notice and turns off typing. After recovery,
enable typing again on the Mac if needed.

A delay alone never reports a change in Screen Recording permission.
A completed check that finds access off stops capture immediately.
Unchecking an app takes effect even during a pause. OPEN and new window
attachments have their own fresh signature checks.
The app sharing activity allows idle system sleep.
The separate **Keep Display Awake While Connected** switch is unchanged.

The initial STATUS and APP messages precede the first PONG. A list
request needs no ScreenCaptureKit window enumeration. After handoff,
the main queue handles the socket. The listener can still shut down
the socket at the greeting deadline if the main queue is stalled.
After the greeting, eight seconds without a main queue answer also
triggers socket shutdown. The listener waits for the main queue to
retire the old socket before accepting another viewer.
If the menu responds, **Stop Sharing** cancels the session. Wait for
**Not sharing** before restarting. A stalled main queue can still delay
cleanup after handoff.

**More** shows the verified local account and a program label supplied
by the viewer. Anyone who can connect can choose that label. The relay
provides no authenticated remote user or machine name. Only use the
picker when you expect the connection.

The programs meet at `~/.qoo-share/s`, a Unix socket in the account's
home directory. Only the desktop program creates the folder. Both check
its owner and mode (0700), reject symlinks at the folder or socket, and
check the connected user's ID. This identifies the account only. Other
processes running as that user can also connect. The desktop program
locks the directory through the session and removes the socket name
after accepting a viewer. After an interrupted wait the next start
checks for a stale socket. The relay opens no TCP port and cannot start
the desktop program. It allows two seconds for final messages after EOF.

The relay exits with 0 on success. Only a missing sharing folder,
missing socket or refused stale socket with no active session returns
1, so the viewer can wait for sharing to start. Other errors, including
a busy session, an unsafe folder or a timeout, return 2.

- In picker mode the initial app list is empty. The viewer's `--list`
  and named-app modes cannot choose a window. Leave app names out.
  The first SHOW opens the picker. Heartbeats continue while you choose
  a disposable window. Cancel to disconnect. Only the selected window
  and its app are advertised, even when the viewer asks for all apps.
- `qoo-mac-share --list` is a separate local diagnostic. It prints app names,
  bundle IDs, window IDs and titles as JSON when Screen Recording access
  already exists. Titles can contain sensitive information. The viewer
  cannot request this list or supply a window ID for capture.
- Closing the picked window in the viewer ends sharing and leaves the
  original open.
  The host follows the Mac window's size and title where macOS exposes
  them. It uses the viewer's scale hint and acknowledges SIZE with the
  actual point size. Remote input receives RESULT 3 (unsupported).
  Leave Accessibility off for this host.
- A detected screen lock or unavailable login session ends sharing.
  Reconnect and select the window again to resume. The lock notification
  and session key are undocumented
  and may be missed. Stop sharing before locking or leaving the Mac.

The host requests BGRA for the selected window. It estimates a common
corner radius from the four alpha diagonals of the first complete frame
after configuration. Four opaque corners give zero. An ambiguous sample
keeps the previous estimate. The host uses the existing picker stream
and takes no separate screenshot. Both BGRA and fallback NV12 request
sRGB, and the video uses sRGB transfer with BT.709 primaries and matrix
in video range.

At normal sizes it requests whole pixels rounded up, then copies the
rightmost column or bottom row when H.264 needs even dimensions. The
PICTURE size in points includes the spare edges so the viewer can crop
them. WINDOW always reports the actual window size. If a fresh BGRA
stream delivers a complete frame of the wrong size or format, or the
configuration is invalid, the host falls back to even NV12 capture for
the session. A silent stream can be minimized and keeps its format.
At encoder limits, tiny dimensions and in this fallback, the viewer
stretches the picture to the original window size.

The host fits even pixel dimensions within 4096 per side and 34,560
16×16 blocks, the low-latency H.264 limits measured on one Mac. If the
Mac reports its encoder temporarily unavailable, the host keeps the window,
issues one notice and retries the latest capture at the same size. The delay
doubles from 100 ms up to two seconds. A successful retry starts with a
keyframe. Other failures follow the rules below.

Dropped frames retry after 33 ms at the same resolution. Three seconds of consecutive drops
count as an encoder error. On an encoder error the host retries
once with a fresh encoder before reducing pixel dimensions. A resize
or scale change restores the original budget. The host stops on repeated
errors at or below 256 pixels on the long side. If a configuration update
produces no complete frame for one second, the host restarts that stream
once. The viewer may have two outstanding pictures per window. The host keeps the
latest capture and can force a keyframe when content is static.

`make -C mac/host check-menu` compiles the menu app and exercises the
session lifecycle with temporary private sockets and synthetic messages.
It covers a busy host, cancellation during start, wait and connect,
disconnect, restarting from idle and discarding a partial picture. The
app tests use a fake catalog and synthetic windows for SHOW, OPEN, ICON,
sheet relationships, process relaunch, permission changes, revocation
during enumeration, first visibility, pause, resize, stream failure,
reopening, timed-out enumeration, reconnect and lock. Display sleep
tests use an injected stand-in and leave power management alone.
They never open the menu, picker or a real app. To check the signed
bundle on disk after building both targets, run
`build/menu-tests --check-identity "build/Qoo Mac Host.app"` in this
directory. It checks the bundle and the test process without starting the host.

`make -C mac/host check-host` uses synthetic buffers, Python 3 and VideoToolbox.
It tests selection, title and size changes, credit, REDRAW, LIVE,
simulated encoder failure and input refusal without inspecting the desktop.
It includes `make -C mac/host check-relay`, which exercises temporary
sockets, simultaneous reads and writes, one viewer per start, missing and
stale sockets, stalled pipes and final messages with a synthetic stream.
A live BGRA check over SSH showed sharp TextEdit text at 603×505 points
and at sampled sizes during a resize to 841×696. All four initial corners
were rounded without dark edges. Only the upper left corner was visible
at the final size. This check did not measure smoothness or color accuracy.
`make -C mac/host check-video` also decodes a synthetic 603×505 window
with FFmpeg to check single-pixel lines and both spare edges. It checks
six flat sRGB patches after encoding from even BGRA, padded BGRA and
video-range NV12. These are generated samples, independent of the display.

### Supervised local streaming check

Run `make -C mac/host check-live` from the repository root on the Mac.
Choose one disposable window within two minutes. The local checker starts
`qoo-mac-share --local-stdio` directly over pipes without SSH or a socket.
Keep the window open for 20 seconds after the first picture. Leave it
still initially so REDRAW exercises
static content, then resize it if desired. The checker reports point
and pixel sizes, picture and keyframe counts, and whether REDRAW produced
a keyframe. It measures the longest interval between complete pictures
overall and for intervals containing a WINDOW point-size change. A quiet
window can be static before you resize it, so the checker also times the
wait from the first change until a picture matches the latest geometry.
Repeated changes while waiting count as one continuous wait. These are
arrival times at the checker, including any pipe delays.

It inspects headers and the Annex B prefix, without decoding,
printing titles or saving frames. Cancel the picker or close the selected
window to stop early. The checker prints the host's BYE reason and lets
macOS diagnostics through. Review diagnostic output before sharing it.
This test is separate from Qoo Probe.

To include the relay without SSH, build both programs and start
`mac/host/build/qoo-mac-share` as in step 1. In a second Mac terminal,
run `cd mac/host` from the same checkout and then
`python3 tests/check_live.py --relay`. Follow the same picker and resize
steps. This consumes the waiting session.

## Probe commands

    cd mac/host
    make check
    build/qoo-probe preflight
    build/qoo-probe encode
    build/qoo-probe slices

The default command is `preflight`. It checks the current process's graphics
session, active display count, Screen Recording and Accessibility. It never
requests permission. Run it from the same launcher you will use for the test.
A sandbox or a background launcher can report different results from Terminal.

`make check` tests marker decoding, blank frames, simulated input reports,
latency summaries and H.264 packet conversion without a desktop. It also
checks five shared protocol examples, fragmented and interleaved reads,
invalid fields and isolation of local errors. The host limits window titles
to 1024 UTF-8 bytes at a character boundary. Windows with unrepresentable
geometry stay local until the host can describe them.

`make check-examples` reads the viewer's `../tests/wire.txt`. It checks
host packets byte for byte, decodes viewer packets and rejects malformed
viewer packets. The viewer's C tests cover malformed host packets. If the
viewer is in a separate checkout, use
`make check-examples EXAMPLES=/path/to/mac/tests/wire.txt`.

`make check-pipe` uses Python 3, VideoToolbox, ffmpeg and ffprobe. It compares
each picture's declared pixel dimensions and key flag with the decoded
frame. It runs
`build/qoo-probe fixture-stdio` with binary QMAC on stdin and stdout. This
view-only source advertises a single synthetic app after the viewer HELLO.
Send SHOW for app 1 or all apps to receive a fixed 320×192 test pattern.
The bar moves once, then stays still. REDRAW and LIVE resume return a fresh
keyframe. Input receives RESULT 3 (unsupported). The fixture has no access
to actual windows through the protocol. It is a short integration test,
without production timeouts or a connection to the live capture probe.

`make check-video` also needs VideoToolbox, Python 3, ffmpeg and ffprobe.
It encodes a moving bar, forces a keyframe with the same content, then
resizes. It checks decoded pixels, dimensions, keyframe flags and color
metadata, restarting the decoder at each recovery point. To reproduce
the viewer test, run `build/qoo-probe fixture-video`. Each line gives a
name, pixel width, pixel height, key flag and one base64 Annex B access
unit. Feed the decoded bytes as one packet per picture.

[Mac encoder cost](encoder-cost.md) measures the production H.264 and
packet path with one, four or eight synthetic windows. It includes idle
and paused trials and a separate hardware-required check.

`encode` times 60 generated 1920×1200 NV12 frames at 15 Mbps.
Each submission waits for the H.264 callback before reusing the buffer. This
includes the first frame and scheduling overhead. It excludes drawing,
screen capture, transport, decoding and presentation.

`slices` compares standard and low-latency rate control on a 3200×2000 moving
bar and changing grid. It counts H.264 slice NAL units per frame, first at
the default and then with an 8192-byte limit if supported. Zero indicates
no usable slice for that submission. Neither benchmark uses real windows.

## Text selection simulation

Run `make check-text-input` for the text planner and a separate gesture
model in `tests/SelectionGestures.swift`. The model previews a selection
as the pointer moves, keeps the original anchor on reversal and skips
duplicate writes. A double click selects a word or one whole symbol.
A triple click selects the paragraph, including its terminator when
present. A drag after either extends by the same unit. A change of actor,
window, element, geometry or text revision cancels the gesture, as do
nonfinite coordinates. A drag into a margin or past the last line uses
the same verified caret as a click there. Word and paragraph drags
extend to the unit at that boundary. Where the layout gives no reliable
position, keep the last preview and resume when a position is available.
Releasing without a position ends the drag without another write.

The fixture supplies the text, revision and click interval. It uses a
provisional three-point tolerance. It never opens a document or calls
Accessibility. The host still selects on release.

For a future live version, use the Mac’s double-click interval, bounded
word and paragraph lookup and a fresh target check for each update.
Allow one selection write at a time. Keep only the newest pending
motion. Always process the release after the outstanding write and
apply its final range only if different. On a late response or a
readback mismatch, cancel pending updates and leave the selection as
it stands. Start without automatic scrolling at the edges. Shift-click
can reuse the existing selection anchor.

## Headless input ordering test

Run `make check-input-order` here to try the [input rules](../README.md#input)
with a simulated event receiver. The test uses the viewer message types and
checks the encoded RESULT for each sequence and window. Only this target
builds `tests/order/`. The model runs independently of the menu host. The test needs no
desktop, permissions, connection or installed app.

The fixture supplies one approved turn, a set of window IDs and the current
geometry for each. The viewer currently sends zero for both cursor and who.
These values establish no identity or authority. Viewer focus and leave
messages release held input in order, so a quick click or key pair already
in the queue can finish in its original window.
Consecutive motions for that window keep only the latest position.
Actual target loss cancels queued work immediately. A lock or sleep invokes
the same stop path.
Unticking a window clears just that window. Disconnect ends the fixture.
The simulated queue holds 64 events and ends the turn on overflow so a
discarded release cannot leave a button held. This limit is provisional.

The ordering model assumes synthetic releases always succeed. A separate
decision model in `tests/order/Decisions.swift` takes ordered messages and
simulated observations of individual controls. Text requires agreement
between the focused window, the focused element's window and the exact
editable element. A key without text has no process fallback. A left
press waits for release on the same control. Leaving or losing the
target cancels the pending press. A drag can select text on one control.
Scroll success requires measured motion. The three-point click tolerance
is provisional. Neither model sends events or makes Accessibility calls.

The title-bar fixture simulates a connection with only supported
TextEdit documents. It announces moves once after the first WINDOW
with ASK 1 at sequence zero. A verified left press inside the supplied
title bounds on the window itself or the toolbar background produces
ASK 1 with the press sequence immediately. The release cannot click a
control. RESULT 0 for that pair provisionally means the viewer handled
the gesture. The fixture uses supplied hit evidence only. The live host
sends no ASK, so the viewer keeps its fallback for all shared apps.

Choosing turns, authenticating the sender, validating live
process and window identities, handling OS notifications and delivering real
events still need separate work and supervised testing.

The build 5 probe completed 37 AppKit groups in 53 seconds. Direct edits
and whole-character navigation preserved focus in the other app. A
pop-up took focus, stopping the run before SwiftUI. Empty-space clicks
returned a zero-length range at the start even below the last line.
Scroll bars lacked explicit bounds. The host treats these cases separately.
SwiftUI fields and whether app menu items can handle shortcuts without
taking focus remain open questions for a separate experiment.

## Local input experiment

Qoo Input Probe is a separate local test app in `input/`. It has its own
bundle identifier, `com.halfsteady.qoo.input-probe`. It neither replaces
Qoo Probe nor controls the desktop host. No capture or network
connection is involved.

- `make check-input` in this directory compiles the app code and runs
  simulated trials and pipe tests without opening windows or sending input.
- `make input-app` creates `build/Qoo Input Probe.app`. It uses ad hoc
  signing by default. Use the same reviewed build throughout a run.
- **Test Foreground** (build 6) runs the [two-window foreground check](front-test.md).
  It has its own short summary with fixed labels only.
- Use a disposable desktop with at least 836 × 480 points available on
  the main display. Keep the windows unobscured. After clicking a
  button, leave the mouse and keyboard alone until A selects the summary.
  Press ⌘C to copy it.
- **Check Setup** needs no permissions. Leave Accessibility off. After a
  three-second countdown it opens the AppKit and SwiftUI fixtures once
  each, checks readiness for the first edit and closes them. It sends no
  input and performs no Accessibility actions. Expect two “Ready for edit”
  lines and “Setup finished”. This checks startup only.
- **Start** runs the full test in an estimated 65–85 seconds. Slow
  launches or Accessibility queries can extend this. It requires temporary
  Accessibility access for **Qoo Input Probe**. It needs neither Screen
  Recording nor Input Monitoring. After a three-second countdown, B opens
  and closes two windows for each of 37 groups with AppKit fields and then
  12 with SwiftUI fields. The summary includes elapsed time. Remove the
  temporary permission when done.

Check Setup and Start check focus at each launch. If B becomes active during startup,
it can yield focus to A. A checks that both windows belong to its live
child before accepting the handoff. Once B reports its windows, A waits
up to three seconds for 200 ms of stable focus. A must be frontmost,
active, key and editing an empty field. B must be inactive with neither
window key. An unrelated foreground app stops setup. The summary reports
startup focus separately from any focus change caused by a trial. A
parent executable path mismatch appears in the startup line and prevents
B from yielding. If another app takes focus and stops the run, the stop
line can include that app's bundle identifier. Review or redact it before
sharing. The probe records no app name or window title.

The background test sends only fixed requests to B. A checks both live window
owners and the target point. An Accessibility (AX) action requires the
expected child process, window identifier, control identifier and role.
A can retry the read-only hit test for one second. It never retries a
write or sends a second kind of input to compensate for an uncertain
outcome. Each group gets a fresh child. Only the field trials repeat
with SwiftUI. The AppKit text view, scroll area and buttons run once.

- `insertFirst`, `insertSecond` and `insertOther` try AXSelectedText
  without requesting focus. Two more groups try insertion after focusing
  the second field and after requesting AXMain and focus in the other
  window. The group heading lists the steps in order.
  `replace` starts with a selected character.
  `unicodeUndo` inserts two lines containing an accented character and an
  emoji into the text view. B compares the UTF-16 content and tries one
  local undo, reporting whether it restored the original.
- `makeMain` and `raise` try AXMain and AXRaise separately. In each group
  A then requests focus on the other window's field and posts a tagged q
  to B. If focus moves to B the remaining steps in that group are skipped.
- `middle`, `afterLast` and `below` ask for the character range under a
  fixture point, set an empty selection at its start and insert a letter.
  `twoWords` combines the start and end character ranges. The selected
  range has to read back correctly before insertion.
- Return, Backspace, Left and Command-A go to the child process only.
  B reports delivery separately from submission, text and selection.
- Separate text view trials use AXSelectedText and AXSelectedTextRange
  for a newline, Backspace, forward Delete, left and right movement,
  shifted selection and Select All. B checks both text and selection.
  For movement or deletion of one character, the probe compares
  AXRangeForIndex with known UTF-16 ranges for a precomposed accent,
  a combining accent and an emoji with a skin tone. If the range is
  incomplete or different, it reports the mismatch and skips the write.
- `scroll100` and `scrollEnd` set the vertical scroll bar using the
  measured content and viewport sizes. B checks actual movement and the
  final offset. `press`, `check` and `menu` check button action, checkbox
  state and menu opening and closing. B cancels its own menu. If the
  press returns an error despite a complete menu cycle, the summary
  reports both the observed cycle and the numeric return code.

Read the before and after AX snapshots as front-to-back order (A, main,
other), AX main window, AX focused window and the focused element's
window. A dash means unavailable. Process keys also get an immediate
snapshot. `Akept` checks A's foreground, key and editing state and
observed focus losses. B reports the first key window and activation
times relative to dispatch. A closes B and waits up to two seconds to
recover. A stalled menu closes with its child after five seconds.

Manual clicks, drags, scrolling or keys observed in A or B stop the run.
Moving the pointer alone is harmless. Escape in A interrupts the test.
The monitors are local and cannot detect all activity in other apps.
Unexpected focus loss, a moved or missing target, failed recovery or
a timeout outside a dispatched menu stops the run. No control contents
or screen coordinates appear in the summary. A completed run can include
unconfirmed or misrouted actions. These observations apply to the test
controls only. They cannot establish safe delivery to a real app.

## Supervised desktop tests

Use a disposable desktop. After source review, run `make app` in a clean
checkout of the reviewed commit. The build runs `codesign --verify --strict`
to check bundle integrity. This cannot establish which source produced a
prebuilt bundle. Open the newly built `build/Qoo Probe.app` from Finder.
The app displays the test results. Click in the log and use **Edit → Select
All** and **Edit → Copy** before closing the app to keep the text.
It checks permissions without prompting and waits for a button click.
It saves no pictures and never reads the clipboard.

In System Settings → Privacy & Security, add **Qoo Probe** under
[Screen & System Audio Recording](https://support.apple.com/guide/mac-help/control-access-screen-system-audio-recording-mchld6aa7d23/mac)
for **Capture** and [Accessibility](https://support.apple.com/guide/mac-help/allow-accessibility-apps-to-access-your-mac-mh43185/mac)
for **AppKit input** and **SwiftUI input**. Leave Terminal unchanged.
Press **Recheck** or quit and reopen the app if needed. Revoke temporary
access after the tests.

The default signature is ad hoc. Keep the same app in place while testing.
The CLI and tests build separately, so `make check` leaves the bundle alone.
Rebuilding the app may require a new grant. For a consistent signing identity
across rebuilds, use `make app SIGN_IDENTITY="Apple Development: …"` with
the same valid local identity each time. See Apple's
[code signing guidance](https://developer.apple.com/documentation/xcode/creating-distribution-signed-code-for-the-mac/).

### Background input

Choose **AppKit input** or **SwiftUI input** when the desktop is idle.
Run one at a time. A and B are separate instances of this executable. The
second variant uses a SwiftUI text field in an AppKit window. Both use the
same AppKit button. B exits after five minutes. Close A to end the test.

1. Click B's empty field once to set its insertion point.
2. In A, click **Key B** and leave the keyboard and mouse alone for three
   seconds. The probe focuses A's field and waits two seconds before posting
   one tagged q down/up pair to B's PID. Check that only B gained q.
   Repeating the test should append another q.
3. When A says **Ready**, repeat with **Click B**, **Click B ID**, then
   **AX press**. Both click trials post only to the child PID. The second
   also supplies B's verified window number in both mouse window fields.
   Leave both windows alone during each trial. Close A when finished.

For **Key B** and both clicks, confirmation requires the matching event
tag in B and the expected field change or button action. **AX press**
requires both a successful call and a button action. **Took the focus**
means A lost focus and B became active or key after dispatch. Check
`action` separately to see whether the control responded. **Went to A**
means A received the tagged event. A manual key or click in the fixtures
or unexplained focus loss can make a trial inconclusive. No global input monitor runs.
An unconfirmed result means evidence was missing within the observation
interval. These tests do not measure simultaneous human typing.

The probe has no arbitrary PID option and no global event fallback. This
does not establish behavior for Safari, Chrome, Electron, Terminal or a
second window in the same process. Those need separate disposable fixtures.

### Capture and latency

Choose **Capture**. No display is created. The probe streams only its own
window at two pixels per point. Check the reported backing scale before
calling a result native Retina. It runs four seconds each visible, covered
by an opaque window, miniaturized and restored. During the final 12 seconds,
switch to another Space for several seconds and return. Check the actual
`mini`, `active-space` and `visible` flags before accepting the phase label.

The window draws a counter with complementary light and dark bars. Two
outer guards locate the strip despite horizontal padding. If the middle
row misses the strip, the probe checks every 16th row across the frame.
The first visible phase must produce a fresh encode to continue. Only a
complete frame containing a new counter drawn in the same phase contributes
a latency sample. Times run from the start of AppKit drawing to delivery of
a nonempty encoded sample. The capture callback reads a strip of luma and
a 64×9 grid of brightness samples, so
the result includes that diagnostic overhead. At most two frames are being
encoded at once. The sampled brightness range and number of distinct grids
help diagnose blank or changing frames. Neither proves a fresh draw.

Compare timer ticks, AppKit draws, complete frames and fresh encodes. Fewer
draws than ticks can mean the app suspended drawing. Complete frames without
fresh counters may be repeats. A phase without draws cannot establish whether
ScreenCaptureKit would have delivered new content. Compare with the restored
baseline. An animated AppKit test does not establish Chrome occlusion policy.

### Menus, popovers, sheets and dialogs

Choose **Popups**. Open each control in turn and leave it open for at least a second. Compare
the source window number with added and removed WindowServer entries,
layers and AppKit parent numbers. Zero means no known relationship.
The inspector filters to this process and samples every 100 ms, including
during menu tracking. AppKit gives ground truth for our own fixtures only.
System-hosted helpers can be absent, and this does not establish that
ScreenCaptureKit can stream each item independently.
