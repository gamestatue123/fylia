package com.benzene.fylia;

import android.app.*;
import android.content.*;
import android.database.Cursor;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.ImageFormat;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.SurfaceTexture;
import android.graphics.YuvImage;
import android.hardware.Camera;
import android.content.pm.PackageManager;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.*;
import android.media.session.MediaController;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.net.Uri;
import android.os.*;
import android.provider.OpenableColumns;
import android.provider.Settings;
import android.telephony.PhoneStateListener;
import android.telephony.SmsManager;
import android.telephony.TelephonyManager;
import android.util.Base64;
import android.util.DisplayMetrics;
import android.view.WindowManager;
import android.widget.Toast;
import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.nio.ByteBuffer;
import java.util.*;
import java.util.concurrent.*;

/** Keeps the link alive and carries out everything that crosses it. */
public class MainService extends Service {
    static volatile MainService instance;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private final ExecutorService files = Executors.newSingleThreadExecutor();
    private final Object wake = new Object();
    private final Map<String, Incoming> incoming = new HashMap<String, Incoming>();
    private SharedPreferences prefs;
    private volatile JSONObject lifeState, headphonesState;
    private Wellbeing well;
    private volatile Link link;
    private volatile boolean running = true;
    private String lastClip, lastMedia = "", callState = "idle";
    private boolean muted;
    private JSONObject battery, pcMedia;
    private Ringtone ringtone;
    private MediaProjection projection;
    private VirtualDisplay display;
    private ImageReader reader;
    private HandlerThread captureThread;
    private volatile boolean frameBusy;
    private long lastFrame;
    private int noticeId = 100;
    private JSONObject actions, stats;
    private int mirrorW, mirrorH;

    private static class Incoming {
        OutputStream out; Uri uri; File file; String name; long size, got;
    }

    // ---------- lifecycle ----------
    static SharedPreferences prefs(Context c) { return c.getSharedPreferences("fylia", MODE_PRIVATE); }

    static void start(Context c) {
        Intent i = new Intent(c, MainService.class);
        try {
            if (Build.VERSION.SDK_INT >= 26) Context.class.getMethod("startForegroundService", Intent.class).invoke(c, i);
            else c.startService(i);
        } catch (Exception ignored) { }
    }

    @Override public IBinder onBind(Intent i) { return null; }

