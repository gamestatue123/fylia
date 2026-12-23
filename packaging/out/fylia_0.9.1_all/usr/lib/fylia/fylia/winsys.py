"""Windows backend: clipboard, mouse, keyboard, media keys and toasts through the Win32 API (ctypes only).

Imported by system.py on Windows only. Needs no extra packages beyond the ones the hub already uses.
"""
import ctypes, os, subprocess, time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
try:  # real pixel coordinates on scaled displays
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except (AttributeError, OSError):
    user32.SetProcessDPIAware()

# ---------- clipboard ----------
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
user32.OpenClipboard.argtypes, user32.OpenClipboard.restype = [wintypes.HWND], wintypes.BOOL
user32.GetClipboardData.argtypes, user32.GetClipboardData.restype = [wintypes.UINT], wintypes.HANDLE
user32.SetClipboardData.argtypes, user32.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
kernel32.GlobalAlloc.argtypes, kernel32.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = [wintypes.HGLOBAL], wintypes.LPVOID
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]

def _open_clipboard():
    for _ in range(8):  # another app may hold it for a moment
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False

def clip_get():
    if not _open_clipboard():
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()

def clip_set(text):
    data = (text + "\0").encode("utf-16-le")
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        return
    ptr = kernel32.GlobalLock(handle)
    ctypes.memmove(ptr, data, len(data))
    kernel32.GlobalUnlock(handle)
    if not _open_clipboard():
        kernel32.GlobalFree(handle)
        return
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)  # on success the system owns the memory
    finally:
        user32.CloseClipboard()

# ---------- input ----------
ULONG_PTR = ctypes.c_size_t

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

class _Union(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _Union)]

user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT

LEFTDOWN, LEFTUP, RIGHTDOWN, RIGHTUP, WHEEL = 0x0002, 0x0004, 0x0008, 0x0010, 0x0800
KEYUP, EXTENDED, UNICODE = 0x0002, 0x0001, 0x0004

def _send(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))

def _mouse(flags, data=0):
    i = INPUT(type=0)
    i.mi = MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
    return i

def _key(vk, up=False, unicode_unit=None):
    i = INPUT(type=1)
    if unicode_unit is not None:
        i.ki = KEYBDINPUT(0, unicode_unit, UNICODE | (KEYUP if up else 0), 0, 0)
    else:
        ext = EXTENDED if vk in (0x25, 0x26, 0x27, 0x28, 0x5B) else 0
        i.ki = KEYBDINPUT(vk, 0, ext | (KEYUP if up else 0), 0, 0)
    return i

def _chord(*vks):
    _send(*[_key(v) for v in vks], *[_key(v, up=True) for v in reversed(vks)])

def pointer(dx, dy):
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    user32.SetCursorPos(p.x + int(dx), p.y + int(dy))

def click(button):
    down, up = (RIGHTDOWN, RIGHTUP) if button == "right" else (LEFTDOWN, LEFTUP)
    _send(_mouse(down), _mouse(up))

