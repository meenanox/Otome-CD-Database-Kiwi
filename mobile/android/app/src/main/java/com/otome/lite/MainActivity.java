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

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** M0 proof: a WebView page whose search button runs the repo's Python rukoji reader. */
public class MainActivity extends Activity {
    private static final String TAG = "OtomeLite";
    private final long created = SystemClock.elapsedRealtime();
    private final ExecutorService py = Executors.newSingleThreadExecutor();
    private WebView web;
    private PyObject bridge;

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
            if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
            bridge = Python.getInstance().getModule("m0_bridge");
            long ms = SystemClock.elapsedRealtime() - created;
            Log.i(TAG, "Python ready in " + ms + " ms");
            js("onPyReady(" + ms + ")");
        });
    }

    private void js(String code) {
        runOnUiThread(() -> web.evaluateJavascript(code, null));
    }

    private class Bridge {
        @JavascriptInterface
        public void search(String query) {
            py.execute(() -> {
                String out;
                try {
                    out = bridge.callAttr("search", query).toString();
                } catch (Exception e) {
                    out = "{\"ok\":false,\"error\":" + JSONObject.quote(e.toString()) + "}";
                }
                Log.i(TAG, "search done: " + out.length() + " chars");
                js("onResult(" + JSONObject.quote(out) + ")");
            });
        }
    }
}
