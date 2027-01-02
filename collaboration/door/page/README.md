# Qoo screen chooser

Serve `index.html` at the gateway root with `page.css` and `page.js` beside it. These are the only three page files needed at runtime. Use the JavaScript module MIME type for the script and for the gateway's local [noVNC RFB module](https://novnc.com/noVNC/docs/API.html) at `/novnc/core/rfb.js`. The module must accept an existing WebSocket as its second argument. There is no build step or external asset fetch.

The page refreshes `GET /api/here` every five seconds while the chooser is visible. Each row in `people` can display a name, six-digit hex pointer colour, admin and agent badges, and an optional desktop. A failed refresh clears the list. Only a successful reply can reveal the name form. The appearance preference uses local storage when available.

The chooser explains that apps run on the host and others can see changes to shared windows. A new Home has its own hint. Elsewhere the page shows a window tip on personal screens narrower than 640 CSS pixels, a shortcut to Mine on wider screens and a typing tip the first time **Type** gets focus. Taps pass through the tips. Errors take priority. Three local flags remember which tips appeared, without recording an account or the text you entered. If storage is blocked, the page remembers until you reload.

When you type a name or a new account, the page starts loading the viewer code unless the browser asks to save data. This sends no name, saves no draft and opens no screen.

Each attempt opens one same-origin `/ws` WebSocket with the binary subprotocol. The page handles text replies before noVNC receives the binary data. A refusal or a 20-second connection timeout removes the viewer.

## With Tailscale sign-in

When the gateway replies with `"signin": true`, it supplies the identity for this connection. The chooser leaves saved names alone and keeps the login and display name out of browser storage and URLs.

| Gateway reply | What the visitor sees |
| --- | --- |
| `you: null` | A prompt to use a device signed in to Tailscale |
| `new` | Their login and **Ask to come in** |
| `asked` | A waiting message that updates automatically and **Ask again** after a minute |
| `in` | Their name, pointer colour, the participant list and **Open my view** or **Return to my view** while their screen is still open. Only the machine owner sees **Open the admin screen** when the gateway offers it. |
| `out` | Access denied, with no screen controls |

Asking opens `/ws?screen=ask` without starting a viewer. When the socket closes, the page checks access again. Approval reveals the screen choices. The first connection to a personal screen sends `screen=own`, `width`, `height` and `scale`. It adds `touch=1` for a coarse primary pointer and `as` or `new` for a named account. After leaving or losing a screen, the page checks access again before offering another connection. The gateway decides which requests to accept.

The admin screen is the main screen of the host. Actions there run as admin. A signed-in visitor needs both `you.owner === true` and `main === true` to see the shield button. Other admins keep their admin badge. The page checks the same login, admission and ownership again before opening or resuming the main screen, and when the viewer wakes up. The gateway enforces the owner rule.

### Named accounts

The gateway sends the machine owner, and nobody else, a list called `yours`: accounts for this and that which only the owner can come in as. The page then shows **Named accounts** below the screen buttons. It ignores the list unless `signin` is true, `you.state` is `in` and `you.owner` is `true`. With no accounts it is one closed line. The page never says what an account may do. That is set in the Qooers app.

| Field in `yours` | Meaning |
| --- | --- |
| `id` | 16 hex digits which stay the same when the account is renamed |
| `name`, `color` | What it is called and the colour of its pointer |
| `here`, `desktop` | Whether its view is open now, and at which desktop |

Choosing one opens `screen=own` with `as=ID`. The name of a new one goes as `new=NAME`, which makes the account and opens its view in one step. If the owner types the name of an account in the list, the page opens that one. It checks names as described below and shows the gateway's reason when a name is refused. A refused name stays in the field, with the reason below it.

The `here` reply of such a view also has `as` and `color`. From then on the page comes back with `as=ID`, so a lost connection never makes a second account. If the connection was lost before that reply, the page looks for the name in `yours` first. If a view that was open can’t be found there, the page goes back to the chooser and makes nothing. The toolbar, collapsed or not, and the title of the browser tab show the name of the account.

