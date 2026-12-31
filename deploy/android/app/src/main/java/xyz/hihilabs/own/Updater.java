package xyz.hihilabs.own;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.webkit.CookieManager;

import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * My Hi Hi updates itself from your own Hi Hi. After a sync has learned that your Hi Hi serves a newer
 * My Hi Hi (so only when the phone can reach it, over Tailscale), and while the app isn't on screen, it
 * downloads that file and hands it to Android. On Android 12 and later, an app that updates itself and
 * may install apps ("Install unknown apps", allowed once) is updated without a tap; when Android still
 * wants one, a notification asks. Android checks that the new file is signed with the same key, so only
 * a My Hi Hi built with this app's key can replace it. A switch on the Phone screen turns this off.
 */
public class Updater extends BroadcastReceiver {
    private static final String AUTO = "app_auto", TRIED = "app_tried", QUIET = "app_quiet", CHANNEL = "update";
    private static final long AGAIN_AFTER = 6 * 60 * 60 * 1000L;      // a failed try waits this long
    private static final int BIGGEST = 64 * 1024 * 1024;

    /** Any of the app's screens is showing: an update now would close it under the person. */
    static boolean inUse() { return Hihi.showing > 0; }

    static boolean on(Context c) { return Phone.prefs(c).getBoolean(AUTO, true); }

    static void set(Context c, boolean on) { Phone.prefs(c).edit().putBoolean(AUTO, on).apply(); }

    /** Android lets this app install (its "Install unknown apps" switch). */
    static boolean allowed(Context c) { return c.getPackageManager().canRequestPackageInstalls(); }

