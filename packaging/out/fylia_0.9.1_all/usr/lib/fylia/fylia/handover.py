"""Headphones that follow you between computer and phone (Linux with BlueZ).

When the phone needs sound (a call, or music playing on it) and the Bluetooth headphones are connected to this computer:
  1. this computer lets go of them AND blocks them for the moment, so they cannot snap straight back to it
     (most headphones reconnect to whichever device they used last, which was this computer),
  2. the phone is asked to connect to them (Android lets Fylia try this on most phones),
  3. when the phone is quiet again the block is lifted and this computer connects again.
Every step is checked, not assumed: Bluetooth tools report "success" for things that did not happen.
You can also move them by hand from the dashboard or the phone. A block is always lifted again, even after a crash.
"""
import json, re, shutil, subprocess, sys, threading, time

SETTLE = 5      # seconds the phone must stay quiet before the headphones come back
COOLDOWN = 6    # never switch more often than this
RETRIES = 3

class Handover:
    def __init__(self, hub):
        self.hub = hub
        self.lock, self.timer = threading.RLock(), None
        self.path = hub.dir / "headphones.json"
        try:
            self.cfg = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.cfg = {}
        self.cfg["enabled"] = False   # removed in 0.8: the audio bridge replaces Bluetooth switching
        self.held = None          # address of the headphones while they are with the phone
        self.manual = False       # moved by hand: do not undo it automatically
        self.last_move = 0.0
        self.busy = False
        self.note = ""
        self.where = ""           # "computer" or "phone" as last seen
        self.phone = None         # what the phone last told us: {"on": bool, "devices": [{"mac","name","connected"}]}
        self.phone_cond = threading.Condition()
        self.phone_problem = ""   # why the phone could not connect them, in words
        self._pc, self._pc_at, self._powered = [], 0.0, None
        self.recover()
        if self.available():
            self.refresh()

    # ---------- talking to Bluetooth ----------
    def available(self):
        return sys.platform.startswith("linux") and shutil.which("bluetoothctl") is not None

    def unavailable_reason(self):
        if sys.platform == "win32":
            return ("Windows cannot hand Bluetooth headphones over yet. If your headphones can connect to two devices at once, "
                    "turn that on in their app.")
        if not sys.platform.startswith("linux"):
            return "This feature is not available on this computer yet."
        if not shutil.which("bluetoothctl"):
            return "Needs Bluetooth tools (bluez). Press Set up to install them."
        return ""

    def _bt(self, *args, timeout=12):
        """Run bluetoothctl. Returns its text output, or None when it could not run or reported an error."""
        try:
            r = subprocess.run(["bluetoothctl", *args], capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            return None
        out = (r.stdout or "") + (r.stderr or "")
        if r.returncode != 0 or re.search(r"\bFailed\b|not available|No default controller|org\.bluez\.Error", out):
            return None
        return out

    def _info(self, mac):
        return self._bt("info", mac) or ""

    def _is_connected(self, mac):
        return "Connected: yes" in self._info(mac)

    def _wait(self, mac, want, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if self._is_connected(mac) == want:
                return True
            time.sleep(0.8)
        return self._is_connected(mac) == want

    def connected_audio(self):
        """Connected Bluetooth devices that can play sound, as (address, name)."""
        out = self._bt("devices", "Connected")
        if not out or not out.strip():  # older BlueZ has no filter: check each known device instead
            out = self._bt("devices") or ""
        found = []
        for line in out.splitlines()[:20]:
            m = re.match(r"\s*Device ([0-9A-F:]{17}) (.*)", line, re.I)
            if not m:
                continue
            info = self._info(m.group(1))
            if "Connected: yes" in info and re.search(r"Audio Sink|0000110b|Headset|Handsfree|0000111e", info, re.I):
                found.append((m.group(1), m.group(2).strip()))
        return found

    # ---------- settings and status ----------
    def set_enabled(self, on):
        self.cfg["enabled"] = bool(on)
        self._save()
        if not on and self.held and not self.manual:
            self.update(False, immediately=True)

    def _save(self):
        try:
            self.path.write_text(json.dumps(self.cfg))
        except OSError:
            pass

    def pc_devices(self, fresh=False):
        """Paired Bluetooth audio devices known to this computer: [{"mac","name","connected"}]. Cached for a few seconds."""
        if not fresh and time.time() - self._pc_at < 8:
            return self._pc
        out = self._bt("devices", "Paired") or self._bt("devices") or ""
        found = []
        for line in out.splitlines()[:30]:
            m = re.match(r"\s*Device ([0-9A-F:]{17}) (.*)", line, re.I)
            if not m:
                continue
            info = self._info(m.group(1))
            if "Paired: yes" in info and re.search(r"Audio Sink|0000110b|Headset|Handsfree|0000111e|Icon: audio", info, re.I):
                found.append({"mac": m.group(1).upper(), "name": m.group(2).strip(), "connected": "Connected: yes" in info})
        self._pc, self._pc_at = found, time.time()
        return found

    def powered(self):
        out = self._bt("show") or ""
        return "Powered: yes" in out if out else None

    def refresh(self):
        """Look again (off the main thread) and tell the dashboard and the phone."""
        def go():
            self._powered = self.powered() if self.available() else None
            self.pc_devices(fresh=True)
            self.push()
        threading.Thread(target=go, daemon=True).start()

    def push(self):
        st = self.status()
        self.hub.broadcast({"t": "headphones", **st})
        self.hub.emit("refresh", None)

    def on_phone_state(self, h):
        """The phone reports its Bluetooth state: which audio devices it knows and which are connected right now."""
        with self.phone_cond:
            devs = [{"mac": str(d.get("mac", "")).upper(), "name": str(d.get("name", ""))[:60], "connected": bool(d.get("connected"))}
                    for d in (h.get("devices") or [])[:30]]
            self.phone = {"on": bool(h.get("on", True)), "devices": devs, "time": time.time()}
            self.phone_cond.notify_all()
        self.push()

    def on_phone_result(self, h):
        if not h.get("ok"):
            self.phone_problem = str(h.get("message", ""))[:200]
        else:
            self.phone_problem = ""
        with self.phone_cond:
            self.phone_cond.notify_all()

    def forget_phone(self):
        self.phone = None
        self.push()

    def _phone_has(self, mac, connected):
        for d in (self.phone or {}).get("devices", []):
            if d["mac"] == mac.upper():
                return d["connected"] == connected
        return not connected

    def _wait_phone(self, mac, connected, seconds):
        end = time.time() + seconds
        with self.phone_cond:
            while time.time() < end:
                if self._phone_has(mac, connected):
                    return True
                self.phone_cond.wait(0.5)
        return self._phone_has(mac, connected)

    def candidates(self):
        """Headphones both this computer and the phone know (paired with both): the ones Fylia can move."""
        pc = self._pc    # cached: status() is called often and must never run a program
        if self.phone is None:
            return [], pc
        known = {d["mac"]: d for d in self.phone["devices"]}
        both = []
        for d in pc:
            ph = known.get(d["mac"])
            if ph:
                both.append({"mac": d["mac"], "name": d["name"], "pc": d["connected"], "phone": ph["connected"]})
        return both, pc

    def chosen(self, both=None):
        both = self.candidates()[0] if both is None else both
        for d in both:
            if d["mac"] == (self.cfg.get("mac") or "").upper():
                return d
        for d in both:   # whichever is in use right now
            if d["pc"] or d["phone"]:
                return d
        return both[0] if both else None

    def status(self):
        both, pc = self.candidates()
        pick = self.chosen(both)
        reason = self.unavailable_reason()
        where = ""
        if pick and self.held and self.held == pick["mac"]:
            where = "phone"
        elif pick:
            where = "computer" if pick["pc"] else ("phone" if pick["phone"] else "neither")
        elif self.held:
            where = "phone"
        if reason:
            nxt = reason
        elif self._powered is False:
            nxt = "Bluetooth is off on this computer. Turn it on."
        elif not pc:
            nxt = "Pair your headphones with this computer first: put them in pairing mode, then choose them in Bluetooth settings."
        elif self.phone is None:
            nxt = "Connect your phone to Fylia so it can see your headphones too."
        elif not self.phone["on"]:
            nxt = "Bluetooth is off on your phone. Turn it on."
        elif not both:
            nxt = f"Pair {pc[0]['name']} with your phone as well: put them in pairing mode, then choose them in the phone's Bluetooth settings."
        elif where == "neither":
            nxt = f"Switch {pick['name']} on, or connect them to either device."
        elif self.phone_problem:
            nxt = self.phone_problem
        else:
            nxt = f"{pick['name']} is with your {where}. Use the button to move them."
        steps = [
            {"id": "tools", "label": "Bluetooth tools on this computer", "ok": not reason},
            {"id": "pc", "label": "Headphones paired with this computer", "ok": bool(pc)},
            {"id": "phone", "label": "Headphones paired with your phone", "ok": bool(both)},
        ]
        return {"available": self.available(), "enabled": self.cfg["enabled"], "name": (pick or {}).get("name") or self.cfg.get("name", ""),
                "mac": (pick or {}).get("mac", ""), "with": where, "busy": self.busy, "devices": both, "steps": steps,
                "next": nxt, "ready": bool(both) and not reason, "phone_known": self.phone is not None,
                "note": self.note or reason}

    def recover(self):
        """A previous run may have died while the headphones were blocked: make sure they are usable here again."""
        mac = self.cfg.get("blocked")
        if mac and self.available():
            threading.Thread(target=self._unblock, args=(mac,), daemon=True).start()

    def _unblock(self, mac):
        self._bt("unblock", mac)
        self.cfg.pop("blocked", None)
        self._save()

    def release(self):
        """Called as Fylia quits: never leave the headphones blocked."""
        if self.cfg.get("blocked") and self.available():
            self._unblock(self.cfg["blocked"])

    # ---------- automatic ----------
    def update(self, phone_busy, immediately=False):
        """Call whenever the phone starts or stops needing audio."""
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if phone_busy:
            if self.cfg["enabled"] and not self.held:
                threading.Thread(target=self._to_phone, daemon=True).start()
        elif self.held and not self.manual:
            self.timer = threading.Timer(0 if immediately else SETTLE, self._to_computer)
            self.timer.daemon = True
            self.timer.start()

    # ---------- by hand ----------
    def move(self, target):
        """Move the headphones on request. Returns a sentence for the person."""
        if not self.available():
            return self.unavailable_reason() or "Not available"
        self.pc_devices(fresh=True)
        if target == "phone":
            self.manual = True
            ok, msg = self._to_phone(force=True)
        else:
            self.manual = False
            ok, msg = self._to_computer(force=True)
        return msg

    # ---------- the moves ----------
    def _pace(self):
        wait = COOLDOWN - (time.time() - self.last_move)
        if wait > 0:
            time.sleep(wait)

    def _to_phone(self, force=False):
        with self.lock:
            if not self.available() or (self.cfg["enabled"] is False and not force) or self.held:
                return False, self.note or "Already with your phone"
            self.busy = True
            self.hub.emit("refresh", None)
            try:
                self._pace()
                both = self.candidates()[0]
                pick = self.chosen(both)
                if not pick:
                    self.note = self.status()["next"]
                    return False, self.note
                mac, name = pick["mac"], pick["name"]
                if pick["pc"]:
                    self._bt("disconnect", mac, timeout=15)
                    if not self._wait(mac, False, 6):
                        self.note = f"{name} would not let go of this computer"
                        self.hub.log("warn", self.note)
                        return False, self.note
                if self._bt("block", mac) is not None:  # stop them reconnecting here; undone when they come back
                    self.cfg["blocked"] = mac
                self.held, self.where = mac, "phone"
                self.phone_problem = ""
                self.hub.broadcast({"t": "bt_connect", "mac": mac, "name": name})
                if not self._wait_phone(mac, True, 12):
                    # the phone could not take them: give them back so they are never lost in between
                    self._unblock(mac)
                    self.held = None
                    self.note = self.phone_problem or f"Your phone did not connect {name}. Tap it in the phone's Bluetooth settings, then try again."
                    self.hub.log("warn", self.note)
                    self.hub.broadcast({"t": "result", "message": self.note})
                    self._bt("connect", mac, timeout=20)
                    return False, self.note
                self.cfg.update(mac=mac, name=name)
                self._save()
                self.hub.log("audio", f"{name} handed to your phone")
                self.note = ""
                return True, f"{name} is now on your phone"
            finally:
                self.last_move = time.time()
                self.busy = False
                try:
                    self.pc_devices(fresh=True)
                except Exception:
                    pass
                self.push()

    def _to_computer(self, force=False):
        with self.lock:
            pick = self.chosen()
            mac = self.held or (pick or {}).get("mac") or self.cfg.get("mac")
            if not self.available() or not mac or (not self.held and not force):
                return False, "Nothing to bring back"
            self.busy = True
            self.hub.emit("refresh", None)
            try:
                self._pace()
                name = self.cfg.get("name") or "Headphones"
                self._unblock(mac)
                self.hub.broadcast({"t": "bt_release", "mac": mac})
                self._wait_phone(mac, False, 6)
                for attempt in range(RETRIES):
                    self._bt("connect", mac, timeout=25)
                    if self._wait(mac, True, 8):
                        self.held, self.where, self.note = None, "computer", ""
                        self.cfg.update(mac=mac, name=name)
                        self._save()
                        self.hub.log("audio", f"{name} back on this computer")
                        return True, f"{name} is back on this computer"
                    time.sleep(2)
                self.note = f"Could not reconnect {name}. Switch them on or press connect in Bluetooth settings."
                self.hub.log("warn", self.note)
                self.where = "computer"
                self.held = None  # they are no longer blocked or held by us; the person can connect them
                return False, self.note
            finally:
                self.last_move = time.time()
                self.busy = False
                try:
                    self.pc_devices(fresh=True)
                except Exception:
                    pass
                self.push()
