# Sharing lab

[Open the design proposal](proposal.md) for the reasoning, sources and compositor test plan.

Open [index.html](index.html) from a local checkout in a browser. No server, account, installation or network is needed. The page starts with sample data about a team planning a field day. Reload or choose **Reset** to start over.

**This is an offline simulation.** Everyone at the browser can select every role, including the owner. Use made-up content. All changes live in that page. The controls on the right always belong to the simulated owner, even when the canvas previews another participant. The Mac document is an illustration. Nothing connects to a desktop, captures a window, launches an app or grants real access.

## Try it in a minute

1. As **Jo**, edit the yellow note. Switch to **Bea**. The note disappears and the shared checklist is read-only.
2. Choose **Box only** for the team. Bea sees an unnamed rectangle at the end even if Jo moves the note. Under **Extra access for Bea**, choose **Shown** to reveal the text, then **May use** to edit it. **Kai** still sees the box.
3. As **Kai**, add a task. Return to **Bea** and see the change. Choose **My desk** to get a separate checklist. Each person has their own.
4. Enable **Team can rearrange**. Bea can move a window earlier while the checklist stays read-only. Turn off **Mac shares this window** and the sample document disappears for everyone. Jo sees a message that sharing stopped.
5. Choose **Pip**. The agent gets just the shared checklist. **Queue edit**, turn off **Pip can edit the list**, then **Apply edit**. The stale edit is refused. Re-enabling access before applying also leaves the old edit invalid.
6. **Reset**, queue another edit, then change Jo’s private note. Applying the queued edit still works. Try changing the shared checklist instead and the pending edit is refused.

**Try overlapping permissions.** Preview Bea and choose **Shown** for the team and **May use** for Bea. Change Bea’s extra access to **None**. She can still read the note through the team setting. Choose **Box only** for the team to remove the remaining read permission. The [native window rules](proposal.md#how-native-window-loans-fit) describe how overlapping permissions apply to agent loans.

**Try removing a guest.** Give Bea **May use**, then turn **Bea is on the team** off and back on. Her extra access stays at **None**. Jo must grant it again.

## Run the checks

From the repository root with a recent Node.js, run the following commands. No npm packages are required.

```sh
node --test collaboration/model.test.js
node collaboration/bundle.js > /tmp/qoo-sharing-lab.html
```

The second command produces a single file that can be opened offline. The test suite checks 192 combinations of team visibility, Bea's membership and individual access, and the four remaining switches. It also checks identity, scope, source approval, revocation, expiry and queued work.

[model.js](model.js) contains decisions, sample state and mutations. [demo.js](demo.js) draws the participant canvas from a filtered snapshot and renders owner controls independently. The tests use the same model. The demo has no production authorization boundary, shared database, transport, authentication, real agent or multi-device sync.

## One address for multiple devices

[Compare three ways to sign in](sign-in.md), including what guests need and what happens when a device is lost.

The [loopback experiment](door/README.md) exercises separate pictures for two devices and withdrawal while a picture or sample note edit is pending. It runs independently of the offline page and uses only synthetic sessions.

## Reusing the scenarios

[scenarios.json](scenarios.json) describes ten examples for a future compositor test without requiring the JavaScript implementation. Each starts from the initial studio, applies the owner settings, then asks for one session's view. Compare the visible objects in order. Each row names the object and its strongest content right, optionally followed by the right to move it. A placeholder has a null target. A null result means the space itself is unavailable. The test runner checks these examples against the live model.
