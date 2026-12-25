package com.benzene.fylia;

import android.content.Context;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;

/** Plays the computer's sound on this phone (and so on whatever headphones the phone is connected to). */
final class AudioOut {
    private final AudioManager am;
    private final ArrayBlockingQueue<byte[]> queue = new ArrayBlockingQueue<byte[]>(7);    // 140 ms at most: older sound is dropped so the delay never grows
    private Thread worker;
    private volatile boolean running;
    private volatile long lastWrite;
    /** True while this class is actually sending sound out. */
    boolean playing() { return running && android.os.SystemClock.elapsedRealtime() - lastWrite < 600; }
    private volatile boolean duck;
    volatile int focusGain = AudioManager.AUDIOFOCUS_GAIN;
    private int rate, channels;
    private final AudioManager.OnAudioFocusChangeListener focus = new AudioManager.OnAudioFocusChangeListener() {
        @Override public void onAudioFocusChange(int change) {
            duck = false;   // the user chose computer first: never go quiet because a phone app asked for focus
        }
    };

    AudioOut(Context c) { am = (AudioManager) c.getSystemService(Context.AUDIO_SERVICE); }

    /** priorityComputer: take audio focus, so phone music pauses while the computer's sound plays. */
    synchronized void write(byte[] pcm, int sampleRate, int ch, boolean priorityComputer) {
        if (pcm == null || pcm.length == 0) return;
        if (!running || sampleRate != rate || ch != channels) start(sampleRate, ch, priorityComputer);
        if (!queue.offer(pcm)) { queue.poll(); queue.offer(pcm); }   // behind: drop the oldest, keep the delay small
    }

    private void start(int sampleRate, int ch, boolean priorityComputer) {
        stop();
        rate = sampleRate; channels = ch; running = true; duck = false;
        if (priorityComputer) am.requestAudioFocus(focus, AudioManager.STREAM_MUSIC, focusGain);
        worker = new Thread(new Runnable() { public void run() { loop(); } }, "fylia-audio");
        worker.setDaemon(true);
        worker.start();
    }

    private void loop() {
        int cfg = channels == 1 ? AudioFormat.CHANNEL_OUT_MONO : AudioFormat.CHANNEL_OUT_STEREO;
        int min = AudioTrack.getMinBufferSize(rate, cfg, AudioFormat.ENCODING_PCM_16BIT);
        int buf = Math.max(min, rate * channels * 2 / 25);   // about 40 ms of cushion
        AudioTrack t;
        try {
            AudioTrack.Builder b = new AudioTrack.Builder()
                    .setAudioAttributes(new android.media.AudioAttributes.Builder()
                            .setUsage(android.media.AudioAttributes.USAGE_MEDIA)
                            .setContentType(android.media.AudioAttributes.CONTENT_TYPE_MUSIC).build())
                    .setAudioFormat(new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                            .setSampleRate(rate).setChannelMask(cfg).build())
                    .setBufferSizeInBytes(buf).setTransferMode(AudioTrack.MODE_STREAM);
            try {   // Android 8+: ask for the fast path; older versions simply ignore this
                b.getClass().getMethod("setPerformanceMode", int.class).invoke(b, 1);
            } catch (Exception ignored) { }
            t = b.build();
        } catch (Exception e) {
            t = new AudioTrack(AudioManager.STREAM_MUSIC, rate, cfg, AudioFormat.ENCODING_PCM_16BIT, buf, AudioTrack.MODE_STREAM);
        }
        try {
            t.play();
            int idle = 0;
            while (running) {
                byte[] b = queue.poll(250, TimeUnit.MILLISECONDS);
                if (b == null) { if (++idle > 6) break; continue; }   // one and a half seconds of nothing: the computer stopped
                idle = 0;
                if (!duck) { t.write(b, 0, b.length); lastWrite = android.os.SystemClock.elapsedRealtime(); }
            }
        } catch (Exception ignored) {
        } finally {
            try { t.stop(); } catch (Exception ignored) { }
            t.release();
            running = false;
            am.abandonAudioFocus(focus);
        }
    }

    synchronized void stop() {
        running = false;
        queue.clear();
        if (worker != null) { try { worker.join(400); } catch (InterruptedException ignored) { } worker = null; }
    }
}
