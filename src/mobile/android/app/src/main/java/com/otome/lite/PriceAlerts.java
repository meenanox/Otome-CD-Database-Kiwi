package com.otome.lite;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Price alerts: once a day, when there's a network, Android runs this job. It starts the
 * phone's Python (even with the app closed), which re-checks stale Wishlist and Shopping list
 * prices and says what's new (phone/alerts.py); each of those becomes a notification that
 * opens the item on the Shop tab. Framework JobScheduler only, no androidx.
 */
public class PriceAlerts extends JobService {
    private static final String TAG = "OtomeLite";
    static final String CHANNEL = "price_alerts";
    private static final int JOB_ID = 42;
    private static final long DAY_MS = 24L * 60 * 60 * 1000;
    static final String EXTRA_KIND = "open_kind", EXTRA_ID = "open_id";

    private volatile Thread worker;

    /** Turn the daily check on or off (Shop tab › 🔔 Price alerts). Safe to call again. */
    static void schedule(Context ctx, boolean on) {
        JobScheduler js = ctx.getSystemService(JobScheduler.class);
        if (!on) {
            js.cancel(JOB_ID);
            return;
        }
        if (js.getPendingJob(JOB_ID) != null) return;      // already there: keep its timing
        JobInfo job = new JobInfo.Builder(JOB_ID, new ComponentName(ctx, PriceAlerts.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setRequiresBatteryNotLow(true)
                .setPeriodic(DAY_MS, 6L * 60 * 60 * 1000)   // some time in the last 6 hours of each day
                .setPersisted(true)                          // survives a restart of the phone
                .build();
        int r = js.schedule(job);
        Log.i(TAG, "price alerts " + (r == JobScheduler.RESULT_SUCCESS ? "scheduled" : "not scheduled"));
    }

    static void channel(Context ctx) {
        NotificationChannel ch = new NotificationChannel(CHANNEL, "Price alerts", NotificationManager.IMPORTANCE_DEFAULT);
        ch.setDescription("Sales, prices at or under what you'd pay, and sales about to end");
        ctx.getSystemService(NotificationManager.class).createNotificationChannel(ch);
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        worker = new Thread(() -> {
            boolean again = false;
            try {
                tell(check());
            } catch (Throwable e) {
                Log.e(TAG, "price alerts", e);
                again = true;                                 // try again later today
            }
            if (worker == Thread.currentThread()) jobFinished(params, again);
        }, "price-alerts");
        worker.start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {          // Android wants the time back: next run picks up
        worker = null;
        return false;
    }

    /** phone/api.py's alerts_run, with Python started here when the app isn't open. */
    private JSONArray check() throws Exception {
        if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
        PyObject api = Python.getInstance().getModule("phone.api");
        api.callAttr("init", getFilesDir().getAbsolutePath());
        JSONObject r = new JSONObject(api.callAttr("call", "alerts_run", "{}").toString());
        if (!r.optBoolean("ok")) throw new Exception(r.optString("error"));
        JSONObject data = r.getJSONObject("data");
        Log.i(TAG, "price alerts: checked " + data.optInt("checked") + ", "
                + data.getJSONArray("alerts").length() + " to tell");
        return data.getJSONArray("alerts");
    }

    private void tell(JSONArray alerts) throws Exception {
        if (alerts.length() == 0) return;
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (!nm.areNotificationsEnabled()) return;
        channel(this);
        for (int k = 0; k < alerts.length(); k++) {
            JSONObject a = alerts.getJSONObject(k);
            String kind = a.getString("kind");
            int id = a.getInt("id");
            int noteId = (kind.equals("wish") ? 100_000 : 200_000) + id;   // one per item: a newer one replaces it
            Notification n = new Notification.Builder(this, CHANNEL)
                    .setSmallIcon(R.drawable.ic_launcher_monochrome)
                    .setContentTitle(a.optString("title"))
                    .setContentText(a.optString("text"))
                    .setStyle(new Notification.BigTextStyle().bigText(a.optString("text")))
                    .setContentIntent(open(kind, id, noteId))
                    .setAutoCancel(true)
                    .setCategory(Notification.CATEGORY_RECOMMENDATION)
                    .setGroup(CHANNEL)
                    .build();
            nm.notify(noteId, n);
        }
    }

    /** Tapping opens the app on that item (MainActivity hands it to the page as __open). */
    private PendingIntent open(String kind, int id, int requestCode) {
        Intent i = new Intent(this, MainActivity.class)
                .putExtra(EXTRA_KIND, kind)
                .putExtra(EXTRA_ID, id)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(this, requestCode, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }
}
