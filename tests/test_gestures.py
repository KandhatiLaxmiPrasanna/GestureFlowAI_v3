"""Run: python -m pytest -q   (no camera needed; synthetic hand landmarks)."""
import copy, math, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
from gestureflow.actions import ACTIONS, Executor, describe, normalize_url, search_url
from gestureflow.config import DEFAULTS, Settings
from gestureflow.filters import OneEuro
from gestureflow.gestures import Tracker, classify, finger_flags

MCP = {"index": (.45, .62), "middle": (.5, .6), "ring": (.55, .62), "pinky": (.6, .65)}


def hand(index="up", middle="up", ring="up", pinky="up", thumb="out"):
    lm = {0: (.5, .8), 1: (.42, .74)}
    for name, i in zip(MCP, (5, 9, 13, 17)):
        x, y = MCP[name]
        st = {"index": index, "middle": middle, "ring": ring, "pinky": pinky}[name]
        ys = (.07, .12, .16) if st == "up" else (.07, .04, .01)
        lm[i], lm[i + 1], lm[i + 2], lm[i + 3] = (x, y), (x, y - ys[0]), (x, y - ys[1]), (x, y - ys[2])
    lm[2], lm[3], lm[4] = {"out": ((.38, .70), (.34, .66), (.30, .62)), "across": ((.40, .70), (.44, .68), (.47, .70)),
                           "up": ((.42, .66), (.42, .56), (.42, .48)), "pinch": ((.42, .66), (.44, .55), (.46, .47))}[thumb]
    return [lm[i] for i in range(21)]


def xf(lm, rot=0, scale=1, dx=0, dy=0):
    c, s, w = math.cos(math.radians(rot)), math.sin(math.radians(rot)), lm[0]
    return [(w[0] + scale * ((x - w[0]) * c - (y - w[1]) * s) + dx, w[1] + scale * ((x - w[0]) * s + (y - w[1]) * c) + dy, 0) for x, y, *_ in lm]


OPEN = hand()
FIST = hand("c", "c", "c", "c", "across")
POINT = hand("up", "c", "c", "c", "across")        # index straight, others curled (your finger-swing start pose)
PEACE = hand("up", "up", "c", "c", "across")
THUMB = hand("c", "c", "c", "c", "up")
PINCH = hand("up", "c", "c", "c", "pinch")
CASES = {"OPEN": OPEN, "FIST": FIST, "POINT": POINT, "PEACE": PEACE, "THUMBS_UP": THUMB, "PINCH": PINCH}


def cls(lm, pinching=False, cursor=True, cfg=DEFAULTS):
    f, palm = finger_flags(lm)
    return classify(lm, f, palm, pinching, cfg, cursor)


@pytest.mark.parametrize("name", CASES)
def test_classify(name):
    assert cls(CASES[name]) == name


def test_pinch_only_in_cursor_mode():
    assert cls(PINCH, cursor=False) == "POINT"


@pytest.mark.parametrize("name", [n for n in CASES if n != "THUMBS_UP"])
@pytest.mark.parametrize("rot,scale", [(40, 1), (-70, 1), (0, .5), (25, 1.8)])
def test_rotation_scale_invariance(name, rot, scale):
    assert cls(xf(CASES[name], rot, scale)) == name


def test_pinch_hysteresis():
    lm = hand("up", "c", "c", "c", "pinch")
    lm[4] = (lm[8][0] + .35 * .2, lm[8][1])               # ratio .35: between enter .28 and exit .42
    assert cls(lm, pinching=False) != "PINCH" and cls(lm, pinching=True) == "PINCH"


def feed(tr, lm, t0, dur, fps=30, vx=0, vy=0):
    ev = []
    for i in range(int(dur * fps)):
        t = i / fps
        ev += tr.update(xf(lm, dx=vx * t, dy=vy * t) if (vx or vy) else lm, t0 + t)["events"]
    return ev, t0 + dur


def tracker(mode="SCROLL", **over):
    cfg = copy.deepcopy(DEFAULTS)
    cfg.update(over)
    tr = Tracker(cfg)
    tr.set_mode(mode)
    return tr


