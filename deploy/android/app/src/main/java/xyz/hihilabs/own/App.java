package xyz.hihilabs.own;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;

import java.io.IOException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** One thread does every network and vault call, so nothing runs over anything else. */
final class App {
    interface Work<T> { T run() throws Exception; }
    interface Then<T> { void with(T value) throws Exception; }

    private static final ExecutorService THREAD = Executors.newSingleThreadExecutor();
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static Locked locked;

    /** Call only from inside run(). */
    static Locked locked(Context context) throws Exception {
        if (locked == null) locked = new Locked(new Wire(), new Vault(context.getApplicationContext(), "locked.bin"));
        return locked;
    }

    /** Work with no screen to answer to (a background sync): on the same one thread, failures kept quiet. */
    static void quietly(Work<?> work) {
        THREAD.execute(() -> {
            try {
                work.run();
            } catch (Exception ignored) {
                // offline or signed out: the next sync tries again
            }
        });
    }

    static <T> void run(Activity activity, Work<T> work, Then<T> then) {
        run(activity, work, then, null);
    }

    static <T> void run(Activity activity, Work<T> work, Then<T> then, Runnable failed) {
        THREAD.execute(() -> {
            try {
                T value = work.run();
                MAIN.post(() -> {
                    if (activity.isDestroyed()) return;
                    try {
                        then.with(value);
                    } catch (Exception e) {
                        tell(activity, e, failed);
                    }
                });
            } catch (Exception e) {
                MAIN.post(() -> { if (!activity.isDestroyed()) tell(activity, e, failed); });
            }
        });
    }

    static String why(Exception e) {
        if (e instanceof Locked.Refused) return e.getMessage();
        if (e instanceof IOException) return "Couldn't reach the server. Anything you wrote is kept and goes later.";
        return "Something went wrong: " + e.getClass().getSimpleName();
    }

    private static void tell(Activity activity, Exception e, Runnable failed) {
        new AlertDialog.Builder(activity).setMessage(why(e)).setPositiveButton("OK", null)
                .setOnDismissListener(d -> { if (failed != null) failed.run(); }).show();
    }
}
