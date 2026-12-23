package com.benzene.fylia;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.widget.Toast;
import java.util.ArrayList;
import java.util.List;

/** "Share to Fylia" from any app. */
public class ShareActivity extends Activity {
    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        Intent i = getIntent();
        MainService s = MainService.instance;
        if (s == null || !s.connected()) {
            MainService.start(this);
            Toast.makeText(this, "Fylia is not connected yet. Try again in a moment.", Toast.LENGTH_LONG).show();
        } else {
            List<Uri> uris = new ArrayList<Uri>();
            if (Intent.ACTION_SEND_MULTIPLE.equals(i.getAction())) {
                ArrayList<Uri> many = i.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
                if (many != null) uris.addAll(many);
            } else {
                Uri one = i.getParcelableExtra(Intent.EXTRA_STREAM);
                if (one != null) uris.add(one);
            }
            CharSequence text = i.getCharSequenceExtra(Intent.EXTRA_TEXT);
            if (!uris.isEmpty()) s.sendUris(this, uris);
            else if (text != null) {
                String t = text.toString().trim();
                if (t.matches("(?i)https?://\\S+")) {
                    s.send(MainService.msg("url", "url", t));
                    Toast.makeText(this, "Opening on your computer", Toast.LENGTH_SHORT).show();
                } else s.sendClip(t, true);
            }
        }
        finish();
    }
}
