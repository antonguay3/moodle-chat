# Moodle Cookie Relay — Firefox Extension

Automatically sends your MoodleSession cookie to the local groupchat tool.
No manual copy-pasting, no passwords stored anywhere.

## How it works

1. You log into Moodle normally in Firefox.
2. The extension detects the `MoodleSession` cookie.
3. It POSTs the cookie to `http://127.0.0.1:9847/cookie` (the local server).
4. The groupchat tool reads it from `session.json` and uses it.

When the cookie expires or changes, the extension sends the new one automatically.

## Install (each Firefox session — takes 5 seconds)

1. Open Firefox → type `about:debugging#/runtime/this-firefox` in the address bar
2. Click **"Load Temporary Add-on..."** (top-right button)
3. Navigate to this folder and select **`manifest.json`**
   - If files don't show, change the file filter to "All Files" or "*.*"
4. Done! The extension icon appears in the toolbar.

The extension is temporary — it uninstalls when you close Firefox. Just reload
it next time you open Firefox (same steps, 5 seconds).

**Toolbar icon status:**
- Green ✓ = cookie sent successfully
- Orange ! = server returned error  
- Grey … = local server not running yet (start the chat tool first)

## Files

- `manifest.json` — extension metadata and permissions
- `background.js` — monitors cookies, sends to local server
- `icon.png` — toolbar icon
