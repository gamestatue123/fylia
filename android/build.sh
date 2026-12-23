#!/bin/sh
# Builds Fylia.apk with Debian/Ubuntu packages only (no Android Studio):
#   sudo apt install aapt dalvik-exchange apksigner zipalign android-sdk-platform-23 default-jdk zip
set -e
cd "$(dirname "$0")"
SDK=/usr/lib/android-sdk/platforms/android-23/android.jar
rm -rf out && mkdir -p out/gen out/classes
aapt package -f -m -J out/gen -M AndroidManifest.xml -S res -I $SDK
javac -nowarn -source 8 -target 8 -bootclasspath $SDK -d out/classes out/gen/com/benzene/fylia/R.java src/com/benzene/fylia/*.java
dalvik-exchange --dex --min-sdk-version=23 --output=out/classes.dex out/classes
# The APK carries the computer app, so a phone can hand it to a computer
mkdir -p out/assets out/pkg/Fylia && cp assets/* out/assets/
cp -r ../desktop ../windows ../install.sh ../README.md ../CHANGELOG.md out/pkg/Fylia/
find out/pkg -name __pycache__ -exec rm -rf {} +
(cd out/pkg && zip -qr ../assets/desktop.zip Fylia)
aapt package -f -M AndroidManifest.xml -S res -A out/assets -I $SDK -F out/unsigned.apk
(cd out && zip -q unsigned.apk classes.dex)
zipalign -f 4 out/unsigned.apk out/aligned.apk
# Keep this keystore: updates only install over the app if signed with the same key.
[ -f fylia.keystore ] || keytool -genkeypair -keystore fylia.keystore -storepass fyliadev -keypass fyliadev -alias fylia \
  -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Benzene Studios"
apksigner sign --ks fylia.keystore --ks-pass pass:fyliadev --out out/Fylia.apk out/aligned.apk
apksigner verify out/Fylia.apk && echo "Built out/Fylia.apk"
