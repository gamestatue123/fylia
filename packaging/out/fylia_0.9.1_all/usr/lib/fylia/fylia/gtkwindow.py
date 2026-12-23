"""Fylia's own window on Linux: a GTK window around the system's web engine. No browser, no tabs, its own icon in the taskbar.

    python3 -m fylia.gtkwindow URL

Runs as a separate process from the hub, so closing the window frees its memory and leaves the phone link running.
Needs python3-gi and a WebKit2GTK typelib (gir1.2-webkit2-4.1, or 4.0 on older systems).
"""
import os, signal, subprocess, sys, webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))

def load():
    import gi
    gi.require_version("Gtk", "3.0")
    for v in ("4.1", "4.0"):
        try:
            gi.require_version("WebKit2", v)
            break
        except ValueError:
            continue
    else:
        raise ImportError("WebKit2GTK is not installed")
    from gi.repository import GLib, Gtk, WebKit2
    return GLib, Gtk, WebKit2

def main(url):
    GLib, Gtk, WebKit2 = load()
    GLib.set_prgname("fylia")           # the desktop matches this to fylia.desktop: icon and taskbar grouping
    GLib.set_application_name("Fylia")
    icon = next((p for p in (os.path.join(HERE, "..", "icon.png"), os.path.expanduser("~/.local/share/fylia/icon.png"),
                             "/usr/share/icons/hicolor/256x256/apps/fylia.png") if os.path.exists(p)), None)
    if icon:
        Gtk.Window.set_default_icon_from_file(icon)
    win = Gtk.Window(title="Fylia")
    win.set_default_size(1180, 780)
    win.set_wmclass("fylia", "Fylia")   # X11 window class (Wayland uses the program name above)
    settings = WebKit2.Settings()
    settings.set_enable_developer_extras(False)
    settings.set_enable_page_cache(False)
    settings.set_enable_media_stream(False)
    settings.set_enable_webgl(False)
    settings.set_enable_html5_database(False)
    settings.set_javascript_can_open_windows_automatically(False)
    try:  # smaller and steadier: the dashboard needs no GPU
        settings.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
    except (AttributeError, TypeError):
        pass
    view = WebKit2.WebView.new_with_settings(settings)
    view.set_background_color(__import__("gi.repository.Gdk", fromlist=["RGBA"]).RGBA(0.02, 0.02, 0.03, 1))
    local = url.split("/?")[0].rstrip("/")

    def policy(view, decision, kind):
        # links to other sites open in the person's own browser, never inside Fylia
        if kind in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION, WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):
            target = decision.get_navigation_action().get_request().get_uri()
            if not target.startswith(local) and not target.startswith(("blob:", "data:", "about:")):
                decision.ignore()
                webbrowser.open(target)
                return True
        return False
    view.connect("decide-policy", policy)
    # downloads (the Fylia Send / phone files) land in the Downloads folder without a dialog
    def download(ctx, dl):
        dl.connect("decide-destination", lambda d, name: (d.set_destination("file://" + os.path.join(
            os.path.expanduser("~/Downloads"), name)), True)[1])
    view.get_context().connect("download-started", download)
    win.add(view)
    win.connect("destroy", Gtk.main_quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: (win.deiconify(), win.present(), True)[2])  # raised again by a second launch
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (Gtk.main_quit(), False)[1])
    view.load_uri(url)
    win.show_all()
    Gtk.main()

if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except ImportError as e:
        sys.stderr.write(f"{e}\n")
        sys.exit(3)
