package com.otome.lite;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.os.Build;
import android.os.IBinder;
import android.os.SystemClock;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * "Now playing" for the page's <audio> player: a media session (the card in the drop-down
 * panel, the pill at the top of the screen, the lock screen, earbud buttons) held by a
 * foreground service, which also keeps Android from closing the app while it plays in the
 * background. The audio itself stays in the WebView: the page reports what is playing
 * (update), and the buttons come back to the page as window.__media(action, arg).
 */
public class NowPlaying extends Service {
    private static final String TAG = "OtomeLite";
    private static final String CHANNEL = "now_playing";
    private static final int NOTE_ID = 1;
    private static final String ACT_PLAY = "play", ACT_PAUSE = "pause", ACT_PREV = "prev",
            ACT_NEXT = "next", ACT_CLOSE = "close";

    /** Where the buttons go: MainActivity hands the action on to the page. */
    public interface Controls { void send(String action, double arg); }

    static volatile Controls controls;
    private static volatile JSONObject now;          // the page's last report
    private static volatile NowPlaying running;

    private MediaSession session;
    private final ExecutorService loader = Executors.newSingleThreadExecutor();
    private String coverKey;                         // which covers the bitmap below came from
    private Bitmap coverArt;
    private boolean noisyListening;

    // ---------------------------------------------------------------- called from the page (any thread)

    /**
     * The page's state: {title, album, covers:[url...], playing, pos, dur, rate, prev, next}.
     * The service starts the first time something plays and then follows along.
     */
    static void update(Context ctx, JSONObject state) {
        now = state;
        NowPlaying s = running;
        if (s != null) {
            s.refresh();
        } else if (state.optBoolean("playing")) {
            Context app = ctx.getApplicationContext();
            try {
                app.startForegroundService(new Intent(app, NowPlaying.class));
            } catch (Exception e) {
                Log.w(TAG, "now playing service didn't start", e);
            }
        }
    }

    /** Nothing to show any more (the CD was removed, or the app is closing). */
    static void stop(Context ctx) {
        now = null;
        NowPlaying s = running;
        if (s != null) s.stopSelf();
    }

    // ---------------------------------------------------------------- the service

    @Override
    public void onCreate() {
        super.onCreate();
        running = this;
        NotificationManager nm = getSystemService(NotificationManager.class);
        NotificationChannel ch = new NotificationChannel(CHANNEL, "Now playing", NotificationManager.IMPORTANCE_LOW);
        ch.setDescription("What the player is playing, with play/pause and skip");
        ch.setShowBadge(false);
        nm.createNotificationChannel(ch);

        session = new MediaSession(this, "OtomeLite");
        session.setCallback(new MediaSession.Callback() {
            @Override public void onPlay() { send(ACT_PLAY, 0); }
            @Override public void onPause() { send(ACT_PAUSE, 0); }
            @Override public void onSkipToNext() { send(ACT_NEXT, 0); }
            @Override public void onSkipToPrevious() { send(ACT_PREV, 0); }
            @Override public void onSeekTo(long ms) { send("seek", ms / 1000.0); }
            @Override public void onStop() { send(ACT_PAUSE, 0); stopSelf(); }
            @Override public void onCustomAction(String action, android.os.Bundle extras) {
                if (ACT_CLOSE.equals(action)) { send(ACT_PAUSE, 0); stopSelf(); }
            }
        });
        session.setSessionActivity(openApp());
        session.setActive(true);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        // Promise kept first (Android allows a few seconds), then act on a notification button
        refresh();
        String a = intent == null ? null : intent.getAction();
        if (ACT_CLOSE.equals(a)) {
            send(ACT_PAUSE, 0);
            stopSelf();
        } else if (a != null) {
            send(a, 0);
        }
        return START_NOT_STICKY;      // the page is the player: without it there's nothing to restart
    }

    @Override
    public void onTaskRemoved(Intent rootIntent) {   // swiped out of recents: the WebView (and the audio) is gone
        stopSelf();
    }

    @Override
    public void onDestroy() {
        running = null;
        listenForNoisy(false);
        stopForeground(STOP_FOREGROUND_REMOVE);
        session.setActive(false);
        session.release();
        loader.shutdownNow();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) { return null; }

    private static void send(String action, double arg) {
        Controls c = controls;
        if (c != null) c.send(action, arg);
    }

