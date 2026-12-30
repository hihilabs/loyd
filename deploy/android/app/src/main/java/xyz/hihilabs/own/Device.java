package xyz.hihilabs.own;

import android.app.AppOpsManager;
import android.app.usage.UsageEvents;
import android.app.usage.UsageStats;
import android.app.usage.UsageStatsManager;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Environment;
import android.os.Process;
import android.os.StatFs;
import android.os.SystemClock;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.LocalDate;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * How the phone itself is doing, for the weekly report: battery, storage, Android version and
 * security update, time since the last restart, and (with Usage access switched on) screen time
 * and the most used apps. None of it needs a permission except screen time.
 */
final class Device {
    private static final int DAYS = 8;

    static boolean usageAllowed(Context c) {
        AppOpsManager ops = c.getSystemService(AppOpsManager.class);
        int mode = Build.VERSION.SDK_INT >= 29
                ? ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), c.getPackageName())
                : ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), c.getPackageName());
        return mode == AppOpsManager.MODE_ALLOWED;
    }

    /** slow: also screen time and the most used apps (a few hundred milliseconds). */
    static JSONObject read(Context c, boolean slow) throws Exception {
        JSONObject out = new JSONObject();
        Intent b = c.registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        if (b != null) {
            int level = b.getIntExtra(BatteryManager.EXTRA_LEVEL, -1), scale = b.getIntExtra(BatteryManager.EXTRA_SCALE, 100);
            if (level >= 0 && scale > 0) out.put("battery", level * 100 / scale);
            out.put("charging", b.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0);
            int temp = b.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, Integer.MIN_VALUE);
            if (temp != Integer.MIN_VALUE) out.put("temp", temp / 10.0);
            out.put("health", health(b.getIntExtra(BatteryManager.EXTRA_HEALTH, 0)));
            if (Build.VERSION.SDK_INT >= 34) {
                int cycles = b.getIntExtra(BatteryManager.EXTRA_CYCLE_COUNT, -1);
                if (cycles > 0) out.put("cycles", cycles);
            }
        }
        StatFs disk = new StatFs(Environment.getDataDirectory().getPath());
        out.put("free_gb", Math.round(disk.getAvailableBytes() / 1e8) / 10.0);
        out.put("total_gb", Math.round(disk.getTotalBytes() / 1e8) / 10.0);
        out.put("android", Build.VERSION.RELEASE).put("patch", Build.VERSION.SECURITY_PATCH).put("model", Build.MODEL);
        out.put("up_hours", SystemClock.elapsedRealtime() / 3_600_000);
        boolean usage = usageAllowed(c);
        out.put("usage", usage);
        if (slow && usage && Build.VERSION.SDK_INT >= 28) {
            UsageStatsManager stats = c.getSystemService(UsageStatsManager.class);
            out.put("screen", screen(stats));
            out.put("apps", apps(c, stats));
        }
        return out;
    }

    private static String health(int h) {
        switch (h) {
            case BatteryManager.BATTERY_HEALTH_GOOD: return "good";
            case BatteryManager.BATTERY_HEALTH_OVERHEAT: return "overheating";
            case BatteryManager.BATTERY_HEALTH_DEAD: return "worn out";
            case BatteryManager.BATTERY_HEALTH_OVER_VOLTAGE: return "over voltage";
            case BatteryManager.BATTERY_HEALTH_COLD: return "too cold";
            case BatteryManager.BATTERY_HEALTH_UNSPECIFIED_FAILURE: return "failing";
            default: return "";
        }
    }

    private static long midnight(LocalDate day) {
        return day.atStartOfDay(ZoneId.systemDefault()).toInstant().toEpochMilli();
    }

    /** Minutes the screen was on, each day: from Android's own screen on and off events. */
    private static JSONArray screen(UsageStatsManager stats) throws Exception {
        LocalDate first = LocalDate.now().minusDays(DAYS - 1);
        long now = System.currentTimeMillis();
        Map<LocalDate, Long> on = new HashMap<>();
        UsageEvents events = stats.queryEvents(midnight(first), now);
        UsageEvents.Event e = new UsageEvents.Event();
        long since = -1;
        while (events.hasNextEvent()) {
            events.getNextEvent(e);
            if (e.getEventType() == UsageEvents.Event.SCREEN_INTERACTIVE) since = e.getTimeStamp();
            else if (e.getEventType() == UsageEvents.Event.SCREEN_NON_INTERACTIVE && since > 0) {
                add(on, since, e.getTimeStamp());
                since = -1;
            }
        }
        if (since > 0) add(on, since, now);
        JSONArray out = new JSONArray();
        for (LocalDate d = first; !d.isAfter(LocalDate.now()); d = d.plusDays(1))
            if (on.containsKey(d)) out.put(new JSONObject().put("day", d.toString()).put("minutes", on.get(d) / 60_000));
        return out;
    }

    /** Splits a screen-on span at midnight, so each day gets its own part. */
    private static void add(Map<LocalDate, Long> on, long from, long to) {
        while (from < to) {
            LocalDate day = java.time.Instant.ofEpochMilli(from).atZone(ZoneId.systemDefault()).toLocalDate();
            long cut = Math.min(to, midnight(day.plusDays(1)));
            on.merge(day, cut - from, Long::sum);
            from = cut;
        }
    }

    /** The three apps used most this past week, by name. The home screen and this app are left out. */
    private static JSONArray apps(Context c, UsageStatsManager stats) throws Exception {
        PackageManager pm = c.getPackageManager();
        Set<String> skip = new HashSet<>();
        skip.add(c.getPackageName());
        for (ResolveInfo r : pm.queryIntentActivities(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME), 0))
            skip.add(r.activityInfo.packageName);
        long now = System.currentTimeMillis();
        Map<String, UsageStats> all = stats.queryAndAggregateUsageStats(now - 7L * 86_400_000, now);
        List<UsageStats> used = new ArrayList<>();
        for (UsageStats s : all.values())
            if (!skip.contains(s.getPackageName()) && s.getTotalTimeInForeground() > 60_000) used.add(s);
        used.sort((x, y) -> Long.compare(y.getTotalTimeInForeground(), x.getTotalTimeInForeground()));
        JSONArray out = new JSONArray();
        for (UsageStats s : used) {
            if (out.length() == 3) break;
            String name;
            try {
                ApplicationInfo info = pm.getApplicationInfo(s.getPackageName(), 0);
                if ((info.flags & ApplicationInfo.FLAG_SYSTEM) != 0 && pm.getLaunchIntentForPackage(s.getPackageName()) == null)
                    continue;                               // system parts nobody opens on purpose
                name = pm.getApplicationLabel(info).toString();
            } catch (PackageManager.NameNotFoundException e) {
                continue;                                   // not visible to us: leave it out rather than show a code name
            }
            out.put(new JSONObject().put("name", name).put("minutes", s.getTotalTimeInForeground() / 60_000));
        }
        return out;
    }
}