After a signed-in screen opens, the chooser remembers `own`, `main` or the named account’s 16-digit ID in local storage under `qoo.lastScreen`. It puts that choice first only if the gateway still offers it. A renamed account appears under its current name. Opening a screen still takes a click.

## Without sign-in

**Open my view** sends a name and the same screen measurements described below. The form normalizes names to NFC, collapses repeated spaces and removes leading and trailing spaces. It checks the gateway's 39-byte UTF-8 limit and reserved characters as you type.

When the name appears in the participant list, the page warns that it is in use. If it matches the last personal screen successfully connected in this browser, the page shows a quiet reminder instead. Refused attempts and visits to the main screen leave that record alone. Both messages are advisory. Shared browsers, names and stale lists cannot establish who is connected.

**Join the main screen** uses only `screen=main`. It appears when a successful presence reply allows it. Older gateways omit `main` and keep the option available. A reply with `"main": false` hides the option. The page checks availability again before connecting. Without sign-in, anyone with access to the chooser can join an available main screen.

Names are unverified and appear in the own-screen request URL. People who open the same name can share a screen. Use only with trusted participants. The gateway controls admission and must validate requests independently of the form.

## Returning to a screen

When the page is hidden, it releases held keys and buttons, clears the clipboard panel and blocks input. When you come back, **Reconnecting…** covers the picture. You can still choose **Leave screen** to return to the lobby. Shared apps stay open.

The page asks the existing connection for a fresh numbered `here` reply and checks `/api/here` without using a cached response. It waits up to 4.5 seconds for both. An older gateway may stay silent. A missing reply tells the page nothing about whether the screen still exists.

If the connection is uncertain, a new connection requires a click and another access check. A different login, sign-in mode or loss of access takes you back to the chooser. The main screen also requires continued permission to join it. Personal screens have a `visit` value kept only in memory. If that value changes after a resume, select a window before typing. The page never replays earlier text or clipboard operations.

For a personal screen the gateway also returns a connection key in its `here` reply. This page keeps the key in memory and sends it as `again` on its next WebSocket request for that screen. The gateway can then retire the previous connection immediately. Each new connection gets a fresh key. Leaving the screen discards it.

Close code 1012 means the screen survived a stopped picture stream. If a personal viewer was live for at least three seconds and is still visible and active, Qoo checks access and reopens the stream automatically. **Leave screen** cancels recovery. A quick repeat failure or a loss while hidden requires a click to resume. After a picture stream stops, the main screen requires a click on **Resume admin screen** with sign-in or **Resume main screen** without it.

**Restart qoo** is a separate action. The console launcher gives each run a new identifier. The browser remembers it from the socket’s `here` reply. After an explicit restart, `/api/here` includes the previous run’s identifier as `restartedFrom`. A visible, signed-in page can reconnect when the two match and the usual access checks still pass. The current `session` in `/api/here` lets the page recognize an old gateway still answering during shutdown. A named view needs the same account ID. The identifier grants no access. The new viewer keeps input disabled until its own `here` reply arrives.

After either kind of replacement the page keeps the picture covered and the viewer read-only until the new connection answers its own numbered `here` check. A silent replacement times out after 4.5 seconds. If the gateway lacks this check, return to the lobby and open a fresh view.

When a connection is being replaced, the page compares its script URL with the one in the access reply. It checks that the new script is available before reloading. A restored browser tab can bring back an old copy of the chooser and its script. On the first access reply only, an untouched chooser can reload once for a changed script and stay at the chooser. A later poll or a check of a working connection never starts an update. If only the old HTML was restored, the door answers its outdated script URL with a one-time reload or an **Open qoo again** link when it cannot reload safely.

A signed-in tab can return once to the same screen after this automatic reload. For up to 30 seconds, session storage carries the script version, screen choice or named account ID and a mark that identifies the same reader at this door. The mark grants no access. The page checks the mark, screen permissions and the new connection before accepting input. A normal reload still opens the chooser. The tab remembers which versions it has tried so a stale page cannot keep reloading.

In full screen or with unsent text, the old page reconnects and offers **Reload**. The usual cleanup of Type and Clipboard still applies. If the tab is hidden and comes back without either obstacle, it can take the update then. Without sign-in or session storage, use **Reload** to return to the chooser. An older door that omits the script version works as before.

