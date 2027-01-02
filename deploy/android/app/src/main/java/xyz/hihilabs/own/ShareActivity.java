package xyz.hihilabs.own;

import android.content.Intent;
import android.os.Bundle;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Where a shared thing goes: your own ideas or notes, a locked board, or one person. It comes from another
 * app's Share menu (text or a link) or from the Share buttons in your Loyd. Nothing is sent until
 * a destination is tapped.
 */
public class ShareActivity extends Screen {
    static final String IDEA = "idea", ALL = "all";      // JSON from the Loyd window
    private static final Pattern LINK = Pattern.compile("https?://\\S+");

    private final JSONArray ideas = new JSONArray();      // {title, thought, link}
    private boolean fromWindow, whole;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        try {
            read(getIntent());
        } catch (JSONException e) {
            finish();
            return;
        }
        if (ideas.length() == 0) {
            Toast.makeText(this, "Only text and links can be shared here for now.", Toast.LENGTH_LONG).show();
            finish();
            return;
        }
        choose();
    }

    private void read(Intent in) throws JSONException {
        String one = in.getStringExtra(IDEA), all = in.getStringExtra(ALL);
        if (one != null) {
            fromWindow = true;
            ideas.put(new JSONObject(one));
        } else if (all != null) {
            fromWindow = whole = true;
            JSONArray rows = new JSONArray(all);
            for (int i = 0; i < rows.length(); i++) ideas.put(rows.getJSONObject(i));
        } else if (Intent.ACTION_SEND.equals(in.getAction())) {
            CharSequence shared = in.getCharSequenceExtra(Intent.EXTRA_TEXT);
            if (shared == null || shared.toString().trim().isEmpty()) return;
            String words = shared.toString().trim(), link = "", title = in.getStringExtra(Intent.EXTRA_SUBJECT);
            Matcher m = LINK.matcher(words);
            if (m.find()) {
                link = m.group();
                words = (words.substring(0, m.start()) + words.substring(m.end())).trim();
            }
            ideas.put(new JSONObject().put("title", title == null ? "" : title).put("thought", words).put("link", link));
        }
    }

    private static String words(JSONObject idea) {
        String title = idea.optString("title"), thought = idea.optString("thought");
        if (title.isEmpty() || thought.startsWith(title)) return thought;
        return thought.isEmpty() ? title : title + "\n" + thought;
    }

    private void choose() {
        page(whole ? "Share " + ideas.length() + " ideas" : "Share");
        JSONObject first = ideas.optJSONObject(0);
        if (!whole) say(words(first) + (first.optString("link").isEmpty() ? "" : "\n" + first.optString("link")), 15)
                .setMaxLines(8);
        if (whole) say("They get a copy of your ideas as they are now. Later changes don't follow.", 14);
        if (!fromWindow && Own.address(this) != null) button("Keep in my ideas", () -> App.run(this,
                () -> Own.add(this, first.optString("title"), first.optString("thought"), first.optString("link")),
                this::done));
        if (!fromWindow && Own.address(this) != null) button("Keep as a note", () -> App.run(this,
                () -> Own.note(this, first.optString("title"), (first.optString("thought")
                        + (first.optString("link").isEmpty() ? "" : "\n" + first.optString("link"))).trim()),
                this::done));
        String place = Site.host(this);
        if (!fromWindow && place != null) button("Send to " + place, () -> App.run(this, () -> {
            String text = first.optString("thought") + (first.optString("link").isEmpty() ? "" : "\n" + first.optString("link"));
            return Site.share(this, first.optString("title"), text.trim());
        }, page -> {                                        // the place's own page finishes it, in its window
            startActivity(new Intent(this, MainActivity.class).putExtra(MainActivity.PLACE_PAGE, page)
                    .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
            finish();
        }));
        App.run(this, () -> {
            Locked l = App.locked(this);
            if (!l.ready()) return null;
            List<Locked.Board> all = new java.util.ArrayList<>();
            for (Locked one : App.all(this)) {
                if (!one.ready()) continue;
                try {
                    one.sync();
                } catch (java.io.IOException offline) {
                    // the boards and people already on the phone will do; the note waits in the outbox
                }
                all.addAll(one.boards());
            }
            return new Object[]{all, l.people()};
        }, got -> {
            if (got == null) {
                say("To send it encrypted to someone, set up rooms first.", 15);
                button("Set up rooms", () -> {
                    startActivity(new Intent(this, BoardsActivity.class));
                    finish();
                });
                return;
            }
            @SuppressWarnings("unchecked") List<Locked.Board> boards = (List<Locked.Board>) got[0];
            @SuppressWarnings("unchecked") List<Locked.Person> people = (List<Locked.Person>) got[1];
            say("Send to a person, encrypted", 18);
            int shown = 0;
            for (Locked.Person p : people) {
                if (!p.verified) continue;
                shown++;
                button(p.name, () -> send(l -> l.boardFor(p.id), p.name, null));
            }
            if (shown == 0) button("Check someone's code first", () -> {
                startActivity(new Intent(this, BoardsActivity.class));
                finish();
            });
            say(whole ? "Or put them in a room" : "Or put it in a room", 18);
            for (Locked.Board b : boards)
                if (!b.needsKey) button(b.name, () -> send(l -> b.id, b.name, b.id));
            if (whole) button("A new room for these", () -> send(
                    l -> l.createBoard("Ideas " + LocalDate.now()), "a new room. Add people to it in Rooms", null));
        });
    }

    private interface Target { String board(Locked l) throws Exception; }

    /** on: the board it goes to, so its own server carries it; null for the first server. */
    private void send(Target target, String name, String on) {
        App.run(this, () -> {
            Locked l = on == null ? App.locked(this) : App.holding(this, on);
            String board = target.board(l);
            for (int i = 0; i < ideas.length(); i++) {
                JSONObject idea = ideas.getJSONObject(i);
                l.write(board, words(idea), idea.optString("link"), null, Instant.now().toString());
            }
            try {
                return l.flush() == 0 ? "Sent to " + name : "Kept on this phone for " + name + ". It goes later.";
            } catch (java.io.IOException offline) {
                return "Kept on this phone for " + name + ". It goes when you're back online.";
            }
        }, this::done);
    }

    private void done(String message) {
        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
        finish();
    }
}