    @Override public void onCreate() {
        super.onCreate();
        prefs = prefs(this);
        well = new Wellbeing(this, prefs);
        if (!prefs.contains("id")) prefs.edit().putString("id", UUID.randomUUID().toString()).apply();
        instance = this;
        Link.app = version();
        updater = new Updater(this, prefs);
        main.postDelayed(updLoop, 45000);
        foreground("Looking for your computer");
        ((ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).addPrimaryClipChangedListener(clipWatch);
        registerReceiver(batteryWatch, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        IntentFilter bt = new IntentFilter();
        bt.addAction(android.bluetooth.BluetoothDevice.ACTION_ACL_CONNECTED);
        bt.addAction(android.bluetooth.BluetoothDevice.ACTION_ACL_DISCONNECTED);
        bt.addAction(android.bluetooth.BluetoothAdapter.ACTION_STATE_CHANGED);
        bt.addAction("android.bluetooth.a2dp.profile.action.CONNECTION_STATE_CHANGED");
        bt.addAction("android.bluetooth.headset.profile.action.CONNECTION_STATE_CHANGED");
        registerReceiver(btWatch, bt);
        listenForCalls();
        main.post(mediaTick);
        new Thread(new Runnable() { public void run() { connectLoop(); } }, "fylia-link").start();
    }

    @Override public int onStartCommand(Intent i, int flags, int startId) {
        String a = i == null ? null : i.getAction();
        if ("stopRing".equals(a)) stopRing.run();
        if ("stopMirror".equals(a)) stopMirror(true);
        synchronized (wake) { wake.notifyAll(); }
        return START_STICKY;
    }

    @Override public void onDestroy() {
        running = false;
        instance = null;
        stopMirror(false);
        stopMic(false);
        stopCam(false);
        stopRing.run();
        share.stop();
        main.removeCallbacks(mediaTick);
        unregisterReceiver(batteryWatch);
        try { unregisterReceiver(btWatch); } catch (RuntimeException ignored) { }
        ((ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).removePrimaryClipChangedListener(clipWatch);
        Link l = link;
        if (l != null) l.close();
        synchronized (wake) { wake.notifyAll(); }
        io.shutdown();
        files.shutdown();
        super.onDestroy();
    }

    // ---------- notifications of our own ----------
    private Notification.Builder builder(boolean urgent) {
        Notification.Builder b = new Notification.Builder(this).setSmallIcon(R.drawable.ic_stat).setColor(0xffff2d3d);
        if (Build.VERSION.SDK_INT >= 26) {
            try {  // channels are newer than the build SDK, so reach them reflectively
                String id = urgent ? "alerts" : "link";
                Class<?> channel = Class.forName("android.app.NotificationChannel");
                Object ch = channel.getConstructor(String.class, CharSequence.class, int.class)
                        .newInstance(id, urgent ? "Alerts" : "Connection", urgent ? 4 : 2);
                NotificationManager.class.getMethod("createNotificationChannel", channel)
                        .invoke(getSystemService(NOTIFICATION_SERVICE), ch);
                Notification.Builder.class.getMethod("setChannelId", String.class).invoke(b, id);
            } catch (Exception ignored) { }
        } else if (urgent) b.setPriority(Notification.PRIORITY_HIGH).setDefaults(Notification.DEFAULT_SOUND);
        return b;
    }

    private PendingIntent activity(Intent i) {
        return PendingIntent.getActivity(this, noticeId++, i, PendingIntent.FLAG_UPDATE_CURRENT | 0x04000000);
    }

    private PendingIntent service(String action) {
        return PendingIntent.getService(this, action.hashCode(),
                new Intent(this, MainService.class).setAction(action), PendingIntent.FLAG_UPDATE_CURRENT | 0x04000000);
    }

    private void foreground(String text) {
        Notification.Builder b = builder(false).setContentTitle("Fylia").setContentText(text).setOngoing(true)
                .setContentIntent(activity(new Intent(this, MainActivity.class)))
                .addAction(0, "Send clipboard", activity(new Intent(this, ClipActivity.class)));
        if (projection != null) b.addAction(0, "Stop sharing", service("stopMirror"));
        startForeground(1, b.build());
    }

    private void alert(int id, String title, String text, PendingIntent tap) {
        ((NotificationManager) getSystemService(NOTIFICATION_SERVICE)).notify(id, builder(true)
                .setContentTitle(title).setContentText(text).setContentIntent(tap).setAutoCancel(true).build());
    }

    private void toast(final String s) {
        main.post(new Runnable() { public void run() { Toast.makeText(MainService.this, s, Toast.LENGTH_SHORT).show(); } });
    }

    // ---------- connection ----------
    boolean connected() { return link != null; }

    static JSONObject msg(String type, Object... kv) {
        JSONObject o = new JSONObject();
        try {
            o.put("t", type);
            for (int i = 0; i < kv.length; i += 2) o.put((String) kv[i], kv[i + 1]);
        } catch (Exception ignored) { }
        return o;
    }

    void send(final JSONObject head) { send(head, null); }

    void send(final JSONObject head, final byte[] body) {
        try {
            io.execute(new Runnable() { public void run() {
                Link l = link;
                if (l == null) return;
                try { l.send(head, body); } catch (IOException e) { l.close(); }
            } });
        } catch (RejectedExecutionException ignored) { }
    }

    void pair(final String host, final int port, final String code) {
        new Thread(new Runnable() { public void run() {
            try {
                Link l = Link.connect(host, port, prefs.getString("id", ""), Build.MODEL, Link.cleanCode(code), null);
                prefs.edit().putString("host", host).putInt("port", port).putString("fp", l.fingerprint)
                        .putString("key", l.key).putString("hostName", l.hostName).putString("hostVer", l.hostVersion).apply();
                l.close();
                toast("Paired with " + l.hostName);
                Link old = link;
                if (old != null) old.close();
                synchronized (wake) { wake.notifyAll(); }
            } catch (Link.Denied e) {
                toast("That code did not work. Get a new one on the computer.");
            } catch (Exception e) {
                toast("Could not reach the computer. Same Wi-Fi?");
            }
            publish();
        } }).start();
    }

    void unpair() {
        prefs.edit().remove("fp").remove("key").remove("host").remove("hostName").apply();
        Link l = link;
        if (l != null) l.close();
        publish();
    }

    private void connectLoop() {
        long wait = 2000;
        while (running) {
            String fp = prefs.getString("fp", null);
            if (fp != null) {
                try {
                    Link l = Link.connect(prefs.getString("host", ""), prefs.getInt("port", 47801),
                            prefs.getString("id", ""), Build.MODEL, prefs.getString("key", ""), fp);
                    link = l;
                    wait = 2000;
                    session(l);
                } catch (Exception e) {
                    discover();
                }
            }
            link = null;
            try { well.silence(false); } catch (RuntimeException ignored) { }  // never leave the phone silent when the computer is gone
            stopMirror(false);
            abortIncoming();
            if (!running) break;
            foreground(prefs.contains("fp") ? "Looking for your computer" : "Not paired yet");
            publish();
            synchronized (wake) {
                try { wake.wait(wait); } catch (InterruptedException e) { break; }
            }
            wait = Math.min(wait * 2, 30000);
        }
    }

    String version() {
        try { return getPackageManager().getPackageInfo(getPackageName(), 0).versionName; } catch (Exception e) { return ""; }
    }

    private void session(final Link l) throws IOException {
        if (!l.hostVersion.isEmpty()) prefs.edit().putString("hostVer", l.hostVersion).apply();
        foreground("Connected to " + l.hostName);
        publish();
        ScheduledExecutorService pings = Executors.newSingleThreadScheduledExecutor();
        pings.scheduleWithFixedDelay(new Runnable() { public void run() { send(msg("ping")); } }, 15, 15, TimeUnit.SECONDS);
        lastMedia = "";
        if (battery != null) send(battery);
        try {
            while (running) {
                Link.Frame f = l.read();
                try { handle(f.head, f.body); }
                catch (Exception e) { toast("Could not complete a request"); }
            }
        } finally {
            pings.shutdownNow();
            l.close();
            actions = null;
            stats = null;
            main.post(new Runnable() { public void run() { stopMic(false); stopCam(false); } });
        }
    }

    /** The computer's address can change, so ask the local network where it went. */
    private void discover() {
        DatagramSocket s = null;
        try {
            s = new DatagramSocket();
            s.setBroadcast(true);
            s.setSoTimeout(1500);
            byte[] q = "FYLIA?".getBytes("US-ASCII");
            s.send(new DatagramPacket(q, q.length, InetAddress.getByName("255.255.255.255"), 47802));
            DatagramPacket r = new DatagramPacket(new byte[64], 64);
            s.receive(r);
            String reply = new String(r.getData(), 0, r.getLength(), "US-ASCII");
            if (reply.startsWith("FYLIA!"))  // safe to trust: the certificate is still checked on connect
                prefs.edit().putString("host", r.getAddress().getHostAddress())
                        .putInt("port", Integer.parseInt(reply.substring(6))).apply();
        } catch (Exception ignored) {
        } finally {
            if (s != null) s.close();
        }
    }

    // ---------- incoming ----------
    private void handle(final JSONObject h, byte[] body) throws Exception {
        String t = h.optString("t");
        if (t.equals("clip")) {
            lastClip = h.getString("text");
            main.post(new Runnable() { public void run() {
                ((ClipboardManager) getSystemService(CLIPBOARD_SERVICE))
                        .setPrimaryClip(ClipData.newPlainText("Fylia", lastClip));
            } });
        } else if (t.equals("file_start")) fileStart(h);
        else if (t.equals("file_chunk")) fileChunk(h, body);
        else if (t.equals("file_end")) fileEnd(h);
        else if (t.equals("notif_dismiss")) { if (NotifService.instance != null) NotifService.instance.dismiss(h.getString("key")); }
        else if (t.equals("notif_reply")) {
            boolean ok = NotifService.instance != null && NotifService.instance.reply(h.getString("key"), h.getString("text"));
            if (!ok) send(msg("result", "message", "That notification can no longer be answered"));
        } else if (t.equals("sms_send")) sms(h.getString("to"), h.getString("text"));
        else if (t.equals("dial")) {
            String n = h.getString("number");
            alert(20, "Call from your phone", "Tap to dial " + n,
                    activity(new Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", n, null))));
        } else if (t.equals("url")) {
            String url = h.getString("url");
            Uri uri = Uri.parse(url);
            String scheme = String.valueOf(uri.getScheme()).toLowerCase(Locale.US);
            if (scheme.equals("http") || scheme.equals("https"))
                alert(21, "Link from your computer", url, activity(new Intent(Intent.ACTION_VIEW, uri)));
        } else if (t.equals("ring")) { main.post(startRing); sendLocation(); }
        else if (t.equals("update_url")) {
            final String u = h.optString("url");
            if (u.length() == 0) { toast(h.optString("why", "No update file on the computer")); }
            else main.post(new Runnable() { public void run() { try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(u)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); } catch (Exception e) { } } });
        }
        else if (t.equals("call_action")) callAction(h.getString("action"));
        else if (t.equals("media_cmd")) mediaCommand(h.getString("cmd"));
        else if (t.equals("media")) { pcMedia = h; MainActivity.push(h); }
        else if (t.equals("actions")) { actions = h; MainActivity.push(h); }
        else if (t.equals("stats")) { stats = h; MainActivity.push(h); }
        else if (t.equals("mic_req")) {
            final boolean on = h.optBoolean("on");
            main.post(new Runnable() { public void run() { if (on) startMic(); else stopMic(true); } });
        } else if (t.equals("cam_req")) {
            final boolean on = h.optBoolean("on"), front = "front".equals(h.optString("facing"));
            main.post(new Runnable() { public void run() { if (on) startCam(front); else stopCam(true); } });
        }
        else if (t.equals("audio_pcm")) {
            if (audioOut == null) audioOut = new AudioOut(this);
            String mode = audioMode();
            long nowMs = android.os.SystemClock.elapsedRealtime();
            if (loud(body)) lastLoud = nowMs;
            if (nowMs - lastLoud > 1500) return;                // the computer is silent: stop playing, so the phone is free for its own sound
            if (mode.equals("phone") && phoneBusy()) return;    // phone first: calls and phone music win, the computer's sound waits
            String cf = whilePc();
            if (mode.equals("computer") && cf.equals("pause") && nowMs - lastPause > 1000) { lastPause = nowMs; pausePhoneMedia(); }   // optional: keep phone music paused while the computer plays
            audioOut.focusGain = cf.equals("duck") ? android.media.AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK : android.media.AudioManager.AUDIOFOCUS_GAIN;
            audioOut.write(body, h.optInt("rate", 48000), h.optInt("ch", 2), mode.equals("computer") && !cf.equals("keep"));
        } else if (t.equals("audio_active")) {
            if (audioMode().equals("computer") && whilePc().equals("pause")) { if (h.optBoolean("on")) pausePhoneMedia(); else resumePhoneMedia(); }
            MainActivity.push(h);
        } else if (t.equals("audio_state")) {
            if (!h.optBoolean("on")) resumePhoneMedia();
            if (!h.optBoolean("on") && audioOut != null) audioOut.stop();
            MainActivity.push(h);
        }
        else if (t.equals("screen_frame")) {
            if (MainActivity.visible()) {
                MainActivity.push(msg("screen", "data", Base64.encodeToString(body, Base64.NO_WRAP)));
            } else send(msg("screen_req", "on", false));
        } else if (t.equals("mirror_req")) {
            if (!h.optBoolean("on")) stopMirror(true);
            else {
                Intent i = new Intent(this, MainActivity.class).putExtra("mirror", true)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
                if (MainActivity.visible()) startActivity(i);
                else alert(22, "Share your screen?", "Your computer asked to see this phone", activity(i));
            }
        } else if (t.equals("life_state")) { lifeState = h; MainActivity.push(h); }
        else if (t.equals("headphones")) { headphonesState = h; MainActivity.push(h); }
        else if (t.equals("dnd")) {
            final boolean on = h.optBoolean("on");
            if (!well.silence(on) && on) {
                alert(23, "Silence this phone during focus?", "Tap to allow Do Not Disturb access for Fylia",
                        activity(new Intent(Settings.ACTION_NOTIFICATION_POLICY_ACCESS_SETTINGS)));
            }
        } else if (t.equals("notice")) {
            alert(24, h.optString("title", "Fylia"), h.optString("text"), activity(new Intent(this, MainActivity.class)));
            Vibrator v = (Vibrator) getSystemService(VIBRATOR_SERVICE);
            if (v != null) v.vibrate(120);
        } else if (t.equals("bt_query")) {
            reportBluetooth(0);
        } else if (t.equals("bt_connect") || t.equals("bt_release")) {
            final boolean take = t.equals("bt_connect");
            final String mac = h.optString("mac", prefs.getString("hpMac", ""));
            if (take && mac.length() > 0) prefs.edit().putString("hpMac", mac).apply();
            final String name = h.optString("name", "your headphones");
            io.execute(new Runnable() { public void run() {
                String problem = well.headphones(take ? mac : prefs.getString("hpMac", ""), take);
                if (problem != null) {
                    alert(25, "Headphones", problem, activity(new Intent(Settings.ACTION_BLUETOOTH_SETTINGS)));
                    send(msg("hp_result", "ok", false, "message", problem));
                } else send(msg("hp_result", "ok", true, "to", take ? "phone" : "computer"));
                reportBluetooth(2500);   // the connection takes a moment: tell the computer what really happened
            } });
        } else if (t.equals("result")) toast(h.optString("message"));
    }

    private static String safeName(String n) {
        n = n.replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", "_").replaceAll("^\\.+", "");
        if (n.length() > 120) n = n.substring(n.length() - 120);
        return n.length() == 0 ? "file" : n;
    }

    private void fileStart(JSONObject h) throws Exception {
        Incoming f = new Incoming();
        f.name = safeName(h.getString("name"));
        f.size = h.getLong("size");
        if (Build.VERSION.SDK_INT >= 29) {
            ContentValues v = new ContentValues();
            v.put("_display_name", f.name);
            v.put("relative_path", "Download/Fylia");
            f.uri = getContentResolver().insert(Uri.parse("content://media/external/downloads"), v);
            f.out = getContentResolver().openOutputStream(f.uri);
        } else {
            File dir = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "Fylia");
            if (!dir.isDirectory() && !dir.mkdirs()) {
                toast("Allow storage access in Fylia to receive files");
                return;
            }
            f.file = new File(dir, f.name);
            for (int n = 1; f.file.exists(); n++) f.file = new File(dir, n + " " + f.name);
            f.out = new FileOutputStream(f.file);
        }
        incoming.put(h.getString("xid"), f);
    }

    private void fileChunk(JSONObject h, byte[] body) throws Exception {
        Incoming f = incoming.get(h.getString("xid"));
        if (f == null) return;
        f.out.write(body);
        f.got += body.length;
        MainActivity.push(msg("progress", "name", f.name, "done", f.got, "size", f.size));
    }

    private void fileEnd(JSONObject h) throws Exception {
        Incoming f = incoming.remove(h.getString("xid"));
        if (f == null) return;
        f.out.close();
        if (h.optBoolean("ok", true) && f.got == f.size) {
            alert(23, "File received", f.name + " is in Downloads/Fylia",
                    activity(new Intent(DownloadManager.ACTION_VIEW_DOWNLOADS)));
        } else discard(f);
    }

    private void discard(Incoming f) {
        try { f.out.close(); } catch (IOException ignored) { }
        if (f.uri != null) getContentResolver().delete(f.uri, null, null);
        if (f.file != null) f.file.delete();
    }

    private void abortIncoming() {
        for (Incoming f : incoming.values()) discard(f);
        incoming.clear();
    }

    // ---------- outgoing files ----------
    /** Streams are opened by the caller, while it still holds permission to read them. */
    void sendUris(Context from, List<Uri> uris) {
        for (Uri uri : uris) {
            if (!"content".equals(uri.getScheme())) continue;  // never let another app point us at private files
            String name = "file";
            long size = -1;
            try {
                Cursor c = from.getContentResolver().query(uri, null, null, null, null);
                if (c != null) {
                    if (c.moveToFirst()) {
                        int n = c.getColumnIndex(OpenableColumns.DISPLAY_NAME), s = c.getColumnIndex(OpenableColumns.SIZE);
                        if (n >= 0 && c.getString(n) != null) name = c.getString(n);
                        if (s >= 0 && !c.isNull(s)) size = c.getLong(s);
                    }
                    c.close();
                }
                sendStream(name, size, from.getContentResolver().openInputStream(uri));
            } catch (Exception e) {
                toast("Could not read " + name);
            }
        }
    }

    private void sendStream(final String name, final long size, final InputStream stream) {
        files.execute(new Runnable() { public void run() {
            Link l = link;
            try {
                if (l == null) { toast("Not connected"); return; }
                String xid = UUID.randomUUID().toString().substring(0, 12);
                l.send(msg("file_start", "xid", xid, "name", name, "size", size), null);
                byte[] buf = new byte[196608];
                long done = 0;
                boolean ok = false;
                try {
                    int n;
                    while ((n = stream.read(buf)) != -1) {
                        l.send(msg("file_chunk", "xid", xid), buf, n);
                        done += n;
                        MainActivity.push(msg("progress", "name", name, "done", done, "size", size));
                    }
                    ok = true;
                } finally {
                    l.send(msg("file_end", "xid", xid, "ok", ok), null);
                }
                MainActivity.push(msg("progress", "name", name, "done", 1, "size", 1));
                toast("Sent " + name);
            } catch (Exception e) {
                toast("Sending " + name + " failed");
            } finally {
                try { stream.close(); } catch (IOException ignored) { }
            }
        } });
    }

    // ---------- clipboard, battery, calls, SMS ----------
    private final ClipboardManager.OnPrimaryClipChangedListener clipWatch =
            new ClipboardManager.OnPrimaryClipChangedListener() {
        public void onPrimaryClipChanged() {
            ClipData d = ((ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).getPrimaryClip();
            if (d == null || d.getItemCount() == 0) return;
            CharSequence s = d.getItemAt(0).getText();
            if (s != null) sendClip(s.toString(), false);
        }
    };

    void sendClip(String s, boolean announce) {
        if (!connected()) { if (announce) toast("Not connected"); return; }
        if (s.length() == 0 || s.length() > 100000 || (!announce && s.equals(lastClip))) return;
        lastClip = s;
        send(msg("clip", "text", s));
        if (announce) toast("Sent to your computer");
    }

    private final BroadcastReceiver batteryWatch = new BroadcastReceiver() {
        private String last = "";
        public void onReceive(Context c, Intent i) {
            int level = i.getIntExtra(BatteryManager.EXTRA_LEVEL, 0) * 100 / Math.max(1, i.getIntExtra(BatteryManager.EXTRA_SCALE, 100));
            boolean charging = i.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0;
            if ((level + "|" + charging).equals(last)) return;
            last = level + "|" + charging;
            battery = msg("battery", "level", level, "charging", charging);
            send(battery);
        }
    };

    void listenForCalls() {
        try {
            ((TelephonyManager) getSystemService(TELEPHONY_SERVICE)).listen(new PhoneStateListener() {
                @Override public void onCallStateChanged(int state, String number) {
                    callState = state == TelephonyManager.CALL_STATE_RINGING ? "ringing"
                            : state == TelephonyManager.CALL_STATE_OFFHOOK ? "offhook" : "idle";
                    send(msg("call", "state", callState, "number", number == null ? "" : number));
                    if (callState.equals("idle") && muted) {
                        muted = false;
                        ringVolume(AudioManager.ADJUST_UNMUTE);
                    }
                }
            }, PhoneStateListener.LISTEN_CALL_STATE);
        } catch (SecurityException ignored) { }  // granted later from the setup screen
    }

    private void ringVolume(int direction) {
        try {
            ((AudioManager) getSystemService(AUDIO_SERVICE)).adjustStreamVolume(AudioManager.STREAM_RING, direction, 0);
        } catch (SecurityException e) {
            send(msg("result", "message", "The phone blocked muting while Do Not Disturb rules apply"));
        }
    }

    private void callAction(String a) {
        if (callState.equals("idle")) return;
        if (a.equals("silence")) {
            muted = true;
            ringVolume(AudioManager.ADJUST_MUTE);
        } else if (a.equals("end")) {
            try {
                Object telecom = getSystemService("telecom");
                telecom.getClass().getMethod("endCall").invoke(telecom);
            } catch (Exception e) {
                send(msg("result", "message", "Allow call control on the phone (Android 9 or newer)"));
            }
        }
    }

    private void sms(String to, String text) {
        try {
            SmsManager m = SmsManager.getDefault();
            m.sendMultipartTextMessage(to, null, m.divideMessage(text), null, null);
            send(msg("result", "message", "SMS handed to the network"));
        } catch (Exception e) {
            send(msg("result", "message", "SMS failed. Allow SMS permission on the phone."));
        }
    }

    // ---------- find my phone ----------
    /** Last known place, sent with a ring so the computer can show where the phone was. */
    void sendLocation() {
        try {
            if (checkSelfPermission("android.permission.ACCESS_FINE_LOCATION") != android.content.pm.PackageManager.PERMISSION_GRANTED) return;
            android.location.LocationManager lm = (android.location.LocationManager) getSystemService(LOCATION_SERVICE);
            android.location.Location best = null;
            for (String p : lm.getProviders(true)) {
                android.location.Location l = lm.getLastKnownLocation(p);
                if (l != null && (best == null || l.getTime() > best.getTime())) best = l;
            }
            if (best == null) return;
            send(new JSONObject().put("t", "loc").put("lat", best.getLatitude()).put("lon", best.getLongitude())
                    .put("acc", (int) best.getAccuracy()).put("age", (System.currentTimeMillis() - best.getTime()) / 1000));
        } catch (Exception e) { }
    }

    private final Runnable startRing = new Runnable() { public void run() {
        stopRing.run();
        Uri tone = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM);
        if (tone == null) tone = Settings.System.DEFAULT_RINGTONE_URI;
        ringtone = RingtoneManager.getRingtone(MainService.this, tone);
        if (ringtone == null) return;
        ringtone.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).build());
        ringtone.play();
        alert(24, "Here I am", "Tap to stop ringing", service("stopRing"));
        main.postDelayed(stopRing, 20000);
    } };