## Screen size

On phones the page asks the browser to resize the layout when the keyboard opens. If only the visible area shrinks, the picture and controls follow that area's height and vertical offset together. Pinch zoom leaves the screen size alone. The viewer always measures the container holding the picture.

For a personal screen, the page sends `window.devicePixelRatio` separately from the CSS dimensions. On touch devices the picture ends above the controls. With a mouse and a window at least 900 CSS pixels wide, the controls float over the picture until Type or the keyboard opens. A 390 × 750 phone with 66 CSS pixels reserved for the toolbar might open with `width=390&height=684&scale=2&touch=1`, or `scale=2.625` with **High-res picture** on. The gateway chooses the rendering density subject to its pixel and memory limits. A touch device with about three pixels per point asks for two, which keeps text clear and more than halves what has to be drawn and sent. **High-res picture** in the chooser asks for all of them. It appears only on such a device and local storage remembers it there under `qoo.highRes`. noVNC fits the resulting picture to the viewport.

When the browser reports a coarse primary pointer through `(pointer: coarse)`, a personal screen asks for larger controls in qoo. The opening request includes `touch=1`. If the gateway confirms support with `"touchSizes": true` in its `here` reply, later size messages include `+touch` while the primary pointer is coarse. Older gateways ignore the opening parameter and receive ordinary size messages. If the gateway has been updated while an older qoo is still running, it retries the same size without `+touch` and leaves the suffix off until the gateway restarts.

After noVNC connects, a change in size, display density or primary pointer sends a message such as `size 390x684@3+touch` on the same socket after 300 ms of quiet. Switching to a mouse as the primary pointer sends `size 390x684@3` even if the dimensions stay the same. When Type opens, the page waits up to 750 ms for the keyboard to start changing the available height so the extra keys and keyboard can share one resize. Use the matching gateway with support for the `@scale` suffix. The first viewer sets the screen resolution and pointer type. Other browsers scale the picture to fit their windows. The gateway remembers each viewer’s latest requested size.

For example, if you open a screen on a phone and then join it on a laptop, the phone sets the size. Hiding the phone page sends `away` and lets the laptop set the size. Once the phone passes the wake checks it sends its size again, even if unchanged, and goes behind the laptop in the queue.

If the browser reports a network loss, the page covers the screen and stops accepting input even if the socket remains open. When the browser reports a connection again, the page checks access and the screen before letting you continue. It discards taps made during the interruption. Choose **Try again** to check sooner. A page opened on localhost or a loopback address keeps working when the network goes away.

The main screen always scales locally. Its viewers send no size requests.

## The pointer

qoo draws everybody's pointer into the picture, and noVNC hides the browser's own one over it. Some browsers on a phone with a mouse report where it is only while a button is down, so the pointer in the picture stays behind. The page shows the browser's arrow until three moves without a button have come in. It shows it again when a click arrives more than 8 CSS pixels from where the mouse was last reported. Fingers and pens change nothing. Without those moves, whatever appears when you point at something in qoo needs a click there.

On a touch device or Android, try **Let qoo follow the mouse** in the toolbar. It appears if the browser supports Pointer Lock and the arrow is still showing after two mouse clicks more than 8 CSS pixels apart in the picture. Move the mouse without pressing a button. qoo starts at the last click and uses relative movement for pointing, dragging and scrolling. Leaving the screen, switching away, opening **Clipboard** or choosing **Type** ends capture.

Once movement has come in, the page remembers on this device that qoo should follow the mouse. The next click in the picture does what it always does and starts capture again from there, also after a reconnect or a reload. Press **Esc** to get the browser arrow back until you next leave the page. Choose **Stop following the mouse** to turn it off. If a third click comes without any movement after such a restart, the page gives the arrow back.

This is an experiment. We don’t know whether Samsung DeX reports movement without a button under Pointer Lock. If the browser refuses or sends no such movement in the first six seconds, the page explains what happened and leaves you with the browser arrow.

With a finger, a drag begins after 12 CSS pixels. noVNC waits for 50, because until then the finger could be the first of two, and sends a shorter move as a tap. `shortDrags` waits 150 ms for a second finger instead, or until the finger is lifted. It changes two functions of noVNC's gesture handler. If a later noVNC has no such functions, its own rule applies again.

