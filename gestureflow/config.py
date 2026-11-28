"""Settings: defaults, validation (clamping) and JSON persistence."""
import copy, json, logging, os, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_FILE = os.path.join(ROOT, "settings.json")
log = logging.getLogger("gestureflow.config")

DEFAULTS = {
    "camera_index": 0, "sensitivity": 1.0, "smoothing": 1.5,   # cursor mode
    "scroll_gain": 60,          # scroll speed: one finger swing = scroll_gain/10 wheel steps
    "pause_hold_ms": 1500,      # how long a fist must be held to pause
    "invert": False,            # phone-style direction (swap up/down and left/right)
    "pinch_enter": 0.28, "pinch_exit": 0.42,       # separate enter/exit thresholds = no flicker
    "click_cooldown_ms": 450, "lost_ms": 350, "model_complexity": 0,
    "hand": "any", "trail": True, "show_text": False,   # show_text: action pop-ups (off by default)
    "scroll_via": "wheel",      # "wheel" = mouse wheel (goes to the window under the pointer) | "keys" = Page Up / Page Down (goes to the focused window)
    "scroll_center": True,      # wheel mode: park the pointer mid-screen so the scroll lands on the page
    "area": {"cx": 0.5, "cy": 0.45, "w": 0.6, "h": 0.5},
}
LIMITS = {"camera_index": (0, 5), "sensitivity": (0.5, 3), "smoothing": (0.3, 5), "scroll_gain": (10, 150),
          "pause_hold_ms": (800, 3000), "pinch_enter": (0.15, 0.4), "pinch_exit": (0.3, 0.6),
          "click_cooldown_ms": (200, 1500), "model_complexity": (0, 1)}


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


class Settings:
    def __init__(self, path=SETTINGS_FILE):
        self.path, self.lock = path, threading.Lock()
        self.data = copy.deepcopy(DEFAULTS)
        try:
            with open(path, encoding="utf-8") as f:
                self.update(json.load(f), save=False)      # unknown / old keys are simply ignored
        except (OSError, ValueError):
            pass

    def update(self, patch, save=True):
        with self.lock:
            d = self.data
            for k, v in (patch or {}).items():
                try:
                    if k in LIMITS:
                        v = _clamp(float(v), *LIMITS[k])
                        d[k] = int(round(v)) if isinstance(DEFAULTS[k], int) else v
                    elif k == "hand" and v in ("any", "Left", "Right"):
                        d[k] = v
                    elif k == "scroll_via" and v in ("wheel", "keys"):
                        d[k] = v
                    elif k in ("trail", "invert", "show_text", "scroll_center"):
                        d[k] = bool(v)
                    elif k == "area":
                        for a in ("cx", "cy", "w", "h"):
                            if a in v:
                                d["area"][a] = _clamp(float(v[a]), 0.15 if a in "wh" else 0.0, 1.0)
                except (TypeError, ValueError, AttributeError):
                    log.warning("Ignored invalid setting %s", k)
            if d["pinch_exit"] <= d["pinch_enter"] + 0.05:
                d["pinch_exit"] = d["pinch_enter"] + 0.05
            if save:
                try:
                    with open(self.path, "w", encoding="utf-8") as f:
                        json.dump(d, f, indent=2)
                except OSError as e:
                    log.warning("Could not save settings: %s", e)
            return copy.deepcopy(d)
