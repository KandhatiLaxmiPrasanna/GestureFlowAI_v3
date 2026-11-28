"""GestureFlow AI - local server. Binds to 127.0.0.1 only; validates Host/Origin/token; whitelisted actions only."""
import json, logging, secrets, threading, time, webbrowser
from flask import Flask, Response, jsonify, request, send_from_directory
from gestureflow.actions import ACTIONS, Executor, open_url, search_url
from gestureflow.config import ROOT, Settings
from gestureflow.engine import Engine

PORT = 5173
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s",
                    handlers=[logging.FileHandler("gestureflow.log", encoding="utf-8"), logging.StreamHandler()])
app = Flask(__name__, static_folder="static")
TOKEN = secrets.token_urlsafe(16)          # changes every launch; embedded in the page we serve
settings, executor = Settings(), Executor()
engine = Engine(settings, executor)
OK_HOSTS = {"127.0.0.1:%d" % PORT, "localhost:%d" % PORT}


@app.before_request
def guard():
    if request.host not in OK_HOSTS:                       # blocks DNS-rebinding style access
        return jsonify(error="bad host"), 403
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if request.headers.get("X-GF-Token") != TOKEN or (origin and origin.split("//")[-1] not in OK_HOSTS):
            return jsonify(error="forbidden"), 403


def fail(msg, code=400):
    return jsonify(ok=False, error=msg), code


@app.get("/")
def index():
    html = open(ROOT + "/static/index.html", encoding="utf-8").read().replace("__TOKEN__", TOKEN)
    return Response(html, mimetype="text/html", headers={"Cache-Control": "no-store"})


@app.get("/video_feed")
def video_feed():
    def gen():
        while engine.status in ("starting", "running"):
            engine.touch_viewer()
            if engine.jpg:
                yield b"--f\r\nContent-Type: image/jpeg\r\n\r\n" + engine.jpg + b"\r\n"
            time.sleep(0.04)
    return Response(gen(), mimetype="multipart/x-mixed-replace; boundary=f")


@app.get("/api/stream")
def stream():
    def gen():
        last = 0
        while True:
            s = engine.snapshot(last)
            last = s["seq"]
            yield "data: %s\n\n" % json.dumps(s)
            time.sleep(0.04)
    return Response(gen(), mimetype="text/event-stream", headers={"Cache-Control": "no-store"})


@app.get("/api/settings")
def get_settings():
    return jsonify(settings=settings.data)


@app.post("/api/settings")
def set_settings():
    return jsonify(ok=True, settings=settings.update(request.get_json(silent=True) or {}))


@app.post("/api/tracking")
def tracking():
    if (request.get_json(silent=True) or {}).get("on"):
        engine.start()
    else:
        engine.stop()
    return jsonify(ok=True)


@app.post("/api/mode")
def mode():
    d = request.get_json(silent=True) or {}
    if d.get("mode") == "desktop":
        if d.get("consent") is not True:
            return fail("Explicit consent is required for desktop control")
        try:
            executor.enable_desktop()
        except Exception as e:
            return fail("Desktop control unavailable: %s" % e)
    else:
        executor.disable()
    return jsonify(ok=True, desktop=executor.desktop)


@app.post("/api/emergency")
def emergency():
    engine.emergency()
    return jsonify(ok=True)


@app.post("/api/calibrate")
def calibrate():
    if engine.status != "running":
        return fail("Start tracking first")
    engine.calibrate()
    return jsonify(ok=True)


@app.post("/api/action")
def action():
    name = (request.get_json(silent=True) or {}).get("name")
    if name not in ACTIONS or name == "none":
        return fail("Unknown action")
    if not executor.desktop:
        return fail("Turn on Desktop Control to send browser actions")
    return jsonify(ok=executor.run(name))


@app.post("/api/testscroll")
def testscroll():
    if not executor.desktop:
        return fail("Turn on Desktop Control first")
    threading.Thread(target=executor.test_scroll, args=(settings.data,), daemon=True).start()
    return jsonify(ok=True)


@app.post("/api/open")
def open_():
    try:
        open_url((request.get_json(silent=True) or {}).get("url"))
        return jsonify(ok=True)
    except ValueError as e:
        return fail(str(e))


@app.post("/api/search")
def search():
    d = request.get_json(silent=True) or {}
    try:
        open_url(search_url(d.get("q"), d.get("site")))
        return jsonify(ok=True)
    except ValueError as e:
        return fail(str(e))


@app.post("/api/type")
def type_():
    d = request.get_json(silent=True) or {}
    if not executor.desktop:
        return fail("Turn on Desktop Control to type into other windows")
    try:
        return jsonify(ok=executor.type_text(d.get("text"), bool(d.get("enter"))))
    except ValueError as e:
        return fail(str(e))


if __name__ == "__main__":
    threading.Timer(1.5, lambda: webbrowser.open("http://127.0.0.1:%d" % PORT)).start()
    print("GestureFlow AI running at http://127.0.0.1:%d  (Ctrl+C to quit)" % PORT)
    app.run(host="127.0.0.1", port=PORT, threaded=True)
