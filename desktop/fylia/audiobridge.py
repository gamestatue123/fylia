"""Computer sound on the phone's headphones, without switching Bluetooth.

Keep the headphones connected to the phone. Fylia makes a virtual speaker on the computer, makes it the default
output, and streams what plays on it to the phone over the network. The phone plays it through whatever it is
connected to, and its own audio rules decide what wins: a phone call or music app takes priority and the computer's
sound is paused or lowered, then returns. No Bluetooth reconnecting, so there is no multi-second wait.

Linux (PulseAudio or PipeWire) only for now. The computer's real speakers go quiet while this is on, and are restored
when it stops, when the phone disconnects, and at the next start even if Fylia was killed in between.
"""
import os, shutil, subprocess, threading, time
from pathlib import Path

from . import system

have = shutil.which
SINK = "fylia_phone"
RATE, CHANNELS = 48000, 2
CHUNK = RATE * CHANNELS * 2 // 50          # 20 ms of 16-bit stereo: small chunks keep the delay low


def system_level(pcm):
    import array, math, sys
    a = array.array("h", pcm[:len(pcm) // 2 * 2])
    if sys.byteorder == "big":
        a.byteswap()
    s = a[::8]
    return math.sqrt(sum(x * x for x in s) / max(1, len(s))) / 32768


def _pactl(*args, timeout=4):
    try:
        r = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


class AudioBridge:
    def __init__(self, hub):
        self.hub = hub
        self.on, self.peer, self.proc, self.module, self.prev = False, None, None, None, None
        self.priority = "phone"   # phone: the computer's sound waits while the phone plays or rings. computer or mix: it does not
        self.lock = threading.Lock()
        self.note = ""
        self.path = Path(system.config_dir()) / "audio-prev"
        self.recover()

    # ---------- what can run here
    @staticmethod
    def problem():
        if system.WIN or system.MAC:
            return "Computer sound on the phone is Linux-only for now. On Windows, use the headphone switch."
        if not have("pactl") or not have("parec"):
            return "Needs PulseAudio tools (pactl, parec). Open Setup in Fylia and press Set up."
        return ""

    def status(self):
        return {"on": self.on, "problem": self.problem(), "priority": self.priority, "playing": bool(getattr(self, "_active", False)) and self.on}

    # ---------- safety net: never leave the computer silent
    def recover(self):
        """If an earlier run was killed while on, give the computer its speakers back."""
        if self.problem():
            return
        try:
            prev = self.path.read_text().strip()
        except OSError:
            prev = ""
        if _pactl("get-default-sink") == SINK and prev and prev != SINK:
            _pactl("set-default-sink", prev)
        mods = _pactl("list", "short", "modules") or ""
        for line in mods.splitlines():
            parts = line.split("\t")
            if len(parts) > 2 and parts[1] == "module-null-sink" and SINK in line:
                _pactl("unload-module", parts[0])
        try:
            self.path.unlink()
        except OSError:
            pass

    # ---------- start and stop
    def start(self, peer, priority=None):
        if priority in ("phone", "computer", "mix"):
            self.priority = priority
        with self.lock:
            if self.on:
                self.peer = peer
                return ""
            why = self.problem()
            if why:
                return why
            self.prev = _pactl("get-default-sink")
            mod = _pactl("load-module", "module-null-sink", f"sink_name={SINK}",
                         "sink_properties=device.description=Fylia_Phone_Audio",
                         f"rate={RATE}", f"channels={CHANNELS}")
            if not mod:
                return "Could not create the virtual speaker. Is PulseAudio or PipeWire running?"
            self.module = mod
            try:
                self.path.write_text(self.prev or "")
            except OSError:
                pass
            _pactl("set-default-sink", SINK)
            for line in (_pactl("list", "short", "sink-inputs") or "").splitlines():  # sounds already playing follow
                _pactl("move-sink-input", line.split("\t")[0], SINK)
            try:
                self.proc = subprocess.Popen(
                    ["parec", "-d", SINK + ".monitor", "--format=s16le", f"--rate={RATE}", f"--channels={CHANNELS}",
                     "--latency-msec=10"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError:
                self._restore()
                return "Could not start the audio capture (parec)."
            self.on, self.peer, self._active = True, peer, False
            threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()
        self.hub.log("audio", "Computer sound is playing on your phone")
        self.hub.emit("audio", self.status())
        return ""

    def _pump(self, proc):
        out = proc.stdout
        while True:
            try:
                data = out.read(CHUNK)
            except (OSError, ValueError):
                break
            if not data:
                break
            peer = self.peer
            self._watch(data, peer)
            if self.priority == "phone" and getattr(self.hub, "phone_audio", False):
                continue                    # the phone is on a call or playing: let it have the headphones
            if not peer or not peer.alive or not peer.send({"t": "audio_pcm", "rate": RATE, "ch": CHANNELS}, data):
                break
        if self.proc is proc:
            self.stop()

    @staticmethod
    def _sink_index():
        for line in (_pactl("list", "short", "sinks") or "").splitlines():
            parts = line.split("\t")
            if len(parts) > 1 and parts[1] == SINK:
                return parts[0]
        return None

    def _watch(self, data, peer):
        """Tell the phone when the computer is really making sound, so 'computer first' can pause the phone's music."""
        try:
            loud = system_level(data) > 0.004
        except Exception:
            return
        now = time.time()
        if loud:
            self._loud_at = now
        active = now - getattr(self, "_loud_at", 0) < 1.5
        if active != getattr(self, "_active", False) and peer:
            self._active = active
            peer.send({"t": "audio_active", "on": active})
            self.hub.emit("audio", self.status())

    def _restore(self):
        idx = self._sink_index()
        if idx is not None and self.prev:
            for line in (_pactl("list", "short", "sink-inputs") or "").splitlines():
                parts = line.split("\t")
                if len(parts) > 1 and parts[1] == idx:      # sounds still playing here go back to the real speakers
                    _pactl("move-sink-input", parts[0], self.prev)
        if self.prev:
            _pactl("set-default-sink", self.prev)
        if self.module:
            _pactl("unload-module", self.module)
        self.module = None
        try:
            self.path.unlink()
        except OSError:
            pass

    def stop(self):
        with self.lock:
            if not self.on and not self.proc:
                return
            proc, self.proc, self.on, self.peer = self.proc, None, False, None
            if proc:
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        proc.kill()
                    except OSError:
                        pass
            self._restore()
        self.hub.log("audio", "Computer sound is back on the computer")
        self.hub.emit("audio", self.status())
        self.hub.broadcast({"t": "audio_state", **self.status()})