    private final Runnable stopRing = new Runnable() { public void run() {
        main.removeCallbacks(this);
        if (ringtone != null) ringtone.stop();
        ringtone = null;
        ((NotificationManager) getSystemService(NOTIFICATION_SERVICE)).cancel(24);
    } };

    // ---------- media ----------
    private List<MediaController> sessions() {
        try {
            return ((MediaSessionManager) getSystemService(MEDIA_SESSION_SERVICE))
                    .getActiveSessions(new ComponentName(this, NotifService.class));
        } catch (SecurityException e) {
            return new ArrayList<MediaController>();
        }
    }

    private final Runnable mediaTick = new Runnable() { public void run() {
        if (connected()) {
            List<MediaController> s = sessions();
            JSONObject m = msg("media", "title", "", "artist", "", "playing", false);
            if (!s.isEmpty()) {
                MediaMetadata d = s.get(0).getMetadata();
                PlaybackState p = s.get(0).getPlaybackState();
                if (d != null) m = msg("media", "title", String.valueOf(d.getText(MediaMetadata.METADATA_KEY_TITLE) == null ? "" : d.getText(MediaMetadata.METADATA_KEY_TITLE)),
                        "artist", String.valueOf(d.getText(MediaMetadata.METADATA_KEY_ARTIST) == null ? "" : d.getText(MediaMetadata.METADATA_KEY_ARTIST)),
                        "playing", p != null && p.getState() == PlaybackState.STATE_PLAYING);
            }
            if (!m.toString().equals(lastMedia)) {
                lastMedia = m.toString();
                send(m);
            }
        }
        main.postDelayed(this, 2000);
    } };

