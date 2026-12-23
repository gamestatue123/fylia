package com.benzene.fylia;

import android.app.Notification;
import android.app.PendingIntent;
import android.app.RemoteInput;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.drawable.Drawable;
import android.os.Bundle;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;
import java.io.ByteArrayOutputStream;

public class NotifService extends NotificationListenerService {
    static volatile NotifService instance;

    @Override public void onListenerConnected() { instance = this; }
    @Override public void onDestroy() { instance = null; super.onDestroy(); }

    private static boolean skip(StatusBarNotification s, String own) {
        int flags = s.getNotification().flags;
        return s.getPackageName().equals(own) || s.isOngoing() || (flags & Notification.FLAG_GROUP_SUMMARY) != 0;
    }

    @Override public void onNotificationPosted(StatusBarNotification s) {
        MainService m = MainService.instance;
        if (m == null || !m.connected() || skip(s, getPackageName())) return;
        Bundle e = s.getNotification().extras;
        CharSequence title = e.getCharSequence(Notification.EXTRA_TITLE);
        CharSequence text = e.getCharSequence(Notification.EXTRA_BIG_TEXT);
        if (text == null) text = e.getCharSequence(Notification.EXTRA_TEXT);
        if (title == null && text == null) return;
        String app = s.getPackageName();
        byte[] icon = null;
        try {
            app = String.valueOf(getPackageManager().getApplicationLabel(getPackageManager().getApplicationInfo(app, 0)));
            Drawable d = getPackageManager().getApplicationIcon(s.getPackageName());
            Bitmap b = Bitmap.createBitmap(48, 48, Bitmap.Config.ARGB_8888);
            d.setBounds(0, 0, 48, 48);
            d.draw(new Canvas(b));
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            b.compress(Bitmap.CompressFormat.PNG, 100, out);
            icon = out.toByteArray();
        } catch (Exception ignored) { }
        m.send(MainService.msg("notif", "key", s.getKey(), "app", app, "title", title == null ? "" : title.toString(),
                "text", text == null ? "" : text.toString(), "can_reply", replyAction(s.getNotification()) != null), icon);
    }

    @Override public void onNotificationRemoved(StatusBarNotification s) {
        MainService m = MainService.instance;
        if (m != null) m.send(MainService.msg("notif_gone", "key", s.getKey()));
    }

    private static Notification.Action replyAction(Notification n) {
        if (n.actions == null) return null;
        for (Notification.Action a : n.actions)
            if (a.getRemoteInputs() != null && a.getRemoteInputs().length > 0) return a;
        return null;
    }

    void dismiss(String key) { cancelNotification(key); }

    boolean reply(String key, String text) {
        try {
            for (StatusBarNotification s : getActiveNotifications()) {
                if (!s.getKey().equals(key)) continue;
                Notification.Action a = replyAction(s.getNotification());
                if (a == null) return false;
                Intent i = new Intent();
                Bundle results = new Bundle();
                for (RemoteInput r : a.getRemoteInputs()) results.putCharSequence(r.getResultKey(), text);
                RemoteInput.addResultsToIntent(a.getRemoteInputs(), i, results);
                a.actionIntent.send(this, 0, i);
                return true;
            }
        } catch (PendingIntent.CanceledException ignored) {
        } catch (SecurityException ignored) { }
        return false;
    }
}
