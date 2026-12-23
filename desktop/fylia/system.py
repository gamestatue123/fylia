"""The computer as Fylia sees it. One set of functions; the right backend for this operating system sits behind them.

    Windows -> winsys.py     Linux and everything else -> linuxsys.py

Everything the rest of Fylia needs from the desktop is imported from here, never from a backend directly.
"""
import os, shutil, subprocess, sys, webbrowser
from pathlib import Path

WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
OS = "windows" if WIN else "mac" if MAC else "linux"
have = shutil.which
WAYLAND_SESSION = (not WIN and not MAC) and bool(os.environ.get("WAYLAND_DISPLAY")) and os.environ.get("XDG_SESSION_TYPE", "wayland") != "x11"

if WIN:
    from . import winsys as _b
else:
    from . import linuxsys as _b

# Backend functions, exported under one name. Looked up at call time so tests and doctor can swap a backend in.
_NAMES = ("clip_get clip_set pointer click tap drag scroll hscroll key type_text gesture zoom media_cmd media_state volume "
          "toggle_mute notify lock_screen power stats idle_seconds capabilities input_backend screen_size").split()

def _bind(name):
    def call(*a, **k):
        return getattr(_b, name)(*a, **k)
    call.__name__ = name
    return call

for _n in _NAMES:
    globals()[_n] = _bind(_n)

from .proc import run  # noqa: E402

def open_url(url):
    if isinstance(url, str) and url.lower().startswith(("http://", "https://")):
        if not WIN and not MAC and have("xdg-open"):
            try:
                subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError:
                pass
        webbrowser.open(url)
        return True
    return False

def config_dir():
    if WIN:
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Fylia"
    return Path.home() / ".config" / "fylia"

def remote_ip():
    """Address that works away from home: FYLIA_REMOTE, remote.txt in the config folder, or this computer's Tailscale IP."""
    given = os.environ.get("FYLIA_REMOTE", "").strip()
    try:
        given = given or (config_dir() / "remote.txt").read_text().strip()
    except OSError:
        pass
    if given:
        return given
    ts = have("tailscale") or (r"C:\Program Files\Tailscale\tailscale.exe" if WIN and os.path.isfile(r"C:\Program Files\Tailscale\tailscale.exe") else None)
    if ts:
        out = run([ts, "ip", "-4"])
        if out:
            line = out.decode("utf-8", "replace").strip().splitlines()
            return line[0].strip() if line else ""
    return ""

def friendly_os():
    return {"windows": "Windows", "mac": "macOS", "linux": "Linux"}[OS]

def downloads_dir():
    return Path.home() / "Downloads" / "Fylia"

def screenshot_jpeg(width=1280, quality=55):
    """The screen as JPEG bytes. None: not possible (see capture.SCREEN.problem()). b"": nothing new since last time."""
    from .capture import SCREEN
    return SCREEN.jpeg(width, quality)
