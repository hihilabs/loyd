package xyz.hihilabs.own;

import android.Manifest;
import android.app.AlarmManager;
import android.content.ContentUris;
import android.content.ContentValues;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.Uri;
import android.provider.CalendarContract;
import android.provider.CalendarContract.Calendars;
import android.provider.CalendarContract.Events;
import android.provider.CalendarContract.Instances;
import android.webkit.CookieManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.HashMap;
import java.util.Map;
import java.util.TimeZone;

/**
 * One exchange with your own Hi Hi: send what you tapped, your calendar for the next two weeks
 * and your next clock alarm; get back what to ring. Nothing goes anywhere else.
 */
final class Phone {
    private static final Object QUEUE = new Object();
    static final DateTimeFormatter WHEN = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm");
    private static final String MINE = "My Hi Hi";          // the calendar this app writes, local to the phone

    private static final long SLOW_EVERY = 2 * 3_600_000L;

    static SharedPreferences prefs(Context c) { return c.getSharedPreferences("phone", Context.MODE_PRIVATE); }

    /** A new Hi Hi: send it everything on the next sync, and drop what only the old one knew. */
    static void forgetServer(Context c) {
        synchronized (QUEUE) {
            prefs(c).edit().remove("slow_at").remove("actions").remove("today").remove("rings")
                    .remove("rang").remove("written").remove("last").commit();
        }
        syncSoon(c, null);
    }

    /** A sync that also reads health and screen time now (after Allow, or Update now). */
    static void fullSoon(Context c, Runnable then) {
        prefs(c).edit().putLong("slow_at", 0).commit();
        syncSoon(c, then);
    }

    static boolean calendarAllowed(Context c) {
        return c.checkSelfPermission(Manifest.permission.READ_CALENDAR) == PackageManager.PERMISSION_GRANTED
                && c.checkSelfPermission(Manifest.permission.WRITE_CALENDAR) == PackageManager.PERMISSION_GRANTED;
    }

    /** A tap on a notification, kept until the server has it. */
    static void queue(Context c, JSONObject action) {
        synchronized (QUEUE) {                              // its own lock: a tap never waits on the network
            try {
                JSONArray all = new JSONArray(prefs(c).getString("actions", "[]"));
                all.put(action);
                prefs(c).edit().putString("actions", all.toString()).commit();
            } catch (Exception ignored) {
                // our own JSON
            }
        }
    }

    static void syncSoon(Context c, Runnable then) {
        Context app = c.getApplicationContext();
        new Thread(() -> {
            sync(app);
            if (then != null) then.run();
        }).start();
    }

