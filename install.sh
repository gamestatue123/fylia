#!/bin/sh
# Installs Fylia for the current user. Safe to run again. Use --no-deps to skip system packages.
# A package your system does not have is skipped, never fatal: Fylia carries what it needs itself
# and the Setup page in the app installs the rest later.
cd "$(dirname "$0")" || exit 1
SRC="desktop"; [ -d "$SRC/fylia" ] || SRC="linux"
[ -d "$SRC/fylia" ] || { echo "Run this from the unzipped Fylia folder."; exit 1; }

try_install() {  # try_install <command prefix...> -- <packages...> : one package at a time, so one miss never stops the rest
  PREFIX=""; while [ "$1" != "--" ]; do PREFIX="$PREFIX $1"; shift; done; shift
  for P in "$@"; do $PREFIX "$P" >/dev/null 2>&1 && echo "  + $P" || echo "  - $P (not available here, skipped)"; done
}

MODE=all; case "$1" in --no-deps) MODE=nodeps;; --deps-only) MODE=deps;; --user-only) MODE=user;; esac
SUDO=""
if [ "$MODE" = all ] || [ "$MODE" = deps ]; then
  SUDO=""; [ "$(id -u)" != 0 ] && { command -v sudo >/dev/null && SUDO="sudo" || SUDO=""; }
  if command -v apt-get >/dev/null; then
    echo "Installing helpers (you may be asked for your password once)..."
    $SUDO apt-get update >/dev/null 2>&1
    WEBKIT="gir1.2-webkit2-4.1"; apt-cache show gir1.2-webkit2-4.1 >/dev/null 2>&1 || WEBKIT="gir1.2-webkit2-4.0"
    try_install $SUDO apt-get install -y -- python3 python3-gi gir1.2-gtk-3.0 "$WEBKIT" python3-pil xclip wl-clipboard xdotool gstreamer1.0-pipewire v4l2loopback-dkms v4l2loopback-utils \
      playerctl libnotify-bin pulseaudio-utils bluez gstreamer1.0-tools gstreamer1.0-plugins-good gstreamer1.0-plugins-base ffmpeg
  elif command -v dnf >/dev/null; then
    try_install $SUDO dnf install -y -- python3 python3-gobject gtk3 webkit2gtk4.1 python3-pillow xclip wl-clipboard xdotool playerctl libnotify pulseaudio-utils bluez gstreamer1-plugins-good ffmpeg-free
  elif command -v pacman >/dev/null; then
    try_install $SUDO pacman -S --needed --noconfirm -- python python-gobject gtk3 webkit2gtk-4.1 python-pillow xclip wl-clipboard xdotool playerctl libnotify libpulse bluez gst-plugins-good ffmpeg
  elif command -v zypper >/dev/null; then
    try_install $SUDO zypper --non-interactive install -- python3 python3-gobject typelib-1_0-Gtk-3_0 typelib-1_0-WebKit2-4_1 python3-Pillow xclip wl-clipboard xdotool playerctl libnotify-tools bluez ffmpeg
  else
    echo "Unknown system: Fylia will still run. Open Setup in the app to see what is missing."
  fi
fi
[ "$MODE" = deps ] && { echo "Helpers installed."; exit 0; }
command -v python3 >/dev/null || { echo "Python 3 is required and was not found. Install python3 and run this again."; exit 1; }

APP="$HOME/.local/share/fylia"
ICONS="$HOME/.local/share/icons/hicolor"
# stop any older Fylia that is still running, otherwise it keeps serving the old version
pkill -f "python3? -m fylia" 2>/dev/null; pkill -f "fylia.gtkwindow" 2>/dev/null; sleep 1
mkdir -p "$APP" "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.config/autostart" "$ICONS/scalable/apps" "$ICONS/256x256/apps"
rm -rf "$APP/fylia"
cp -r "$SRC/fylia" "$APP/"
cp "$SRC/icon.svg" "$SRC/icon.png" "$APP/" 2>/dev/null
cp "$SRC/icon.svg" "$ICONS/scalable/apps/fylia.svg" 2>/dev/null
cp "$SRC/icon.png" "$ICONS/256x256/apps/fylia.png" 2>/dev/null
find "$APP" -name __pycache__ -exec rm -rf {} + 2>/dev/null
# keep the phone app next to the computer app, so the dashboard can hand it to a phone
for apk in Fylia.apk android/out/Fylia.apk; do
  if [ -f "$apk" ]; then cp "$apk" "$APP/Fylia.apk"; break; fi
