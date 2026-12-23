#!/bin/sh
# Opens the Fylia setup wizard. If no window can open, installs from the terminal instead.
cd "$(dirname "$0")" || exit 1
if [ -n "$DISPLAY$WAYLAND_DISPLAY" ] && command -v python3 >/dev/null && python3 -c "import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk" 2>/dev/null; then
  python3 Fylia-Setup.py && exit 0
fi
exec sh ./install.sh
