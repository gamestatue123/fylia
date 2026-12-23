#!/bin/sh
# Builds fylia_<version>_all.deb. Needs only dpkg-deb. Run from anywhere:  sh packaging/build-deb.sh
set -e
cd "$(dirname "$0")/.."
VER=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' desktop/fylia/__init__.py)
OUT=packaging/out; PKG=$OUT/fylia_${VER}_all
rm -rf "$PKG"; mkdir -p "$PKG/DEBIAN" "$PKG/usr/lib/fylia" "$PKG/usr/bin" "$PKG/usr/share/applications" \
  "$PKG/usr/share/icons/hicolor/scalable/apps" "$PKG/usr/share/icons/hicolor/256x256/apps" "$PKG/etc/xdg/autostart" "$PKG/usr/share/nemo/actions" "$PKG/usr/share/kio/servicemenus"
cp -r desktop/fylia "$PKG/usr/lib/fylia/"
cp desktop/icon.svg desktop/icon.png "$PKG/usr/lib/fylia/"
[ -f android/out/Fylia.apk ] && cp android/out/Fylia.apk "$PKG/usr/lib/fylia/Fylia.apk"
find "$PKG" -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
cp desktop/icon.svg "$PKG/usr/share/icons/hicolor/scalable/apps/fylia.svg"
cp desktop/icon.png "$PKG/usr/share/icons/hicolor/256x256/apps/fylia.png"
printf '#!/bin/sh\nPYTHONPATH=/usr/lib/fylia exec python3 -m fylia "$@"\n' > "$PKG/usr/bin/fylia"; chmod 755 "$PKG/usr/bin/fylia"
cat > "$PKG/usr/share/applications/fylia.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Fylia
Comment=Your phone and computer as one, by Benzene Studios
Exec=fylia
Icon=fylia
StartupWMClass=Fylia
Terminal=false
Categories=Utility;Network;
DESK
cat > "$PKG/usr/share/nemo/actions/fylia-send.nemo_action" <<NEMO
[Nemo Action]
Name=Send to Fylia (phone)
Comment=Send the selected files to your phone
Exec=fylia --send %F
Icon-Name=fylia
Selection=NotNone
Extensions=any;
Quote=double
NEMO
cat > "$PKG/usr/share/kio/servicemenus/fylia-send.desktop" <<KDE
[Desktop Entry]
Type=Service
MimeType=all/all;
Actions=fyliaSend
X-KDE-Submenu=Fylia

[Desktop Action fyliaSend]
Name=Send to phone
Icon=fylia
Exec=fylia --send %F
KDE
chmod 755 "$PKG/usr/share/kio/servicemenus/fylia-send.desktop"
cat > "$PKG/etc/xdg/autostart/fylia.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Fylia
Exec=fylia --background
Icon=fylia
Terminal=false
X-GNOME-Autostart-enabled=true
DESK
SIZE=$(du -sk "$PKG/usr" "$PKG/etc" | awk '{s+=$1} END {print s}')
cat > "$PKG/DEBIAN/control" <<CTRL
Package: fylia
Version: $VER
Architecture: all
Maintainer: Benzene Studios <harsh@benzenestudio.com>
Installed-Size: $SIZE
Depends: python3 (>= 3.9)
Recommends: python3-gi, gstreamer1.0-pipewire, v4l2loopback-dkms, v4l2loopback-utils, python3-pil, gir1.2-gtk-3.0, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0, python3-pil, xclip, wl-clipboard, xdotool, playerctl, libnotify-bin, pulseaudio-utils, bluez, gstreamer1.0-tools, gstreamer1.0-plugins-good, gstreamer1.0-plugins-base, ffmpeg
Suggests: python3-cryptography
Section: utils
Priority: optional
Homepage: https://www.benzenestudio.com
Description: Your phone and computer as one
 Fylia links an Android phone and this computer over your own network:
 files, clipboard, notifications, screen sharing, phone as microphone and
 webcam, headphone handover, and everyday helpers like focus timers and
 reminders. Nothing leaves your network.
CTRL
cat > "$PKG/DEBIAN/postinst" <<'POST'
#!/bin/sh
pkill -f 'python3? -m fylia' 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t /usr/share/icons/hicolor 2>/dev/null || true
[ "$1" = configure ] && PYTHONPATH=/usr/lib/fylia python3 -m fylia --configure-system >/dev/null 2>&1 || true
exit 0
POST
chmod 755 "$PKG/DEBIAN/postinst"
dpkg-deb --root-owner-group --build "$PKG" "$OUT/fylia_${VER}_all.deb" >/dev/null
echo "Built $OUT/fylia_${VER}_all.deb"