    /** Returns one line saying how it went. Blocks: never on the main thread. */
    static synchronized String sync(Context c) {
        String home = Own.address(c);
        if (home == null) return say(c, "No Hi Hi address yet.");
        try {
            JSONArray actions;
            synchronized (QUEUE) { actions = new JSONArray(prefs(c).getString("actions", "[]")); }
            JSONObject body = new JSONObject()
                    .put("ahead", TimeZone.getDefault().getOffset(System.currentTimeMillis()) / 60000)
                    .put("next_alarm", nextAlarm(c))
                    .put("actions", actions);
            if (calendarAllowed(c)) body.put("events", read(c));
            else body.put("calendar", false);
            // For the weekly report (My week): the phone's numbers each time, health and screen time
            // every couple of hours or when asked for, so a quarter-hourly sync stays light.
            boolean slow = System.currentTimeMillis() - prefs(c).getLong("slow_at", 0) > SLOW_EVERY;
            body.put("knows", new JSONArray().put("report"));
            try {
                body.put("device", Device.read(c, slow));
                if (slow) body.put("health", Health.read(c));
            } catch (Exception | LinkageError e) {
                // a phone that won't say: the rest of the sync still goes
            }
            Map<String, String> headers = new HashMap<>();
            headers.put("X-Hihi", "1");
            String cookie = CookieManager.getInstance().getCookie(home);
            if (cookie != null) headers.put("Cookie", cookie);
            Locked.Reply reply = Wire.send("POST", home + "api/phone/sync", headers, body.toString());
            if (reply.status == 401) return say(c, "Sign in to your Hi Hi in the app first.");
            if (reply.status == 404) return say(c, "Your Hi Hi is older than this app. Update it.");
            if (reply.status != 200) return say(c, "Your Hi Hi said no (" + reply.status + ").");
            drop(c, actions.length());
            if (slow) prefs(c).edit().putLong("slow_at", System.currentTimeMillis()).apply();
            JSONObject got = new JSONObject(reply.body);
            Ring.set(c, got.getJSONArray("rings"));
            if (calendarAllowed(c)) write(c, got.getJSONArray("events"));
            JSONObject app = got.optJSONObject("app");      // the newest My Hi Hi your Hi Hi serves
            prefs(c).edit().putString("app_offer", app == null ? "" : app.toString()).apply();
            JSONObject today = got.optJSONObject("today");
            if (today != null) prefs(c).edit().putString("today", today.toString()).commit();
            TodayWidget.refresh(c);
            return say(c, "Up to date at " + LocalDateTime.now().format(DateTimeFormatter.ofPattern("HH:mm")) + ".");
        } catch (Exception e) {
            return say(c, "Couldn't reach your Hi Hi. What is already set still rings.");
        }
    }

    private static String say(Context c, String line) {
        prefs(c).edit().putString("last", line).apply();
        return line;
    }

    private static void drop(Context c, int sent) throws Exception {
        synchronized (QUEUE) {
            JSONArray all = new JSONArray(prefs(c).getString("actions", "[]")), left = new JSONArray();
            for (int i = sent; i < all.length(); i++) left.put(all.get(i));
            prefs(c).edit().putString("actions", left.toString()).commit();
        }
    }

    /** The next clock alarm someone else set. Android shows an app only the next one, not the list. */
    private static String nextAlarm(Context c) {
        AlarmManager.AlarmClockInfo next = c.getSystemService(AlarmManager.class).getNextAlarmClock();
        if (next == null || (next.getShowIntent() != null
                && c.getPackageName().equals(next.getShowIntent().getCreatorPackage()))) return "";
        return LocalDateTime.ofInstant(Instant.ofEpochMilli(next.getTriggerTime()), ZoneId.systemDefault()).format(WHEN);
    }

    private static JSONArray read(Context c) throws Exception {
        long from = LocalDateTime.now().toLocalDate().atStartOfDay(ZoneId.systemDefault()).toInstant().toEpochMilli();
        Uri.Builder range = Instances.CONTENT_URI.buildUpon();
        ContentUris.appendId(range, from);
        ContentUris.appendId(range, from + 14L * 86_400_000);
        JSONArray out = new JSONArray();
        try (Cursor row = c.getContentResolver().query(range.build(), new String[]{Instances.TITLE, Instances.BEGIN,
                        Instances.END, Instances.ALL_DAY, Instances.EVENT_LOCATION, Instances.CALENDAR_DISPLAY_NAME},
                // not the app's own calendars: Loyd's events, and the other place's (Site.events)
                Instances.VISIBLE + "=1 AND " + Instances.CALENDAR_DISPLAY_NAME + "!=? AND "
                        + Instances.OWNER_ACCOUNT + "!=?", new String[]{MINE, Site.ACCOUNT},
                Instances.BEGIN + " ASC")) {
            while (row != null && row.moveToNext() && out.length() < 300) {
                boolean allDay = row.getInt(3) == 1;
                long begin = row.getLong(1), minutes = Math.max(0, (row.getLong(2) - begin) / 60000);
                // All-day events are kept at UTC midnight: read the date there, not in our zone.
                LocalDateTime starts = LocalDateTime.ofInstant(Instant.ofEpochMilli(begin),
                        allDay ? ZoneOffset.UTC : ZoneId.systemDefault());
                out.put(new JSONObject().put("title", row.getString(0)).put("starts", starts.format(WHEN))
                        .put("minutes", minutes).put("all_day", allDay).put("location", row.getString(4))
                        .put("calendar", row.getString(5)));
            }
        }
        return out;
    }

