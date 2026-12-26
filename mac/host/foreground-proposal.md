# Bring a shared app forward on click

**Proposal for app sharing. Off by default.** One local switch per viewer
connection, for a person using their own Mac.

> **Let clicks in qoo bring apps to the front**
>
> Clicking a shared window in qoo moves this Mac’s pointer and keyboard
> focus to that app. This can interrupt work here. Click elsewhere on
> the Mac to take over.

**Scope.** Only checked, individually verified apps with Screen Recording
and Accessibility access. No idle timer or Input Monitoring. Keep the
system picker view only and TextEdit on its background path. Pairing,
SSH and Share on Launch never turn this on. Refuse agents and unknown
sources. The [current viewer](../viewer/input.c) sends zero for both
cursor and identity. Person-only control needs trustworthy attribution
from qoo before a live trial. A self-reported flag alone is insufficient.

**First click.** Check the window, point and picture geometry. Request
[activation](https://developer.apple.com/documentation/appkit/nsrunningapplication/activate%28from%3Aoptions%3A%29)
and raise the selected window. Wait up to 300 ms for independent confirmation.
Recheck the app launch, frontmost process, [focused window](https://developer.apple.com/documentation/applicationservices/kaxfocusedwindowattribute),
control and geometry. Count that same click exactly once or drop it and
say so. Clicking a second app starts a new turn. A late callback cannot
complete a newer click.

**Keys and takeover.** Neither typing nor viewer focus raises a window.
Check again before each action. Drop keys while waiting or off target and
show “Key skipped. Click this window in qoo, then type again.” On observed
local focus loss, cancel pending work and clear holds immediately. Keep
the switch on, leave the pointer and focus alone and require a fresh qoo
click even if the original app returns. A verified menu or popup of the
same app launch and parent keeps the turn. Suspend parent input while
it is open. A menu that closes on deactivation stays closed.

**Gestures.** Only a click can request activation. Scroll, including
horizontal and end-of-gesture messages, stays in the current window.
A selection drag checks the press, each move and the release against
that window. On loss of focus, cancel the selection without releasing
into another app. Count a second nearby primary click using the Mac’s
double-click interval, even during activation. A right click can open
a verified attached menu. Choosing an item never raises another app.

**Never** handle secure fields, secure input, permission windows, ambiguous
controls or unknown overlays. Stop on lock, sleep, user change, lost access,
disconnect or local switch-off. Never wake or unlock the Mac.

**Public API limits.** Prefer [process-directed events](https://developer.apple.com/documentation/coregraphics/cgevent/posttopid%28_%3A%29)
only. No global fallback. A PID does not bind an event to a window or
field, prove which process launch still owns it, or confirm delivery.
`IsSecureEventInputEnabled` reports system-wide state. A negative result
cannot certify an editable field. Focus and secure state can change
between checking and handling a queued event. The [Input Probe](input/Controller.swift)
targets its own child process. The earlier [fixture](probe/Windows.swift)
confirmed a key but neither mouse variant in background trials.
The [TextEdit driver](menu/AXDocument.swift) uses Accessibility. None
of these results establish foreground delivery in another app.

**Simulation only.** `make check-foreground` tests the model and input queue.
`make build/QooMacHostForeground` compiles the separate adapter with
`QOO_FOREGROUND`. Only tests supply a driver. There is no live switch,
activation, monitoring or event posting for this mode. Only the tests
supply verified menu and popover windows. Real popup capture, selection
cancellation and delivery remain unproven.