    /** Session and notification from the page's last report. */
    private synchronized void refresh() {
        JSONObject s = now;
        if (s == null) s = new JSONObject();
        boolean playing = s.optBoolean("playing");
        long pos = (long) (s.optDouble("pos", 0) * 1000), dur = (long) (s.optDouble("dur", 0) * 1000);
        float rate = (float) s.optDouble("rate", 1);
        String title = s.optString("title", "Otome Lite"), album = s.optString("album", "");

        wantCover(s.optJSONArray("covers"));
        MediaMetadata.Builder m = new MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, title)
                .putString(MediaMetadata.METADATA_KEY_ALBUM, album)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, album);
        if (dur > 0) m.putLong(MediaMetadata.METADATA_KEY_DURATION, dur);
        if (coverArt != null) m.putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, coverArt);
        session.setMetadata(m.build());

        long actions = PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE | PlaybackState.ACTION_PLAY_PAUSE
                | PlaybackState.ACTION_SEEK_TO | PlaybackState.ACTION_STOP | PlaybackState.ACTION_SKIP_TO_PREVIOUS;
        if (s.optBoolean("next")) actions |= PlaybackState.ACTION_SKIP_TO_NEXT;
        session.setPlaybackState(new PlaybackState.Builder()
                .setActions(actions)
                .setState(playing ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED,
                        pos, playing ? rate : 0f, SystemClock.elapsedRealtime())
                .addCustomAction(new PlaybackState.CustomAction.Builder(
                        ACT_CLOSE, "Close", android.R.drawable.ic_menu_close_clear_cancel).build())
                .build());
        listenForNoisy(playing);

        Notification.Builder n = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_launcher_monochrome)
                .setContentTitle(title)
                .setContentText(album)
                .setLargeIcon(coverArt)
                .setContentIntent(openApp())
                .setDeleteIntent(button(ACT_CLOSE))
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setCategory(Notification.CATEGORY_TRANSPORT)
                .setOnlyAlertOnce(true)
                .setShowWhen(false)
                .setStyle(new Notification.MediaStyle()
                        .setMediaSession(session.getSessionToken())
                        .setShowActionsInCompactView(0, 1, 2));
        // Android 13+ draws its controls from the session; older Android uses these buttons
        n.setActions(
                action(android.R.drawable.ic_media_previous, "Previous", ACT_PREV),
                playing ? action(android.R.drawable.ic_media_pause, "Pause", ACT_PAUSE)
                        : action(android.R.drawable.ic_media_play, "Play", ACT_PLAY),
                action(android.R.drawable.ic_media_next, "Next", ACT_NEXT));
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(NOTE_ID, n.build(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
            } else {
                startForeground(NOTE_ID, n.build());
            }
        } catch (Exception e) {
            Log.w(TAG, "now playing notification", e);
        }
    }

    private Notification.Action action(int icon, String label, String act) {
        return new Notification.Action.Builder(android.graphics.drawable.Icon.createWithResource(this, icon),
                label, button(act)).build();
    }

    private PendingIntent button(String act) {
        Intent i = new Intent(this, NowPlaying.class).setAction(act);
        return PendingIntent.getService(this, act.hashCode(), i,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private PendingIntent openApp() {
        Intent i = new Intent(this, MainActivity.class)
                .setAction(Intent.ACTION_MAIN)
                .addCategory(Intent.CATEGORY_LAUNCHER)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
        return PendingIntent.getActivity(this, 0, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    /** Fetch the CD's cover once per CD (the web cover first, else the PC's), then redraw. */
    private void wantCover(JSONArray covers) {
        String key = covers == null ? "" : covers.toString();
        if (key.equals(coverKey)) return;
        coverKey = key;
        coverArt = null;
        if (covers == null || covers.length() == 0) return;
        loader.execute(() -> {
            Bitmap got = null;
            for (int k = 0; k < covers.length() && got == null; k++) got = fetch(covers.optString(k));
            Bitmap art = got;
            synchronized (this) {
                if (!key.equals(coverKey) || running != this) return;
                coverArt = art;
            }
            if (art != null) refresh();
        });
    }

    private Bitmap fetch(String url) {
        if (url == null || url.isEmpty()) return null;
        try {
            HttpURLConnection http = (HttpURLConnection) new URL(url).openConnection();
            http.setConnectTimeout(8_000);
            http.setReadTimeout(15_000);
            http.setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android) OtomeLite");
            if (http.getResponseCode() != 200) return null;
            try (InputStream in = http.getInputStream()) {
                Bitmap b = BitmapFactory.decodeStream(in);
                if (b == null) return null;
                int side = Math.max(b.getWidth(), b.getHeight());
                if (side <= 512) return b;               // big enough for the card, small enough to send
                float f = 512f / side;
                return Bitmap.createScaledBitmap(b, Math.round(b.getWidth() * f), Math.round(b.getHeight() * f), true);
            }
        } catch (Exception e) {
            Log.d(TAG, "cover " + url + ": " + e);
            return null;
        }
    }

    // Headphones unplugged / earbuds disconnected: pause, like other players
    private final BroadcastReceiver noisy = new BroadcastReceiver() {
        @Override
        public void onReceive(Context c, Intent i) { send(ACT_PAUSE, 0); }
    };

    private void listenForNoisy(boolean on) {
        if (on == noisyListening) return;
        noisyListening = on;
        if (on) {
            IntentFilter f = new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) registerReceiver(noisy, f, Context.RECEIVER_NOT_EXPORTED);
            else registerReceiver(noisy, f);
        } else {
            try { unregisterReceiver(noisy); } catch (Exception ignored) { }
        }
    }
}
