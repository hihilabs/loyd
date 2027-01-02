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

    private static java.util.List<Locked> more;            // boards on other Loyds, beside the first one

    /** The phone's first board server. Call only from inside run(). */
    static Locked locked(Context context) throws Exception {
        if (locked == null) locked = new Locked(new Wire(), new Vault(context.getApplicationContext(), "locked.bin"));
        return locked;
    }

    private static android.content.SharedPreferences servers(Context c) {
        return c.getApplicationContext().getSharedPreferences("board_servers", Context.MODE_PRIVATE);
    }

    /** Every board server this phone is on, the first one first. Call only from inside run(). */
    static java.util.List<Locked> all(Context context) throws Exception {
        java.util.List<Locked> out = new java.util.ArrayList<>();
        out.add(locked(context));
        if (more == null) {
            more = new java.util.ArrayList<>();
            java.util.List<String> names = new java.util.ArrayList<>(servers(context).getStringSet("vaults",
                    new java.util.HashSet<>()));
            java.util.Collections.sort(names);
            for (String name : names) more.add(new Locked(new Wire(), new Vault(context.getApplicationContext(), name)));
        }
        out.addAll(more);
        return out;
    }

    /** The boards on this server, or null when the phone isn't on it. */
    static Locked on(Context context, String server) throws Exception {
        for (Locked l : all(context)) if (l.paired() && l.server().equals(server)) return l;
        return null;
    }

    /** Whichever server holds this board; the first one when none does yet. */
    static Locked holding(Context context, String board) throws Exception {
        return Locked.holding(all(context), board);
    }

    /**
     * Pairs with a board server and keeps every other one. The first server is used while the phone has
     * none; a new one gets the same person and keys as the first.
     */
    static Locked join(Context context, String server, String code, String label) throws Exception {
        return join(context, server, l -> l.pair(server, code, label));
    }

    /** The same, by a texted invite: a new person on that Loyd, named by themselves. */
    static Locked joinInvite(Context context, String server, String id, String secret, String fingerprint,
                             String name, String label) throws Exception {
        return join(context, server, l -> l.pairInvite(server, id, secret, fingerprint, name, label));
    }

    interface Pairing { void on(Locked l) throws Exception; }

    private static Locked join(Context context, String server, Pairing pairing) throws Exception {
        Locked first = locked(context);
        if (!first.paired() || first.server().equals(server)) {
            pairing.on(first);
            return first;
        }
        Locked there = null;
        for (Locked l : all(context)) if (l != first && l.server().equals(server)) there = l;
        boolean fresh = there == null;
        String name = "locked-" + java.util.UUID.randomUUID().toString().substring(0, 8) + ".bin";
        if (fresh) there = new Locked(new Wire(), new Vault(context.getApplicationContext(), name));
        pairing.on(there);
        if (first.ready()) there.adopt(first);
        if (fresh) {
            java.util.Set<String> names = new java.util.HashSet<>(servers(context).getStringSet("vaults", new java.util.HashSet<>()));
            names.add(name);
            servers(context).edit().putStringSet("vaults", names).apply();
            more.add(there);
        }
        return there;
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

    /** Work a page does by itself, like looking for new notes: as run, but a failure shows nothing. */
    static <T> void softly(Activity activity, Work<T> work, Then<T> then, Runnable failed) {
        THREAD.execute(() -> {
            try {
                T value = work.run();
                MAIN.post(() -> {
                    if (activity.isDestroyed()) return;
                    try {
                        then.with(value);
                    } catch (Exception e) {
                        failed.run();
                    }
                });
            } catch (Exception e) {
                MAIN.post(() -> { if (!activity.isDestroyed()) failed.run(); });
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
