"""Tests for gestures, the send folder and the away-from-home address. No phone, Java or display needed:
python3 features.py"""
import threading, json, sys, tempfile, threading, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop"))
from fylia import core, system, ui, linuxsys

def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        sys.exit(1)

class FakePeer:
    """Records what the hub sends, standing in for a phone."""
    def __init__(self):
        self.id, self.name, self.alive, self.sent = "p1", "Fake", True, []
        self.incoming, self.screen_on = {}, False
    def send(self, header, body=b""):
        self.sent.append((header, body))
        return True

_RUN0, _BACKEND0 = linuxsys._run, linuxsys.input_backend
tmp = Path(tempfile.mkdtemp())
core.DISCOVERY_PORT = 0
hub = core.Hub(tmp / "cfg", tmp / "down", port=0, outbox_dir=tmp / "outbox")

# ---- gestures reach the desktop, and unknown names are ignored ----
calls = []
linuxsys._run = lambda cmd, *a, **k: calls.append(cmd) or b""
linuxsys.input_backend = lambda: "xdotool"
peer = FakePeer()
hub.handle(peer, {"t": "gesture", "name": "workspace_right"}, b"")
check(calls[-1] == ["xdotool", "key", "ctrl+alt+Right"], "three-finger swipe becomes a workspace switch")
hub.handle(peer, {"t": "gesture", "name": "zoom_in"}, b"")
check(calls[-1][:3] == ["xdotool", "keydown", "ctrl"] and "4" in calls[-1], "pinch out becomes Ctrl+scroll up")
hub.handle(peer, {"t": "gesture", "name": "zoom_out"}, b"")
check("5" in calls[-1], "pinch in becomes Ctrl+scroll down")
n = len(calls)
hub.handle(peer, {"t": "gesture", "name": "rm -rf /"}, b"")
hub.handle(peer, {"t": "gesture", "name": None}, b"")
check(len(calls) == n, "unknown gesture names do nothing")
linuxsys.input_backend = lambda: "ydotool"
hub.handle(peer, {"t": "gesture", "name": "switch_next"}, b"")
check(calls[-1] == ["ydotool", "key", "56:1", "15:1", "15:0", "56:0"], "Wayland path presses and releases in order")

linuxsys._run, linuxsys.input_backend = _RUN0, _BACKEND0

# ---- send folder: files go to the phone once they stop changing, then move to .sent ----
peer = FakePeer()
hub.peers["p1"] = peer
threading.Thread(target=hub._watch_outbox, daemon=True).start()
box = hub.outbox
for _ in range(30):
    if box.exists():
        break
    time.sleep(0.1)
(box / "photo.jpg").write_bytes(b"x" * 500_000)
(box / ".hidden").write_bytes(b"no")
(box / "half.part").write_bytes(b"no")
time.sleep(0.5)
check(not any(h["t"] == "file_start" for h, _ in peer.sent), "a file still being written is not sent yet")
for _ in range(60):
    if any(h["t"] == "file_end" for h, _ in peer.sent):
        break
    time.sleep(0.1)
starts = [h for h, _ in peer.sent if h["t"] == "file_start"]
got = b"".join(b for h, b in peer.sent if h["t"] == "file_chunk")
ends = [h for h, _ in peer.sent if h["t"] == "file_end"]
check(len(starts) == 1 and starts[0]["name"] == "photo.jpg" and starts[0]["size"] == 500_000, "dropped file is announced to the phone")
check(got == b"x" * 500_000 and ends and ends[0]["ok"], "the whole file arrives intact")
time.sleep(0.3)
check(not (box / "photo.jpg").exists() and (box / ".sent" / "photo.jpg").exists(), "sent file moves to .sent")
check(len(starts) == 1 and (box / ".hidden").exists() and (box / "half.part").exists(), "hidden and partial files are left alone")

# ---- away-from-home address ----
system.remote_ip = lambda: ""
hub._remote = ("", 0)
check(hub.pairing()["remote"] is None, "no remote address when none is configured")
system.remote_ip = lambda: "100.64.0.9"
hub._remote = ("", 0)
r = hub.pairing()["remote"]
check(r and r["ip"] == "100.64.0.9" and r["link"].startswith("fylia://pair?h=100.64.0.9&p=%d&c=" % hub.port), "pairing link can use the remote address")
check(hub.pairing()["code"].replace("-", "") in r["link"], "remote link carries the same one-time code")

