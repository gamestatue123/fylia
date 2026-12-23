"""Wayland screen sharing helper. Run as:  python3 -m fylia.castd WIDTH FPS QUALITY

Asks the desktop's ScreenCast portal for permission (the desktop shows its own "share your screen" window the first time),
then writes JPEG pictures to stdout until it is stopped. Progress goes to stderr as lines:
    prompt {}            waiting for the person to allow it
    info {"w":..,"h":..} the shared monitor's size
    error {"why":..}     it cannot work
It is its own process so closing it hands the screen back, and so Fylia itself never needs a GUI library.
"""
import json, os, secrets, signal, subprocess, sys

def say(kind, **data):
    sys.stderr.write(kind + " " + json.dumps(data) + "\n")
    sys.stderr.flush()

try:
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
except (ImportError, ValueError):
    say("error", why="python3-gi is missing")
    sys.exit(2)

PORTAL, PATH, CAST = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.ScreenCast"
V = GLib.Variant

def main():
    width, fps, quality = (int(x) for x in (sys.argv[1:4] + ["1280", "6", "55"][len(sys.argv) - 1:])[:3])
    token_file = os.environ.get("FYLIA_CAST_TOKEN", "")
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    sender = bus.get_unique_name()[1:].replace(".", "_")

    def portal(method, build, timeout=120):
        """Call a portal method and wait for the answer it sends back as a signal."""
        token = "fy" + secrets.token_hex(4)
        path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        got, loop = {}, GLib.MainLoop()

        def answer(conn, who, obj, iface, sig, params, data=None):
            got["r"] = params.unpack()
            loop.quit()
        sub = bus.signal_subscribe(PORTAL, "org.freedesktop.portal.Request", "Response", path, None,
                                   Gio.DBusSignalFlags.NONE, answer, None)
        timer = GLib.timeout_add_seconds(timeout, loop.quit)
        try:
            bus.call_sync(PORTAL, PATH, CAST, method, build(token), None, Gio.DBusCallFlags.NONE, -1, None)
            if "r" not in got:
                loop.run()
        finally:
            GLib.source_remove(timer)
            bus.signal_unsubscribe(sub)
        return got.get("r")

    result = portal("CreateSession", lambda t: V("(a{sv})", ({"handle_token": V("s", t),
                                                              "session_handle_token": V("s", "fs" + secrets.token_hex(4))},)))
    if not result or result[0] != 0:
        return say("error", why="no portal")
    session = result[1]["session_handle"]

    restore = ""
    try:
        restore = open(token_file).read().strip() if token_file else ""
    except OSError:
        pass

    def prop(name):
        try:
            r = bus.call_sync(PORTAL, PATH, "org.freedesktop.DBus.Properties", "Get", V("(ss)", (CAST, name)), None,
                              Gio.DBusCallFlags.NONE, 3000, None)
            return r.unpack()[0]
        except GLib.Error:
            return 0
    cursors = prop("AvailableCursorModes")      # a bit set: 1 hidden, 2 drawn into the picture, 4 sent separately
    cursor = 2 if cursors & 2 else (1 if cursors & 1 else 0)

    def select(t):
        opts = {"handle_token": V("s", t), "types": V("u", 1), "multiple": V("b", False)}
        if cursor:
            opts["cursor_mode"] = V("u", cursor)
        if (prop("version") or 1) >= 4:           # older portals reject the remember-my-choice options
            opts["persist_mode"] = V("u", 2)
        if restore and "persist_mode" in opts:
            opts["restore_token"] = V("s", restore)
        return V("(oa{sv})", (session, opts))
    if not portal("SelectSources", select):
        return say("error", why="no sources")

    say("prompt")  # the desktop may now show its own permission window
    started = portal("Start", lambda t: V("(osa{sv})", (session, "", {"handle_token": V("s", t)})), timeout=300)
    if not started or started[0] != 0 or not started[1].get("streams"):
        return say("error", why="cancelled")
    results = started[1]
    if token_file and results.get("restore_token"):
        try:
            fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            os.write(fd, results["restore_token"].encode())
            os.close(fd)
        except OSError:
            pass
    node, props = results["streams"][0]
    size = props.get("size") or (0, 0)
    pos = props.get("position") or (0, 0)

    reply, fds = bus.call_with_unix_fd_list_sync(PORTAL, PATH, CAST, "OpenPipeWireRemote",
                                                 V("(oa{sv})", (session, {})), GLib.VariantType("(h)"),
                                                 Gio.DBusCallFlags.NONE, -1, None, None)
    pw_fd = fds.get(reply.unpack()[0])

    scale = ["video/x-raw"]
    if size[0] and size[1]:
        out_w = min(width, size[0]) & ~1
        out_h = (round(size[1] * out_w / size[0])) & ~1
        scale = [f"video/x-raw,width={out_w},height={out_h}"]
        say("info", w=size[0], h=size[1], x=pos[0], y=pos[1])
    cmd = ["gst-launch-1.0", "-q", "pipewiresrc", f"fd={pw_fd}", f"path={node}", "do-timestamp=true", "!",
           "videorate", "drop-only=true", f"max-rate={fps}", "!", "videoscale", "!", *scale, "!",
           "videoconvert", "!", "jpegenc", f"quality={quality}", "!", "fdsink", "fd=1"]
    gst = subprocess.Popen(cmd, pass_fds=[pw_fd], stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(pw_fd)

    def stop(*_):
        gst.terminate()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    code = gst.wait()
    try:
        bus.call_sync(PORTAL, session, "org.freedesktop.portal.Session", "Close", None, None, Gio.DBusCallFlags.NONE, 2000, None)
    except GLib.Error:
        pass
    if code not in (0, -15):
        say("error", why=f"gstreamer exited with {code}")

if __name__ == "__main__":
    try:
        main()
    except GLib.Error as e:   # tell Fylia why, in words, instead of dying silently
        say("error", why=str(e.message)[:200])
    except Exception as e:
        say("error", why=f"{type(e).__name__}: {e}"[:200])