def names(ev):
    return [e[0] for e in ev]


def test_finger_swing_down_and_up_hand_still():
    tr = tracker()
    ev, t = feed(tr, POINT, 0, .6)
    assert ev == []                                                    # starting pose never scrolls
    ev, t = feed(tr, FIST, t, .5)
    assert [(n, v > 0) for n, v in ev] == [("SCROLL", True)]           # straight -> folded = DOWN
    ev, t = feed(tr, POINT, t, .5)
    assert [(n, v < 0) for n, v in ev] == [("SCROLL", True)]           # folded -> straight = UP
    a, t = feed(tr, FIST, t, .4)
    b, t = feed(tr, POINT, t, .4)                                      # quick repeated swings keep working
    assert [v > 0 for _, v in a] + [v < 0 for _, v in b] == [True, True]


def test_swing_options_and_limits():
    tr = tracker(invert=True)
    _, t = feed(tr, POINT, 0, .6)
    assert [v < 0 for _, v in feed(tr, FIST, t, .5)[0]] == [True]       # phone-style direction
    tr = tracker(mode="CURSOR")
    _, t = feed(tr, POINT, 0, .6)
    assert "SCROLL" not in names(feed(tr, FIST, t, .5)[0])              # never in cursor mode
    tr = tracker()
    _, t = feed(tr, OPEN, 0, .6)
    assert feed(tr, POINT, t, .5)[0] == []                              # open hand -> point is not a swing
    tr = tracker(scroll_gain=100)
    _, t = feed(tr, POINT, 0, .6)
    assert abs(feed(tr, FIST, t, .5)[0][0][1]) == 10                    # speed slider = step size


def test_fist_hold_pauses_open_palm_resumes():
    tr = tracker()
    ev, t = feed(tr, FIST, 0, 2.0)
    assert names(ev) == ["PAUSE"]                                       # once, not repeated while held
    ev, t = feed(tr, OPEN, t, .6)
    assert names(ev) == ["RESUME"]
    ev, t = feed(tr, FIST, t, 2.0)
    assert names(ev) == ["PAUSE"]                                       # can pause again
    tr = tracker()
    _, t = feed(tr, POINT, 0, .6)
    ev, t = feed(tr, FIST, t, 1.0)
    ev2, _ = feed(tr, POINT, t, .5)
    assert "PAUSE" not in names(ev + ev2)                               # a normal finger fold never pauses
    assert feed(tracker(), OPEN, 0, 1.0)[0] == []                       # palm alone never "resumes"


def test_thumbs_up_hold_switches_mode_once():
    tr = tracker()
    ev, t = feed(tr, THUMB, 0, .6)
    assert ev == []                                                     # too brief
    ev, t = feed(tr, THUMB, t, 1.5)
    assert ev == [("MODE", "CURSOR")] and tr.mode == "CURSOR"           # switched exactly once while held
    _, t = feed(tr, OPEN, t, .3)
    ev, t = feed(tr, THUMB, t, 1.4)
    assert ev == [("MODE", "SCROLL")] and tr.mode == "SCROLL"


def test_cursor_mode_click_rules():
    tr = tracker("CURSOR")
    _, t = feed(tr, POINT, 0, .5)
    ev, t = feed(tr, PINCH, t, 1.0)
    assert names(ev) == ["CLICK"]                                       # held pinch = one click
    _, t = feed(tr, POINT, t, .4)
    ev, t = feed(tr, PINCH, t, .5)
    assert names(ev) == ["CLICK"]                                       # release, then pinch again = second click
    assert feed(tracker("CURSOR"), PINCH, 0, 1.0)[0] == []              # no click unless you pointed first
    tr = tracker("CURSOR")
    _, t = feed(tr, POINT, 0, .5)
    e1, t = feed(tr, PINCH, t, .2)
    e2, t = feed(tr, POINT, t, .15)
    e3, _ = feed(tr, PINCH, t, .1)                                      # quick bounce, inside the 450 ms cooldown
    assert len(e1 + e2 + e3) == 1                                       # cooldown blocks a bounce
    assert feed(tracker(), PINCH, 0, 1.0)[0] == []                      # scroll mode: pinch does nothing


