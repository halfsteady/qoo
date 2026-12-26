# Use this Mac while nobody is at it

**Proposal for review. Off by default.** The simulation runs only under
`make check-foreground`. It has no Mac input or window APIs. Background
TextEdit editing stays separate. Unsupported input never switches modes.

## A local choice

The owner would select one checked app and one window for the current
viewer, review that the viewer and its agents could move the pointer and
take focus, then turn on the switch locally. The menu bar would always
show **Qoo · Waiting for idle** or **Qoo · In use** and offer **Stop**.
The trial uses 60 seconds of simulated inactivity. A viewer cannot start it,
restart it, or change the target. Never remember it across a disconnect,
Stop, sleep, lock, account change, permission loss, app restart or reboot.

## Conditions for a turn

Require positive evidence of the active unlocked login, an awake display,
current permissions, a verified app launch, one visible shared window,
fresh geometry, no local activity, and no secure input, password field,
system prompt or unexpected overlay. Missing evidence means stop. An
[activation request](https://developer.apple.com/documentation/appkit/nsrunningapplication/activate(from:options:))
can fail or raise a different window. After a request, wait for verified
focus. Discard the original action. Immediately before each new action,
check the target again. Never forward the action to a different window.

The first local interaction ends the turn, cancels pending work and
clears the simulated holds. Never replay work after the owner returns.
Reject another actor while keys or buttons are held. Under the existing
wire return RESULT 1 for denied, 2 for stale geometry, 4 for dropped
pending work, exactly once per sequence. Send one NOTICE per contention
episode saying “Someone else is using this window.” On takeover, return
to view only and send “Input stopped because someone is using the Mac.”
No actor names, key values or typed text in notices.

## Limits before any live trial

The [Quartz elapsed-time API](https://developer.apple.com/documentation/coregraphics/cgeventsource/secondssincelasteventtype%28_%3Aeventtype%3A%29)
alone cannot prove the owner is absent. Sampling leaves a race with
a local action, a focus change or a password prompt. A foreground check
and event delivery are separate operations. Releasing a button in the
wrong window could complete a drag there. Before any live implementation
we need evidence of physical takeover, reliable protection of sensitive
controls and safe release of only this viewer’s holds. Until then, keep
real event delivery disabled. Never block or suppress local input.

Menus and pop-ups need a separately captured surface, verified owner
and unambiguous parent, position, stacking and lifetime. Suspend parent
input while one is present. Do not infer ownership from proximity or
a matching name. System dialogs, helper processes, cross-window drags,
unidentified overlays and hidden targets stay out of scope.
