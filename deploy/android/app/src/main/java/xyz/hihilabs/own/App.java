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

    // ---- asking a Loyd to let this phone on (Add a Loyd), until it answers
    static final int ADDED = 0, ASKED = 1, NEEDS_CODE = 2;
    static final String WAITING = "waiting", NO = "no", GONE = "gone", STUCK = "stuck";
    private static org.json.JSONObject asks;

    /**
     * The asks this phone has out: a Loyd's address to {id, secret, state, why}. The secrets are what picks
     * an answer up, so they are kept sealed like the room keys. Call only from inside run().
     */
    static org.json.JSONObject asks(Context context) throws Exception {
        if (asks == null) {
            String saved = new Vault(context.getApplicationContext(), "asks.bin").load();
            asks = saved == null ? new org.json.JSONObject() : new org.json.JSONObject(saved);
        }
        return asks;
    }

    private static void saveAsks(Context context) throws Exception {
        new Vault(context.getApplicationContext(), "asks.bin").save(asks(context).toString());
    }

    /** What a Loyd says about itself before any sign-in, or null when nothing like a Loyd answers there. */
    static org.json.JSONObject hello(String server) throws IOException {
        Locked.Reply r = Wire.send("GET", server + "api/app", new java.util.HashMap<>(), null);
        try {
            org.json.JSONObject said = new org.json.JSONObject(r.body);
            return r.status == 200 && said.has("app") ? said : null;
        } catch (org.json.JSONException e) {
            return null;
        }
    }

    /**
     * One tap on a Loyd. Where it already knows me (the code typed, or my Tailscale login) this phone is on
     * it at once. Where it doesn't, it is asked to let me on and its owner answers; a Loyd too old to be
     * asked needs its code.
     */
    static int add(Context context, String server, String code, String label) throws Exception {
        Locked there = on(context, server);
        if (there != null && there.ready()) return ADDED;
        try {
            join(context, server, code, label);
            dropAsk(context, server, false);
            return ADDED;
        } catch (Locked.Refused e) {
            if (e.status != 403 || !code.trim().isEmpty()) throw e;
        }
        org.json.JSONObject said = hello(server);
        if (said == null) throw new Locked.Refused("Nothing like a Loyd answered at that address.", 404);
        if (!said.optBoolean("asks")) return NEEDS_CODE;
        String name = locked(context).myName().trim();
        String id = java.util.UUID.randomUUID().toString();
        byte[] secret = Crypto.random(32);
        dropAsk(context, server, true);                     // one ask to a Loyd: a second tap starts over
        Locked.ask(new Wire(), server, id, secret, name.isEmpty() ? "Someone" : name, label);
        asks(context).put(server, new org.json.JSONObject().put("id", id).put("secret", Crypto.b64(secret)).put("state", WAITING));
        saveAsks(context);
        return ASKED;
    }

    /** Takes an ask back (tell: and says so to that Loyd, when it can be reached). */
    static void dropAsk(Context context, String server, boolean tell) throws Exception {
        org.json.JSONObject a = asks(context).optJSONObject(server);
        if (a == null) return;
        if (tell && WAITING.equals(a.optString("state"))) try {
            Locked.askDrop(new Wire(), server, a.getString("id"), Crypto.unb64(a.getString("secret")));
        } catch (IOException | Locked.Refused e) {
            // out of reach: it runs out there by itself in a week
        }
        asks(context).remove(server);
        saveAsks(context);
    }

    /**
     * Looks at every ask still waiting. One answered yes becomes a Loyd on this phone, with my keys; a no is
     * kept to be shown. A Loyd out of reach just keeps waiting. Returns how many Loyds were added.
     */
    static int settle(Context context, String label) throws Exception {
        org.json.JSONObject all = asks(context);
        java.util.List<String> servers = new java.util.ArrayList<>();
        for (java.util.Iterator<String> it = all.keys(); it.hasNext(); ) servers.add(it.next());
        int in = 0;
        boolean changed = false;
        for (String server : servers) {
            org.json.JSONObject a = all.getJSONObject(server);
            if (!WAITING.equals(a.optString("state"))) continue;
            String id = a.getString("id");
            byte[] secret = Crypto.unb64(a.getString("secret"));
            try {
                String state = Locked.askState(new Wire(), server, id, secret);
                if (WAITING.equals(state)) continue;
                if ("in".equals(state)) {
                    join(context, server, l -> l.pairAsk(server, id, secret, label));
                    all.remove(server);
                    in++;
                } else a.put("state", NO.equals(state) ? NO : GONE);
                changed = true;
            } catch (IOException e) {
                // that Loyd is out of reach: ask again next time
            } catch (Locked.Refused e) {
                a.put("state", STUCK).put("why", e.getMessage());
                changed = true;
            }
        }
        if (changed) saveAsks(context);
        return in;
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
