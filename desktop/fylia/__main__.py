"""Starts Fylia.

    fylia               open Fylia (starts the background service first if it is not running)
    fylia --background  start the service only (used at login)
    fylia --quit        stop it
    fylia --doctor      print what works and what needs setup
"""
import argparse, os, socket, sys, urllib.request

from . import __version__, system


def be_polite():
    """Run below everything the person is doing, so Fylia can never slow their computer down."""
    try:
        if sys.platform == "win32":
            from .winsys import lower_priority
            lower_priority()
        else:
            os.nice(10)
    except (OSError, ImportError):
        pass

def _dashboard(token):
    return f"http://127.0.0.1:47800/?k={token}"

def running():
    """(url, current) for a Fylia that is already running, else (None, False). Checked without starting anything.
    current is False for an older Fylia left running from before an update: it must be replaced, not reused."""
    try:
        token = (system.config_dir() / "ui-token").read_text().strip()
        socket.create_connection(("127.0.0.1", 47800), 0.5).close()
    except (OSError, ValueError):
        return None, False
    try:
        import json
        with urllib.request.urlopen(f"http://127.0.0.1:47800/state?k={token}", timeout=2) as r:
            return _dashboard(token), json.load(r).get("version") == __version__
    except (OSError, ValueError):
        return _dashboard(token), False

def _pid_on_port(port):
    """Who is listening on this port (Linux and Windows), so an old Fylia can be stopped for certain."""
    try:
        if sys.platform == "win32":
            from .proc import run
            for line in (run(["netstat", "-ano", "-p", "TCP"], timeout=5) or b"").decode(errors="ignore").splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[1].endswith(":%d" % port) and parts[3] == "LISTENING":
                    return int(parts[4])
            return None
        inodes = set()
        for table in ("/proc/net/tcp", "/proc/net/tcp6"):
            try:
                for line in open(table).read().splitlines()[1:]:
                    f = line.split()
                    if f[3] == "0A" and int(f[1].rsplit(":", 1)[1], 16) == port:
                        inodes.add(f[9])
            except OSError:
                pass
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                for fd in os.listdir(f"/proc/{pid}/fd"):
                    if os.readlink(f"/proc/{pid}/fd/{fd}").startswith("socket:[") and os.readlink(f"/proc/{pid}/fd/{fd}")[8:-1] in inodes:
                        return int(pid)
            except OSError:
                continue
    except (OSError, ValueError):
        pass
    return None

def stop_running(url):
    """Stop whatever Fylia is running, politely first, then for certain. True when the port is free again."""
    import signal, time
    try:
        tok = url.split("k=")[1]
        urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:47800/action", data=b'{"action":"quit"}', method="POST",
                               headers={"X-Fylia": tok, "Content-Type": "application/json"}), timeout=3)
    except OSError:
        pass
    for step in range(30):
        try:
            socket.create_connection(("127.0.0.1", 47800), 0.2).close()
        except OSError:
            return True
        if step in (6, 18):   # the old one ignored the polite request: end it
            pid = _pid_on_port(47800)
            if pid and pid != os.getpid():
                try:
                    if sys.platform == "win32":
                        from .proc import run
                        run(["taskkill", "/PID", str(pid), "/F"], timeout=5)
                    else:
                        os.kill(pid, signal.SIGTERM if step == 6 else signal.SIGKILL)
                except OSError:
                    pass
        time.sleep(0.25)
    return False

