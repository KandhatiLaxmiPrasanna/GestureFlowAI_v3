"""Hand-gesture recognition (geometry only) + a small, readable state machine. No modes: everything works at once.

POINT  (index straight, others curled)   = move cursor
PINCH  quick tap while pointing           = click (fires on release, so a drag never clicks)
PINCH  + move hand up / down              = drag a web page (page follows your hand)
index finger straight -> folded           = scroll DOWN;  folded -> straight = scroll UP (hand stays still)
PEACE sign + move hand left / right       = scroll sideways
FIST held ~1.5 s = pause video;  OPEN palm = resume
Everything is based on joint angles / distances, so it works at any hand size, distance or rotation.
Time is passed in, so the logic is unit-testable without a camera.
"""
import math
from collections import deque
from .filters import OneEuro

FINGERS = {"index": (5, 6, 8), "middle": (9, 10, 12), "ring": (13, 14, 16), "pinky": (17, 18, 20)}
SWING_EXT, SWING_CURL = 150, 125     # index bend angle (deg): above = straight, below = folded, between = keep last
PEACE_DIST = 0.10                    # hand travel (frame fraction, within 0.2 s) for a left/right move
DRAG_START = 0.025                   # pinch must travel this far (frame fraction) before it counts as a drag, not a tap
TAP_MAX = 0.8                        # a pinch held longer than this (s) without moving is neither tap nor drag


def _d(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _angle(a, b, c):
    v1, v2 = (a[0] - b[0], a[1] - b[1]), (c[0] - b[0], c[1] - b[1])
    n = math.hypot(*v1) * math.hypot(*v2)
    if n == 0:
        return 0.0
    return math.degrees(math.acos(max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / n))))


def finger_flags(lm):
    """Straight/curled per finger from joint angle + distance to wrist. Returns (flags, palm_size)."""
    palm = _d(lm[0], lm[9]) or 1e-6
    f = {n: _angle(lm[m], lm[p], lm[t]) > 140 and _d(lm[t], lm[0]) > _d(lm[p], lm[0])
         for n, (m, p, t) in FINGERS.items()}
    f["thumb"] = _angle(lm[2], lm[3], lm[4]) > 145 and _d(lm[4], lm[5]) > 0.6 * palm
    return f, palm


def classify(lm, f, palm, pinching, cfg, allow_pinch=True):
    """One frame -> OPEN FIST POINT PEACE THUMBS_UP PINCH OTHER."""
    if allow_pinch:
        ratio = _d(lm[4], lm[8]) / palm
        # pinch also needs the index tip to reach away from the wrist, so a fist is never a pinch
        if ratio < (cfg["pinch_exit"] if pinching else cfg["pinch_enter"]) and _d(lm[8], lm[0]) > 1.2 * palm:
            return "PINCH"
    n = sum(f[k] for k in FINGERS)
    if n == 4:
        return "OPEN"
    if n == 0:
        return "THUMBS_UP" if f["thumb"] and lm[4][1] < lm[5][1] - 0.6 * palm else "FIST"
    if n == 1 and f["index"]:
        return "POINT"
    if n == 2 and f["index"] and f["middle"]:
        return "PEACE"
    return "OTHER"


