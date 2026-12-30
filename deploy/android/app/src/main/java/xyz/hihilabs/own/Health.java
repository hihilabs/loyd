package xyz.hihilabs.own;

import android.content.Context;
import android.content.pm.PackageManager;
import android.health.connect.AggregateRecordsRequest;
import android.health.connect.AggregateRecordsResponse;
import android.health.connect.HealthConnectException;
import android.health.connect.HealthConnectManager;
import android.health.connect.LocalTimeRangeFilter;
import android.health.connect.datatypes.AggregationType;
import android.health.connect.datatypes.ExerciseSessionRecord;
import android.health.connect.datatypes.RestingHeartRateRecord;
import android.health.connect.datatypes.SleepSessionRecord;
import android.health.connect.datatypes.StepsRecord;
import android.os.Build;
import android.os.OutcomeReceiver;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executor;
import java.util.concurrent.TimeUnit;

/**
 * Daily totals from Health Connect, Android's own health store (built in from Android 14), for the
 * weekly report on your own Hi Hi: steps, sleep, resting heart rate and workout minutes for the
 * last eight days. Totals only, never the readings themselves. Uses the platform's own interface,
 * so the app needs no extra library. On Android 14 and later the phone counts steps itself once an
 * app may read them; sleep and heart rate come from a watch or app that writes to Health Connect.
 */
final class Health {
    static final String STEPS = "android.permission.health.READ_STEPS",
            SLEEP = "android.permission.health.READ_SLEEP",
            RESTING = "android.permission.health.READ_RESTING_HEART_RATE",
            EXERCISE = "android.permission.health.READ_EXERCISE",
            BACKGROUND = "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND";   // so the weekly sync can read too
    static final String[] READS = {STEPS, SLEEP, RESTING, EXERCISE};
    static final String[] NAMES = {"steps", "sleep_minutes", "resting_hr", "exercise_minutes"};
    private static final int DAYS = 8;
    private static final Executor NOW = Runnable::run;

    static boolean possible() { return Build.VERSION.SDK_INT >= 34; }

    /** What to ask for: the four reads, and reading while the app is closed where the phone has it. */
    static String[] asks() {
        return new String[]{STEPS, SLEEP, RESTING, EXERCISE, BACKGROUND};
    }

    static boolean allowed(Context c, String permission) {
        return c.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }

    static boolean anyAllowed(Context c) {
        if (!possible()) return false;
        for (String p : READS) if (allowed(c, p)) return true;
        return false;
    }

    /** {"status", "allowed", "days"}. Blocks for a few seconds at most: never on the main thread. */
    static JSONObject read(Context c) throws Exception {
        JSONObject out = new JSONObject();
        if (!possible()) return out.put("status", "old_android");
        HealthConnectManager hc = c.getSystemService(HealthConnectManager.class);
        if (hc == null) return out.put("status", "no_health_connect");
        JSONArray allowed = new JSONArray();
        for (int i = 0; i < READS.length; i++) if (allowed(c, READS[i])) allowed.put(NAMES[i]);
        out.put("allowed", allowed);
        if (allowed.length() == 0) return out.put("status", "not_allowed");
        out.put("status", "ok");
        LocalDate today = LocalDate.now();
        JSONArray days = new JSONArray();
        for (int back = DAYS - 1; back >= 0; back--) {
            LocalDate day = today.minusDays(back);
            JSONObject row = new JSONObject().put("day", day.toString());
            LocalDateTime start = day.atStartOfDay(), end = day.plusDays(1).atStartOfDay();
            if (allowed(c, STEPS)) put(row, "steps", total(hc, StepsRecord.STEPS_COUNT_TOTAL, start, end), 1);
            if (allowed(c, EXERCISE))
                put(row, "exercise_minutes", total(hc, ExerciseSessionRecord.EXERCISE_DURATION_TOTAL, start, end), 60_000);
            if (allowed(c, RESTING)) put(row, "resting_hr", total(hc, RestingHeartRateRecord.BPM_AVG, start, end), 1);
            if (allowed(c, SLEEP)) {                     // the night before this day: 6 PM to 6 PM
                LocalDateTime evening = day.minusDays(1).atTime(LocalTime.of(18, 0));
                put(row, "sleep_minutes", total(hc, SleepSessionRecord.SLEEP_DURATION_TOTAL, evening,
                        day.atTime(LocalTime.of(18, 0))), 60_000);
            }
            if (row.length() > 1) days.put(row);
        }
        return out.put("days", days);
    }

    private static void put(JSONObject row, String name, Long value, long per) throws Exception {
        if (value != null) row.put(name, value / per);
    }

    /** One total for one span, or null: nothing recorded, not allowed now (app in the background), or no answer. */
    private static Long total(HealthConnectManager hc, AggregationType<Long> type, LocalDateTime from, LocalDateTime to) {
        AggregateRecordsRequest<Long> ask = new AggregateRecordsRequest.Builder<Long>(
                new LocalTimeRangeFilter.Builder().setStartTime(from).setEndTime(to).build())
                .addAggregationType(type).build();
        Long[] got = {null};
        CountDownLatch done = new CountDownLatch(1);
        try {
            hc.aggregate(ask, NOW, new OutcomeReceiver<AggregateRecordsResponse<Long>, HealthConnectException>() {
                @Override
                public void onResult(AggregateRecordsResponse<Long> r) {
                    got[0] = r.get(type);
                    done.countDown();
                }

                @Override
                public void onError(HealthConnectException e) { done.countDown(); }
            });
            done.await(5, TimeUnit.SECONDS);
        } catch (RuntimeException | InterruptedException e) {
            return null;                                    // SecurityException and the like: skip this one
        }
        return got[0];
    }
}
