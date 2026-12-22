# One workspace, different views

**Proposal for discussion · December 2026**

[Try the offline lab](README.md) · [Read the executable examples](model.test.js)

A designer and a teammate open the same project. Both see the checklist. Only the designer sees the speaker notes. A task agent can tick an item without seeing the rest of the workspace. When the designer shares the note with the teammate, it appears in place. Withdrawing it removes the note and its previews and cancels any undelivered work.

**Start with two views of the same desktop and one working checklist.** A shared framebuffer cannot express that example. A login page in front of the current screen share would still give both people the same image. Make the first compositor experiment read-only for the second participant. Keep it local until filtering and revocation tests pass.

## What Qoo can reuse

The code references here cover [main at 3bbe71a](https://github.com/halfsteady/qoo/tree/3bbe71a59e678d0b4b01ab182c3b5ee49316dc95), [the separate Infinity branch at 77dd987](https://github.com/halfsteady/qoo/tree/77dd987a720f9984bdd9494740d1162f48ec1490) and [the separate Mac branch at b2d05ff](https://github.com/halfsteady/qoo/tree/b2d05ff3e4b29c9cc95a2f3dac08ac3f04f6bcf7). This proposal leaves those implementations alone.

| Existing behavior | Implication for collaboration |
|---|---|
| [Sharing script](../scripts/qoo-share) creates or shares an output. [Demo session](../scripts/demo-session.sh) pairs WayVNC and websockify per screen and uses fresh seats. | A network connection can get a new cursor while the picture remains shared. Give each distinct audience its own composition. |
| [Client seats](../src/cseat.c) give each Wayland client its own seat. [Clipboard](../src/clipboard.c) follows the cursor. | Keep independent focus across clients. Require a turn when two people target one client. Two windows of one app may share focus, dialogs and clipboard. |
| [Desktop access](../src/desktop.c) checks a list of barred cursor IDs. [Desktop arrays](../src/qoo.h) live on an output. | Add durable space IDs and participants. Moving a desktop in the panel must never change who owns it. A new participant starts with no shared access. |
| [Lending](../src/grant.c) implements pause, fences, a view mode and revision checks. [IPC](../src/ipc.c) has delayed typing, dragging and picture responses. | Reuse the pause and stale-reference concepts. Bind a task to allowed actions and targets. Check again at dispatch and delivery. |
| [Background views](../src/view.c) keep inactive desktops painting. [Overview](../src/overview.c) builds miniatures using mirrors. | Prototype a second view with mirrors of permitted surfaces. A shadow is currently tied to an output and desktop. Moving the original scene nodes cannot produce two concurrent audiences. |
| [Infinity](https://github.com/halfsteady/qoo/blob/77dd987a720f9984bdd9494740d1162f48ec1490/src/plane.c) has panning, zoom, fit, bounds and a map. | Retain that work. Compute fit and map extents from the receiving view. Hidden outliers must not move the visible camera or change the map. |
| [Mac host](https://github.com/halfsteady/qoo/tree/b2d05ff3e4b29c9cc95a2f3dac08ac3f04f6bcf7/mac/host) has a picker, checked apps, per-window video and local revocation. | Preserve its view-only ceiling. A real picked-window video trial and synthetic multi-window results establish different things. Independent Mac input remains unproven. |

## Identity and one entry point

[Compare gateways and run the loopback exercise](door/README.md) for two devices, separate cameras, reconnect and live withdrawal.

Use an internal Qooer ID for both humans and agents. Never reassign a retired participant ID, even if the new participant has the same name. Give each person a private home. Persist objects, placements and membership separately from cursors and the order of desktops on a screen.

| Record | What survives |
|---|---|
| Person | Internal ID, profile and home. Link verified sign-ins by the [OpenID Connect issuer and subject pair](https://openid.net/specs/openid-connect-core-1_0.html#ClaimStability). Changing a display name or email never transfers ownership. |
| Device, session and cursor | A device can hold several sessions. Each authenticated session binds one participant and can drive multiple cursors. A cursor carries transient focus, mode, selection and clipboard. Reconnect issues fresh session and cursor bindings. |
| Agent and task | Keep the agent distinct from its sponsor. Bind a short-lived task to actor, sponsor, tenant, allowed spaces, object incarnations, actions, expiry and revocation state. Log both actors. [RFC 8693](https://www.rfc-editor.org/rfc/rfc8693.html#section-4.1) offers a vocabulary for delegation. |
| Group and membership | Start with explicit members and no nesting. Workspace administrators manage groups and invitations. Invitations expire, have one intended recipient and grant nothing until accepted. A group change invalidates dependent decisions. |
| Object and placement | An object has an owner, type, origin and incarnation. A placement has a space, geometry and stacking order. Sharing a placement never silently gives another audience the original object or its other placements. |
| Source | A device or isolated runtime approves specific apps or windows and an audience. Its live approval and version constrain every receiving session. Reused process numbers, titles and connection-local window numbers are insufficient proof. |

**Proposed connection flow**

1. Serve one HTTPS address. Use an established OpenID Connect implementation with authorization code and PKCE. Validate issuer, audience, expiration and callback binding. Native clients use the system browser. See [OAuth security best practice](https://www.rfc-editor.org/rfc/rfc9700.html#section-2.1.1) and [native apps](https://www.rfc-editor.org/rfc/rfc8252.html#section-4.1).
2. A broker resolves the participant and returns the home and eligible shared spaces. It checks membership again when opening one. Bind a short-lived connection to that session and its authorized view. Browser connections use a secure, HTTP-only session cookie, an origin allowlist and server-side logout. Never put a reusable credential or a caller-selected backend address in a URL. Follow [OWASP's WebSocket guidance](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html).
3. Initially route the existing browser viewer to an internal virtual output dedicated to that audience, with a server-selected target. [websockify supports multiple targets](https://github.com/novnc/websockify#other-features) and [Guacamole separates the browser gateway and remote connections](https://guacamole.apache.org/doc/gug/guacamole-architecture.html). Routing solves port selection. The compositor still decides which pixels and actions are allowed. Keep legacy VNC and privileged control sockets outside this public path.
4. On resume, resolve current memberships, approvals and task limits before reusing any view. Start blank. Rebuild focus and clipboard from the new session. Do not replay input. A second device may join the same space without inheriting a stale task or a previous clipboard.
5. A Controlplaine bridge requests a named task. The owner reviews target, actions and duration. Expose a mediated task endpoint only. Allow unattended work inside the scope until pause, expiry or revocation. Any request for a new app, broader space, clipboard transfer or shell requires its own grant. Never give a scoped agent Qoo's unrestricted control socket.

## Permission rules to try

Roles are editable bundles of actions. Make decisions against the actual participant, resource, action and current context. [OpenFGA's parent-child examples](https://openfga.dev/docs/modeling/parent-child) illustrate sharing through a container. [Cedar's decision rules](https://docs.cedarpolicy.com/auth/authorization.html) show how an explicit prohibition overrides a permit. Start with small in-process tables and fixtures. A policy service can be evaluated later against the same cases.

| Scope | Independent actions | Starting rule |
|---|---|---|
| Space | Discover, enter, view, launch, arrange, invite, moderate, administer | The creator manages it. Membership permits entry. No automatic launch, sharing or rearranging. |
| Item | Discover existence, read, interact, move, resize, remove placement, share, transfer ownership | New items start private. The owner can opt into member read or grant named participants or groups narrower rights. |
| Transfer | Read clipboard, paste, receive file, export file, capture a picture | Require a separate grant for each direction and check both endpoints. Viewing can always be recorded externally. |
| Source | Capture, remote input, additional windows, onward sharing | Bound by the source owner's current approval and technical capability. A remote administrator cannot widen them. |

**Decision order**

1. Resolve a live session and target. Deny unknown actions, expired credentials, lock, removed spaces, stale incarnations or an explicit block. A home admits only its owner. Share out of a home by creating a separate placement on an approved shared space.
2. Require space membership or a specific task delegation. A named object grant alone cannot open a space. Group and direct grants add rights within that boundary. Removing one path can leave another valid path. Show the owner the remaining reasons and provide a separate **Block** action to defeat every grant.
3. For each visible placement, combine the object's audience with the space's allowed actions. Interact requires view. Rearranging requires both space arrangement rights and permission to move the placement. Closing a placement, quitting the underlying app, resharing, editing a document and transferring ownership are distinct. Application authorization still applies.
4. An agent gets only the intersection of its live task and the sponsor's current authority. Disallow redelegation. Revocation or expiry invalidates the task immediately. The lab intentionally limits agents to one owned checklist.
5. Apply source limits last, also enforced at the source. A source withdrawal removes the imported surface and pending frames regardless of local roles. After a source relaunch require a new binding. If the source cannot enforce audiences, limit the pilot to the owner's own view.

The [small model](model.js) implements a subset. Its studio owner sets member defaults, an individual note exception, group eligibility, checklist editing, layout and one task. The lab models capture approval locally. The wider schema, login, storage, real transfers and compositor checks remain proposals.

### How native window loans fit

[Qoo main at 2f68d0e](https://github.com/halfsteady/qoo/blob/2f68d0e1a1cd35f735c36d40a19afe2e3d8caeec/README.md#L216-L295) gives a trusted agent a cursor. On a desktop it can see, the agent can see other windows even when it cannot control them. The lab gives Pip a narrower task with just one visible checklist. Keep visibility, control and the environment for newly launched programs separate in every sharing prompt. Lending a personal cursor gives the borrower that cursor's full reach. By default, programs run with the user's file and network access.

Use these rules when connecting the collaboration model to the compositor. The offline lab has no native windows or input events.

| Event | Expected result |
|---|---|
| A person's program opens a window for an agent | The person retains ownership. The agent gets revocable access. Keep the program owner and the participant who requested the window separate. |
| Several participants use one app | Associate the new window with the participant whose click or command key such as Enter or Ctrl+N triggered it. Ordinary typing does not determine who requested a window. |
| A window moves onto a shared desktop | A deliberate placement, including merging desktops, brings the window under the desktop grant. Full screen preserves that grant. Temporary relocation after unplugging a display adds no grant. |
| An agent's window enters full screen | Keep each person's screen on their current desktop unless they are already working in that window. |
| A cursor number returns to use | Give each loan, launch and cursor a fresh internal identity. Attach rights to the loan. A visible cursor number is only a label. Ending the loan retires those rights even if programs stay open. |
| The owner removes one grant | Show remaining access through the window, desktop or all-window setting. Use the effective cursor list from `window-open` (`usable_by`) for display. Never persist those cursor numbers as grants. |
| The last grant ends during a gesture | Cancel the gesture. Send pointer leave before button release so the release cannot finish a click. Stop queued input. If `type` reports `busy` during an app menu, some text may already have arrived. Avoid automatic replay. |

### Guests and shared windows

A guest starts with **Hidden** for private windows. **Box only** reveals presence. **Shown** permits reading. **May use** adds interaction for that particular window. Keep desktop defaults at Shown or lower so that newly arriving windows require an explicit decision before they accept input. In the lab, May use lets Bea edit one note. Moving it, sharing it and controlling the sample Mac window are separate decisions.

Bea can have both team and individual read access. Removing one preserves her pending view while the other applies. Removing her from the team retires her individual permissions in that space. Rejoining gives her only the current team defaults. The note owner can grant fresh access. The lab uses fixed participant IDs and has no account creation or recycling.

For native windows, the proposed `use` level corresponds to the model's `interact` action. It covers pointer, wheel and keyboard input within the window and its menus. The compositor reserves moving, resizing, raising and closing by the frame for separate permissions. An app can still offer its own commands, including Close, inside its menus.

The [connection exercise](door/README.md#one-connection-for-pictures-and-guest-input) models how losing May use ends a guest's interactive connection even when the picture stays the same. A separate read-only view can continue if its own permissions still apply. Pausing keeps the picture live and discards pending edits.

## Where privacy is enforced

**One Linux login can support a trusted team pilot.** Everyone who can run arbitrary programs as that account must be trusted with the account's files and services. A member who can type into an existing terminal can also use its authority. Restricting the launcher alone cannot fix this. Describe private desktops in that mode as screen privacy among trusted participants.

For participants or agents outside that trust boundary, keep the shared compositor experience and isolate execution. Separate the login experience from the identities under which applications run.

| Workload | Candidate boundary | Required checks before rollout |
|---|---|---|
| First-party checklist, note or timer | Trusted service owns the records and authorizes every operation. Clients receive only permitted fields. | Isolate storage by tenant and object ID. Check reads, edits, exports, search, history and restores. Deny arbitrary paths and code. |
| Approved packaged app | Dedicated runtime with private storage, constrained file descriptors, IPC and network. Grant individual files through a broker. | Inspect actual [Flatpak permissions](https://docs.flatpak.org/en/latest/sandbox-permissions.html), including mounts, buses, X11, devices and sockets. Use a [document portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.Documents.html) for selected files. Never treat an app ID as a person. |
| Arbitrary native app, shell or untrusted agent code | Separate OS identity and session, or a VM for a stronger boundary. Import the resulting surfaces. | No shared home, session bus, unrestricted Wayland connection, Controlplaine credentials or host control socket. Verify runtime isolation independently. [User namespaces](https://man7.org/linux/man-pages/man7/user_namespaces.7.html) alone do not define the exposed files and IPC. |
| Imported desktop or Mac window | Source-side broker approves the stream and actions. Receiver filters each placement and onward share. | Scope capture and control separately. A whole-screen source may include notifications or unrelated windows. Require separate consent and keep it view-only initially. See the [ScreenCast portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html). |

Bind applications to trusted launch records or broker-created Wayland connections. [Wayland security contexts](https://wayland.app/protocols/security-context-v1) can carry metadata supplied by a trusted launcher. A title, app-supplied ID or PID alone cannot assign ownership. When an app reuses an existing process or opens a helper window, verify its origin and intended share scope. Keep uncertain helpers local. For interactive documents prefer an isolated app instance with only the approved files. An app's Open dialog, history and plugins may otherwise reveal more than the visible window.

### One authorized view feeds every output

Build a list of permitted objects before composing the picture. Bind it to audience, space and revision. A hidden item contributes no surface, title, handle, count, layout gap, thumbnail or hit target. An existence grant yields a generic fixed-size tile with no input. Only an explicit geometry grant may reveal its true position or size. Put generic tiles at the end so their order cannot reveal a private move. Allocate opaque handles per audience. Gaps in a global counter reveal activity even if all hidden titles are filtered. A physical monitor has a single audience. Use a deliberately shared presentation view with the least common permissions, or give participants separate virtual views.

The [read-only audience experiment](https://github.com/halfsteady/qoo/blob/6d20ca1b84dc2585dd2419ac163f4b055c96b99d/src/audience.c) builds a separate Wayland scene and headless output. It populates the scene with allowed mirrors and sends frame callbacks to surfaces visible only in this view. An extra shadow output is unnecessary for that job. Its in-place box deliberately exposes geometry. The offline lab's fixed tile represents a narrower grant. Add panels and pointers only after filtering. Measure composition and encoding cost per audience, including a window visible only to the second viewer.

Compare two runs with identical public content, one with a private marker window and one without it. Freeze clocks and animations. Require identical decoded pixels and public replies for the viewer. Verify that the owner can see the marker in the first run.

| Checkpoint in Qoo | Acceptance test |
|---|---|
| [View](../src/view.c), [shot](../src/shot.c), [IPC](../src/ipc.c) | A viewer gets the filtered buffer for every shot mode. Compare windows, desktops, outputs, layers and notification replies. A hidden handle and one that never existed produce identical errors. |
| [Panel](../src/panel.c), [overview](../src/overview.c), [notifications](../src/notify.c), [foreign window management](../src/foreign.c) | No private names, icons, counts, popup text, focus hints or activation handles. Test cached miniatures and animations during a grant change. |
| [Input](../src/input.c), [pointer](../src/pointer.c), [cursor](../src/cursor.c), [seats](../src/cseat.c) | Recheck actor and target for shortcuts, focus changes, drag paths, repeat, touch, synthetic input and forwarded commands. A forbidden click must not fall through to a different window. Suppress other participants’ pointers and cursor shapes over private surfaces. |
| [Client globals](../src/cseat.c), [screen capture](../src/main.c), [foreign toplevels](../src/foreign.c), [virtual devices](../src/input.c) | The current global filter covers seats only. Before granting input or launch rights, restrict screencopy, image copy capture, foreign toplevel and virtual keyboard and pointer interfaces to authorized clients. Test that ordinary clients cannot access these interfaces or retain them after revocation. |
| [Clipboard](../src/clipboard.c), drag and drop, files, accessibility, capture protocols | Filter offers and MIME metadata before advertising them. Cancel pending transfers on loss of rights. Never mirror the owner clipboard to a new session. |
| [Infinity plane](https://github.com/halfsteady/qoo/blob/77dd987a720f9984bdd9494740d1162f48ec1490/src/plane.c) | Put a hidden window far away. Show-all, minimum zoom, map bounds and navigation must match the result without that window. Keep a private camera unless users deliberately follow another participant. |

**Revocation is a delivery problem.** Advance the policy revision at the authority, invalidate existing decisions, stop new work, cancel repeats, release held keys and buttons, cancel transfers and remove stale mirrors. Replace the old picture with an authorized frame or blank. Flush unsent buffers and disconnect if framing prevents a safe cut. Previously delivered data cannot be recalled.

Bind queued work to session, space, object incarnation, action, source approval, policy revision and expiry. For input include the expected focus and geometry. Recheck at dequeue and at the last point before delivery. A Linux test on 77dd987 reported that a picture requested before unshare, pause, desktop restriction or lock still arrived after the change. It contained the earlier frame. Add a deterministic test that pauses delivery between [shot creation](../src/shot.c) and [ipc_shot_done](../src/ipc.c), revokes the grant and resumes the worker. Test partially written replies separately. Delayed work needs a fresh check even with a central authorization service. [OpenFGA documents consistency trade-offs](https://openfga.dev/docs/interacting/consistency).

The lab retains a grant token per session, person, space, object and action. When a setting takes away a right, the token expires permanently. An edit checks the object's content version and a move checks the order visible to that participant. A private edit leaves other people's queued work alone. The demo uses fixed object names. A deployment also needs fresh incarnations on reconnect or replacement and separate guards for frames and focus.

## Applications and layouts

Keep regular desktops and Infinity as layouts of a space. Start with **Bring here**, **Find my windows**, **Align selection** and **Follow presenter**. Allow a member to pan privately even when only the organizer can move shared windows. Use owner labels, named areas and a visible insertion point to manage crowding. Pause invisible streams and measure CPU, memory, encoder pressure and bandwidth before setting budgets. Do not impose an arbitrary global window count.

For a file or image drop, show the destination and audience before publication. Offer either a snapshot with its own permissions or a revocable link to a brokered source. Record who supplied it and whether recipients can export it. A copied file cannot be recalled by revoking its original. Use existing apps for full document editing.

The first prompt-created widget should use a declarative checklist or timer template. Create a private draft, preview it with sample data, show changes and requested capabilities, then offer **Keep**, **Discard** and **Revert**. Version the widget and its data migration separately. A rollback must not revive old permissions. Publishing is a separate action with an audience preview. Do not execute generated code in the compositor. For later extensions, evaluate [Wasmtime's sandbox and host imports](https://docs.wasmtime.dev/security.html) with explicit file and network capabilities and resource limits.

Use ordered edits at the server for a small online checklist. Evaluate [Yjs](https://docs.yjs.dev/) or [Automerge](https://automerge.org/docs/hello/) if offline or simultaneous text editing warrants the complexity. Keep documents with different audiences separate. Replicating one full document to every participant and hiding some nodes later loses confidentiality. [tldraw's sync documentation](https://tldraw.dev/docs/sync) is a useful comparison for shared canvas state, asset handling and the authorization work a deployment still needs.

## Delivery plan and decisions

1. **Keep the current builds independent.** Finish the supervised Mac tests separately. Reuse Infinity's camera and map. The lab can already be tried with no account or permissions.
2. **Prove two views locally.** Extend the [Linux audience tests](https://github.com/halfsteady/qoo/blob/6d20ca1b84dc2585dd2419ac163f4b055c96b99d/tests/run.py#L4023-L4188) with concurrent read-only devices and a live stream that runs without screenshot polling. Compare the second view with a baseline that has no private surface. Repeat with a box, a named reader, a paused shot, a held press, a minimization and a desktop removal. Require no leakage across every checkpoint above before a remote pilot.
3. **Bind identity and reconnect.** Create one owner profile for a consenting existing installation. Preserve existing desktop layouts. Keep legacy cursor loans session-bound, expire them on migration and never infer accounts from cursor names. Provide a reversible opt-in store and preserve the local owner recovery path. Pilot a single gateway with two devices and a distinct scoped agent.
4. **Enable one writable widget.** Add the server-owned checklist, then layout delegation, versioned invitations and moderation. Test simultaneous edits, revocation, group removal and reconnect. Move orphaned items into a private recovery area on space deletion. Never silently promote them onto a shared desktop.
5. **Expand by trust level.** Measure remote windows with consenting owners. Require independent runtime isolation tests before inviting untrusted agents to native apps. Add file drops, then generated templates and carefully scoped extensions.

Decisions for product review include whether a new item on a shared desktop starts private or asks for an audience immediately, whether moderators can remove a placement without reading it, and whether to offer offline replicas of sensitive widgets. The conservative starting choices are private, removal through an opaque moderation record, and online-only sensitive content. Document residual risks before promising stronger isolation.
