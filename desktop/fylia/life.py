"""Everyday life features that make the phone and the computer feel like one thing.

  Focus     a timer (or Pomodoro) that silences the phone and holds desktop pop-ups until it is over
  Care      water, eye, stretch, posture and bedtime reminders, on the computer and the phone, only during your waking hours
  Notes     quick notes and a to-do list, the same on both devices
  Habits    daily check-ins with streaks
  Scenes    one tap for several things: Good night, Leaving, Work mode, Movie night
  Clipboard the last things you copied (off until you turn it on; kept in memory only, never written to disk)
  Away lock lock the computer when the phone leaves (off until you turn it on)
  Battery   a nudge to unplug the phone at your chosen level, and a warning when it runs low

Both devices send small `op` messages; this module is the single source of truth and tells both what changed.
Nothing here polls: one sleeping thread wakes at the next reminder.
"""
import datetime, json, os, secrets, subprocess, threading, time

from . import system

CARE_DEFAULTS = {
    "water": {"on": True, "every": 60, "title": "Drink some water", "text": "A glass now keeps your head clear."},
    "eyes": {"on": True, "every": 20, "title": "Rest your eyes", "text": "Look at something 6 metres away for 20 seconds."},
    "stretch": {"on": False, "every": 90, "title": "Stretch", "text": "Stand up, roll your shoulders, walk a little."},
    "posture": {"on": False, "every": 45, "title": "Check your posture", "text": "Feet flat, shoulders down, screen at eye level."},
    "bedtime": {"on": False, "at": "23:00", "title": "Time to wind down", "text": "Screens off soon. Run the Good night scene?"},
}

SCENES = [
    {"id": "goodnight", "name": "Good night", "icon": "moon", "steps": [{"do": "media", "cmd": "pause"}, {"do": "dnd", "on": True}, {"do": "lock"}]},
    {"id": "wake", "name": "Good morning", "icon": "sun", "steps": [{"do": "dnd", "on": False}, {"do": "notify", "text": "Good morning"}]},
    {"id": "leaving", "name": "Leaving", "icon": "door", "steps": [{"do": "media", "cmd": "pause"}, {"do": "lock"}]},
    {"id": "work", "name": "Work mode", "icon": "bolt", "steps": [{"do": "focus", "minutes": 50, "label": "Work"}]},
    {"id": "movie", "name": "Movie night", "icon": "film", "steps": [{"do": "dnd", "on": True}, {"do": "notify", "text": "Enjoy the film"}]},
]

def _today():
    return datetime.date.today().isoformat()

def _id():
    return secrets.token_hex(3)

def _clean(text, n=500):
    return "".join(c for c in str(text) if c.isprintable() or c in "\n\t").strip()[:n]

def _minutes(hhmm, default):
    try:
        h, m = str(hhmm).split(":")
        return max(0, min(1439, int(h) * 60 + int(m)))
    except (ValueError, TypeError):
        return default

