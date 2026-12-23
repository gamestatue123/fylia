package com.benzene.fylia;

import android.content.Context;
import java.io.*;
import java.net.*;
import java.util.Collections;
import java.util.zip.*;

/** Hands the computer app to a computer: the bundled sources plus this very APK, as one zip. */
class Installer {
    private static final int PORT = 47803;
    private final Context context;
    private volatile ServerSocket server;
    private String url = "";

    Installer(Context c) { context = c; }

    void write(OutputStream to) throws IOException {
        ZipOutputStream out = new ZipOutputStream(new BufferedOutputStream(to));
        ZipInputStream in = new ZipInputStream(context.getAssets().open("desktop.zip"));
        try {
            for (ZipEntry e; (e = in.getNextEntry()) != null; ) {
                out.putNextEntry(new ZipEntry(e.getName()));
                copy(in, out);
                out.closeEntry();
            }
            out.putNextEntry(new ZipEntry("Fylia/Fylia.apk"));
            InputStream apk = new FileInputStream(context.getPackageCodePath());
            try { copy(apk, out); } finally { apk.close(); }
            out.closeEntry();
            out.finish();
            out.flush();
        } finally {
            in.close();
        }
    }

    private static void copy(InputStream in, OutputStream out) throws IOException {
        byte[] b = new byte[16384];
        for (int n; (n = in.read(b)) != -1; ) out.write(b, 0, n);
    }

    private static String localAddress() {
        String fallback = null;
        try {
            for (NetworkInterface n : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                for (InetAddress a : Collections.list(n.getInetAddresses())) {
                    if (!(a instanceof Inet4Address) || !a.isSiteLocalAddress()) continue;
                    if (n.getName().startsWith("wlan") || n.getName().startsWith("ap")) return a.getHostAddress();
                    fallback = a.getHostAddress();
                }
            }
        } catch (SocketException ignored) { }
        return fallback;
    }

    synchronized String url() { return url; }

    /** Returns the address to open on the computer, or null without a local network. Stops after 10 minutes. */
    synchronized String start() {
        if (server != null) return url;
        String ip = localAddress();
        if (ip == null) return null;
        try {
            server = new ServerSocket(PORT);
        } catch (IOException e) {
            return null;
        }
        final ServerSocket mine = server;
        final long until = System.currentTimeMillis() + 600000;
        new Thread(new Runnable() { public void run() {
            try {
                mine.setSoTimeout(1000);
                while (!mine.isClosed() && System.currentTimeMillis() < until) {
                    try { serve(mine.accept()); }
                    catch (SocketTimeoutException ignored) { }
                    catch (IOException e) { if (mine.isClosed()) break; }
                }
            } catch (SocketException ignored) {
            } finally {
                finish(mine);
            }
        } }, "fylia-share").start();
        url = "http://" + ip + ":" + PORT;
        return url;
    }

    private void serve(Socket s) throws IOException {
        try {
            s.setSoTimeout(5000);
            BufferedReader r = new BufferedReader(new InputStreamReader(s.getInputStream(), "US-ASCII"));
            String request = r.readLine();
            if (request == null || request.length() > 2000) return;
            String[] parts = request.split(" ");
            OutputStream out = s.getOutputStream();
            if (parts.length < 2 || !parts[0].equals("GET") || !(parts[1].equals("/") || parts[1].equals("/Fylia-desktop.zip"))) {
                out.write("HTTP/1.0 404 Not Found\r\n\r\n".getBytes("US-ASCII"));
                return;
            }
            out.write(("HTTP/1.0 200 OK\r\nContent-Type: application/zip\r\n"
                    + "Content-Disposition: attachment; filename=\"Fylia-desktop.zip\"\r\n\r\n").getBytes("US-ASCII"));
            write(out);
        } finally {
            s.close();
        }
    }

    private synchronized void finish(ServerSocket which) {
        try { which.close(); } catch (IOException ignored) { }
        if (server == which) {
            server = null;
            url = "";
        }
    }

    void stop() {
        ServerSocket s = server;
        if (s != null) finish(s);
    }
}
