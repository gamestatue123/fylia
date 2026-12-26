"""Tests for the update checker: signed list accepted, tampering refused. python3 tests/update.py"""
import hashlib, http.server, json, subprocess, sys, tempfile, threading
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop"))
from fylia import updater, __version__

def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok: sys.exit(1)

site = Path(tempfile.mkdtemp())
deb = b"pretend deb"
(site / "fylia_99.0.0_all.deb").write_bytes(deb)
def publish(version, deb_sha=None, tamper=False):
    m = {"version": version, "code": 99, "notes": "Test release", "deb": {"file": "fylia_99.0.0_all.deb", "sha256": deb_sha or hashlib.sha256(deb).hexdigest(), "size": len(deb)}}
    body = json.dumps(m, sort_keys=True).encode()
    sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(ROOT / "release/fylia-update.key")], input=body, capture_output=True).stdout
    (site / "latest.json").write_bytes(body + (b" " if tamper else b""))
    (site / "latest.json.sig").write_bytes(sig)
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(site), **k)
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d/" % srv.server_address[1]
class Hub:
    dir = Path(tempfile.mkdtemp()); state = {}
    def emit(self, *a): pass
hub = Hub()

publish("99.0.0")
u = updater.Updater(hub, base); u.check(True)
check(u.snapshot()["version"] == "99.0.0" and not u.error, "a newer signed release is found")
check(not u.ready, "mode 'check' does not download")
u.set_mode("download"); u.check(True)
check(u.ready and Path(u.ready).read_bytes() == deb, "mode 'download' fetches and verifies the file")
check(u.install_command()[:3] == ["pkexec", "dpkg", "-i"], "install goes through the system password prompt")
publish("99.0.0", tamper=True)
u = updater.Updater(hub, base); u.check(True)
check(u.snapshot()["version"] == "" and "not signed" in u.error, "a changed update list is refused")
publish("99.0.0", deb_sha="0" * 64)
u = updater.Updater(hub, base); u.set_mode("download"); u.check(True)
check(not u.ready and "checksum" in u.error, "a file that does not match its checksum is refused")
publish(__version__)
u = updater.Updater(hub, base); u.check(True)
check(u.snapshot()["version"] == "", "the same version is not offered again")
u.set_mode("off"); publish("99.0.0"); u.info = None; u.check()
check(u.info is None, "mode 'off' never asks")
print("ALL PASSED")
