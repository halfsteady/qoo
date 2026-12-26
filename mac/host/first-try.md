# Five minutes with one Mac window

On the Mac, visit your HTTPS qoo site (example `https://qoo.example:6082`)
as the Tailscale owner. Look for **Connect a Mac**. If it’s missing,
wait for the [server trial with --macs](../README.md#connecting-a-mac-from-the-browsers-page-a-trial).
Use a private qoo desktop. Anyone on it can see the window.

**Install.** Quit Qoo Mac Host from the Qoo menu. From the root of a clean
qoo checkout tracking the `own-secure-door` branch containing this guide, run

```sh
git pull --ff-only && make -C mac/host PAIRING=1 install
```

Look for **Previous copy saved** and **Installed**. SSH setup and the app
list stay in place. Rebuilding can affect existing macOS grants. Leave
permissions alone. This view-only check needs neither Accessibility nor
general Screen Recording access.

1. Open `~/Applications/Qoo Mac Host.app`. Expect **Pair with qoo**.
   If Share on Launch starts SSH sharing, close any Permissions
   window, then choose **Qoo → Stop Sharing** and
   **Qoo → Pair or Share via qoo…**. This keeps your launch choice.
2. In the browser choose **Connect a Mac → Copy**. Paste the address
   into **Pair with qoo** and choose **Review Site**. Check or edit
   the Mac name. Choose **Get Pairing Code**. In the browser that opens,
   **Approve** within two minutes only if the site, name and six digits
   match. Otherwise cancel. Expect **Paired**. A saved pairing skips the code.
3. Create a blank, unsaved TextEdit document. In **Paired**, choose
   **Share One Window…**. The Qoo menu should say **Waiting**.
   In qoo, open **Apps → Mac windows** matching the name and short ID.
   Now choose only the blank document in the Mac picker.
4. Type `hello` on the Mac and resize the document. Check that qoo follows
   both changes. Choose **Qoo → Stop Sharing** on the Mac. Expect **Not sharing**
   and the remote window to disappear. Discard the document.

**If stuck**, run `python3 mac/host/first_try.py` before reopening the app.
Paste only the `Qoo trial:` line. It contains fixed steps like
`launch > review > requesting`. Keep the raw log and codes private.

**Go back.** Pairing stays saved unless you choose **Remove** on the site
and review the site again in the app to **Forget… → Forget on This Mac**.
Quit the host, run `make -C mac/host PAIRING=0 install` and reopen for SSH only.
