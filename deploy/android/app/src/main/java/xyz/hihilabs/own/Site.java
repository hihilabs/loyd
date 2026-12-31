package xyz.hihilabs.own;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;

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
        Phone.prefs(c).edit().remove(AFTER).apply();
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