def test_cursor_stays_put_while_pinching():
    tr = tracker("CURSOR")
    feed(tr, POINT, 0, .5)
    seen = []
    for i in range(30):                                                 # fingertip drifts while pinching
        out = tr.update(xf(PINCH, dx=.002 * i), .5 + i / 30)
        seen.append(tuple(out["cursor"]))
    assert len(set(seen)) == 1 and out["pressed"]


def test_peace_sign_moves_left_right_and_ignores_return():
    for vx, sg in ((1.5, 1), (-1.5, -1)):
        tr = tracker()
        _, t = feed(tr, PEACE, 0, .6)
        ev, _ = feed(tr, PEACE, t, .25, vx=vx)
        assert [(n, v * sg > 0) for n, v in ev] == [("HSCROLL", True)]
    tr = tracker()
    _, t = feed(tr, PEACE, 0, .6)
    x = lambda tau: 1.5 * tau if tau < .2 else (.3 if tau < .35 else (.3 - 1.5 * (tau - .35) if tau < .55 else 0))
    ev = []
    for i in range(24):
        ev += tr.update(xf(PEACE, dx=x(i / 30)), t + i / 30)["events"]
    assert [(n, v > 0) for n, v in ev] == [("HSCROLL", True)]           # coming back does not scroll back
    assert feed(tracker(), PEACE, 0, 1.5, vy=-.5)[0] == []              # up/down hand motion is ignored


def test_tracking_loss_keeps_mode_and_pause():
    tr = tracker("CURSOR")
    tr.paused = True
    feed(tr, POINT, 0, .6)
    assert tr.update(None, .7)["gesture"] == "POINT"                    # short dropout tolerated
    out = tr.update(None, 1.5)
    assert out["gesture"] is None and out["lost"] and out["cursor"] is None
    assert tr.mode == "CURSOR" and tr.paused


def test_one_euro_reduces_jitter_and_follows():
    f, vals = OneEuro(1.0, 12.0), []
    for i in range(60):
        vals.append(f(.5 + (.003 if i % 2 else -.003), i / 30))
    assert max(vals[30:]) - min(vals[30:]) < .006
    f = OneEuro(1.0, 12.0)
    for i in range(30):
        y = f(i / 30, i / 30)
    assert abs(y - 29 / 30) < .1


def test_settings_validation(tmp_path):
    s = Settings(str(tmp_path / "s.json"))
    s.update({"sensitivity": 99, "pause_hold_ms": 5, "invert": 1, "scroll_style": "zones", "evil": 1})
    assert s.data["sensitivity"] == 3 and s.data["pause_hold_ms"] == 800 and s.data["invert"] is True
    assert "evil" not in s.data and "scroll_style" not in s.data        # old / unknown keys are ignored


def test_executor_safe_mode_and_describe():
    ex = Executor()
    assert ex.run("play_pause") is False and ex.run("format_c") is False
    out = {"cursor": [.5, .5], "events": [("CLICK", None), ("SCROLL", 2), ("HSCROLL", -2), ("PAUSE", None), ("MODE", "CURSOR")]}
    ui = ex.apply(out, 1.0)
    assert [u["sent"] for u in ui] == [False] * 5
    assert describe("SCROLL", -3).startswith("SCROLL UP") and describe("MODE", "CURSOR") == "CURSOR MODE"
    assert ex.type_text("hi") is False


def test_url_and_search_validation():
    assert normalize_url("youtube.com") == "https://youtube.com"
    for bad in ("javascript:alert(1)", "http://x.com", "file:///c:/", ""):
        with pytest.raises(ValueError):
            normalize_url(bad)
    assert "search_query=cats+dogs" in search_url("cats dogs", "youtube")
    with pytest.raises(ValueError):
        search_url("  ", "youtube")
