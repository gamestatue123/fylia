"""End-to-end test: xvfb-run -a -s "-screen 0 1280x800x24 -noreset" python3 e2e.py

Needs xvfb, xclip, xdotool, a JDK and libandroid-json-org-java."""
import hashlib, io, json, os, subprocess, sys, tempfile, threading, time, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop"))
from fylia import core, system, ui

def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        sys.exit(1)

tmp = Path(tempfile.mkdtemp())
JSON = "/usr/share/java/json-android.jar"
subprocess.run(["javac", "-d", str(tmp / "cls"), "-cp", JSON, str(ROOT / "android/src/com/benzene/fylia/Link.java"),
                str(ROOT / "tests/Client.java")], check=True, capture_output=True)
core.DISCOVERY_PORT = 0
hub = core.Hub(tmp / "cfg", tmp / "downloads", port=0)
server, url = ui.make_server(hub, 0)
hub.start()
threading.Thread(target=server.serve_forever, daemon=True).start()
base, token = url.split("/?k=")

def post(path, data, headers):
    req = urllib.request.Request(base + path, data=data, headers=headers, method="POST")
    try:
        return urllib.request.urlopen(req).status
    except urllib.error.HTTPError as e:
        return e.code

check(post("/action", b'{"action":"ring"}', {}) == 403, "dashboard rejects requests without the token")
check(post("/action", b'{"action":"ring"}', {"X-Fylia": token, "Host": "evil.example"}) == 403,
      "dashboard rejects a foreign Host header")
subprocess.run(["xdotool", "mousemove", "100", "100"], check=True)

client = subprocess.Popen(["java", "-cp", f"{tmp/'cls'}:{JSON}", "Client", str(hub.port), hub.pairing()["code"]],
                          stdout=subprocess.PIPE, text=True)
payload = os.urandom(20 * 1024 * 1024)
digest = ""
for line in client.stdout:
    line = line.rstrip()
    if line.startswith(("PASS", "FAIL")):
        print(line, flush=True)
    if line == "READY":
        time.sleep(0.3)
        system.clip_set("from the computer")
        check(post("/send?name=down.bin", payload, {"X-Fylia": token}) == 200, "computer sends a 20 MB file")
        time.sleep(1.5)
        post("/action", json.dumps({"action": "notif_dismiss", "key": "k1"}).encode(), {"X-Fylia": token})
    if line.startswith("GOT"):
        _, size, digest = line.split()
        check(int(size) == len(payload) and digest == hashlib.sha256(payload).hexdigest(), "phone got the file intact")
        pos = subprocess.run(["xdotool", "getmouselocation"], capture_output=True, text=True).stdout
        check("x:125 y:110" in pos, "phone trackpad moves the mouse")
        saved = tmp / "downloads" / "up.bin"
        check(saved.exists() and saved.stat().st_size == 128 * 196608, "phone upload saved, path traversal stripped")
        check(hub.state["battery"] == {"level": 77, "charging": True}, "battery status arrives")
check(client.wait(30) == 0, "client finished cleanly")
check(any(h["text"] == "Clipboard received from phone" for h in hub.history), "phone clipboard reaches computer")
print("ALL PASSED")
os._exit(0)
