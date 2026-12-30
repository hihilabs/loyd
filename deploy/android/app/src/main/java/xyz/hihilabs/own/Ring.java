package xyz.hihilabs.own;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.media.AudioAttributes;
import android.media.RingtoneManager;
import android.net.Uri;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.HashSet;
import java.util.Set;

/**
 * The ringing. What to ring is kept on the phone and set with Android's alarms, so it goes off
 * with the server asleep or the phone offline. Also puts them back after a restart.
 */
public class Ring extends BroadcastReceiver {
    private static final String RING = "xyz.hihilabs.own.RING", DONE = "xyz.hihilabs.own.DONE",
            LATER = "xyz.hihilabs.own.LATER";

    private static PendingIntent intent(Context c, String action, JSONObject ring) {
        Intent in = new Intent(c, Ring.class).setAction(action)
                .setData(Uri.parse("ring:" + Uri.encode(ring.optString("key"))))      // one of each per key
                .putExtra("ring", ring.toString());
        return PendingIntent.getBroadcast(c, 0, in, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    /** Tick it off, from a notification or the home screen widget. */
    static PendingIntent done(Context c, JSONObject ring) { return intent(c, DONE, ring); }

    private static long millis(JSONObject ring) {
        try {
            return LocalDateTime.parse(ring.optString("at"), Phone.WHEN).atZone(ZoneId.systemDefault())
                    .toInstant().toEpochMilli();
        } catch (RuntimeException e) {
            return 0;
        }
    }

    private static JSONArray kept(Context c) {
        try {
            return new JSONArray(Phone.prefs(c).getString("rings", "[]"));
        } catch (JSONException e) {
            return new JSONArray();
        }
    }

    /** Replace everything that is set with this list. */
    static synchronized void set(Context c, JSONArray rings) {
        AlarmManager alarms = c.getSystemService(AlarmManager.class);
        JSONArray before = kept(c);
        for (int i = 0; i < before.length(); i++) alarms.cancel(intent(c, RING, before.optJSONObject(i)));
        Phone.prefs(c).edit().putString("rings", rings.toString()).commit();
        arm(c);
    }

    private static void arm(Context c) {
        AlarmManager alarms = c.getSystemService(AlarmManager.class);
        JSONArray rings = kept(c);
        long now = System.currentTimeMillis();
        for (int i = 0; i < rings.length(); i++) {
            JSONObject r = rings.optJSONObject(i);
            long at = millis(r);
            if (at < now - 60_000 || rang(c).contains(once(r))) continue;   // a sync never rings it twice
            PendingIntent fire = intent(c, RING, r);
            try {
                if ("alarm".equals(r.optString("kind"))) {
                    PendingIntent open = PendingIntent.getActivity(c, 1, new Intent(c, MainActivity.class),
                            PendingIntent.FLAG_IMMUTABLE);
                    alarms.setAlarmClock(new AlarmManager.AlarmClockInfo(at, open), fire);
                } else {
                    alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, fire);
                }
            } catch (SecurityException e) {                 // exact alarms switched off: a bit late is better than never
                alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, fire);
            }
        }
    }

    /** Shows the tick on the widget straight away. */
    private static void ticked(Context c, int id) {
        try {
            JSONObject t = new JSONObject(Phone.prefs(c).getString("today", "{}"));
            JSONArray habits = t.optJSONArray("habits");
            for (int i = 0; habits != null && i < habits.length(); i++) {
                JSONObject h = habits.getJSONObject(i);
                if (h.optInt("id") == id && !h.optBoolean("done"))
                    h.put("done", true).put("streak", h.optInt("streak") + 1);
            }
            Phone.prefs(c).edit().putString("today", t.toString()).commit();
            TodayWidget.refresh(c);
        } catch (JSONException ignored) {
            // our own JSON
        }
    }

    private static String once(JSONObject r) {
        if ("report".equals(r.optString("kind"))) return r.optString("key");   // a week's report rings once, whenever
        return r.optString("key") + "@" + r.optString("at");
    }

    private static Set<String> rang(Context c) { return Phone.prefs(c).getStringSet("rang", new HashSet<>()); }

    private static synchronized void forget(Context c, String key, JSONObject add) {
        JSONArray rings = kept(c), left = new JSONArray();
        for (int i = 0; i < rings.length(); i++)
            if (!key.equals(rings.optJSONObject(i).optString("key"))) left.put(rings.optJSONObject(i));
        if (add != null) left.put(add);
        Phone.prefs(c).edit().putString("rings", left.toString()).commit();
    }