    // "Computer first": while the computer is making sound, pause what the phone is playing, and bring it back after
    private final java.util.ArrayList<MediaController> pausedByUs = new java.util.ArrayList<MediaController>();
    private long lastPause;
    private boolean pausedByKey;
    private void mediaKey(int code) {
        try {
            android.media.AudioManager am = (android.media.AudioManager) getSystemService(AUDIO_SERVICE);
            am.dispatchMediaKeyEvent(new android.view.KeyEvent(android.view.KeyEvent.ACTION_DOWN, code));
            am.dispatchMediaKeyEvent(new android.view.KeyEvent(android.view.KeyEvent.ACTION_UP, code));
        } catch (Exception ignored) { }
    }
    private void pausePhoneMedia() {
        boolean did = false;
        for (MediaController c : sessions()) {
            PlaybackState p = c.getPlaybackState();
            if (p != null && p.getState() == PlaybackState.STATE_PLAYING) {
                c.getTransportControls().pause();
                if (!pausedByUs.contains(c)) pausedByUs.add(c);
                did = true;
            }
        }
        // Without notification access we cannot see the phone's players, so press the pause key if music is playing that is not ours
        if (!did && !pausedByKey && (audioOut == null || !audioOut.playing())) {
            try {
                if (((android.media.AudioManager) getSystemService(AUDIO_SERVICE)).isMusicActive()) { mediaKey(android.view.KeyEvent.KEYCODE_MEDIA_PAUSE); pausedByKey = true; }
            } catch (Exception ignored) { }
        }
    }
    private void resumePhoneMedia() {
        for (MediaController c : pausedByUs) {
            try { c.getTransportControls().play(); } catch (Exception ignored) { }
        }
        pausedByUs.clear();
        if (pausedByKey) { pausedByKey = false; mediaKey(android.view.KeyEvent.KEYCODE_MEDIA_PLAY); }
    }