done
cat > "$HOME/.local/bin/fylia" <<LAUNCH
#!/bin/sh
PYTHONPATH="$APP" exec python3 -m fylia "\$@"
LAUNCH
chmod +x "$HOME/.local/bin/fylia"
for target in "$HOME/.local/share/applications/fylia.desktop" "$HOME/.config/autostart/fylia.desktop"; do
  extra=""; case "$target" in *autostart*) extra=" --background";; esac
  cat > "$target" <<DESK
[Desktop Entry]
Type=Application
Name=Fylia
Comment=Your phone and computer as one, by Benzene Studios
Exec="$HOME/.local/bin/fylia"$extra
Icon=fylia
StartupWMClass=Fylia
Terminal=false
Categories=Utility;Network;
DESK
done
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$ICONS" 2>/dev/null
command -v update-desktop-database >/dev/null && update-desktop-database -q "$HOME/.local/share/applications" 2>/dev/null
# One-drag sending: a folder whose contents go to the phone, shown in the file manager sidebar
mkdir -p "$HOME/Fylia Send" "$HOME/.config/gtk-3.0"
BM="file://$HOME/Fylia%20Send"
grep -qsF "$BM" "$HOME/.config/gtk-3.0/bookmarks" || echo "$BM Send to phone" >> "$HOME/.config/gtk-3.0/bookmarks"
# Right-click > Send to Fylia in Nemo (Mint), Nautilus (Ubuntu) and Dolphin (KDE)
FY="$HOME/.local/bin/fylia"
mkdir -p "$HOME/.local/share/nemo/actions" "$HOME/.local/share/nautilus/scripts" "$HOME/.local/share/kio/servicemenus"
cat > "$HOME/.local/share/nemo/actions/fylia-send.nemo_action" <<NEMO
[Nemo Action]
Name=Send to Fylia (phone)
Comment=Send the selected files to your phone
Exec="$FY" --send %F
Icon-Name=fylia
Selection=NotNone
Extensions=any;
Quote=double
NEMO
cat > "$HOME/.local/share/nautilus/scripts/Send to Fylia" <<NAUT
#!/bin/sh
exec "$FY" --send "\$@"
NAUT
chmod +x "$HOME/.local/share/nautilus/scripts/Send to Fylia"
cat > "$HOME/.local/share/kio/servicemenus/fylia-send.desktop" <<KDE
[Desktop Entry]
Type=Service
MimeType=all/all;
Actions=fyliaSend
X-KDE-Submenu=Fylia

[Desktop Action fyliaSend]
Name=Send to phone
Icon=fylia
Exec="$FY" --send %F
KDE
chmod +x "$HOME/.local/share/kio/servicemenus/fylia-send.desktop"
# Open the ports the phone needs when a firewall is active (skipped quietly when there is none)
if command -v ufw >/dev/null && $SUDO ufw status 2>/dev/null | grep -q "Status: active"; then
  $SUDO ufw allow 47801/tcp >/dev/null 2>&1; $SUDO ufw allow 47802/udp >/dev/null 2>&1; $SUDO ufw allow 47803/tcp >/dev/null 2>&1
fi
# Finish the parts that need administrator rights (typing from the phone on Wayland, the virtual camera): one password
if [ "$MODE" = all ] || [ "$MODE" = user ]; then
  echo "Finishing setup (one password)..."
  PYTHONPATH="$APP" python3 -m fylia --setup || true
fi
echo
echo "Installed. Open Fylia from your app menu, or run: ~/.local/bin/fylia"
echo "Anything missing (screen sharing on Wayland, phone as microphone or camera) is one click in the app: Setup > Set up everything."
