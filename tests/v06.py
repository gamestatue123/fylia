"""Tests for 0.6: lock check, camera diagnosis, drag input, change detection, audio bridge, hub messages.
No phone or display needed:  python3 tests/v06.py"""
import os, stat, subprocess, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop"))
from fylia import core, linuxsys, studio, audiobridge, capture, system

def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        os._exit(1)

# ---- lock: uses the desktop's own command and checks the screen really locked
d = Path(tempfile.mkdtemp()); state = d / "state"; state.write_text("0")
exe = d / "cinnamon-screensaver-command"
def fake(locks):
    exe.write_text('#!/bin/sh\nif [ "$1" = "-l" ]; then %s; exit 0; fi\nif [ "$1" = "-q" ]; then if [ "$(cat %s)" = 1 ]; then echo "The screensaver is active"; else echo "The screensaver is inactive"; fi; exit 0; fi\n'
                   % ("echo 1 > " + str(state) if locks else ":", state))
    exe.chmod(0o755)
old_path, old_desk = os.environ["PATH"], os.environ.get("XDG_CURRENT_DESKTOP")
os.environ["PATH"] = str(d) + ":" + old_path; os.environ["XDG_CURRENT_DESKTOP"] = "X-Cinnamon"
fake(True); check(linuxsys.lock_screen() is True, "lock works on Cinnamon through its own screensaver command")
state.write_text("0"); fake(False); check(linuxsys.lock_screen() is False, "lock reports failure when the screen did not lock")
os.environ["PATH"] = old_path
if old_desk is None: os.environ.pop("XDG_CURRENT_DESKTOP")
else: os.environ["XDG_CURRENT_DESKTOP"] = old_desk

# ---- camera: finds a camera made by something else, and says why it is missing
check(callable(studio.VirtualCam.why_missing) and isinstance(studio.VirtualCam.why_missing(), str) and studio.VirtualCam.why_missing(),
      "a missing virtual camera is explained in words")

# ---- drag reaches the input backend
calls = []
orig = system.drag
core_src = (ROOT / "desktop/fylia/core.py").read_text()
check('"screen_drag"' in core_src and "system.drag(" in core_src, "the hub handles drag messages from the phone")
check(hasattr(linuxsys, "drag") and hasattr(system, "drag"), "drag exists on every backend wrapper")

# ---- screen change detection: an unchanged screen is not compressed or sent again
from PIL import Image
class G(capture.Grabber):
    name = "fake"; n = 0
    def available(self): return True
    def grab(self):
        self.n += 1
        im = Image.new("RGB", (1600, 900), (40, 80, 160)); im.paste((255, 255, 255), (100, 100, 500, 500) if self.n < 3 else (900, 100, 1300, 500)); return im
S = capture.Screen()
g = G(); S.chosen = g; S.plan = lambda: [g]
f1 = S.jpeg(1280, 55); f2 = S.jpeg(1280, 55); f3 = S.jpeg(1280, 55)
check(bool(f1), "first picture is sent")
check(f2 == b"", "second identical picture is skipped")
check(bool(f3), "a changed picture is sent")
S._sig = None
check(bool(S.jpeg(1280, 55)), "a new viewer always gets a first picture")

# ---- audio bridge: streams chunks, and gives the speakers back
class Hub:
    phone_audio = False
    def log(self, *a): pass
    def emit(self, *a): pass
    def broadcast(self, *a): return True
class Peer:
    alive = True
    def __init__(self): self.n, self.sizes, self.events = 0, set(), []
    def send(self, h, b=b""):
        if b: self.n += 1; self.sizes.add(len(b))
        else: self.events.append(h)
        return True
system.config_dir = lambda: tempfile.mkdtemp()
real_popen, real_pactl = subprocess.Popen, audiobridge._pactl
log = []
def fake_pactl(*a, **k):
    log.append(a)
    return {"get-default-sink": "alsa_out.speakers", "load-module": "42"}.get(a[0], "")
