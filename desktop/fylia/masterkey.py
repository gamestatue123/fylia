"""Masterkey: one-tap actions for the computer, triggered from the phone.

The phone can only ask for an action by its id. What each id does is fixed here, or comes from
~/.config/fylia/actions.json on this computer, so a phone can never make the computer run arbitrary commands.
"""
import io, json, re, subprocess, time
from . import system
from .capture import SCREEN

BUILTIN = [
    {"id": "lock", "label": "Lock", "icon": "lock"},
    {"id": "mute", "label": "Mute", "icon": "mute"},
    {"id": "screenshot", "label": "Screenshot", "icon": "shot"},
    {"id": "sleep", "label": "Sleep", "icon": "moon", "confirm": True},
    {"id": "reboot", "label": "Restart", "icon": "redo", "confirm": True},
    {"id": "poweroff", "label": "Shut down", "icon": "power", "confirm": True},
]
ID = re.compile(r"^[a-z0-9_-]{1,32}$")

class Masterkey:
    def __init__(self, hub):
        self.hub, self.last = hub, 0.0
        self.path = hub.dir / "actions.json"

    def custom(self):
        """Your own actions: [{"id": "obs", "label": "Open OBS", "run": ["obs"], "confirm": false}]. Argument lists only, no shell."""
        try:
            items = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return []
        out = []
        for a in items if isinstance(items, list) else []:
            if (isinstance(a, dict) and ID.match(str(a.get("id", ""))) and isinstance(a.get("label"), str)
                    and isinstance(a.get("run"), list) and a["run"] and all(isinstance(x, str) for x in a["run"][:16])):
                out.append({"id": "x-" + a["id"], "label": a["label"][:24], "icon": "bolt", "confirm": bool(a.get("confirm")),
                            "run": a["run"][:16]})
        return out

    def listing(self):
        return [{k: v for k, v in a.items() if k != "run"} for a in BUILTIN + self.custom()]

    def run(self, action_id, confirmed):
        """Returns the message to show on the phone."""
        if time.time() - self.last < 0.6:
            return "Slow down a little"
        self.last = time.time()
        found = next((a for a in BUILTIN + self.custom() if a["id"] == action_id), None)
        if not found:
            return "That action is not on this computer"
        if found.get("confirm") and not confirmed:
            return "Confirm it on the phone first"
        i = found["id"]
        if "run" in found:
            try:
                subprocess.Popen(found["run"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return found["label"] + " started"
            except OSError:
                return "Could not start " + found["label"]
        if i == "lock":
            return "Locked" if system.lock_screen() else "This desktop could not be locked"
        if i == "mute":
            return "Sound toggled" if system.toggle_mute() else "No sound control found"
        if i == "screenshot":
            frame = SCREEN.still()
            if not frame:
                return "This desktop does not allow screenshots"
            self.hub.send_stream(time.strftime("Screenshot-%Y%m%d-%H%M%S.jpg"), len(frame), io.BytesIO(frame))
            return "Screenshot sent to your phone"
        kind = {"sleep": "suspend", "reboot": "reboot", "poweroff": "poweroff"}[i]
        return found["label"] + "\u2026" if system.power(kind) else "Not allowed on this computer"
