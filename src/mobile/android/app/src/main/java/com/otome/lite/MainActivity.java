package com.otome.lite;

import android.app.Activity;
import android.content.Intent;
import android.content.res.Configuration;
import android.net.Uri;
import android.webkit.WebResourceRequest;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.graphics.Color;
import android.graphics.Insets;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.JavascriptInterface;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.window.OnBackInvokedDispatcher;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/**
 * The app shell: one WebView showing mobile/web, and one bridge into the phone's Python
 * (phone/api.py). Folding/unfolding only resizes the page (configChanges in the manifest),
 * so the screen you're on stays put.
 */
public class MainActivity extends Activity {
    private static final String TAG = "OtomeLite";
    // Python calls run one at a time, in order, on this thread (init is queued first).
    private final ExecutorService py = Executors.newSingleThreadExecutor();
    private WebView web;
    private FrameLayout frame;
    private PyObject api;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        boolean dark = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK)
                == Configuration.UI_MODE_NIGHT_YES;
        int bg = dark ? Color.parseColor("#2a1420") : Color.parseColor("#fdfaf9");

        web = new WebView(this);
        web.setBackgroundColor(bg);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        web.addJavascriptInterface(new Bridge(), "Py");
        // Without a WebChromeClient, confirm() quietly answers "no" (Remove from phone never ran)
        web.setWebChromeClient(new android.webkit.WebChromeClient() {
            @Override   // a plain question, not "The page at file:// says"
            public boolean onJsConfirm(WebView view, String url, String message, android.webkit.JsResult result) {
                new android.app.AlertDialog.Builder(MainActivity.this)
                        .setMessage(message)
                        .setPositiveButton(android.R.string.ok, (d, w) -> result.confirm())
                        .setNegativeButton(android.R.string.cancel, (d, w) -> result.cancel())
                        .setOnCancelListener(d -> result.cancel())
                        .show();
                return true;
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri url = request.getUrl();
                if ("file".equals(url.getScheme())) return false;
                startActivity(new Intent(Intent.ACTION_VIEW, url));   // store pages open in the browser
                return true;
            }
        });
        // The WebView ignores its own padding, so a plain frame around it keeps it clear of the bars.
        frame = new FrameLayout(this);
        frame.setBackgroundColor(bg);
        frame.addView(web, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));
        setContentView(frame);
        fitSystemBars(bg, dark);
        listenForBack();

        py.execute(() -> {
            try {
                copyJsonAssets();
                if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
                api = Python.getInstance().getModule("phone.api");
                api.callAttr("init", getFilesDir().getAbsolutePath());
                api.callAttr("set_renderer", new MercariReader());
                api.callAttr("set_anki", new AnkiDroid(this), MediaShare.dir(this).getAbsolutePath());
                Log.i(TAG, "Python ready");
            } catch (Throwable e) {
                Log.e(TAG, "Python didn't start", e);
            }
        });
        web.loadUrl("file:///android_asset/index.html");
        // Buttons on the now-playing card (drop-down panel, lock screen, earbuds) go to the page's player
        NowPlaying.controls = (action, arg) -> runOnUiThread(() ->
                web.evaluateJavascript("window.__media && __media(" + JSONObject.quote(action) + "," + arg + ")", null));
        keepOpen(getIntent());
    }

    // ---------------------------------------------------------------- price alerts (PriceAlerts.java)
    private static final String NOTIFY = "android.permission.POST_NOTIFICATIONS";
    private static final int ASK_NOTIFY = 9;
    private volatile String pendingOpen;              // "wish:12" from a tapped alert, until the page takes it

    @Override
    protected void onNewIntent(Intent intent) {        // a tapped alert while the app is open
        super.onNewIntent(intent);
        if (keepOpen(intent)) web.evaluateJavascript("window.__open && __open()", null);
    }

    private boolean keepOpen(Intent i) {
        String kind = i == null ? null : i.getStringExtra(PriceAlerts.EXTRA_KIND);
        if (kind == null) return false;
        pendingOpen = kind + ":" + i.getIntExtra(PriceAlerts.EXTRA_ID, 0);
        return true;
    }

    private boolean canNotify() {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU
                || checkSelfPermission(NOTIFY) == android.content.pm.PackageManager.PERMISSION_GRANTED;
    }

    @Override
    protected void onDestroy() {
        NowPlaying.controls = null;
        NowPlaying.stop(this);          // the page (and its audio) goes with this activity
        super.onDestroy();
    }

    /** Pad the page clear of the status bar, navigation bar, cutout and keyboard. */
    private void fitSystemBars(int bg, boolean dark) {
        getWindow().getDecorView().setBackgroundColor(bg);
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return;   // older Android keeps the page inside the bars itself
        getWindow().setDecorFitsSystemWindows(false);
        WindowInsetsController c = getWindow().getInsetsController();
        if (c != null) {
            int light = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            c.setSystemBarsAppearance(dark ? 0 : light, light);
        }
        frame.setOnApplyWindowInsetsListener((View v, WindowInsets insets) -> {
            Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()
                    | WindowInsets.Type.ime());
            v.setPadding(i.left, i.top, i.right, i.bottom);
            return WindowInsets.CONSUMED;
        });
    }

    /** Back closes what the page has open (a CD, a sheet) before leaving the app. */
    private void listenForBack() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::back);
        }
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {   // Android 12 and older
        back();
    }

    private void back() {
        web.evaluateJavascript("window.appBack ? appBack() : false", handled -> {
            if (!"true".equals(handled)) moveTaskToBack(true);   // keep the app warm instead of closing it
        });
    }

    /** Data files from mobile/shared_python.txt ("asset:" lines) go where the shared code reads them. */
    private void copyJsonAssets() {
        File dir = new File(getFilesDir(), "json");
        dir.mkdirs();
        try {
            for (String name : getAssets().list("json")) {
                try (InputStream in = getAssets().open("json/" + name);
                     OutputStream out = new FileOutputStream(new File(dir, name))) {
                    byte[] buf = new byte[16384];
                    for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
                }
            }
        } catch (IOException e) {
            Log.e(TAG, "copying json assets", e);
        }
    }

    /**
     * Mercari's results only exist once its page has run, so Python (core/mercari.py, via
     * phone/api.py) asks for one page at a time here. A WebView sits behind the app's own page
     * for a moment, loads the search, and hands back the HTML once result cells appear (or after
     * RESULT_WAIT_MS, so an empty search or a challenge page can be told apart in Python).
     */
    public class MercariReader {
        private static final long RESULT_WAIT_MS = 20_000, POLL_MS = 800;
        private static final String PROBE = "(function(){var ready=!!document.querySelector('li[data-testid=\"item-cell\"]');"
                + "return JSON.stringify({ready:ready, html:document.documentElement.outerHTML});})()";

        public String render(String url) throws Exception {
            CountDownLatch done = new CountDownLatch(1);
            AtomicReference<String> html = new AtomicReference<>();
            AtomicReference<WebView> view = new AtomicReference<>();
            Handler ui = new Handler(Looper.getMainLooper());
            long until = SystemClock.uptimeMillis() + RESULT_WAIT_MS;
            ui.post(() -> {
                WebView w = new WebView(MainActivity.this);
                w.getSettings().setJavaScriptEnabled(true);
                w.getSettings().setDomStorageEnabled(true);
                w.setWebViewClient(new WebViewClient());         // stay inside this view
                frame.addView(w, 0, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT,
                        FrameLayout.LayoutParams.MATCH_PARENT));  // underneath the app's page, never seen
                view.set(w);
                // Mercari picks its currency from the visitor's language; ask for Japanese so prices stay in yen
                w.loadUrl(url, java.util.Collections.singletonMap("Accept-Language", "ja-JP,ja;q=0.9"));
                Runnable poll = new Runnable() {
                    @Override
                    public void run() {
                        w.evaluateJavascript(PROBE, v -> {
                            try {
                                JSONObject o = new JSONObject(new JSONArray("[" + v + "]").getString(0));
                                if (o.getBoolean("ready") || SystemClock.uptimeMillis() > until) {
                                    html.set(o.getString("html"));
                                    done.countDown();
                                    return;
                                }
                            } catch (Exception ignored) {
                                // page not ready to answer yet
                            }
                            if (SystemClock.uptimeMillis() > until + 5_000) done.countDown();
                            else ui.postDelayed(this, POLL_MS);
                        });
                    }
                };
                ui.postDelayed(poll, POLL_MS);
            });
            boolean finished = done.await(RESULT_WAIT_MS + 15_000, TimeUnit.MILLISECONDS);
            ui.post(() -> {
                WebView w = view.get();
                if (w != null) {
                    frame.removeView(w);
                    w.destroy();
                }
            });
            if (!finished || html.get() == null) throw new IOException("Mercari didn't finish loading");
            return html.get();
        }
    }

    // ---------------------------------------------------------------- local network permission
    private static final String LOCAL_NETWORK = "android.permission.ACCESS_LOCAL_NETWORK";
    private static final int ASK_LOCAL_NETWORK = 7;
    private static final int ASK_ANKI = 8;

    private boolean hasLocalNetwork() {
        return Build.VERSION.SDK_INT < 37
                || checkSelfPermission(LOCAL_NETWORK) == android.content.pm.PackageManager.PERMISSION_GRANTED;
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        super.onRequestPermissionsResult(code, perms, results);
        if (code == ASK_ANKI) {
            boolean ok = results.length > 0 && results[0] == android.content.pm.PackageManager.PERMISSION_GRANTED;
            web.evaluateJavascript("window.__anki && __anki(" + ok + ")", null);
        }
        if (code == ASK_NOTIFY) {
            boolean ok = results.length > 0 && results[0] == android.content.pm.PackageManager.PERMISSION_GRANTED;
            web.evaluateJavascript("window.__notify && __notify(" + ok + ")", null);
        }
        if (code == ASK_LOCAL_NETWORK) {
            boolean ok = results.length > 0 && results[0] == android.content.pm.PackageManager.PERMISSION_GRANTED;
            web.evaluateJavascript("window.__localNetwork && __localNetwork(" + ok + ")", null);
        }
    }

    // ---------------------------------------------------------------- offline albums: Download/OtomePlayer
    // Copies run one at a time on their own thread, so the screens and Python calls stay free.
    private final ExecutorService copier = Executors.newSingleThreadExecutor();

    /** Save one file from the PC into Download/<folder>/<filename>; answers window.__saved(...). */
    private void saveFile(int id, String url, String folder, String filename, String mime) {
        copier.execute(() -> {
            String uri = null, error = null;
            long size = 0;
            Uri pending = null;
            try {
                java.net.HttpURLConnection http = (java.net.HttpURLConnection) new java.net.URL(url).openConnection();
                http.setConnectTimeout(10_000);
                http.setReadTimeout(30 * 60_000);         // a phone copy is made on the PC while we wait
                if (http.getResponseCode() != 200) {
                    String msg = readAll(http.getErrorStream());
                    throw new IOException(msg.contains("\"error\"") ? new JSONObject(msg).getString("error")
                            : "The PC answered " + http.getResponseCode());
                }
                try (InputStream in = http.getInputStream()) {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                        android.content.ContentResolver cr = getContentResolver();
                        String rel = android.os.Environment.DIRECTORY_DOWNLOADS + "/" + folder + "/";
                        removeExisting(cr, rel, filename);
                        android.content.ContentValues v = new android.content.ContentValues();
                        v.put(android.provider.MediaStore.Downloads.DISPLAY_NAME, filename);
                        v.put(android.provider.MediaStore.Downloads.MIME_TYPE, mime);
                        v.put(android.provider.MediaStore.Downloads.RELATIVE_PATH, rel);
                        v.put(android.provider.MediaStore.Downloads.IS_PENDING, 1);   // hidden until complete
                        pending = cr.insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                        if (pending == null) throw new IOException("Android didn't make the file");
                        try (OutputStream out = cr.openOutputStream(pending)) {
                            size = copy(in, out);
                        }
                        v.clear();
                        v.put(android.provider.MediaStore.Downloads.IS_PENDING, 0);
                        cr.update(pending, v, null, null);
                        uri = pending.toString();
                        pending = null;
                    } else {               // Android 8-9: the shared Download folder directly
                        File dir = new File(android.os.Environment.getExternalStoragePublicDirectory(
                                android.os.Environment.DIRECTORY_DOWNLOADS), folder);
                        dir.mkdirs();
                        File part = new File(dir, filename + ".part"), done = new File(dir, filename);
                        try (OutputStream out = new FileOutputStream(part)) {
                            size = copy(in, out);
                        }
                        if (!part.renameTo(done)) throw new IOException("Couldn't finish " + filename);
                        uri = Uri.fromFile(done).toString();
                    }
                }
            } catch (Exception e) {
                error = e.getMessage() != null ? e.getMessage() : e.toString();
                Log.e(TAG, "saving " + filename, e);
                if (pending != null) getContentResolver().delete(pending, null, null);
            }
            String js = "window.__saved && __saved(" + id + "," + (error == null) + "," + JSONObject.quote(uri == null ? "" : uri)
                    + "," + size + "," + JSONObject.quote(error == null ? "" : error) + ")";
            runOnUiThread(() -> web.evaluateJavascript(js, null));
        });
    }

    private void removeExisting(android.content.ContentResolver cr, String rel, String name) {
        try (android.database.Cursor c = cr.query(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI,
                new String[]{android.provider.MediaStore.Downloads._ID},
                android.provider.MediaStore.Downloads.RELATIVE_PATH + "=? AND " + android.provider.MediaStore.Downloads.DISPLAY_NAME + "=?",
                new String[]{rel, name}, null)) {
            while (c != null && c.moveToNext()) {
                cr.delete(android.content.ContentUris.withAppendedId(
                        android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, c.getLong(0)), null, null);
            }
        } catch (Exception ignored) {
            // not ours or not there: MediaStore will name the new one "… (1)"
        }
    }

    private static long copy(InputStream in, OutputStream out) throws IOException {
        byte[] buf = new byte[262144];
        long total = 0;
        for (int n; (n = in.read(buf)) > 0; total += n) out.write(buf, 0, n);
        return total;
    }

    private static String readAll(InputStream in) {
        if (in == null) return "";
        try (java.util.Scanner s = new java.util.Scanner(in, "UTF-8").useDelimiter("\\A")) {
            return s.hasNext() ? s.next() : "";
        }
    }

    private boolean exists(String uri) {
        try {
            Uri u = Uri.parse(uri);
            if ("file".equals(u.getScheme())) return new File(u.getPath()).isFile();
            try (android.os.ParcelFileDescriptor fd = getContentResolver().openFileDescriptor(u, "r")) {
                return fd != null;
            }
        } catch (Exception e) {
            return false;
        }
    }

    private class Bridge {
        /** Offline albums: copy one file from the PC into Download/<folder>; answers __saved(...). */
        @JavascriptInterface
        public void saveFile(int id, String url, String folder, String filename, String mime) {
            MainActivity.this.saveFile(id, url, folder, filename, mime);
        }

        /** Delete saved files (Remove from phone). */
        @JavascriptInterface
        public void deleteFiles(String urisJson) {
            try {
                JSONArray a = new JSONArray(urisJson);
                for (int i = 0; i < a.length(); i++) {
                    Uri u = Uri.parse(a.getString(i));
                    try {
                        if ("file".equals(u.getScheme())) new File(u.getPath()).delete();
                        else getContentResolver().delete(u, null, null);
                    } catch (Exception e) {
                        Log.w(TAG, "deleting " + u, e);
                    }
                }
            } catch (Exception e) {
                Log.e(TAG, "deleteFiles", e);
            }
        }

        /** Which of these saved files are gone (deleted in Files, or unreadable after a reinstall). */
        @JavascriptInterface
        public String missingFiles(String urisJson) {
            JSONArray gone = new JSONArray();
            try {
                JSONArray a = new JSONArray(urisJson);
                for (int i = 0; i < a.length(); i++) if (!exists(a.getString(i))) gone.put(a.getString(i));
            } catch (Exception e) {
                Log.e(TAG, "missingFiles", e);
            }
            return gone.toString();
        }

        /** This app's version, for the update check: {"name": "0.1.0", "code": 100}. */
        @JavascriptInterface
        public String appVersion() {
            try {
                android.content.pm.PackageInfo p = getPackageManager().getPackageInfo(getPackageName(), 0);
                return "{\"name\":" + JSONObject.quote(p.versionName) + ",\"code\":" + p.getLongVersionCode() + "}";
            } catch (Exception e) {
                return "{\"name\":\"?\",\"code\":0}";
            }
        }

        /** The page's background colour, so the bars around the WebView match the chosen theme. */
        @JavascriptInterface
        public void setChrome(String bg, boolean dark) {
            runOnUiThread(() -> {
                int color;
                try { color = Color.parseColor(bg); } catch (Exception e) { return; }
                web.setBackgroundColor(color);
                frame.setBackgroundColor(color);
                getWindow().getDecorView().setBackgroundColor(color);
                WindowInsetsController c = getWindow().getInsetsController();
                if (c != null) {
                    int light = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                            | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                    c.setSystemBarsAppearance(dark ? 0 : light, light);
                }
            });
        }

        /** Android 17+ keeps apps off the home network unless the user allows it. */
        @JavascriptInterface
        public boolean hasLocalNetwork() {
            return MainActivity.this.hasLocalNetwork();
        }

        /** Ask for it; the answer comes back as window.__localNetwork(granted). */
        @JavascriptInterface
        public void askLocalNetwork() {
            runOnUiThread(() -> {
                if (MainActivity.this.hasLocalNetwork()) {
                    web.evaluateJavascript("window.__localNetwork && __localNetwork(true)", null);
                } else {
                    requestPermissions(new String[]{LOCAL_NETWORK}, ASK_LOCAL_NETWORK);
                }
            });
        }

        /** Anki mining: ask to add cards to AnkiDroid; the answer comes back as window.__anki(granted). */
        @JavascriptInterface
        public void askAnki() {
            runOnUiThread(() -> {
                AnkiDroid a = new AnkiDroid(MainActivity.this);
                if (!a.installed() || a.permitted()) {
                    web.evaluateJavascript("window.__anki && __anki(" + a.permitted() + ")", null);
                } else {
                    requestPermissions(new String[]{AnkiDroid.PERMISSION}, ASK_ANKI);
                }
            });
        }

        /** Open AnkiDroid (the toast's "Open AnkiDroid"). */
        @JavascriptInterface
        public void openAnki() {
            Intent i = getPackageManager().getLaunchIntentForPackage(AnkiDroid.PACKAGE);
            if (i != null) runOnUiThread(() -> startActivity(i));
        }

        /** The player's state for the now-playing card (NowPlaying.update), or "" when nothing is loaded. */
        @JavascriptInterface
        public void nowPlaying(String json) {
            try {
                if (json == null || json.isEmpty()) NowPlaying.stop(MainActivity.this);
                else NowPlaying.update(MainActivity.this, new JSONObject(json));
            } catch (Exception e) {
                Log.w(TAG, "nowPlaying", e);
            }
        }

        /** Price alerts on or off: the daily job, and (turning on) Android's OK to notify, answered as __notify(ok). */
        @JavascriptInterface
        public void priceAlerts(boolean on, boolean ask) {
            Log.i(TAG, "price alerts " + (on ? "on" : "off") + (ask ? " (tapped)" : ""));
            try {
                PriceAlerts.schedule(MainActivity.this, on);  // also on each start: some phones drop jobs on force-stop
            } catch (RuntimeException e) {
                Log.e(TAG, "price alerts: couldn't schedule", e);
            }
            if (!on || !ask) return;
            PriceAlerts.channel(MainActivity.this);
            runOnUiThread(() -> {
                if (canNotify()) web.evaluateJavascript("window.__notify && __notify(true)", null);
                else requestPermissions(new String[]{NOTIFY}, ASK_NOTIFY);
            });
        }

        /** Whether Android lets this app show notifications (off in Settings, or never allowed). */
        @JavascriptInterface
        public boolean canNotify() {
            return MainActivity.this.canNotify()
                    && getSystemService(android.app.NotificationManager.class).areNotificationsEnabled();
        }

        /** The item a tapped alert asked for ("wish:12" / "shop:3"), once; "" when none. */
        @JavascriptInterface
        public String takeOpen() {
            String o = pendingOpen;
            pendingOpen = null;
            return o == null ? "" : o;
        }

        /** Run phone/api.py's call(method, args); the answer comes back as window.__resolve(id, json). */
        @JavascriptInterface
        public void call(String method, String args, int id) {
            Log.d(TAG, "call " + method + " queued");
            py.execute(() -> {
                String out;
                long t0 = SystemClock.elapsedRealtime();
                try {
                    out = api.callAttr("call", method, args).toString();
                } catch (Throwable e) {
                    Log.e(TAG, "call " + method + " failed", e);
                    out = "{\"ok\":false,\"error\":" + JSONObject.quote(e.toString()) + "}";
                }
                Log.d(TAG, "call " + method + " done in " + (SystemClock.elapsedRealtime() - t0) + " ms");
                String js = "window.__resolve(" + id + "," + JSONObject.quote(out) + ")";
                runOnUiThread(() -> web.evaluateJavascript(js, null));
            });
        }
    }
}
