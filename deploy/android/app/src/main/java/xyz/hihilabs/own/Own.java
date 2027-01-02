package xyz.hihilabs.own;

import android.content.Context;
import android.webkit.CookieManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.util.HashMap;
import java.util.Map;

/**
 * Ideas, events and reminders for your own Loyd, sent as the signed-in window would; kept on the phone
 * until they get there.
 */
final class Own {
    static String address(Context context) {
        return context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE).getString("address", null);
    }

    private static JSONArray queue(Vault vault) throws Exception {
        String saved = vault.load();
        return saved == null ? new JSONArray() : new JSONArray(saved);
    }

    /** Call inside App.run. Returns what to tell the person. */
    static String add(Context context, String title, String thought, String link) throws Exception {
        Vault vault = new Vault(context, "mine.bin");
        JSONArray waiting = queue(vault);
        waiting.put(new JSONObject().put("title", title).put("thought", thought).put("link", link));
        vault.save(waiting.toString());
        return flush(context) == 0 ? "Added to your ideas" : "Kept on this phone. It goes when your Loyd is reachable "
                + "and you are signed in.";
    }

    /**
     * A note of your own (the window's Notes, in no project: only you see it), from the share sheet or
     * the quick jot. Kept on the phone until your Loyd takes it. Call inside App.run.
     */
    static String note(Context context, String title, String text) throws Exception {
        Vault vault = new Vault(context, "notes.bin");
        JSONArray waiting = queue(vault);
        waiting.put(new JSONObject().put("title", title).put("text", text));
        vault.save(waiting.toString());
        String[] problem = new String[1];
        int left = flushNotes(context, problem);
        if (problem[0] != null) return problem[0];
        return left == 0 ? "Added to your notes" : "Kept on this phone. It goes to your notes when your Loyd is "
                + "reachable and you are signed in.";
    }

    /** Sends the notes that wait; returns how many are still here. One your Loyd turned down is dropped. */
    static int flushNotes(Context context, String[] problem) throws Exception {
        Vault vault = new Vault(context, "notes.bin");
        JSONArray waiting = queue(vault);
        String home = address(context);
        if (waiting.length() == 0 || home == null) return waiting.length();
        Map<String, String> headers = headers(home);
        while (waiting.length() > 0) {
            JSONObject one = waiting.getJSONObject(0);
            JSONObject body = new JSONObject().put("title", one.optString("title")).put("text", one.optString("text"));
            Locked.Reply r;
            try {
                r = Wire.send("POST", home + "api/notes/save", headers, body.toString());
            } catch (IOException e) {
                break;
            }
            if (r.status == 401 || r.status == 429 || r.status >= 500) break;      // try again later
            if (r.status != 200 && problem != null) {
                String said = "Your Loyd said no.";
                try {
                    said = new JSONObject(r.body).optString("error", said);
                } catch (org.json.JSONException e) {
                    // not JSON: keep the plain words
                }
                problem[0] = "Not added: " + said;
            }
            waiting.remove(0);
            vault.save(waiting.toString());
        }
        return waiting.length();
    }

    /**
     * Asks your own Loyd to look at one link or file from a room (its /api/inspect). What is sent is only
     * what the person tapped Ask Loyd on. Call inside App.run. Returns {says, by, note, plain}.
     */
    static JSONObject inspect(Context context, JSONObject body) throws Exception {
        String home = address(context);
        if (home == null) throw new Locked.Refused("Set your own Loyd's address on the main screen first.", 400);
        Locked.Reply r;
        try {
            r = Wire.send("POST", home + "api/inspect", headers(home), body.toString(), 150000);
        } catch (IOException e) {
            throw new Locked.Refused("Your Loyd is out of reach right now.", 503);
        }
        JSONObject out;
        try {
            out = new JSONObject(r.body);
        } catch (org.json.JSONException e) {
            out = new JSONObject();
        }
        if (r.status == 401) throw new Locked.Refused("Open your Loyd on the main screen and sign in, then ask again.", 400);
        if (r.status == 404) throw new Locked.Refused("Your Loyd needs an update before it can look at things.", 400);
        if (r.status != 200) throw new Locked.Refused(out.optString("error", "Your Loyd said no."), 400);
        return out;
    }

    /**
     * Asks your own Loyd as the signed-in window would (the cookie the app's window holds), and gives
     * its answer or its own words for no. Call inside App.run.
     */
    static JSONObject ask(Context context, String method, String path, JSONObject body) throws Exception {
        String home = address(context);
        if (home == null) throw new Locked.Refused("This phone isn't signed in to a Loyd of your own yet.", 401);
        Locked.Reply r = Wire.send(method, home + path, headers(home), body == null ? null : body.toString());
        JSONObject out;
        try {
            out = new JSONObject(r.body);
        } catch (org.json.JSONException e) {
            throw new Locked.Refused("Your Loyd didn't answer that (" + r.status + ").", r.status);
        }
        if (r.status == 401) throw new Locked.Refused("Sign in to your Loyd on the app's first screen, then come back.", 401);
        if (r.status != 200) throw new Locked.Refused(out.optString("error", "Your Loyd said no (" + r.status + ")."), r.status);
        return out;
    }

    private static Map<String, String> headers(String home) {
        String cookie = CookieManager.getInstance().getCookie(home);
        Map<String, String> headers = new HashMap<>();
        headers.put("X-Hihi", "1");
        if (cookie != null) headers.put("Cookie", cookie);
        return headers;
    }

    /**
     * One of Loyd's tools on your own Loyd (add_event, set_reminder), as the window's own buttons call
     * them, after the person said yes on the phone. Call inside App.run. Returns what to tell the person.
     */
    static String call(Context context, String tool, JSONObject args, String done) throws Exception {
        Vault vault = new Vault(context, "calls.bin");
        JSONArray waiting = queue(vault);
        waiting.put(new JSONObject().put("name", tool).put("args", args));
        vault.save(waiting.toString());
        String[] problem = new String[1];
        int left = flushCalls(context, problem);
        if (problem[0] != null) return problem[0];
        return left == 0 ? done : "Kept on this phone. It goes when your Loyd is reachable and you are signed in.";
    }

    /**
     * Sends the tool calls that wait; returns how many are still here. A call your Loyd turned down
     * (a time already past, a Loyd without that tool) is dropped, and the last such answer goes in problem.
     */
    static int flushCalls(Context context, String[] problem) throws Exception {
        Vault vault = new Vault(context, "calls.bin");
        JSONArray waiting = queue(vault);
        String home = address(context);
        if (waiting.length() == 0 || home == null) return waiting.length();
        while (waiting.length() > 0) {
            JSONObject one = waiting.getJSONObject(0);
            JSONObject body = new JSONObject().put("place", "local").put("name", one.getString("name"))
                    .put("args", one.getJSONObject("args")).put("confirmed", true);
            Locked.Reply r;
            try {
                r = Wire.send("POST", home + "api/tool", headers(home), body.toString());
            } catch (IOException e) {
                break;
            }
            if (r.status == 401 || r.status == 403 || r.status == 429 || r.status >= 500) break;   // try again later
            String said = null;
            try {
                JSONObject answer = new JSONObject(r.body);
                String text = answer.optString("text", "");
                if (r.status != 200) said = answer.optString("error", "Your Loyd said no.");
                else if (text.startsWith("ERROR") || text.startsWith("DENIED")) said = text.replaceFirst("^(ERROR|DENIED): *", "");
                else if (answer.has("confirm")) said = "Your Loyd wanted a yes in the window first.";
            } catch (org.json.JSONException e) {
                if (r.status != 200) said = "Your Loyd said no.";
            }
            if (said != null && problem != null) problem[0] = "Not added: " + said;
            waiting.remove(0);
            vault.save(waiting.toString());
        }
        return waiting.length();
    }

    /** Sends what waits; returns how many ideas are still here. */
    static int flush(Context context) throws Exception {
        flushCalls(context, null);
        flushNotes(context, null);
        Vault vault = new Vault(context, "mine.bin");
        JSONArray waiting = queue(vault);
        String home = address(context);
        if (waiting.length() == 0 || home == null) return waiting.length();
        Map<String, String> headers = headers(home);
        while (waiting.length() > 0) {
            try {
                if (Wire.send("POST", home + "api/ideas/add", headers, waiting.getJSONObject(0).toString()).status != 200)
                    break;
            } catch (IOException e) {
                break;
            }
            waiting.remove(0);
            vault.save(waiting.toString());
        }
        return waiting.length();
    }
}
