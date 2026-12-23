"""Shows Fylia in a window of its own, never in a browser tab.

    Linux    a GTK window around WebKit (its own taskbar icon)  ->  a Chromium-family browser in app mode  ->  default browser
    Windows  Edge (always present on Windows 10 and 11), Chrome or Brave in app mode  ->  default browser
    macOS    Chrome, Edge, Brave or Chromium in app mode  ->  default browser

An "app mode" window has no tabs and no address bar, and uses a private profile so it never joins a browser you already have open.
"""
import glob, os, shutil, signal, subprocess, sys, webbrowser
from pathlib import Path

from . import system
from .proc import run

WIN, MAC = system.WIN, system.MAC
have = shutil.which
QUIET = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)

def _pidfile():
    return system.config_dir() / "window.pid"

def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except (OSError, AttributeError, ValueError):
        return False

def _remember(proc):
    try:
        _pidfile().write_text(str(proc.pid))
    except OSError:
        pass

def _running():
    try:
        pid = int(_pidfile().read_text())
    except (OSError, ValueError):
        return None
    if WIN:
        out = run(["tasklist", "/FI", f"PID eq {pid}"])
        return pid if out and str(pid).encode() in out else None
    if not _alive(pid):
        return None
    if sys.platform.startswith("linux"):  # the number may have been reused by another program, or be a finished zombie
        try:
            if Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                return None
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
            if b"gtkwindow" not in cmd and b"--app=" not in cmd:
                return None
        except (OSError, IndexError):
            return None
    return pid

def _app_browsers():
    if WIN:
        roots = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        rel = (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
               r"BraveSoftware\Brave-Browser\Application\brave.exe", r"Vivaldi\Application\vivaldi.exe")
        return [os.path.join(r, p) for p in rel for r in roots if r and os.path.isfile(os.path.join(r, p))]
    if MAC:
        apps = ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")
        return [f"/Applications/{a}.app/Contents/MacOS/{a}" for a in apps if os.path.exists(f"/Applications/{a}.app")]
    names = ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser", "brave-browser", "brave",
             "microsoft-edge-stable", "microsoft-edge", "vivaldi", "vivaldi-stable")
    return [p for p in (have(n) for n in names) if p]

def _gtk_python():
    from .capture import _python_with
    code = ("import gi\ngi.require_version('Gtk','3.0')\n"
            "ok=False\nfor v in ('4.1','4.0'):\n    try:\n        gi.require_version('WebKit2',v); ok=True; break\n    except ValueError: pass\n"
            "raise SystemExit(0 if ok else 1)")
    for exe in dict.fromkeys([sys.executable, have("python3"), "/usr/bin/python3"] + sorted(glob.glob("/usr/bin/python3.[0-9]*"), reverse=True)):
        if exe and os.path.exists(exe) and not exe.endswith("-config") and run([exe, "-I", "-c", code], timeout=10) is not None:
            return exe
    return None

def _profile_dir():
    d = system.config_dir() / "window"
    d.mkdir(parents=True, exist_ok=True)
    return d

def open_window(url):
    """Show the dashboard. Returns how it was shown: 'native', 'app', 'browser' or 'raised' (it was already open)."""
    pid = _running()
    if pid:
        if not WIN:
            try:
                os.kill(pid, signal.SIGUSR1)  # the GTK window brings itself to the front
            except OSError:
                pass
            if have("xdotool") and not system.WAYLAND_SESSION:
                run(["xdotool", "search", "--class", "Fylia", "windowactivate"])
        return "raised"
    if not WIN and not MAC:
        py = _gtk_python()
        if py:
            proc = subprocess.Popen([py, "-m", "fylia.gtkwindow", url], cwd=str(Path(__file__).resolve().parent.parent),
                                    start_new_session=True, **QUIET)
            _remember(proc)
            return "native"
    for exe in _app_browsers():
        args = [exe, f"--app={url}", "--window-size=1180,780", "--no-first-run", "--no-default-browser-check",
                "--disable-extensions", "--disable-background-networking"]
        if "/snap/" not in os.path.realpath(exe):  # a snap browser may not use hidden folders
            args.append(f"--user-data-dir={_profile_dir()}")
        if not WIN and not MAC:
            args += ["--class=Fylia", "--name=Fylia"]
        proc = subprocess.Popen(args, start_new_session=not WIN, **QUIET)
        _remember(proc)
        return "app"
    webbrowser.open(url)
    return "browser"
