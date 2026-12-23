"""Running small helper programs quietly."""
import subprocess, sys

def run(cmd, data=None, timeout=3):
    """Run a program with no window and no noise. Returns its output, or None if it failed or was missing."""
    try:
        r = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout,
                           creationflags=0x08000000 if sys.platform == "win32" else 0)  # no console flash on Windows
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None