# ---- dashboard exposes it, token still required ----
server, url = ui.make_server(hub, 0)
threading.Thread(target=server.serve_forever, daemon=True).start()
base, token = url.split("/?k=")
data = json.load(urllib.request.urlopen(base + "/state?k=" + token))
check(data["pairing"]["remote"]["ip"] == "100.64.0.9" and "h=100.64.0.9" in data["pairing"]["remote"]["link"], "state carries the remote block")
check(data["outbox"] == str(box), "state tells the dashboard where the send folder is")
page = urllib.request.urlopen(base + "/?k=" + token).read().decode()
check('id="drop"' in page and "fly(" in page, "dashboard serves the drop target")

# ================= v0.4: CPU, handover, studio, masterkey, screen =================
import os, stat, subprocess
from fylia import handover as hmod, masterkey as mk, studio as st

bindir = tmp / "bin"; bindir.mkdir()
log = tmp / "calls.log"
def fake(name, body):
    p = bindir / name
    p.write_text("#!/bin/sh\n" + body)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
fake("pactl", f'echo "pactl $@" >> {log}\ncase "$1" in load-module) echo $RANDOM;; list) ;; esac\nexit 0')
fake("pacat", f'echo "pacat $@" >> {log}\ncat > {tmp}/mic.pcm')
fake("ffmpeg", f'echo "ffmpeg $@" >> {log}\ncat >> {tmp}/cam.mjpg')
fake("nice", 'shift; shift; exec "$@"')
btstate = tmp / "bt.state"; btstate.write_text("yes")
fake("bluetoothctl", f'''echo "bt $@" >> {log}
case "$1" in
 devices) echo "Device AA:BB:CC:DD:EE:FF Fake Buds";;
 info) printf "Name: Fake Buds\\nPaired: yes\\nConnected: $(cat {btstate})\\n\\tUUID: Audio Sink (0000110b-0000-1000-8000-00805f9b34fb)\\n";;
 show) echo "Powered: yes";;
 disconnect) echo no > {btstate};;
 connect) echo yes > {btstate};;
esac
exit 0''')
os.environ["PATH"] = str(bindir) + os.pathsep + os.environ["PATH"]
calls = lambda: log.read_text() if log.exists() else ""

# ---- phone as microphone ----
check(st.level(b"\x00\x00" * 800) == 0 and st.level((b"\xff\x3f" * 800)) > .5, "loudness meter tells silence from sound")
peer = FakePeer(); hub.peers["p1"] = peer
hub.handle(peer, {"t": "mic_chunk", "rate": 16000}, b"\x10\x20" * 640)
hub.handle(peer, {"t": "mic_chunk", "rate": 16000}, b"\x30\x40" * 640)
time.sleep(.3)
check("module-null-sink" in calls() and "module-remap-source" in calls() and "pacat --playback --device=fylia_mic" in calls(), "virtual microphone is created")
check(hub.studio.snapshot()["mic"]["on"], "dashboard state says the mic is live")
hub.handle(peer, {"t": "mic_stop"}, b"")
time.sleep(.3)
pcm = (tmp / "mic.pcm").read_bytes()
check(b"\x10\x20" * 100 in pcm and set(pcm) <= {0x00, 0x10, 0x20, 0x30, 0x40}, "phone audio reaches the virtual microphone intact (jitter buffer may add silence)")
check("unload-module" in calls() and not hub.studio.mic_on, "virtual microphone is removed again when the phone stops")

# ---- phone as webcam ----
st.VirtualCam.find_device = staticmethod(lambda: "/dev/video99")
hub.studio.cam.native_fail = 3   # this test is about the ffmpeg fallback route; the direct route is tested in v06
hub.handle(peer, {"t": "cam_frame", "rot": 0}, b"\xff\xd8frameA\xff\xd9")
time.sleep(.4)  # let the first ffmpeg actually start before turning the phone
hub.handle(peer, {"t": "cam_frame", "rot": 90}, b"\xff\xd8frameB\xff\xd9")
for _ in range(30):
    c = calls()
    if "transpose=1" in c: break
    time.sleep(.1)
time.sleep(.3)
c = calls()
check("-f v4l2 /dev/video99" in c and "transpose=1" in c, "frames go to the virtual camera, and a turned phone is straightened")
starts = [l for l in c.splitlines() if l.startswith("ffmpeg ")]
check(len(starts) == 2, f"ffmpeg restarts only when the rotation changes ({len(starts)} starts)")
check(hub.studio.snapshot()["cam"]["on"] and hub.studio.frame.endswith(b"\xff\xd9"), "preview has the latest frame")
hub.handle(peer, {"t": "cam_stop"}, b"")
check(not hub.studio.cam_on and hub.studio.frame == b"", "camera stops cleanly")
check(hub.studio.request("mic", True) == "" and peer.sent[-1][0] == {"t": "mic_req", "on": True}, "dashboard can ask the phone to start the mic")

