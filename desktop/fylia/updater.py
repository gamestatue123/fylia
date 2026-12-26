"""Finds, verifies and installs newer versions of the computer app.
The release list is a small signed file; nothing is trusted unless its signature matches the key built into this app."""
import base64, hashlib, json, os, shutil, subprocess, tempfile, threading, time, urllib.request
from pathlib import Path
from . import __version__, system

BASE = "https://raw.githubusercontent.com/gamestatue123/fylia-releases/main/"
PUBKEY = base64.b64decode("MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE3BlYw/GHsU8m3utGQuTPiZA708MJ1GjhEhM2wKuRGjY1WLV6fKcGvGpngcj8wXOE99GPqpl44amNxYu+D/ybJA==")
MODES = ("off", "check", "download")      # off: never ask; check: tell me; download: also fetch the file in the background
EVERY = 12 * 3600


def vkey(v):
    out = []
    for part in str(v or "0").split(".")[:3]:
        try: out.append(int(part))
        except ValueError: out.append(0)
    return tuple(out + [0] * (3 - len(out)))


def verify(body, sig, pubkey=PUBKEY):
    """True only if `sig` (DER ECDSA over SHA-256) was made by the matching private key."""
    d = Path(tempfile.mkdtemp())
    try:
        (d / "k.der").write_bytes(pubkey); (d / "b").write_bytes(body); (d / "s").write_bytes(sig)
        pem = subprocess.run(["openssl", "ec", "-pubin", "-inform", "DER", "-outform", "PEM", "-in", str(d / "k.der")],
                             capture_output=True, timeout=15)
        if pem.returncode: return False
        (d / "k.pem").write_bytes(pem.stdout)
        r = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(d / "k.pem"), "-signature", str(d / "s"), str(d / "b")],
                           capture_output=True, timeout=15)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        shutil.rmtree(d, ignore_errors=True)


class Updater:
    def __init__(self, hub, base=BASE, pubkey=PUBKEY):
        self.hub, self.base, self.pubkey = hub, base, pubkey
        self.path = hub.dir / "update.json"
        self.dir = hub.dir / "updates"
        self.cfg = {"mode": "check"}
        try: self.cfg.update(json.loads(self.path.read_text()))
        except (OSError, ValueError): pass
        if self.cfg.get("mode") not in MODES: self.cfg["mode"] = "check"
        self.info = None          # newest release if newer than this one
        self.ready = ""           # path of a downloaded, verified file
        self.error = ""
        self.busy = ""
        self.checked = 0
        self.lock = threading.Lock()

    # ---- settings ----
    def set_mode(self, mode):
        if mode not in MODES: return False
        self.cfg["mode"] = mode
        try: self.path.write_text(json.dumps(self.cfg))
        except OSError: pass
        self._push()
        return True

    def snapshot(self):
        i = self.info or {}
        return {"mode": self.cfg["mode"], "version": i.get("version", ""), "notes": i.get("notes", ""),
                "size": (i.get("deb") or {}).get("size", 0), "ready": bool(self.ready), "busy": self.busy,
                "error": self.error, "checked": int(self.checked), "current": __version__}

    def _push(self):
        try: self.hub.emit("state", self.hub.state)
        except Exception: pass

    # ---- network ----
    def _get(self, name, limit):
        req = urllib.request.Request(self.base + name, headers={"User-Agent": "Fylia/" + __version__})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read(limit + 1)
        if len(data) > limit: raise ValueError("file too large")
        return data

    def check(self, force=False):
        if not force and self.cfg["mode"] == "off": return
        with self.lock:
            self.busy, self.error = "checking", ""
            self._push()
            try:
                body, sig = self._get("latest.json", 20000), self._get("latest.json.sig", 200)
                if not verify(body, sig, self.pubkey): raise ValueError("the update list is not signed by Fylia, ignored")
                m = json.loads(body)
                newer = vkey(m.get("version")) > vkey(__version__)
                self.info = m if newer else None
                if not newer: self.ready = ""
                self.checked = time.time()
                if newer and self.cfg["mode"] == "download" and not self.ready: self._download()
            except (OSError, ValueError, KeyError) as e:
                self.error = "Could not check for updates: %s" % (str(e)[:100] or "no connection")
            finally:
                self.busy = ""
                self._push()

    def _download(self):
        d = (self.info or {}).get("deb") or {}
        name = os.path.basename(str(d.get("file", "")))
        if not name.endswith(".deb") or not d.get("sha256"): raise ValueError("release has no computer file")
        self.dir.mkdir(parents=True, exist_ok=True)
        dest = self.dir / name
        if not (dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == d["sha256"]):
            self.busy = "downloading"; self._push()
            data = self._get(name, 200_000_000)
            if hashlib.sha256(data).hexdigest() != d["sha256"]: raise ValueError("the downloaded file did not match its checksum")
            tmp = dest.with_suffix(".part"); tmp.write_bytes(data); tmp.replace(dest)
        self.ready = str(dest)

    def download_now(self):
        with self.lock:
            try:
                if self.info: self._download()
            except (OSError, ValueError) as e:
                self.error = "Download failed: %s" % str(e)[:100]
            finally:
                self.busy = ""; self._push()

    def install_command(self):
        """The command that installs the verified file; the system asks for the password itself."""
        if not self.ready or not Path(self.ready).is_file(): return None
        return ["pkexec", "dpkg", "-i", self.ready]

    def install(self):
        cmd = self.install_command()
        if not cmd or not shutil.which("pkexec"): return "Open a terminal and run: sudo dpkg -i " + (self.ready or "the downloaded file")
        r = subprocess.run(cmd, capture_output=True, timeout=300)
        return "" if r.returncode == 0 else "Install did not finish (cancelled or failed)."

    def loop(self):
        def run():
            time.sleep(20)
            while True:
                if self.cfg["mode"] != "off":
                    self.check()
                time.sleep(EVERY)
        threading.Thread(target=run, daemon=True).start()
