"""Health check and one-click setup.

Everything Fylia can use but does not strictly need is listed here with a plain-words status. A feature that is not ready
has a "Set up" button that installs what it needs (one password prompt, from the computer's own package manager),
instead of leaving people to type commands.
"""
import sys
import os, shlex, shutil, subprocess, sys, threading

from . import system
from .capture import SCREEN, _python_with
from .proc import run

have = shutil.which
LINUX = system.OS == "linux"

# ---------------------------------------------------------------- what to install, per feature and package manager
# A tuple means "the first of these the system knows" (WebKit has different names on older systems).
PACKAGES = {
    "window": {"apt": ["python3-gi", "gir1.2-gtk-3.0", ("gir1.2-webkit2-4.1", "gir1.2-webkit2-4.0")],
               "dnf": ["python3-gobject", "gtk3", "webkit2gtk4.1"], "pacman": ["python-gobject", "gtk3", "webkit2gtk-4.1"],
               "zypper": ["python3-gobject", "typelib-1_0-Gtk-3_0", "typelib-1_0-WebKit2-4_1"]},
    "screen": {"apt": ["python3-pil", "python3-gi", "gstreamer1.0-tools", "gstreamer1.0-pipewire", "gstreamer1.0-plugins-good",
                       "gstreamer1.0-plugins-base"],
               "dnf": ["python3-pillow", "python3-gobject", "gstreamer1", "gstreamer1-plugins-good", "gstreamer1-plugins-base", "pipewire-gstreamer"],
               "pacman": ["python-pillow", "python-gobject", "gst-plugins-good", "gst-plugins-base", "gst-plugin-pipewire"],
               "zypper": ["python3-Pillow", "python3-gobject", "gstreamer", "gstreamer-plugins-good", "gstreamer-plugins-base", "pipewire-gstreamer"]},
    "clipboard": {"apt": ["xclip", "wl-clipboard", "xdotool"], "dnf": ["xclip", "wl-clipboard", "xdotool"],
                  "pacman": ["xclip", "wl-clipboard", "xdotool"], "zypper": ["xclip", "wl-clipboard", "xdotool"]},
    "media": {pm: ["playerctl"] for pm in ("apt", "dnf", "pacman", "zypper")},
    "mic": {"apt": ["pulseaudio-utils"], "dnf": ["pulseaudio-utils"], "pacman": ["libpulse"], "zypper": ["pulseaudio-utils"]},
    "audio": {"apt": ["pulseaudio-utils"], "dnf": ["pulseaudio-utils"], "pacman": ["libpulse"], "zypper": ["pulseaudio-utils"]},
    "camera": {"apt": ["ffmpeg", "dkms", "linux-headers-$(uname -r)", "v4l2loopback-dkms", "v4l2loopback-utils"], "dnf": ["ffmpeg-free", "v4l2loopback"],
               "pacman": ["ffmpeg", "v4l2loopback-dkms"], "zypper": ["ffmpeg", "v4l2loopback-kmp-default"]},
    "bluetooth": {pm: ["bluez"] for pm in ("apt", "dnf", "pacman", "zypper")},
}

UINPUT_SETUP = (
    "printf 'KERNEL==\"uinput\", SUBSYSTEM==\"misc\", TAG+=\"uaccess\", OPTIONS+=\"static_node=uinput\"\\n' "
    "> /etc/udev/rules.d/60-fylia-uinput.rules; echo uinput > /etc/modules-load.d/fylia-uinput.conf; "
    "modprobe uinput; udevadm control --reload-rules; udevadm trigger --name-match=uinput; true")
CAMERA_SETUP = (
    "printf 'options v4l2loopback devices=1 video_nr=10 card_label=\"Fylia Camera\" exclusive_caps=1\\n' "
    "> /etc/modprobe.d/fylia-camera.conf; echo v4l2loopback > /etc/modules-load.d/fylia-camera.conf; "
    "dkms autoinstall >/dev/null 2>&1; modprobe -r v4l2loopback 2>/dev/null; modprobe v4l2loopback >/dev/null 2>&1; true")

def package_manager():
    for pm, exe in (("apt", "apt-get"), ("dnf", "dnf"), ("pacman", "pacman"), ("zypper", "zypper")):
        if have(exe):
            return pm
    return None