class Life:
    def __init__(self, hub):
        self.hub = hub
        self.path = hub.dir / "life.json"
        try:
            self.cfg = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.cfg = {}
        c = self.cfg
        for k, v in (("notes", []), ("tasks", []), ("habits", []), ("water_log", {}), ("focus_log", {}), ("goal", 8),
                     ("hours", ["08:00", "22:00"]), ("care_phone", True), ("focus_dnd", True), ("clip_history", False),
                     ("away", {"on": False, "after": 90}), ("battery", {"on": True, "full": 85, "low": 15}), ("scenes", [])):
            c.setdefault(k, v)
        care = c.setdefault("care", {})
        for k, v in CARE_DEFAULTS.items():
            care.setdefault(k, dict(v))
        self.focus = None
        self.clips = []
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.next = {}
        self.had_peer = False
        self.away_timer = None
        self.battery_flags = set()
        self.dnd_asked = False
        self.thread = None
        self._schedule_all()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    # ---------------------------------------------------------------- state for the screens
    def snapshot(self):
        with self.lock:
            today = _today()
            focus = None
            if self.focus:
                focus = {k: self.focus[k] for k in ("label", "start", "end", "phase", "pomodoro", "minutes")}
            habits = []
            for h in self.cfg["habits"]:
                days = set(h["days"])
                habits.append({"id": h["id"], "name": h["name"], "done": today in days, "streak": self._streak(days), "week": [
                    (datetime.date.today() - datetime.timedelta(days=i)).isoformat() in days for i in range(6, -1, -1)]})
            care = {k: dict(v, next=int(self.next.get(k, 0))) for k, v in self.cfg["care"].items()}
            return {
                "notes": sorted(self.cfg["notes"], key=lambda n: (not n.get("pin"), -n["ts"]))[:100],
                "tasks": self.cfg["tasks"][:150], "habits": habits, "care": care, "hours": self.cfg["hours"],
                "carePhone": self.cfg["care_phone"], "focusDnd": self.cfg["focus_dnd"],
                "water": {"today": self.cfg["water_log"].get(today, 0), "goal": self.cfg["goal"]},
                "focus": focus, "focusToday": self.cfg["focus_log"].get(today, 0),
                "focusWeek": [self.cfg["focus_log"].get((datetime.date.today() - datetime.timedelta(days=i)).isoformat(), 0) for i in range(6, -1, -1)],
                "away": self.cfg["away"], "battery": self.cfg["battery"],
                "clipHistory": self.cfg["clip_history"], "clips": [c["text"][:300] for c in self.clips[:30]],
                "scenes": [{k: s[k] for k in ("id", "name", "icon")} for s in self._scenes()],
                "now": int(time.time()),
            }

    @staticmethod
    def _streak(days):
        d = datetime.date.today()
        if d.isoformat() not in days:
            d -= datetime.timedelta(days=1)
        n = 0
        while d.isoformat() in days:
            n += 1
            d -= datetime.timedelta(days=1)
        return n

    def _scenes(self):
        return SCENES + [s for s in self.cfg["scenes"] if isinstance(s, dict) and s.get("id") and s.get("steps")]

    def save(self):
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.cfg))
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _changed(self):
        self.save()
        snap = self.snapshot()
        self.hub.broadcast({"t": "life_state", **snap})
        self.hub.emit("life", snap)
        self.wake.set()

    # ---------------------------------------------------------------- one entry point for both devices
    def handle(self, op, h, source="computer"):
        """Apply one change asked for by the dashboard or the phone. Unknown ops are ignored."""
        with self.lock:
            c = self.cfg
            if op == "note_add" and _clean(h.get("text")):
                c["notes"].insert(0, {"id": _id(), "text": _clean(h["text"], 2000), "ts": int(time.time()), "pin": False})
                del c["notes"][200:]
            elif op == "note_del":
                c["notes"] = [n for n in c["notes"] if n["id"] != h.get("id")]
            elif op == "note_pin":
                for n in c["notes"]:
                    if n["id"] == h.get("id"):
                        n["pin"] = not n.get("pin")
            elif op == "note_copy":
                text = next((n["text"] for n in c["notes"] if n["id"] == h.get("id")), None)
                if text:
                    self._copy(text, source)
                return
            elif op == "task_add" and _clean(h.get("text"), 300):
                c["tasks"].insert(0, {"id": _id(), "text": _clean(h["text"], 300), "done": False, "ts": int(time.time())})
                del c["tasks"][300:]
            elif op == "task_toggle":
                for t in c["tasks"]:
                    if t["id"] == h.get("id"):
                        t["done"] = not t["done"]
                c["tasks"].sort(key=lambda t: t["done"])
            elif op == "task_del":
                c["tasks"] = [t for t in c["tasks"] if t["id"] != h.get("id")]
            elif op == "task_clear":
                c["tasks"] = [t for t in c["tasks"] if not t["done"]]
            elif op == "habit_add" and _clean(h.get("name"), 60) and len(c["habits"]) < 30:
                c["habits"].append({"id": _id(), "name": _clean(h["name"], 60), "days": []})
            elif op == "habit_toggle":
                for hb in c["habits"]:
                    if hb["id"] == h.get("id"):
                        day = _today()
                        hb["days"] = [d for d in hb["days"] if d != day] if day in hb["days"] else hb["days"] + [day]
                        hb["days"] = hb["days"][-400:]
            elif op == "habit_del":
                c["habits"] = [x for x in c["habits"] if x["id"] != h.get("id")]
            elif op == "water_add":
                day = _today()
                c["water_log"][day] = max(0, c["water_log"].get(day, 0) + (1 if int(h.get("n", 1)) >= 0 else -1))
                self._trim("water_log")
                self._push_next("water")
            elif op == "focus_start":
                self._focus_start(int(h.get("minutes") or 25), _clean(h.get("label"), 40), bool(h.get("pomodoro")))
            elif op == "focus_stop":
                self._focus_end(finished=False)
            elif op == "care_set":
                k = h.get("key")
                if k in c["care"]:
                    item = c["care"][k]
                    if "on" in h:
                        item["on"] = bool(h["on"])
                    if k == "bedtime" and h.get("at"):
                        item["at"] = "%02d:%02d" % divmod(_minutes(h["at"], 23 * 60), 60)
                    elif "every" in h:
                        item["every"] = max(5, min(480, int(h["every"])))
                    self._schedule(k)
            elif op == "care_hours":
                c["hours"] = ["%02d:%02d" % divmod(_minutes(h.get("start"), 480), 60), "%02d:%02d" % divmod(_minutes(h.get("end"), 1320), 60)]
                self._schedule_all()
            elif op == "setting":
                self._setting(str(h.get("key")), h.get("value"))
            elif op == "care_snooze":
                self._push_next(h.get("key"), minutes=10)
            elif op == "clip_clear":
                self.clips.clear()
            elif op == "clip_copy":
                try:
                    self._copy(self.clips[int(h.get("index"))]["text"], source)
                except (ValueError, IndexError, TypeError):
                    pass
                return
            elif op == "scene_run":
                threading.Thread(target=self.run_scene, args=(str(h.get("id")),), daemon=True).start()
                return
            else:
                return
        self._changed()

    def _setting(self, key, value):
        c = self.cfg
        if key == "care_phone":
            c["care_phone"] = bool(value)
        elif key == "focus_dnd":
            c["focus_dnd"] = bool(value)
        elif key == "goal":
            c["goal"] = max(1, min(30, int(value)))
        elif key == "clip_history":
            c["clip_history"] = bool(value)
            if not value:
                self.clips.clear()
        elif key == "away_on":
            c["away"]["on"] = bool(value)
        elif key == "away_after":
            c["away"]["after"] = max(15, min(1800, int(value)))
        elif key == "battery_on":
            c["battery"]["on"] = bool(value)
        elif key == "battery_full":
            c["battery"]["full"] = max(50, min(100, int(value)))
        elif key == "battery_low":
            c["battery"]["low"] = max(5, min(40, int(value)))

    def _trim(self, name):
        log = self.cfg[name]
        for d in sorted(log)[:-90]:
            del log[d]

    def _copy(self, text, source):
        if source == "phone":
            self.hub.broadcast({"t": "clip", "text": text})
        else:
            self.hub.last_clip = text
            system.clip_set(text)
            self.hub.emit("toast", "Copied")

    # ---------------------------------------------------------------- focus
    def quiet(self):
        """True while a focus session is running: desktop pop-ups from the phone are held back."""
        f = self.focus
        return bool(f and f["phase"] == "focus")

    def _focus_start(self, minutes, label, pomodoro):
        self._focus_end(finished=False, silent=True)
        minutes = max(1, min(240, minutes))
        now = time.time()
        self.focus = {"label": label, "start": now, "end": now + minutes * 60, "phase": "focus", "pomodoro": pomodoro,
                      "minutes": minutes, "rounds": 0}
        if self.cfg["focus_dnd"]:
            self.hub.broadcast({"t": "dnd", "on": True})
        self.hub.log("focus", f"Focus started: {minutes} min" + (f" ({label})" if label else ""))

    def _focus_end(self, finished, silent=False):
        f, self.focus = self.focus, None
        if not f:
            return
        if f["phase"] == "focus":
            spent = int((time.time() - f["start"]) / 60) if not finished else f["minutes"]
            if spent > 0:
                day = _today()
                self.cfg["focus_log"][day] = self.cfg["focus_log"].get(day, 0) + spent
                self._trim("focus_log")
            if self.cfg["focus_dnd"]:
                self.hub.broadcast({"t": "dnd", "on": False})
        if not silent:
            self.hub.log("focus", "Focus finished" if finished else "Focus stopped")

    def _focus_tick(self):
        f = self.focus
        if not f or time.time() < f["end"]:
            return
        if f["phase"] == "focus":
            minutes = f["minutes"]
            day = _today()
            self.cfg["focus_log"][day] = self.cfg["focus_log"].get(day, 0) + minutes
            if self.cfg["focus_dnd"]:
                self.hub.broadcast({"t": "dnd", "on": False})
            if f["pomodoro"]:
                f["rounds"] += 1
                brk = 15 if f["rounds"] % 4 == 0 else 5
                f.update(phase="break", start=time.time(), end=time.time() + brk * 60)
                self._tell("Break time", f"{minutes} minutes done. Rest for {brk}.", phone=True)
            else:
                self.focus = None
                self._tell("Focus complete", f"{minutes} minutes done. Well done.", phone=True)
        else:
            f.update(phase="focus", start=time.time(), end=time.time() + f["minutes"] * 60)
            if self.cfg["focus_dnd"]:
                self.hub.broadcast({"t": "dnd", "on": True})
            self._tell("Back to focus", f"Next round: {f['minutes']} minutes.", phone=True)
        self._changed()

    # ---------------------------------------------------------------- reminders
    def _window(self):
        a, b = (_minutes(x, d) for x, d in zip(self.cfg["hours"], (480, 1320)))
        return a, b

    def _in_hours(self, when=None):
        now = datetime.datetime.fromtimestamp(when or time.time())
        m = now.hour * 60 + now.minute
        a, b = self._window()
        return a <= m < b if a < b else (m >= a or m < b)

    def _next_open(self):
        """Timestamp when the waking-hours window next opens."""
        a, _ = self._window()
        now = datetime.datetime.now()
        start = now.replace(hour=a // 60, minute=a % 60, second=0, microsecond=0)
        return (start + datetime.timedelta(days=1) if start <= now else start).timestamp()

    def _schedule(self, key):
        item = self.cfg["care"][key]
        if not item["on"]:
            self.next.pop(key, None)
        elif key == "bedtime":
            m = _minutes(item["at"], 1380)
            now = datetime.datetime.now()
            at = now.replace(hour=m // 60, minute=m % 60, second=0, microsecond=0)
            self.next[key] = (at + datetime.timedelta(days=1) if at <= now else at).timestamp()
        else:
            self.next[key] = time.time() + item["every"] * 60

    def _schedule_all(self):
        for k in self.cfg["care"]:
            self._schedule(k)

    def _push_next(self, key, minutes=None):
        item = self.cfg["care"].get(key)
        if item and item["on"] and key != "bedtime":
            self.next[key] = time.time() + (minutes or item["every"]) * 60

    def _tell(self, title, text, phone=False):
        system.notify(title, text)
        self.hub.emit("toast", f"{title}. {text}")
        if phone:
            self.hub.broadcast({"t": "notice", "title": title, "text": text})

    def _care_due(self):
        now = time.time()
        for key, due in list(self.next.items()):
            if due > now:
                continue
            item = self.cfg["care"][key]
            if key != "bedtime" and not self._in_hours():
                self.next[key] = self._next_open()
                continue
            if self.focus and self.focus["phase"] == "focus":
                self.next[key] = self.focus["end"] + 60  # not during focus: right after it
                continue
            idle = system.idle_seconds()
            if key != "bedtime" and idle is not None and idle > 600:
                self.next[key] = now + 600  # away from the computer: ask again later instead of piling up
                continue
            self._tell(item["title"], item["text"], phone=self.cfg["care_phone"])
            self.hub.log("care", item["title"])
            self._schedule(key)

    def _loop(self):
        while True:
            with self.lock:
                due = [t for t in self.next.values()]
                if self.focus:
                    due.append(self.focus["end"])
                wait = max(1.0, min(due) - time.time()) if due else 3600
            self.wake.wait(min(wait, 3600))
            self.wake.clear()
            try:
                with self.lock:
                    self._focus_tick()
                    self._care_due()
            except Exception as e:  # a reminder must never kill the thread
                self.hub.log("warn", f"Reminder problem: {type(e).__name__}")

    # ---------------------------------------------------------------- scenes
    def run_scene(self, scene_id):
        scene = next((s for s in self._scenes() if s["id"] == scene_id), None)
        if not scene:
            return
        self.hub.log("scene", scene["name"])
        for step in scene["steps"]:
            do = step.get("do")
            try:
                if do == "media":
                    system.media_cmd(step.get("cmd", "pause"))
                elif do == "dnd":
                    self.hub.broadcast({"t": "dnd", "on": bool(step.get("on", True))})
                elif do == "lock":
                    time.sleep(1.5)
                    system.lock_screen()
                elif do == "sleep":
                    system.power("suspend")
                elif do == "notify":
                    self._tell(scene["name"], str(step.get("text", ""))[:200], phone=False)
                elif do == "url":
                    system.open_url(str(step.get("url", "")))
                elif do == "focus":
                    with self.lock:
                        self._focus_start(int(step.get("minutes", 25)), str(step.get("label", ""))[:40], bool(step.get("pomodoro")))
                    self._changed()
                elif do == "run" and isinstance(step.get("cmd"), list):  # only from the person's own life.json
                    subprocess.Popen([str(a) for a in step["cmd"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                continue
        self.hub.emit("toast", f"{scene['name']} done")

    # ---------------------------------------------------------------- reactions to the rest of Fylia
    def wants_clipboard(self):
        return self.cfg["clip_history"]

    def clip_seen(self, text):
        if not self.cfg["clip_history"] or not text.strip() or (self.clips and self.clips[0]["text"] == text):
            return
        self.clips.insert(0, {"text": text[:4000], "ts": time.time()})
        del self.clips[40:]
        self.hub.emit("life", self.snapshot())

    def on_peers(self, connected):
        """The phone arrived or left. Optionally lock the computer when it has been gone a while."""
        if self.away_timer:
            self.away_timer.cancel()
            self.away_timer = None
        if connected:
            self.had_peer = True
        elif self.had_peer and self.cfg["away"]["on"]:
            self.away_timer = threading.Timer(self.cfg["away"]["after"], self._away_lock)
            self.away_timer.daemon = True
            self.away_timer.start()

    def _away_lock(self):
        if not self.hub.peers:
            system.lock_screen()
            self.hub.log("lock", "Locked: your phone went away")

    def on_battery(self, b):
        cfg = self.cfg["battery"]
        if not cfg["on"]:
            return
        level, charging = b["level"], b["charging"]
        if charging and level >= cfg["full"]:
            if "full" not in self.battery_flags:
                self.battery_flags.add("full")
                self._tell("Phone is at %d%%" % level, "Unplug it to keep the battery healthy.")
        else:
            self.battery_flags.discard("full")
        if not charging and level <= cfg["low"]:
            if "low" not in self.battery_flags:
                self.battery_flags.add("low")
                self._tell("Phone battery low", "%d%% left." % level)
        else:
            self.battery_flags.discard("low")
