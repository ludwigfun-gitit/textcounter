#!/usr/bin/env python3
"""
TextCounter — menubar app that shows live word/character counts for
whatever text is currently selected in the frontmost window.

Reads the selection via the macOS Accessibility API (AXUIElement). For
native Cocoa text views the system-wide focused UI element exposes the
selection directly. For web browsers (Safari, Chrome, and every
Chromium derivative) we walk into the frontmost app's AX tree and look
for a WebArea / scroll area that exposes selected text — either via
the simple `AXSelectedText` attribute or via the text-marker-range
pair `AXSelectedTextMarkerRange` + `AXStringForTextMarkerRange`.

Only permission required: Accessibility.
    System Settings → Privacy & Security → Accessibility → TextCounter.

No browser-side setting is needed — we never call `do JavaScript`,
so "Allow JavaScript from Apple Events" is irrelevant.
"""

import re
import subprocess

import rumps
from AppKit import NSWorkspace
from ApplicationServices import (
    AXIsProcessTrustedWithOptions,
    AXUIElementCopyAttributeValue,
    AXUIElementCopyParameterizedAttributeValue,
    AXUIElementCreateApplication,
    AXUIElementCreateSystemWide,
    kAXChildrenAttribute,
    kAXFocusedUIElementAttribute,
    kAXFocusedWindowAttribute,
    kAXRoleAttribute,
    kAXSelectedTextAttribute,
    kAXTrustedCheckOptionPrompt,
)


POLL_INTERVAL_SECONDS = 0.4

# Depth limit when walking a browser's AX tree. 12 is enough to reach
# the web content in Safari, Chrome, Arc — anything deeper would be
# slow and unlikely to contain a WebArea at a reasonable location.
MAX_TREE_DEPTH = 12

# Bundle ids whose AX tree we walk when the system-wide focused element
# doesn't expose a selection. Being in this list just controls whether
# we spend effort walking — we never talk to the app any other way.
BROWSERS: set[str] = {
    'com.apple.Safari',
    'com.apple.SafariTechnologyPreview',
    'com.google.Chrome',
    'com.google.Chrome.canary',
    'com.brave.Browser',
    'com.brave.Browser.beta',
    'com.microsoft.edgemac',
    'com.microsoft.edgemac.Dev',
    'com.vivaldi.Vivaldi',
    'company.thebrowser.Browser',
    'org.chromium.Chromium',
    'org.mozilla.firefox',
}


def is_trusted(prompt: bool = False) -> bool:
    """True iff this process has Accessibility permission."""
    return bool(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: prompt}))


def _ax_get(element, attr: str):
    """Convenience: call AXUIElementCopyAttributeValue, return the value
    or None on any error."""
    err, val = AXUIElementCopyAttributeValue(element, attr, None)
    if err != 0:
        return None
    return val


def _ax_text_from_marker_range(element) -> str | None:
    """If `element` exposes AXSelectedTextMarkerRange, resolve it to a
    string via the AXStringForTextMarkerRange parameterized attribute.
    Returns the string (possibly empty) or None if not available."""
    marker = _ax_get(element, 'AXSelectedTextMarkerRange')
    if marker is None:
        return None
    err, s = AXUIElementCopyParameterizedAttributeValue(
        element, 'AXStringForTextMarkerRange', marker, None
    )
    if err != 0 or s is None:
        return None
    return str(s)


def _ax_selection_on(element) -> str | None:
    """Try both AXSelectedText and the marker-range pair on a single
    element. Returns the first non-empty string found, "" if an empty
    selection was seen, or None when neither attribute is supported."""
    seen_empty = False
    val = _ax_get(element, kAXSelectedTextAttribute)
    if val is not None:
        s = str(val)
        if s:
            return s
        seen_empty = True

    s = _ax_text_from_marker_range(element)
    if s is not None:
        if s:
            return s
        seen_empty = True

    return "" if seen_empty else None


def get_ax_selection_system_wide() -> str | None:
    """Read the selection from the system-wide AX focused element.
    Good path for native Cocoa text views (TextEdit, Notes, Messages,
    iA Writer, Xcode editor, native address bars, most AppKit apps)."""
    system = AXUIElementCreateSystemWide()
    focused = _ax_get(system, kAXFocusedUIElementAttribute)
    if focused is None:
        return None
    return _ax_selection_on(focused)


def _walk_for_selection(element, depth: int) -> str | None:
    """Depth-first search for a descendant element that exposes a
    non-empty selection. Returns the selected text on first hit, or
    None when the entire subtree (within the depth limit) is silent."""
    if depth < 0:
        return None
    # Check this element first.
    sel = _ax_selection_on(element)
    if sel:
        return sel

    children = _ax_get(element, kAXChildrenAttribute)
    if not children:
        return None
    for child in children:
        found = _walk_for_selection(child, depth - 1)
        if found:
            return found
    return None


def get_ax_selection_from_app(pid: int) -> str | None:
    """Walk the AX tree of the app with the given pid, starting at its
    focused window, looking for any descendant that has a non-empty
    selected text. Used as a fallback when the system-wide focused
    element doesn't expose the selection (typical of browser webviews)."""
    app = AXUIElementCreateApplication(pid)

    # Most direct: focused element within the app.
    focused = _ax_get(app, kAXFocusedUIElementAttribute)
    if focused is not None:
        sel = _ax_selection_on(focused)
        if sel:
            return sel
        # The focused element might be a container — walk its subtree.
        sel = _walk_for_selection(focused, MAX_TREE_DEPTH)
        if sel:
            return sel

    # Otherwise walk from the focused window down.
    window = _ax_get(app, kAXFocusedWindowAttribute)
    if window is not None:
        sel = _walk_for_selection(window, MAX_TREE_DEPTH)
        if sel:
            return sel

    return None


