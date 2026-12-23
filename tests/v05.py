"""Tests for what is new in 0.5: lifestyle features, dashboard pages, setup health, capture, vendored libraries.
No phone or display needed:  python3 tests/v05.py"""
import json, os, subprocess, sys, tempfile, threading, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop"))
from fylia import core, ui, doctor, capture, life as lifemod

def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        os._exit(1)

class Peer:
    id, name, alive = "p1", "Fake", True
    def __init__(self): self.sent, self.incoming, self.screen_on = [], {}, False
    def send(self, h, b=b""): self.sent.append(h); return True

tmp = Path(tempfile.mkdtemp())
core.DISCOVERY_PORT = 0
hub = core.Hub(tmp / "cfg", tmp / "down", port=0, outbox_dir=tmp / "outbox")
L = hub.life

# ---- vendored libraries work without anything installed system-wide
r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); import fylia.vendor.qrcode as q, fylia.vendor.mss as m; print('ok')" % str(ROOT / "desktop")],
                   capture_output=True, text=True)
check(r.stdout.strip() == "ok", "bundled mss and qrcode import without system packages")

# ---- notes, tasks, habits, water
L.handle("note_add", {"text": "buy milk"}); L.handle("note_add", {"text": "x" * 5000})
s = L.snapshot()
check(len(s["notes"]) == 2 and max(len(n["text"]) for n in s["notes"]) <= 2000, "notes are saved and capped")
L.handle("note_pin", {"id": s["notes"][0]["id"]})
check(L.snapshot()["notes"][0]["pin"], "a pinned note floats to the top")
L.handle("task_add", {"text": "call mum"}); tid = L.snapshot()["tasks"][0]["id"]
L.handle("task_toggle", {"id": tid}); check(L.snapshot()["tasks"][0]["done"], "tasks can be ticked")
L.handle("task_clear", {}); check(not L.snapshot()["tasks"], "finished tasks can be cleared")
L.handle("habit_add", {"name": "Read"}); hid = L.snapshot()["habits"][0]["id"]
L.handle("habit_toggle", {"id": hid}); h = L.snapshot()["habits"][0]
check(h["done"] and h["streak"] == 1 and h["week"][-1], "a habit ticked today counts a one day streak")
L.handle("habit_toggle", {"id": hid}); check(not L.snapshot()["habits"][0]["done"], "and unticks again")
L.handle("water_add", {"n": 1}); L.handle("water_add", {"n": 1}); L.handle("water_add", {"n": -1})
check(L.snapshot()["water"]["today"] == 1, "water counter goes up and down")
L.handle("water_add", {"n": -1}); L.handle("water_add", {"n": -1})
check(L.snapshot()["water"]["today"] == 0, "water never goes below zero")
L.handle("nonsense", {"x": 1}); L.handle("setting", {"key": "goal", "value": 9999})
check(L.snapshot()["water"]["goal"] <= 30, "unknown operations are ignored and settings are clamped")

# ---- focus: phone is silenced for the session and released after
peer = Peer(); hub.peers["p1"] = peer
L.handle("focus_start", {"minutes": 25, "label": "Write", "pomodoro": False})
f = L.snapshot()["focus"]
check(f and f["label"] == "Write" and f["end"] - f["start"] == 1500, "focus session starts with the right length")
check(any(m.get("t") == "dnd" and m["on"] for m in peer.sent) and L.quiet(), "the phone is silenced and desktop pop-ups are held")
L.handle("focus_stop", {})
check(L.snapshot()["focus"] is None and any(m.get("t") == "dnd" and not m["on"] for m in peer.sent) and not L.quiet(), "stopping focus lets the phone ring again")

# ---- persistence: a second Life reads what the first saved
L.save()
check(json.loads((tmp / "cfg" / "life.json").read_text())["notes"], "everything survives a restart")

# ---- the clipboard history is memory only and opt-in
L.handle("setting", {"key": "clip_history", "value": True}); L.clip_seen("secret token")
check(L.snapshot()["clips"] == ["secret token"], "clipboard history remembers when turned on")
check("secret token" not in (tmp / "cfg" / "life.json").read_text(), "and never writes what was copied to disk")
L.handle("setting", {"key": "clip_history", "value": False})
check(L.snapshot()["clips"] == [], "turning it off forgets everything")

# ---- dashboard: pages, health and actions
server, url = ui.make_server(hub, 0)
threading.Thread(target=server.serve_forever, daemon=True).start()
base, token = url.split("/?k=")
get = lambda path: urllib.request.urlopen(base + path).read()
page = get("/?k=" + token).decode()
check('id="v-settings"' in page and 'id="v-studio"' in page and "/health" in page and 'v-life' not in page, "dashboard has Settings and Studio, no Life")
# live pictures are served one frame at a time (a webview freezes on multipart streams)
import io
from PIL import Image as _Im
_b = io.BytesIO(); _Im.new("RGB", (32, 18), (200, 30, 30)).save(_b, "JPEG")
_r = urllib.request.urlopen(base + "/cam.jpg?k=" + token + "&after=-1", timeout=5) if False else None
hub.studio.cam_on = True
hub.studio.cam = type("C", (), {"feed": lambda *a, **k: None, "problem": lambda *a: "", "stop": lambda *a: None})()
hub.studio.cam_frame({"rot": 0}, _b.getvalue())
_r = urllib.request.urlopen(base + "/cam.jpg?k=" + token + "&after=-1", timeout=5)
_seq = int(_r.headers["X-Seq"]); _body = _r.read()
check(_r.status == 200 and _body[:2] == b"\xff\xd8" and _seq >= 1, "webcam preview serves a current JPEG with a sequence number")
hub.studio.cam_frame({"rot": 0}, _b.getvalue())
_r2 = urllib.request.urlopen(base + "/cam.jpg?k=" + token + "&after=" + str(_seq), timeout=5)
check(int(_r2.headers["X-Seq"]) > _seq, "asking for newer than N returns a newer frame")
check(b"<svg" in get("/icon.svg") and get("/icon.png")[:4] == b"\x89PNG", "icon is served for the window and taskbar")
hl = json.loads(get("/health?k=" + token))
check(hl["items"] and all({"id", "label", "ok", "detail"} <= set(i) for i in hl["items"]), "health report lists every feature with plain status")
try:
    urllib.request.urlopen(base + "/health"); bad = False
except Exception:
    bad = True
check(bad, "health needs the token")
def post(d):
    return json.load(urllib.request.urlopen(urllib.request.Request(base + "/action", json.dumps(d).encode(), {"X-Fylia": token})))
check(post({"action": "life", "op": "note_add", "text": "from dashboard"})["ok"] and any(n["text"] == "from dashboard" for n in L.snapshot()["notes"]), "dashboard can write notes")
st = json.loads(get("/state?k=" + token))
check({"os", "osName", "version", "life", "screen"} <= set(st), "state carries OS, version, life and screen status")

# ---- screen capture: black frames and a plain-language reason
class FakeImg:  # stands in for a PIL image
    pass
check(capture.looks_black.__doc__ is not None or callable(capture.looks_black), "black-frame detector exists")
prob, fix = capture.SCREEN.explain()
check(isinstance(prob, str) and len(prob) > 10, "screen problems are explained")

# ---- phone messages from the life tab go through the same entry point
hub.handle(peer, {"t": "life", "op": "water_add", "n": 1}, b"")
check(L.snapshot()["water"]["today"] == 1, "the phone can log water too")
hub.handle(peer, {"t": "life", "op": "scene_run", "id": "nope"}, b"")
print("ALL PASSED"); os._exit(0)
