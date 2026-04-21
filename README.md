# TextCounter

macOS menubar app that shows live word and character counts for whatever
text is currently selected in the frontmost window.

- Reads selection via the Accessibility API (works for native Cocoa text views).
- Walks the browser's AX tree for web content selections — Safari, Chrome,
  Brave, Edge, Arc, Vivaldi, Chromium. No browser-side setting required,
  no Automation permission.
- Single macOS permission: Accessibility.
- Title format: `📝 <words>/<chars>`, or `📝 ⚠` when Accessibility is off.

## Setup

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
./venv/bin/python3 textcounter.py
```

First run will prompt for Accessibility permission (or use the menu's
"Grant Accessibility…" item to open the prompt on demand). In dev mode
the permission is granted to the terminal (or Python) that launched the
script; in a packaged build it's granted to `TextCounter.app` directly.

## Build a .app bundle

```bash
./venv/bin/python3 setup.py py2app
open dist/TextCounter.app
```

## Word-count rules

- Whitespace and most punctuation split (`/ ; : | ! ? .` etc.).
- `.` and `,` only split **between letters**, not between digits —
  `4.6` is 1 word, `1,000,000` is 1 word, `iOS17.2` is 1 word, but
  `hello.world` is 2 and `one,two` is 2.
- Apostrophes and hyphens stay inside words — `don't` is 1, `self-contained`
  is 1.

## Menu items

- **Selection mode** / **Clipboard mode** — toggle what TextCounter watches.
- **Count now** — re-read immediately and show a notification with a preview.
- **Copy result** — writes `"N words, M characters"` to the clipboard.
- **Grant Accessibility…** — opens the macOS prompt if permission is missing.