    private void mediaCommand(String cmd) {
        List<MediaController> s = sessions();
        if (s.isEmpty()) return;
        MediaController.TransportControls t = s.get(0).getTransportControls();
        PlaybackState p = s.get(0).getPlaybackState();
        if (cmd.equals("next")) t.skipToNext();
        else if (cmd.equals("prev")) t.skipToPrevious();
        else if (p != null && p.getState() == PlaybackState.STATE_PLAYING) t.pause();
        else t.play();
    }

    // ---------- screen mirroring ----------
    void startMirror(int result, Intent data) {
        stopMirror(false);
        try {
            projection = ((MediaProjectionManager) getSystemService(MEDIA_PROJECTION_SERVICE)).getMediaProjection(result, data);
            projection.registerCallback(new MediaProjection.Callback() {
                @Override public void onStop() { stopMirror(true); }
            }, main);
            DisplayMetrics m = new DisplayMetrics();
            ((WindowManager) getSystemService(WINDOW_SERVICE)).getDefaultDisplay().getRealMetrics(m);
            captureThread = new HandlerThread("fylia-capture");
            captureThread.start();
            mirrorDpi = m.densityDpi;
            int[] sz = mirrorSize();
            reader = newReader(sz[0], sz[1]);
            display = projection.createVirtualDisplay("Fylia", sz[0], sz[1], m.densityDpi,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, reader.getSurface(), null, null);
            // turning the phone sideways changes the screen's shape: follow it, or the picture is squashed
            dm = (android.hardware.display.DisplayManager) getSystemService(DISPLAY_SERVICE);
            dm.registerDisplayListener(shapeWatch, main);
            foreground("Sharing your screen");
            publish();
        } catch (Exception e) {
            toast("Screen sharing is not available");
            stopMirror(true);
        }
    }

