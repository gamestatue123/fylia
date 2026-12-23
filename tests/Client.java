import com.benzene.fylia.Link;
import org.json.JSONObject;
import java.security.MessageDigest;

/** Stands in for the phone, using the same Link class that ships in the APK. */
public class Client {
    static void check(boolean ok, String what) {
        System.out.println((ok ? "PASS " : "FAIL ") + what);
        System.out.flush();
        if (!ok) System.exit(1);
    }
    static JSONObject m(String t, Object... kv) throws Exception {
        JSONObject o = new JSONObject().put("t", t);
        for (int i = 0; i < kv.length; i += 2) o.put((String) kv[i], kv[i + 1]);
        return o;
    }
    public static void main(String[] a) throws Exception {
        int port = Integer.parseInt(a[0]);
        String code = a[1];
        try { Link.connect("127.0.0.1", port, "phone1", "Test Phone", "AAAAAAAAAAAA", null); check(false, "wrong code"); }
        catch (Link.Denied e) { check(true, "wrong pairing code is refused"); }
        Link p = Link.connect("127.0.0.1", port, "phone1", "Test Phone", Link.cleanCode(code), null);
        check(p.key.length() == 64, "pairing with the right code");
        p.close();
        try { Link.connect("127.0.0.1", port, "evil", "x", Link.cleanCode(code), null); check(false, "reuse"); }
        catch (Link.Denied e) { check(true, "pairing code cannot be used twice"); }
        try { Link.connect("127.0.0.1", port, "phone1", "x", p.key, "00"); check(false, "pin"); }
        catch (Exception e) { check(true, "wrong certificate pin is refused"); }
        try { Link.connect("127.0.0.1", port, "phone1", "x", "bad", p.fingerprint); check(false, "key"); }
        catch (Link.Denied e) { check(true, "wrong device key is refused"); }

        final Link l = Link.connect("127.0.0.1", port, "phone1", "Test Phone", p.key, p.fingerprint);
        check(true, "reconnect with pinned certificate and key");
        l.send(m("battery", "level", 77, "charging", true), null);
        l.send(m("notif", "key", "k1", "app", "Messages", "title", "Asha", "text", "Dinner at 8? <img src=x onerror=alert(1)>", "can_reply", true), null);
        l.send(m("media", "title", "Night Drive", "artist", "Test Artist", "playing", true), null);
        l.send(m("clip", "text", "from the phone ✓"), null);
        l.send(m("pointer", "dx", 25, "dy", 10), null);

        // 24 MB upload while the computer sends at the same time (full duplex stress)
        final byte[] chunk = new byte[196608];
        for (int i = 0; i < chunk.length; i++) chunk[i] = (byte) (i * 31);
        Thread up = new Thread() { public void run() {
            try {
                l.send(m("file_start", "xid", "u1", "name", "../../.evil/up.bin", "size", 128L * chunk.length), null);
                for (int i = 0; i < 128; i++) l.send(m("file_chunk", "xid", "u1"), chunk);
                l.send(m("file_end", "xid", "u1", "ok", true), null);
                l.send(m("screen_req", "on", true), null);
            } catch (Exception e) { throw new RuntimeException(e); }
        } };
        up.start();
        System.out.println("READY");
        System.out.flush();
        MessageDigest sha = MessageDigest.getInstance("SHA-256");
        long got = 0; int frames = 0; boolean clip = false, done = false, dismissed = false;
        while (!(done && frames >= 3 && clip && dismissed)) {
            Link.Frame f = l.read();
            String t = f.head.getString("t");
            if (t.equals("file_chunk")) { sha.update(f.body); got += f.body.length; }
            else if (t.equals("file_end")) done = f.head.getBoolean("ok");
            else if (t.equals("clip")) clip |= f.head.getString("text").equals("from the computer");
            else if (t.equals("notif_dismiss")) dismissed = true;
            else if (t.equals("screen_frame")) {
                if ((f.body[0] & 0xff) == 0xff && (f.body[1] & 0xff) == 0xd8) frames++;
                l.send(m("screen_ack"), null);
                if (frames == 3) l.send(m("screen_req", "on", false), null);
            }
        }
        up.join();
        System.out.println("GOT " + got + " " + Link.hex(sha.digest()));
        check(true, "received clipboard, file, dismiss and screen frames");
        Thread.sleep(2500);
        l.close();
    }
}
