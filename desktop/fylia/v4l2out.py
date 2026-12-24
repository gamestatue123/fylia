"""Sends video straight into the virtual camera (a v4l2loopback device) with no ffmpeg in between.

Pillow decodes the phone's JPEG, this file packs it as YUYV and writes it to the device. The same method the small
"fake webcam" Python libraries use. Fewer moving parts than a helper program: every failure is an ordinary error
we can show in plain words.
"""
import ctypes, fcntl, io, os

W, H = 1280, 720                       # the camera always shows this size; other pictures are fitted inside with black bars
V4L2_BUF_TYPE_VIDEO_OUTPUT = 2
V4L2_PIX_FMT_YUYV = 0x56595559         # 'YUYV'
V4L2_FIELD_NONE = 1
V4L2_COLORSPACE_JPEG = 7               # full-range YCbCr, which is what Pillow makes


class _Pix(ctypes.Structure):
    _fields_ = [("width", ctypes.c_uint32), ("height", ctypes.c_uint32), ("pixelformat", ctypes.c_uint32),
                ("field", ctypes.c_uint32), ("bytesperline", ctypes.c_uint32), ("sizeimage", ctypes.c_uint32),
                ("colorspace", ctypes.c_uint32), ("priv", ctypes.c_uint32), ("flags", ctypes.c_uint32),
                ("ycbcr_enc", ctypes.c_uint32), ("quantization", ctypes.c_uint32), ("xfer_func", ctypes.c_uint32)]

class _Union(ctypes.Union):
    # the pointer member gives the union the same alignment the kernel's struct has on this machine
    _fields_ = [("pix", _Pix), ("raw", ctypes.c_char * 200), ("align", ctypes.c_void_p)]

class _Format(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("fmt", _Union)]


def _iowr(letter, nr, size):
    return (3 << 30) | (size << 16) | (ord(letter) << 8) | nr

VIDIOC_S_FMT = _iowr("V", 5, ctypes.sizeof(_Format))


def have_pillow():
    try:
        import PIL.Image  # noqa: F401
        return True
    except ImportError:
        return False


def to_yuyv(jpeg, rot=0, width=W, height=H):
    """JPEG bytes -> one YUYV frame of exactly width x height (the picture is turned, fitted inside, black bars around)."""
    from PIL import Image
    im = Image.open(io.BytesIO(jpeg))
    im.draft("RGB", (width, height))                 # lets the decoder shrink big pictures while decoding: much cheaper
    im = im.convert("RGB")
    turn = {90: Image.ROTATE_270, 180: Image.ROTATE_180, 270: Image.ROTATE_90}.get(rot)   # Pillow's names count the other way
    if turn is not None:
        im = im.transpose(turn)
    iw, ih = im.size
    scale = min(width / iw, height / ih)
    nw, nh = max(2, int(iw * scale) // 2 * 2), max(2, int(ih * scale) // 2 * 2)
    if (nw, nh) != im.size:
        im = im.resize((nw, nh), Image.BILINEAR)
    canvas = im if im.size == (width, height) else Image.new("RGB", (width, height), (0, 0, 0))
    if canvas is not im:
        canvas.paste(im, ((width - nw) // 2 // 2 * 2, (height - nh) // 2))
    y, cb, cr = canvas.convert("YCbCr").split()
    cb = cb.resize((width // 2, height), Image.BOX)   # YUYV shares one colour pair between two neighbouring pixels
    cr = cr.resize((width // 2, height), Image.BOX)
    out = bytearray(width * height * 2)
    out[0::2] = y.tobytes()
    out[1::4] = cb.tobytes()
    out[3::4] = cr.tobytes()
    return bytes(out)


class VideoOut:
    """An open virtual camera that frames can be written to."""
    def __init__(self, device, width=W, height=H):
        self.device, self.width, self.height = device, width, height
        self.fd = os.open(device, os.O_WRONLY)
        try:
            f = _Format()
            f.type = V4L2_BUF_TYPE_VIDEO_OUTPUT
            p = f.fmt.pix
            p.width, p.height, p.pixelformat, p.field = width, height, V4L2_PIX_FMT_YUYV, V4L2_FIELD_NONE
            p.bytesperline, p.sizeimage, p.colorspace = width * 2, width * height * 2, V4L2_COLORSPACE_JPEG
            fcntl.ioctl(self.fd, VIDIOC_S_FMT, bytearray(bytes(f)))
        except OSError:
            os.close(self.fd)
            self.fd = None
            raise

    def write(self, frame):
        if self.fd is None:
            raise OSError("camera closed")
        os.write(self.fd, frame)

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
