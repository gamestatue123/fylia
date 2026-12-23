"""Linux backend: clipboard, mouse, keyboard, media, notifications.

Input works on both X11 and Wayland with no extra program to start:
  X11      talks to the X server directly (XTest through ctypes), falling back to xdotool
  Wayland  writes to a virtual input device (/dev/uinput; Fylia's setup grants access), falling back to ydotool
"""
import ctypes, ctypes.util, fcntl, os, shutil, struct, subprocess, threading, time

from .proc import run as _proc_run

have = shutil.which
WAYLAND = bool(os.environ.get("WAYLAND_DISPLAY")) and os.environ.get("XDG_SESSION_TYPE", "wayland") != "x11"

def _run(cmd, data=None, timeout=3):
    return _proc_run(cmd, data, timeout)

# ---------------------------------------------------------------- clipboard
def _clip_backend():
    gnome = "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "")
    if WAYLAND and have("wl-paste") and not (gnome and have("xclip")):
        return "wl"
    if have("xclip"):
        return "xclip"
    if have("xsel"):
        return "xsel"
    return "wl" if have("wl-paste") else None

def clip_get():
    b = _clip_backend()
    if not b:
        return None
    cmd = {"wl": ["wl-paste", "-n", "-t", "text"], "xclip": ["xclip", "-selection", "clipboard", "-o"],
           "xsel": ["xsel", "-b", "-o"]}[b]
    out = _run(cmd)
    return None if out is None else out.decode("utf-8", "replace")

