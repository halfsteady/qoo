# Qoo screen chooser

Serve `index.html` at the gateway root with `page.css` and `page.js` beside it. These are the only three page files needed at runtime. Use the JavaScript module MIME type for the script and for the gateway's local [noVNC RFB module](https://novnc.com/noVNC/docs/API.html) at `/novnc/core/rfb.js`. The module must accept an existing WebSocket as its second argument. There is no build step or external asset fetch.

The page refreshes `GET /api/here` every five seconds while the chooser is visible. Each row in `people` can display a name, six-digit hex pointer colour, admin and agent badges, and an optional desktop. A failed refresh clears the list. The display name and appearance preference use local storage when available.

**Open my screen** sends a name and the opening viewport dimensions in CSS pixels. The form normalizes names to NFC, collapses repeated spaces and removes leading and trailing spaces. It checks the gateway's 39-byte UTF-8 limit and reserved characters as you type.

When the name appears in the participant list, the page warns that it is in use. If it matches the last personal screen successfully connected in this browser, the page shows a quiet reminder instead. Refused attempts and visits to the main screen leave that record alone. Both messages are advisory. Shared browsers, names and stale lists cannot establish who is connected.

**Join the main screen** uses only `screen=main`. It appears when a successful presence reply allows it. Older gateways omit `main` and keep the option available. A reply with `"main": false` hides the option.

Each attempt opens one same-origin `/ws` WebSocket with the binary subprotocol. After noVNC connects, an own screen sends a text message such as `size 960x640` on that socket 300 ms after the last viewport change. The main screen only scales locally. Binary data stays with noVNC. There is no browser clipboard integration. A refusal or a 20-second connection timeout removes the viewer. Reconnection requires a click.

Names are unverified and appear in the own-screen request URL. The gateway can associate multiple viewers with the same named screen. They share its resolution, so a resize on one device affects the others. Use only with trusted participants. The gateway controls admission and must validate requests independently of the form.

## Optional browser check

With Node.js, Playwright Core (tested with 1.66.1) and Chromium available, run from the repository root. Set `CHROME` to the browser executable if it is outside Playwright's browser cache.

```sh
node collaboration/door/page/tests/page.cjs
```

The test intercepts requests in the browser and supplies sample people, a fake RFB module and simulated WebSockets. It opens no server and uses no credentials or live screens. Set `QOO_PREVIEW` to an existing directory to save sample layout screenshots. Check the gateway's packaged noVNC module, real connection and touch behavior separately.
