package com.benzene.fylia;

import android.app.NotificationManager;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothProfile;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Two small things the computer can ask of the phone: be quiet while you focus, and take over the headphones.
 * Android has no public call to connect an already-paired Bluetooth device, so that part uses the hidden
 * connect()/disconnect() methods and reports honestly when the system refuses.
 */
class Wellbeing {
    private final Context context;
    private final SharedPreferences prefs;

    Wellbeing(Context c, SharedPreferences p) { context = c; prefs = p; }

    boolean canSilence() {
        if (Build.VERSION.SDK_INT < 23) return false;
        return ((NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE)).isNotificationPolicyAccessGranted();
    }

    /** Alarms-only while focusing; puts back whatever mode you had before. Returns false without permission. */
    boolean silence(boolean on) {
        if (!canSilence()) return false;
        NotificationManager n = (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
        if (on) {
            if (!prefs.contains("dndBefore")) prefs.edit().putInt("dndBefore", n.getCurrentInterruptionFilter()).apply();
            n.setInterruptionFilter(NotificationManager.INTERRUPTION_FILTER_ALARMS);
        } else if (prefs.contains("dndBefore")) {
            int before = prefs.getInt("dndBefore", NotificationManager.INTERRUPTION_FILTER_ALL);
            prefs.edit().remove("dndBefore").apply();
            n.setInterruptionFilter(before == NotificationManager.INTERRUPTION_FILTER_UNKNOWN ? NotificationManager.INTERRUPTION_FILTER_ALL : before);
        }
        return true;
    }

    /** Connects (or disconnects) the headphones with this address. Returns null on success, otherwise a plain sentence. */
    String headphones(final String mac, final boolean connect) {
        BluetoothAdapter a = BluetoothAdapter.getDefaultAdapter();
        if (a == null || !a.isEnabled()) return "Turn Bluetooth on to take over the headphones.";
        if (mac == null || !BluetoothAdapter.checkBluetoothAddress(mac)) return "The computer sent an unknown headphone address.";
        final BluetoothDevice d = a.getRemoteDevice(mac);
        final String[] problem = {"Android would not let Fylia connect the headphones. Tap them in Bluetooth settings."};
        final boolean[] done = {false};
        // HEADSET (1) carries calls, A2DP (2) carries music: handle both.
        for (final int profile : new int[]{BluetoothProfile.HEADSET, BluetoothProfile.A2DP}) {
            final Object lock = new Object();
            final boolean[] answered = {false};
            boolean asked = a.getProfileProxy(context, new BluetoothProfile.ServiceListener() {
                public void onServiceConnected(int p, BluetoothProfile proxy) {
                    try {
                        Method m = proxy.getClass().getMethod(connect ? "connect" : "disconnect", BluetoothDevice.class);
                        m.setAccessible(true);
                        Object r = m.invoke(proxy, d);
                        if (!(r instanceof Boolean) || (Boolean) r) { synchronized (done) { done[0] = true; } }
                    } catch (Throwable t) {
                        // hidden API blocked on this Android version: leave the default message
                    } finally {
                        try { BluetoothAdapter.getDefaultAdapter().closeProfileProxy(p, proxy); } catch (Throwable ignored) { }
                        synchronized (lock) { answered[0] = true; lock.notifyAll(); }
                    }
                }
                public void onServiceDisconnected(int p) { }
            }, profile);
            if (!asked) continue;
            synchronized (lock) {
                long end = System.currentTimeMillis() + 4000;
                while (!answered[0] && System.currentTimeMillis() < end) {
                    try { lock.wait(300); } catch (InterruptedException e) { break; }
                }
            }
        }
        synchronized (done) { return done[0] ? null : problem[0]; }
    }

    /** Which Bluetooth audio devices this phone knows, and which are connected right now. Blocks up to a few seconds. */
    JSONObject btState() {
        JSONObject out = new JSONObject();
        try {
            BluetoothAdapter a = BluetoothAdapter.getDefaultAdapter();
            out.put("t", "bt_state");
            out.put("on", a != null && a.isEnabled());
            JSONArray list = new JSONArray();
            out.put("devices", list);
            if (a == null || !a.isEnabled()) return out;
            final Set<String> live = new HashSet<String>();
            for (final int profile : new int[]{BluetoothProfile.HEADSET, BluetoothProfile.A2DP}) {
                final Object lock = new Object();
                final boolean[] answered = {false};
                boolean asked = a.getProfileProxy(context, new BluetoothProfile.ServiceListener() {
                    public void onServiceConnected(int p, BluetoothProfile proxy) {
                        try {
                            for (BluetoothDevice d : proxy.getConnectedDevices()) synchronized (live) { live.add(d.getAddress().toUpperCase()); }
                        } catch (Throwable ignored) { }
                        finally {
                            try { BluetoothAdapter.getDefaultAdapter().closeProfileProxy(p, proxy); } catch (Throwable ignored) { }
                            synchronized (lock) { answered[0] = true; lock.notifyAll(); }
                        }
                    }
                    public void onServiceDisconnected(int p) { }
                }, profile);
                if (!asked) continue;
                synchronized (lock) {
                    long end = System.currentTimeMillis() + 2500;
                    while (!answered[0] && System.currentTimeMillis() < end) {
                        try { lock.wait(250); } catch (InterruptedException e) { break; }
                    }
                }
            }
            for (BluetoothDevice d : a.getBondedDevices()) {
                boolean audio = d.getBluetoothClass() != null && d.getBluetoothClass().getMajorDeviceClass() == android.bluetooth.BluetoothClass.Device.Major.AUDIO_VIDEO;
                if (!audio) continue;
                JSONObject o = new JSONObject();
                String mac = d.getAddress().toUpperCase();
                o.put("mac", mac);
                o.put("name", d.getName() == null ? mac : d.getName());
                synchronized (live) { o.put("connected", live.contains(mac)); }
                list.put(o);
            }
        } catch (Throwable ignored) { }
        return out;
    }
}