def clip_set(text):
    b = _clip_backend()
    if not b:
        return
    cmd = {"wl": ["wl-copy"], "xclip": ["xclip", "-selection", "clipboard", "-i"], "xsel": ["xsel", "-b", "-i"]}[b]
    try:  # xclip forks to hold the selection, so its output must not be piped
        subprocess.run(cmd, input=text.encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        pass

# ---------------------------------------------------------------- keys
KEYS = {"left": ("Left", 105), "right": ("Right", 106), "up": ("Up", 103), "down": ("Down", 108),
        "enter": ("Return", 28), "backspace": ("BackSpace", 14), "escape": ("Escape", 1),
        "space": ("space", 57), "tab": ("Tab", 15), "f5": ("F5", 63), "super": ("super", 125),
        "home": ("Home", 102), "end": ("End", 107), "pageup": ("Prior", 104), "pagedown": ("Next", 109),
        "delete": ("Delete", 111)}

# Phone touchpad gestures. Each is a key chord: xdotool names, then evdev codes.
GESTURES = {
    "switch_next": ("alt+Tab", (56, 15)), "switch_prev": ("alt+shift+Tab", (56, 42, 15)),
    "workspace_left": ("ctrl+alt+Left", (29, 56, 105)), "workspace_right": ("ctrl+alt+Right", (29, 56, 106)),
    "desktop": ("super+d", (125, 32)),
}

# US-layout positions for typing without xdotool: char -> (evdev code, needs shift)
_ROW = lambda chars, codes: {c: (k, False) for c, k in zip(chars, codes)}
_CHARS = {}
_CHARS.update(_ROW("1234567890", range(2, 12)))
_CHARS.update(_ROW("qwertyuiop", range(16, 26)))
_CHARS.update(_ROW("asdfghjkl", range(30, 39)))
_CHARS.update(_ROW("zxcvbnm", range(44, 51)))
_CHARS.update({" ": (57, False), "-": (12, False), "=": (13, False), "[": (26, False), "]": (27, False), ";": (39, False),
               "'": (40, False), "`": (41, False), "\\": (43, False), ",": (51, False), ".": (52, False), "/": (53, False),
               "\n": (28, False), "\t": (15, False)})
for _c, _s in zip("!@#$%^&*()", "1234567890"):
    _CHARS[_c] = (_CHARS[_s][0], True)
for _c, _s in zip('_+{}:"~|<>?', "-=[];'`\\,./"):
    _CHARS[_c] = (_CHARS[_s][0], True)
for _c in "abcdefghijklmnopqrstuvwxyz":
    _CHARS[_c.upper()] = (_CHARS[_c][0], True)

# ---------------------------------------------------------------- X11 (XTest)
class XInput:
    """Mouse and keys through the X server's XTest extension: no process is started per movement."""
    def __init__(self):
        x11, xtst = ctypes.util.find_library("X11"), ctypes.util.find_library("Xtst")
        if not (x11 and xtst) or not os.environ.get("DISPLAY"):
            raise OSError("no X11")
        self.x = ctypes.CDLL(x11)
        self.t = ctypes.CDLL(xtst)
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.d = self.x.XOpenDisplay(None)
        if not self.d:
            raise OSError("cannot open the display")
        d = ctypes.c_void_p(self.d)
        self.d = d
        self.x.XFlush.argtypes = [ctypes.c_void_p]
        self.x.XDefaultScreen.argtypes = [ctypes.c_void_p]
        self.x.XDisplayWidth.argtypes = self.x.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.t.XTestFakeRelativeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        self.t.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        self.t.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        self.lock = threading.Lock()

    def size(self):
        s = self.x.XDefaultScreen(self.d)
        return self.x.XDisplayWidth(self.d, s), self.x.XDisplayHeight(self.d, s)

    def move(self, dx, dy):
        with self.lock:
            self.t.XTestFakeRelativeMotionEvent(self.d, dx, dy, 0)
            self.x.XFlush(self.d)

    def move_to(self, px, py):
        with self.lock:
            self.t.XTestFakeMotionEvent(self.d, -1, int(px), int(py), 0)
            self.x.XFlush(self.d)

    def hold(self, n, down):
        with self.lock:
            self.t.XTestFakeButtonEvent(self.d, n, 1 if down else 0, 0)
            self.x.XFlush(self.d)

    def button(self, n, repeat=1):
        with self.lock:
            for _ in range(repeat):
                self.t.XTestFakeButtonEvent(self.d, n, 1, 0)
                self.t.XTestFakeButtonEvent(self.d, n, 0, 0)
            self.x.XFlush(self.d)

_xin = [None, False]

def xinput():
    if not _xin[1]:
        _xin[1] = True
        try:
            _xin[0] = XInput()
        except (OSError, AttributeError):
            _xin[0] = None
    return _xin[0]

# ---------------------------------------------------------------- Wayland (uinput)
EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0, 1, 6, 8
ABS_X, ABS_Y = 0, 1
BTN_LEFT, BTN_RIGHT = 0x110, 0x111
_IOC = lambda d, t, nr, size: (d << 30) | (size << 16) | (ord(t) << 8) | nr
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT, UI_SET_ABSBIT = (_IOC(1, "U", n, 4) for n in (100, 101, 102, 103))
UI_DEV_CREATE, UI_DEV_DESTROY = _IOC(0, "U", 1, 0), _IOC(0, "U", 2, 0)
UI_DEV_SETUP, UI_ABS_SETUP = _IOC(1, "U", 3, 92), _IOC(1, "U", 4, 28)
ABS_MAX = 32767

class UInput:
    """A virtual mouse, keyboard and pointer pad that every Wayland (and X11) desktop accepts."""
    def __init__(self):
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        self.lock = threading.Lock()
        try:
            self._create()
        except OSError:
            os.close(self.fd)
            raise

    def _create(self):
        f = self.fd
        for ev in (EV_KEY, EV_REL, EV_ABS):
            fcntl.ioctl(f, UI_SET_EVBIT, ev)
        for k in range(1, 249):
            fcntl.ioctl(f, UI_SET_KEYBIT, k)
        for k in (BTN_LEFT, BTN_RIGHT, 0x112):
            fcntl.ioctl(f, UI_SET_KEYBIT, k)
        for r in (REL_X, REL_Y, REL_HWHEEL, REL_WHEEL):
            fcntl.ioctl(f, UI_SET_RELBIT, r)
        for a in (ABS_X, ABS_Y):
            fcntl.ioctl(f, UI_SET_ABSBIT, a)
            fcntl.ioctl(f, UI_ABS_SETUP, struct.pack("HHiiiiii", a, 0, 0, 0, ABS_MAX, 0, 0, 0)[:28])
        name = b"Fylia virtual input"
        fcntl.ioctl(f, UI_DEV_SETUP, struct.pack("HHHH80sI", 0x03, 0x1209, 0xF71A, 1, name, 0))
        fcntl.ioctl(f, UI_DEV_CREATE)
        time.sleep(0.25)  # the desktop needs a moment to notice the new device

    def emit(self, *events):
        data = b"".join(struct.pack("llHHi", 0, 0, t, c, v) for t, c, v in events) + struct.pack("llHHi", 0, 0, EV_SYN, 0, 0)
        with self.lock:
            os.write(self.fd, data)

    def move(self, dx, dy):
        self.emit((EV_REL, REL_X, dx), (EV_REL, REL_Y, dy))

    def move_to(self, fx, fy):
        self.emit((EV_ABS, ABS_X, int(fx * ABS_MAX)), (EV_ABS, ABS_Y, int(fy * ABS_MAX)))

    def click(self, code):
        self.emit((EV_KEY, code, 1))
        self.emit((EV_KEY, code, 0))

    def hold(self, code, down):
        self.emit((EV_KEY, code, 1 if down else 0))

    def wheel(self, dy=0, dx=0):
        ev = []
        if dy:
            ev.append((EV_REL, REL_WHEEL, -dy))
        if dx:
            ev.append((EV_REL, REL_HWHEEL, dx))
        if ev:
            self.emit(*ev)

    def chord(self, codes):
        self.emit(*[(EV_KEY, c, 1) for c in codes])
        self.emit(*[(EV_KEY, c, 0) for c in reversed(codes)])

    def type(self, text):
        for ch in text:
            if ch not in _CHARS:
                return False
        for ch in text:
            code, shift = _CHARS[ch]
            self.chord((42, code) if shift else (code,))
            time.sleep(0.004)
        return True

_ui = [None, False]

def uinput():
    if not _ui[1] or (_ui[0] is None and time.time() - _ui_try[0] > 20):  # try again now and then: setup may have just run
        _ui[1] = True
        _ui_try[0] = time.time()
        try:
            _ui[0] = UInput() if os.access("/dev/uinput", os.W_OK) else None
        except OSError:
            _ui[0] = None
    return _ui[0]

_ui_try = [0.0]

# ---------------------------------------------------------------- choosing a way in
def input_backend():
    """xtest, xdotool, uinput, ydotool, or None. X11 sessions use the X server; Wayland uses a virtual device."""
    if not WAYLAND:
        if xinput():
            return "xtest"
        if have("xdotool"):
            return "xdotool"
    if uinput():
        return "uinput"
    if have("ydotool"):
        return "ydotool"
    if have("xdotool"):
        return "xdotool"  # reaches apps running through XWayland at least
    return None

_geom = [0.0, None]

def screen_size():
    """(width, height) of the whole desktop in pixels, or None."""
    if time.time() - _geom[0] > 30:
        size = None
        if xinput():
            size = xinput().size()
        elif have("xdotool"):
            out = _run(["xdotool", "getdisplaygeometry"])
            size = tuple(map(int, out.split())) if out else None
        _geom[:] = [time.time(), size]
    return _geom[1]

# ---------------------------------------------------------------- pointer, with movements merged
class _Mover:
    """A finger sliding on the phone sends dozens of tiny moves a second. Add them up and apply them ~120 times a second."""
    def __init__(self):
        self.dx = self.dy = 0
        self.lock, self.wake, self.thread = threading.Lock(), threading.Event(), None

    def add(self, dx, dy):
        with self.lock:
            self.dx += dx
            self.dy += dy
            if not self.thread:
                self.thread = threading.Thread(target=self._loop, daemon=True)
                self.thread.start()
        self.wake.set()

    def _loop(self):
        while True:
            self.wake.wait()
            time.sleep(0.008)
            self.wake.clear()
            with self.lock:
                dx, dy, self.dx, self.dy = self.dx, self.dy, 0, 0
            if dx or dy:
                _move_now(dx, dy)

_mover = _Mover()

def _move_now(dx, dy):
    b = input_backend()
    if b == "xtest":
        xinput().move(dx, dy)
    elif b == "uinput":
        uinput().move(dx, dy)
    elif b == "xdotool":
        _run(["xdotool", "mousemove_relative", "--", str(dx), str(dy)])
    elif b == "ydotool":
        _run(["ydotool", "mousemove", "-x", str(dx), "-y", str(dy)])

def pointer(dx, dy):
    _mover.add(int(dx), int(dy))

def click(button):
    b = input_backend()
    right = button == "right"
    if b == "xtest":
        xinput().button(3 if right else 1)
    elif b == "uinput":
        uinput().click(BTN_RIGHT if right else BTN_LEFT)
    elif b == "xdotool":
        _run(["xdotool", "click", "3" if right else "1"])
    elif b == "ydotool":
        _run(["ydotool", "click", "0xC1" if right else "0xC0"])

def tap(x, y, button="left", rect=None):
    """Click at a position given as fractions of the shared screen. `rect` is (left, top, width, height) of that screen."""
    x, y = min(max(float(x), 0), 1), min(max(float(y), 0), 1)
    b = input_backend()
    if b == "uinput":  # an absolute device spans the whole desktop; map the fractions into the shared monitor
        total = screen_size()
        if rect and total:
            x, y = (rect[0] + x * rect[2]) / total[0], (rect[1] + y * rect[3]) / total[1]
        uinput().move_to(x, y)
        return uinput().click(BTN_RIGHT if button == "right" else BTN_LEFT)
    if b in ("xtest", "xdotool"):
        left, top, w, h = rect or (0, 0, *(screen_size() or (0, 0)))
        if not (w and h):
            return
        px, py = int(left + x * w), int(top + y * h)
        if b == "xtest":
            xinput().move_to(px, py)
            xinput().button(3 if button == "right" else 1)
        else:
            _run(["xdotool", "mousemove", str(px), str(py), "click", "3" if button == "right" else "1"])

def drag(phase, x, y, rect=None):
    """Press (phase 'down'), move ('move') and release ('up') the left button at a spot given as fractions of the shared screen."""
    x, y = min(max(float(x), 0), 1), min(max(float(y), 0), 1)
    b = input_backend()
    down = phase == "down"
    if b == "uinput":
        total = screen_size()
        if rect and total:
            x, y = (rect[0] + x * rect[2]) / total[0], (rect[1] + y * rect[3]) / total[1]
        uinput().move_to(x, y)
        if phase != "move":
            uinput().hold(BTN_LEFT, down)
    elif b in ("xtest", "xdotool"):
        left, top, w, h = rect or (0, 0, *(screen_size() or (0, 0)))
        if not (w and h):
            return
        px, py = int(left + x * w), int(top + y * h)
        if b == "xtest":
            xinput().move_to(px, py)
            if phase != "move":
                xinput().hold(1, down)
        else:
            _run(["xdotool", "mousemove", str(px), str(py)] + ([] if phase == "move" else ["mousedown" if down else "mouseup", "1"]))

def scroll(dy):
    n = min(abs(int(dy)), 10) or 1
    b = input_backend()
    if b == "xtest":
        xinput().button(4 if dy < 0 else 5, n)
    elif b == "uinput":
        uinput().wheel(dy=n if dy > 0 else -n)
    elif b == "xdotool":
        _run(["xdotool", "click", "--repeat", str(n), "4" if dy < 0 else "5"])
    elif b == "ydotool":
        _run(["ydotool", "mousemove", "-w", "-x", "0", "-y", str(-int(dy))])

def hscroll(dx):
    n = min(abs(int(dx)), 10) or 1
    b = input_backend()
    if b == "xtest":
        xinput().button(6 if dx < 0 else 7, n)
    elif b == "uinput":
        uinput().wheel(dx=n if dx > 0 else -n)
    elif b == "xdotool":
        _run(["xdotool", "click", "--repeat", str(n), "6" if dx < 0 else "7"])
    elif b == "ydotool":
        _run(["ydotool", "mousemove", "-w", "-x", str(int(dx)), "-y", "0"])

def _chord(xname, codes):
    b = input_backend()
    if b == "uinput":
        uinput().chord(codes)
    elif b in ("xdotool", "xtest") and have("xdotool"):
        _run(["xdotool", "key", xname])
    elif b == "ydotool":
        _run(["ydotool", "key"] + [f"{c}:1" for c in codes] + [f"{c}:0" for c in reversed(codes)])

def key(name):
    if name in KEYS:
        x, code = KEYS[name]
        _chord(x, (code,))

def _us_layout():
    """Typing by key position is only right for a US keyboard layout; anything else is pasted instead."""
    out = _run(["gsettings", "get", "org.gnome.desktop.input-sources", "sources"])
    if out:
        text = out.decode("utf-8", "replace")
        return "'us'" in text or "'us+" in text
    return True

def type_text(text):
    text = text[:2000]
    b = input_backend()
    if have("xdotool") and b in ("xtest", "xdotool"):
        return _run(["xdotool", "type", "--delay", "4", "--", text], timeout=20)
    if b == "uinput" and _us_layout() and uinput().type(text):
        return
    # Anything else (accents, emoji, another layout): put it on the clipboard and paste it
    old = clip_get()
    clip_set(text)
    time.sleep(0.08)
    _chord("ctrl+v", (29, 47))
    time.sleep(0.25)
    if old is not None:
        clip_set(old)

def gesture(name):
    if name in ("zoom_in", "zoom_out"):
        return zoom(1 if name == "zoom_in" else -1)
    if name in GESTURES:
        x, codes = GESTURES[name]
        _chord(x, codes)

def zoom(step):
    """Pinch on the phone: Ctrl plus the scroll wheel, which browsers, editors and viewers treat as zoom."""
    b = input_backend()
    if b == "xdotool":
        _run(["xdotool", "keydown", "ctrl", "click", "4" if step > 0 else "5", "keyup", "ctrl"])
    elif b == "xtest" and have("xdotool"):
        _run(["xdotool", "keydown", "ctrl", "click", "4" if step > 0 else "5", "keyup", "ctrl"])
    elif b == "uinput":
        u = uinput()
        u.emit((EV_KEY, 29, 1))
        u.wheel(dy=-1 if step > 0 else 1)
        u.emit((EV_KEY, 29, 0))
    elif b == "ydotool":
        _run(["ydotool", "key", "29:1"])
        _run(["ydotool", "mousemove", "-w", "-x", "0", "-y", "-1" if step > 0 else "1"])
        _run(["ydotool", "key", "29:0"])

# ---------------------------------------------------------------- media, volume, notifications
def media_cmd(cmd):
    m = {"playpause": "play-pause", "next": "next", "prev": "previous", "pause": "pause", "play": "play"}
    if cmd in m and have("playerctl"):
        _run(["playerctl", m[cmd]])

def media_state():
    if not have("playerctl"):
        return None
    out = _run(["playerctl", "metadata", "--format", "{{status}}\t{{title}}\t{{artist}}\t{{playerName}}"])
    if not out:
        return {"title": "", "artist": "", "playing": False, "source": ""}
    p = (out.decode("utf-8", "replace").rstrip("\n").split("\t") + [""] * 4)[:4]
    return {"playing": p[0] == "Playing", "title": p[1], "artist": p[2], "source": p[3]}

def volume(step):
    up = step > 0
    if have("wpctl"):
        _run(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "5%" + ("+" if up else "-")])
    elif have("pactl"):
        _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", ("+" if up else "-") + "5%"])
    elif have("amixer"):
        _run(["amixer", "set", "Master", "5%" + ("+" if up else "-")])