def tap(x, y, button="left", rect=None):
    """Click at a position given as fractions of the shared screen. `rect` is (left, top, width, height) of that screen."""
    left, top, w, h = rect or (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
    x, y = min(max(float(x), 0), 1), min(max(float(y), 0), 1)
    user32.SetCursorPos(int(left + x * w), int(top + y * h))
    click(button)

def drag(phase, x, y, rect=None):
    left, top, w_, h_ = rect or (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
    x, y = min(max(float(x), 0), 1), min(max(float(y), 0), 1)
    user32.SetCursorPos(int(left + x * w_), int(top + y * h_))
    if phase == "down":
        _send(_mouse(LEFTDOWN))
    elif phase == "up":
        _send(_mouse(LEFTUP))

def input_backend():
    return "win32"

def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)

class _LASTINPUT(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

def idle_seconds():
    """Seconds since the person last touched the keyboard or mouse."""
    info = _LASTINPUT()
    info.cbSize = ctypes.sizeof(_LASTINPUT)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    return ((kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000

def media_state():
    return None  # Windows has no simple "now playing" query without extra packages

def scroll(dy):
    dy = int(dy)
    notches = min(abs(dy), 10) or 1
    _send(*[_mouse(WHEEL, -120 if dy > 0 else 120) for _ in range(notches)])  # positive dy scrolls down

def hscroll(dx):
    _send(*[_mouse(0x1000, 120 if dx > 0 else -120) for _ in range(min(abs(int(dx)), 10) or 1)])

def zoom(step):
    """Pinch on the phone: Ctrl plus the wheel."""
    _send(_key(0x11), _mouse(WHEEL, 120 if step > 0 else -120), _key(0x11, up=True))

VK = {"left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "enter": 0x0D, "backspace": 0x08,
      "escape": 0x1B, "space": 0x20, "tab": 0x09, "f5": 0x74, "super": 0x5B}

def key(name):
    if name in VK:
        _chord(VK[name])

def type_text(text):
    for ch in text[:2000]:
        if ch == "\n":
            _chord(VK["enter"])
            continue
        data = ch.encode("utf-16-le")  # characters outside the BMP are two units
        for n in range(0, len(data), 2):
            unit = int.from_bytes(data[n:n + 2], "little")
            _send(_key(0, unicode_unit=unit), _key(0, up=True, unicode_unit=unit))
        time.sleep(0.004)

CTRL, ALT, SHIFT, WIN_KEY = 0x11, 0x12, 0x10, 0x5B
GESTURES = {"switch_next": (ALT, 0x09), "switch_prev": (ALT, SHIFT, 0x09),
            "workspace_left": (CTRL, WIN_KEY, 0x25), "workspace_right": (CTRL, WIN_KEY, 0x27),
            "desktop": (WIN_KEY, 0x44)}

def gesture(name):
    if name in ("zoom_in", "zoom_out"):
        return zoom(1 if name == "zoom_in" else -1)
    if name in GESTURES:
        _chord(*GESTURES[name])

# ---------- media keys and volume ----------
MEDIA = {"playpause": 0xB3, "play": 0xB3, "pause": 0xB3, "next": 0xB0, "prev": 0xB1}

def media_cmd(cmd):
    if cmd in MEDIA:
        _chord(MEDIA[cmd])

def volume(step):
    _chord(0xAF if step > 0 else 0xAE)
    _chord(0xAF if step > 0 else 0xAE)  # each press is 2 percent, so two make roughly the 5 percent steps on Linux

# ---------- notifications ----------
TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$t = [Security.SecurityElement]::Escape($env:FYLIA_TITLE); $b = [Security.SecurityElement]::Escape($env:FYLIA_BODY)
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml("<toast><visual><binding template='ToastGeneric'><text>$t</text><text>$b</text></binding></visual></toast>")
$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""

def notify(title, body):
    # Text travels in environment variables, never inside the script, so message content cannot run as code.
    env = dict(os.environ, FYLIA_TITLE=title[:120], FYLIA_BODY=body[:400])
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", TOAST],
                         env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
    except OSError:
        pass

def capabilities():
    return {"clipboard": True, "input": True, "media": True, "notify": True}

# ---------- desktop utilities ----------
def lock_screen():
    return bool(user32.LockWorkStation())

def power(kind):
    cmd = {"suspend": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], "poweroff": ["shutdown", "/s", "/t", "0"],
           "reboot": ["shutdown", "/r", "/t", "0"]}.get(kind)
    if not cmd:
        return False
    subprocess.Popen(cmd, creationflags=0x08000000)
    return True

def toggle_mute():
    _chord(0xAD)
    return True

class _MEM(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD), ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong),
                ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong), ("f", ctypes.c_ulonglong), ("g", ctypes.c_ulonglong)]

def stats(prev=[None]):
    m = _MEM(); m.dwLength = ctypes.sizeof(_MEM)
    kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    idle, kern, usr = (wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME())
    kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(usr))
    q = lambda f: (f.dwHighDateTime << 32) | f.dwLowDateTime
    i, t = q(idle), q(kern) + q(usr)
    last, prev[0] = prev[0], (i, t)
    cpu = 0 if not last or t == last[1] else round(100 * (1 - (i - last[0]) / (t - last[1])))
    return {"cpu": max(0, min(100, cpu)), "mem": int(m.dwMemoryLoad)}

def lower_priority():
    kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), 0x00004000)  # BELOW_NORMAL