    private int mirrorDpi = 320;
    private android.hardware.display.DisplayManager dm;

    private int[] mirrorSize() {
        DisplayMetrics m = new DisplayMetrics();
        ((WindowManager) getSystemService(WINDOW_SERVICE)).getDefaultDisplay().getRealMetrics(m);
        float scale = Math.min(1f, 960f / Math.max(m.widthPixels, m.heightPixels));
        return new int[] { ((int) (m.widthPixels * scale)) & ~1, ((int) (m.heightPixels * scale)) & ~1 };
    }

    private ImageReader newReader(final int w, final int h) {
        mirrorW = w;
        mirrorH = h;
        ImageReader r = ImageReader.newInstance(w, h, PixelFormat.RGBA_8888, 2);
        r.setOnImageAvailableListener(new ImageReader.OnImageAvailableListener() {
            public void onImageAvailable(ImageReader rr) { frame(rr, w, h); }
        }, new Handler(captureThread.getLooper()));
        return r;
    }

    private final android.hardware.display.DisplayManager.DisplayListener shapeWatch = new android.hardware.display.DisplayManager.DisplayListener() {
        @Override public void onDisplayAdded(int id) { }
        @Override public void onDisplayRemoved(int id) { }
        @Override public void onDisplayChanged(int id) {
            if (id != android.view.Display.DEFAULT_DISPLAY || display == null || projection == null) return;
            int[] sz = mirrorSize();
            if (sz[0] == mirrorW && sz[1] == mirrorH) return;
            try {
                ImageReader old = reader;
                reader = newReader(sz[0], sz[1]);
                display.resize(sz[0], sz[1], mirrorDpi);
                display.setSurface(reader.getSurface());
                if (old != null) old.close();
                frameBusy = false;
            } catch (Exception ignored) { }
        }
    };

    private void frame(ImageReader r, int w, int h) {
        android.media.Image image = null;
        try {
            image = r.acquireLatestImage();
            long now = SystemClock.uptimeMillis();
            if (image == null || frameBusy || now - lastFrame < 90) return;
            lastFrame = now;
            android.media.Image.Plane p = image.getPlanes()[0];
            ByteBuffer buf = p.getBuffer();
            Bitmap wide = Bitmap.createBitmap(p.getRowStride() / p.getPixelStride(), h, Bitmap.Config.ARGB_8888);
            wide.copyPixelsFromBuffer(buf);
            Bitmap shot = Bitmap.createBitmap(wide, 0, 0, w, h);
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            shot.compress(Bitmap.CompressFormat.JPEG, 55, out);
            shot.recycle();
            if (shot != wide) wide.recycle();
            final byte[] jpeg = out.toByteArray();
            frameBusy = true;  // drop frames rather than queue them on a slow network
            io.execute(new Runnable() { public void run() {
                Link l = link;
                try { if (l != null) l.send(msg("mirror_frame"), jpeg); }
                catch (IOException e) { l.close(); }
                finally { frameBusy = false; }
            } });
        } catch (Exception ignored) {
        } finally {
            if (image != null) image.close();
        }
    }

    void stopMirror(final boolean tell) {
        if (Looper.myLooper() != Looper.getMainLooper()) {
            main.post(new Runnable() { public void run() { stopMirror(tell); } });
            return;
        }
        if (projection == null) return;
        MediaProjection p = projection;
        projection = null;
        if (dm != null) { try { dm.unregisterDisplayListener(shapeWatch); } catch (Exception ignored) { } }
        if (display != null) display.release();
        if (reader != null) reader.close();
        if (captureThread != null) captureThread.quit();
        p.stop();
        frameBusy = false;
        if (tell) send(msg("mirror_stop"));
        if (running) {
            Link l = link;
            foreground(l == null ? "Looking for your computer" : "Connected to " + l.hostName);
            publish();
        }
    }

    // ---------- turning the phone: keep the shared screen the right shape ----------
    @Override public void onConfigurationChanged(Configuration config) {
        super.onConfigurationChanged(config);
        if (projection != null) {
            main.removeCallbacks(resizeMirror);
            main.postDelayed(resizeMirror, 400);  // let the rotation finish first
        }
    }

    private final Runnable resizeMirror = new Runnable() { public void run() {
        if (projection == null || display == null || captureThread == null) return;
        try {
            DisplayMetrics m = new DisplayMetrics();
            ((WindowManager) getSystemService(WINDOW_SERVICE)).getDefaultDisplay().getRealMetrics(m);
            float scale = Math.min(1f, 960f / Math.max(m.widthPixels, m.heightPixels));
            final int w = ((int) (m.widthPixels * scale)) & ~1, h = ((int) (m.heightPixels * scale)) & ~1;
            if (w == mirrorW && h == mirrorH) return;
            ImageReader old = reader;
            ImageReader fresh = ImageReader.newInstance(w, h, PixelFormat.RGBA_8888, 2);
            fresh.setOnImageAvailableListener(new ImageReader.OnImageAvailableListener() {
                public void onImageAvailable(ImageReader r) { frame(r, w, h); }
            }, new Handler(captureThread.getLooper()));
            display.resize(w, h, m.densityDpi);
            display.setSurface(fresh.getSurface());
            reader = fresh;
            mirrorW = w;
            mirrorH = h;
            if (old != null) old.close();
        } catch (Exception ignored) { }
    } };

