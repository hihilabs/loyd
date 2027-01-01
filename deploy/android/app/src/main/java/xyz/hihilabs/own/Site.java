package xyz.hihilabs.own;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.provider.CalendarContract;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.HashMap;
import java.util.Map;

/**
 * hihilabs.xyz as a peer of the phone: the other place you keep in My Hi Hi can hand this phone a
 * device token (its Phones page, "Connect this phone", from inside the app), and then the phone
 * asks it for its alerts itself, on each sync. No push service: the site leaves each alert waiting
 * (GET /device/api/alerts?after=<id>) and the phone fetches it. Your own Hi Hi isn't involved and
 * never sees the token. The token is kept encrypted (Vault) and goes only to the place it came from.
 */
public class Site extends BroadcastReceiver {
    private static final String CHANNEL = "site", AFTER = "site_after";
    static final String DEFAULT = "https://hihilabs.xyz/";
    /** The phone calendar account that holds the other place's events (read-only there). */
    static final String ACCOUNT = "My Hi Hi other place";

    private static Vault vault(Context c) { return new Vault(c, "site.bin"); }

    /** {base, token}, or null when no place has connected this phone. */
    static JSONObject paired(Context c) {
        try {
            String saved = vault(c).load();
            if (saved == null) return null;
            JSONObject p = new JSONObject(saved);
            return p.optString("token").startsWith("hihi_") ? p : null;
        } catch (Exception e) {
            return null;
        }
    }

    static void pair(Context c, String base, String token) throws Exception {
        vault(c).save(new JSONObject().put("base", base).put("token", token).toString());
        Phone.prefs(c).edit().remove(AFTER).apply();
    }

    static void forget(Context c) {
        try {
            vault(c).save(new JSONObject().toString());
        } catch (Exception ignored) {
            // nothing kept
        }
        Phone.prefs(c).edit().remove(AFTER).remove(WRITTEN).remove("site_unpaired").apply();
        try {                                               // and its calendar goes from the phone
            c.getContentResolver().delete(Phone.ours(CalendarContract.Calendars.CONTENT_URI, ACCOUNT),
                    CalendarContract.Calendars.ACCOUNT_NAME + "=? AND " + CalendarContract.Calendars.ACCOUNT_TYPE + "=?",
                    new String[]{ACCOUNT, CalendarContract.ACCOUNT_TYPE_LOCAL});
        } catch (RuntimeException ignored) {
            // calendar not allowed: there is none
        }
    }

    private static final String WRITTEN = "site_written";

    /**
     * Off the main thread: the other place's calendar (GET /device/api/events, a week back to 60 days
     * ahead) into a read-only calendar of its own on the phone, named after the place. Rewritten only
     * when something changed. Reminding stays with the place's alerts, so these events ring nothing.
     */
    static void events(Context context) {
        Context c = context.getApplicationContext();
        JSONObject p = paired(c);
        if (p == null || !Phone.calendarAllowed(c)) return;
        synchronized (Site.class) {
            try {
                String base = p.getString("base");
                Locked.Reply r = Wire.send("GET", base + "device/api/events?days=60", headers(p.getString("token")), null);
                if (r.status != 200) return;
                JSONArray rows = new JSONObject(r.body).optJSONArray("events");
                if (rows == null) return;
                String print = rows.toString();
                if (print.equals(Phone.prefs(c).getString(WRITTEN, ""))) return;
                String host = Uri.parse(base).getHost();
                long id = Phone.calendar(c, ACCOUNT, "myhihi-site", host, 0xFF2EC4B6);
                if (id < 0) return;
                android.content.ContentResolver cr = c.getContentResolver();
                cr.delete(Phone.ours(CalendarContract.Events.CONTENT_URI, ACCOUNT), CalendarContract.Events.CALENDAR_ID + "=?",
                        new String[]{String.valueOf(id)});
                for (int i = 0; i < rows.length() && i < 2000; i++) {
                    JSONObject e = rows.getJSONObject(i);
                    android.content.ContentValues v = new android.content.ContentValues();
                    v.put(CalendarContract.Events.CALENDAR_ID, id);
                    v.put(CalendarContract.Events.TITLE, e.optString("title"));
                    v.put(CalendarContract.Events.EVENT_LOCATION, e.optString("location"));
                    v.put(CalendarContract.Events.DESCRIPTION, e.optString("notes"));
                    if (e.optBoolean("all_day")) {              // the calendar keeps all-day events at UTC midnight
                        long day = java.time.LocalDate.parse(e.getString("day")).atStartOfDay(java.time.ZoneOffset.UTC)
                                .toInstant().toEpochMilli();
                        long end = java.time.LocalDate.parse(e.optString("end_day", e.getString("day")))
                                .atStartOfDay(java.time.ZoneOffset.UTC).toInstant().toEpochMilli();
                        v.put(CalendarContract.Events.ALL_DAY, 1);
                        v.put(CalendarContract.Events.DTSTART, day);
                        v.put(CalendarContract.Events.DTEND, Math.max(end, day + 86_400_000L));
                        v.put(CalendarContract.Events.EVENT_TIMEZONE, "UTC");
                    } else {
                        long start = e.getLong("start");
                        v.put(CalendarContract.Events.DTSTART, start);
                        v.put(CalendarContract.Events.DTEND, Math.max(e.optLong("end", start), start));
                        v.put(CalendarContract.Events.EVENT_TIMEZONE, java.time.ZoneId.systemDefault().getId());
                    }
                    v.put(CalendarContract.Events.HAS_ALARM, 0);
                    cr.insert(Phone.ours(CalendarContract.Events.CONTENT_URI, ACCOUNT), v);
                }
                Phone.prefs(c).edit().putString(WRITTEN, print).apply();
            } catch (Exception ignored) {
                // offline, or the calendar said no: the next sync tries again
            }
        }
    }

