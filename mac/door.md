# Qoo Mac Host through the door, v1

This is the contract for the Mac app. Both sides are there. The host has it unless it is
built with `PAIRING=0`. A first real Mac has been paired and has shown windows this way;
the rest has been tried with pretend ones.
Use the owner's qoo address including its port. Both Mac and browser must
reach the same qoo-gate signed in as the machine owner. The gate supplies
identity on every connection. Never send a browser cookie or follow redirects
with a credential. Require an authenticated, encrypted connection. For HTTPS
use WSS with normal certificate validation. The door itself serves HTTP; with
`--secure`, qoo-gate in front of it answers TLS at the same port, with a public
certificate for this machine's full name on the tailnet.
Use WS only on a verified private encrypted route or in isolated loopback tests.

Use an outbound WebSocket GET, version 13, with the standard Host, Upgrade,
Connection and fresh Sec-WebSocket-Key headers. Offer and require
`Sec-WebSocket-Protocol: qoo-mac-v1`. Omit Origin and query
parameters. Do not negotiate extensions: a system client may offer them, and the
door ignores that offer. Allow 10 seconds for the HTTP handshake. Mask client
frames.

## Pair once

1. Open `/mac/pair` with `Qoo-Mac-Name: BASE64`. Encode a trimmed display
   name of 1–64 printable characters as UTF-8, then standard padded Base64.
2. Read a text message such as
   `{"id":"0123456789abcdef12345678","code":"012345"}`. Display all six
   digits. Open `/mac` on the same site in the system browser. Ask the owner
   to compare both codes and approve there. Send no application data.
   Close to cancel. Only one request can wait, for up to 120 seconds.
3. On approval read a second text message with the same `id` (24 lowercase
   hex digits) and a `credential` (64 lowercase hex digits), then close.
   Save the pair in Keychain under the exact origin. Never log the credential
   or put it in a URL. The final six ID characters also appear in Apps.
   Close 1008 means denied or expired. A restart ends pending requests.
   If the response was lost, remove any orphan entry and pair again.

## Connect and reconnect

Open `/mac/v1` with `Qoo-Mac-ID: ID` and `Authorization: Bearer CREDENTIAL`.
Add `Qoo-Mac-App: TREE TIME` if the app knows what it was built from: the git tree
of `mac/host` (40 lowercase hex digits) and when that changed last (seconds, 1–12
digits). The door answers with the same of the app that it hands out, if there is
one. Another tree with a later time means that a newer app is to be had at `/mac`.
That is for a hint and nothing else: never fetch or open anything by itself.
Answer WebSocket pings even while waiting for a viewer. The door pings every
20 seconds and checks for 65 seconds of silence at those intervals. Wait for
the viewer's hello. Use the existing host wire unchanged in binary messages
of at most 65,536 bytes each. Records may cross messages. Start a fresh wire
session on each connection. Apply back pressure. A blocked write gets 20 seconds.

Keep both whole-app and single-window sharing and the local input switch.
Keep the SSH host's existing selection grace period across short breaks.
Say BYE and then close with 1000 when sharing ends on purpose: Stop, Quit, lock or
sleep. If the BYE is missing the door adds one, where a record has just ended.
Anything else counts as a broken line, whose windows stay in grey for a while.
After Stop, lock or removal require a fresh selection. On close 4001 forget
the credential and stop. On HTTP 403 stop and check owner sign-in and pairing.
A close with 1000 says that the viewer left of its own accord. 1011 says that the
line went quiet or stopped taking what is sent: treat it as a disconnect.
On disconnect or 503 retry with jitter, backing off from 1 to 30 seconds.
A Mac that connects again takes the place of its own older connection, which
closes with 4002: do not reconnect that one. 409 answers a pairing request when
another Mac is waiting or the list is full. 429 means wait at least a minute.
The door permits eight Macs. Per minute it accepts six pairing attempts
and reports up to twelve failed device checks before returning 429. Never start a new pairing without a user action.
