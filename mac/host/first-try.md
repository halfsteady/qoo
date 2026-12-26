# Five minutes with one Mac window

On the Mac, visit your HTTPS qoo site (example `https://qoo.example:6082`)
as the Tailscale owner. Look for **Connect a Mac**. If it’s missing,
wait for the [server trial with --macs](../README.md#connecting-a-mac-from-the-browsers-page-a-trial).
Use a private qoo desktop. Anyone on it can see the window.

**Install.** Quit Qoo Mac Host from the Qoo menu. From the root of a clean
qoo checkout on `main`, run

```sh
git pull --ff-only && make -C mac/host install
```

Check the last line for **Installed Qoo Mac Host (pairing and SSH)**.
On replacement, look for **Previous copy saved** too. SSH setup and the app
list stay in place. Rebuilding can affect existing macOS grants. Leave
permissions alone. This view-only check needs neither Accessibility nor
general Screen Recording access.

1. Open `~/Applications/Qoo Mac Host.app`. If the first line says **SSH on
   launch**, choose **Stop Sharing**. This keeps your launch choice.
   If you see **Paired** and the correct site, skip to step 3. Use
   **Another Site** to change it. If you have several pairings, choose
   the right address from **Saved Sites**.
2. For a new pairing, choose **Connect a Mac → Copy** in the browser.
   Under **Connect to qoo**, use **Paste** or ⌘V, then **Review Site**.
   Check the address and Mac name. Choose **Get Pairing Code**.
   In the browser that opens, **Approve** within two minutes only if
   the site, name and six digits match. Otherwise cancel.
3. Create a blank, unsaved TextEdit document. In the Qoo window, check
   the paired address and note the short Mac ID. Click **Choose…** beside
   **One window**. Look for **Waiting** in the window.
   In qoo, open **Apps → Mac windows** matching the name and short ID.
   Now choose only the blank document in the Mac picker. The typing
   switch stays visible and off for this kind of share.
4. Type `hello` on the Mac and resize the document. Check that qoo follows
   both changes. Choose **Qoo → Stop Sharing** on the Mac. Expect **Not sharing**
   and the remote window to disappear. Discard the document.

**If stuck**, run `python3 mac/host/first_try.py` before reopening the app.
Paste only the `Qoo trial:` line. It contains fixed steps like
`launch > review > requesting`. Keep the raw log and codes private.

**Go back.** To revoke access, choose **Remove** on the site. If the
pairing still appears in the app, use **Forget… → Forget on This Mac**.
Quit the host, run `make -C mac/host PAIRING=0 install` and reopen for SSH only.