def _install_script(pm, packages):
    """Shell text that installs packages one family at a time, skipping any this system does not have."""
    if pm == "apt":
        items = []
        for p in packages:
            alts = p if isinstance(p, tuple) else (p,)
            items.append(" ".join(alts))
        lines = ["apt-get update -qq >/dev/null 2>&1 || true"]
        for alt in items:
            lines.append("for p in %s; do apt-get install -y --no-install-recommends \"$p\" >/dev/null 2>&1 && break; done" % alt)
        return "; ".join(lines)
    flat = [p if isinstance(p, str) else p[0] for p in packages]
    verb = {"dnf": "dnf install -y", "pacman": "pacman -S --needed --noconfirm", "zypper": "zypper --non-interactive install"}[pm]
    return "; ".join(f"{verb} {p} >/dev/null 2>&1 || true" for p in flat)

def plan_script(feature_ids):
    """The whole fix for several features as one script, so there is a single password prompt."""
    pm = package_manager()
    parts = []
    if pm:
        for f in feature_ids:
            if f in PACKAGES and pm in PACKAGES[f]:
                parts.append(_install_script(pm, PACKAGES[f][pm]))
    if "input" in feature_ids:
        parts.append(UINPUT_SETUP)
    if "camera" in feature_ids:
        parts.append(CAMERA_SETUP)
    return "; ".join(parts)

# ---------------------------------------------------------------- the report
_native_cache = [None, False]

def native_window():
    if not _native_cache[1]:
        _native_cache[:] = [system.WIN or system.MAC or _gtk_ok(), True]
    return _native_cache[0]

def _gtk_ok():
    from .window import _gtk_python
    return _gtk_python() is not None

def invalidate():
    _native_cache[1] = False
    from . import capture
    capture._gst_plugin_cache.clear()

def report(hub=None):
    """List of {id, label, ok, detail, fix} for the Setup page. `fix` is the id to send back to fix(), or ''."""
    from .studio import VirtualCam, VirtualMic
    items = []

    def add(id, label, ok, detail, fix=""):
        items.append({"id": id, "label": label, "ok": bool(ok), "detail": detail, "fix": "" if ok else fix})

    if LINUX:
        add("window", "Own window and taskbar icon", native_window(),
            "Fylia opens in its own window." if native_window() else "Fylia is using a browser window. Install the window parts to get a proper app window.", "window")
    else:
        add("window", "Own window and taskbar icon", True, "Fylia opens in its own window.")
    s = SCREEN.status()
    add("screen", "Show this computer on the phone", s["ok"],
        "Ready." if s["ok"] else s["problem"], s["fix"] or "screen")
    be = system.input_backend()
    wayland = system.WAYLAND_SESSION
    add("input", "Control the computer from the phone", be is not None,
        "Ready." if be else ("This Wayland desktop needs permission for a virtual mouse and keyboard. Set up grants it once." if wayland
                             else "Needs xdotool. Set up installs it."), "input" if wayland else "clipboard")
    caps = system.capabilities()
    add("clipboard", "Shared clipboard", caps["clipboard"], "Ready." if caps["clipboard"] else "Needs xclip or wl-clipboard.", "clipboard")
    if LINUX:
        add("media", "Music controls and caller pause", caps["media"], "Ready." if caps["media"] else "Needs playerctl.", "media")
    mic = VirtualMic.problem()
    add("mic", "Phone as microphone", not mic, "Ready." if not mic else mic, "mic")
    if LINUX:
        from .audiobridge import AudioBridge
        au = AudioBridge.problem()
        add("audio", "Computer sound on the phone", not au, "Ready." if not au else au, "audio")
    cam = VirtualCam.problem()
    add("camera", "Phone as webcam", not cam, "Ready." if not cam else cam, "camera")
    if hub:
        hp = hub.handover
        add("bluetooth", "Headphones follow you", hp.available(), "Ready." if hp.available() else hp.unavailable_reason(), "bluetooth")
    if system.WIN:
        ok = run(["netsh", "advfirewall", "firewall", "show", "rule", "name=Fylia"]) is not None
        add("firewall", "Windows Firewall lets the phone in", ok, "Ready." if ok else "Windows may block the phone. Set up asks Windows to allow Fylia on home networks.", "firewall")
    return items

