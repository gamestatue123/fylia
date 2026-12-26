package com.benzene.fylia;

import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageInstaller;
import android.net.ConnectivityManager;
import android.util.Base64;
import org.json.JSONObject;
import java.io.*;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.KeyFactory;
import java.security.MessageDigest;
import java.security.Signature;
import java.security.spec.X509EncodedKeySpec;

/** Looks for a newer Fylia, checks it was signed by us, downloads it on the allowed network and hands it to Android to install.
 *  Android always asks the person to confirm the install; nothing is installed silently. */
class Updater {
    static final String BASE = "https://raw.githubusercontent.com/gamestatue123/fylia-releases/main/";
    private static final String PUB = "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE3BlYw/GHsU8m3utGQuTPiZA708MJ1GjhEhM2wKuRGjY1WLV6fKcGvGpngcj8wXOE99GPqpl44amNxYu+D/ybJA==";
    private static final String ACTION = "com.benzene.fylia.INSTALL_RESULT";
    static final long EVERY = 12L * 3600 * 1000;

    private final Context ctx;
    private final SharedPreferences prefs;
    private volatile JSONObject info;          // newest release, only when newer than this app
    private volatile File ready;               // downloaded and verified file
    private volatile String error = "", busy = "";
    private volatile long checked;
    private boolean registered;

    Updater(Context c, SharedPreferences p) { ctx = c; prefs = p; }

    /** off, wifi (only on a network that is not metered), any */
    String mode() { return prefs.getString("updMode", "wifi"); }
    void setMode(String m) {
        if (!m.equals("off") && !m.equals("wifi") && !m.equals("any")) m = "wifi";
        prefs.edit().putString("updMode", m).apply();
        push();
    }

    private int current() {
        try { return ctx.getPackageManager().getPackageInfo(ctx.getPackageName(), 0).versionCode; } catch (Exception e) { return 0; }
    }
    private boolean metered() {
        try { return ((ConnectivityManager) ctx.getSystemService(Context.CONNECTIVITY_SERVICE)).isActiveNetworkMetered(); } catch (Exception e) { return true; }
    }
    private boolean allowed(boolean userAsked) {
        if (userAsked) return true;
        String m = mode();
        return m.equals("any") || (m.equals("wifi") && !metered());
    }

    JSONObject snapshot() {
        JSONObject o = new JSONObject();
        try {
            JSONObject i = info;
            o.put("t", "upd").put("mode", mode()).put("busy", busy).put("error", error).put("ready", ready != null).put("checked", checked / 1000);
            if (i != null) o.put("version", i.optString("version")).put("notes", i.optString("notes"))
                    .put("size", i.optJSONObject("apk") == null ? 0 : i.getJSONObject("apk").optLong("size"));
        } catch (Exception e) { }
        return o;
    }
    void push() { MainActivity.push(snapshot()); }

