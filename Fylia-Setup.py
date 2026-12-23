#!/usr/bin/env python3
"""Fylia setup wizard for Linux: Welcome, Options, Install, Finish.

Run it with:  python3 Fylia-Setup.py   (or double-click "Install Fylia" after unzipping)
It drives install.sh, so the wizard and the terminal installer always do the same thing.
Needs python3-gi (GTK 3). Without it, Install-Fylia.sh falls back to the terminal installer.
"""
import os, subprocess, sys, threading

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALL = os.path.join(HERE, "install.sh")

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango

CSS = b"""
window{background:#09090b;color:#f4f4f6}
.title{font-size:26px;font-weight:300}
.dim{color:#8d8d98}
.brand{color:#ff3b47;font-size:11px;font-weight:600}
button{background:#18181c;color:#f4f4f6;border:1px solid rgba(255,255,255,.15);border-radius:10px;padding:8px 18px;box-shadow:none;background-image:none}
button.go{background:#ff3b47;border-color:#ff3b47;color:#fff;font-weight:600}
button:disabled{opacity:.4}
checkbutton{color:#f4f4f6}
textview,textview text{background:#0d0d10;color:#c9c9d1}
progressbar trough{background:#18181c;min-height:6px;border-radius:3px}
progressbar progress{background:#ff3b47;min-height:6px;border-radius:3px}
"""

OPTIONS = [
    ("deps", "Install helper packages (clipboard, typing, audio, camera driver)", True,
     "Asks for your password once. Anything your system does not have is skipped."),
    ("autostart", "Start Fylia when I sign in", True, "Runs quietly in the background so your phone can always connect."),
    ("launch", "Open Fylia when finished", True, ""),
]