def toggle_mute():
    if have("wpctl"):
        return _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]) is not None
    if have("pactl"):
        return _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"]) is not None
    return bool(have("amixer")) and _run(["amixer", "-q", "set", "Master", "toggle"]) is not None

def notify(title, body):
    if have("notify-send"):
        _run(["notify-send", "-a", "Fylia", "--", title[:120], body[:400]])
    elif have("gdbus"):  # same thing without libnotify
        _run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications", "--object-path",
              "/org/freedesktop/Notifications", "--method", "org.freedesktop.Notifications.Notify", "Fylia", "0", "",
              title[:120], body[:400], "[]", "{}", "6000"])

def capabilities():
    return {"clipboard": _clip_backend() is not None, "input": input_backend() is not None,
            "media": bool(have("playerctl")), "notify": bool(have("notify-send") or have("gdbus"))}

# ---------------------------------------------------------------- desktop utilities
def _locked_now():
    """True/False when the desktop can tell us whether the screen is locked, None when it cannot."""
    for exe in ("cinnamon-screensaver-command", "mate-screensaver-command", "gnome-screensaver-command", "xfce4-screensaver-command"):
        if have(exe):
            out = _run([exe, "-q"])
            if out is not None:
                t = out.decode("utf-8", "replace").lower() if isinstance(out, bytes) else str(out).lower()
                return "is active" in t and "inactive" not in t
    return None

