# One foreground check with Qoo Input Probe 6

Use this only for a planned Mac test. This is separate from sharing a
window in qoo. It sends real input to two disposable examples that come
to the front. No viewer, real documents or other target apps are needed.

1. Use a disposable desktop with at least 836 × 480 points free on the
   main display. Quit any earlier Qoo Input Probe. From a checkout with
   this guide, `make -C mac/host input-app` builds
   `mac/host/build/Qoo Input Probe.app`. Use the same copy throughout.
2. For this test only, allow **Qoo Input Probe** temporary Accessibility
   access (Device Control and Data Access on some versions). Quit and
   reopen that copy if necessary. Leave Screen Recording and Input
   Monitoring alone.
3. Choose **Test Foreground** once and let go of the mouse and keyboard.
   Expect Example A, then B, to come forward in turn, first with AppKit
   and then with SwiftUI. The probe tries a click, double click, right
   click, scroll, drag over text, the letter q and ⌘A. A menu can flash
   briefly. Close an example to stop. Allow up to two minutes.
4. When the summary is selected, press ⌘C. Paste just the block beginning
   **Qoo Input Probe 6 · foreground**, including any **Stopped** line.
   Quit and remove the temporary permission, even after a stopped run.

**Reading the result.** Each row checks both a tagged event and an
editor effect. **confirmed** means both were observed. **receivedOnly**
and **effectOnly** mean just one was observed. **unseen** means neither.
**other quiet** means the other example reported no tagged input or
editor change and stayed in the background at the checks. **PASS** needs
all 28 confirmations. A stop or missing observation is inconclusive.
This checks the examples only. It cannot establish delivery to other
apps or guarantee that a focus change cannot race an event.