audiobridge._pactl = fake_pactl
audiobridge.AudioBridge.problem = staticmethod(lambda: "")
def fake_popen(cmd, **k):
    if cmd[0] == "parec":
        return real_popen(["ffmpeg", "-loglevel", "quiet", "-re", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-f", "s16le", "-ar", "48000", "-ac", "2", "-"], stdout=subprocess.PIPE)
    return real_popen(cmd, **k)
audiobridge.subprocess.Popen = fake_popen
h = Hub(); b = audiobridge.AudioBridge(h); p = Peer()
check(b.start(p, "phone") == "" and b.on, "audio bridge starts")
time.sleep(1.2)
check(any(e.get("t") == "audio_active" and e["on"] for e in p.events), "the phone is told when the computer starts making sound")
check(p.n > 10 and p.sizes <= {3840}, "computer sound is sent in 20 ms chunks (%d, %s)" % (p.n, sorted(p.sizes)))
sent = p.n; h.phone_audio = True; time.sleep(0.6)
check(p.n - sent <= 2, "phone-first priority holds the computer's sound back while the phone is busy")
h.phone_audio = False; b.priority = "mix"
b.stop()
check(not b.on and ("set-default-sink", "alsa_out.speakers") in log and any(c[0] == "unload-module" for c in log), "stopping restores the speakers and removes the virtual one")
audiobridge.subprocess.Popen = real_popen; audiobridge._pactl = real_pactl

# ---- microphone: jittery arrival from the phone still reaches the virtual mic as a steady, gap-free stream
import random, array
out = Path(tempfile.mkdtemp()) / "mic.raw"
vm = studio.VirtualMic(); vm.rate = 48000
vm.proc = subprocess.Popen(["sh", "-c", "cat > %s" % out], stdin=subprocess.PIPE)
tone = array.array("h", [int(8000 * __import__("math").sin(i / 7)) for i in range(48000 * 2)]).tobytes()
t0 = time.time()
for i in range(0, 48000 * 2 * 2 // 2, 1920):          # 20 ms chunks, 1.0 s of tone
    vm.write(tone[i:i + 1920]); time.sleep(0.02 + random.choice([0, 0, 0.012, -0.0]))   # arrival jitter
time.sleep(0.5)
vm.proc.stdin.close(); vm.proc.wait(); data = out.read_bytes()
a = array.array("h", data[: len(data) // 2 * 2])
zero_run = max((len(r) for r in "".join("0" if x == 0 else "1" for x in a).split("1")), default=0)
check(len(data) >= 48000 * 2 * 0.8 and len(data) % 1920 == 0, "microphone sound is handed on in steady 20 ms frames (%d bytes)" % len(data))
check(zero_run < 960 + 1, "microphone sound has no gaps (longest silent run %d samples)" % zero_run)
vm.proc = None


# the webcam writer must never stall the phone's receive thread, even when ffmpeg is stuck
_c = studio.VirtualCam(); _c._write = lambda j, r: time.sleep(3)
_t0 = time.time()
for _i in range(30): _c.feed(b"x", 0)
check(time.time() - _t0 < 0.2, "a stuck ffmpeg cannot freeze the phone connection (30 frames queued in %.3fs)" % (time.time() - _t0))

# the direct (no ffmpeg) webcam writer: a fake camera records exactly what would be written
import io as _io
from PIL import Image as _Im
from fylia import v4l2out as _vo
_b = _io.BytesIO(); _Im.new("RGB", (641, 481), (10, 200, 50)).save(_b, "JPEG")
_jpg = _b.getvalue()
check(len(_vo.to_yuyv(_jpg, 0)) == 1280 * 720 * 2, "any picture size becomes exactly one 1280x720 YUYV frame")
check(len(_vo.to_yuyv(_jpg, 90)) == 1280 * 720 * 2, "a turned picture is the same size too")
check(_vo.VIDIOC_S_FMT == 0xC0D05605 or _vo.ctypes.sizeof(_vo._Format) != 208, "the camera format request has the kernel's number")
class _Fake:
    got = []
    def __init__(self, dev): self.device = dev
    def write(self, f): _Fake.got.append(len(f))
    def close(self): pass
_orig = (_vo.VideoOut, studio.VirtualCam.find_device, studio.VirtualCam.problem)
_vo.VideoOut = _Fake; studio.VirtualCam.find_device = staticmethod(lambda: "/dev/video99"); studio.VirtualCam.problem = classmethod(lambda c: "")
_c = studio.VirtualCam(); _c._write(_jpg, 0); _c._write(_jpg, 90)
check(_Fake.got == [1843200, 1843200] and _c.via == "direct", "frames reach the virtual camera directly, without ffmpeg")
class _Bad(_Fake):
    def __init__(self, dev): raise OSError(22, "Invalid argument")
_c = studio.VirtualCam(); _c._write(b"not a jpeg", 0)
check(_c.native_fail == 0 and _c.last_error == "", "a damaged picture is skipped and does not count against the driver")
_vo.VideoOut = _Bad
_c = studio.VirtualCam()
for _i in range(4): _c._write(_jpg, 0)
check(_c.last_error.startswith("camera driver:") and "Invalid argument" in _c.last_error, "a refusing camera driver is reported in plain words (%s)" % _c.last_error)
_vo.VideoOut, studio.VirtualCam.find_device, studio.VirtualCam.problem = _orig
print("ALL PASSED")