    // ── Loyd's own events, shown in the phone's calendar app ──

    private static Uri ours(Uri uri) { return ours(uri, MINE); }

    /** A calendar provider address as the app's own local account, which may write its read-only calendars. */
    static Uri ours(Uri uri, String account) {
        return uri.buildUpon().appendQueryParameter(CalendarContract.CALLER_IS_SYNCADAPTER, "true")
                .appendQueryParameter(Calendars.ACCOUNT_NAME, account)
                .appendQueryParameter(Calendars.ACCOUNT_TYPE, CalendarContract.ACCOUNT_TYPE_LOCAL).build();
    }

    private static long calendar(Context c) { return calendar(c, MINE, "myhihi", MINE, 0xFFFF5FA8); }

    /** The app's own calendar for an account, made the first time. Read-only in the phone's calendar app. */
    static long calendar(Context c, String account, String name, String shown, int color) {
        try (Cursor row = c.getContentResolver().query(Calendars.CONTENT_URI, new String[]{Calendars._ID},
                Calendars.ACCOUNT_NAME + "=? AND " + Calendars.ACCOUNT_TYPE + "=?",
                new String[]{account, CalendarContract.ACCOUNT_TYPE_LOCAL}, null)) {
            if (row != null && row.moveToFirst()) return row.getLong(0);
        }
        ContentValues v = new ContentValues();
        v.put(Calendars.ACCOUNT_NAME, account);
        v.put(Calendars.ACCOUNT_TYPE, CalendarContract.ACCOUNT_TYPE_LOCAL);
        v.put(Calendars.OWNER_ACCOUNT, account);
        v.put(Calendars.NAME, name);
        v.put(Calendars.CALENDAR_DISPLAY_NAME, shown);
        v.put(Calendars.CALENDAR_COLOR, color);
        v.put(Calendars.CALENDAR_ACCESS_LEVEL, Calendars.CAL_ACCESS_READ);
        v.put(Calendars.VISIBLE, 1);
        v.put(Calendars.SYNC_EVENTS, 1);
        v.put(Calendars.CALENDAR_TIME_ZONE, ZoneId.systemDefault().getId());
        Uri made = c.getContentResolver().insert(ours(Calendars.CONTENT_URI, account), v);
        return made == null ? -1 : ContentUris.parseId(made);
    }

    /** Only ever touches the app's own calendar. Rewritten only when something changed. */
    private static void write(Context c, JSONArray events) throws Exception {
        String print = events.toString();
        if (print.equals(prefs(c).getString("written", ""))) return;
        long id = calendar(c);
        if (id < 0) return;
        c.getContentResolver().delete(ours(Events.CONTENT_URI), Events.CALENDAR_ID + "=?",
                new String[]{String.valueOf(id)});
        for (int i = 0; i < events.length(); i++) {
            JSONObject e = events.getJSONObject(i);
            long start = LocalDateTime.parse(e.getString("starts"), WHEN).atZone(ZoneId.systemDefault())
                    .toInstant().toEpochMilli();
            ContentValues v = new ContentValues();
            v.put(Events.CALENDAR_ID, id);
            v.put(Events.TITLE, e.getString("title"));
            v.put(Events.EVENT_LOCATION, e.optString("location"));
            v.put(Events.DTSTART, start);
            v.put(Events.DTEND, start + e.optLong("minutes", 60) * 60000);
            v.put(Events.EVENT_TIMEZONE, ZoneId.systemDefault().getId());
            v.put(Events.HAS_ALARM, 0);                     // Ring does the reminding
            c.getContentResolver().insert(ours(Events.CONTENT_URI), v);
        }
        prefs(c).edit().putString("written", print).apply();
    }
}