    /**
     * Shares words and a link with the other place (POST /device/api/share, as the hihilabs app does).
     * It parks them there and answers with the page that finishes the share, which the app opens in
     * the place's window. Call off the main thread. Returns that page, or throws with what went wrong.
     */
    static String share(Context context, String title, String text) throws Exception {
        JSONObject p = paired(context);
        if (p == null) throw new Locked.Refused("Connect this phone to the other place first (Settings).", 0);
        String base = p.getString("base");
        String form = "title=" + java.net.URLEncoder.encode(title == null ? "" : title, "UTF-8")
                + "&text=" + java.net.URLEncoder.encode(text == null ? "" : text, "UTF-8");
        java.net.HttpURLConnection http = (java.net.HttpURLConnection) new java.net.URL(base + "device/api/share").openConnection();
        try {
            http.setInstanceFollowRedirects(false);
            http.setConnectTimeout(10000);
            http.setReadTimeout(30000);
            http.setRequestMethod("POST");
            http.setRequestProperty("Authorization", "Bearer " + p.getString("token"));
            http.setRequestProperty("Content-Type", "application/x-www-form-urlencoded; charset=utf-8");
            http.setDoOutput(true);
            try (java.io.OutputStream out = http.getOutputStream()) {
                out.write(form.getBytes(java.nio.charset.StandardCharsets.UTF_8));
            }
            int status = http.getResponseCode();
            java.io.InputStream in = status < 400 ? http.getInputStream() : http.getErrorStream();
            String body = "";
            if (in != null) try (java.util.Scanner s = new java.util.Scanner(in, "UTF-8").useDelimiter("\\A")) {
                body = s.hasNext() ? s.next() : "";
            }
            if (status == 401) throw new Locked.Refused(Uri.parse(base).getHost() + " no longer knows this phone. Connect it again in Settings.", 401);
            JSONObject got = new JSONObject(body.isEmpty() ? "{}" : body);
            if (status != 200) throw new Locked.Refused(got.optString("error", Uri.parse(base).getHost() + " said no (" + status + ")."), status);
            String url = got.optString("url");
            if (url.startsWith("https://") && url.startsWith(base)) return url;
            return base + (url.startsWith("/") ? url.substring(1) : "");
        } finally {
            http.disconnect();
        }
    }

    static String host(Context c) {
        JSONObject p = paired(c);
        return p == null ? null : Uri.parse(p.optString("base")).getHost();
    }

    /** The token from a pairing link (myhihi://pair?token=… or the intent:// form the site sends), or null. */
    static String token(Uri link) {
        if (link == null || !"pair".equals(link.getHost())) return null;
        String scheme = link.getScheme();
        if ("intent".equals(scheme)) {
            String rest = link.getEncodedFragment();
            if (rest == null || !rest.contains("scheme=myhihi;") || !rest.contains("package=xyz.hihilabs.own;")) return null;
        } else if (!"myhihi".equals(scheme)) {
            return null;
        }
        String token = link.getQueryParameter("token");
        return token != null && token.matches("hihi_[A-Za-z0-9_\\-]{16,200}") ? token : null;
    }

