# How should people join Qoo?

**Start with an existing account** if the first guests already use the same provider. Keep the pilot invite-only and read-only. If guests only need a supervised look, start with short visits instead.

## What it would feel like

Invite a teammate to the studio. They open one address on their laptop and phone. The laptop shows the whole desk while the phone zooms in on a checklist. Withdraw the checklist and it should disappear from both devices.

| Choice | What you do as host | What a guest does | If they lose a device |
|---|---|---|---|
| **Existing account** · recommended | Choose one sign-in provider, register Qoo once and approve the account requesting the invitation. | Sign in with that provider and accept the invitation. The same account returns to the same Qooer. | End that device's Qoo sessions and secure the account with the provider. Suspend the Qooer until recovery if someone else could sign in again. |
| **Owner-approved visit** · occasional guests | Confirm the visitor and matching code by voice or in person. Approve one view and an end time. Be available for every visit. | Open Qoo and confirm the code with you. No account or personal desktop. | End the visit. A new device requires fresh approval. There is no reusable invitation. |
| **Qoo passkey** · independent accounts | Run enrollment and recovery through a maintained identity service. Set up a second recovery method before inviting anyone. | Accept an invitation and create a passkey. Use the device unlock prompt on return. | End the lost device's sessions. Recover with another trusted sign-in method and remove any compromised credential. A synced passkey can be available on several devices. |

## What we should build first

- **A guest list and a device list.** Show who is watching, which space they can see and when access expires. Offer **End this session**, **End all sessions** and **Suspend account**. Ending a session closes the live stream. Suspension also blocks another sign-in.
- **Separate sign-in from sharing.** Signing in alone grants no shared windows. A returning person gets their private desktop and accepted invitations. Agents need their own time-limited task grants. A Mac owner still decides whether a window can be shared or controlled.
- **A simple recovery path.** Keep local owner access independent of the provider. Never transfer an existing desktop based on a matching name or email. Keep invitations pending until the intended account is confirmed.

The [local prototype](door/README.md) has no sign-in service yet. Before remote use, test revocation from the host menu, device loss and isolation from programs running on the host.

## Design references

[Example provider setup](https://developers.google.com/identity/openid-connect/openid-connect) · [Stable account identity](https://openid.net/specs/openid-connect-core-1_0.html#ClaimStability) · [Passkey recovery](https://fidoalliance.org/passkeys/) · [Multi-device credentials](https://www.w3.org/TR/webauthn-3/#sctn-credential-backup) · [Closing live connections at logout](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html#session-management)
