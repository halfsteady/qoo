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

Use **Already Enabled?** for help after a failed check. **Show in Finder**
points to the running copy. For example, the screen row and help explain
what to check.

> This copy can’t use Screen Recording. Quit and reopen Qoo, then Recheck.
> If Settings already shows On, check the copy with Show in Finder.

The guide opens help automatically and adds “Qoo has changed since this
access last worked” only with evidence for that particular access. The
[local baseline](menu/BuildAccess.swift) is one
[code hash](https://developer.apple.com/documentation/security/kseccodeinfounique)
and a byte recording which checks passed in that build and which
worked in an earlier build but still need attention. For a verified
Developer ID Application signature it also stores a local fingerprint
of the signing identifier and team reported by macOS. Confirming a share
keeps these reminders across restarts. Each successful check clears its
own reminder. There is no comparison on the first tracked launch or
when the running hash is unavailable.

A changed build displays a Keychain reminder before the first confirmed
paired share unless both builds have matching verified fingerprints.
An older baseline without a fingerprint still triggers the reminder on
a change. macOS can still ask for access in all cases. App sharing always
requires its usual confirmation.

For apps the reminder appears in the existing confirmation. For one window
it appears before connecting. While a reminder is pending, the previous
baseline stays in place until confirmation. Cancelling keeps the reminder
pending. Access successes in the meantime are kept in memory and can be
lost on quit. Updates with matching fingerprints and SSH-only builds record
the new baseline immediately.

If the saved credential cannot be read, **Try Again** uses the ordinary
sharing flow, including confirmation for apps. A local read failure alone
never deletes the pairing or resets grants.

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