    private static byte[] get(String name, int limit) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(BASE + name).openConnection();
        c.setConnectTimeout(15000); c.setReadTimeout(30000);
        c.setRequestProperty("User-Agent", "Fylia-Android");
        if (c.getResponseCode() != 200) throw new IOException("server said " + c.getResponseCode());
        InputStream in = c.getInputStream();
        try {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] b = new byte[16384];
            for (int n; (n = in.read(b)) != -1; ) {
                out.write(b, 0, n);
                if (out.size() > limit) throw new IOException("file too large");
            }
            return out.toByteArray();
        } finally { in.close(); }
    }

    private static boolean verify(byte[] body, byte[] sig) {
        try {
            Signature s = Signature.getInstance("SHA256withECDSA");
            s.initVerify(KeyFactory.getInstance("EC").generatePublic(new X509EncodedKeySpec(Base64.decode(PUB, Base64.DEFAULT))));
            s.update(body);
            return s.verify(sig);
        } catch (Exception e) { return false; }
    }
    private static String hex(byte[] d) {
        StringBuilder sb = new StringBuilder();
        for (byte x : d) sb.append(String.format("%02x", x));
        return sb.toString();
    }

    /** Runs in the background. userAsked lets a tap on "Check now" use any network. */
    void check(final boolean userAsked) {
        if (!userAsked && mode().equals("off")) return;
        if (!allowed(userAsked)) return;
        new Thread(new Runnable() { public void run() { doCheck(userAsked); } }, "fylia-update").start();
    }

    private synchronized void doCheck(boolean userAsked) {
        if (busy.length() > 0) return;
        busy = "checking"; error = ""; push();
        try {
            byte[] body = get("latest.json", 20000), sig = get("latest.json.sig", 200);
            if (!verify(body, sig)) throw new IOException("the update list is not signed by Fylia, ignored");
            JSONObject m = new JSONObject(new String(body, "UTF-8"));
            checked = System.currentTimeMillis();
            if (m.optInt("code") > current()) {
                info = m;
                if (ready == null && allowed(userAsked) && (userAsked ? false : true)) download();
            } else { info = null; ready = null; }
        } catch (Exception e) {
            error = "Could not check: " + (e.getMessage() == null ? "no connection" : e.getMessage());
        } finally { busy = ""; push(); }
    }

    private void download() throws Exception {
        JSONObject a = info.getJSONObject("apk");
        String name = new File(a.getString("file")).getName();
        if (!name.endsWith(".apk")) throw new IOException("release has no phone file");
        File dir = new File(ctx.getCacheDir(), "updates");
        dir.mkdirs();
        File dest = new File(dir, name);
        if (!dest.isFile() || !hex(digest(dest)).equals(a.getString("sha256"))) {
            busy = "downloading"; push();
            byte[] data = get(name, 150_000_000);
            if (!hex(MessageDigest.getInstance("SHA-256").digest(data)).equals(a.getString("sha256")))
                throw new IOException("the downloaded file did not match its checksum");
            File tmp = new File(dir, name + ".part");
            FileOutputStream o = new FileOutputStream(tmp);
            try { o.write(data); } finally { o.close(); }
            if (!tmp.renameTo(dest)) throw new IOException("could not save the file");
        }
        ready = dest;
    }
    private static byte[] digest(File f) throws Exception {
        MessageDigest d = MessageDigest.getInstance("SHA-256");
        InputStream in = new FileInputStream(f);
        try { byte[] b = new byte[16384]; for (int n; (n = in.read(b)) != -1; ) d.update(b, 0, n); } finally { in.close(); }
        return d.digest();
    }

    /** The Install button: downloads first if needed (any network, the person asked), then asks Android to install. */
    void installNow() {
        new Thread(new Runnable() { public void run() {
            synchronized (Updater.this) {
                try {
                    if (info == null) throw new IOException("no update found");
                    error = ""; if (ready == null) download();
                    busy = "installing"; push();
                    commit(ready);
                } catch (Exception e) { error = "Install failed: " + (e.getMessage() == null ? "unknown" : e.getMessage()); }
                finally { busy = ""; push(); }
            }
        } }, "fylia-install").start();
    }

    private void commit(File apk) throws Exception {
        if (!registered) {
            ctx.getApplicationContext().registerReceiver(new BroadcastReceiver() {
                public void onReceive(Context c, Intent i) {
                    int st = i.getIntExtra(PackageInstaller.EXTRA_STATUS, -1);
                    if (st == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                        Intent go = (Intent) i.getParcelableExtra(Intent.EXTRA_INTENT);
                        if (go != null) c.startActivity(go.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                    } else if (st != PackageInstaller.STATUS_SUCCESS) {
                        error = "Install did not finish: " + i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
                        push();
                    }
                }
            }, new IntentFilter(ACTION));
            registered = true;
        }
        PackageInstaller pi = ctx.getPackageManager().getPackageInstaller();
        int id = pi.createSession(new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL));
        PackageInstaller.Session s = pi.openSession(id);
        try {
            OutputStream out = s.openWrite("fylia", 0, apk.length());
            InputStream in = new FileInputStream(apk);
            try { byte[] b = new byte[16384]; for (int n; (n = in.read(b)) != -1; ) out.write(b, 0, n); s.fsync(out); }
            finally { in.close(); out.close(); }
            PendingIntent p = PendingIntent.getBroadcast(ctx, id, new Intent(ACTION).setPackage(ctx.getPackageName()),
                    PendingIntent.FLAG_UPDATE_CURRENT | 0x02000000);
            s.commit(p.getIntentSender());
        } finally { s.close(); }
    }
}