class Tracker:
    def __init__(self, cfg):
        self.cfg, self.paused, self.cool = cfg, False, {}
        self.last_seen = None
        self._reset()

    def _reset(self):
        self.raw = self.label = self.cand = None
        self.cand_t = 0.0
        self.since, self.pinching = {}, False
        self.sw_state = self.sw_cand = None
        self.sw_t = 0.0
        self.peace, self.last_peace = deque(), None
        self.hist, self.frozen, self.cursor = deque(), None, None
        self.last_cursor, self.hold_pos, self.hold_until = None, None, 0.0
        self.last_point_t = -9.0
        self.pinch_active = self.drag_started = self.pinch_pointed = False
        self.pinch_t0, self.drag_y, self.start_y, self.drag_acc, self.fd = 0.0, None, None, 0.0, None
        self.fx, self.fy = OneEuro(), OneEuro()

    def _cool(self, name, t, ms):
        if t < self.cool.get(name, -1):
            return False
        self.cool[name] = t + ms / 1000.0
        return True

    def _held(self, key, cond, t):
        """Seconds a condition has been continuously true (0 if false)."""
        if not cond:
            self.since.pop(key, None)
            return 0.0
        return t - self.since.setdefault(key, t)

    def _map(self, x, y):
        a, s = self.cfg["area"], self.cfg["sensitivity"]
        return (min(0.997, max(0.003, (x - a["cx"]) * s / a["w"] + 0.5)),
                min(0.997, max(0.003, (y - a["cy"]) * s / a["h"] + 0.5)))

    def _out(self, ev, lost=False):
        return {"gesture": self.label, "raw": self.raw, "paused": self.paused,
                "finger": {"ext": "STRAIGHT", "curl": "FOLDED"}.get(self.sw_state),
                "cursor": self.cursor, "events": ev, "lost": lost,
                "pressed": self.pinch_active, "dragging": self.drag_started,
                "armed": self.label == "POINT" and not self.pinch_active}

    def update(self, lm, t):
        c, ev = self.cfg, []
        if lm is None:                          # brief dropouts are tolerated; pause state is kept
            if self.last_seen is None or t - self.last_seen > c["lost_ms"] / 1000.0:
                if self.raw is not None:
                    self._reset()
                return self._out(ev, lost=True)
            return self._out(ev)
        self.last_seen = t

        f, palm = finger_flags(lm)
        raw = classify(lm, f, palm, self.pinching, c)
        pinchish = _d(lm[4], lm[8]) / palm < 0.55 and _d(lm[8], lm[0]) > 1.1 * palm    # thumb at a reaching index tip
        self.pinching, self.raw = raw == "PINCH", raw
        if raw != self.cand:
            self.cand, self.cand_t = raw, t
        if raw != self.label and t - self.cand_t >= 0.12:       # label shown on screen: short debounce
            self.label = raw
        held = {k: self._held(k, v, t) for k, v in (("fist", raw == "FIST"), ("palm", raw == "OPEN"),
                ("peace", raw == "PEACE"), ("pinch", raw == "PINCH"), ("nopinch", raw != "PINCH"))}
        step = max(1, int(round(c["scroll_gain"] / 10)))
        sg = -1 if c["invert"] else 1

        # ---- fist held = pause, open palm = resume (quick finger folds never reach the hold time) ----
        if not self.paused and held["fist"] * 1000 >= c["pause_hold_ms"] and self._cool("pause", t, 800):
            self.paused = True
            ev.append(("PAUSE", None))
        elif self.paused and held["palm"] >= 0.4:
            self.paused = False
            ev.append(("RESUME", None))

        # ---- finger swing: the HAND stays still, only the index finger bends / straightens ----
        if pinchish:
            pass                                               # thumb at the index tip = pinch, never a swing
        elif not (f["middle"] or f["ring"] or f["pinky"]):
            ang = _angle(lm[5], lm[6], lm[8])
            want = "ext" if ang > SWING_EXT else "curl" if ang < SWING_CURL else self.sw_state
            if want != self.sw_cand:
                self.sw_cand, self.sw_t = want, t
            elif want is not None and want != self.sw_state and t - self.sw_t >= 0.06:    # ~2 frames
                prev, self.sw_state = self.sw_state, want
                if prev is not None and self._cool("swing", t, 250):
                    ev.append(("SCROLL", step * sg * (1 if want == "curl" else -1)))     # fold = down
                    self.hold_pos, self.hold_until = self.last_cursor, t + 1.2          # pointer stays put meanwhile
        else:
            self.sw_state = self.sw_cand = None

        # ---- peace sign + move hand left / right = scroll sideways ----
        if raw == "PEACE" and held["peace"] >= 0.25:
            px = sum(lm[i][0] for i in (0, 5, 9, 13, 17)) / 5
            py = sum(lm[i][1] for i in (0, 5, 9, 13, 17)) / 5
            self.peace.append((t, px, py))
            while t - self.peace[0][0] > 0.4:
                self.peace.popleft()
            for ts, xs, ys in self.peace:
                if t - ts <= 0.2:
                    break
            dx, dy = px - xs, py - ys
            if abs(dx) >= PEACE_DIST and abs(dx) > 2 * abs(dy):
                d = 1 if dx > 0 else -1
                self.peace.clear()
                lp = self.last_peace
                if lp and lp[0] == -d and t - lp[1] < 0.6:
                    pass                                       # the hand coming back: ignore
                elif self._cool("peace", t, 350):
                    ev.append(("HSCROLL", step * d * sg))
                    self.last_peace = (d, t)
        else:
            self.peace.clear()

        # ---- cursor: filtered fingertip ----
        x, y = self._map(lm[8][0], lm[8][1])
        x, y = self.fx(x, t), self.fy(y, t)
        self.hist.append((t, x, y))
        while t - self.hist[0][0] > 0.25:
            self.hist.popleft()
        if raw == "POINT":
            self.last_point_t = t

        # ---- pinch: tap = click (on release), pinch + move up/down = drag the page ----
        release = False
        if self.pinch_active:
            release = held["nopinch"] >= 0.06                  # ~2 frames away from pinch = released (ignores 1-frame dropouts)
        elif raw == "PINCH" and held["pinch"] >= 0.06:
            self.pinch_active, self.pinch_t0, self.drag_started = True, t, False
            self.pinch_pointed = t - self.last_point_t < 1.0   # a click needs pointing right before
            self.frozen = tuple(self.hist[0][1:]) if self.pinch_pointed else None    # pre-pinch spot: clicks never drift
            self.fd, self.drag_y, self.start_y, self.drag_acc = OneEuro(2.0, 6.0), None, None, 0.0
        if self.pinch_active and raw == "PINCH":
            ny = self.fd((lm[4][1] + lm[8][1]) / 2, t)         # height of the pinch point
            if self.drag_y is None:
                self.drag_y = self.start_y = ny
            elif not self.drag_started:
                if abs(ny - self.start_y) > DRAG_START:        # moved enough: this is a drag, not a tap
                    self.drag_started, self.drag_y = True, ny
            else:
                dy, self.drag_y = ny - self.drag_y, ny
                if abs(dy) > 0.0015:                           # ignore tiny tremor
                    self.drag_acc += -dy * c["scroll_gain"] * 1.5 * sg      # hand up -> page scrolls down
                    n = int(self.drag_acc)
                    if n:
                        self.drag_acc -= n
                        ev.append(("DRAG", n))
        if release and not self.drag_started and self.pinch_pointed and t - self.pinch_t0 <= TAP_MAX \
                and self._cool("click", t, c["click_cooldown_ms"]):
            pos = list(self.frozen) if self.frozen else (list(self.last_cursor) if self.last_cursor else None)
            ev.append(("CLICK", pos))                          # carries WHERE to click, so timing never matters

        # ---- cursor output (frozen while pinching so a click or drag never moves the pointer) ----
        self.cursor = None
        if self.pinch_active:
            if self.frozen:
                self.cursor = list(self.frozen)
        elif raw == "PINCH" and t - self.last_point_t < 1.0:   # pinch just starting: already hold the pre-pinch spot
            self.cursor = list(self.hist[0][1:])
        elif raw == "POINT" and self.label in ("POINT", "PINCH"):      # PINCH = label still catching up after a release
            self.cursor = list(self.hold_pos) if (self.hold_pos and t < self.hold_until) else [x, y]
        if self.cursor is not None:
            self.last_cursor = list(self.cursor)
        if release:
            self.pinch_active, self.frozen, self.drag_y = False, None, None
        return self._out(ev)
