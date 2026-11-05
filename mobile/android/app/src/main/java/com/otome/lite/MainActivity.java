package com.otome.lite;

import android.app.Activity;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.webkit.JavascriptInterface;
import android.webkit.WebSettings;
import android.webkit.WebView;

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

/** M0 proof: a WebView page whose search button runs the repo's Python rukoji reader. */
public class MainActivity extends Activity {
    private static final String TAG = "OtomeLite";
    private final long created = SystemClock.elapsedRealtime();
    private final ExecutorService py = Executors.newSingleThreadExecutor();
    private WebView web;
    private PyObject bridge;
    private volatile String ready;   // [ms, check json] once Python is up

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        web.addJavascriptInterface(new Bridge(), "Py");
        web.loadUrl("file:///android_asset/index.html");
        setContentView(web);

        py.execute(() -> {
            copyJsonAssets();
            if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
            bridge = Python.getInstance().getModule("m0_bridge");
            bridge.callAttr("init", getFilesDir().getAbsolutePath());
            long ms = SystemClock.elapsedRealtime() - created;
            String check = bridge.callAttr("check").toString();
            Log.i(TAG, "Python ready in " + ms + " ms; check: " + check);
            // Python can be ready before the page is (a warm start takes ~15 ms), so the page
            // also asks for this with Py.ready() once it has loaded.
            ready = "[" + ms + "," + JSONObject.quote(check) + "]";
            js("onPyReady(" + ms + "," + JSONObject.quote(check) + ")");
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

    private void js(String code) {
        runOnUiThread(() -> web.evaluateJavascript(code, null));
    }

    private class Bridge {
        @JavascriptInterface
        public String ready() {
            return ready;
        }

        @JavascriptInterface
        public String add(int index) {
            return bridge.callAttr("add", index).toString();
        }

        @JavascriptInterface
        public void search(String source, String query) {
            py.execute(() -> {
                String out;
                try {
                    out = bridge.callAttr("search", source, query).toString();
                } catch (Exception e) {
                    out = "{\"ok\":false,\"error\":" + JSONObject.quote(e.toString()) + "}";
                }
                Log.i(TAG, "search done: " + out.length() + " chars");
                js("onResult(" + JSONObject.quote(out) + ")");
            });
        }
    }
}