    // ---------- microphone and camera for the computer ----------
    private AudioRecord rec;
    private volatile boolean micOn, camOn, camBusy;
    private Camera camera;
    private HandlerThread camThread;
    private long lastCam;
    private int camBase, camTurn;
    private boolean camFront;

    boolean micOn() { return micOn; }
    boolean camOn() { return camOn; }
    boolean camFront() { return camFront; }

    private boolean has(String permission) { return checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED; }

    private void askPermission(String what, int id, String title, String text) {
        Intent i = new Intent(this, MainActivity.class).putExtra("perm", what)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        if (MainActivity.visible()) startActivity(i); else alert(id, title, text, activity(i));
        send(msg("result", "message", "Allow it on your phone first"));
    }

    private void calm() {
        if (!running) return;
        Link l = link;
        foreground(l == null ? "Looking for your computer" : "Connected to " + l.hostName);
        publish();
    }

    private AudioOut audioOut;

    /** What the phone's own music does while the computer plays in "computer first": duck (lower volume), keep (untouched), pause. */
    String whilePc() { return prefs.getString("whilePc", "duck"); }
    void setWhilePc(String m) {
        if (!m.equals("duck") && !m.equals("keep") && !m.equals("pause")) m = "duck";
        prefs.edit().putString("whilePc", m).apply();
        if (audioOut != null) audioOut.stop();
        if (!m.equals("pause")) resumePhoneMedia();
    }
    Updater updater;
    private final Runnable updLoop = new Runnable() { public void run() { updater.check(false); main.postDelayed(this, Updater.EVERY); } };
    String audioMode() { return prefs.getString("audioMode", "phone"); }
    void setAudioMode(String mode) {
        if (!mode.equals("phone") && !mode.equals("computer") && !mode.equals("mix")) mode = "phone";
        if (mode.equals(audioMode())) return;
        prefs.edit().putString("audioMode", mode).apply();
        if (audioOut != null) audioOut.stop();     // restart so audio focus matches the new mode
        if (!mode.equals("computer")) resumePhoneMedia();
    }
    private long lastLoud;
    /** True when the 16-bit stereo block holds anything audible (checked on a sample of it). */
    private static boolean loud(byte[] b) {
        for (int i = 0; i + 1 < b.length; i += 32) {
            int v = (short) ((b[i] & 0xff) | (b[i + 1] << 8));
            if (v > 40 || v < -40) return true;
        }
        return false;
    }
    private long busyAt; private boolean busyNow;
    /** True while a call is going or another app is playing. Checked at most every 300 ms. */
    boolean phoneBusy() {
        long now = android.os.SystemClock.elapsedRealtime();
        if (now - busyAt < 300) return busyNow;
        busyAt = now;
        boolean busy = false;
        try { busy = ((android.media.AudioManager) getSystemService(AUDIO_SERVICE)).getMode() != android.media.AudioManager.MODE_NORMAL; } catch (Exception ignored) { }
        if (!busy) for (MediaController c : sessions()) {
            PlaybackState p = c.getPlaybackState();
            if (p != null && p.getState() == PlaybackState.STATE_PLAYING) { busy = true; break; }
        }
        if (!busy && audioOut != null && !audioOut.playing()) {
            try { busy = ((android.media.AudioManager) getSystemService(AUDIO_SERVICE)).isMusicActive(); } catch (Exception ignored) { }
        }
        busyNow = busy;
        return busy;
    }

