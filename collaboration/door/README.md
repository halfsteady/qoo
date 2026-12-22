# One address, a separate picture for each device

**Pilot recommendation.** Keep the first compositor experiment local and read-only. When its output isolation and shutdown tests pass, reuse noVNC and websockify behind a single authenticated HTTPS endpoint. Give each device a separate view of the space. Opening a laptop and a phone shows the same documents with independent cameras. Removing a document from someone's view closes both affected streams and allows a fresh picture only after rechecking permissions.

## What the small test does

Run `node --test collaboration/door/fixture.test.js` at the repository root with Node.js 22 or later on macOS or Linux. Each case starts its own temporary HTTP listener on 127.0.0.1 and closes it at the end. There are no dependencies to install.

The driver creates disposable fixture sessions. Every client reads the same `/view` path with a different opaque cookie. Only the test driver can issue sessions, select spaces, change grants or simulate compositor notifications. The fake compositor renders small SVG title cards from [the lab's participant projection](../model.js). The driver can delay a picture, withdraw a permission, reopen a connection and try to deliver the old picture. No real screen, account, clipboard, certificate or VNC server is involved.

Each device uses [two private Unix sockets](route.js) in a temporary directory. The first represents the compositor display. The second represents a dedicated viewer backend. Both carry the same synthetic records in this test. A request can receive its first picture only when both connections are present and the test compositor has signalled readiness. The browser sees neither path. Ending the route removes its sockets. The test removes the directory at shutdown.

The tests exercise actual connections, including closure at the client, revocation before startup finishes and unexpected worker loss. They cover unknown sessions, attempted route selection, two devices, single-device logout, losing a named grant or group membership, source withdrawal, reconnect, delayed frames, delayed shutdown notifications and losing the compositor. The fixture compares visible object IDs and boxes when a setting changes. That shortcut works for the few static read-only objects here. A real compositor must also invalidate streams for replacements, sensitive fields, policy changes and source changes that leave IDs unchanged.

**Limits.** This is an in-process model behind a test-only HTTP endpoint. There is no public listener, sign-in screen, device persistence, expiry timer, TLS, Wayland protocol, WebSocket implementation, VNC encoder or production isolation. Do not deploy the fixture. It cannot measure time to blank a real client or prove a browser discarded earlier pixels.

## Which gateway to reuse

| Choice | Fit for Qoo | Work still needed |
|---|---|---|
| [noVNC](https://github.com/novnc/noVNC#server-requirements) with [websockify](https://github.com/novnc/websockify#other-features) | Qoo already pairs these with WayVNC in its [demo](../../scripts/demo-session.sh). One browser origin can serve many devices. websockify bridges WebSockets to VNC and supports token-based target selection. | Keep the decision in a trusted broker. The [proxy selects its target when the connection opens](https://github.com/novnc/websockify/blob/master/websockify/websocketproxy.py). Deleting a route alone cannot end an established stream. |
| [Apache Guacamole](https://guacamole.apache.org/doc/gug/guacamole-architecture.html) | Useful if managing a fleet of different remote desktop protocols becomes a goal. Its web application and guacd handle the browser and remote protocols. | Would add another client protocol and daemon. Its [OpenID integration](https://guacamole.apache.org/doc/gug/openid-auth.html) delegates authentication and needs another source of connection data. Qoo still owns per-object visibility and live revocation. |

For the first remote pilot, use an established TLS reverse proxy with WebSocket upgrade support and a supervised private websockify worker per active view. A Qoo session broker selects the worker and tracks its lifetime. The browser never supplies a hostname, port, output name, participant ID or reusable URL secret. The worker has only one private VNC target. The public address remains constant. Production capacity and per-worker cost need measurement before scaling.

**An output name cannot enforce isolation.** Upstream [WayVNC's output removal handler](https://github.com/any1/wayvnc/blob/master/src/main.c#L247-L275) can switch to the previous output. Verify the exact packaged version. Give its Wayland connection only the selected audience's output and permitted capture interfaces. Disable input, clipboard and output switching. Keep control sockets private. If isolation cannot be enforced, keep using the local picture experiment. Before a pilot, remove a test output while a clearly marked owner display remains live and verify that no client ever sees that display, even for one frame.

## Local interface for the Linux experiment

[The audience experiment at 6d20ca1](https://github.com/halfsteady/qoo/blob/6d20ca1b84dc2585dd2419ac163f4b055c96b99d/src/audience.c) draws a picture independently of the owner's camera. It currently exposes commands to the trusted control socket. The following streaming interface is a proposal.

| Boundary | Contract |
|---|---|
| Broker to Qoo | Create one audience per active device connection. Receive its ID and a private Wayland socket path. Within one control connection, a never-reused ID can serve as the generation. On control loss, retire every audience and reject pending callbacks from that connection. |
| Qoo to WayVNC | One dedicated Wayland socket exposes only the filtered output, shared memory and required capture interfaces. No seats, window lists, unrelated displays or general control. Signal readiness after a filtered buffer commits successfully. |
| WayVNC to websockify | One supervised, input-disabled worker serves only that audience on a separate private Unix socket. Bind the target inside the broker. Upstream [WayVNC](https://github.com/any1/wayvnc/blob/master/src/main.c#L2442) offers `--unix-socket` and [websockify](https://github.com/novnc/websockify/blob/master/websockify/websocketproxy.py#L482-L483) offers `--unix-target`. Confirm support in the packaged versions before integration. |
| Gateway to viewer | One authenticated origin. Start blank, open after readiness and clear on loss. A later connect always makes a new route. Never forward raw Qoo commands or file paths to the viewer. |

On withdrawal, Qoo stops frame delivery and cuts capture clients directly. The supervisor also stops the proxy and worker. Test loss of each side independently, including an old ready signal arriving after a replacement has opened.

## What the broker and compositor need from each other

1. The broker maps a verified [issuer and subject](https://openid.net/specs/openid-connect-core-1_0.html#ClaimStability) to a persistent Qooer. Use a maintained login implementation with [authorization code and PKCE](https://www.rfc-editor.org/rfc/rfc9700.html#section-2.1.1), secure HTTP-only cookies and an exact origin allowlist. The broker checks current workspace membership on each open. It rejects an unavailable space without guessing a replacement.
2. Over a private authenticated control connection the broker requests a read-only audience for that person, device session, space, viewport and expiry. Qoo validates the grant, creates the filtered scene and replies with a fresh audience ID, generation, policy revision, expiry and private capture endpoint. Wait for a ready signal after the first authorized frame. The endpoint must be bound to that generation. An output label is useful for diagnostics only.
3. Each connection gets its own camera, dimensions, stream and future input state. A second device shares the person's home, authorized objects and saved edits. It starts with no inherited clipboard, held keys, agent task or remote control. Signing out on one device ends just its sessions. Person-wide suspension ends them all. Agents need separate task credentials and are excluded from this pilot.
4. Qoo supports idempotent end and emits ordered invalidated or ended events identifying the audience and generation. Confirm teardown. On control-channel loss, an event gap, expiry or a failed renewal, both sides terminate affected streams. Expiry also bounds a stalled broker. Ignore late events for retired generations. Reconnect creates a fresh generation after authorization, including when a right was removed and restored.

## When permission changes

**At the authority**, retire affected generations before acknowledging the policy change. Stop capture and enqueueing, cancel pending copies and discard unsent pictures. Recheck the generation on asynchronous completion. An audience change must not wait for the next picture, client read or token refresh.

**At the gateway**, remove the route and terminate the active bridge and encoder before destroying the output. Close rather than finish a queued frame. Bound pending bytes and disconnect stalled peers. Keep a session-to-connection index for immediate logout and expiry as recommended by [OWASP](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html#session-management). A worker that loses its supervisor must stop independently.

**At the viewer**, clear the canvas and cached previews on disconnection and start any replacement blank. A trusted viewer can help hide old content. Bytes already handed to another system, including network buffers, may still arrive or have been saved. No design can recall them. Record policy change, capture stop, connection close and viewer blanking separately when measuring latency.

The local tests establish the intended behavior at one process boundary. The next integration check should use two differently marked synthetic outputs, a slow reader and a renderer paused before delivery. Require the surviving stream to keep receiving its own pictures, the revoked stream to close, and no old frame to appear after reauthorization.