def send_files(paths):
    """Right-click > Send to Fylia: copy the files into the send folder; the running service sends them to the phone."""
    import shutil, subprocess
    from pathlib import Path
    box = Path.home() / "Fylia Send"
    box.mkdir(parents=True, exist_ok=True)
    n, bad = 0, 0
    for raw in paths:
        src = Path(raw)
        try:
            name = src.name or "folder"
            dst = box / name
            k = 1
            while dst.exists() or (box / (dst.name + ".part")).exists():
                dst = box / f"{src.stem} ({k}){src.suffix}"
                k += 1
            part = box / (dst.name + ".part")          # the service ignores .part files until the copy is done
            if src.is_dir():
                shutil.make_archive(str(box / (dst.name + ".tmp")), "zip", str(src))
                done = Path(str(box / (dst.name + ".tmp")) + ".zip")
                done.rename(box / (dst.name + ".zip"))
            else:
                shutil.copyfile(src, part)
                part.rename(dst)
            n += 1
        except OSError:
            bad += 1
    url, _ = running()
    if not url:                                          # not running: start it quietly so the files still go when the phone connects
        try:
            subprocess.Popen([sys.executable, "-m", "fylia", "--background"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass
    text = f"{n} file{'s' if n != 1 else ''} on the way to your phone" if n else "Nothing was sent"
    if bad:
        text += f" ({bad} could not be read)"
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-i", "fylia", "Fylia", text], check=False)
    print(text)
    return 0 if n else 1


def cam_test():
    """fylia --camtest: pushes a moving test picture into the virtual camera and says what happened, step by step."""
    import io, time
    from .studio import VirtualCam
    from . import v4l2out
    print("Fylia camera test")
    print("  Pillow (picture converter):", "yes" if v4l2out.have_pillow() else "NO (install python3-pil)")
    cam = VirtualCam()
    why = cam.problem()
    print("  camera device:", cam.find_device() or "none found")
    if why:
        print("  PROBLEM:", why)
        return 1
    from PIL import Image, ImageDraw
    t0 = time.time()
    n = 0
    while time.time() - t0 < 4:
        im = Image.new("RGB", (640, 480), (30, 30, 60))
        d = ImageDraw.Draw(im)
        x = int((time.time() - t0) * 150) % 560
        d.rectangle((x, 180, x + 80, 300), fill=(255, 80, 80))
        d.text((20, 20), "FYLIA CAMERA TEST", fill=(255, 255, 255))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=80)
        cam.feed(b.getvalue(), 0)
        n += 1
        time.sleep(0.066)
    time.sleep(0.5)
    print("  frames sent:", n, "| written through:", cam.via or "nothing yet")
    print("  last error:", cam.last_error or "none")
    cam.stop()
    ok = bool(cam.via) and not cam.last_error
    print("  RESULT:", "working. Open Cheese or guvcview during the test to see it." if ok else "not working. Send me this text.")
    return 0 if ok else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "--camtest":
        return cam_test()
    if argv and argv[0] == "--send":
        return send_files(argv[1:])
    ap = argparse.ArgumentParser(prog="fylia", description=f"Fylia {__version__} by Benzene Studios")
    ap.add_argument("--background", action="store_true", help="start the service without opening a window")
    ap.add_argument("--quit", action="store_true", help="stop Fylia")
    ap.add_argument("--doctor", action="store_true", help="show what works and what needs setup")
    ap.add_argument("--setup", action="store_true", help="install what is missing (asks for your password once)")
    ap.add_argument("--configure-system", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--send", nargs="+", metavar="FILE", help="send files to the phone")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    if args.configure_system:   # run as root by the .deb: device permissions and the virtual camera, no package installs
        from . import doctor
        import subprocess
        for script in (doctor.UINPUT_SETUP, doctor.CAMERA_SETUP):
            subprocess.run(["sh", "-c", script], capture_output=True)
        return 0
    if args.setup:
        from . import doctor
        return doctor.setup_cli()
    if args.doctor:
        from . import doctor
        print(doctor.text_report())
        return 0
    url, current = running()
    if args.quit:
        if url:
            try:
                tok = url.split("k=")[1]
                req = urllib.request.Request("http://127.0.0.1:47800/action", data=b'{"action":"quit"}', method="POST",
                                             headers={"X-Fylia": tok, "Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=3)
            except OSError:
                pass
        return 0
    if url and not current:   # an older Fylia is still running from before the update: replace it
        stop_running(url)
        url = None
    if url:  # already running: just show the window
        if not args.background:
            from .window import open_window
            open_window(url)
        return 0

    be_polite()
    from .core import Hub
    from .ui import make_server
    hub = Hub()
    server, url = make_server(hub)
    hub.start()
    hub.updater.loop()
    print(f"Fylia is running. Dashboard: {url}", flush=True)
    if not args.background:
        from .window import open_window
        mode = open_window(url)
        if mode == "browser":
            hub.log("warn", "Fylia is open in your browser. Open Setup to install the window parts.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        hub.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
