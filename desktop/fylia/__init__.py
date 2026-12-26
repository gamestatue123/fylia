"""Fylia: your phone and your computer, working as one. By Benzene Studios."""
import os, sys

__version__ = "0.13.0"

# Libraries that ship inside Fylia (mss, qrcode) and an optional private pip folder are a FALLBACK:
# they go at the end of the search path, so a copy installed by the system always wins.
_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(os.path.expanduser("~"), ".local", "share", "fylia", "lib"), os.path.join(_HERE, "vendor")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.append(_p)
