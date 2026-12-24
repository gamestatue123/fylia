"""Phone as microphone and webcam.

Microphone: PCM from the phone is played into a virtual input called "Fylia Microphone" (PulseAudio / PipeWire).
Webcam: JPEG frames go to a v4l2loopback device through ffmpeg, and to a live preview any app (such as OBS) can use.
Both only run while the phone is sending, and both stop by themselves when it stops.
"""
import array, glob, io, math, os, shutil, subprocess, sys, threading, time

from . import v4l2out

WIN = sys.platform == "win32"

def _pactl(*args):
    r = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=5)
    if r.returncode:
        raise OSError(r.stderr.strip() or "pactl failed")
    return r.stdout.strip()

class VirtualMic:
    def __init__(self):
        self.proc, self.modules, self.rate, self.lock = None, [], 16000, threading.Lock()
        self.queue, self.queued, self.qlock, self.pump = [], 0, threading.Lock(), None

    @staticmethod
    def problem():
        if WIN:
            return "Windows needs the free VB-CABLE audio driver for the phone microphone. Open Setup in Fylia and press Set up."
        if not (shutil.which("pactl") and shutil.which("pacat")):
            return "Needs one small audio component. Open Setup in Fylia and press Set up (your computer asks for its password once)."
        return ""

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def _clean_stale(self):
        """A crashed run can leave our virtual devices behind."""
        try:
            for line in _pactl("list", "short", "modules").splitlines():
                if "fylia_mic" in line or "fylia_microphone" in line:
                    _pactl("unload-module", line.split()[0])
        except (OSError, subprocess.SubprocessError):
            pass

    def start(self, rate=16000):
        with self.lock:
            self.queue, self.queued = [], 0
            if self.running and rate == self.rate:
                return True
            self._stop()
            try:
                self._clean_stale()
                self.modules = [
                    _pactl("load-module", "module-null-sink", "sink_name=fylia_mic",
                           "sink_properties=device.description=Fylia-Microphone-Sink"),
                    _pactl("load-module", "module-remap-source", "master=fylia_mic.monitor", "source_name=fylia_microphone",
                           "source_properties=device.description=Fylia-Microphone")]
                self.proc = subprocess.Popen(["pacat", "--playback", "--device=fylia_mic", "--format=s16le", f"--rate={rate}",
                                              "--channels=1", "--latency-msec=80", "--client-name=Fylia"],
                                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.rate = rate
                return True
            except (OSError, subprocess.SubprocessError):
                self._stop()
                return False

    def write(self, pcm):
        """Queue sound from the phone. A steady clock hands it on, so Wi-Fi hiccups become a small delay
        instead of the clicking and buzzing that gaps in the stream cause."""
        with self.qlock:
            self.queue.append(pcm)
            self.queued += len(pcm)
            limit = self.rate * 2 // 4                      # never hold more than 250 ms
            while self.queued > limit and len(self.queue) > 1:
                self.queued -= len(self.queue.pop(0))
        if not self.pump or not self.pump.is_alive():
            self.pump = threading.Thread(target=self._pump, daemon=True)
            self.pump.start()

    def _pump(self):
        frame = self.rate // 50 * 2                         # 20 ms
        buf, primed, nxt = b"", False, time.monotonic()
        while self.running:
            with self.qlock:
                while self.queue and len(buf) < frame * 4:
                    chunk = self.queue.pop(0)
                    self.queued -= len(chunk)
                    buf += chunk
            if not primed:
                if len(buf) >= frame * 4:                   # wait for 80 ms before the first sample, then play on a steady clock
                    primed, nxt = True, time.monotonic()
                else:
                    time.sleep(0.01)
                    continue
            out, buf = buf[:frame], buf[frame:]
            if len(out) < frame:
                out += b"\0" * (frame - len(out))        # nothing arrived in time: a moment of silence, not a click
                primed = False                              # and refill before carrying on
            try:
                self.proc.stdin.write(out)
                self.proc.stdin.flush()
            except (OSError, ValueError, AttributeError):
                return
            nxt += 0.02
            delay = nxt - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            elif delay < -0.2:
                nxt = time.monotonic()

    def _stop(self):
        if self.proc:
            for end in (lambda: self.proc.stdin.close(), self.proc.terminate):
                try:
                    end()
                except (OSError, ValueError):
                    pass
            self.proc = None
        for m in reversed(self.modules):
            try:
                _pactl("unload-module", m)
            except (OSError, subprocess.SubprocessError):
                pass
        self.modules = []

    def stop(self):
        with self.lock:
            self._stop()

def level(pcm):
    """Loudness 0..1 of 16-bit samples, for the little meter in the dashboard."""
    try:
        a = array.array("h", pcm[:len(pcm) // 2 * 2])
        if sys.byteorder == "big":
            a.byteswap()
        return min(1.0, math.sqrt(sum(x * x for x in a[::4]) / max(1, len(a[::4]))) / 12000)
    except (ValueError, OverflowError):
        return 0.0

ROTATE = {0: None, 90: "transpose=1", 180: "hflip,vflip", 270: "transpose=2"}

def struct_jpeg_size(jpeg):
    """Width and height from a JPEG's header, without decoding it."""
    i, n = 2, len(jpeg)
    while i + 9 < n:
        if jpeg[i] != 0xFF:
            i += 1
            continue
        m = jpeg[i + 1]
        if m in (0xC0, 0xC1, 0xC2):
            return (jpeg[i + 7] << 8) | jpeg[i + 8], (jpeg[i + 5] << 8) | jpeg[i + 6]
        i += 2 + ((jpeg[i + 2] << 8) | jpeg[i + 3])
    return 0, 0


class VirtualCam:
    FORMATS = ("yuyv422", "yuv420p")     # if the driver rejects the first, the next start tries the second
    fmt_i = 0
    latest, writer, err, last_error = None, None, "", ""
    cv = threading.Condition()
    def __init__(self):
        self.proc, self.rot, self.device, self.lock = None, 0, None, threading.Lock()
        self.cv, self.latest, self.writer, self.err, self.last_error = threading.Condition(), None, None, "", ""
        self.out, self.native_fail, self.via = None, 0, ""     # the direct writer (no ffmpeg); falls back to ffmpeg if it keeps failing

    @staticmethod
    def find_device():
        found = []
        for name in sorted(glob.glob("/sys/class/video4linux/video*/name")):
            try:
                label = open(name).read().strip().lower()
            except OSError:
                continue
            dev = "/dev/" + name.split("/")[-2]
            if "fylia" in label:
                return dev
            if "dummy video device" in label or "loopback" in label:
                found.append(dev)       # a virtual camera made by something else; we may use it
        return found[0] if found else None

    @staticmethod
    def why_missing():
        """Plain-words reason the virtual camera does not exist yet."""
        if os.path.isdir("/sys/module/v4l2loopback"):
            return "The camera driver is loaded but has no camera. Press Set up to recreate it."
        mod = subprocess.run(["modinfo", "-n", "v4l2loopback"], capture_output=True, text=True) if shutil.which("modinfo") else None
        if mod is None or mod.returncode != 0:
            return ("The virtual camera driver (v4l2loopback) is not installed. Press Set up. It needs your kernel's headers, "
                    "so Fylia installs those too, and it can take a minute.")
        sb = subprocess.run(["mokutil", "--sb-state"], capture_output=True, text=True) if shutil.which("mokutil") else None
        if sb and "enabled" in (sb.stdout or "").lower():
            return ("The camera driver is installed but Secure Boot is on, so Linux will not load it. Either turn Secure Boot off "
                    "in the BIOS, or enroll the driver's signing key with: sudo mokutil --import /var/lib/dkms/mok.pub, then restart and approve it.")
        return "The camera driver is installed but not loaded. Press Set up (asks for your password once)."

    @classmethod
    def problem(cls):
        """Empty when frames can reach other apps as a webcam. The live preview works regardless."""
        if WIN:
            return "Windows needs OBS Studio for a virtual webcam. Open Setup in Fylia and press Set up. (The live preview works without it.)"
        if not shutil.which("ffmpeg") and not v4l2out.have_pillow():
            return "Needs Pillow (python3-pil) or ffmpeg. Open Setup in Fylia and press Set up."
        if not cls.find_device():
            return cls.why_missing()
        return ""

    def feed(self, jpeg, rot):
        """Called on the phone's receive thread, so it must never wait: it only leaves the newest frame for the writer."""
        with self.cv:
            self.latest = (jpeg, rot)
            self.cv.notify()
        if self.writer is None or not self.writer.is_alive():
            self.writer = threading.Thread(target=self._write_loop, daemon=True, name="fylia-cam-writer")
            self.writer.start()

    def _write_loop(self):
        idle = 0
        while True:
            with self.cv:
                if self.latest is None:
                    self.cv.wait(3)
                if self.latest is None:
                    idle += 1
                    if idle > 3:        # nothing for ~10 s: the webcam is off
                        self.writer = None
                        return
                    continue
                (jpeg, rot), self.latest = self.latest, None
            idle = 0
            try:
                self._write(jpeg, rot)
            except Exception as e:                       # never let a bad frame end the writer
                self.last_error = f"{type(e).__name__}: {e}"

    def _write_native(self, jpeg, rot):
        """Decode and write the frame ourselves. Raises on any problem; the caller decides what to do about it."""
        try:
            data = v4l2out.to_yuyv(jpeg, rot)
        except Exception:                                # one damaged picture is just skipped; it says nothing about the driver
            return
        dev = self.find_device()
        if self.out is None or self.out.device != dev:
            self._close_native()
            self.out = v4l2out.VideoOut(dev)
        self.out.write(data)
        self.via, self.native_fail = "direct", 0
        if self.last_error.startswith("camera driver:"):
            self.last_error = ""

    def _close_native(self):
        if self.out is not None:
            self.out.close()
            self.out = None

    def _write(self, jpeg, rot):
        if time.time() > getattr(self, "_recheck", 0):   # looking for the camera device 20 times a second would be wasteful
            self._broken = bool(self.problem())
            self._recheck = time.time() + (5 if self._broken else 20)
        if self._broken:
            return
        if v4l2out.have_pillow() and self.native_fail < 3:
            try:
                self._write_native(jpeg, rot)
                return
            except Exception as e:                       # driver refused the format, device busy, bad frame...
                self._close_native()
                self.native_fail += 1
                self.last_error = f"camera driver: {type(e).__name__}: {e}"
                if self.native_fail < 3:
                    return
        if not shutil.which("ffmpeg"):
            return
        self.via = "ffmpeg"
        with self.lock:
            if self.proc is None or self.proc.poll() is not None or rot != self.rot:
                if self.proc is not None and self.proc.poll() is not None:
                    self.last_error = self.err.strip()[-300:] or "ffmpeg stopped (exit %s)" % self.proc.returncode
                    self.fmt_i += 1
                self._stop()
                self.device, self.rot, self.err = self.find_device(), rot, ""
                # Fixed 1280x720 output with even sizes: the virtual camera refuses odd or changing sizes ("Could not write header").
                # The picture is fitted inside with black bars, so portrait, landscape and rotated frames all work.
                fit = "scale=1280:720:force_original_aspect_ratio=decrease:flags=fast_bilinear,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1"
                vf = ((ROTATE[rot] + ",") if ROTATE.get(rot) else "") + fit
                fmt = self.FORMATS[self.fmt_i % len(self.FORMATS)]
                cmd = ["nice", "-n", "5", "ffmpeg", "-loglevel", "error", "-fflags", "nobuffer", "-probesize", "1000000", "-analyzeduration", "500000",
                       "-use_wallclock_as_timestamps", "1", "-f", "image2pipe", "-c:v", "mjpeg", "-i", "-",
                       "-vf", vf, "-pix_fmt", fmt, "-f", "v4l2", self.device]
                try:
                    self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                except OSError as e:
                    self.proc, self.last_error = None, str(e)
                    return
                threading.Thread(target=self._drain, args=(self.proc,), daemon=True).start()
            proc = self.proc
        try:                                            # outside the lock: if ffmpeg is slow only this writer waits
            proc.stdin.write(jpeg)
            proc.stdin.flush()
        except (OSError, ValueError):
            with self.lock:
                if self.proc is proc:
                    self._stop()

    def _drain(self, proc):
        """Keep ffmpeg's last words, so a failure can be shown in plain words instead of silently doing nothing."""
        try:
            for line in proc.stderr:
                self.err = (self.err + line.decode("utf-8", "replace"))[-600:]
        except (OSError, ValueError):
            pass

    def _stop(self):
        if self.proc:
            for end in (lambda: self.proc.stdin.close(), self.proc.terminate):
                try:
                    end()
                except (OSError, ValueError):
                    pass
            self.proc = None

    def stop(self):
        with self.cv:
            self.latest = None
        with self.lock:
            self._stop()
        self._close_native()
        self.native_fail, self.via = 0, ""
        self.last_error = ""

class Studio:
    """Owns the virtual microphone and camera and the messages that drive them."""
    def __init__(self, hub):
        self.hub, self.mic, self.cam = hub, VirtualMic(), VirtualCam()
        self.mic_on, self.cam_on, self.facing = False, False, "back"
        self.level, self._emit_at = 0.0, 0.0
        self.frame, self.rot, self.seq, self.cond = b"", 0, 0, threading.Condition()
        self.times, self.frame_size, self._cam_emit = [], "", 0.0

    def snapshot(self):
        return {"mic": {"on": self.mic_on, "level": round(self.level, 2), "problem": self.mic.problem()},
                "cam": {"on": self.cam_on, "facing": self.facing, "fps": self.fps(), "via": getattr(self.cam, "via", ""), "size": self.frame_size, "problem": self.cam.problem() or (("ffmpeg: " + self.cam.last_error) if self.cam_on and getattr(self.cam, "last_error", "") else "")}}

    def request(self, kind, on, facing=None):
        """Ask the phone to start or stop. Returns an explanation when it cannot work."""
        if kind == "mic" and on and self.mic.problem():
            self.hub.assist("mic", self.mic.problem())
            return self.mic.problem()
        if kind == "cam" and facing:
            self.facing = "front" if facing == "front" else "back"
        msg = {"t": kind + "_req", "on": bool(on)}
        if kind == "cam":
            msg["facing"] = self.facing
        return "" if self.hub.broadcast(msg) else "Your phone is not connected"

    def mic_chunk(self, h, pcm):
        if not self.mic_on:
            if self.mic.problem() or not self.mic.start(int(h.get("rate") or 16000)):
                self.hub.broadcast({"t": "mic_req", "on": False})
                self.hub.assist("mic", self.mic.problem() or "Could not create the virtual microphone")
                return
            self.mic_on = True
            self.hub.log("mic", "Your phone is now the microphone")
            self.hub.emit("studio", self.snapshot())
        self.mic.write(pcm)
        self.level = level(pcm)
        if time.time() - self._emit_at > .25:
            self._emit_at = time.time()
            self.hub.emit("studio", self.snapshot())

    def fps(self):
        """Frames per second arriving from the phone over the last few seconds (0 when nothing is coming)."""
        now = time.time()
        self.times = [t for t in self.times if now - t < 3]
        return round(len(self.times) / 3, 1) if self.times else 0

    def cam_frame(self, h, jpeg):
        now = time.time()
        self.times.append(now)
        if len(self.times) > 200:
            del self.times[:100]
        if now - self._cam_emit > 1.0:                   # keep the dashboard's "frames per second" fresh
            self._cam_emit = now
            try:
                w, hgt = struct_jpeg_size(jpeg)
                self.frame_size = f"{w}x{hgt}" if w else ""
            except Exception:
                self.frame_size = ""
            self.hub.emit("studio", self.snapshot())
        rot = int(h.get("rot") or 0) % 360
        if not self.cam_on:
            if self.cam.problem():   # frames can't reach other apps; keep the preview but say why, on the phone too
                self.hub.assist("camera", self.cam.problem())
            self.cam_on = True
            self.hub.log("cam", "Your phone is now the webcam")
            self.hub.emit("studio", self.snapshot())
        with self.cond:
            self.frame, self.rot, self.seq = jpeg, rot if rot in ROTATE else 0, self.seq + 1
            self.cond.notify_all()
        self.cam.feed(jpeg, self.rot)

    def stop(self, kind=None):
        if kind in (None, "mic") and (self.mic_on or self.mic.running):
            self.mic.stop()
            self.mic_on, self.level = False, 0.0
        if kind in (None, "cam") and self.cam_on:
            self.cam.stop()
            self.cam_on = False
            with self.cond:
                self.frame = b""
                self.cond.notify_all()
        self.hub.emit("studio", self.snapshot())

    def preview(self):
        """The current frame, upright, for the dashboard and OBS."""
        with self.cond:
            frame, rot = self.frame, self.rot
        if not frame or not rot:
            return frame
        try:
            from PIL import Image
            img = Image.open(io.BytesIO(frame)).rotate(-rot, expand=True)
            out = io.BytesIO()
            img.save(out, "JPEG", quality=70)
            return out.getvalue()
        except Exception:
            return frame
