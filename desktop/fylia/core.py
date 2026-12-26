"""Fylia hub: pairing, the encrypted device link and every feature handler."""
import base64, collections, datetime, hashlib, hmac, json, os, secrets, select, socket, ssl, struct, threading, time
from pathlib import Path

try:  # preferred; without it Fylia makes its certificate with the openssl program instead
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
except ImportError:
    x509 = None

from . import __version__, system
from .capture import SCREEN
from .handover import Handover
from .audiobridge import AudioBridge
from .life import Life
from .masterkey import Masterkey
from .studio import Studio

PORT, DISCOVERY_PORT = 47801, 47802
MAX_HEADER, MAX_BODY = 256 * 1024, 4 * 1024 * 1024
CHUNK = 192 * 1024
MAX_FILE = 8 * 1024 ** 3
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()

def mac(secret, *parts):
    return hmac.new(secret.encode(), "|".join(parts).encode(), hashlib.sha256).hexdigest()

def safe_name(name):
    name = os.path.basename(str(name).replace("\\", "/")).strip().lstrip(".")
    name = "".join(c for c in name if c.isprintable())
    stem, ext = os.path.splitext(name)
    return (stem[:120] + ext[:16]) or "file"

def unique_path(folder, name):
    path, n = folder / name, 1
    stem, ext = os.path.splitext(name)
    while path.exists() or path.with_name(path.name + ".part").exists():
        path = folder / f"{stem} ({n}){ext}"
        n += 1
    return path

class Peer:
    """One authenticated phone."""
    def __init__(self, sock, device_id, name):
        self.sock, self.id, self.name = sock, device_id, name
        self.lock = threading.Lock()
        self.alive = True
        self.incoming = {}
        self.screen_on = False
        self.screen_ack = threading.Event()

    def send(self, header, body=b""):
        data = json.dumps(header).encode()
        try:
            with self.lock:
                self.sock.sendall(struct.pack(">II", len(data), len(body)) + data + body)
            return True
        except (OSError, ValueError):
            self.close()
            return False

    def close(self):
        self.alive = False
        self.screen_on = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

def recv_exact(sock, n, lock):
    buf = bytearray()
    while len(buf) < n:
        if not sock.pending() and not select.select([sock], [], [], 45)[0]:
            raise ConnectionError("timed out")
        with lock:
            sock.settimeout(0)
            try:
                part = sock.recv(min(n - len(buf), 65536))
            except ssl.SSLWantReadError:
                continue
            finally:
                sock.settimeout(45)
        if not part:
            raise ConnectionError("closed")
        buf += part
    return bytes(buf)

def recv_frame(sock, lock, max_body=MAX_BODY):
    hl, bl = struct.unpack(">II", recv_exact(sock, 8, lock))
    if hl > MAX_HEADER or bl > max_body:
        raise ConnectionError("frame too large")
    header = json.loads(recv_exact(sock, hl, lock))
    if not isinstance(header, dict):
        raise ConnectionError("bad header")
    return header, recv_exact(sock, bl, lock) if bl else b""

