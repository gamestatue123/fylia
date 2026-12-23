"""Checks both download paths: phone app from the computer, computer app from the phone."""
import os, subprocess, sys, tempfile, time, urllib.request, urllib.error, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop"))
from fylia.share import Share

def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        sys.exit(1)

apk = ROOT / "android/out/Fylia.apk"
tmp = Path(tempfile.mkdtemp())

def get(url):
    try:
        return urllib.request.urlopen(url, timeout=10).read()
    except urllib.error.HTTPError as e:
        return e.code

# computer -> phone
s = Share(apk, port=0)
check(s.start(), "computer starts sharing the APK")
base = f"http://127.0.0.1:{s.server.server_address[1]}"
check(get(base + "/Fylia.apk") == apk.read_bytes(), "phone downloads an identical APK")
check(get(base + "/../../etc/passwd") == 404, "nothing else is served")
s.stop()
check(not s.info()["active"], "sharing stops")

# phone -> computer: run the real Installer.java against small Android stand-ins
stubs = tmp / "stubs/android"
(stubs / "content/res").mkdir(parents=True)
(stubs / "content/Context.java").write_text(
    "package android.content; public class Context { "
    "public android.content.res.AssetManager getAssets() { return new android.content.res.AssetManager(); } "
    'public String getPackageCodePath() { return System.getProperty("apk"); } }')
(stubs / "content/res/AssetManager.java").write_text(
    "package android.content.res; public class AssetManager { "
    "public java.io.InputStream open(String n) throws java.io.IOException { "
    'return new java.io.FileInputStream(System.getProperty("assets") + "/" + n); } }')
(tmp / "Serve.java").write_text(
    "package com.benzene.fylia; public class Serve { public static void main(String[] a) throws Exception { "
    "Installer i = new Installer(new android.content.Context()); "
    "i.write(new java.io.FileOutputStream(a[0])); "
    "System.out.println(i.start()); System.out.flush(); Thread.sleep(8000); i.stop(); } }")
# test machines may have no private network address, so this copy advertises loopback
source = (ROOT / "android/src/com/benzene/fylia/Installer.java").read_text()
assert "String ip = localAddress();" in source
(tmp / "Installer.java").write_text(source.replace("String ip = localAddress();", 'String ip = "127.0.0.1";'))
subprocess.run(["javac", "-d", str(tmp / "cls"), str(tmp / "Installer.java"),
                str(tmp / "Serve.java"), str(stubs / "content/Context.java"),
                str(stubs / "content/res/AssetManager.java")], check=True, capture_output=True)
p = subprocess.Popen(["java", f"-Dapk={apk}", f"-Dassets={ROOT / 'android/out/assets'}", "-cp", str(tmp / "cls"),
                      "com.benzene.fylia.Serve", str(tmp / "saved.zip")], stdout=subprocess.PIPE, text=True,
                     stderr=subprocess.DEVNULL)
url = p.stdout.readline().strip()
check(url == "http://127.0.0.1:47803", "phone starts its download page")
(tmp / "served.zip").write_bytes(get(url + "/"))
check(get(url + "/secret") == 404, "phone serves only the installer")
p.wait(30)

out = tmp / "unzipped"
with zipfile.ZipFile(tmp / "served.zip") as z:
    check(z.testzip() is None, "installer zip is intact")
    z.extractall(out)
check((out / "Fylia/Fylia.apk").read_bytes() == apk.read_bytes(), "zip carries the phone app too")
home = tmp / "home"
subprocess.run(["sh", "install.sh", "--no-deps"], cwd=out / "Fylia", env={**os.environ, "HOME": str(home)},
               check=True, capture_output=True)
check((home / ".local/share/fylia/Fylia.apk").is_file(), "installed computer app can hand out the phone app")
check((home / ".local/share/fylia/fylia/web/index.html").is_file(), "dashboard installed")
r = subprocess.run([sys.executable, "-c", "import fylia.share as s; print(s.find_apk())"], capture_output=True,
                   text=True, env={**os.environ, "PYTHONPATH": str(home / ".local/share/fylia")}, cwd=tmp)
check(r.stdout.strip().endswith("share/fylia/Fylia.apk"), "installed app finds the APK")
print("ALL PASSED")
