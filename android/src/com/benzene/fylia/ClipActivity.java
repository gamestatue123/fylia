package com.benzene.fylia;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;

/** Android only lets the focused app read the clipboard, so this invisible screen takes focus for a moment. */
public class ClipActivity extends Activity {
    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused) return;
        ClipData d = ((ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).getPrimaryClip();
        CharSequence s = d == null || d.getItemCount() == 0 ? null : d.getItemAt(0).coerceToText(this);
        MainService m = MainService.instance;
        if (m == null) MainService.start(this);
        else if (s != null) m.sendClip(s.toString(), true);
        finish();
    }
}