class Hub:
    def __init__(self, data_dir=None, download_dir=None, port=PORT, outbox_dir=None):
        self.dir = Path(data_dir or system.config_dir())
        old = Path.home() / ".config" / "fylia"  # Windows used to keep its files here; move them to the proper place
        if not data_dir and system.WIN and old.is_dir() and not self.dir.exists():
            import shutil
            shutil.copytree(old, self.dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.dir, 0o700)
        except OSError:
            pass
        self.downloads = Path(download_dir or system.downloads_dir())
        self.outbox = Path(outbox_dir or Path.home() / "Fylia Send")
        self.port = port
        self.name = socket.gethostname()
        self._remote = ("", 0.0)
        self.devices = self._load("devices.json", {})
        self.peers = {}
        self.lock = threading.RLock()
        self.listeners = []
        self._assisted = {}
        self.history = collections.deque(maxlen=60)
        self.notifications = collections.OrderedDict()
        self.state = {"battery": None, "call": None, "phone_media": None, "pc_media": None}
        self.mirror_frame = b""
        self.mirror_cond = threading.Condition()
        self.mirror_seq = 0
        self.last_clip = None
        self.studio, self.masterkey, self.handover = Studio(self), Masterkey(self), Handover(self)
        self.audio = AudioBridge(self)
        self.life = Life(self)
        from .updater import Updater
        self.updater = Updater(self)
        self.on_quit = None
        self.phone_audio = False
        self.screen_quality = (1280, 55)
        self.code, self.code_expiry, self.failures = "", 0, 0
        self.cert, self.key = self.dir / "cert.pem", self.dir / "key.pem"
        self._ensure_cert()
        der = ssl.PEM_cert_to_DER_cert(self.cert.read_text())
        self.fingerprint = hashlib.sha256(der).hexdigest()
        self.new_code()

    # ---------- storage ----------
    def _load(self, name, default):
        try:
            return json.loads((self.dir / name).read_text())
        except (OSError, ValueError):
            return default

    def _save_devices(self):
        path = self.dir / "devices.json"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.devices, f)

    def _ensure_cert(self):
        if self.cert.exists() and self.key.exists():
            return
        if x509 is None:
            import subprocess
            r = subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                                "-keyout", str(self.key), "-out", str(self.cert), "-days", "3650", "-subj", "/CN=Fylia"],
                               capture_output=True)
            if r.returncode != 0:
                raise SystemExit("Fylia needs the 'cryptography' Python package or the 'openssl' program to create its secure link.")
            os.chmod(self.key, 0o600)
            return
        key = ec.generate_private_key(ec.SECP256R1())
        who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Fylia")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(who).issuer_name(who)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=2))
                .not_valid_after(now + datetime.timedelta(days=3650))
                .sign(key, hashes.SHA256()))
        fd = os.open(self.key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
        self.cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    # ---------- UI events ----------
    def emit(self, kind, data):
        for q in list(self.listeners):
            q.put({"kind": kind, "data": data})

    def assist(self, feature, text):
        """Tell the phone AND the computer what is wrong, and start the fix, so nobody has to hunt for a setting."""
        self.broadcast({"t": "result", "message": text[:200]})
        self.emit("toast", text)
        from . import doctor
        now = time.time()
        if now - self._assisted.get(feature, 0) > 300:
            self._assisted[feature] = now
            if doctor.fix(self, feature):
                self.broadcast({"t": "result", "message": "Setting this up. Approve the password window on your computer."})
                system.notify("Fylia", "Type your password to finish setting up. This happens once.")

    def log(self, icon, text):
        item = {"icon": icon, "text": text[:300], "time": int(time.time())}
        self.history.appendleft(item)
        self.emit("history", item)

    def new_code(self):
        self.code = "".join(secrets.choice(ALPHABET) for _ in range(12))
        self.code_expiry = time.time() + 600
        self.failures = 0

    def pairing(self):
        if time.time() > self.code_expiry:
            self.new_code()
        ip = lan_ip()
        pretty = "-".join(self.code[i:i + 4] for i in range(0, 12, 4))
        link = f"fylia://pair?h={ip}&p={self.port}&c={self.code}"
        out = {"ip": ip, "port": self.port, "code": pretty, "link": link, "remote": None}
        away = self.remote_address()
        if away and away != ip:
            out["remote"] = {"ip": away, "link": f"fylia://pair?h={away}&p={self.port}&c={self.code}"}
        return out

    def remote_address(self):
        """An address that reaches this computer from outside the home network (Tailscale or one you set)."""
        value, stamp = self._remote
        if time.time() - stamp > 60:
            value = system.remote_ip()
            self._remote = (value, time.time())
        return value

    def snapshot(self):
        return {"name": self.name, "pairing": self.pairing(), "state": self.state,
                "devices": [{"id": i, "name": d["name"], "online": i in self.peers, "version": getattr(self.peers.get(i), "app", "")}
                            for i, d in self.devices.items()],
                "notifications": list(self.notifications.values())[::-1],
                "history": list(self.history), "capabilities": system.capabilities(),
                "downloads": str(self.downloads), "outbox": str(self.outbox),
                "studio": self.studio.snapshot(), "headphones": self.handover.status(), "audio": self.audio.status(), "actions_file": str(self.masterkey.path),
                "os": system.OS, "osName": system.friendly_os(), "version": __version__, "life": self.life.snapshot(), "update": self.updater.snapshot(),
                "screen": SCREEN.status()}

    def forget(self, device_id):
        with self.lock:
            self.devices.pop(device_id, None)
            self._save_devices()
            peer = self.peers.pop(device_id, None)
        if peer:
            peer.close()
        self.emit("refresh", None)

    # ---------- network ----------
    def start(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(self.cert, self.key)
        self.server = socket.create_server(("0.0.0.0", self.port))
        self.port = self.server.getsockname()[1]
        for target, args in ((self._accept, (ctx,)), (self._discovery, ()),
                             (self._watch_clipboard, ()), (self._watch_media, ()),
                             (self._watch_outbox, ()), (self._watch_stats, ())):
            threading.Thread(target=target, args=args, daemon=True).start()

    def _accept(self, ctx):
        slots = threading.BoundedSemaphore(16)
        while True:
            raw, addr = self.server.accept()
            try:
                raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            if not slots.acquire(blocking=False):
                raw.close()
                continue
            def run(raw=raw):
                try:
                    self._serve(ctx, raw)
                finally:
                    slots.release()
            threading.Thread(target=run, daemon=True).start()

    def _serve(self, ctx, raw):
        peer = None
        try:
            raw.settimeout(10)
            sock = ctx.wrap_socket(raw, server_side=True)
            peer = self._handshake(sock)
            if not peer:
                return
            sock.settimeout(45)  # phone pings every 15 s
            while peer.alive:
                header, body = recv_frame(sock, peer.lock)
                try:
                    self.handle(peer, header, body)
                except (KeyError, TypeError, ValueError, OSError) as e:
                    self.log("warn", f"Skipped a bad message: {type(e).__name__}")
        except (OSError, ValueError, ConnectionError, struct.error):
            pass
        finally:
            if peer:
                self._drop(peer)
            raw.close()

    def _handshake(self, sock):
        hello, _ = recv_frame(sock, threading.Lock(), max_body=0)
        did, name = str(hello.get("id", ""))[:64], str(hello.get("name", "Phone"))[:60]
        nonce, proof = str(hello.get("nonce", "")), str(hello.get("proof", ""))
        pairing = hello.get("mode") == "pair"
        tmp = Peer(sock, did, name)
        tmp.app = str(hello.get("app", ""))[:20]
        with self.lock:
            if pairing:
                ok = time.time() < self.code_expiry and self.failures < 8
                secret = self.code
            else:
                secret = self.devices.get(did, {}).get("key", "")
                ok = bool(secret)
            ok = ok and bool(did) and hmac.compare_digest(proof.encode(), mac(secret, "c", self.fingerprint, nonce).encode())
            if not ok:
                if pairing:
                    self.failures += 1
                tmp.send({"t": "denied"})
                return None
            welcome = {"t": "welcome", "name": self.name, "app": __version__, "proof": mac(secret, "s", self.fingerprint, nonce)}
            if pairing:
                welcome["key"] = secrets.token_hex(32)
                self.devices[did] = {"name": name, "key": welcome["key"]}
                self._save_devices()
                self.new_code()  # a code pairs one phone, once
        tmp.send(welcome)  # must be the first frame, so register for broadcasts afterwards
        with self.lock:
            old = self.peers.pop(did, None)
            self.peers[did] = tmp
        if old:
            old.close()
        self.log("link", f"{name} {'paired' if pairing else 'connected'}")
        tmp.send({"t": "actions", "list": self.masterkey.listing()})
        tmp.send({"t": "life_state", **self.life.snapshot()})
        self.life.on_peers(True)
        if self.state["pc_media"]:
            tmp.send({"t": "media", **self.state["pc_media"]})
        self.emit("refresh", None)
        return tmp

    def _drop(self, peer):
        peer.close()
        with self.lock:
            if self.peers.get(peer.id) is peer:
                del self.peers[peer.id]
                if self.audio.peer is peer or not self.peers:
                    threading.Thread(target=self.audio.stop, daemon=True).start()
                if not self.peers:
                    self.studio.stop()
                    SCREEN.stop()
                    self.life.on_peers(False)
                    self.handover.update(False, immediately=True)
                    threading.Thread(target=self.handover.forget_phone, daemon=True).start()
                    self.state.update(battery=None, call=None, phone_media=None)
                    self.notifications.clear()
        for f, part, *_ in peer.incoming.values():
            f.close()
            part.unlink(missing_ok=True)
        peer.incoming.clear()
        self.log("off", f"{peer.name} disconnected")
        self.emit("refresh", None)

    def _discovery(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", DISCOVERY_PORT))
        except OSError:
            return
        while True:
            data, addr = s.recvfrom(256)
            if data == b"FYLIA?":
                s.sendto(f"FYLIA!{self.port}".encode(), addr)

    def broadcast(self, header, body=b""):
        sent = False
        for p in list(self.peers.values()):
            sent = p.send(header, body) or sent
        return sent

    # ---------- watchers ----------
    def _watch_clipboard(self):
        self.last_clip = system.clip_get()
        while True:
            time.sleep(2.5)
            if not self.peers and not self.life.wants_clipboard():  # nobody to tell and no history wanted: no work at all
                continue
            text = system.clip_get()
            if text and text != self.last_clip and len(text) < 100_000:
                self.last_clip = text
                self.life.clip_seen(text)
                if self.broadcast({"t": "clip", "text": text}):
                    self.log("clip", "Copied text sent to phone")

    def _watch_media(self):
        while True:
            time.sleep(5)
            if not self.peers:
                continue
            m = system.media_state()
            if m != self.state["pc_media"]:
                self.state["pc_media"] = m
                if m:
                    self.broadcast({"t": "media", **m})

    def _watch_stats(self):
        """A light heartbeat of how busy this computer is, for the phone's Masterkey card."""
        while True:
            time.sleep(15)
            if self.peers:
                s = system.stats()
                if s:
                    self.broadcast({"t": "stats", **s})

    def _watch_outbox(self):
        """Anything dropped in the send folder goes to the phone, then moves to .sent. Works from any file manager."""
        seen, failed = {}, {}
        while True:
            time.sleep(2)
            if not self.peers:
                continue
            try:
                self.outbox.mkdir(parents=True, exist_ok=True)
                names = [p for p in self.outbox.iterdir() if p.is_file() and not p.name.startswith(".")
                         and not p.name.endswith((".part", ".crdownload", "~"))]
            except OSError:
                continue
            seen = {p: seen.get(p) for p in names}
            if not self.peers:
                continue
            for p in names:
                try:
                    st = p.stat()
                except OSError:
                    continue
                stamp = (st.st_size, st.st_mtime_ns)
                if seen[p] != stamp:  # still being copied: wait until it stops changing
                    seen[p] = stamp
                    continue
                if failed.get(p, 0) >= 3 or st.st_size > MAX_FILE:
                    continue
                try:
                    with p.open("rb") as f:
                        ok = self.send_stream(p.name, st.st_size, f)
                except OSError:
                    ok = False
                if ok:
                    done = self.outbox / ".sent"
                    done.mkdir(exist_ok=True)
                    try:
                        p.rename(unique_path(done, p.name))
                    except OSError:
                        p.unlink(missing_ok=True)
                    seen.pop(p, None)
                else:
                    failed[p] = failed.get(p, 0) + 1

    # ---------- features ----------
    def handle(self, peer, h, body):
        t = h.get("t")
        if t == "ping":
            peer.send({"t": "pong"})
        elif t == "clip":
            self.last_clip = str(h["text"])[:100_000]
            system.clip_set(self.last_clip)
            self.life.clip_seen(self.last_clip)
            self.log("clip", "Clipboard received from phone")
        elif t == "file_start":
            self._file_start(peer, h)
        elif t == "file_chunk":
            self._file_chunk(peer, h, body)
        elif t == "file_end":
            self._file_end(peer, h)
        elif t == "notif":
            n = {k: str(h.get(k, ""))[:1000] for k in ("key", "app", "title", "text")}
            n["can_reply"] = bool(h.get("can_reply"))
            n["icon"] = base64.b64encode(body).decode() if len(body) < 60_000 else ""
            old = self.notifications.pop(n["key"], None)
            self.notifications[n["key"]] = n
            while len(self.notifications) > 40:
                self.notifications.popitem(last=False)
            if not old or (old["title"], old["text"]) != (n["title"], n["text"]):
                if not self.life.quiet():  # held back during a focus session; still listed in the dashboard
                    system.notify(f"{n['app']}: {n['title']}", n["text"])
                self.emit("notif", n)
        elif t == "notif_gone":
            if self.notifications.pop(str(h["key"]), None):
                self.emit("notif_gone", h["key"])
        elif t == "battery":
            self.state["battery"] = {"level": int(h["level"]), "charging": bool(h["charging"])}
            self.emit("state", self.state)
            self.life.on_battery(self.state["battery"])
        elif t == "update_req":
            sh = getattr(self, "share", None)
            if sh is not None and sh.apk and sh.start():
                peer.send({"t": "update_url", "url": sh.info()["url"]})
            else:
                peer.send({"t": "update_url", "url": "", "why": "This computer has no app file to share. Reinstall the computer app."})
        elif t == "loc":
            try:
                self.state["loc"] = {"lat": float(h["lat"]), "lon": float(h["lon"]), "acc": int(h.get("acc", 0)),
                                     "age": int(h.get("age", 0)), "at": time.time()}
                self.emit("state", self.state)
            except (KeyError, TypeError, ValueError):
                pass
        elif t == "call":
            self._call(peer, str(h.get("state")), str(h.get("number", ""))[:40])
        elif t == "media":
            self.state["phone_media"] = {"title": str(h.get("title", "")), "artist": str(h.get("artist", "")),
                                         "playing": bool(h.get("playing"))}
            self.emit("state", self.state)
            self._audio_changed()
        elif t == "media_cmd":
            system.media_cmd(h.get("cmd"))
        elif t == "volume":
            system.volume(int(h["step"]))
        elif t == "pointer":
            system.pointer(h["dx"], h["dy"])
        elif t == "click":
            system.click(h.get("button"))
        elif t == "scroll":
            system.scroll(int(h["dy"]))
        elif t == "key":
            system.key(h.get("name"))
        elif t == "gesture":
            system.gesture(h.get("name"))
        elif t == "type":
            system.type_text(str(h["text"]))
        elif t == "url":
            if system.open_url(h.get("url")):
                self.log("link", "Opened a link from phone")
        elif t == "result":
            self.emit("toast", str(h.get("message", ""))[:200])
        elif t == "mirror_frame":
            with self.mirror_cond:
                first = not self.mirror_frame
                self.mirror_frame, self.mirror_seq = body, self.mirror_seq + 1
                self.mirror_cond.notify_all()
            if first:
                self.emit("mirror", True)
        elif t == "mirror_stop":
            self._mirror_end()
        elif t == "screen_req":
            self._screen(peer, bool(h.get("on")))
        elif t == "screen_ack":
            peer.screen_ack.set()
        elif t == "hp_refresh":
            peer.send({"t": "bt_query"})
            self.handover.refresh()
        elif t == "bt_state":
            self.handover.on_phone_state(h)
        elif t == "hp_result":
            self.handover.on_phone_result(h)
        elif t == "fix":
            from . import doctor
            doctor.fix(self, str(h.get("feature", "all"))[:20])
        elif t == "life":
            self.life.handle(str(h.get("op", "")), h, source="phone")
        elif t == "hp_move":
            threading.Thread(target=lambda: peer.send({"t": "result", "message": self.handover.move(
                "phone" if h.get("to") == "phone" else "computer")}), daemon=True).start()
        elif t == "screen_tap":
            if peer.screen_on:
                system.tap(h["x"], h["y"], rect=SCREEN.rect)
        elif t == "screen_scroll" and peer.screen_on:
            dy, dx = int(h.get("dy") or 0), int(h.get("dx") or 0)
            if dy:
                system.scroll(max(-10, min(10, dy)))
            if dx:
                system.hscroll(max(-10, min(10, dx)))
        elif t == "screen_click" and peer.screen_on:
            system.tap(h["x"], h["y"], "right" if h.get("button") == "right" else "left", rect=SCREEN.rect)
        elif t == "audio_req":
            if h.get("on"):
                why = self.audio.start(peer, h.get("priority"))
                peer.send({"t": "audio_state", **self.audio.status()})
                if why:
                    peer.send({"t": "result", "message": why})
            else:
                self.audio.stop()
        elif t == "screen_drag" and peer.screen_on:
            phase = h.get("phase")
            if phase in ("down", "move", "up"):
                system.drag(phase, h.get("x", 0), h.get("y", 0), rect=SCREEN.rect)
        elif t == "mic_chunk":
            self.studio.mic_chunk(h, body)
        elif t == "mic_stop":
            self.studio.stop("mic")
        elif t == "cam_frame":
            self.studio.cam_frame(h, body)
        elif t == "cam_stop":
            self.studio.stop("cam")
        elif t == "action":
            peer.send({"t": "result", "message": self.masterkey.run(str(h.get("id")), bool(h.get("confirm")))})

    def _call(self, peer, state, number):
        prev = self.state["call"]
        self.state["call"] = None if state == "idle" else {"state": state, "number": number}
        if state == "ringing" and not (prev and prev["state"] == "ringing" and prev["number"]):
            system.notify("Incoming call", number or peer.name)
        if state != "idle" and not prev:
            m = system.media_state()
            self.resume = bool(m and m["playing"])
            if self.resume:
                system.media_cmd("pause")
        if state == "idle" and prev and getattr(self, "resume", False):
            system.media_cmd("play")
        self.emit("state", self.state)
        self._audio_changed()

    def _audio_changed(self):
        pm = self.state["phone_media"]
        busy = bool(self.state["call"]) or bool(pm and pm.get("playing"))
        if busy != self.phone_audio:
            self.phone_audio = busy
            pass    # Bluetooth headphone switching was removed in 0.8: sound goes through the audio bridge instead

    def _mirror_end(self):
        with self.mirror_cond:
            self.mirror_frame = b""
            self.mirror_cond.notify_all()
        self.emit("mirror", False)

    def _screen(self, peer, on):
        if on and not peer.screen_on:
            peer.screen_on = True
            SCREEN._sig = None   # a new viewer always gets a first picture
            def stream():
                last, streaming, idle = b"", False, 0
                try:
                    if system.WAYLAND_SESSION and not SCREEN.chosen:
                        peer.send({"t": "result", "message": "Your computer may ask to share the screen. Choose Share."})
                        system.notify("Fylia", "Choose Share in the window that appeared, so your phone can see this screen.")
                    while peer.alive and peer.screen_on:
                        began = time.perf_counter()
                        frame = system.screenshot_jpeg(*self.screen_quality)
                        if frame is None:
                            text, fid = SCREEN.explain()
                            self.assist(fid or "screen", SCREEN.last_problem or text)
                            break
                        streaming = SCREEN.chosen is SCREEN.cast
                        worked = time.perf_counter() - began
                        if frame and frame != last:  # a still screen costs nothing to send
                            last = frame
                            peer.screen_ack.clear()
                            if not peer.send({"t": "screen_frame"}, frame) or not peer.screen_ack.wait(5):
                                break
                            pause = 0.03 if streaming else max(0.08, worked * 4)  # at most about a fifth of one core
                            idle = 0
                        else:
                            idle = min(idle + 1, 8)   # a screen that stays still is checked less and less often
                            pause = 0.1 if streaming else min(0.6, 0.25 + 0.05 * idle)
                        time.sleep(min(pause, 0.6))
                finally:
                    peer.screen_on = False
                    if not any(p.screen_on for p in list(self.peers.values())):
                        SCREEN.stop()  # hand the screen back: the desktop's "sharing" light goes out
            threading.Thread(target=stream, daemon=True).start()
            self.log("screen", f"Sharing this screen with {peer.name}")
        elif not on:
            peer.screen_on = False
            peer.screen_ack.set()

    def shutdown(self):
        """Let go of everything Fylia holds: the screen, the microphone and camera, the headphones."""
        for step in (self.audio.stop, self.studio.stop, SCREEN.stop, self.handover.release, self.life.save):
            try:
                step()
            except Exception:
                pass

    # ---------- files ----------
    def _file_start(self, peer, h):
        size = int(h["size"])
        if len(peer.incoming) >= 8 or not -1 <= size <= MAX_FILE:
            return
        self.downloads.mkdir(parents=True, exist_ok=True)
        path = unique_path(self.downloads, safe_name(h["name"]))
        part = path.with_name(path.name + ".part")
        peer.incoming[str(h["xid"])] = [open(part, "wb"), part, path, size, 0]

    def _file_chunk(self, peer, h, body):
        item = peer.incoming.get(str(h["xid"]))
        if not item:
            return
        item[4] += len(body)
        if item[4] > (item[3] if item[3] >= 0 else MAX_FILE):
            item[0].close()
            item[1].unlink(missing_ok=True)
            del peer.incoming[str(h["xid"])]
            return
        item[0].write(body)
        if item[3] > 0:
            self.emit("progress", {"name": item[2].name, "done": item[4], "size": item[3]})

    def _file_end(self, peer, h):
        item = peer.incoming.pop(str(h["xid"]), None)
        if not item:
            return
        f, part, path, size, got = item
        f.close()
        if h.get("ok", True) and (size < 0 or got == size):
            part.rename(path)
            self.log("file", f"Saved {path.name}")
            system.notify("File received", path.name)
            self.emit("progress", {"name": path.name, "done": 1, "size": 1})
        else:
            part.unlink(missing_ok=True)
            self.log("warn", f"{path.name} did not arrive completely")

    def send_stream(self, name, size, stream):
        """Relay `size` bytes from a file-like object to every connected phone."""
        peers = list(self.peers.values())
        if not peers:
            return False
        xid, left = secrets.token_hex(6), size
        for p in peers:
            p.send({"t": "file_start", "xid": xid, "name": safe_name(name), "size": size})
        while left > 0:
            chunk = stream.read(min(CHUNK, left))
            if not chunk:
                break
            left -= len(chunk)
            for p in peers:
                p.send({"t": "file_chunk", "xid": xid}, chunk)
        ok = left == 0 and any(p.alive for p in peers)
        for p in peers:
            p.send({"t": "file_end", "xid": xid, "ok": left == 0})
        if ok:
            self.log("file", f"Sent {safe_name(name)} to phone")
        return ok