    private static Map<String, String> headers(String token) {
        Map<String, String> h = new HashMap<>();
        h.put("Authorization", "Bearer " + token);
        return h;
    }

    /** Off the main thread: the site's waiting alerts as notifications, then tells it they were shown. */
    static void alerts(Context context) {
        Context c = context.getApplicationContext();
        JSONObject p = paired(c);
        if (p == null) return;
        synchronized (Site.class) {
            try {
                String base = p.getString("base"), token = p.getString("token");
                long after = Phone.prefs(c).getLong(AFTER, 0);
                Locked.Reply r = Wire.send("GET", base + "device/api/alerts?after=" + after, headers(token), null);
                if (r.status == 401) {
                    Phone.prefs(c).edit().putBoolean("site_unpaired", true).apply();
                    return;
                }
                if (r.status != 200) return;
                Phone.prefs(c).edit().remove("site_unpaired").apply();
                JSONArray list = new JSONObject(r.body).optJSONArray("alerts");
                if (list == null || list.length() == 0) return;
                long last = after;
                for (int i = 0; i < list.length(); i++) {
                    JSONObject a = list.getJSONObject(i);
                    show(c, base, a);
                    last = Math.max(last, a.optLong("id"));
                }
                if (last == after) return;
                Phone.prefs(c).edit().putLong(AFTER, last).apply();
                Wire.send("GET", base + "device/api/alerts?after=" + last, headers(token), null);  // shown: drop them
            } catch (Exception ignored) {
                // offline: the next sync asks again
            }
        }
    }

    private static void show(Context c, String base, JSONObject a) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (!nm.areNotificationsEnabled()) return;
        String host = Uri.parse(base).getHost();
        nm.createNotificationChannel(new NotificationChannel(CHANNEL, "Alerts from " + host, NotificationManager.IMPORTANCE_HIGH));
        String tag = a.optString("tag");
        if (tag.isEmpty()) tag = "a" + a.optLong("id");
        String link = a.optString("link");
        String page = base + (link.startsWith("/") && !link.startsWith("//") ? link.substring(1) : "");   // its own pages only
        PendingIntent open = PendingIntent.getActivity(c, ("site:" + tag).hashCode(),
                new Intent(c, MainActivity.class).putExtra(MainActivity.PLACE_PAGE, page)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        String title = a.optString("title"), body = a.optString("body");
        Notification.Builder n = new Notification.Builder(c, CHANNEL).setSmallIcon(R.drawable.stat)
                .setContentTitle(title.isEmpty() ? host : title).setContentText(body)
                .setStyle(new Notification.BigTextStyle().bigText(body))
                .setSubText(host).setContentIntent(open).setAutoCancel(true);
        String act = a.optString("act");
        if (!act.isEmpty()) {
            String[][] buttons = {{"done", "Done"}, {"snooze", "In an hour"}};
            for (String[] b : buttons) {
                Intent press = new Intent(c, Site.class).setData(Uri.parse("myhihi-site://" + b[0] + "/" + Uri.encode(tag)))
                        .putExtra("act", act).putExtra("action", b[0]).putExtra("tag", tag);
                n.addAction(new Notification.Action.Builder(null, b[1], PendingIntent.getBroadcast(c, 0, press,
                        PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT)).build());
            }
        }
        nm.notify("site:" + tag, 7100, n.build());          // the same tag again replaces it
    }

    /** Done / In an hour on an alert: the signed token in it is the proof (the site's /push/act/). */
    @Override
    public void onReceive(Context context, Intent in) {
        Context c = context.getApplicationContext();
        JSONObject p = paired(c);
        String tag = in.getStringExtra("tag");
        if (p == null || tag == null) return;
        PendingResult pending = goAsync();
        new Thread(() -> {
            try {
                String body = new JSONObject().put("token", in.getStringExtra("act"))
                        .put("action", in.getStringExtra("action")).toString();
                Locked.Reply r = Wire.send("POST", p.getString("base") + "push/act/", new HashMap<>(), body);
                if (r.status >= 200 && r.status < 300)
                    c.getSystemService(NotificationManager.class).cancel("site:" + tag, 7100);
            } catch (Exception ignored) {
                // stays, to be pressed again
            } finally {
                pending.finish();
            }
        }).start();
    }
}
