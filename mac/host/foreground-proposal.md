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
sources. The [viewer](../viewer/input.c)
forwards pointer and keyboard actors separately (person 1, agent 2,
unknown 0). The test double requires a known person and cursor. Before
a live trial, verify the source of that attribution. A person flag alone
cannot establish continuity across reconnects.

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

## What the simulated apps need

The [workflow tests](tests/ForegroundWorkflowTests.swift) send synthetic
viewer messages through the queue to a fake foreground port. They test
routing and refusal. They have no way to prove an app actually acted.

| Example | What the double accepts | Where it stops |
| --- | --- | --- |
| Browser | ⌘L changes the focused field. A fresh click permits committed text. | Discard input intended for the previous field. Return cannot navigate. |
| Mail draft | ⌘A selects once. Key-up has no second effect. | No recipient changes, sending, opening files or falling through to a browser command. |
| Editor | ⌘F changes the field. After another click, insert complete Unicode strings. | Refuse repeated commands, uncertain writes and edits during composition. |
| Menu | A click on a verified child of the same app launch and parent. | An unrelated process claiming that parent gets no click and cannot take focus. |
| File chooser | Leave the choice to the local user. | Drop the turn and require another click after the panel closes. |

For ⌘F and ⌘L the model uses the [viewer’s letter](../README.md)
even if the physical code disagrees. It declines to infer these commands
from a missing letter. No system shortcuts, clipboard or modifier events
are generated. A changed field and a failed write both require fresh focus
evidence. The double supplies that evidence. Detecting it in apps remains
open.

The test compares UTF-8 bytes for composed and decomposed accents, Japanese,
Arabic and a joined emoji. It accepts a completed string on each key down,
including repeats. Key-up contributes nothing. The wire carries the finished
text. An active [marked range](https://developer.apple.com/documentation/appkit/nstextinputclient/markedrange%28%29)
in the target is separate state. Candidate selection, replacement ranges,
layout changes and bidirectional caret placement remain untested.
Apple documents that [Open panels](https://developer.apple.com/documentation/AppKit/NSOpenPanel)
run in a separate process. Never infer permission to choose a file from
the owning app’s sharing switch.

## What Probe 6 must answer first

1. In both AppKit and SwiftUI, does each example take its turn in front
   while the other example stays quiet? Record any stop or focus loss.
2. Does each click, double click, right click, scroll and drag have both
   the expected tagged input and the intended editor effect?
3. Do the letter and ⌘A affect only the intended editor, exactly as the
   fixture expects? Require all 28 confirmations. A stopped run or a
   missing observation leaves delivery unresolved.

See the [supervised instructions](front-test.md). Even a pass leaves real
app controls, menu item selection, command routing, input methods, file
panels and focus races for separate evidence.
