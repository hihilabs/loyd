package xyz.hihilabs.own;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.view.View;
import android.widget.RemoteViews;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Home screen: the next thing on the calendar, one task, the next reminder, and today's habits.
 * Tap a habit to tick it off (it goes to your Hi Hi on the next sync); tap the rest to open the app.
 * Below them, when the phone is connected to another place (hihilabs.xyz): its next event and how many
 * alerts and messages wait there; tap that line to open the place.
 * Shows what the last sync brought, so it works with the server unreachable.
 */
public class TodayWidget extends AppWidgetProvider {
    private static final int[] HABITS = {R.id.w_h0, R.id.w_h1, R.id.w_h2, R.id.w_h3};

    static void refresh(Context c) {
        AppWidgetManager wm = AppWidgetManager.getInstance(c);
        int[] ids = wm.getAppWidgetIds(new ComponentName(c, TodayWidget.class));
        if (ids.length > 0) wm.updateAppWidget(ids, views(c));
    }

    private static String clock(String when) {
        return when == null || when.length() < 16 ? "" : when.substring(11, 16);
    }

    static RemoteViews views(Context c) {
        RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget);
        v.setOnClickPendingIntent(R.id.w_root, PendingIntent.getActivity(c, 3, new Intent(c, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE));
        JSONObject t;
        try {
            t = new JSONObject(Phone.prefs(c).getString("today", "{}"));
        } catch (Exception e) {
            t = new JSONObject();
        }
        JSONObject event = t.optJSONObject("event"), task = t.optJSONObject("task"), rem = t.optJSONObject("reminder");
        v.setTextViewText(R.id.w_event, event == null ? c.getString(R.string.w_free)
                : clock(event.optString("starts")) + "  " + event.optString("title"));
        v.setTextViewText(R.id.w_task, task == null ? c.getString(R.string.w_no_task) : "☐ " + task.optString("title"));
        v.setViewVisibility(R.id.w_reminder, rem == null ? View.GONE : View.VISIBLE);
        if (rem != null) v.setTextViewText(R.id.w_reminder, "⏰ " + clock(rem.optString("next")) + "  " + rem.optString("text"));
        JSONArray habits = t.optJSONArray("habits");
        for (int i = 0; i < HABITS.length; i++) {
            JSONObject h = habits == null ? null : habits.optJSONObject(i);
            v.setViewVisibility(HABITS[i], h == null ? View.GONE : View.VISIBLE);
            if (h == null) continue;
            boolean done = h.optBoolean("done");
            int run = h.optInt("streak");
            v.setTextViewText(HABITS[i], (done ? "✓ " : "○ ") + h.optString("text") + (run > 0 ? "  🔥" + run : ""));
            if (!done) {
                try {
                    JSONObject ring = new JSONObject().put("id", h.optInt("id")).put("day", h.optString("day"))
                            .put("key", "r" + h.optInt("id") + "-" + h.optString("day")).put("kind", "habit");
                    v.setOnClickPendingIntent(HABITS[i], Ring.done(c, ring));
                } catch (Exception ignored) {
                    // our own JSON
                }
            }
        }
        String site = Site.todayLine(c);
        v.setViewVisibility(R.id.w_site, site == null ? View.GONE : View.VISIBLE);
        if (site != null) {
            JSONObject p = Site.paired(c);
            v.setTextViewText(R.id.w_site, site);
            if (p != null) v.setOnClickPendingIntent(R.id.w_site, PendingIntent.getActivity(c, 4,
                    new Intent(c, MainActivity.class).putExtra(MainActivity.PLACE_PAGE, p.optString("base"))
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP),
                    PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
        }
        return v;
    }

    @Override
    public void onUpdate(Context c, AppWidgetManager wm, int[] ids) {
        wm.updateAppWidget(ids, views(c));
        PendingResult wait = goAsync();
        Phone.syncSoon(c, wait::finish);                    // the sync redraws it
    }
}
