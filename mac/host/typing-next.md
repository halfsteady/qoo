# Typing beyond TextEdit

Proposal only. Keep the current host limited to TextEdit. Try an unlocked
local Notes body first, then a Mail draft, then an offline Safari fixture.
The order can change with user priorities. No results for these apps yet.

## What the API tells us

- A role such as [AXTextField](https://developer.apple.com/documentation/applicationservices/kaxtextfieldrole)
  or AXTextArea identifies a candidate. A
  [secure text field](https://developer.apple.com/documentation/applicationservices/kaxsecuretextfieldsubrole)
  must be excluded before reading selection, length or contents.
- The macOS SDK's `AXAttributeConstants.h` describes
  [selected text](https://developer.apple.com/documentation/applicationservices/kaxselectedtextattribute)
  as read-only and its [range](https://developer.apple.com/documentation/applicationservices/kaxselectedtextrangeattribute)
  as writable. AppKit also defines a [selected text setter](https://developer.apple.com/documentation/appkit/nsaccessibilityprotocol/setaccessibilityselectedtext(_:)).
  Never infer support from a role. Ask
  [AXUIElementIsAttributeSettable](https://developer.apple.com/documentation/applicationservices/1459972-axuielementisattributesettable)
  for both attributes on the exact element and require two successful yes answers.
- Only a supervised trial can confirm background focus, replacement at
  the caret, preservation of formatting and whether the app actually
  records an edit. A [write](https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue)
  can fail or time out. Never retry an uncertain write.

## First implementation boundary

Offer **Allow typing in…** only for checked, shared apps with a connected
viewer. Show each app name and bundle ID, start each switch off and make
the scope explicit. For the first trial, approve just the current window
and focused editor. Clear approval on changed focus, window, process,
app selection, trust, viewer disconnect, Stop, lock, sleep or quit.
Keep startup sharing view-only. Do not enable clicks, scrolling or shortcuts
with this option.

Use a separate insertion path. The TextEdit path can change the main
window and assumes multiline text. Require the original background app,
verified process, unique visible window, matching main and focused windows,
and the same enabled focused editor belonging to that window. Refuse
sheets, unknown or secure controls, ambiguous security metadata, browser
chrome, cross-process hits and generic web areas. Do not inspect the
contents of rejected fields. A role alone cannot identify a safe web form.

Require a valid character count and a single in-bounds, collapsed selection.
Reject conflicting or multiple ranges. Recheck identity, focus, consent
and range immediately before one plain insertion. Reject control characters,
including embedded newlines and tabs. No AXValue replacement, clipboard,
key posting, submission or focus changes. Stop on uncertain readback.
Log only reason codes and timings.

## Smallest supervised trials

Use a disposable account or profile with no personal windows. Run one trial
at a time. Locally place the caret between two marker letters, switch to
another app on the same desktop and run a read-only eligibility check first.
If all checks pass and local approval is given, insert one harmless letter
once. Confirm the exact location, unchanged local foreground and no edit
elsewhere. Revoke approval and discard the fixture.

| Candidate | Fixture and extra check |
| --- | --- |
| Notes | One unlocked disposable local note. Check body focus survives switching apps, the marker changes in the body only and formatting is intact. Skip if only synced or locked notes are available. |
| Mail | One unsent plain-text draft in an offline test account, with no recipients. Check the body separately from the subject. No Return, Send or recipient edits. |
| Safari | Offline static test page without scripts or submission, with a text field, textarea and empty password field. Check process and window ownership for each ordinary control. Require refusal for the password field and any web area without an exact eligible editor. Skip if the page cannot be distinguished from browser chrome. |
