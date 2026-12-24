package com.benzene.fylia;

import android.content.Context;
import android.graphics.ImageFormat;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;
import android.util.Size;
import java.nio.ByteBuffer;
import java.util.Arrays;

/**
 * The phone's camera through Camera2 and an ImageReader. Pictures arrive as a steady stream with no preview surface to
 * stall on (the old Camera API needed a dummy surface, and on some phones it stopped after the first picture).
 */
final class Cam2 {
    interface Sink {
        void started(int sensorOrientation);
        void frame(byte[] nv21, int w, int h);
        void failed(String why);
    }

    private final Context ctx;
    private final Sink sink;
    private CameraDevice dev;
    private CameraCaptureSession session;
    private ImageReader reader;
    private HandlerThread thread;
    private Handler h;
    private volatile boolean closed;
    private volatile int frames;
    private long last;

    Cam2(Context c, Sink s) { ctx = c; sink = s; }

    void open(boolean front) {
        thread = new HandlerThread("fylia-cam2");
        thread.start();
        h = new Handler(thread.getLooper());
        try {
            CameraManager m = (CameraManager) ctx.getSystemService(Context.CAMERA_SERVICE);
            String id = null;
            int orient = 0;
            Size best = null;
            for (String cid : m.getCameraIdList()) {
                CameraCharacteristics cc = m.getCameraCharacteristics(cid);
                Integer facing = cc.get(CameraCharacteristics.LENS_FACING);
                if (facing == null || (facing == CameraCharacteristics.LENS_FACING_FRONT) != front) continue;
                StreamConfigurationMap map = cc.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
                if (map == null) continue;
                Size[] sizes = map.getOutputSizes(ImageFormat.YUV_420_888);
                if (sizes == null || sizes.length == 0) continue;
                for (Size s : sizes)
                    if (best == null || Math.abs(s.getWidth() - 1280) + Math.abs(s.getHeight() - 720)
                            < Math.abs(best.getWidth() - 1280) + Math.abs(best.getHeight() - 720)) best = s;
                Integer o = cc.get(CameraCharacteristics.SENSOR_ORIENTATION);
                orient = o == null ? 90 : o;
                id = cid;
                break;
            }
            if (id == null || best == null) { fail("This phone has no " + (front ? "front" : "back") + " camera Fylia can use"); return; }
            final int o = orient;
            reader = ImageReader.newInstance(best.getWidth(), best.getHeight(), ImageFormat.YUV_420_888, 3);
            reader.setOnImageAvailableListener(new ImageReader.OnImageAvailableListener() {
                @Override public void onImageAvailable(ImageReader r) {
                    Image im = null;
                    try {
                        im = r.acquireLatestImage();
                        if (im == null || closed) return;
                        frames++;
                        long now = SystemClock.uptimeMillis();
                        if (now - last < 45) return;          // about 20 pictures a second; the rest are dropped before any work is done on them
                        last = now;
                        sink.frame(toNv21(im), im.getWidth(), im.getHeight());
                    } catch (Exception ignored) {
                    } finally {
                        if (im != null) im.close();
                    }
                }
            }, h);
            m.openCamera(id, new CameraDevice.StateCallback() {
                @Override public void onOpened(CameraDevice d) {
                    if (closed) { d.close(); return; }
                    dev = d;
                    startSession(o);
                }
                @Override public void onDisconnected(CameraDevice d) { d.close(); fail("The camera was taken by another app"); }
                @Override public void onError(CameraDevice d, int e) { d.close(); fail("Camera error " + e); }
            }, h);
        } catch (SecurityException e) {
            fail("Camera permission is off");
        } catch (CameraAccessException e) {
            fail("The camera is busy or not available");
        } catch (Exception e) {
            fail("Camera: " + e.getClass().getSimpleName());
        }
    }

    private void startSession(final int orient) {
        try {
            dev.createCaptureSession(Arrays.asList(reader.getSurface()), new CameraCaptureSession.StateCallback() {
                @Override public void onConfigured(CameraCaptureSession s) {
                    if (closed) { s.close(); return; }
                    session = s;
                    try {
                        CaptureRequest.Builder b = dev.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
                        b.addTarget(reader.getSurface());
                        try { b.set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO); } catch (Exception ignored) { }
                        s.setRepeatingRequest(b.build(), null, h);
                        sink.started(orient);
                        // if no picture arrives within three seconds this route does not work on this phone
                        h.postDelayed(new Runnable() { public void run() { if (!closed && frames == 0) fail("No pictures from the camera"); } }, 3000);
                    } catch (Exception e) {
                        fail("Camera could not start");
                    }
                }
                @Override public void onConfigureFailed(CameraCaptureSession s) { fail("Camera could not be set up"); }
            }, h);
        } catch (Exception e) {
            fail("Camera could not be set up");
        }
    }

    private void fail(String why) {
        if (closed) return;
        close();
        sink.failed(why);
    }

    void close() {
        closed = true;
        try { if (session != null) session.close(); } catch (Exception ignored) { }
        try { if (dev != null) dev.close(); } catch (Exception ignored) { }
        try { if (reader != null) reader.close(); } catch (Exception ignored) { }
        session = null; dev = null; reader = null;
        if (thread != null) { thread.quitSafely(); thread = null; }
    }

    /** YUV_420_888 (any row and pixel strides) to the NV21 layout the JPEG encoder takes. */
    static byte[] toNv21(Image im) {
        int w = im.getWidth(), hgt = im.getHeight();
        byte[] out = new byte[w * hgt * 3 / 2];
        Image.Plane[] p = im.getPlanes();
        ByteBuffer y = p[0].getBuffer();
        int ys = p[0].getRowStride();
        if (ys == w) y.get(out, 0, w * hgt);
        else for (int r = 0; r < hgt; r++) { y.position(r * ys); y.get(out, r * w, w); }
        ByteBuffer u = p[1].getBuffer(), v = p[2].getBuffer();
        int us = p[1].getRowStride(), up = p[1].getPixelStride(), vs = p[2].getRowStride(), vp = p[2].getPixelStride();
        int o = w * hgt;
        for (int r = 0; r < hgt / 2; r++)
            for (int c = 0; c < w / 2; c++) {
                out[o++] = v.get(r * vs + c * vp);
                out[o++] = u.get(r * us + c * up);
            }
        return out;
    }
}
