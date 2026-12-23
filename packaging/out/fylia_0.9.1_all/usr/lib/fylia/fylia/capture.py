"""Screen capture: shows this computer's screen on the phone.

Fylia tries the ways a desktop offers, best first, and keeps the first one that really gives a picture:

  Windows        Pillow's grabber, then mss
  macOS          the screencapture tool
  Linux, X11     mss (ships inside Fylia), then Pillow, then scrot/maim/import
  Linux, Wayland the desktop's ScreenCast portal through a small helper process (castd.py): GNOME, KDE, Cosmic and more.
                 Allow it once in the window the desktop shows. Then grim (wlroots), spectacle (KDE).

`SCREEN.jpeg()` returns the next picture as JPEG bytes, or None with `SCREEN.problem()` saying why in plain words.
"""
import io, os, shutil, subprocess, sys, tempfile, threading, time

from .proc import run

WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
WAYLAND = (not WIN and not MAC) and bool(os.environ.get("WAYLAND_DISPLAY")) and os.environ.get("XDG_SESSION_TYPE", "wayland") != "x11"
have = shutil.which

def _pil():
    try:
        from PIL import Image
        return Image
    except ImportError:
        return None

def encode(img, max_width, quality):
    """Shrink a picture to at most max_width pixels wide and compress it as JPEG."""
    img = img.convert("RGB")
    factor = max(1, img.width // max_width)  # an integer reduce is far cheaper than a full resample
    if factor > 1:
        img = img.reduce(factor)
    img.thumbnail((max_width, max_width))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()

def looks_black(img):
    try:
        small = img.convert("RGB").resize((64, 36))
        return all(hi < 6 for _, hi in small.getextrema())
    except Exception:
        return False

# ---------------------------------------------------------------- one-shot grabbers (a picture each time)
class Grabber:
    name = "?"
    rect = None  # (left, top, width, height) of what was captured, when the grabber knows

    def available(self):
        return False

    def grab(self):
        """A PIL image of the screen, or None."""
        return None

    def close(self):
        pass

class Mss(Grabber):
    name = "mss"

    def __init__(self):
        self.local = threading.local()

    def available(self):
        try:
            import mss  # noqa: F401
            return _pil() is not None and (WIN or bool(os.environ.get("DISPLAY")))
        except Exception:
            return False

    def grab(self):
        import mss
        sct = getattr(self.local, "sct", None)
        if sct is None:
            sct = self.local.sct = mss.mss()
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        self.rect = (mon["left"], mon["top"], mon["width"], mon["height"])
        shot = sct.grab(mon)
        return _pil().frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def close(self):
        sct = getattr(self.local, "sct", None)
        self.local.sct = None
        if sct:
            try:
                sct.close()
            except Exception:
                pass

class PilGrab(Grabber):
    name = "pillow"

    def available(self):
        try:
            from PIL import ImageGrab  # noqa: F401
            return WIN or MAC or bool(os.environ.get("DISPLAY"))
        except Exception:
            return False

    def grab(self):
        from PIL import ImageGrab
        img = ImageGrab.grab()
        self.rect = (0, 0, img.width, img.height)
        return img

class ToolGrab(Grabber):
    """A command-line screenshot tool that writes an image file."""
    def __init__(self, name, exe, args):
        self.name, self.exe, self.args = name, exe, args

    def available(self):
        if not WIN and not MAC and not WAYLAND and not os.environ.get("DISPLAY") and self.exe in ("scrot", "maim", "import"):
            return False
        return bool(have(self.exe)) and _pil() is not None

    def grab(self):
        fd, path = tempfile.mkstemp(suffix=".png", prefix="fylia-")
        os.close(fd)
        try:
            if run([self.exe] + [a.replace("{out}", path) for a in self.args], timeout=6) is None and not os.path.getsize(path):
                return None
            img = _pil().open(path)
            img.load()
            self.rect = (0, 0, img.width, img.height)
            return img
        except (OSError, ValueError):
            return None
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

class Grim(Grabber):
    name = "grim"

    def available(self):
        return bool(have("grim")) and _pil() is not None

    def grab(self):
        raw = run(["grim", "-t", "ppm", "-"], timeout=6)
        if not raw:
            return None
        img = _pil().open(io.BytesIO(raw))
        self.rect = (0, 0, img.width, img.height)
        return img

# ---------------------------------------------------------------- continuous stream (Wayland portal)
def _python_with(module):
    """A Python that can import `module`: ours, or the system's (a virtual environment may hide system packages)."""
    for exe in dict.fromkeys([sys.executable, "/usr/bin/python3", "/usr/local/bin/python3"]):
        if exe and os.path.exists(exe) and run([exe, "-I", "-c", f"import {module}"], timeout=8) is not None:
            return exe
    return None

_gst_plugin_cache = {}

def gst_has(element):
    if element not in _gst_plugin_cache:
        _gst_plugin_cache[element] = bool(have("gst-inspect-1.0")) and run(["gst-inspect-1.0", element], timeout=10) is not None
    return _gst_plugin_cache[element]

class PortalCast(Grabber):
    name = "portal"
    streaming = True

    def __init__(self):
        self.proc, self.latest, self.seq = None, b"", 0
        self.cond = threading.Condition()
        self.waiting_prompt, self.error, self.ready = False, "", False
        self.width, self.quality, self.fps = 1280, 55, 6

    def available(self):
        return bool(WAYLAND and have("gst-launch-1.0") and gst_has("pipewiresrc") and gst_has("jpegenc") and _python_with("gi"))

    @staticmethod
    def missing():
        gaps = []
        if not _python_with("gi"):
            gaps.append("python3-gi")
        if not have("gst-launch-1.0"):
            gaps.append("gstreamer1.0-tools")
        elif not gst_has("pipewiresrc"):
            gaps.append("gstreamer1.0-pipewire")
        elif not gst_has("jpegenc"):
            gaps.append("gstreamer1.0-plugins-good")
        return gaps

    def start(self, width, quality):
        if self.proc and self.proc.poll() is None:
            return
        self.width, self.quality = width, quality
        self.latest, self.error, self.ready, self.waiting_prompt = b"", "", False, False
        py = _python_with("gi")
        env = dict(os.environ, FYLIA_CAST_TOKEN=str(_token_file()))
        self.proc = subprocess.Popen([py, "-m", "fylia.castd", str(width), str(self.fps), str(quality)],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                     cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        threading.Thread(target=self._read_frames, args=(self.proc,), daemon=True).start()
        threading.Thread(target=self._read_notes, args=(self.proc,), daemon=True).start()

    def _read_frames(self, proc):
        buf = bytearray()
        while True:
            chunk = proc.stdout.read1(65536)
            if not chunk:
                break
            buf += chunk
            while True:
                end = buf.find(b"\xff\xd9")
                if end < 0:
                    break
                frame, buf = bytes(buf[:end + 2]), buf[end + 2:]
                start = frame.find(b"\xff\xd8")
                if start >= 0:
                    with self.cond:
                        self.latest, self.seq = frame[start:], self.seq + 1
                        self.ready = True
                        self.waiting_prompt = False
                        self.cond.notify_all()
        with self.cond:
            self.cond.notify_all()

    def _read_notes(self, proc):
        import json
        for line in proc.stderr:
            kind, _, rest = line.decode("utf-8", "replace").strip().partition(" ")
            try:
                data = json.loads(rest) if rest else {}
            except ValueError:
                data = {}
            if kind == "prompt":
                self.waiting_prompt = True
            elif kind == "info" and data.get("w"):
                self.rect = (int(data.get("x", 0)), int(data.get("y", 0)), int(data["w"]), int(data["h"]))
            elif kind == "error":
                self.error = str(data.get("why", "failed"))
                with self.cond:
                    self.cond.notify_all()

    def alive(self):
        return bool(self.proc and self.proc.poll() is None)

    def next_frame(self, seen, timeout):
        """Wait for a picture newer than `seen`. Returns (jpeg, seq) or (None, seen)."""
        with self.cond:
            self.cond.wait_for(lambda: self.seq != seen or not self.alive(), timeout)
            return (self.latest, self.seq) if self.seq != seen else (None, seen)

    def close(self):
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
        self.ready = False

def _token_file():
    from . import system
    d = system.config_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / "cast-token"

# ---------------------------------------------------------------- the front door
class Screen:
    def __init__(self):
        self.lock = threading.Lock()
        self.chosen = None
        self.last_problem = ""
        self.rect = None
        self.cast = PortalCast()
        self._seen = -1
        self._last_grab = None
        self._plan = None

    # which ways exist on this computer, best first
    def plan(self):
        if self._plan is None:
            self._plan = self._make_plan()
        return self._plan

    def _make_plan(self):
        if WIN:
            order = [PilGrab(), Mss()]
        elif MAC:
            order = [ToolGrab("screencapture", "screencapture", ["-x", "-t", "png", "{out}"])]
        elif WAYLAND:
            order = [self.cast, Grim(), ToolGrab("spectacle", "spectacle", ["-b", "-n", "-f", "-o", "{out}"]), Mss()]
        else:
            order = [Mss(), PilGrab(), ToolGrab("scrot", "scrot", ["-o", "{out}"]), ToolGrab("maim", "maim", ["{out}"]),
                     ToolGrab("import", "import", ["-window", "root", "{out}"])]
        return order

    def explain(self):
        """Why no way is available, in words a person can act on, plus the id of the one-click fix."""
        if _pil() is None:
            return "Fylia needs the Pillow picture library to share the screen.", "screen"
        if WAYLAND:
            gaps = PortalCast.missing()
            if gaps:
                return ("This desktop uses Wayland, which asks for permission before sharing the screen. "
                        "Fylia needs " + ", ".join(gaps) + " for that."), "screen"
            return ("Your desktop did not give Fylia a picture. When it asks to share the screen, choose Share. "
                    "If it never asked, log out and pick the 'on Xorg' session at the login screen."), ""
        if not WIN and not MAC and not os.environ.get("DISPLAY"):
            return "No display was found. Start Fylia from your desktop, not from a text terminal.", ""
        return "This computer would not let Fylia capture the screen.", ""

    def status(self):
        usable = [g.name for g in self.plan() if g.available()]
        if usable:
            return {"ok": True, "method": (self.chosen.name if self.chosen else usable[0]), "problem": self.last_problem, "fix": ""}
        problem, fix = self.explain()
        return {"ok": False, "method": "", "problem": problem, "fix": fix}

    def problem(self):
        return self.last_problem or self.explain()[0]

    def prompting(self):
        return bool(self.chosen is self.cast and self.cast.waiting_prompt)

    def _choose(self, width, quality):
        """Find the first way that produces a real picture."""
        for g in self.plan():
            if not g.available():
                continue
            if getattr(g, "streaming", False):
                g.start(width, quality)
                self.chosen = g
                return g
            try:
                img = g.grab()
            except Exception as e:
                self.last_problem = f"{g.name}: {e}"
                g.close()
                continue
            if img is not None and not looks_black(img):
                self.chosen, self.rect = g, g.rect
                self.last_problem = ""
                self._last_grab = img
                return g
            g.close()
        self.chosen = None
        return None

    def jpeg(self, width=1280, quality=55):
        """The screen right now as JPEG bytes (for a streaming way: the next new picture), or None."""
        with self.lock:
            g = self.chosen or self._choose(width, quality)
            if g is None:
                self.last_problem = self.explain()[0]
                return None
        if getattr(g, "streaming", False):
            if not g.alive() and not g.ready:
                self.last_problem = ("Screen sharing was not allowed on the computer." if g.error == "cancelled"
                                     else "The desktop's screen sharing did not start" + (f" ({g.error})." if g.error else "."))
                g.close()
                self.chosen = None
                return None
            deadline = time.time() + (90 if g.waiting_prompt or not g.ready else 3)
            while True:
                frame, self._seen = g.next_frame(self._seen, 1.0)
                if frame:
                    self.rect = g.rect
                    return frame
                if not g.alive():
                    self.last_problem = "Screen sharing stopped on the computer."
                    g.close()
                    self.chosen = None
                    return None
                if time.time() > deadline:
                    return b""  # nothing new yet: the caller treats an empty picture as "screen unchanged"
        try:
            img, self._last_grab = (self._last_grab or g.grab()), None
            self.rect = g.rect
            sig = img.reduce(8).tobytes()          # a tiny copy: far cheaper than compressing the whole picture
            if sig == getattr(self, "_sig", None) and getattr(self, "_sig_size", None) == (width, quality):
                return b""                          # nothing moved: no compression, no sending
            self._sig, self._sig_size = sig, (width, quality)
            return encode(img, width, quality)
        except Exception as e:
            self.last_problem = f"The screen could not be read ({e})."
            g.close()
            self.chosen = None
            return None

    def stop(self):
        """Release the screen: the portal helper ends and the desktop's 'sharing' light goes out."""
        self.cast.close()
        for g in self.plan():
            g.close()
        self.chosen, self._last_grab, self._seen, self._sig = None, None, -1, None

    def still(self, width=2560, quality=85):
        """One picture for a screenshot action, without starting a continuous session when a simpler way exists."""
        for g in self.plan():
            if getattr(g, "streaming", False) or not g.available():
                continue
            try:
                img = g.grab()
            except Exception:
                continue
            if img is not None and not looks_black(img):
                return encode(img, width, quality)
        if self.cast.available():
            self.cast.close()
            frame = self.jpeg(width, quality)
            self.stop()
            return frame or None
        return None

SCREEN = Screen()
