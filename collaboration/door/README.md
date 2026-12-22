# One address, a separate picture for each device

**Pilot recommendation.** Keep the first compositor experiment local and read-only. When its output isolation and shutdown tests pass, reuse noVNC and websockify behind a single authenticated HTTPS endpoint. Give each device a separate view of the space. Opening a laptop and a phone shows the same documents with independent cameras. Removing a document from someone's view closes both affected streams and allows a fresh picture only after rechecking permissions.

## What the small test does

Run `node --test collaboration/door/fixture.test.js` at the repository root with Node.js 22 or later on macOS or Linux. Each case starts its own temporary HTTP listener on 127.0.0.1 and closes it at the end. There are no dependencies to install.

The driver creates disposable fixture sessions. Every client reads the same `/view` path with a different opaque cookie. Only the test driver can issue sessions, select spaces, change grants or simulate compositor notifications. The fake compositor renders small SVG title cards from [the lab's participant projection](../model.js). The driver can delay a picture, withdraw a permission, reopen a connection and try to deliver the old picture. No real screen, account, clipboard, certificate or VNC server is involved.

Each device uses [two private Unix sockets](route.js) in a temporary directory. The first represents the compositor display. The second represents a dedicated viewer backend. Both carry the same synthetic records in this test. A request can receive its first picture only when both connections are present and the test compositor has signalled readiness. The browser sees neither path. Ending the route removes its sockets. The test removes the directory at shutdown.

The tests exercise actual connections, including closure at the client, revocation before startup finishes and unexpected worker loss. They cover unknown sessions, attempted route selection, two devices, single-device logout, losing a named grant or group membership, source withdrawal, reconnect, delayed frames, delayed shutdown notifications and losing the compositor. The fixture compares object IDs, ordering, boxes and applicable interaction rights when a setting changes. A real compositor must also invalidate streams for replacements, sensitive fields, policy changes and source changes that leave IDs unchanged.

**JavaScript fixture limits.** This is an in-process model behind a test-only HTTP endpoint. There is no public listener, sign-in screen, device persistence, expiry timer, TLS, Wayland protocol, WebSocket implementation, VNC encoder or production isolation. Do not deploy the fixture. It cannot measure time to blank a real client or prove a browser discarded earlier pixels.

## One connection for pictures and guest input

**What runs here.** The test driver can give a disposable device session permission to request input. The default GET stays read-only. With that device permission and **May use** on the sample note, a Node test client can open a streaming POST to the same `/view` address. The client reads pictures in the response and writes sample edits in the request. The server handles those edits in memory. Only the pictures traverse the mock Unix sockets. The Python supervisor remains read-only.

Each line of input contains a point and replacement text. The simulated compositor checks the point against the device's own panned view and the editable row. An empty area, a box or a read-only row does nothing. A delayed edit must still belong to the live connection and current document version. **May use → Shown** ends the interactive stream, even when the note remains visible. The tests also hold edits across a reconnect and logout while a second device edits independently.

**Pause** keeps the picture live. In the fixture the host pauses one device session. The server discards pending edits and ignores input received during the pause. Reopening the connection cannot resume input. Host resume starts a fresh input interval and grants no new permissions. The fixture can only judge when data reaches it. A native client and compositor also need to discard queued events and cancel held gestures across a pause.

**Proposed native path.** The HTTP test format is local to the fixture. For remote interaction, use the existing viewer's bidirectional WebSocket. Keep the same public address and private worker pair per connection.

1. Authenticate the person and device, check membership and resolve the requested space on the server. Bind the upgrade once to a fresh strict audience, its keeper and its private worker. Require explicit approval of input on this connection and at least one usable window. Confirm the compositor returned the requested mode before connecting. Leave input disabled if support is missing.
2. Wait for an authorized frame and an attached viewer. Create one guest cursor for that live connection. Keep the viewport, focus and held input there. The compositor maps pointer positions using the current view transform and checks the target on every delivery. Stop pending gestures when geometry or focus changes. Keep clipboard transfer, launchers and global shortcuts unavailable.
3. On a reduction, session expiry, disconnect or worker loss, retire the audience, cancel pending input and close both directions. Reconnect with fresh rights and a fresh cursor. Drop old input even if the same guest reconnects immediately. A second device has its own lifetime.

Before enabling native input, test panning and zoom, simultaneous devices, focus loss, held buttons, menus, revocation during a gesture and worker cleanup with disposable local fixtures. Verify both clipboard directions stay off.

## What the Linux trial established

The Linux team ran [the read-only check at 6648469](https://github.com/halfsteady/qoo/blob/66484690bff8e30a71c94b53a06a2461e1b260dc/collaboration/door/check_linux.py) three times against the plain [5ada997 build](https://github.com/halfsteady/qoo/tree/5ada997a7b12c70297a8e8067afa1faf8d3e77a7) without network access. All three runs passed strict withdrawal, continued access for the other viewer, explicit end and viewer disconnect. These runs predate the proposed input mode fields.

The earlier supervisor passed the Linux team's two-device connection and shutdown tests with WayVNC 0.9.1 and the packaged websockify. In a separate slow-reader trial, hiding a window on a non-strict view left one complete earlier picture queued. Ending the view stopped the stream, though bytes already in the socket still arrived.

[Strict audiences](https://github.com/halfsteady/qoo/blob/db533b3cb2b0b00f47b7aa33c5afe9aff1b6c4b5/tests/run.py#L4478-L4538) let the host retire the old capture connection immediately on a reduction, including a change made from the owner's window menu. This covers a change the broker did not initiate. Previously sent data remains outside the host's control.

## Which gateway to reuse

| Choice | Fit for Qoo | Work still needed |
|---|---|---|
| [noVNC](https://github.com/novnc/noVNC#server-requirements) with [websockify](https://github.com/novnc/websockify#other-features) | Qoo already pairs these with WayVNC in its [demo](../../scripts/demo-session.sh). One browser origin can serve many devices. websockify bridges WebSockets to VNC and supports token-based target selection. | Keep the decision in a trusted broker. The [proxy selects its target when the connection opens](https://github.com/novnc/websockify/blob/master/websockify/websocketproxy.py). Deleting a route alone cannot end an established stream. |
| [Apache Guacamole](https://guacamole.apache.org/doc/gug/guacamole-architecture.html) | Useful if managing a fleet of different remote desktop protocols becomes a goal. Its web application and guacd handle the browser and remote protocols. | Would add another client protocol and daemon. Its [OpenID integration](https://guacamole.apache.org/doc/gug/openid-auth.html) delegates authentication and needs another source of connection data. Qoo still owns per-object visibility and live revocation. |

For the first remote pilot, use an established TLS reverse proxy with WebSocket upgrade support and a supervised private websockify worker per active view. A Qoo session broker selects the worker and tracks its lifetime. The browser never supplies a hostname, port, output name, participant ID or reusable URL secret. The worker has only one private VNC target. The public address remains constant. Production capacity and per-worker cost need measurement before scaling.

**An output name cannot enforce isolation.** Upstream [WayVNC's output removal handler](https://github.com/any1/wayvnc/blob/master/src/main.c#L247-L275) can switch to the previous output. Verify the exact packaged version. Give its Wayland connection only the selected audience's output and permitted capture interfaces. Disable input, clipboard and output switching. Keep control sockets private. If isolation cannot be enforced, keep using the local picture experiment. Before a pilot, remove a test output while a clearly marked owner display remains live and verify that no client ever sees that display, even for one frame.

## Local process supervisor

[LocalView](supervisor.py) is a separate Python prototype for the [Linux audience interface at 5ada997](https://github.com/halfsteady/qoo/blob/5ada997a7b12c70297a8e8067afa1faf8d3e77a7/src/audience.c). It starts no TCP listener and provides no sign-in. Use only inside a disposable headless Qoo test environment with made-up content.

Each device owns a fresh control connection. It asks for `audience new-strict HEADLESS-1 1 fixture`, checks that the response describes an empty, strict, bound, hidden-by-default view with a private display socket, then waits for a successful reply for every explicitly included window. Only then does it start input-disabled WayVNC and a one-shot websockify worker. The worker accepts a single WebSocket connection on a private Unix socket. A reconnect requires a new instance.

The supervisor accepts the older read-only reply with neither mode field. If either proposed field appears, it requires both `"input": false` and `"guest": null` before granting any windows or launching any workers. The local supervisor tests use simulated replies for this contract.

**Withdrawal ends this device view.** When the host reduces visibility or removes the desktop, Qoo disconnects the capture client. WayVNC exits. The supervisor stops the proxy, closes the control connection that owns the audience and removes the private directory. A reduction ends the entire affected connection even when other windows are still allowed. It never replays the initial list of windows. A new view requires fresh approval. An older compositor without strict mode cannot open a route.

Closing the control connection or losing either worker also triggers teardown. A broker-initiated withdrawal must call `close()` on every affected device. Startup has a ten-second deadline and accepts cancellation.

An unattached one-shot proxy has its own [60-second listener timeout](https://github.com/novnc/websockify/blob/master/websockify/websockifyserver.py#L744-L790). This provisional limit bounds how long it waits for a viewer even if the supervisor dies. Active sessions still need an independent expiry policy. A killed supervisor can leave its private temporary directory behind. A deployment should manage the whole process group and clean up stale runtime files.

### Checks

Run the following from the collaboration branch root with Python 3.9 or later. The first command uses disposable stand-ins. The optional second command adds real proxy tests with a synthetic picture source and an unattended listener. It needs websockify on PATH and the websockets package in the Python environment. The versions tested together on macOS were websockify 0.13.0 and websockets 15.0.1.

```sh
python3 -B collaboration/door/test_supervisor.py -v
QOO_TEST_REAL_PROXY=1 python3 -B collaboration/door/test_supervisor.py -v
```

For the full Linux check, make both checkouts available inside the Qoo development container. Build the audience checkout first. Its `build/qoo`, test helpers, foot, WayVNC and websockify must be available. Run this from the collaboration checkout, passing the root of the built audience checkout.

```sh
python3 -B collaboration/door/check_linux.py /path/to/built/audience
```

[The Linux check](check_linux.py) creates its own disposable headless session using the upstream test helper. It checks the WebSocket upgrades and VNC greetings. The host withdraws one of two windows without explicitly ending the first view. The test checks that this closes the first connection while the second device can still attach. It also checks explicit end, viewer disconnect and no added cursors. It sends no remote input and saves no images. The [compositor tests](https://github.com/halfsteady/qoo/blob/c4a94a595ed39c9c2648993cec8b3f0abcf66e75/tests/run.py#L4298-L4403) separately check actual pixels.

### Streaming contract

| Boundary | Contract |
|---|---|
| Broker to Qoo | Create one audience per active device connection. Receive its ID and a private Wayland socket path. The display socket identifies the compositor epoch, audience ID and revision. A reduction retires that socket even if the audience ID stays the same. On control loss, retire every audience and reject pending callbacks from that connection. |
| Qoo to WayVNC | One dedicated Wayland socket exposes only the filtered output, shared memory and required capture interfaces. No seats, window lists, unrelated displays or general control. Signal readiness after a filtered buffer commits successfully. |
| WayVNC to websockify | One supervised, input-disabled worker serves only that audience on a separate private Unix socket. Bind the target inside the broker. Upstream [WayVNC](https://github.com/any1/wayvnc/blob/master/src/main.c#L2442) offers `--unix-socket` and [websockify](https://github.com/novnc/websockify/blob/master/websockify/websocketproxy.py#L482-L483) offers `--unix-target`. Confirm support in the packaged versions before integration. |
| Gateway to viewer | One authenticated origin. Start blank, open after readiness and clear on loss. A later connect always makes a new route. Never forward raw Qoo commands or file paths to the viewer. |

On withdrawal, Qoo stops frame delivery and cuts capture clients directly. The supervisor also stops the proxy and worker. Test loss of each side independently, including an old ready signal arriving after a replacement has opened.

## Proposed requirements for a remote pilot

1. The broker maps a verified [issuer and subject](https://openid.net/specs/openid-connect-core-1_0.html#ClaimStability) to a persistent Qooer. Use a maintained login implementation with [authorization code and PKCE](https://www.rfc-editor.org/rfc/rfc9700.html#section-2.1.1), secure HTTP-only cookies and an exact origin allowlist. The broker checks current workspace membership on each open. It rejects an unavailable space without guessing a replacement.
2. Over a private authenticated control connection the broker requests a read-only audience for that person, device session, space, viewport and expiry. Qoo validates the grant, creates the filtered scene and replies with a fresh audience ID, generation, policy revision, expiry and private capture endpoint. Wait for a ready signal after the first authorized frame. The endpoint must be bound to that generation. An output label is useful for diagnostics only.
3. Each connection gets its own camera, dimensions, stream and future input state. A second device shares the person's home, authorized objects and saved edits. It starts with no inherited clipboard, held keys, agent task or remote control. Signing out on one device ends just its sessions. Person-wide suspension ends them all. Agents need separate task credentials and are excluded from this pilot.
4. Qoo supports idempotent end and emits ordered invalidated or ended events identifying the audience and generation. Confirm teardown. On control-channel loss, an event gap, expiry or a failed renewal, both sides terminate affected streams. Expiry also bounds a stalled broker. Ignore late events for retired generations. Reconnect creates a fresh generation after authorization, including when a right was removed and restored.

## When permission changes

**At the authority**, retire affected generations before acknowledging the policy change. Stop capture and enqueueing, cancel pending copies and discard unsent pictures. Recheck the generation on asynchronous completion. An audience change must not wait for the next picture, client read or token refresh.

**At the gateway**, remove the route and terminate the active bridge and encoder before destroying the output. Close rather than finish a queued frame. Bound pending bytes and disconnect stalled peers. Keep a session-to-connection index for immediate logout and expiry as recommended by [OWASP](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html#session-management). A worker that loses its supervisor must stop independently.

**At the viewer**, clear the canvas and cached previews on disconnection and start any replacement blank. A trusted viewer can help hide old content. Bytes already handed to another system, including network buffers, may still arrive or have been saved. No design can recall them. Record policy change, capture stop, connection close and viewer blanking separately when measuring latency.

The JavaScript fixture checks the intended behavior at one process boundary. The Python tests add worker lifecycle checks. The next integration check should use two differently marked synthetic outputs, a slow reader and a renderer paused before delivery. Require the surviving stream to keep receiving its own pictures, the revoked stream to close, and no old frame to appear after reauthorization.