    private void show(Context c, JSONObject r) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if ("report".equals(r.optString("kind"))) {
            report(c, nm, r);
            return;
        }
        boolean alarm = "alarm".equals(r.optString("kind"));
        NotificationChannel channel = new NotificationChannel(alarm ? "alarms" : "reminders",
                alarm ? "Alarms" : "Reminders and habits", NotificationManager.IMPORTANCE_HIGH);
        if (alarm) {
            channel.setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM),
                    new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).build());
            channel.enableVibration(true);
        }
        nm.createNotificationChannel(channel);
        String kind = r.optString("kind");
        int run = r.optInt("streak");
        Notification.Builder b = new Notification.Builder(c, channel.getId())
                .setSmallIcon(R.drawable.stat)
                .setContentTitle(r.optString("text"))
                .setContentText("habit".equals(kind) ? (run > 0 ? "🔥 " + run + " in a row. Keep it going." : "Start a streak.")
                        : alarm ? "Alarm" : "event".equals(kind) ? "Coming up" : "Reminder")
                .setCategory(alarm ? Notification.CATEGORY_ALARM : Notification.CATEGORY_REMINDER)
                .setContentIntent(PendingIntent.getActivity(c, 2, new Intent(c, MainActivity.class),
                        PendingIntent.FLAG_IMMUTABLE))
                .setAutoCancel(true);
        if (!"event".equals(kind)) {
            b.addAction(new Notification.Action.Builder(null, "Done", intent(c, DONE, r)).build());
            b.addAction(new Notification.Action.Builder(null, alarm ? "Snooze 10 min" : "In an hour",
                    intent(c, LATER, r)).build());
        }
        Notification n = b.build();
        if (alarm) n.flags |= Notification.FLAG_INSISTENT;    // rings until it is answered
        nm.notify(r.optInt("id") == 0 ? r.optString("key") : "r" + r.optInt("id"), 1, n);
    }

    /** The weekly report: a quiet notification you can expand to read. */
    private static void report(Context c, NotificationManager nm, JSONObject r) {
        nm.createNotificationChannel(new NotificationChannel("reports", "Weekly report",
                NotificationManager.IMPORTANCE_DEFAULT));
        String body = r.optString("body"), line = "Ask Loyd: how was my week?";
        for (String l : body.split("\n"))
            if (l.startsWith("- ")) {                       // the first thing it says, not a heading
                line = l.substring(2);
                break;
            }
        nm.notify(r.optString("key"), 1, new Notification.Builder(c, "reports")
                .setSmallIcon(R.drawable.stat)
                .setContentTitle(r.optString("text"))
                .setContentText(line)
                .setStyle(new Notification.BigTextStyle().bigText(body))
                .setContentIntent(PendingIntent.getActivity(c, 3, new Intent(c, MainActivity.class),
                        PendingIntent.FLAG_IMMUTABLE))
                .setAutoCancel(true)
                .build());
    }

    @Override
    public void onReceive(Context c, Intent in) {
        String action = in.getAction();
        if (!RING.equals(action) && !DONE.equals(action) && !LATER.equals(action)) {
            arm(c);                                             // restart, update or clock change
            SyncJob.plan(c);
            return;
        }
        try {
            JSONObject r = new JSONObject(in.getStringExtra("ring"));
            if (RING.equals(action)) {
                Set<String> done = new HashSet<>(rang(c));
                if (done.size() > 200) done.clear();
                done.add(once(r));
                Phone.prefs(c).edit().putStringSet("rang", done).apply();
                show(c, r);
                return;
            }
            c.getSystemService(NotificationManager.class).cancel("r" + r.optInt("id"), 1);
            if (DONE.equals(action)) {
                Phone.queue(c, new JSONObject().put("what", "done").put("id", r.optInt("id")).put("day", r.optString("day")));
                forget(c, r.optString("key"), null);
                c.getSystemService(AlarmManager.class).cancel(intent(c, RING, r));
                ticked(c, r.optInt("id"));
            } else {
                LocalDateTime at = LocalDateTime.now().plusMinutes("alarm".equals(r.optString("kind")) ? 10 : 60);
                String until = at.format(Phone.WHEN);
                JSONObject again = new JSONObject(r.toString()).put("key", "s" + r.optInt("id")).put("at", until);
                Phone.queue(c, new JSONObject().put("what", "snooze").put("id", r.optInt("id")).put("until", until));
                forget(c, again.getString("key"), again);
                arm(c);
            }
            PendingResult wait = goAsync();
            Phone.syncSoon(c, wait::finish);
        } catch (JSONException ignored) {
            // our own JSON
        }
    }
}