class Wizard(Gtk.Window):
    def __init__(self):
        super().__init__(title="Fylia Setup")
        self.set_default_size(620, 460)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_resizable(False)
        icon = os.path.join(HERE, "desktop", "icon.png")
        if os.path.exists(icon):
            try:
                self.set_icon_from_file(icon)
            except GLib.Error:
                pass
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(self.get_screen(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.checks, self.proc, self.ok = {}, None, False

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(outer)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT, transition_duration=220)
        outer.pack_start(self.stack, True, True, 0)
        bar = Gtk.Box(spacing=10, margin=18)
        self.cancel = Gtk.Button(label="Cancel")
        self.cancel.connect("clicked", lambda *_: self.close())
        self.next = Gtk.Button(label="Next")
        self.next.get_style_context().add_class("go")
        self.next.connect("clicked", self.on_next)
        bar.pack_start(self.cancel, False, False, 0)
        bar.pack_end(self.next, False, False, 0)
        outer.pack_end(bar, False, False, 0)

        self.stack.add_named(self.welcome(), "welcome")
        self.stack.add_named(self.options(), "options")
        self.stack.add_named(self.progress(), "install")
        self.stack.add_named(self.finish(), "finish")
        self.page = "welcome"
        self.connect("destroy", self.on_destroy)

    # ------------------------------------------------------------ pages
    def label(self, text, cls=None, wrap=True):
        l = Gtk.Label(label=text, xalign=0)
        l.set_line_wrap(wrap)
        if cls:
            l.get_style_context().add_class(cls)
        return l

    def page_box(self):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=34)
        return b

    def welcome(self):
        b = self.page_box()
        b.pack_start(self.label("BENZENE STUDIOS", "brand"), False, False, 0)
        b.pack_start(self.label("Welcome to Fylia", "title"), False, False, 6)
        b.pack_start(self.label("Your phone and computer as one: files, clipboard, notifications, screen, "
                                "sound, camera and microphone, over your own Wi-Fi. Nothing goes through the internet.", "dim"), False, False, 0)
        b.pack_start(self.label("This takes about a minute. You can change everything later in the app.", "dim"), False, False, 12)
        return b

    def options(self):
        b = self.page_box()
        b.pack_start(self.label("Choose what to set up", "title"), False, False, 6)
        for key, text, default, hint in OPTIONS:
            c = Gtk.CheckButton(label=text)
            c.set_active(default)
            self.checks[key] = c
            b.pack_start(c, False, False, 4)
            if hint:
                h = self.label(hint, "dim")
                h.set_margin_start(28)
                b.pack_start(h, False, False, 0)
        return b

    def progress(self):
        b = self.page_box()
        b.pack_start(self.label("Installing", "title"), False, False, 6)
        self.status = self.label("Starting...", "dim")
        b.pack_start(self.status, False, False, 0)
        self.bar = Gtk.ProgressBar()
        b.pack_start(self.bar, False, False, 6)
        sw = Gtk.ScrolledWindow()
        self.log = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.log.override_font(Pango.FontDescription("monospace 9"))
        sw.add(self.log)
        b.pack_start(sw, True, True, 0)
        return b

    def finish(self):
        b = self.page_box()
        self.fin_title = self.label("All set", "title")
        self.fin_text = self.label("", "dim")
        b.pack_start(self.fin_title, False, False, 6)
        b.pack_start(self.fin_text, False, False, 0)
        return b

    # ------------------------------------------------------------ flow
    def go(self, page):
        self.page = page
        self.stack.set_visible_child_name(page)

    def on_next(self, *_):
        if self.page == "welcome":
            self.go("options")
        elif self.page == "options":
            self.go("install")
            self.next.set_sensitive(False)
            self.cancel.set_sensitive(False)
            threading.Thread(target=self.run, daemon=True).start()
            GLib.timeout_add(120, self.pulse)
        elif self.page == "finish":
            if self.ok and self.checks["launch"].get_active():
                subprocess.Popen([os.path.expanduser("~/.local/bin/fylia")], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            self.close()

    def pulse(self):
        if self.page != "install":
            return False
        self.bar.pulse()
        return True

    def say(self, text, status=None):
        def ui():
            buf = self.log.get_buffer()
            buf.insert(buf.get_end_iter(), text)
            self.log.scroll_mark_onscreen(buf.get_insert())
            if status:
                self.status.set_text(status)
        GLib.idle_add(ui)

    def sh(self, args):
        self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=HERE,
                                     stdin=subprocess.DEVNULL, start_new_session=True)
        for line in self.proc.stdout:
            self.say(line)
        return self.proc.wait()

    def run(self):
        want = {k: c.get_active() for k, c in self.checks.items()}
        code = 0
        if want["deps"] and shutil_which("apt-get") or want["deps"] and any(shutil_which(x) for x in ("dnf", "pacman", "zypper")):
            self.say("Installing helper packages. A password window will appear.\n", "Installing helpers (password needed once)")
            if shutil_which("pkexec"):
                code = self.sh(["pkexec", "sh", INSTALL, "--deps-only"])
            else:
                self.say("pkexec is not available, so helpers are skipped. Fylia's Setup page installs them later.\n")
                code = 0
            if code != 0:
                self.say("\nHelpers were not installed (cancelled or failed). Continuing; Fylia still runs and its Setup page can retry.\n")
        self.say("\nInstalling Fylia...\n", "Installing Fylia")
        code = self.sh(["sh", INSTALL, "--user-only" if want["deps"] else "--no-deps"])
        if code == 0 and not want["autostart"]:
            try:
                os.remove(os.path.expanduser("~/.config/autostart/fylia.desktop"))
            except OSError:
                pass
        GLib.idle_add(self.done, code == 0)

    def done(self, ok):
        self.ok = ok
        self.fin_title.set_text("Fylia is installed" if ok else "Something went wrong")
        self.fin_text.set_text(
            "Open Fylia from your app menu, then install the phone app from the Home page and scan the code."
            if ok else "The log on the previous page says what failed. You can run  sh install.sh  in a terminal to see it again.")
        self.next.set_label("Finish" if ok else "Close")
        self.next.set_sensitive(True)
        self.cancel.hide()
        self.go("finish")

    def on_destroy(self, *_):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()   # only the installer this wizard started
            except OSError:
                pass
        Gtk.main_quit()


def shutil_which(x):
    import shutil
    return shutil.which(x)


def main():
    if not os.path.exists(INSTALL):
        print("Run this from the unzipped Fylia folder.")
        return 1
    if not Gtk.init_check()[0]:
        print("No display available.")
        return 2
    w = Wizard()
    w.show_all()
    w.cancel.set_visible(True)
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
