"""Hands the Android app to a phone on the same network. Serves one file, for a short time."""
import shutil, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .core import lan_ip

PORT, MINUTES = 47803, 10
HERE = Path(__file__).resolve().parent

def find_apk():
    for p in (HERE.parent / "Fylia.apk", HERE.parents[1] / "Fylia.apk", HERE.parents[1] / "android/out/Fylia.apk"):
        if p.is_file():
            return p
    return None

class Share:
    def __init__(self, apk=None, port=PORT):
        self.apk = Path(apk) if apk else find_apk()
        self.port, self.server, self.until = port, None, 0
        self.lock = threading.Lock()

    def start(self):
        apk = self.apk
        with self.lock:
            if not apk:
                return False
            self.until = time.time() + MINUTES * 60
            if self.server:
                return True

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *a):
                    pass

                def do_GET(self):
                    if self.path not in ("/", "/Fylia.apk"):
                        return self.send_error(404)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.android.package-archive")
                    self.send_header("Content-Disposition", 'attachment; filename="Fylia.apk"')
                    self.send_header("Content-Length", str(apk.stat().st_size))
                    self.end_headers()
                    with apk.open("rb") as f:
                        shutil.copyfileobj(f, self.wfile)

            try:
                self.server = ThreadingHTTPServer(("0.0.0.0", self.port), Handler)
            except OSError:
                return False
            self.server.daemon_threads = True
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            threading.Thread(target=self._expire, args=(self.server,), daemon=True).start()
            return True

    def _expire(self, server):
        while self.server is server and time.time() < self.until:
            time.sleep(1)
        if self.server is server:
            self.stop()

    def stop(self):
        with self.lock:
            server, self.server = self.server, None
        if server:
            server.shutdown()
            server.server_close()

    def info(self):
        on = self.server is not None
        url = f"http://{lan_ip()}:{self.server.server_address[1]}/Fylia.apk" if on else ""
        return {"available": self.apk is not None, "active": on, "url": url,
                "left": max(0, int(self.until - time.time())) if on else 0}
