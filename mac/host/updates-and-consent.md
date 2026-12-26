# Updating Qoo Mac Host and reconnecting

Design notes for review. Nothing here changes input consent or system settings.

## After an update on macOS 27.2

A changed ad hoc build can lose access even at the same path with the
same bundle ID. Its code identity is tied to that version. Reinstalling
identical code need not cause a prompt. See Apple’s
[code signing requirements](https://developer.apple.com/documentation/technotes/tn3127-inside-code-signing-requirements/).
[Keychain may ask again](https://support.apple.com/guide/keychain-access/if-a-trusted-app-asks-for-keychain-access-kyca1331/mac)
when a changed app requests an item. This is separate from Screen &
System Audio Recording and Device Control and Data Access. Apple describes
[the split into two control settings](https://developer.apple.com/news/?id=oqng0zjk)
starting in 27.3 beta 2. The exact prompt sequence on 27.2 is unverified.

[Access checks](menu/Permissions.swift) report what this process can use.
They cannot date a grant, identify the copy in Settings or explain a
denial. [Site discovery](pairing/LocalPairs.swift) asks for attributes.
The host requests the secret only on an explicit paired share. Finding a
saved site does not prove that the secret can be read.

Suggested wording beside a failed access check, with the affected row named
and **Show in Finder** pointing to the running copy.

> This copy can’t use Screen Recording. Quit and reopen Qoo, then Recheck.
> If Settings already shows On, check the copy with Show in Finder.

Only add “Qoo has changed since this access last worked” if a prior successful
check for that permission and a different build can both be established.
No such history is collected today. Avoid inferring cause from a version number.

Before a paired share after an update, show the selected site and “macOS may
ask Qoo Mac Host to use this saved pairing. Check the app and site before
allowing access.” If reading fails, keep the saved site and offer a retry.
A local read failure alone is no reason to delete a pairing or reset grants.

## Remembering typing during a paired share

**Proposal only.** Keep consent off for each new viewer by default.
An optional local choice could read “Remember for reconnects until I stop
sharing.” Show the site, short Mac ID, TextEdit scope, audience and a
**Forget permission** action under **Typing and clicking**, including
while waiting. Explain that all eligible shared TextEdit documents are
in scope, including new ones.

Keep the decision in memory for this login and share only. Match the exact
HTTPS origin, full paired Mac ID, enabled app list (bundle ID, path and
signing requirement) and TextEdit-only scope. Exclude the picker, SSH,
automatic launch and foreground control. On disconnect stop input, clear
queued actions and release all holds. Recheck every condition before a
reconnect. Discard consent on switch-off, Stop, quit or update, lock,
sleep, user change, changed apps or identity, lost access, changing sites,
Forget, server refusal or revocation, or any uncertain match.

The [paired ID](../door.md) identifies this Mac. Another viewer or an agent
on the same desktop could inherit the permission. If the intended audience
is one particular viewer, retain per-connection consent until qoo can
authenticate that viewer across connections. A reported name cannot do so.
