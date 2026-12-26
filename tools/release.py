#!/usr/bin/env python3
"""Make a signed release folder for the fylia-releases repo.
Usage: python3 tools/release.py "What changed in this version"
Needs the private key release/fylia-update.key (never commit it) and openssl."""
import hashlib, json, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop"))
from fylia import __version__
import re
code = int(re.search(r'versionCode="(\d+)"', (ROOT / "android/AndroidManifest.xml").read_text()).group(1))
apk, deb = ROOT / "android/out/Fylia.apk", ROOT / f"packaging/out/fylia_{__version__}_all.deb"
for f in (apk, deb):
    if not f.is_file():
        sys.exit(f"missing {f}")
dist = ROOT / "release/dist"
dist.mkdir(parents=True, exist_ok=True)
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
files = {}
for kind, src, name in (("apk", apk, f"Fylia-{__version__}.apk"), ("deb", deb, f"fylia_{__version__}_all.deb")):
    (dist / name).write_bytes(src.read_bytes())
    files[kind] = {"file": name, "sha256": sha(src), "size": src.stat().st_size}
manifest = {"version": __version__, "code": code, "notes": (sys.argv[1] if len(sys.argv) > 1 else "")[:600],
            "published": int(time.time()), **files}
body = json.dumps(manifest, indent=1, sort_keys=True).encode()
(dist / "latest.json").write_bytes(body)
key = ROOT / "release/fylia-update.key"
sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)], input=body, capture_output=True, check=True).stdout
(dist / "latest.json.sig").write_bytes(sig)
print("Release folder ready:", dist)
for p in sorted(dist.iterdir()): print(" ", p.name)
print("Copy these into the fylia-releases repo, delete older Fylia-*.apk / fylia_*.deb, commit and push.")
