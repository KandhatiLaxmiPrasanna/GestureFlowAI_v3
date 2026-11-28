"""Camera + MediaPipe worker thread. Frames stay in memory (never saved); the MJPEG preview is localhost-only."""
import logging, os, threading, time
from collections import deque

from .gestures import Tracker

log = logging.getLogger("gestureflow.engine")


class Engine:
    def __init__(self, settings, executor):
        self.settings, self.ex = settings, executor
        self.lock, self.thread, self.stop_evt = threading.Lock(), None, threading.Event()
        self.status, self.error, self.fps = "stopped", "", 0.0
        self.jpg, self.viewer_ts = None, 0.0
        self.state, self.events, self.seq = {}, deque(maxlen=200), 0
        self.history = deque(maxlen=8)
        self.flash = ("", 0.0)
        self.cal_until, self.cal_box = 0.0, None

    # ---- control ----
    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_evt.clear()
        self.status, self.error = "starting", ""
        self.thread = threading.Thread(target=self._run, daemon=True, name="gesture-engine")
        self.thread.start()

    def stop(self):
        self.stop_evt.set()
        if self.thread:
            self.thread.join(timeout=4)
        self.thread = None
        if self.status != "error":
            self.status = "stopped"
        self.jpg, self.state = None, {}

    def emergency(self):
        self.ex.disable()
        self.stop()
        self._emit({"type": "error", "text": "", "message": "Emergency stop: tracking stopped, desktop control off."})

    def calibrate(self, seconds=5):
        self.cal_box, self.cal_until = [9, 9, -9, -9], time.time() + seconds

    def touch_viewer(self):
        self.viewer_ts = time.time()

    def _emit(self, ev):
        with self.lock:
            self.seq += 1
            ev["seq"] = self.seq
            self.events.append(ev)

    def snapshot(self, last_seq=0):
        with self.lock:
            s = dict(self.state)
            s.update(status=self.status, error=self.error, fps=round(self.fps, 1), desktop=self.ex.desktop,
                     history=list(self.history), seq=self.seq, calibrating=self.cal_until > time.time(),
                     events=[e for e in self.events if e["seq"] > last_seq])
            return s

    # ---- worker ----
    def _run(self):
        try:
            import cv2, mediapipe as mp
        except ImportError as e:
            self.status, self.error = "error", "Missing dependency (%s). Run setup.bat again." % e.name
            return
        cfg = self.settings.data
        cap = cv2.VideoCapture(cfg["camera_index"], cv2.CAP_DSHOW) if os.name == "nt" else cv2.VideoCapture(cfg["camera_index"])
        if not cap.isOpened():
            self.status = "error"
            self.error = "Cannot open the camera. Close other apps using it and allow camera access in Windows Settings > Privacy > Camera."
            return
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        hands = mp.solutions.hands.Hands(max_num_hands=2, model_complexity=cfg["model_complexity"],
                                         min_detection_confidence=0.6, min_tracking_confidence=0.5)
        conn = list(mp.solutions.hands.HAND_CONNECTIONS)
        tracker = Tracker(cfg)
        fails, trail, last_t, last_enc, last_label = 0, deque(maxlen=20), time.time(), 0.0, None
        self.status = "running"
        log.info("Tracking started")
        try:
            while not self.stop_evt.is_set():
                ok, frame = cap.read()
                if not ok:
                    fails += 1
                    if fails > 30:
                        self.status, self.error = "error", "Camera disconnected."
                        break
                    time.sleep(0.03)
                    continue
                fails, now = 0, time.time()
                self.fps = 0.9 * self.fps + 0.1 / max(now - last_t, 1e-3)
                last_t = now
                frame = cv2.flip(frame, 1)          # mirror first so handedness + x axis match the user
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                rgb.flags.writeable = False
                res = hands.process(rgb)

                best, lm = None, None
                for lms, hd in zip(res.multi_hand_landmarks or [], res.multi_handedness or []):
                    c = hd.classification[0]
                    if cfg["hand"] != "any" and c.label != cfg["hand"]:
                        continue
                    if best is None or c.score > best[2]:
                        best = (lms, c.label, c.score)
                if best:
                    lm = [(p.x, p.y, p.z) for p in best[0].landmark]
                out = tracker.update(lm, now)

                if now < self.cal_until and lm:                       # calibration of the cursor area
                    b = self.cal_box
                    b[0], b[1], b[2], b[3] = min(b[0], lm[8][0]), min(b[1], lm[8][1]), max(b[2], lm[8][0]), max(b[3], lm[8][1])
                elif self.cal_box and now >= self.cal_until:
                    b, self.cal_box = self.cal_box, None
                    if b[2] - b[0] > 0.1 and b[3] - b[1] > 0.1:
                        self.settings.update({"area": {"cx": (b[0] + b[2]) / 2, "cy": (b[1] + b[3]) / 2, "w": b[2] - b[0], "h": b[3] - b[1]}})
                        self._emit({"type": "info", "text": "", "message": "Calibration saved."})
                    else:
                        self._emit({"type": "error", "text": "", "message": "Calibration failed: move your pointing hand more widely."})

                for ev in self.ex.apply(out, now, cfg):
                    self._emit(ev)
                    if ev["text"] and cfg["show_text"]:                  # action pop-up text is optional (off by default)
                        self.flash = (ev["text"].encode("ascii", "ignore").decode().strip(), now + 0.9)
                        self.history.appendleft({"t": time.strftime("%H:%M:%S"), "g": ev["text"]})
                if out["gesture"] != last_label and out["gesture"] not in (None, "OTHER"):
                    self.history.appendleft({"t": time.strftime("%H:%M:%S"), "g": out["gesture"]})
                last_label = out["gesture"]

                with self.lock:
                    self.state = {"gesture": out["gesture"], "paused": out["paused"], "finger": out["finger"],
                                  "lost": lm is None, "cursor": out["cursor"], "armed": out["armed"], "pressed": out["pressed"],
                                  "hand": best[1] if best else None, "confidence": round(best[2], 2) if best else 0}
                if now - self.viewer_ts < 3 and now - last_enc >= 0.05:      # preview: at most ~20 fps, small JPEG
                    last_enc = now
                    if lm:
                        trail.append((int(lm[8][0] * 640), int(lm[8][1] * 480)))
                    else:
                        trail.clear()
                    self._draw(cv2, frame, res, best, conn, out, trail, now)
                    small = cv2.resize(frame, (480, 360), interpolation=cv2.INTER_AREA)
                    okj, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 60])
                    if okj:
                        self.jpg = buf.tobytes()
        except Exception as e:
            log.exception("Engine crashed")
            self.status, self.error = "error", "Tracking error: %s" % e
        finally:
            cap.release()
            hands.close()
            if self.status != "error":
                self.status = "stopped"
            log.info("Tracking stopped, camera released")

    def _draw(self, cv2, img, res, best, conn, out, trail, now):
        h, w = img.shape[:2]
        font = cv2.FONT_HERSHEY_SIMPLEX
        for lms in res.multi_hand_landmarks or []:
            main = best is not None and lms is best[0]
            pts = [(int(p.x * w), int(p.y * h)) for p in lms.landmark]
            col = (255, 229, 0) if main else (120, 120, 120)
            for a, b in conn:
                cv2.line(img, pts[a], pts[b], col, 2)
            for p in pts:
                cv2.circle(img, p, 3, (247, 85, 168) if main else (90, 90, 90), -1)
            if main:
                cv2.circle(img, pts[8], 9, (0, 255, 255), 2)                  # index fingertip
                mid = ((pts[4][0] + pts[8][0]) // 2, (pts[4][1] + pts[8][1]) // 2)
                cv2.circle(img, mid, 8, (0, 255, 120) if out["pressed"] else (255, 255, 255), 2)   # pinch point
        if self.settings.data["trail"] and len(trail) > 1 and out["cursor"] is not None:
            for i in range(1, len(trail)):
                cv2.line(img, trail[i - 1], trail[i], (255, 120, 0), max(1, i // 5))
        no_hand = best is None                                                # also covers the grace period before "lost"
        line = "TRACKING LOST - show your hand" if no_hand else "%s  %s" % (best[1], out["gesture"] or "...")
        cv2.putText(img, line, (10, 26), font, 0.7, (0, 0, 255) if no_hand else (255, 229, 0), 2)
        if self.settings.data["show_text"]:                                   # optional extra text on the preview
            info = ("finger: %s" % out["finger"] if out["finger"] else "") + ("   PAUSED" if out["paused"] else "")
            cv2.putText(img, info, (10, 52), font, 0.6, (255, 255, 255), 2)
            text, until = self.flash
            if text and now < until:
                size = cv2.getTextSize(text, font, 1.3, 3)[0]
                cv2.putText(img, text, ((w - size[0]) // 2, h - 40), font, 1.3, (0, 255, 120), 3)
        if now < self.cal_until:
            cv2.putText(img, "CALIBRATING: sweep your pointing hand", (10, h - 12), font, 0.6, (0, 200, 255), 2)