    /** The settings page with that switch, for this app. */
    static Intent allowScreen(Context c) {
        return new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + c.getPackageName()));
    }

    static String mine(Context c) {
        try {
            return c.getPackageManager().getPackageInfo(c.getPackageName(), 0).versionName;
        } catch (Exception e) {
            return null;
        }
    }

    /** The newer My Hi Hi your Hi Hi offers, as {version, file}, or null. */
    static JSONObject offer(Context c) {
        try {
            JSONObject offer = new JSONObject(Phone.prefs(c).getString("app_offer", ""));
            String version = offer.optString("version"), file = offer.optString("file"), mine = mine(c);
            if (mine == null || version.isEmpty() || !file.matches("my-hihi-[0-9.]+\\.apk")
                    || MainActivity.compare(version, mine) <= 0) return null;
            return offer;
        } catch (Exception e) {
            return null;
        }
    }

    /** After a sync, on a background thread: update by itself when it may. */
    static void maybe(Context context) {
        Context c = context.getApplicationContext();
        JSONObject offer = offer(c);
        String home = Own.address(c);
        if (offer == null || home == null || !on(c) || inUse() || Build.VERSION.SDK_INT < Build.VERSION_CODES.S
                || !allowed(c)) return;
        SharedPreferences p = Phone.prefs(c);
        String version = offer.optString("version");
        String tried = p.getString(TRIED, "");
        if (tried.startsWith(version + "@")) {
            try {
                if (System.currentTimeMillis() - Long.parseLong(tried.substring(version.length() + 1)) < AGAIN_AFTER) return;
            } catch (NumberFormatException ignored) {
                // try again
            }
        }
        p.edit().putString(TRIED, version + "@" + System.currentTimeMillis()).putBoolean(QUIET, true).commit();
        try {
            install(c, home, offer);
        } catch (Exception e) {
            // offline, or a file that isn't the app: the window's offer still stands
        }
    }

    /**
     * Downloads the offered file and starts the install. Call off the main thread. quietly: from the
     * background sync (a notification if Android wants a tap), otherwise from the window's Update.
     */
    static void install(Context context, String home, JSONObject offer) throws IOException {
        Context c = context.getApplicationContext();
        String version = offer.optString("version");
        File apk = new File(c.getCacheDir(), "update.apk");
        download(c, home + offer.optString("file"), apk);
        PackageInfo got = c.getPackageManager().getPackageArchiveInfo(apk.getPath(), 0);
        if (got == null || !c.getPackageName().equals(got.packageName) || !version.equals(got.versionName)) {
            apk.delete();
            throw new IOException("That file isn't My Hi Hi " + version + ".");
        }
        PackageInstaller installer = c.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(c.getPackageName());
        params.setSize(apk.length());
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S)
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
        int id = installer.createSession(params);
        try (PackageInstaller.Session session = installer.openSession(id)) {
            try (InputStream in = new FileInputStream(apk); OutputStream out = session.openWrite("base.apk", 0, apk.length())) {
                copy(in, out);
                session.fsync(out);
            }
            Intent done = new Intent(c, Updater.class).setAction("xyz.hihilabs.own.INSTALLED").putExtra("version", version);
            PendingIntent tell = PendingIntent.getBroadcast(c, id, done,
                    PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ? PendingIntent.FLAG_MUTABLE : 0));
            session.commit(tell.getIntentSender());
        } catch (IOException | RuntimeException e) {
            installer.abandonSession(id);
            throw e;
        } finally {
            apk.delete();
        }
    }

    private static void download(Context c, String address, File to) throws IOException {
        HttpURLConnection http = (HttpURLConnection) new URL(address).openConnection();
        http.setConnectTimeout(15000);
        http.setReadTimeout(30000);
        http.setRequestProperty("X-Hihi", "1");
        String cookie = CookieManager.getInstance().getCookie(address);
        if (cookie != null) http.setRequestProperty("Cookie", cookie);
        try {
            if (http.getResponseCode() != 200) throw new IOException("Your Hi Hi said " + http.getResponseCode() + ".");
            long size = http.getContentLengthLong();
            if (size > BIGGEST) throw new IOException("That file is too big.");
            try (InputStream in = http.getInputStream(); OutputStream out = new FileOutputStream(to)) {
                if (copy(in, out) > BIGGEST) throw new IOException("That file is too big.");
            }
        } finally {
            http.disconnect();
        }
    }

    private static long copy(InputStream in, OutputStream out) throws IOException {
        byte[] buffer = new byte[64 * 1024];
        long total = 0;
        for (int n; (n = in.read(buffer)) > 0; ) {
            out.write(buffer, 0, n);
            total += n;
            if (total > BIGGEST) break;
        }
        return total;
    }

    @Override
    public void onReceive(Context c, Intent in) {
        SharedPreferences p = Phone.prefs(c);
        if (Intent.ACTION_MY_PACKAGE_REPLACED.equals(in.getAction())) {
            if (p.getBoolean(QUIET, false)) {
                p.edit().remove(QUIET).remove(TRIED).apply();
                tell(c, "My Hi Hi updated to " + mine(c), "It updated itself from your Hi Hi. Everything in the app stayed.", null);
            }
            return;
        }
        String version = in.getStringExtra("version");
        int status = in.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent confirm = in.getParcelableExtra(Intent.EXTRA_INTENT);
            if (confirm == null) return;
            confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            if (inUse()) {
                try {
                    c.startActivity(confirm);                     // asked from the window: Android's own Update
                    return;
                } catch (RuntimeException ignored) {
                    // fall through to the notification
                }
            }
            tell(c, "My Hi Hi " + (version == null ? "" : version + " ") + "is ready",
                    "Tap to update. Android asks this time.", PendingIntent.getActivity(c, 5, confirm,
                            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
        } else if (status != PackageInstaller.STATUS_SUCCESS) {
            p.edit().remove(QUIET).apply();
            if (inUse()) {
                String why = in.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
                android.widget.Toast.makeText(c, "Couldn't update: " + (why == null ? "Android said no." : why),
                        android.widget.Toast.LENGTH_LONG).show();
            }
        }
    }

    private static void tell(Context c, String title, String text, PendingIntent tap) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(CHANNEL, "App updates", NotificationManager.IMPORTANCE_LOW));
        Notification.Builder n = new Notification.Builder(c, CHANNEL).setSmallIcon(R.drawable.stat)
                .setContentTitle(title).setContentText(text).setAutoCancel(true);
        if (tap != null) n.setContentIntent(tap);
        nm.notify("update", 4, n.build());
    }
}