# ---- automatic headphone handover ----
hmod.SETTLE = hmod.COOLDOWN = 0; hmod.RETRIES = 3
log.write_text("")
hub.handover.cfg = {"enabled": True}
MAC = "AA:BB:CC:DD:EE:FF"
class PhonePeer(FakePeer):
    """A phone that obeys: connects the headphones when asked, lets go when told. cooperative=False makes it refuse."""
    cooperative = True
    def send(self, header, body=b""):
        super().send(header, body)
        t = header.get("t")
        if self.cooperative and t in ("bt_connect", "bt_release"):
            on = t == "bt_connect"
            threading.Timer(0.2, lambda: hub.handover.on_phone_state(
                {"on": True, "devices": [{"mac": MAC, "name": "Fake Buds", "connected": on}]})).start()
        return True
peer = PhonePeer(); hub.peers["p1"] = peer
# before the phone says anything, the app must say what to do
hub.handover.pc_devices(fresh=True)
st0 = hub.handover.status()
check(not st0["ready"] and "phone" in st0["next"].lower(), "without the phone's Bluetooth info it says what to do next")
hub.handover.on_phone_state({"on": True, "devices": [{"mac": MAC, "name": "Fake Buds", "connected": False}]})
st1 = hub.handover.status()
check(st1["ready"] and st1["with"] == "computer" and st1["name"] == "Fake Buds" and all(x["ok"] for x in st1["steps"]), "once both sides know them it knows where the headphones are")
hub.handover.on_phone_state({"on": True, "devices": []})
st2 = hub.handover.status()
check(not st2["ready"] and "Fake Buds" in st2["next"] and "phone" in st2["next"].lower(), "headphones paired only with the computer: it says to pair them with the phone")
hub.handover.on_phone_state({"on": True, "devices": [{"mac": MAC, "name": "Fake Buds", "connected": False}]})
hub.handle(peer, {"t": "call", "state": "ringing", "number": "123"}, b"")
time.sleep(.5)
check(hub.handover.held is None and "bt disconnect" not in calls(), "an incoming call no longer moves Bluetooth headphones (removed in 0.8)")
# a phone that refuses must not leave the headphones lost: they come back to the computer
hmod_wait = hub.handover._wait_phone
hub.handover._wait_phone = lambda mac, connected, seconds: hmod_wait(mac, connected, 1)
peer.cooperative = False
hub.handover.on_phone_state({"on": True, "devices": [{"mac": MAC, "name": "Fake Buds", "connected": False}]})
log.write_text(""); btstate.write_text("yes")
msg = hub.handover.move("phone")
check(not hub.handover.held and "unblock" in calls() and "connect" in calls().split("unblock")[-1] and "phone" in msg.lower(), "if the phone cannot take them they are given back, and it says why")
peer.cooperative = True; hub.handover._wait_phone = hmod_wait

# ---- masterkey ----
ids = [a["id"] for a in hub.masterkey.listing()]
check({"lock", "mute", "screenshot", "sleep", "reboot", "poweroff"} <= set(ids), "built-in actions are offered")
hub.masterkey.path.write_text(json.dumps([
    {"id": "hello", "label": "Say hi", "run": ["sh", "-c", f"echo hi > {tmp}/hi.txt"]},
    {"id": "Bad Id!", "label": "x", "run": ["true"]}, {"id": "norun", "label": "x"}, {"id": "str", "label": "x", "run": "rm -rf /"}]))
ids = [a["id"] for a in hub.masterkey.listing()]
check("x-hello" in ids and not any(i in ids for i in ("x-Bad Id!", "x-norun", "x-str")), "only well-formed custom actions are accepted")
check(all("run" not in a for a in hub.masterkey.listing()), "the phone never sees the commands, only names")
hub.masterkey.last = 0
check(hub.masterkey.run("poweroff", False).startswith("Confirm"), "dangerous actions refuse to run without confirmation")
hub.masterkey.last = 0
check(hub.masterkey.run("nope", True).startswith("That action"), "unknown action ids do nothing")
hub.masterkey.last = 0
hub.masterkey.run("x-hello", False); time.sleep(.4)
check((tmp / "hi.txt").exists(), "a custom action runs on the computer")
check(hub.masterkey.run("x-hello", False) == "Slow down a little", "actions are rate limited")
from fylia.capture import SCREEN
SCREEN.still = lambda *a, **k: b"\xff\xd8shot\xff\xd9"
hub.masterkey.last = 0
peer.sent.clear()
hub.handle(peer, {"t": "action", "id": "screenshot"}, b"")
time.sleep(.4)
check(any(h["t"] == "file_start" and h["name"].startswith("Screenshot-") for h, _ in peer.sent), "screenshot action sends the picture to the phone")
check(peer.sent[-1][0]["t"] == "result", "the phone is told what happened")

