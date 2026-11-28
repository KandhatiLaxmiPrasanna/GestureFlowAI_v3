"""Executes gesture events. Only whitelisted actions exist; nothing here runs shell commands.
Safe mode (default): nothing is sent to Windows. Desktop mode: PyAutoGUI, only after explicit consent."""
import logging, re, time, webbrowser
from urllib.parse import quote_plus, urlparse

log = logging.getLogger("gestureflow.actions")

ACTIONS = {  # name -> (kind, keys...) : used by the dashboard navigation buttons and pause/resume
    "click": ("click",), "play_pause": ("press", "k"), "next_item": ("press", "down"), "prev_item": ("press", "up"),
    "back": ("hotkey", "alt", "left"), "forward": ("hotkey", "alt", "right"), "refresh": ("press", "f5"),
    "mute": ("press", "m"), "fullscreen": ("press", "f"), "seek_fwd": ("press", "l"), "seek_back": ("press", "j"),
    "volume_up": ("press", "volumeup"), "volume_down": ("press", "volumedown"),
}


def _beep():
    """Audible warning (Windows only) - you may not be looking at the dashboard when something stops."""
    try:
        import winsound
        winsound.Beep(900, 150)
    except Exception:
        pass


def describe(name, val=None):
    if name == "DRAG":
        return ""                                              # continuous: no pop-up text
    if name == "SCROLL":
        return "SCROLL DOWN ↓" if val > 0 else "SCROLL UP ↑"
    if name == "HSCROLL":
        return "SCROLL RIGHT →" if val > 0 else "SCROLL LEFT ←"
    return {"CLICK": "CLICK", "PAUSE": "PAUSED ⏸", "RESUME": "RESUMED ▶"}.get(name, name)


class Executor:
    def __init__(self):
        self.mode, self.pg, self.size, self._last_move, self._cursor_t = "safe", None, (1920, 1080), 0.0, 0.0

    def enable_desktop(self):
        import pyautogui                       # lazy: only needed for desktop control
        pyautogui.FAILSAFE, pyautogui.PAUSE = True, 0   # slam the real mouse into a corner = abort
        self.pg, self.size, self.mode = pyautogui, pyautogui.size(), "desktop"
        log.warning("Desktop control ENABLED by user")

    def disable(self):
        if self.mode == "desktop":
            log.warning("Desktop control disabled")
        self.mode = "safe"

    @property
    def desktop(self):
        return self.mode == "desktop"

    def _anchor(self, cfg):
        """Wheel scrolling goes to the window under the pointer. If you have been pointing, it is already on your page;
        if not (no cursor movement for 10 s), park it mid-screen so hands-free scrolling still lands on the page."""
        if cfg.get("scroll_center", True) and time.time() - self._cursor_t > 10:
            cx, cy = self.size[0] // 2, self.size[1] // 2
            x, y = self.pg.position()
            if abs(x - cx) > 80 or abs(y - cy) > 80:
                self.pg.moveTo(cx, cy, _pause=False)

    def _scroll(self, val, cfg):
        if cfg.get("scroll_via") == "keys":                    # goes to whichever window has focus
            self.pg.press("pagedown" if val > 0 else "pageup")
        else:
            self._anchor(cfg)
            self.pg.scroll(-val * 40)                          # positive val = page scrolls down

    def test_scroll(self, cfg, delay=3.0):
        """Dashboard 'Test scroll' button: proves Windows-level scrolling works, independent of any gesture."""
        time.sleep(delay)
        if not self.desktop:
            return
        try:
            _beep()
            self._scroll(6, cfg)
            self._scroll(6, cfg)
        except Exception as e:
            log.error("Test scroll failed: %s", e)
            self.disable()

    def run(self, name):
        """Run a whitelisted action. True if it was sent to the OS."""
        spec = ACTIONS.get(name)
        if spec is None or not self.desktop:
            return False
        if spec[0] == "press":
            self.pg.press(spec[1])
        elif spec[0] == "hotkey":
            self.pg.hotkey(*spec[1:])
        else:
            self.pg.click()
        return True

    def apply(self, out, now, cfg):
        """Tracker output -> OS actions. Returns UI event dicts."""
        ui = []
        try:
            if self.desktop and out["cursor"] and now - self._last_move > 0.012:
                self._last_move, self._cursor_t = now, time.time()
                self.pg.moveTo(int(out["cursor"][0] * (self.size[0] - 1)),
                               int(out["cursor"][1] * (self.size[1] - 1)), _pause=False)
            for name, val in out["events"]:
                sent = False
                if name == "CLICK":
                    if self.desktop and val:                   # make sure the click lands exactly where you pinched
                        self.pg.moveTo(int(val[0] * (self.size[0] - 1)), int(val[1] * (self.size[1] - 1)), _pause=False)
                    sent = self.run("click")
                elif name == "SCROLL" and self.desktop:
                    self._scroll(val, cfg)
                    sent = True
                elif name == "DRAG" and self.desktop:
                    self._anchor(cfg)                          # pinch-drag always uses the wheel (continuous)
                    self.pg.scroll(-val * 40)
                    sent = True
                elif name == "HSCROLL" and self.desktop:
                    self._anchor(cfg)
                    self.pg.hscroll(val * 40)                  # positive = right
                    sent = True
                elif name in ("PAUSE", "RESUME"):
                    sent = self.run("play_pause")              # same key toggles; the tracker keeps the state
                ui.append({"type": name.lower(), "value": val, "text": describe(name, val), "sent": sent})
        except Exception as e:                  # includes PyAutoGUI fail-safe: fall back to safe mode
            log.error("Desktop control stopped: %s", e)
            self.disable()
            _beep()
            ui.append({"type": "error", "text": "", "message": "Desktop control stopped (%s). Safe mode is on." % type(e).__name__})
        return ui

    def type_text(self, text, enter=False):
        if not self.desktop:
            return False
        if not re.fullmatch(r"[\x20-\x7E]{1,200}", text or ""):
            raise ValueError("Text must be 1-200 printable ASCII characters")
        self.pg.write(text, interval=0.01)
        if enter:
            self.pg.press("enter")
        return True


def normalize_url(raw):
    raw = (raw or "").strip()
    if "://" not in raw:
        raw = "https://" + raw
    p = urlparse(raw)
    try:
        p.port
    except ValueError:
        raise ValueError("Invalid address")
    host = p.hostname or ""
    if p.scheme != "https" or len(raw) > 500 or not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host.lower()):
        raise ValueError("Only https:// addresses are allowed")
    return raw


def open_url(url):
    webbrowser.open(normalize_url(url), new=2)


def search_url(q, site):
    q = (q or "").strip()[:200]
    if not q:
        raise ValueError("Empty search")
    if site == "google":
        return "https://www.google.com/search?q=" + quote_plus(q)
    if site == "instagram":      # Instagram has no stable public search URL; the hashtag page is the fallback
        return "https://www.instagram.com/explore/tags/%s/" % quote_plus(re.sub(r"\s+", "", q).lower())
    return "https://www.youtube.com/results?search_query=" + quote_plus(q)
