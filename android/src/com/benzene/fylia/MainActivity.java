package com.benzene.fylia;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.*;
import android.content.pm.PackageManager;
import android.media.projection.MediaProjectionManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;
import org.json.JSONObject;
import java.util.ArrayList;
import java.util.List;

public class MainActivity extends Activity {
    private static final String SITE = "https://benzenedev.vercel.app";
    private static volatile MainActivity shown;
    private java.io.File photoFile;
    private WebView web;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        web.setBackgroundColor(0xff050506);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);   // without this the app forgets every setting when it closes
        web.getSettings().setAllowFileAccess(false);  // assets still load
        web.setWebChromeClient(new WebChromeClient());  // without it confirm() is silently false
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, String url) {
                if (url.startsWith(SITE)) openSite();
                return true;  // the bridge must never be exposed to a remote page
            }
            @Override public void onPageFinished(WebView v, String url) { refresh(); }
        });
        web.addJavascriptInterface(new Bridge(), "Native");
        setContentView(web);
        web.loadUrl("file:///android_asset/index.html");
        MainService.start(this);
        handle(getIntent());
    }

    @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); handle(i); }

    @Override protected void onResume() {
        super.onResume();
        shown = this;
        refresh();
        if (MainService.instance != null) MainService.instance.publish();
    }

    @Override protected void onPause() {
        super.onPause();
        shown = null;
        immersive(false);
        if (MainService.instance != null) MainService.instance.send(MainService.msg("screen_req", "on", false));
        web.evaluateJavascript("window.paused&&paused()", null);
    }

    static boolean visible() { return shown != null; }

    static void push(final JSONObject event) {
        final MainActivity a = shown;
        if (a == null) return;
        a.runOnUiThread(new Runnable() { public void run() {
            a.web.evaluateJavascript("window.fylia&&fylia(" + event.toString().replace(" ", "").replace(" ", "") + ")", null);
        } });
    }

    static void refresh() {
        MainActivity a = shown;
        if (a == null) return;
        MainService s = MainService.instance;
        SharedPreferences p = MainService.prefs(a);
        String listeners = Settings.Secure.getString(a.getContentResolver(), "enabled_notification_listeners");
        push(MainService.msg("state", "paired", p.contains("fp"), "connected", s != null && s.connected(),
                "host", p.getString("hostName", ""), "address", p.getString("host", ""),
                "ver", s == null ? "" : s.version(), "hostVer", p.getString("hostVer", ""),
                "mirroring", s != null && s.mirroring(), "serving", s == null ? "" : s.share.url(),
                "notifications", listeners != null && listeners.contains(a.getPackageName() + "/"),
                "sms", a.granted("android.permission.SEND_SMS"), "calls", a.granted("android.permission.READ_PHONE_STATE"),
                "mic", s != null && s.micOn(), "cam", s != null && s.camOn(), "front", s != null && s.camFront(),
                "dnd", s != null && s.canSilence(), "loc", a.granted("android.permission.ACCESS_FINE_LOCATION"), "micPerm", a.granted("android.permission.RECORD_AUDIO"), "camPerm", a.granted("android.permission.CAMERA")));
    }

    private boolean granted(String p) { return checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED; }

    private void handle(Intent i) {
        if (i == null) return;
        Uri u = i.getData();
        if (u != null && "fylia".equals(u.getScheme())) {
            final String host = u.getQueryParameter("h"), code = u.getQueryParameter("c"), port = u.getQueryParameter("p");
            i.setData(null);
            if (host == null || code == null || port == null || !port.matches("\\d{1,5}")) return;
            new AlertDialog.Builder(this).setTitle("Pair with this computer?")
                    .setMessage(host + "\n\nIt will be able to see notifications and send messages. Only continue if the code is on your own screen.")
                    .setPositiveButton("Pair", new DialogInterface.OnClickListener() {
                        public void onClick(DialogInterface d, int w) { pair(host, Integer.parseInt(port), code); }
                    }).setNegativeButton("Cancel", null).show();
        }
        String perm = i.getStringExtra("perm");
        if (perm != null) {
            i.removeExtra("perm");
            boolean mic = perm.equals("mic");
            requestPermissions(new String[]{mic ? "android.permission.RECORD_AUDIO" : "android.permission.CAMERA"}, mic ? 4 : 5);
        }
        if (i.getBooleanExtra("mirror", false)) {
            i.removeExtra("mirror");
            askMirror();
        }
    }

    private void pair(String host, int port, String code) {
        if (MainService.instance != null) MainService.instance.pair(host, port, code);
    }

    private void askMirror() {
        MediaProjectionManager m = (MediaProjectionManager) getSystemService(MEDIA_PROJECTION_SERVICE);
        startActivityForResult(m.createScreenCaptureIntent(), 1);
    }

    /** Hides the status and navigation bars so the shared screen can fill the phone. */
    private void immersive(boolean on) {
        if (on) getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else {
            getWindow().clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
        }
        getWindow().getDecorView().setSystemUiVisibility(on
                ? View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                  | View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                : View.SYSTEM_UI_FLAG_VISIBLE);
    }

    private void toast(String m) { Toast.makeText(this, m, Toast.LENGTH_SHORT).show(); }
    private void openSite() { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(SITE))); }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        MainService s = MainService.instance;
        if (s == null || result != RESULT_OK) return;
        if (request == 3 && photoFile != null && photoFile.length() > 0) {
            List<Uri> one = new ArrayList<Uri>(); one.add(Uri.fromFile(photoFile)); s.sendUris(this, one); return;
        }
        if (data == null) return;
        if (request == 1) s.startMirror(result, data);
        if (request == 2) {
            List<Uri> uris = new ArrayList<Uri>();
            ClipData c = data.getClipData();
            if (c != null) for (int n = 0; n < c.getItemCount(); n++) uris.add(c.getItemAt(n).getUri());
            else if (data.getData() != null) uris.add(data.getData());
            s.sendUris(this, uris);
        }
    }

    @Override public void onRequestPermissionsResult(int r, String[] p, int[] g) {
        MainService s = MainService.instance;
        if (s != null) s.listenForCalls();
        if (s != null && g.length > 0 && g[0] == PackageManager.PERMISSION_GRANTED) {
            if (r == 4) s.startMic();
            if (r == 5) s.startCam(s.camFront());
        }
        refresh();
    }

    private void command(JSONObject c) throws Exception {
        String t = c.getString("t");
        MainService s = MainService.instance;
        if (s == null) { MainService.start(this); return; }
        if (t.equals("pair")) {
            String[] at = c.getString("address").trim().split(":");
            pair(at[0], at.length > 1 ? Integer.parseInt(at[1]) : 47801, c.getString("code"));
        } else if (t.equals("unpair")) s.unpair();
        else if (t.equals("refresh")) s.publish();
        else if (t.equals("serveDesktop")) {
            String url = s.share.start();
            push(MainService.msg("serve", "url", url == null ? "" : url));
            if (url == null) Toast.makeText(this, "Connect this phone to Wi-Fi first", Toast.LENGTH_SHORT).show();
        } else if (t.equals("stopServe")) {
            s.share.stop();
            push(MainService.msg("serve", "url", ""));
        } else if (t.equals("saveDesktop")) s.saveInstaller();
        else if (t.equals("send")) s.send(c.getJSONObject("msg"));
        else if (t.equals("clipboard")) {
            ClipData d = ((ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).getPrimaryClip();
            CharSequence text = d == null || d.getItemCount() == 0 ? null : d.getItemAt(0).coerceToText(this);
            if (text != null) s.sendClip(text.toString(), true);
        } else if (t.equals("files")) {
            startActivityForResult(new Intent(Intent.ACTION_GET_CONTENT).setType("*/*")
                    .addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true), 2);
        } else if (t.equals("photo")) {
            try {
                android.os.StrictMode.setVmPolicy(new android.os.StrictMode.VmPolicy.Builder().build());   // the camera app writes to a plain file path
                java.io.File dir = getExternalCacheDir() != null ? getExternalCacheDir() : getCacheDir();
                photoFile = new java.io.File(dir, "Photo-" + new java.text.SimpleDateFormat("yyyyMMdd-HHmmss", java.util.Locale.US).format(new java.util.Date()) + ".jpg");
                startActivityForResult(new Intent(android.provider.MediaStore.ACTION_IMAGE_CAPTURE)
                        .putExtra(android.provider.MediaStore.EXTRA_OUTPUT, Uri.fromFile(photoFile)), 3);
            } catch (Exception e) { toast("No camera app found"); }
        } else if (t.equals("hotspot")) {
            try { startActivity(new Intent().setClassName("com.android.settings", "com.android.settings.TetherSettings")); }
            catch (Exception e) { startActivity(new Intent(Settings.ACTION_WIRELESS_SETTINGS)); }
        } else if (t.equals("update")) {
            try { s.send(new JSONObject().put("t", "update_req")); } catch (Exception e) { toast("Not connected"); }
        } else if (t.equals("updMode")) s.updater.setMode(c.optString("mode", "wifi"));
        else if (t.equals("updCheck")) s.updater.check(true);
        else if (t.equals("updInstall")) s.updater.installNow();
        else if (t.equals("updState")) s.updater.push();
        else if (t.equals("grantLoc")) requestPermissions(new String[]{"android.permission.ACCESS_FINE_LOCATION"}, 6);
        else if (t.equals("mirrorStart")) askMirror();
        else if (t.equals("mirrorStop")) s.stopMirror(true);
        else if (t.equals("site")) openSite();
        else if (t.equals("grantNotifications")) startActivity(new Intent("android.settings.ACTION_NOTIFICATION_LISTENER_SETTINGS"));
        else if (t.equals("battery")) startActivity(new Intent("android.settings.IGNORE_BATTERY_OPTIMIZATION_SETTINGS"));
        else if (t.equals("appSettings")) startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.fromParts("package", getPackageName(), null)));
        else if (t.equals("grantDnd")) startActivity(new Intent(Settings.ACTION_NOTIFICATION_POLICY_ACCESS_SETTINGS));
        else if (t.equals("btSettings")) startActivity(new Intent(Settings.ACTION_BLUETOOTH_SETTINGS));
        else if (t.equals("grantSms")) requestPermissions(new String[]{"android.permission.SEND_SMS"}, 1);
        else if (t.equals("grantCalls")) requestPermissions(new String[]{"android.permission.READ_PHONE_STATE",
                "android.permission.READ_CALL_LOG", "android.permission.ANSWER_PHONE_CALLS"}, 2);
        else if (t.equals("micStart")) s.startMic();
        else if (t.equals("micStop")) s.stopMic(true);
        else if (t.equals("camStart")) s.startCam("front".equals(c.optString("facing")));
        else if (t.equals("camStop")) s.stopCam(true);
        else if (t.equals("camTurn")) s.turnCam();
        else if (t.equals("fullscreen")) immersive(c.optBoolean("on"));
        else if (t.equals("whilePc")) s.setWhilePc(c.optString("mode", "duck"));
        else if (t.equals("audioPriority")) s.setAudioMode(c.optString("mode", "phone"));
        else if (t.equals("orient")) setRequestedOrientation("landscape".equals(c.optString("mode"))
                ? android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                : android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
        else if (t.equals("grantFiles") && Build.VERSION.SDK_INT < 29)
            requestPermissions(new String[]{"android.permission.WRITE_EXTERNAL_STORAGE"}, 3);
    }

    private class Bridge {
        @JavascriptInterface public void call(final String json) {
            runOnUiThread(new Runnable() { public void run() {
                try { command(new JSONObject(json)); } catch (Exception ignored) { }
            } });
        }
    }
}