# ---- screen sharing: scrolling and a CPU budget ----
import threading as th
class ScreenPeer(FakePeer):
    def __init__(self):
        super().__init__(); self.screen_ack = th.Event(); self.screen_on = False; self.frames = 0
    def send(self, header, body=b""):
        if header["t"] == "screen_frame":
            self.frames += 1; self.screen_ack.set()
        return True
sp = ScreenPeer(); sp.screen_on = True
calls_list = []
linuxsys._run = lambda cmd, *a, **k: calls_list.append(cmd) or b""
linuxsys.input_backend = lambda: "xdotool"
hub.handle(sp, {"t": "screen_scroll", "dy": 3, "dx": -2}, b"")
check(["xdotool", "click", "--repeat", "3", "5"] in calls_list and ["xdotool", "click", "--repeat", "2", "6"] in calls_list, "dragging on the shared screen scrolls both ways")
hub.handle(sp, {"t": "screen_scroll", "dy": 999}, b"")
check(["xdotool", "click", "--repeat", "10", "5"] in calls_list, "a wild scroll amount is capped")
hub.handle(sp, {"t": "screen_scroll", "dy": 3}, b"")
sp.screen_on = False
n = len(calls_list); hub.handle(sp, {"t": "screen_scroll", "dy": 3}, b"")
check(len(calls_list) == n, "scrolling does nothing unless the phone is viewing the screen")
sp = ScreenPeer(); sp.screen_on = False
system.screenshot_jpeg = lambda *a, **k: b"\xff\xd8same\xff\xd9"
hub._screen(sp, True); time.sleep(1.5); sp.screen_on = False
check(sp.frames == 1, "an unchanged screen is sent once, not over and over")
tick = [0]
def busy(*a, **k):
    end = time.perf_counter() + .02
    while time.perf_counter() < end: pass
    tick[0] += 1
    return b"\xff\xd8" + str(tick[0]).encode() + b"\xff\xd9"
system.screenshot_jpeg = busy
sp = ScreenPeer(); c0, t0 = time.process_time(), time.perf_counter()
hub._screen(sp, True); time.sleep(3); sp.screen_on = False; sp.screen_ack.set()
use = (time.process_time() - c0) / (time.perf_counter() - t0)
check(use < .35, f"worst-case screen sharing stays near a fifth of one core (measured {use*100:.0f}%)")
check(sp.frames >= 8, f"and still delivers a smooth picture ({sp.frames} frames in 3 s)")
hub.peers.clear(); polls = []
system.clip_get = lambda: polls.append(1)
th.Thread(target=hub._watch_clipboard, daemon=True).start(); time.sleep(2.8)
check(len(polls) == 1, "with no phone connected the clipboard watcher does no work at all")


# ---- update request and phone location ----
class _Sh:
    apk = True
    def start(self): return True
    def info(self): return {"url": "http://10.0.0.2:47803/Fylia.apk"}
hub.share = _Sh(); peer.sent.clear()
hub.handle(peer, {"t": "update_req"}, b"")
check(peer.sent and peer.sent[-1][0]["t"] == "update_url" and peer.sent[-1][0]["url"].endswith("Fylia.apk"), "phone can ask the computer for the update file")
hub.share = _Sh(); hub.share.apk = None; peer.sent.clear()
hub.handle(peer, {"t": "update_req"}, b"")
check(peer.sent[-1][0]["url"] == "" and peer.sent[-1][0]["why"], "no update file gives a plain reason")
hub.handle(peer, {"t": "loc", "lat": 12.5, "lon": 77.5, "acc": 30, "age": 5}, b"")
check(hub.state.get("loc", {}).get("lat") == 12.5, "phone location is kept for Find my phone")
hub.handle(peer, {"t": "loc", "lat": "x"}, b"")
check(hub.state["loc"]["lat"] == 12.5, "a bad location message is ignored")
print("ALL PASSED")
import os; os._exit(0)