## Scrolling and zoom

Scroll over an app to scroll its contents. On an infinite desktop, scroll over empty space to pan or hold **Mod** and scroll vertically to zoom at the pointer. A trackpad pinch that the browser reports as Ctrl and a wheel, like a touch pinch in the picture, sends **Ctrl** with the scroll. Start on the empty part of an infinite desktop to zoom there. Start over a window to let the app handle the gesture. A pinch that crosses a window edge stays with the place where it began.

The viewer sends discrete steps. Small wheel movements add up while the pointer stays within 8 CSS pixels of where you started scrolling. One wheel event sends at most one step in each direction, even for a large movement. The toolbar takes no wheel input for the app behind it.

## A keyboard of your own

Click the picture to send keys to qoo. **Ctrl+W** can close the browser tab (on a Mac, **⌘W**). To send **Ctrl+W** to an app, choose **Type**, tap its **Ctrl** button and type just **w**. If letters come out as on an American keyboard, choose your layout in **Settings → Mouse and keyboard → Your keyboard**. You can also use **Type** for accents and other text. While the connection has unsent data the page skips automatic key repeats so the release can get through sooner.

In [qoo shortcuts](../../../README.md#keys-and-mouse), **Mod** means **Super** by default. The demo uses **Alt** and `./dev host` suggests **Alt**. An admin can check **Settings → General → Shortcut key**. With a Mac's keyboard you can choose [a Mac's shortcuts](../../../README.md#a-macs-shortcuts) for yourself in **Settings**. If your device keeps the key, use **Apps**, the desktop list or the window menu. Going full screen alone does not guarantee that a shortcut reaches qoo.

## Typing and clipboard

The toolbar identifies a personal screen as **My view**. On small screens this shrinks to a status dot. The signed-in owner sees a gold shield and **Admin · main screen**, shortened to **Admin** on phones. Without sign-in the main screen says **Main, shared**. Both main screen labels stay visible when the toolbar collapses. Everyone watching the main screen can see what you do there. **Full screen in this browser** only changes your browser.

On any screen, select a field in the remote app and choose **Type** in the bottom controls. Both **Type** and **Clipboard** stay available when the toolbar collapses, on desktops and phones. The field sends each committed edit as one `type` message, up to 2,000 Unicode code points. Enter and Backspace travel in the same order as the text. The field clears after each edit and ignores drops. Trying to paste shows a reminder to use **Clipboard** and keeps the typing field focused. Select the remote screen again to return to ordinary noVNC keyboard input.

While **Type** has focus, tap **Esc**, **Tab** or an arrow to send that key. Tap **Ctrl** and then a single key, for example **C**. Ctrl lights up until you use it, tap it again, leave the field or hide the page. A multi-character input method commit cancels Ctrl and keeps the text together.

**Clipboard** transfers up to 262,144 code points of text for your cursor. Over HTTPS, **Paste from this device** reads the device clipboard and sends it (`clip`). **Copy to this device** gets the text you copied in the remote app (`copy`) and writes it to the device clipboard. Each needs its own press, and the browser may ask. Over HTTP, or where the browser refuses, use **Transfer by hand**: paste into the field and choose **Send to screen**, or choose **Get from screen** and copy the selected result. An empty field disables sending. The page never reads or writes the device clipboard on its own. Closing the panel clears both fields and discards any pending result. Only one read can be pending, even across panel openings.

To bring a picture back, copy it in the remote app and open **Clipboard**. When the door advertises `getPicture`, the page asks which formats are available. It checks again after you send text or a picture. No clipboard contents are fetched until you press a button.

- **Copy to this device** copies a PNG over HTTPS when the screen offers a picture alone and the browser allows it. When both text and a PNG are available, it copies the text.
- **Save picture…** appears only when there is a PNG on the clipboard. It shows the picture without changing the device clipboard. This works over HTTP too.
- Both ways of getting a PNG show the picture, its dimensions and file size. Choose **Save to this device** to download it, even if the browser refused to copy it. The suggested name is `qoo-YYYY-MM-DD-HHmm.png` in local time. Choose **Back** to return to the button you used.

The page requests one piece at a time, up to 48 KiB each and 8 MiB in all. **Cancel** stops the transfer. Closing **Clipboard**, hiding the page or disconnecting stops an unfinished transfer and clears the preview and download link.

To put a picture on your qoo clipboard, open **Clipboard** and choose **Send a picture…**. On a phone the picker may offer the camera. Over HTTPS, **Paste from this device** can also preview a copied image when the browser supports it. Check the preview and size, choose **Send**, then paste in the app. **Cancel** discards an unfinished transfer. An older door keeps the text controls and hides the picture picker.

The browser redraws a supported photo as a PNG, applying its orientation and leaving out the file name and original photo metadata. It reduces the longest side to at most 4096 pixels and scales down further if the PNG exceeds 8 MiB. The door acknowledges each piece. The clipboard changes only after the compositor has received and checked the complete picture. Closing the connection drops the unfinished copy.

Serve this page with a gateway that supports `type`, `clip` and `copy` on both personal and main screens. While the main screen is locked, **Type** remains available. The gateway refuses clipboard transfers and the panel shows the reason. Unlock the screen and request the transfer again.

## Optional browser check

With Node.js, Playwright Core (tested with 1.66.1) and Chromium available, run from the repository root. Set `CHROME` to the browser executable if it is outside Playwright's browser cache.

```sh
node collaboration/door/page/tests/page.cjs
```

The test intercepts requests in the browser and supplies sample people, a fake RFB module and simulated WebSockets. It opens no server and uses no credentials or live screens. Set `QOO_PREVIEW` to an existing directory to save sample layout screenshots. Check the gateway's packaged noVNC module, real connection and touch behavior separately.

To check the Clipboard dialog, run `node collaboration/door/page/tests/picture.cjs`. It sends a generated photo and gets the resulting PNG back with a simulated device clipboard in Chromium and, if installed, Playwright WebKit. Set `QOO_PREVIEW` to an existing directory for pictures of each step.

The owner's named accounts have a test of their own, which can run beside the first one.

```sh
node collaboration/door/page/tests/accounts.cjs
```

The update check uses Python 3 to load the door’s reply to an old script request. It also covers deferred reloads and the return to a screen across a restart.

```sh
node collaboration/door/page/tests/renew.cjs
```

To inspect actual keyboard, pointer and text messages, run the offline input test with a local noVNC tree containing `core/rfb.js` and `vendor/`. It defaults to `/usr/share/novnc` and was tested with noVNC 1.6.0.

```sh
NOVNC=/usr/share/novnc node collaboration/door/page/tests/input.cjs
```

The browser loads the real viewer against a simulated RFB server. The test runs on both a personal view and the signed-in owner’s admin screen. It records outgoing messages while the access and screen checks finish in either order and while a replacement connects. It substitutes a recorder for the device clipboard and checks that only explicit transfer requests reach the server. It also exercises Chromium’s Pointer Lock with simulated relative movement at two scales. Checking for movement from a real mouse on DeX still needs the device.

## Connect a Mac

When Mac sharing is enabled, the signed-in owner can open **Connect a Mac** at `/mac`. A Mac gets the download first. Another device shows the link to open on the Mac. Copy the address without `/mac` into **Qoo Mac Host**. After **Review Site → Get Pairing Code**, check the site, Mac name and six digits before approving within two minutes.

For a first window, press **Choose…** beside **One window** on the Mac. When the host says **Waiting**, open **Apps → Mac windows** on the intended qoo desktop and match the Mac ID. Now choose the window on the Mac. Others on that desktop can see it. **Stop Sharing** keeps the pairing. **Unpair** disconnects and forgets it.

The page polls `/api/macs` every three seconds. A request arriving while you’re scrolled down appears after the steps with a link to review it. The door stamps the page and its replies with the same revision. If the revision changes, an open tab offers a reload without interrupting approval. Older tabs keep their controls until reloaded. An older door can omit the revision.

The offline browser check covers both layouts, pairing, updates and connection loss.

```sh
node collaboration/door/page/tests/mac.cjs
```