def lock_screen():
    """Lock with the desktop's own screensaver first (loginctl alone does nothing on several desktops), and check it worked."""
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    specific = []
    if "cinnamon" in desktop or "x-cinnamon" in desktop:
        specific = [["cinnamon-screensaver-command", "-l"]]
    elif "mate" in desktop:
        specific = [["mate-screensaver-command", "-l"]]
    elif "xfce" in desktop:
        specific = [["xfce4-screensaver-command", "-l"], ["xflock4"]]
    elif "kde" in desktop or "plasma" in desktop:
        specific = [["qdbus6", "org.freedesktop.ScreenSaver", "/ScreenSaver", "Lock"], ["qdbus", "org.freedesktop.ScreenSaver", "/ScreenSaver", "Lock"]]
    elif "gnome" in desktop or "unity" in desktop or "budgie" in desktop:
        specific = [["gdbus", "call", "--session", "--dest", "org.gnome.ScreenSaver", "--object-path", "/org/gnome/ScreenSaver",
                     "--method", "org.gnome.ScreenSaver.Lock"]]
    generic = [["cinnamon-screensaver-command", "-l"], ["mate-screensaver-command", "-l"], ["gnome-screensaver-command", "-l"],
               ["xfce4-screensaver-command", "-l"], ["loginctl", "lock-session"], ["xdg-screensaver", "lock"],
               ["dm-tool", "lock"], ["xscreensaver-command", "-lock"],
               ["qdbus6", "org.freedesktop.ScreenSaver", "/ScreenSaver", "Lock"], ["qdbus", "org.freedesktop.ScreenSaver", "/ScreenSaver", "Lock"]]
    tried = []
    for cmd in specific + generic:
        if cmd in tried or not have(cmd[0]):
            continue
        tried.append(cmd)
        if _run(cmd) is None:
            continue
        for _ in range(6):               # the lock screen takes a moment to appear
            time.sleep(0.25)
            state = _locked_now()
            if state:
                return True
            if state is None:
                return True              # this desktop cannot be asked; the command itself succeeded
        # asked, but the screen is not locked: try the next way
    return False

