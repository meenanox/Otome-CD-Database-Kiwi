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

import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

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
            copyJsonAssets();
            if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
            api = Python.getInstance().getModule("phone.api");
            api.callAttr("init", getFilesDir().getAbsolutePath());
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

    private class Bridge {
        /** Run phone/api.py's call(method, args); the answer comes back as window.__resolve(id, json). */
        @JavascriptInterface
        public void call(String method, String args, int id) {
            py.execute(() -> {
                String out;
                try {
                    out = api.callAttr("call", method, args).toString();
                } catch (Exception e) {
                    out = "{\"ok\":false,\"error\":" + JSONObject.quote(e.toString()) + "}";
                }
                String js = "window.__resolve(" + id + "," + JSONObject.quote(out) + ")";
                runOnUiThread(() -> web.evaluateJavascript(js, null));
            });
        }
    }
}
