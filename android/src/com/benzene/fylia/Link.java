package com.benzene.fylia;

import org.json.JSONException;
import org.json.JSONObject;
import java.io.*;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.security.*;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.*;

/** The encrypted link to the computer. Plain Java so it can be tested off-device. */
public class Link {
    public static class Frame {
        public final JSONObject head;
        public final byte[] body;
        Frame(JSONObject head, byte[] body) { this.head = head; this.body = body; }
    }
    public static class Denied extends IOException {
        Denied() { super("The computer refused this phone"); }
    }

    private SSLSocket socket;
    private DataInputStream in;
    private DataOutputStream out;
    public String fingerprint, key, hostName, hostVersion = "";
    /** This app's version, told to the computer on connect so both sides can show it. */
    public static String app = "";

    public static String hex(byte[] bytes) {
        StringBuilder s = new StringBuilder();
        for (byte b : bytes) s.append(String.format("%02x", b & 0xff));
        return s.toString();
    }

    static String mac(String secret, String side, String fp, String nonce) throws GeneralSecurityException, IOException {
        Mac m = Mac.getInstance("HmacSHA256");
        m.init(new SecretKeySpec(secret.getBytes("UTF-8"), "HmacSHA256"));
        return hex(m.doFinal((side + "|" + fp + "|" + nonce).getBytes("UTF-8")));
    }

    /** pinned == null means first pairing: trust comes from the code proof instead of the certificate. */
    public static Link connect(String host, int port, String id, String name, String secret, final String pinned)
            throws Exception {
        final Link link = new Link();
        TrustManager trust = new X509TrustManager() {
            public void checkClientTrusted(X509Certificate[] c, String a) throws CertificateException {
                throw new CertificateException();
            }
            public void checkServerTrusted(X509Certificate[] c, String a) throws CertificateException {
                try {
                    link.fingerprint = hex(MessageDigest.getInstance("SHA-256").digest(c[0].getEncoded()));
                } catch (NoSuchAlgorithmException e) {
                    throw new CertificateException(e);
                }
                if (pinned != null && !pinned.equals(link.fingerprint)) throw new CertificateException("Unknown computer");
            }
            public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
        };
        SSLContext ctx = SSLContext.getInstance("TLS");
        ctx.init(null, new TrustManager[]{trust}, null);
        Socket raw = new Socket();
        try {
            raw.connect(new InetSocketAddress(host, port), 5000);
            raw.setSoTimeout(10000);
            raw.setTcpNoDelay(true);    // send small packets at once: Nagle's delay made sound and taps feel laggy
            link.socket = (SSLSocket) ctx.getSocketFactory().createSocket(raw, host, port, true);
            link.socket.startHandshake();
            link.in = new DataInputStream(new BufferedInputStream(link.socket.getInputStream(), 65536));
            link.out = new DataOutputStream(new BufferedOutputStream(link.socket.getOutputStream(), 65536));
            byte[] random = new byte[24];
            new SecureRandom().nextBytes(random);
            String nonce = hex(random);
            JSONObject hello = new JSONObject();
            hello.put("t", "hello").put("mode", pinned == null ? "pair" : "auth").put("id", id).put("name", name)
                    .put("nonce", nonce).put("app", app).put("proof", mac(secret, "c", link.fingerprint, nonce));
            link.send(hello, null);
            JSONObject reply = link.read().head;
            if (!"welcome".equals(reply.optString("t"))) throw new Denied();
            if (!MessageDigest.isEqual(reply.optString("proof").getBytes("UTF-8"),
                    mac(secret, "s", link.fingerprint, nonce).getBytes("UTF-8")))
                throw new Denied();
            link.key = pinned == null ? reply.getString("key") : secret;
            link.hostName = reply.optString("name", "Computer");
            link.hostVersion = reply.optString("app", "");
            link.socket.setSoTimeout(40000);
            return link;
        } catch (Exception e) {
            try { raw.close(); } catch (IOException ignored) { }
            throw e;
        }
    }

    public synchronized void send(JSONObject head, byte[] body) throws IOException {
        send(head, body, body == null ? 0 : body.length);
    }

    public synchronized void send(JSONObject head, byte[] body, int length) throws IOException {
        byte[] h = head.toString().getBytes("UTF-8");
        out.writeInt(h.length);
        out.writeInt(length);
        out.write(h);
        if (length > 0) out.write(body, 0, length);
        out.flush();
    }

    public Frame read() throws IOException {
        int h = in.readInt(), b = in.readInt();
        if (h < 0 || h > 262144 || b < 0 || b > 4194304) throw new IOException("Frame too large");
        byte[] head = new byte[h], body = new byte[b];
        in.readFully(head);
        in.readFully(body);
        try {
            return new Frame(new JSONObject(new String(head, "UTF-8")), body);
        } catch (JSONException e) {
            throw new IOException(e.toString());
        }
    }

    public void close() {
        try { socket.close(); } catch (IOException ignored) { }
    }

    public static String cleanCode(String code) {
        return code.toUpperCase(java.util.Locale.US).replaceAll("[^A-Z0-9]", "");
    }
}
