package xyz.hihilabs.own;

import android.content.Context;
import android.webkit.CookieManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.util.HashMap;
import java.util.Map;

/** Ideas for your own Hi Hi, sent as the signed-in window would; kept on the phone until they get there. */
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
        return flush(context) == 0 ? "Added to your ideas" : "Kept on this phone. It goes when your Hi Hi is reachable "
                + "and you are signed in.";
    }

    /** Sends what waits; returns how many are still here. */
    static int flush(Context context) throws Exception {
        Vault vault = new Vault(context, "mine.bin");
        JSONArray waiting = queue(vault);
        String home = address(context);
        if (waiting.length() == 0 || home == null) return waiting.length();
        String cookie = CookieManager.getInstance().getCookie(home);
        Map<String, String> headers = new HashMap<>();
        headers.put("X-Hihi", "1");
        if (cookie != null) headers.put("Cookie", cookie);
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