def power(kind):
    """kind: suspend, poweroff or reboot."""
    if have("systemctl"):
        return _run(["systemctl", kind], timeout=10) is not None
    return False

def idle_seconds():
    """Seconds since the person last touched the keyboard or mouse, or None when unknown."""
    if have("xprintidle") and not WAYLAND:
        out = _run(["xprintidle"])
        if out:
            return int(out) / 1000
    if have("gdbus"):
        out = _run(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor", "--object-path",
                    "/org/gnome/Mutter/IdleMonitor/Core", "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"])
        if out:
            digits = "".join(c for c in out.decode() if c.isdigit())
            if digits:
                return int(digits) / 1000
    return None

def stats(prev=[None]):
    """CPU and memory use of this computer, read straight from /proc (no extra processes)."""
    try:
        with open("/proc/stat") as f:
            v = list(map(int, f.readline().split()[1:8]))
        idle, total = v[3] + v[4], sum(v)
        last, prev[0] = prev[0], (idle, total)
        cpu = 0 if not last or total == last[1] else round(100 * (1 - (idle - last[0]) / (total - last[1])))
        mem = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo") if l.split(":")[0] in ("MemTotal", "MemAvailable")}
        return {"cpu": max(0, min(100, cpu)), "mem": round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]))}
    except (OSError, KeyError, ValueError, ZeroDivisionError):
        return None
