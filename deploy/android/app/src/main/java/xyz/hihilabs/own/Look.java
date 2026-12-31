package xyz.hihilabs.own;

import android.content.Context;
import android.content.res.Configuration;

import org.json.JSONObject;

/**
 * The colours of the window's themes (gui/app.css), for the app's own screens: locked boards, rooms,
 * sharing. The window tells the app which theme is on (MyHiHiLook in MainActivity); until it has,
 * the app follows the phone: Hi Hi night when it is dark, Lilac day when it is light.
 * Keep these in step with the theme blocks in gui/app.css.
 */
final class Look {
    final String id;
    final boolean dark;
    final int bg, pane, raise, line, text, soft, faint, accent, accent2, good, warn, bad, onAccent;

    private Look(String id, boolean dark, int bg, int pane, int raise, int line, int text, int soft, int faint,
                 int accent, int accent2, int good, int warn, int bad, int onAccent) {
        this.id = id; this.dark = dark; this.bg = bg; this.pane = pane; this.raise = raise; this.line = line;
        this.text = text; this.soft = soft; this.faint = faint; this.accent = accent; this.accent2 = accent2;
        this.good = good; this.warn = warn; this.bad = bad; this.onAccent = onAccent;
    }

    private static final Look[] ALL = {
        new Look("hihi", true, 0xFF120C1F, 0xFF17102A, 0xFF221838, 0xFF3A2B5C, 0xFFECE6F7, 0xFFB0A3CB, 0xFF8A7CA8,
                0xFFFF5FA8, 0xFF5FD4FF, 0xFF7EE0A1, 0xFFFFC46B, 0xFFFF7A7A, 0xFF22061A),
        new Look("teal", true, 0xFF050908, 0xFF0B1312, 0xFF13201E, 0xFF23403B, 0xFFE2F3F0, 0xFF9CC3BC, 0xFF76A098,
                0xFF2DD4BF, 0xFF8AB4FF, 0xFFB4E66B, 0xFFFFC46B, 0xFFFF7A7A, 0xFF03201C),
        new Look("lilac", false, 0xFFFBF8FF, 0xFFF3EDFB, 0xFFE8DFF6, 0xFFD3C6E8, 0xFF22173A, 0xFF504273, 0xFF6A5D8A,
                0xFFC2185B, 0xFF0B63A0, 0xFF146B40, 0xFF8A5300, 0xFFC0262D, 0xFFFFFFFF),
        new Look("seaglass", false, 0xFFF4FBF9, 0xFFE9F5F2, 0xFFD9EEE9, 0xFFB9D8D2, 0xFF0E2522, 0xFF36605A, 0xFF486D67,
                0xFF0F766E, 0xFF1F5BBF, 0xFF326C10, 0xFF8A5300, 0xFFB42318, 0xFFFFFFFF),
        new Look("paper", false, 0xFFFAF6EE, 0xFFF2EBDF, 0xFFE7DECE, 0xFFD4C8B2, 0xFF2A241C, 0xFF584E42, 0xFF685D50,
                0xFF9B2C63, 0xFF2B5AA0, 0xFF316A22, 0xFF8A5300, 0xFFB3261E, 0xFFFFFFFF),
    };

    private static final String PREFS = "look", KEY = "choice";

    private static Look find(String id, boolean dark) {
        for (Look l : ALL) if (l.id.equals(id) && l.dark == dark) return l;
        return null;
    }

    private static boolean night(Context c) {
        return (c.getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
    }

    /** The theme to draw with now: the window's choice, with "match" read against the phone's mode. */
    static Look of(Context c) {
        boolean dark = night(c);
        String darkId = "hihi", lightId = "lilac";
        try {
            JSONObject v = new JSONObject(c.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY, "{}"));
            String mode = v.optString("mode", "match");
            if (mode.equals("dark")) dark = true;
            else if (mode.equals("light")) dark = false;
            darkId = v.optString("dark", darkId);
            lightId = v.optString("light", lightId);
        } catch (Exception ignored) { /* nothing kept yet */ }
        Look l = find(dark ? darkId : lightId, dark);
        return l != null ? l : find(dark ? "hihi" : "lilac", dark);
    }

    /** Kept as the window sent it ({"mode", "dark", "light"}); anything else is ignored. */
    static void keep(Context c, String choice) {
        try {
            JSONObject v = new JSONObject(choice), kept = new JSONObject();
            String mode = v.optString("mode");
            if (!mode.equals("dark") && !mode.equals("light") && !mode.equals("match")) return;
            kept.put("mode", mode);
            if (find(v.optString("dark"), true) != null) kept.put("dark", v.optString("dark"));
            if (find(v.optString("light"), false) != null) kept.put("light", v.optString("light"));
            c.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(KEY, kept.toString()).apply();
        } catch (Exception ignored) { /* not a choice */ }
    }
}
