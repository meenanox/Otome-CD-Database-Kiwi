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
                Log.i(TAG, "Python ready");
            } catch (Throwable e) {
                Log.e(TAG, "Python didn't start", e);
            }
        });
        web.loadUrl("file:///android_asset/index.html");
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

    private boolean hasLocalNetwork() {
        return Build.VERSION.SDK_INT < 37
                || checkSelfPermission(LOCAL_NETWORK) == android.content.pm.PackageManager.PERMISSION_GRANTED;
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        super.onRequestPermissionsResult(code, perms, results);
        if (code == ASK_LOCAL_NETWORK) {
            boolean ok = results.length > 0 && results[0] == android.content.pm.PackageManager.PERMISSION_GRANTED;
            web.evaluateJavascript("window.__localNetwork && __localNetwork(" + ok + ")", null);
        }
    }

    private class Bridge {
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