    void startMic() {
        if (!has("android.permission.RECORD_AUDIO")) {
            askPermission("mic", 23, "Allow the microphone", "Tap to let your computer use this phone as a microphone");
            return;
        }
        stopMic(false);
        // Plain microphone at 48 kHz: the "voice call" source runs the phone's own echo and noise removal,
        // which sounds robotic here. Falls back to the old settings if a phone refuses.
        int rate = 48000;
        AudioRecord made = null;
        int[] rates = {48000, 16000};
        int[] sources = {MediaRecorder.AudioSource.MIC, MediaRecorder.AudioSource.VOICE_COMMUNICATION};
        for (int i = 0; i < rates.length && made == null; i++) {
            try {
                int min = AudioRecord.getMinBufferSize(rates[i], AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
                if (min <= 0) continue;
                AudioRecord t = new AudioRecord(sources[i], rates[i], AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT, Math.max(min, rates[i] / 5));
                if (t.getState() == AudioRecord.STATE_INITIALIZED) { made = t; rate = rates[i]; } else t.release();
            } catch (Exception ignored) { }
        }
        try {
            if (made == null) throw new IllegalStateException();
            rec = made;
            try {   // light background-noise reduction when the phone offers it
                if (android.media.audiofx.NoiseSuppressor.isAvailable())
                    android.media.audiofx.NoiseSuppressor.create(rec.getAudioSessionId());
            } catch (Exception ignored) { }
            rec.startRecording();
        } catch (Exception e) {
            toast("The microphone is busy or not available");
            stopMic(true);
            return;
        }
        final int sampleRate = rate;
        micOn = true;
        final AudioRecord r = rec;
        new Thread(new Runnable() { public void run() {
            byte[] buf = new byte[sampleRate / 50 * 2];  // 20 ms of sound
            while (micOn && r == rec) {
                int n = r.read(buf, 0, buf.length);
                if (n <= 0) break;
                Link l = link;
                if (l == null) break;
                try { l.send(msg("mic_chunk", "rate", sampleRate), buf, n); }
                catch (IOException e) { l.close(); break; }
            }
        } }, "fylia-mic").start();
        foreground("Your phone is the microphone");
        publish();
    }

    void stopMic(boolean tell) {
        boolean was = micOn;
        micOn = false;
        AudioRecord r = rec;
        rec = null;
        if (r != null) {
            try { r.stop(); } catch (Exception ignored) { }
            r.release();
        }
        if (was && tell) send(msg("mic_stop"));
        if (was) calm();
    }

    void startCam(final boolean front) {
        if (!has("android.permission.CAMERA")) {
            camFront = front;
            askPermission("cam", 25, "Allow the camera", "Tap to let your computer use this phone as a webcam");
            return;
        }
        stopCam(false);
        camFront = front;
        camThread = new HandlerThread("fylia-camera");
        camThread.start();
        new Handler(camThread.getLooper()).post(new Runnable() { public void run() { openCamera(front); } });
    }

    private Cam2 cam2;
    /** First choice: Camera2 with an ImageReader. If that fails on this phone, the older Camera API takes over. */
    private void openCamera(final boolean front) {
        Cam2 c2 = new Cam2(this, new Cam2.Sink() {
            public void started(int orient) {
                camBase = front ? (orient + 90) % 360 : (orient - 90 + 360) % 360;
                camOn = true;
                foreground("Your phone is the webcam");
                publish();
            }
            public void frame(byte[] nv21, int w, int h) { camFrame(nv21, w, h); }
            public void failed(String why) {
                HandlerThread t = camThread;
                if (t == null || cam2 == null) return;      // the camera was switched off meanwhile
                cam2 = null;
                new Handler(t.getLooper()).post(new Runnable() { public void run() { openCamera1(front); } });
            }
        });
        cam2 = c2;
        c2.open(front);
    }

    private void openCamera1(boolean front) {
        try {
            Camera.CameraInfo info = new Camera.CameraInfo();
            int id = 0;
            for (int n = 0; n < Camera.getNumberOfCameras(); n++) {
                Camera.getCameraInfo(n, info);
                if ((info.facing == Camera.CameraInfo.CAMERA_FACING_FRONT) == front) { id = n; break; }
            }
            Camera.getCameraInfo(id, info);
            Camera c = Camera.open(id);
            camera = c;
            Camera.Parameters p = c.getParameters();
            Camera.Size best = null;
            for (Camera.Size s : p.getSupportedPreviewSizes())
                if (best == null || Math.abs(s.width - 1280) + Math.abs(s.height - 720)
                        < Math.abs(best.width - 1280) + Math.abs(best.height - 720)) best = s;
            p.setPreviewSize(best.width, best.height);
            p.setPreviewFormat(ImageFormat.NV21);
            if (p.getSupportedFocusModes().contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_VIDEO))
                p.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_VIDEO);
            c.setParameters(p);
            final int w = best.width, h = best.height;
            // Webcams sit sideways: straighten the picture for a phone propped up in landscape
            camBase = front ? (info.orientation + 90) % 360 : (info.orientation - 90 + 360) % 360;
            c.setPreviewTexture(new SurfaceTexture(11));
            c.setPreviewCallback(new Camera.PreviewCallback() {
                public void onPreviewFrame(byte[] data, Camera cam) { camFrame(data, w, h); }
            });
            c.startPreview();
            camOn = true;
            foreground("Your phone is the webcam");
            publish();
        } catch (Exception e) {
            toast("The camera is busy or not available");
            main.post(new Runnable() { public void run() { stopCam(true); } });
        }
    }

    private void camFrame(byte[] data, int w, int h) {
        long now = SystemClock.uptimeMillis();
        if (camBusy || now - lastCam < 45) return;  // about 20 frames a second; drop rather than queue
        lastCam = now;
        ByteArrayOutputStream out = new ByteArrayOutputStream(64 * 1024);
        new YuvImage(data, ImageFormat.NV21, w, h, null).compressToJpeg(new Rect(0, 0, w, h), 70, out);
        final byte[] jpeg = out.toByteArray();
        final int rot = (camBase + camTurn * 90) % 360;
        camBusy = true;
        io.execute(new Runnable() { public void run() {
            Link l = link;
            try { if (l != null) l.send(msg("cam_frame", "rot", rot), jpeg); }
            catch (IOException e) { l.close(); }
            finally { camBusy = false; }
        } });
    }

    void turnCam() { camTurn = (camTurn + 1) % 4; }

    void stopCam(boolean tell) {
        boolean was = camOn;
        camOn = false;
        Cam2 c2 = cam2;
        cam2 = null;
        if (c2 != null) c2.close();
        Camera c = camera;
        camera = null;
        HandlerThread t = camThread;
        camThread = null;
        if (c != null) {
            try { c.setPreviewCallback(null); c.stopPreview(); } catch (Exception ignored) { }
            c.release();
        }
        if (t != null) t.quit();
        camBusy = false;
        if (was && tell) send(msg("cam_stop"));
        if (was) calm();
    }

    // ---------- handing out the computer app ----------
    final Installer share = new Installer(this);

    void saveInstaller() {
        files.execute(new Runnable() { public void run() {
            Uri uri = null;
            try {
                OutputStream out;
                if (Build.VERSION.SDK_INT >= 29) {
                    ContentValues v = new ContentValues();
                    v.put("_display_name", "Fylia-desktop.zip");
                    v.put("relative_path", "Download/Fylia");
                    uri = getContentResolver().insert(Uri.parse("content://media/external/downloads"), v);
                    out = getContentResolver().openOutputStream(uri);
                } else {
                    File dir = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "Fylia");
                    if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("no storage access");
                    out = new FileOutputStream(new File(dir, "Fylia-desktop.zip"));
                }
                try { share.write(out); } finally { out.close(); }
                toast("Saved to Downloads/Fylia");
            } catch (Exception e) {
                if (uri != null) getContentResolver().delete(uri, null, null);
                toast("Could not save. Allow storage in Setup.");
            }
        } });
    }

    // ---------- UI ----------
    void publish() {
        MainActivity.refresh();
        if (pcMedia != null && connected()) MainActivity.push(pcMedia);
        if (actions != null && connected()) MainActivity.push(actions);
        if (stats != null && connected()) MainActivity.push(stats);
        if (lifeState != null && connected()) MainActivity.push(lifeState);
        if (headphonesState != null && connected()) MainActivity.push(headphonesState);
    }

    boolean canSilence() { return well.canSilence(); }

    private final Runnable btReport = new Runnable() { public void run() {
        io.execute(new Runnable() { public void run() { if (connected()) send(well.btState()); } });
    } };
    /** Tells the computer which Bluetooth audio devices this phone knows and has connected (after a short delay, once). */
    void reportBluetooth(long delayMs) {
        main.removeCallbacks(btReport);
        main.postDelayed(btReport, delayMs);
    }
    private final BroadcastReceiver btWatch = new BroadcastReceiver() {
        @Override public void onReceive(Context c, Intent i) { reportBluetooth(1500); }
    };

    boolean mirroring() { return projection != null; }
}