def frontmost_app() -> tuple[str | None, int | None]:
    """Return (bundleIdentifier, pid) for the frontmost app, or (None,None)."""
    try:
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None:
            return None, None
        return str(app.bundleIdentifier() or ''), int(app.processIdentifier())
    except Exception:
        return None, None


#  Word-boundary rules:
#   - A word is a run of letters, digits, underscores, apostrophes, or hyphens.
#   - Whitespace and most punctuation (/ ; : | ! ? etc.) always split.
#   - Period and comma DON'T split between digits (so "4.6", "1,000,000",
#     "iOS17.2", "3.14.159" each count as one word), but DO split between
#     letters ("hello.world" → 2, "one,two" → 2).
#   - Apostrophes and hyphens inside a run stay inside the word
#     ("don't" → 1, "self-contained" → 1).
_WORD_RE = re.compile(
    r"[\w'\-]+(?:(?<=\d)[.,](?=\d)[\w'\-]+)*",
    re.UNICODE,
)


def count(text: str) -> tuple[int, int]:
    if not text:
        return 0, 0
    return len(_WORD_RE.findall(text)), len(text)


def read_clipboard() -> str:
    try:
        return subprocess.run(
            ['pbpaste'], capture_output=True, text=True, timeout=1
        ).stdout or ""
    except Exception:
        return ""


class TextCounterApp(rumps.App):
    def __init__(self) -> None:
        super().__init__(name="TextCounter", title="📝 0/0", quit_button="Quit")

        self.current_text = ""
        self.mode = "selection"  # "selection" | "clipboard"
        self._last_rendered: str | None = None

        self.selection_item = rumps.MenuItem(
            "Selection mode", callback=self._set_selection_mode
        )
        self.clipboard_item = rumps.MenuItem(
            "Clipboard mode", callback=self._set_clipboard_mode
        )
        self._refresh_mode_checks()

        self.menu = [
            self.selection_item,
            self.clipboard_item,
            None,
            rumps.MenuItem("Count now", callback=self._count_now),
            rumps.MenuItem("Copy result", callback=self._copy_result),
            None,
            rumps.MenuItem("Grant Accessibility…", callback=self._grant_accessibility),
        ]

        # rumps.Timer fires its callback on the main AppKit thread.
        self._timer = rumps.Timer(self._poll, POLL_INTERVAL_SECONDS)
        self._timer.start()

    # ── Mode toggles ──────────────────────────────────────────────────

    def _refresh_mode_checks(self) -> None:
        self.selection_item.state = self.mode == "selection"
        self.clipboard_item.state = self.mode == "clipboard"

    def _set_selection_mode(self, _sender) -> None:
        self.mode = "selection"
        self._refresh_mode_checks()
        self._last_rendered = None
        self._poll(None)

    def _set_clipboard_mode(self, _sender) -> None:
        self.mode = "clipboard"
        self._refresh_mode_checks()
        self._last_rendered = None
        self._poll(None)

    # ── Poll loop ─────────────────────────────────────────────────────

    def _read_selection(self) -> str | None:
        """Selection mode read.
        None → no Accessibility permission (show warning glyph).
        ""   → nothing usefully selected right now.
        str  → the selected text."""
        if not is_trusted(prompt=False):
            return None

        # Fast path — the system-wide focused element. Works for most
        # native Cocoa text views.
        text = get_ax_selection_system_wide()
        if text:
            return text

        # Browser / deep-tree fallback — walk the frontmost app's AX
        # tree. Only attempted for apps that typically embed WebAreas
        # to keep the tree walk bounded.
        bundle, pid = frontmost_app()
        if bundle in BROWSERS and pid is not None:
            tree_text = get_ax_selection_from_app(pid)
            if tree_text:
                return tree_text

        # Nothing found; report empty (title = 0/0).
        return ""

    def _read(self) -> str | None:
        if self.mode == "selection":
            return self._read_selection()
        return read_clipboard()

    def _poll(self, _timer) -> None:
        text = self._read()
        if text is None:
            if self._last_rendered != "__warn__":
                self.title = "📝 ⚠"
                self._last_rendered = "__warn__"
            return
        if text == self._last_rendered:
            return
        self._last_rendered = text
        self.current_text = text
        words, chars = count(text)
        self.title = f"📝 {words}/{chars}"

    # ── Manual actions ────────────────────────────────────────────────

    def _count_now(self, _sender) -> None:
        self._last_rendered = None
        self._poll(None)
        words, chars = count(self.current_text)
        preview = self.current_text or "(nothing selected)"
        if len(preview) > 80:
            preview = preview[:80] + "…"
        rumps.notification("TextCounter", f"{words} words · {chars} chars", preview)

    def _copy_result(self, _sender) -> None:
        if not self.current_text:
            rumps.notification(
                "TextCounter", "No text", "Select or copy some text first"
            )
            return
        words, chars = count(self.current_text)
        summary = f"{words} words, {chars} characters"
        subprocess.run(["pbcopy"], input=summary.encode())
        rumps.notification("TextCounter", "Copied result", summary)

    def _grant_accessibility(self, _sender) -> None:
        if is_trusted(prompt=False):
            rumps.notification(
                "TextCounter",
                "Already granted",
                "Accessibility is enabled for TextCounter.",
            )
            return
        is_trusted(prompt=True)
        rumps.notification(
            "TextCounter",
            "Accessibility",
            "Enable TextCounter in System Settings → Privacy & Security → Accessibility, then relaunch.",
        )


def main() -> None:
    TextCounterApp().run()


if __name__ == "__main__":
    main()
