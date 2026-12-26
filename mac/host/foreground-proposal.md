# Use this Mac while nobody is at it

**Proposal only.** Leave real input disabled. A browser, Outlook, Claude,
ChatGPT, VS Code and WhatsApp each need separate owner approval and
testing. No app has passed this check.

> **Use this Mac while nobody is at it** · Off
>
> This viewer and its agents can bring the chosen window to the front,
> move the pointer, click and type on this Mac. Anyone here can see the
> changes. Use the mouse or keyboard to take over.

**Who can enable it.** Only someone at the Mac, for one connected viewer,
one checked app and one visible window. Pairing and SSH grant no control.
Keep **Share One Window…** in the
[system picker](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpicker)
view only. Require app sharing with Screen Recording, Accessibility for
the target and verified local activity monitoring, including
[Input Monitoring](https://support.apple.com/guide/mac-help/mchl4cedafb6/mac)
where needed. Never escalate from background TextEdit input automatically.
No saved switch, including with Share on Launch.

**Waiting.** Show **Qoo · Waiting for idle** with **Stop** always available.
Count 60 continuous quiet seconds after consent, then require a fresh
viewer request. Discard early requests. The
[Quartz idle clock](https://developer.apple.com/documentation/coregraphics/cgeventsource/secondssincelasteventype%28_%3Aeventtype%3A%29)
cannot tell whether someone is watching. Require activity coverage both
inside Qoo and in other apps. Keep no key values or pointer history.

**Qoo · Checking window.** The app must come forward on the current Space.
[Activation](https://developer.apple.com/documentation/appkit/nsrunningapplication/activate%28from%3Aoptions%3A%29)
is a request. Discard the initiating action. Verify the same app launch,
[focused window](https://developer.apple.com/documentation/applicationservices/kaxfocusedwindowattribute),
control and fresh geometry before accepting any new action. Show
**Qoo · In use**. Never wake, unlock, switch Spaces, type into secure
fields, handle permission dialogs or act through overlays. Stop on
missing evidence, unknown controls, secure input, focus change, a dark
display, Space change, sleep, lock, user switch, lost monitoring,
permission loss or disconnect. Exclude cross-window drags and helper
processes. A menu or popup ends the turn. Never guess its
parent from proximity or a matching name.

**Someone returns.** The first observed local or ambiguous key, pointer,
button, scroll or trackpad activity cancels every phase. Stop accepting
actions in that same step, discard pending work, clear simulated holds
and tell the viewer “Input stopped because someone is using the Mac.”
Never suppress local input, replay work or resume without local consent.
[Global monitors](https://developer.apple.com/documentation/appkit/nsevent/addglobalmonitorforevents%28matching%3Ahandler%3A%29)
are asynchronous. There is no guaranteed cutoff in milliseconds. A focus
change or password prompt can race delivery. A button release could
complete a drag in the wrong window. These are blockers for live input.

**Finishing.** Leave the pointer alone. Only on a clean viewer finish,
if locally requested, consider restoring the exact previous window once
while the target still has focus, both windows remain verified on the
same desktop and nothing is held. Never restore after takeover or Stop.
Document edits, sent messages and window changes remain.

**Simulation.** `make check-foreground` uses invented observations only.
Retain exclusive holds and one contention notice per episode. A future
viewer should get one RESULT per sequence (1 denied, 2 stale geometry,
4 dropped), without names, key values or typed text.
