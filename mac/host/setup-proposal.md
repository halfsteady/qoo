# From the qoo page to one Mac window

**Proposal for macOS 27.2.1.** Start with a free local build and one
view-only window. Today pairing is opt-in and saves an identity. Sharing
still uses SSH. The flow below needs HTTPS and a future viewer connection
through the door. It has not been tried on a live Mac.

## First visit

1. **Get Qoo Mac Host.** On the Mac, open the full HTTPS address on port
   6082 as the Tailscale owner. Link to a reviewed source revision and offer
   **Copy site address** with just the HTTPS origin. Skip installation for
   an existing compatible host.
2. **Install once.** From that checkout, quit any running host and run
   `make -C mac/host PAIRING=1 install`. If missing, install matching
   [Command Line Tools](https://developer.apple.com/documentation/xcode/installing-the-command-line-tools)
   first. This needs Swift 6, make and Python 3. The local build signs ad hoc
   and installs without launching. Open `~/Applications/Qoo Mac Host.app`.
3. **Pair.** Put pairing first in the setup window. Today, dismiss the
   permission guide and choose **Qoo → More → Pair with qoo…**. Paste the
   address, review the site and editable Mac name, then get the code. The
   browser opens the same site. Approve only matching names and six digits
   within two minutes. Save to local Keychain. Show **Paired** separately
   from **Sharing**. No LAN discovery is needed. Apple excludes
   [VPN interfaces](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy)
   from its local network definition.
4. **Share One Window.** Offer this button immediately after pairing.
   Have qoo connect the viewer on that explicit action. Choose a window
   in the [Mac picker](https://developer.apple.com/videos/play/wwdc2023/10053/?time=344).
   Its selection grants session access. Show the window in qoo and
   **Stop Sharing** on the Mac. Skip both privacy lists for this path.

## Only for wider access

For multiple windows, add apps, review all current and future windows
covered, and confirm **Start App Sharing**. To see their windows, enable the
installed host under **Privacy & Security → [Screen & System Audio Recording](https://support.apple.com/guide/mac-help/mchld6aa7d23/27/mac/27)**.
Recheck and reopen if needed. Only optional TextEdit input needs **Device
Control and Data Access** on 27.2.1 and a separate local switch per viewer.
[Apple changes the controls in 27.3](https://developer.apple.com/news/?id=oqng0zjk).

## What installation can lose

- **Free local updates.** Ad hoc [identity can change](https://developer.apple.com/forums/thread/751658).
  Recheck grants. Frequent builders can try a consistent Apple Development
  identity via Xcode’s [Personal Team](https://developer.apple.com/help/account/basics/about-your-developer-account)
  and `SIGN_IDENTITY`. Its seven-day provisioning profile limit does
  [not imply a weekly rebuild](https://developer.apple.com/documentation/technotes/tn3125-inside-code-signing-provisioning-profiles)
  for this Mac target, which requests no restricted entitlements. This
  cannot guarantee retained grants or provide Developer ID distribution.
- **Free download.** Saves the build but can trigger a block. For an
  independently verified, trusted copy only, [Apple’s macOS 27 guide](https://support.apple.com/guide/mac-help/mh40617/27/mac/27)
  describes a per-app exception after attempted launch under **Privacy &
  Security → Security → Open → Open Anyway**, then login password, within
  about an hour. Avoid making this the default.
- **Paid distribution.** [US$99/year](https://developer.apple.com/programs/whats-included/)
  lets the publisher [sign with Developer ID and notarize](https://developer.apple.com/help/account/certificates/create-developer-id-certificates/).
  This normally removes the build and exception steps. A first-open
  [confirmation](https://support.apple.com/en-us/102445) can remain. Pairing and sharing consent stay.

Exact prompts on 27.2.1, including any Keychain prompts after updates,
still need a supervised check.