# ---------------------------------------------------------------- fixing
_busy = threading.Lock()

def _elevated(script):
    """Run a shell script as administrator through the desktop's own password window."""
    if os.geteuid() == 0:
        cmd = ["sh", "-c", script]
    elif have("pkexec") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        cmd = ["pkexec", "sh", "-c", script]
    elif have("sudo") and sys.stdin.isatty():
        cmd = ["sudo", "sh", "-c", script]
    else:
        return None
    try:
        return subprocess.run(cmd, capture_output=True, timeout=1500).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False

def fix_command(feature_ids):
    """What to type by hand, for when no password window is available."""
    script = plan_script(feature_ids)
    return ("sudo sh -c " + shlex.quote(script)) if script else ""

def fix(hub, feature):
    """Start the fix for one feature ('all' fixes everything that is not ready). Returns at once; progress arrives as toasts."""
    if not _busy.acquire(blocking=False):
        hub.emit("toast", "Setup is already running")
        return False
    threading.Thread(target=_fix, args=(hub, feature), daemon=True).start()
    return True

def _fix(hub, feature):
    try:
        todo = [i["id"] for i in report(hub) if not i["ok"]] if feature == "all" else [feature]
        if system.WIN:
            return _fix_windows(hub, todo)
        if system.MAC:
            return hub.emit("toast", "Setup for macOS is not built yet")
        ids = sorted(set(todo), key=todo.index)
        if "input" in ids and not system.WAYLAND_SESSION:
            ids.remove("input")
        if not plan_script(ids):
            return hub.emit("toast", "Nothing to install for that")
        hub.emit("toast", "Setting up. Your computer will ask for your password.")
        done = _elevated(plan_script(ids))
        if done is None:
            hub.emit("toast", "No password window found. Type this in a terminal: " + fix_command(ids)[:200])
        else:
            invalidate()
            left = [i for i in report(hub) if i["id"] in ids and not i["ok"]]
            hub.emit("toast", "Ready" if not left else ("Done. " + left[0]["detail"][:150]))
    finally:
        invalidate()
        hub.emit("health", None)
        _busy.release()

def _fix_windows(hub, todo):
    if "firewall" in todo:
        ps = ("Start-Process powershell -Verb RunAs -WindowStyle Hidden -ArgumentList "
              "'-NoProfile','-Command','New-NetFirewallRule -DisplayName Fylia -Direction Inbound -Protocol TCP -LocalPort 47801,47803 -Profile Private -Action Allow; "
              "New-NetFirewallRule -DisplayName Fylia-discovery -Direction Inbound -Protocol UDP -LocalPort 47802 -Profile Private -Action Allow'")
        run(["powershell", "-NoProfile", "-Command", ps], timeout=60)
        hub.emit("toast", "Approve the Windows prompt to let your phone in")
    if "mic" in todo:
        system.open_url("https://vb-audio.com/Cable/")
        hub.emit("toast", "Install VB-CABLE, restart, then pick CABLE Output as the microphone in your apps")
    if "camera" in todo:
        if have("winget"):
            hub.emit("toast", "Installing OBS Studio for the virtual camera")
            run(["winget", "install", "-e", "--id", "OBSProject.OBSStudio", "--accept-source-agreements", "--accept-package-agreements"], timeout=900)
        else:
            system.open_url("https://obsproject.com/download")

def text_report(hub=None):
    lines = []
    for i in report(hub):
        lines.append(("  ok   " if i["ok"] else "  FIX  ") + f"{i['label']}: {i['detail']}")
    return "\n".join(lines)


class _Console:
    """Stands in for the hub when setup runs from a terminal: messages are printed."""
    def emit(self, kind, data):
        if kind == "toast":
            print("  " + str(data), flush=True)

def setup_cli():
    """fylia --setup: install and enable everything that is missing, then print the result."""
    if not _busy.acquire(blocking=False):
        return 1
    hub = _Console()
    try:
        _fix(hub, "all")
    except Exception as e:  # never leave the installer with a stack trace
        print("  Setup stopped: " + str(e)[:200])
    invalidate()
    print(text_report(None))
    return 0
