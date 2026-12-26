"""Local dashboard. Listens on 127.0.0.1 only and needs a per-install token."""
import hmac, json, os, queue, secrets, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import doctor, system
from .capture import SCREEN
from .share import Share

WEB = Path(__file__).parent / "web"
ACTIONS = {"notif_dismiss": ("key",), "notif_reply": ("key", "text"), "sms_send": ("to", "text"),
           "dial": ("number",), "ring": (), "call_action": ("action",), "media_cmd": ("cmd",),
           "url": ("url",), "clip": ("text",), "mirror_req": ("on",)}

def token_for(hub):
    path = hub.dir / "ui-token"
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, secrets.token_urlsafe(24).encode())
        os.close(fd)
    return path.read_text().strip()

def qr_svg(text):
    try:
        import qrcode
    except ImportError:
        return ""
    q = qrcode.QRCode(border=2)
    q.add_data(text)
    q.make()
    m = q.get_matrix()
    d = "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(m) for x, on in enumerate(row) if on)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {len(m)} {len(m)}" shape-rendering="crispEdges">'
            f'<rect width="100%" height="100%" fill="#fff"/><path d="{d}" fill="#000"/></svg>')

def make_server(hub, port=47800):
    token = token_for(hub)
    share = Share()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):
            pass

        def reply(self, code, body=b"", ctype="application/json", extra=()):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def allowed(self, query):
            host = self.headers.get("Host", "").rsplit(":", 1)[0]
            given = self.headers.get("X-Fylia") or query.get("k", [""])[0]
            return host in ("127.0.0.1", "localhost") and hmac.compare_digest(given.encode(), token.encode())

        def do_GET(self):
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if url.path in ("/icon.svg", "/icon.png"):  # the window and taskbar icon: public, harmless
                name = url.path[1:]
                f = WEB.parent.parent / name
                if f.is_file():
                    return self.reply(200, f.read_bytes(), "image/svg+xml" if name.endswith("svg") else "image/png")
                return self.reply(404)
            if not self.allowed(query):
                return self.reply(403, b"Open Fylia with the 'fylia' command.", "text/plain")
            if url.path == "/":
                csp = "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' data:"
                return self.reply(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8",
                                  [("Content-Security-Policy", csp)])
            if url.path == "/state":
                data = hub.snapshot()
                data["pairing"]["qr"] = qr_svg(data["pairing"]["link"])
                if data["pairing"]["remote"]:
                    data["pairing"]["remote"]["qr"] = qr_svg(data["pairing"]["remote"]["link"])
                data["getapp"] = share.info()
                data["getapp"]["qr"] = qr_svg(data["getapp"]["url"]) if data["getapp"]["active"] else ""
                return self.reply(200, json.dumps(data).encode())
            if url.path == "/health":
                items = doctor.report(hub)
                todo = [i["id"] for i in items if not i["ok"]]
                return self.reply(200, json.dumps({"items": items, "command": doctor.fix_command(todo) if todo else ""}).encode())
            if url.path == "/events":
                return self.events()
            if url.path == "/mirror":
                return self.mirror()
            if url.path == "/cam":
                return self.camera()
            if url.path in ("/cam.jpg", "/mirror.jpg"):
                return self.still(url)
            self.reply(404)

        def events(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            q = queue.Queue()
            hub.listeners.append(q)
            try:
                while True:
                    try:
                        msg = f"data: {json.dumps(q.get(timeout=15))}\n\n"
                    except queue.Empty:
                        msg = ": keep-alive\n\n"
                    self.wfile.write(msg.encode())
                    self.wfile.flush()
            except OSError:
                pass
            finally:
                hub.listeners.remove(q)

        def mirror(self):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=f")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            seen = -1
            try:
                while True:
                    with hub.mirror_cond:
                        hub.mirror_cond.wait_for(lambda: hub.mirror_seq != seen or not hub.mirror_frame, 30)
                        frame, seen = hub.mirror_frame, hub.mirror_seq
                    if not frame:
                        return
                    self.wfile.write(b"--f\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(frame)
                                     + frame + b"\r\n")
                    self.wfile.flush()
            except OSError:
                pass

        def still(self, url):
            """One current frame, waiting up to 2 s for a newer one than ?after=N. Webviews play this smoothly,
            where a multipart stream often stops after its first picture."""
            try:
                after = int(parse_qs(url.query).get("after", ["-1"])[0])
            except ValueError:
                after = -1
            if url.path == "/cam.jpg":
                st = hub.studio
                with st.cond:
                    st.cond.wait_for(lambda: st.seq != after or not st.frame, 2)
                    seq = st.seq
                frame = st.preview()
            else:
                with hub.mirror_cond:
                    hub.mirror_cond.wait_for(lambda: hub.mirror_seq != after or not hub.mirror_frame, 2)
                    frame, seq = hub.mirror_frame, hub.mirror_seq
            if not frame:
                return self.reply(204)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Seq", str(seq))
            self.send_header("Content-Length", str(len(frame)))
            self.end_headers()
            self.wfile.write(frame)

        def camera(self):
            """Live webcam preview as a motion-JPEG stream: works in the dashboard and as an OBS Browser source."""
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=f")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            studio, seen = hub.studio, -1
            try:
                while True:
                    with studio.cond:
                        studio.cond.wait_for(lambda: studio.seq != seen or not studio.frame, 30)
                        seen, live = studio.seq, bool(studio.frame)
                    if not live:
                        return
                    frame = studio.preview()
                    self.wfile.write(b"--f\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(frame) + frame + b"\r\n")
                    self.wfile.flush()
                    time.sleep(0.08)  # about 12 previews a second is plenty and keeps the CPU quiet
            except OSError:
                pass

        def do_POST(self):
            url = urlparse(self.path)
            if not self.headers.get("X-Fylia") or not self.allowed({}):
                return self.reply(403)
            length = int(self.headers.get("Content-Length") or 0)
            if url.path == "/send":
                name = parse_qs(url.query).get("name", ["file"])[0]
                ok = hub.send_stream(name, length, self.rfile)
                return self.reply(200 if ok else 409, json.dumps({"ok": ok}).encode())
            if length > 200_000:
                return self.reply(413)
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
                action = data["action"]
            except (ValueError, KeyError, TypeError):
                return self.reply(400)
            if action == "forget":
                hub.forget(str(data.get("id")))
                ok = True
            elif action == "serve_app":
                if data.get("on"):
                    ok = share.start()
                else:
                    share.stop()
                    ok = True
            elif action in ("mic_req", "cam_req"):
                kind, on = action[:3], bool(data.get("on"))
                err = hub.studio.request(kind, on, data.get("facing"))
                if err:
                    hub.emit("toast", err)
                if not on:
                    hub.studio.stop(kind)
                ok = not err
            elif action == "update_mode":
                ok = hub.updater.set_mode(str(data.get("mode")))
            elif action == "update_check":
                threading.Thread(target=lambda: hub.updater.check(True), daemon=True).start()
                ok = True
            elif action == "update_download":
                threading.Thread(target=hub.updater.download_now, daemon=True).start()
                ok = True
            elif action == "update_install":
                def go():
                    why = hub.updater.install()
                    hub.emit("toast", why or "Update installed. Restart Fylia to use it.")
                threading.Thread(target=go, daemon=True).start()
                ok = True
            elif action == "handover_set":
                hub.handover.set_enabled(bool(data.get("on")))
                ok = True
            elif action == "hp_move":
                def move():
                    hub.emit("toast", hub.handover.move("phone" if data.get("to") == "phone" else "computer"))
                threading.Thread(target=move, daemon=True).start()
                ok = True
            elif action == "audio_set":
                if data.get("on"):
                    peers = [p for p in hub.peers.values() if p.alive]
                    if not peers:
                        hub.emit("toast", "Your phone is not connected")
                        ok = False
                    else:
                        why = hub.audio.start(peers[0], data.get("priority"))
                        if why:
                            hub.emit("toast", why)
                        peers[0].send({"t": "audio_state", **hub.audio.status()})
                        ok = not why
                else:
                    hub.audio.stop()
                    ok = True
            elif action == "hp_refresh":
                hub.broadcast({"t": "bt_query"})
                threading.Thread(target=hub.handover.refresh, daemon=True).start()
                ok = True
            elif action == "hp_device":
                hub.handover.cfg["mac"] = str(data.get("mac", "")).upper()[:17]
                hub.handover._save()
                hub.handover.push()
                ok = True
            elif action == "life":
                hub.life.handle(str(data.get("op", "")), data, source="computer")
                ok = True
            elif action == "fix":
                ok = doctor.fix(hub, str(data.get("feature", "all"))[:20])
            elif action == "screen_check":
                def check():
                    hub.emit("toast", "Checking... your computer may ask to share the screen. Choose Share.")
                    frame = system.screenshot_jpeg(640, 40)
                    hub.emit("toast", "Screen sharing works" if frame is not None else SCREEN.problem())
                    SCREEN.stop()
                    hub.emit("health", None)
                threading.Thread(target=check, daemon=True).start()
                ok = True
            elif action == "quit":
                self.reply(200, b'{"ok":true}')
                hub.shutdown()
                os._exit(0)
            elif action == "new_code":
                hub.new_code()
                ok = True
            elif action in ACTIONS:
                msg = {"t": action, **{k: data.get(k) for k in ACTIONS[action]}}
                ok = hub.broadcast(msg)
                if ok and action == "notif_dismiss":
                    hub.notifications.pop(data.get("key"), None)
                    hub.emit("notif_gone", data.get("key"))
                if action == "mirror_req" and not data.get("on"):
                    hub._mirror_end()
            else:
                return self.reply(400)
            self.reply(200, json.dumps({"ok": ok}).encode())

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.share = share
    hub.share = share
    return server, f"http://127.0.0.1:{server.server_address[1]}/?k={token}"
