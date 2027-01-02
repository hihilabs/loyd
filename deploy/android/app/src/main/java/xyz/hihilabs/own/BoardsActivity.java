package xyz.hihilabs.own;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.text.style.UnderlineSpan;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.time.Instant;
import java.util.List;

/** The locked boards: notes only this app can read. Pair, keys, boards, people. The list reads as
 * cards, yours apart from those shared with you; a board reads as a room, with tabs for its talk,
 * hot links, files and people, and the box to write in kept at the bottom. */
public class BoardsActivity extends Screen {
    // Where Back goes: from a room's other tabs to its talk, from a room (or any other page) to the list.
    private static final String LIST = "list", BOARD = "board", TAB = "tab";
    static final String ROOM = "room", NEW_ROOM = "new_room";
    // A texted invite, opened from its link: the Loyd, the invite, its secret, the inviter's fingerprint.
    static final String JOIN_SERVER = "join_u", JOIN_ID = "join_j", JOIN_SECRET = "join_k", JOIN_FP = "join_f";
    private String[] join;
    private String at = LIST, board;
    // Opened from a project's front page: its room, or a room to make. Used once, on the first screen.
    private String roomBoard, place, project, projectName;
    private boolean newRoom;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        Intent in = getIntent();
        roomBoard = in.getStringExtra(ROOM);
        newRoom = in.getBooleanExtra(NEW_ROOM, false);
        place = in.getStringExtra(MainActivity.PLACE);
        project = in.getStringExtra(MainActivity.ID);
        projectName = in.getStringExtra(MainActivity.NAME);
        if (place == null || project == null) newRoom = false;
        if (in.getStringExtra(JOIN_ID) != null)
            join = new String[]{in.getStringExtra(JOIN_SERVER), in.getStringExtra(JOIN_ID), in.getStringExtra(JOIN_SECRET),
                    in.getStringExtra(JOIN_FP)};
        page("Rooms");
        if (join != null) joinScreen();
        else start();
    }

    /** The first screen once the boards are open: a project's room if one was asked for, else the list. */
    private void first() {
        String b = roomBoard;
        boolean make = newRoom;
        roomBoard = null;
        newRoom = false;
        if (make) makeRoom();
        else if (b != null) open(b);
        else list();
    }

    /** A room for a project is a new locked board on your own Loyd, tied to the project there. Boards
     * on other Loyds stay where they are: your own one is added beside them. */
    private void makeRoom() {
        at = BOARD;
        String home = Own.address(this);
        String name = projectName == null || projectName.trim().isEmpty() ? "Project room" : projectName.trim();
        App.run(this, () -> {
            Locked own = home == null ? null : App.on(this, home);
            return new Object[]{own != null && own.ready(), App.locked(this).server()};
        }, got -> {
            page("A room for " + name);
            if (home == null) {
                say("Rooms live on your own Loyd. Set its address on the main screen first.", 15);
                button("Back", this::list);
                return;
            }
            if (!(boolean) got[0]) {
                String elsewhere = (String) got[1];
                say((elsewhere.isEmpty() ? "" : "Your rooms are on " + Uri.parse(elsewhere).getHost()
                        + ", and they stay there. ") + "A project's room lives on your own Loyd, so add it to Rooms "
                        + "first. One tap; the same keys and recovery code work on both.", 15);
                button("Add my own Loyd", () -> addOwn(home, this::makeRoom));
                button("Not now", this::list);
                return;
            }
            say("A room for " + name + ": talk it over, keep its hot links in one place, and add friends. "
                    + "Sealed on each phone, so not even your Loyd can read it. Your tasks stay where they are.", 15);
            button("Make the room", () -> App.run(this, () -> {
                cur = App.on(this, home);
                return cur.createBoard(name);
            }, id -> startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP)
                    .putExtra(MainActivity.ROOM_MADE, id).putExtra(MainActivity.PLACE, place)
                    .putExtra(MainActivity.ID, project).putExtra(MainActivity.NAME, name))));
            button("Not now", this::list);
        });
    }

    /**
     * Puts your own Loyd beside the boards you have. Through Tailscale sign-in it needs no code; otherwise
     * the window (which is signed in) fetches a one-time code and hands it back, so there is nothing to type.
     */
    private void addOwn(String home, Runnable then) {
        App.run(this, () -> {
            try {
                App.join(this, home, "", Build.MODEL);
                return true;
            } catch (Locked.Refused e) {
                if (e.status == 403) return false;          // no Tailscale sign-in on this Loyd: ask the window
                throw e;
            }
        }, joined -> {
            if (joined) sync(then);
            else startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP)
                    .putExtra(MainActivity.PAIR_BOARDS, true).putExtra(MainActivity.PLACE, place)
                    .putExtra(MainActivity.ID, project).putExtra(MainActivity.NAME, projectName));
        });
    }

    /** Someone texted an invite: the friend says what to call them, and the link does the rest. */
    private void joinScreen() {
        String[] j = join;
        join = null;
        at = BOARD;
        String host = Uri.parse(j[0]).getHost();
        page("You're invited");
        say("Someone on " + host + " invited you to a room: notes sealed on each phone, so not even "
                + "their Loyd can read them. Rooms you have anywhere else stay as they are.", 15);
        EditText name = field("What should they call you?", InputType.TYPE_TEXT_FLAG_CAP_WORDS);
        button("Join", () -> {
            String n = name.getText().toString().trim();
            if (n.isEmpty()) {
                name.setError("A first name is enough.");
                return;
            }
            App.run(this, () -> {
                Locked l = App.joinInvite(this, j[0], j[1], j[2], j[3], n, Build.MODEL);
                cur = l;
                return l.ready() ? null : l.newKeys(false);
            }, code -> {
                if (code != null) codeScreen(code);         // a first board server: keys, shown once
                else sync(this::list);
            });
        });
        button("Not now", this::list);
    }

    /**
     * Invite someone by text. How the friend reaches this Loyd comes first, since a link they can't open is
     * no invite: someone with a Tailscale of their own (or none) gets a link that shares this machine with
     * them, made by the Loyd itself when it holds a Tailscale key (tailshare.py), else pasted here.
     */
    private boolean inviteOwn = true;

    private void inviteScreen(Locked.Board b) {
        at = TAB;
        App.run(this, () -> new Object[]{locked().invites(b.id), locked().server(), locked().share(), locked().shares(b.id)},
                got -> inviteDraw(b, got));
    }

    private void inviteDraw(Locked.Board b, Object[] got) {
        android.content.SharedPreferences prefs = getSharedPreferences("invites", MODE_PRIVATE);
        @SuppressWarnings("unchecked") List<Locked.Invite> open = (List<Locked.Invite>) got[0];
        String server = (String) got[1];
        org.json.JSONObject state = (org.json.JSONObject) got[2], shares = (org.json.JSONObject) got[3];
        boolean makes = state.optBoolean("on");
        page("Invite to " + b.name);
        say("You get a text to send: a link that works once, for a week. They tap it, install the Loyd app if they "
                + "need to, and say their name. They are let in by themselves: in seconds while Rooms is open "
                + "on this phone, else within about 15 minutes. The link stands in for comparing codes in person.", 15);
        head("How do they reach your Loyd?");
        tabs(new String[]{"Their own Tailscale, or none", "Can already open it"}, inviteOwn ? 0 : 1, new Runnable[]{
                () -> { inviteOwn = true; inviteDraw(b, got); }, () -> { inviteOwn = false; inviteDraw(b, got); }});
        EditText ts = null;
        if (!inviteOwn) {
            say("They are on your Tailscale, or this machine was shared with them before. They get the room link alone.", 14);
        } else if (makes) {
            say("Your Loyd makes their Tailscale link for this invite: a one-time link that shares "
                    + state.optString("device", "this machine") + " with them. They stay on their own Tailscale account.", 14);
            say("Unless your Tailscale access rules say otherwise, someone a machine is shared with can reach everything "
                    + "on it, not only Loyd. The Loyd window shows how to narrow it: a room, Invite.", 13);
        } else {
            say("They need a Tailscale share link for this machine. Your Loyd can make one for every invite: set that up "
                    + "once in the Loyd window (a room, Invite, then \"set that up once\").", 14);
            say("Or paste a share link you made: in Tailscale's admin page, Machines, your Loyd's row, Share.", 14);
            ts = field("Tailscale share link", InputType.TYPE_TEXT_VARIATION_URI);
            ts.setText(prefs.getString("share:" + server, ""));
        }
        final EditText pasted = ts;
        final boolean own = inviteOwn;
        button("Make an invite and text it", () -> {
            String share = pasted == null ? "" : pasted.getText().toString().trim();
            if (pasted != null) {
                if (share.isEmpty()) {
                    pasted.setError("Without a Tailscale link they can't open the room link.");
                    return;
                }
                if (!share.startsWith("https://")) {
                    pasted.setError("That needs to be a link starting https://");
                    return;
                }
                prefs.edit().putString("share:" + server, share).apply();
            }
            App.run(this, () -> {
                String[] made = locked().inviteWith(b.id);
                String with = share;
                if (own && makes) {
                    try {
                        with = locked().shareLink(b.id, made[0]);
                    } catch (Exception e) {                 // no share link, no invite: a link they can't open helps nobody
                        try {
                            locked().takeBack(b.id, made[0]);
                        } catch (Exception ignored) {
                        }
                        throw e;
                    }
                }
                return Locked.inviteText(b.name, made[1], with);
            }, text -> {
                startActivity(Intent.createChooser(new Intent(Intent.ACTION_SEND).setType("text/plain")
                        .putExtra(Intent.EXTRA_TEXT, text), "Send the invite"));
                inviteScreen(b);
            });
        });
        if (!open.isEmpty()) say("Open invites", 14);
        for (Locked.Invite v : open) {
            org.json.JSONObject sh = shares.optJSONObject(v.id);
            String tail = sh == null || v.used ? "" : "accepted".equals(sh.optString("state"))
                    ? " · Tailscale: accepted by " + sh.optString("by") : " · Tailscale: not accepted yet";
            say((v.bad ? "Someone used this one with keys that didn't come with your link. They were not let in."
                    : v.used ? "Used: letting them in" : "Not used yet") + tail + " · until " + v.expires.replaceFirst("T.*", ""), 14);
            actions("Take back", (Runnable) () -> App.run(this, () -> {
                locked().takeBack(b.id, v.id);
                return true;
            }, ok -> inviteScreen(b)));
        }
        button("Back", () -> members(b));
        whenLetIn(() -> inviteScreen(b));
    }

    // ---- Add a Loyd: the ones that can be found are listed, yours to add with a tap, others to ask
    /** One Loyd on the Add a Loyd page: what every Loyd this phone is on says about it, and where this phone stands with it. */
    static final class Spot {
        String address, name, owner = "";
        boolean mine, own, added, asks, found;
        String ask, why;            // where my ask there stands (App.WAITING, NO, GONE, STUCK), or null
    }

    private static Spot spot(java.util.Map<String, Spot> all, String address) {
        String key = address.toLowerCase(java.util.Locale.ROOT);
        Spot s = all.get(key);
        if (s == null) {
            s = new Spot();
            s.address = address;
            s.name = host(address);
            all.put(key, s);
        }
        return s;
    }

    /**
     * Everything the page lists, in the order it is shown: your own Loyd, your others, then other people's.
     * The Loyds this phone is on are asked which Loyds they can see (each asks the Tailscale on its own
     * computer); a phone can't look by itself. Call inside App.run.
     */
    static List<Spot> spots(android.content.Context c, boolean fresh, boolean[] sees) throws Exception {
        java.util.Map<String, Spot> all = new java.util.LinkedHashMap<>();
        String home = Own.address(c);
        for (Locked l : App.all(c)) {
            if (!l.paired()) continue;
            Spot here = spot(all, l.server());
            here.added = true;
            if (!l.ready()) continue;
            for (Locked.Board b : l.boards()) here.mine |= b.mine;      // I made a room there: only its own people can
            try {
                for (Locked.Near n : l.nearby(fresh, sees)) {
                    Spot s = spot(all, n.address);
                    s.found = true;
                    s.mine |= n.mine;
                    s.asks |= n.asks;
                    if (!n.name.isEmpty()) s.name = n.name;
                    if (!n.owner.isEmpty()) s.owner = n.owner;
                }
            } catch (java.io.IOException | Locked.Refused e) {
                // that Loyd is out of reach: the others still answer
            }
        }
        if (home != null) {
            Spot s = spot(all, home);
            s.own = s.mine = true;
        }
        org.json.JSONObject asked = App.asks(c);
        for (java.util.Iterator<String> it = asked.keys(); it.hasNext(); ) {
            String server = it.next();
            Spot s = spot(all, server);
            s.ask = asked.getJSONObject(server).optString("state");
            s.why = asked.getJSONObject(server).optString("why");
        }
        List<Spot> out = new java.util.ArrayList<>(all.values());
        java.util.Collections.sort(out, (a, b) -> a.own != b.own ? (a.own ? -1 : 1) : a.mine != b.mine ? (a.mine ? -1 : 1)
                : a.name.compareToIgnoreCase(b.name));
        return out;
    }

    private Runnable backTo;        // where Back goes from a page under Add a Loyd; any new page forgets it

    @Override
    void page(String title) {
        backTo = null;
        super.page(title);
    }

    private void addServer() { addServer(false, null); }

    /** said: one line about what just happened (Added, Asked), shown at the top. */
    private void addServer(boolean fresh, String said) {
        at = BOARD;
        page("Add a Loyd");
        up("Rooms", this::list);
        say("Looking for Loyds\u2026", 15);
        App.run(this, () -> {
            int in = App.settle(this, Build.MODEL);
            if (in > 0) for (Locked l : App.all(this)) if (l.ready()) try {
                l.sync();
            } catch (java.io.IOException offline) {
                // its rooms show once it is in reach
            }
            boolean[] sees = {false};
            return new Object[]{spots(this, fresh, sees), sees[0], in};
        }, got -> {
            @SuppressWarnings("unchecked") List<Spot> spots = (List<Spot>) got[0];
            drawAdd(spots, (boolean) got[1], (int) got[2] > 0 ? "You were let in. Its rooms are on this phone now." : said);
        }, this::list);
    }

    private List<Spot> found;       // what Add a Loyd last listed, to draw it again without asking around
    private boolean foundSees;

    private void drawAdd(List<Spot> spots, boolean sees, String said) {
        found = spots;
        foundSees = sees;
        page("Add a Loyd");
        up("Rooms", this::list);
        corner("Look again", () -> addServer(true, null));
        say("A Loyd is a computer that keeps rooms. Add one and its rooms sit beside the ones you have. You stay "
                + "one person on all of them, with the same keys and recovery code.", 15);
        if (said != null) notice(said);
        boolean more = false;
        for (int mine = 1; mine >= 0; mine--) {
            int n = 0;
            for (Spot s : spots) if (s.mine == (mine == 1)) n++;
            if (n == 0) continue;
            group(mine == 1 ? "Yours" : "Friends and others", mine == 1 ? look.accent : look.accent2, n);
            for (Spot s : spots) {
                if (s.mine != (mine == 1)) continue;
                boolean open = !s.added && s.ask == null;
                more |= open;
                boolean code = open && !s.mine && !s.asks;      // somebody else's, too old to be asked
                LinearLayout c = card(App.WAITING.equals(s.ask) ? look.warn : s.mine ? look.accent : look.accent2, true,
                        !open ? null : code ? (Runnable) () -> typed(spots, sees, s.address) : () -> add(s));
                title(c, s.name, !open ? null : s.mine ? "Add" : code ? "Type its code" : "Ask");
                tags(c, s.own ? "This phone's Loyd" : null, look.accent,
                        s.added ? "On this phone" : null, look.good,
                        App.WAITING.equals(s.ask) ? "Asked" : null, look.warn,
                        App.NO.equals(s.ask) ? "They said no" : App.GONE.equals(s.ask) ? "No answer" : App.STUCK.equals(s.ask) ? "Didn't work" : null, look.bad,
                        s.mine || s.owner.isEmpty() ? null : "from " + s.owner, look.accent2);
                String whose = s.owner.isEmpty() ? "Its owner" : s.owner;
                String line = s.added ? null
                        : App.WAITING.equals(s.ask) ? (s.mine ? "Say yes on " + s.name + ": in its window under Rooms, or on a phone that is "
                                + "already on it, under People and codes." : "Waiting for " + (s.owner.isEmpty() ? "its owner" : s.owner)
                                + " to say yes. Then they can add you to their rooms.")
                        : App.NO.equals(s.ask) ? whose + " said no to this phone."
                        : App.GONE.equals(s.ask) ? "Nobody answered within a week."
                        : App.STUCK.equals(s.ask) ? s.why
                        : s.mine ? "One tap. If it doesn't know this phone yet, it asks you to say yes there."
                        : code ? whose + " gives you a code from its window."
                        : whose + " says yes or no. After a yes they can add you to their rooms.";
                if (line != null) text(c, line, 13, look.soft).setPadding(0, dp(4), 0, 0);
                if (App.WAITING.equals(s.ask)) links(c, "Check now", (Runnable) () -> addServer(false, null),
                        "Take back", (Runnable) () -> forget(s, true));
                else if (s.ask != null && !s.added) links(c, s.asks || s.mine ? "Ask again" : null, (Runnable) () -> add(s),
                        "Forget", (Runnable) () -> forget(s, false));
            }
        }
        if (!more) say(sees ? "No other Loyds found right now. One that is switched off, or not on your Tailscale, won't show."
                : "Your other Loyds show up here by themselves once a Loyd this phone is on can see your Tailscale. "
                + "Until then, type the address.", 13);
        group("Not listed?", look.faint, 0);
        Button show = button("Type its address", () -> { });
        List<View> form = typeForm(null);
        if (more) for (View v : form) v.setVisibility(View.GONE);
        else show.setVisibility(View.GONE);
        show.setOnClickListener(v -> {
            show.setVisibility(View.GONE);
            for (View f : form) f.setVisibility(View.VISIBLE);
            form.get(0).requestFocus();
        });
    }

    /** The page again with the address already typed and the code box waiting: for a Loyd that wants its code. */
    private void typed(List<Spot> spots, boolean sees, String address) {
        page("Add a Loyd");
        up("Add a Loyd", () -> drawAdd(spots, sees, null));
        backTo = () -> drawAdd(spots, sees, null);
        say(host(address) + " wants a code. Its window gives one: Ideas, then Pair a phone. It works once, for 15 minutes.", 15);
        typeForm(address).get(1).requestFocus();
    }

    /** The address box, the code box, what the code is, and Add it. Returns them in that order. */
    private List<View> typeForm(String address) {
        EditText server = field("Address, like loyd.example.ts.net", InputType.TYPE_TEXT_VARIATION_URI);
        if (address != null) server.setText(address.replaceAll("^https://|/$", ""));
        EditText code = field("Code, if it shows one", InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        TextView help = say("A Loyd of yours on Tailscale needs no code. Any other gives you one in its window: Ideas, then "
                + "Pair a phone. With no code, this phone asks to be let on.", 13);
        Button go = main(button("Add it", () -> {
            String to = MainActivity.clean(server.getText().toString());
            if (to == null) {
                server.setError("That needs to be an https address.");
                return;
            }
            String typed = code.getText().toString();
            App.run(this, () -> App.add(this, to, typed, Build.MODEL), how -> {
                if (how == App.ADDED) sync(() -> addServer(false, "Added " + host(to) + ". Its rooms are on this phone now."));
                else if (how == App.ASKED) addServer(false, "Asked " + host(to) + ". It shows here once its owner says yes.");
                else code.setError("This Loyd wants a code. Its window gives one: Ideas, then Pair a phone.");
            });
        }));
        return java.util.Arrays.asList(server, code, help, go);
    }

    /** A tap on a Loyd in the list. Your own Loyd is signed in to already, so its window can hand a code over. */
    private void add(Spot s) {
        if (s.own) {
            addOwn(s.address, () -> addServer(false, "Added " + s.name + ". Its rooms are on this phone now."));
            return;
        }
        App.run(this, () -> App.add(this, s.address, "", Build.MODEL), how -> {
            if (how == App.ADDED) sync(() -> addServer(false, "Added " + s.name + ". Its rooms are on this phone now."));
            else if (how == App.ASKED) addServer(false, s.mine ? "Asked " + s.name + ". Say yes there and it shows up here."
                    : "Asked. " + (s.owner.isEmpty() ? "Its owner" : s.owner) + " says yes or no.");
            else typed(found, foundSees, s.address);        // a Loyd from before asks: its code is the way in
        });
    }

    private void forget(Spot s, boolean tell) {
        App.run(this, () -> {
            App.dropAsk(this, s.address, tell);
            return true;
        }, ok -> addServer(false, null));
    }

    private Locked cur;                 // the server of the board open now; the first one otherwise

    private Locked locked() throws Exception { return cur != null ? cur : App.locked(this); }

    /** Where this phone stands decides the first screen. */
    private void start() {
        App.run(this, () -> {
            Locked l = locked();
            if (!l.paired()) return 0;
            if (l.ready()) return 3;
            return l.needsRecovery() ? 2 : 1;
        }, step -> {
            if (step == 0) pairScreen();
            else if (step == 1) newKeysScreen();
            else if (step == 2) restoreScreen();
            else sync(this::first);
        }, this::pairScreen);
    }

    private void pairScreen() {
        page("Rooms");
        say("Notes here are sealed on your phone. The server that carries them cannot read them.\n\n"
                + "Your own Loyd can carry them: through Tailscale it needs no code, or type the one from "
                + "Ideas, then Pair a phone, in your Loyd window. On another room server, use the code it shows.", 15);
        String home = Own.address(this);
        if (home != null) button("Use my own Loyd", () -> App.run(this, () -> {
            locked().pair(home, "", Build.MODEL);
            return true;
        }, ok -> start()));
        EditText server = field("Room server", InputType.TYPE_TEXT_VARIATION_URI);
        server.setText(home != null ? home.replaceAll("^https://|/$", "") : "hihilabs.xyz");
        EditText code = field("Code, if it shows one", InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        button("Pair this phone", () -> {
            String address = MainActivity.clean(server.getText().toString());
            if (address == null) {
                server.setError("That needs to be an https address.");
                return;
            }
            String typed = code.getText().toString();
            App.run(this, () -> {
                locked().pair(address, typed, Build.MODEL);
                return true;
            }, ok -> start());
        });
    }

    private void newKeysScreen() {
        page("Make your keys");
        say("This makes the keys that open your rooms. You get a recovery code, shown once. "
                + "Without it, a lost phone means your notes are gone. Nobody can reset it for you.", 15);
        button("Make my keys", () -> App.run(this, () -> locked().newKeys(false), this::codeScreen));
    }

    private void codeScreen(String code) {
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        page("Your recovery code");
        say(code, 22).setTextIsSelectable(true);
        say("Write it down and keep it away from this phone.", 15);
        button("I have written it down", () -> {
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);
            sync(this::first);
        });
    }

    private void restoreScreen() {
        page("Welcome back");
        say("This account already has keys. Type your recovery code to open your rooms on this phone.", 15);
        EditText code = field("Recovery code", InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        button("Restore", () -> {
            String typed = code.getText().toString();
            App.run(this, () -> {
                locked().restore(typed);
                return true;
            }, ok -> sync(this::first));
        });
        button("I lost the code", () -> confirm("Start over with new keys? What you wrote in rooms "
                + "before can no longer be opened by you.", "Start over",
                () -> App.run(this, () -> locked().newKeys(true), this::codeScreen)));
    }

    /** Sync, then draw; with no signal, draw what the phone already has. */
    private void sync(Runnable draw) {
        App.run(this, () -> {
            App.settle(this, Build.MODEL);              // a Loyd that said yes to this phone joins the others
            App.locked(this).sync();
            for (Locked l : App.all(this)) {
                if (l == App.locked(this) || !l.ready()) continue;
                try {
                    l.sync();
                } catch (java.io.IOException offline) {
                    // that Loyd is out of reach: its boards show as they were
                }
            }
            return true;
        }, ok -> draw.run(), () -> {
            App.run(this, () -> App.locked(this).paired(), paired -> {
                if (paired) draw.run(); else pairScreen();
            });
        });
    }

    // ---- the list: your rooms, then rooms shared with you, each a card that says where it stands
    /** One room on the list, with what the card says under its name. */
    private static final class Row {
        Locked.Board b;
        String last;            // "Dexter wrote · today", or what it is waiting on
        boolean check;          // it opens once you compare codes with someone
    }

    private boolean askedRooms;

    private void list() {
        at = LIST;
        cur = null;
        boolean ask = !askedRooms;
        askedRooms = true;
        App.run(this, () -> {
            List<Row> rows = new java.util.ArrayList<>();
            int waiting = 0, servers = 0;
            boolean joining = false;
            for (Locked l : App.all(this)) {
                joining |= l.invited();
                if (!l.ready()) continue;
                servers++;
                waiting += l.waiting();
                if (ask) try {
                    l.rooms();                  // which rooms belong to a project, for the Project tag
                } catch (Exception e) {
                    // the tag shows as it was last known
                }
                for (Locked.Board b : l.boards()) {
                    Row r = new Row();
                    r.b = b;
                    int on = b.needsKey ? l.waitingOn(b.id) : 0;
                    r.check = on != 0;
                    r.last = r.check ? "Compare codes with " + l.person(on).name + " to open it"
                            : b.needsKey ? "Someone in it has to send you its key" : last(l, b.id);
                    rows.add(r);
                }
            }
            java.util.Collections.sort(rows, (a, b) -> a.b.name.compareToIgnoreCase(b.b.name));
            List<String> asking = new java.util.ArrayList<>(), asked = new java.util.ArrayList<>();
            for (Locked l : App.all(this)) if (l.ready()) for (Locked.Ask a : l.asking()) asking.add(a.name);
            org.json.JSONObject out = App.asks(this);
            for (java.util.Iterator<String> it = out.keys(); it.hasNext(); ) {
                String server = it.next();
                if (App.WAITING.equals(out.getJSONObject(server).optString("state"))) asked.add(host(server));
            }
            return new Object[]{rows, waiting, servers, joining, homes(), asking, asked};
        }, got -> {
            @SuppressWarnings("unchecked") List<Row> rows = (List<Row>) got[0];
            int waiting = (int) got[1];
            boolean several = (int) got[2] > 1;
            page("Rooms");
            corner("Refresh", () -> sync(this::list));
            List<View[]> cards = new java.util.ArrayList<>();      // {card, its group's name}
            List<String> names = new java.util.ArrayList<>();
            EditText find = null;
            TextView deep = null;
            if (!rows.isEmpty()) {
                find = entry(null, "Search rooms and notes", 0);
                find.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_SEARCH);
                LinearLayout.LayoutParams wide = new LinearLayout.LayoutParams(-1, -2);
                wide.setMargins(0, dp(6), 0, dp(6));
                column.addView(find, wide);
                final EditText words = find;
                deep = link(column, "", look.accent2, () -> search(words.getText().toString()));
                deep.setVisibility(View.GONE);
                find.setOnEditorActionListener((v, action, key) -> {
                    search(words.getText().toString());
                    return true;
                });
            }
            if (waiting > 0) notice(waiting == 1 ? "1 note waiting to be sent" : waiting + " notes waiting to be sent");
            if ((boolean) got[3]) notice("You're waiting to be let in to the room you were invited to. It opens here by itself. "
                    + "If it takes more than a minute, ask the person who invited you to open their Loyd.");
            @SuppressWarnings("unchecked") List<String> asking = (List<String>) got[5], asked = (List<String>) got[6];
            if (!asking.isEmpty()) notice(String.join(", ", asking) + (asking.size() == 1 ? " asks" : " ask")
                    + " to connect to your Loyd. Tap to answer.").setOnClickListener(v -> people());
            if (!asked.isEmpty()) notice("Waiting for a yes from " + String.join(", ", asked) + ". Tap to see.")
                    .setOnClickListener(v -> addServer());
            if (rows.isEmpty()) say("No rooms yet. Make one here, or open an invite link a friend sent you.", 15);
            // Grouped by who can read them, which is what you need to know before you write: private
            // (only you), shared (others are in it), and yours where an older sync never said who is in it.
            int[] kinds = {Locked.Board.PRIVATE, Locked.Board.SHARED, Locked.Board.UNKNOWN};
            for (int kind : kinds) {
                int n = 0;
                for (Row r : rows) if (r.b.level() == kind) n++;
                if (n == 0) continue;
                int lv = kind == Locked.Board.SHARED ? look.accent2 : look.accent;
                TextView head = group(kind == Locked.Board.PRIVATE ? "Private" : kind == Locked.Board.SHARED ? "Shared" : "Yours", lv, n);
                for (Row r : rows) {
                    Locked.Board b = r.b;
                    if (b.level() != kind) continue;
                    // The edge says which: dots in the main colour for private, stripes in the second for shared, plain amber when it can't open yet.
                    LinearLayout c = card(b.needsKey ? look.warn : lv, true, () -> open(b.id));
                    edge(c, b.needsKey ? look.warn : lv, b.needsKey || kind == Locked.Board.UNKNOWN ? SOLO : kind == Locked.Board.PRIVATE ? PRIVATE : SHARED);
                    title(c, b.name, b.unseen > 0 ? b.unseen + " new" : null);
                    tags(c, !b.needsKey ? null : r.check ? "Needs a check" : "Waiting for its key", look.warn,
                            kind == Locked.Board.PRIVATE ? "Private" : kind == Locked.Board.SHARED ? (b.people > 1 ? "Shared \u00b7 " + b.people + " people" : "Shared") : null, lv,
                            b.mine ? null : "from " + b.from, look.accent2,
                            several ? host(b.server) : null, look.soft,
                            b.project ? "Project" : null, look.good);
                    text(c, r.last, 12, look.faint).setPadding(0, dp(4), 0, 0);
                    cards.add(new View[]{(View) c.getParent(), head});
                    names.add(b.name.toLowerCase(java.util.Locale.ROOT));
                }
            }
            // One main thing to do here. Its name box shows once it is asked for.
            // With several Loyds there is a button for each, your own first: a room lives on one Loyd, and you say which.
            @SuppressWarnings("unchecked") List<String> homes = (List<String>) got[4];
            EditText name = field("New room's name", InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
            List<Button> create = new java.util.ArrayList<>();
            for (String home : homes) {
                Button b = button(homes.size() > 1 ? "Make it on " + host(home) : "Make the room", () -> {
                    String n = name.getText().toString().trim();
                    if (n.isEmpty()) {
                        name.setError("Give it a name first.");
                        return;
                    }
                    App.run(this, () -> {
                        Locked l = App.on(this, home);
                        if (l == null || !l.ready()) throw new Locked.Refused("This phone isn't on that Loyd any more.", 404);
                        cur = l;
                        return l.createBoard(n);
                    }, this::open);
                });
                create.add(create.isEmpty() ? main(b) : b);
            }
            Button make = main(button("+  New room", () -> { }));
            name.setVisibility(View.GONE);
            for (Button b : create) b.setVisibility(View.GONE);
            make.setOnClickListener(v -> {
                make.setVisibility(View.GONE);
                name.setVisibility(View.VISIBLE);
                for (Button b : create) b.setVisibility(View.VISIBLE);
                name.requestFocus();
                getSystemService(android.view.inputmethod.InputMethodManager.class).showSoftInput(name, 0);
            });
            group("More", look.faint, 0);
            quiet("People and codes", this::people, "Add a Loyd", this::addServer);
            whenLetIn(this::list);
            if (find == null) return;
            final TextView notes = deep;
            // Typing narrows the rooms by name; the line under the box looks inside the notes.
            find.addTextChangedListener(new android.text.TextWatcher() {
                public void beforeTextChanged(CharSequence s, int a, int b, int c) { }
                public void onTextChanged(CharSequence s, int a, int b, int c) { }

                public void afterTextChanged(android.text.Editable typed) {
                    String q = typed.toString().trim().toLowerCase(java.util.Locale.ROOT);
                    java.util.Set<View> shown = new java.util.HashSet<>();
                    for (int k = 0; k < cards.size(); k++) {
                        boolean fits = names.get(k).contains(q);
                        cards.get(k)[0].setVisibility(fits ? View.VISIBLE : View.GONE);
                        if (fits) shown.add(cards.get(k)[1]);
                    }
                    for (View[] c : cards) c[1].setVisibility(shown.contains(c[1]) ? View.VISIBLE : View.GONE);
                    notes.setText("Search notes for \u201c" + typed.toString().trim() + "\u201d");
                    notes.setVisibility(q.isEmpty() ? View.GONE : View.VISIBLE);
                }
            });
        });
    }

    /** What a room's card says under its name: who wrote last and when. Read on this phone; no server is asked. */
    private static String last(Locked l, String board) throws Exception {
        List<Locked.Item> items = l.items(board);
        for (int i = items.size() - 1; i >= 0; i--) {
            Locked.Item it = items.get(i);
            if (it.pin() && !it.unreadable) continue;
            String who = l.person(it.author).name;
            return who + (it.isFile() ? " added a file" : " wrote") + (it.waiting ? " \u00b7 waiting to be sent" : " \u00b7 " + when(it.at));
        }
        return "Nothing written yet";
    }

    /** A day as people say it: today, yesterday, Jan 1. */
    static String when(String at) {
        try {
            java.time.ZoneId here = java.time.ZoneId.systemDefault();
            java.time.LocalDate day = Instant.parse(at).atZone(here).toLocalDate(), today = java.time.LocalDate.now(here);
            if (day.equals(today)) return "today";
            if (day.equals(today.minusDays(1))) return "yesterday";
            return day.format(java.time.format.DateTimeFormatter.ofPattern(day.getYear() == today.getYear() ? "MMM d" : "MMM d, yyyy",
                    java.util.Locale.getDefault()));
        } catch (RuntimeException e) {
            return at.length() < 10 ? "" : at.substring(0, 10);
        }
    }

    /** The Loyds a new room can live on: every one this phone has its keys on, your own Loyd first. */
    private List<String> homes() throws Exception {
        List<String> ready = new java.util.ArrayList<>();
        for (Locked l : App.all(this)) if (l.ready()) ready.add(l.server());
        return Locked.ownFirst(ready, Own.address(this));
    }

    /** A Loyd by its short name: tokyo7, not the whole address. */
    private static String host(String server) {
        String h = Uri.parse(server).getHost();
        return h == null ? server : h.replaceFirst("\\..*", "");
    }

    private void search(String words) {
        if (words.trim().isEmpty()) return;
        at = BOARD;
        App.run(this, () -> {
            List<Locked.Item> found = new java.util.ArrayList<>();
            java.util.Map<String, String> rooms = new java.util.HashMap<>();
            for (Locked l : App.all(this)) {
                if (!l.ready()) continue;
                found.addAll(l.search(words));
                for (Locked.Board b : l.boards()) rooms.put(b.id, b.name);
            }
            return new Object[]{found, rooms};
        }, got -> {
            @SuppressWarnings("unchecked") List<Locked.Item> found = (List<Locked.Item>) got[0];
            @SuppressWarnings("unchecked") java.util.Map<String, String> rooms = (java.util.Map<String, String>) got[1];
            page(found.isEmpty() ? "Nothing found" : "Found " + found.size());
            up("Rooms", this::list);
            say("Notes with \u201c" + words.trim() + "\u201d. Searched on this phone: no Loyd can read them.", 14);
            for (Locked.Item it : found) {
                LinearLayout c = card(0, true, () -> open(it.board));
                text(c, clip(line(it), 160), 15, it.unreadable ? look.faint : look.text);
                tags(c, rooms.get(it.board), look.accent, when(it.at), look.soft);
            }
        });
    }

    private static String line(Locked.Item it) {
        if (it.unreadable) return "(can't be opened on this phone)";
        if (it.pin()) return (it.title.isEmpty() ? it.text : it.title) + "\n" + it.url;
        if (it.url.isEmpty() || it.text.contains(it.url)) return it.text.isEmpty() ? it.url : it.text;
        return it.text.isEmpty() ? it.url : it.text + "\n" + it.url;
    }

    private static String clip(String words, int most) {
        String one = words.replace('\n', ' ').trim();
        return one.length() > most ? one.substring(0, most - 1).trim() + "…" : one;
    }

    /** What a hot link's button says: its name, or the site it goes to. A button says what it does. */
    private static String label(Locked.Item pin) {
        if (pin.button()) return (Locked.CALL.equals(pin.act) ? "Call " : Locked.MAP.equals(pin.act) ? "Directions: " : "Text ")
                + pin.title;
        if (!pin.title.isEmpty()) return pin.title;
        String host = Uri.parse(pin.url).getHost();
        return host == null ? pin.url : host.replaceFirst("^www\\.", "");
    }

    // ---- one board, read as a room: hot links at the top, then the talk, replies under what they answer
    private String replyTo, editing;

    private void open(String id) {
        if (!id.equals(board)) {
            replyTo = null;
            editing = null;
        }
        board = id;
        at = BOARD;
        App.run(this, () -> read(id), got -> draw(id, got));
    }

    /** What a room's page shows, as this phone has it. */
    private Object[] read(String id) throws Exception {
        // The list shows rooms from every Loyd this phone is on, so open each on the Loyd that holds it.
        // Everything done inside the room (write, pin, people, files) then goes there too, until the list.
        cur = App.holding(this, id);
        Locked l = cur;
        l.seen(id);
        Rooms.clear(this, id);
        Locked.Room room = Locked.room(l.items(id));
        java.util.Map<Integer, String> names = new java.util.HashMap<>();
        for (Locked.Item it : room.byId.values()) if (!names.containsKey(it.author)) names.put(it.author, l.person(it.author).name);
        Locked.Board found = null;
        for (Locked.Board b : l.boards()) if (b.id.equals(id)) found = b;
        if (found == null) throw new Locked.Refused("That room isn't there any more.", 404);
        int on = l.waitingOn(id);
        return new Object[]{found, room, names, on == 0 ? null : l.person(on), l.roomOf(id), l.me(), l.mark(id)};
    }

    private void draw(String id, Object[] got) {
        Locked.Board b = (Locked.Board) got[0];
        Locked.Room room = (Locked.Room) got[1];
        @SuppressWarnings("unchecked") java.util.Map<Integer, String> names = (java.util.Map<Integer, String>) got[2];
        Locked.Person check = (Locked.Person) got[3];
        org.json.JSONObject of = (org.json.JSONObject) got[4];
        int myId = (int) got[5];
        nLinks = room.pins.size();
        nFiles = 0;
        for (Locked.Item it : room.byId.values()) if (it.isFile()) nFiles++;
        mark = (String) got[6];
        frame = frame(got);
        note = null;
        page(b.name);
        top(b, 0);
        if (of != null) link(column, "Open the project: " + of.optString("name") + " \u203a", look.good, () -> {
            startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP)
                    .putExtra(MainActivity.OPEN, true).putExtra(MainActivity.PLACE, of.optString("place"))
                    .putExtra(MainActivity.ID, of.optString("project")).putExtra(MainActivity.NAME, of.optString("name")));
        });
        if (b.needsKey && check != null) {
            notice("To open this room, compare codes with " + check.name + " first.");
            main(button("Check " + check.name, () -> verify(check)));
        } else if (b.needsKey) {
            notice("Waiting for someone in this room to send you its key.");
        }
        if (!room.pins.isEmpty()) {
            boolean buttons = false;
            for (Locked.Item p : room.pins) buttons |= p.button();
            group(buttons ? "Hot links and buttons" : "Hot links", look.accent2, 0);
            List<String> labels = new java.util.ArrayList<>();
            List<Runnable> taps = new java.util.ArrayList<>();
            for (Locked.Item p : room.pins) {
                labels.add(label(p));
                taps.add(() -> tap(p));
            }
            tiles(labels, taps);
        }
        talk = new LinearLayout(this);              // filled again by itself when something arrives (fresh)
        talk.setOrientation(LinearLayout.VERTICAL);
        column.addView(talk, new LinearLayout.LayoutParams(-1, -2));
        fill(id, got);
        Locked.Item changing = editing == null ? null : room.byId.get(editing);
        if (changing != null && (changing.author != myId || changing.unreadable || changing.isFile())) changing = null;
        Locked.Item answering = replyTo == null || changing != null ? null : room.byId.get(replyTo);
        LinearLayout above = null;
        if (changing != null) {
            above = new LinearLayout(this);
            above.setGravity(android.view.Gravity.CENTER_VERTICAL);
            TextView what = text(above, "Editing your note: " + clip(line(changing), 50), 13, look.warn);
            what.setMaxLines(1);
            what.setEllipsize(android.text.TextUtils.TruncateAt.END);
            what.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
            link(above, "Don't edit", look.accent2, () -> {
                editing = null;
                open(id);
            }).setPadding(dp(12), dp(6), 0, dp(6));
        }
        if (answering != null) {
            above = new LinearLayout(this);
            above.setGravity(android.view.Gravity.CENTER_VERTICAL);
            TextView to = text(above, "Replying to " + names.get(answering.author) + ": " + clip(line(answering), 60), 13, look.warn);
            to.setMaxLines(1);
            to.setEllipsize(android.text.TextUtils.TruncateAt.END);
            to.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
            link(above, "Don't reply", look.accent2, () -> {
                replyTo = null;
                open(id);
            }).setPadding(dp(12), dp(6), 0, dp(6));
        }
        if (b.needsKey) return;                 // nothing can be written until the room opens
        // Writing stays at the bottom of the screen, whatever the talk's length.
        final Locked.Item change = changing;
        note = bar(above, "+ File", () -> pickFile(id),
                change != null ? "Change your note" : answering != null ? "Write your reply" : "Write a message or paste a link",
                change != null ? "Save" : "Send", typed -> {
                    String words = typed.trim();
                    if (words.isEmpty()) return;
                    if (change != null) {
                        App.run(this, () -> {
                            if (!words.equals(change.text.trim())) locked().edit(id, change.id, words, Instant.now().toString());
                            return true;
                        }, ok -> {
                            editing = null;
                            sync(() -> open(id));
                        });
                        return;
                    }
                    String answers = answering == null ? null : answering.id;
                    App.run(this, () -> {
                        locked().write(id, words, Locked.firstLink(words), answers, Instant.now().toString());
                        return true;
                    }, ok -> {
                        // A reply's page changes back; a plain note goes in under the others, and the keyboard stays.
                        boolean stay = replyTo == null && talking(id) && note != null;
                        replyTo = null;
                        if (stay && note.getText().toString().equals(typed)) note.setText("");
                        if (stay) fresh(id, true);
                        sync(stay ? () -> fresh(id, true) : () -> open(id));
                    });
                });
        if (change != null) {
            note.setText(change.text);
            note.setSelection(note.getText().length());
        }
        if (answering != null || change != null) note.requestFocus();
        if (!room.talk.isEmpty() && change == null) toEnd();
    }

    // ---- a room that is open keeps itself up to date
    private static final long SOON = 4000, LATER = 15000, SLOW = 30000;
    private final Handler clock = new Handler(Looper.getMainLooper());
    private final Runnable tick = this::tick;
    private boolean showing;                    // this app is in front
    private int looks, still, misses;           // looks so far; looks in a row with nothing new; failures in a row
    private LinearLayout talk;                  // the open room's talk, and what was last drawn in and around it
    private EditText note;
    private String mark, frame;
    private View asked;                         // a page that is drawn again when someone gets in, and how
    private Runnable again;
    private String due;                         // what letIn found, kept while words are half typed

    @Override
    protected void onResume() {
        super.onResume();
        showing = true;
        still = misses = 0;
        clock.removeCallbacks(tick);
        clock.postDelayed(tick, 1000);
    }

    @Override
    protected void onPause() {
        showing = false;
        clock.removeCallbacks(tick);
        super.onPause();
    }

    /** The page on screen is drawn again by this when a friend is let in, or this phone is. */
    private void whenLetIn(Runnable draw) {
        asked = column;
        again = draw;
    }

    /** Is this room's talk what is on screen? A page that was replaced is off the window. */
    private boolean talking(String id) { return at.equals(BOARD) && id.equals(board) && talk != null && talk.isAttachedToWindow(); }

    /** Words half typed somewhere: a page drawn again would lose them. */
    private boolean typing() {
        View f = getCurrentFocus();
        return f instanceof EditText && ((EditText) f).getText().length() > 0;
    }

    /** One look, then the next once it is done: often while things happen, less after a while, rarely when out of reach. */
    private void tick() {
        if (!showing) return;
        String id = board;
        boolean room = id != null && talking(id), wide = ++looks % 4 == 0;
        Runnable failed = () -> {
            misses++;
            next(Math.min(LATER * misses, 120000));
        };
        if (room) App.softly(this, () -> App.holding(this, id).look(id, wide), now -> {
            misses = 0;
            boolean news = !now.equals(mark) && talking(id);
            still = news ? 0 : still + 1;
            if (news) fresh(id, false);
            next(still < 150 ? SOON : LATER);               // ten quiet minutes
        }, failed);
        else App.softly(this, this::letIn, got -> {
            misses = 0;
            still = got == null ? still + 1 : 0;
            if (got != null) due = got;
            if (asked == null || !asked.isAttachedToWindow()) due = null;       // a newer page shows it already
            if (due != null && !typing()) {
                String to = due;
                due = null;
                if (at.equals(LIST) && !to.isEmpty()) open(to);
                else again.run();
            }
            next(still < 45 ? SOON : SLOW);                 // three minutes; an invite can be out for a week
        }, failed);
    }

    private void next(long wait) {
        clock.removeCallbacks(tick);
        if (showing) clock.postDelayed(tick, wait);
    }

    /**
     * Lets in friends who used an invite, and sees whether this phone was let in. Asks no server while nobody
     * waits. Null when nothing changed, else the room that just opened here, or "".
     */
    private String letIn() throws Exception {
        String opened = null;
        boolean changed = false, reached = false;
        java.io.IOException away = null;
        for (Locked l : App.all(this)) {
            if (!l.ready() || !l.pending()) continue;
            try {
                String got = l.letIn();
                reached = true;
                changed |= got != null;
                if (got != null && !got.isEmpty()) opened = got;
            } catch (java.io.IOException e) {
                away = e;
            }
        }
        if (away != null && !reached) throw away;
        return opened != null ? opened : changed ? "" : null;
    }

    /** What is around the talk. While it stays the same, only the talk is filled again. */
    private static String frame(Object[] got) {
        Locked.Board b = (Locked.Board) got[0];
        Locked.Room room = (Locked.Room) got[1];
        StringBuilder out = new StringBuilder(b.id + b.name + b.needsKey + b.level() + b.who() + (got[3] != null) + (got[4] != null));
        int files = 0;
        for (Locked.Item it : room.byId.values()) if (it.isFile()) files++;
        out.append(files);
        for (Locked.Item p : room.pins) out.append('\n').append(p.id).append(label(p)).append(p.url).append(p.value);
        return out.toString();
    }

    /** Shows what arrived in the open room, without taking the keyboard, half-typed words or the reader's place. */
    private void fresh(String id, boolean end) {
        App.softly(this, () -> read(id), got -> {
            if (!talking(id)) return;
            boolean follow = end || atEnd();
            int y = scrolled();
            if (frame(got).equals(frame)) {
                mark = (String) got[6];
                fill(id, got);
            } else {
                boolean had = note != null, focus = had && note.hasFocus();
                String words = had ? note.getText().toString() : "";
                int from = had ? note.getSelectionStart() : 0, to = had ? note.getSelectionEnd() : 0;
                boolean keys = focus && keyboard();
                draw(id, got);
                if (note != null && had) {
                    note.setText(words);
                    if (from >= 0 && to >= from && to <= note.length()) note.setSelection(from, to);
                    if (focus) note.requestFocus();
                    EditText box = note;
                    if (keys) box.post(() -> getSystemService(android.view.inputmethod.InputMethodManager.class).showSoftInput(box, 0));
                }
            }
            if (follow) toEnd();
            else scrollBack(y);
        }, () -> { });
    }

    private boolean keyboard() {
        android.view.WindowInsets in = getWindow().getDecorView().getRootWindowInsets();
        return Build.VERSION.SDK_INT >= 30 && in != null && in.isVisible(android.view.WindowInsets.Type.ime());
    }

    /** The talk itself, into its own part of the page. */
    @SuppressWarnings("unchecked")
    private void fill(String id, Object[] got) {
        Locked.Board b = (Locked.Board) got[0];
        Locked.Room room = (Locked.Room) got[1];
        java.util.Map<Integer, String> names = (java.util.Map<Integer, String>) got[2];
        int myId = (int) got[5];
        LinearLayout whole = column;
        talk.removeAllViews();
        column = talk;                          // cards and headings go wherever the column is
        try {
            if (!room.talk.isEmpty()) group("Talk", look.accent2, 0);
            else if (!b.needsKey) say("Nothing written yet. Say something below, or paste a link.", 14);
            for (Locked.Item it : room.talk) {
                boolean under = room.depth.get(it.id) == 1;
                String who = names.get(it.author);
                boolean me = "You".equals(who);
                // Each note is a card. Yours carry the second accent on their edge; a reply sits in from the left.
                LinearLayout c = card(me ? look.accent2 : 0, false, null);
                if (under) ((LinearLayout.LayoutParams) ((View) c.getParent()).getLayoutParams()).leftMargin = dp(22);
                // Who in the main accent (you in the second one), when in grey, links in the link colour.
                SpannableStringBuilder top = new SpannableStringBuilder(under ? "\u21b3 " : "");
                tint(top, who, me ? look.accent2 : look.accent, true);
                tint(top, " \u00b7 " + (it.waiting ? "waiting to be sent" : when(it.at)), it.waiting ? look.warn : look.faint, false);
                if (it.changing) tint(top, " \u00b7 change waiting to be sent", look.warn, false);
                else if (!it.edited.isEmpty()) tint(top, " \u00b7 edited", look.faint, false);
                text(c, top, 13, look.faint);
                String words = line(it);
                SpannableStringBuilder said = new SpannableStringBuilder(words);
                int link = it.url.isEmpty() ? -1 : words.indexOf(it.url);
                if (link >= 0) {
                    said.setSpan(new ForegroundColorSpan(look.accent2), link, link + it.url.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
                    said.setSpan(new UnderlineSpan(), link, link + it.url.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
                }
                TextView body = text(c, said, 16, it.unreadable ? look.faint : look.text);
                body.setPadding(0, dp(3), 0, dp(2));
                body.setTextIsSelectable(true);
                boolean mine = it.author == 0 || me || b.mine;
                // Inspect looks at a link or file here, in the room. Edit is for the person who wrote the note.
                boolean looks = !it.unreadable && !it.waiting && (it.isFile() || !it.url.isEmpty());
                boolean wrote = it.author == myId && !it.unreadable && !it.isFile();
                links(c, looks ? "Inspect" : null, (Runnable) () -> inspect(b, it, who, () -> open(id)),
                        it.isFile() && !it.waiting ? "Save file" : null, (Runnable) () -> saveFile(it),
                        it.url.isEmpty() ? null : "Open link", (Runnable) () -> link(it.url),
                        it.waiting || it.unreadable ? null : "Reply", (Runnable) () -> {
                            replyTo = it.id;
                            open(id);
                        },
                        it.url.isEmpty() || room.pinned(it.url) ? null : "Pin link", (Runnable) () -> pin(id, it),
                        wrote ? "Edit" : null, (Runnable) () -> {
                            editing = it.id;
                            replyTo = null;
                            open(id);
                        },
                        mine ? "Delete" : null, (Runnable) () -> forget(id, it, "Delete this note for everyone?"));
            }
        } finally {
            column = whole;
        }
    }

    // What every page of a room starts with: the way back, which Loyd and whose, and the room's tabs.
    private static final String[] TABS = {"Talk", "Links", "Files", "People", "Terminal"};
    private int nLinks, nFiles;

    private void top(Locked.Board b, int tab) {
        at = tab == 0 ? BOARD : TAB;
        up("Rooms", this::list);
        Runnable[] go = {() -> open(b.id), () -> hotLinks(b), () -> files(b), () -> members(b), () -> terminal(b)};
        corner("Refresh", () -> sync(go[tab]));
        // Where you are, on every page of the room: private (only you) or shared (and with whom).
        if (b.level() == Locked.Board.PRIVATE) level(PRIVATE, "Private room", b.who());
        else if (b.level() == Locked.Board.SHARED) level(SHARED, "Shared room", b.who());
        tags(column, host(b.server), look.soft, b.mine ? "Yours" : "from " + b.from, b.mine ? look.accent : look.accent2,
                b.project ? "Project" : null, look.good);
        String[] labels = TABS.clone();
        if (nLinks > 0) labels[1] += "  " + nLinks;
        if (nFiles > 0) labels[2] += "  " + nFiles;
        tabs(labels, tab, go);
    }

    private void forget(String board, Locked.Item it, String question) {
        confirm(question, "Delete", () -> App.run(this, () -> {
            locked().delete(board, it.id);
            return true;
        }, ok -> open(board)));
    }

    /** A link from the talk becomes a hot link, named by the words around it. */
    private void pin(String board, Locked.Item it) {
        String name = clip(it.text.replace(it.url, " ").replaceAll("\\s+", " "), 40);
        pinAs(board, name, it.url, () -> open(board));
    }

    private void pinAs(String board, String name, String url, Runnable then) {
        App.run(this, () -> {
            locked().write(board, Locked.PIN, name, url, name, null, Instant.now().toString());
            return true;
        }, ok -> sync(then));
    }

    /** Every hot link on the board: add one, or take one down. */
    private void hotLinks(Locked.Board b) {
        App.run(this, () -> new Object[]{Locked.room(locked().items(b.id)).pins, locked().me()}, got -> {
            @SuppressWarnings("unchecked") List<Locked.Item> pins = (List<Locked.Item>) got[0];
            int me = (int) got[1];
            nLinks = pins.size();
            page(b.name);
            top(b, 1);
            say("Big buttons at the top of the room, for everyone in it.", 14);
            if (pins.isEmpty()) say("None yet. Pin a link from the talk, or add one here.", 15);
            for (Locked.Item p : pins) {
                LinearLayout c = card(0, false, null);
                text(c, label(p), 15, look.text).setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
                TextView where = text(c, p.button() ? p.value : p.url, 13, look.soft);
                where.setPadding(0, dp(2), 0, 0);
                where.setTextIsSelectable(true);
                links(c, p.button() || p.waiting ? null : "Inspect", (Runnable) () -> inspect(b, p, null, () -> hotLinks(b)),
                        p.button() ? "Try it" : "Open", (Runnable) () -> tap(p),
                        p.button() || p.waiting || p.author != me ? null : "Edit", (Runnable) () -> editLink(b, p),
                        p.waiting || !(b.mine || p.author == me) ? null : "Take down", (Runnable) () -> confirm("Take this hot link down for everyone?",
                                "Take down", () -> App.run(this, () -> {
                                    locked().delete(b.id, p.id);
                                    return true;
                                }, ok -> hotLinks(b))));
            }
            group("Add one", look.accent2, 0);
            EditText name = field("Name, like Community Playlist", InputType.TYPE_TEXT_FLAG_CAP_WORDS);
            EditText url = field("Link", InputType.TYPE_TEXT_VARIATION_URI);
            main(button("Add hot link", () -> {
                String link = Locked.firstLink(url.getText().toString().trim());
                if (link.isEmpty()) {
                    url.setError("That needs to be a web link, starting https://");
                    return;
                }
                pinAs(b.id, name.getText().toString().trim(), link, () -> hotLinks(b));
            }));
            button("Add a button", () -> addButton(b));
        });
    }

    /** A button does the same thing on every phone that taps it: call, directions or a text. */
    private void addButton(Locked.Board b) {
        page("A button on " + b.name);
        say("Everyone in the room gets it. Tapping it opens their own dialer, maps or messages; it never "
                + "calls or sends by itself.", 14);
        EditText name = field("Name, like Geoff or Practice space", InputType.TYPE_TEXT_FLAG_CAP_WORDS);
        EditText value = field("Phone number, or an address for directions", InputType.TYPE_CLASS_TEXT);
        String[][] kinds = {{Locked.CALL, "Call"}, {Locked.MAP, "Directions"}, {Locked.TEXT, "Text"}};
        for (String[] k : kinds)
            button("Make a " + k[1] + " button", () -> App.run(this, () -> {
                locked().writeButton(b.id, name.getText().toString(), k[0], value.getText().toString(), Instant.now().toString());
                return true;
            }, ok -> sync(() -> hotLinks(b))));
        button("Back", () -> hotLinks(b));
    }

    /** A hot link opens; a button hands its number or address to the phone's own app, which asks first. */
    private void tap(Locked.Item p) {
        if (!p.button()) {
            link(p.url);
            return;
        }
        Intent go = Locked.CALL.equals(p.act) ? new Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", p.value, null))
                : Locked.TEXT.equals(p.act) ? new Intent(Intent.ACTION_SENDTO, Uri.fromParts("smsto", p.value, null))
                : new Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=" + Uri.encode(p.value)));
        try {
            startActivity(go);
        } catch (ActivityNotFoundException e) {
            android.widget.Toast.makeText(this, "Nothing on this phone does that.", android.widget.Toast.LENGTH_LONG).show();
        }
    }

    // ---- files: sealed on this phone before they leave it; opened here and checked before saving
    private static final int PICK_FILE = 41, SAVE_FILE = 42;
    private String fileBoard;
    private Locked.Item saving;

    private void pickFile(String board) {
        fileBoard = board;
        try {
            startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("*/*"), PICK_FILE);
        } catch (ActivityNotFoundException e) {
            android.widget.Toast.makeText(this, "This phone has no file picker.", android.widget.Toast.LENGTH_LONG).show();
        }
    }

    private void saveFile(Locked.Item it) {
        saving = it;
        String type = it.file.optString("type");
        try {
            startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType(type.matches("[\\w.+-]+/[\\w.+-]+") ? type : "application/octet-stream")
                    .putExtra(Intent.EXTRA_TITLE, it.title), SAVE_FILE);
        } catch (ActivityNotFoundException e) {
            android.widget.Toast.makeText(this, "This phone has nowhere to save files.", android.widget.Toast.LENGTH_LONG).show();
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        Uri uri = data == null ? null : data.getData();
        if (result != RESULT_OK || uri == null) return;
        if (request == PICK_FILE && fileBoard != null) {
            String board = fileBoard;
            App.run(this, () -> {
                String name = "file";
                long size = -1;
                try (android.database.Cursor c = getContentResolver().query(uri, null, null, null, null)) {
                    if (c != null && c.moveToFirst()) {
                        int n = c.getColumnIndex(android.provider.OpenableColumns.DISPLAY_NAME);
                        int z = c.getColumnIndex(android.provider.OpenableColumns.SIZE);
                        if (n >= 0 && !c.isNull(n)) name = c.getString(n);
                        if (z >= 0 && !c.isNull(z)) size = c.getLong(z);
                    }
                }
                if (size > Locked.MAX_FILE) throw new Locked.Refused("Files go up to 25 MB.", 413);
                byte[] bytes;
                try (java.io.InputStream in = getContentResolver().openInputStream(uri)) {
                    if (in == null) throw new Locked.Refused("That file couldn't be read.", 400);
                    java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
                    byte[] buf = new byte[65536];
                    for (int n; (n = in.read(buf)) > 0; ) {
                        out.write(buf, 0, n);
                        if (out.size() > Locked.MAX_FILE) throw new Locked.Refused("Files go up to 25 MB.", 413);
                    }
                    bytes = out.toByteArray();
                }
                locked().putFile(board, name, getContentResolver().getType(uri), bytes, "", Instant.now().toString());
                return true;
            }, ok -> sync(() -> open(board)));
        } else if (request == SAVE_FILE && saving != null) {
            Locked.Item it = saving;
            saving = null;
            App.run(this, () -> {
                byte[] bytes = locked().getFile(it);
                try (java.io.OutputStream out = getContentResolver().openOutputStream(uri, "wt")) {
                    if (out == null) throw new Locked.Refused("Couldn't save there.", 400);
                    out.write(bytes);
                }
                return true;
            }, ok -> android.widget.Toast.makeText(this, "Saved " + it.title, android.widget.Toast.LENGTH_LONG).show());
        }
    }

    /** Every file on the board, newest first. */
    private void files(Locked.Board b) {
        at = BOARD;
        App.run(this, () -> {
            Locked l = locked();
            List<Locked.Item> out = new java.util.ArrayList<>();
            java.util.Map<Integer, String> names = new java.util.HashMap<>();
            for (Locked.Item it : l.items(b.id))
                if (it.isFile()) {
                    out.add(0, it);
                    names.put(it.author, l.person(it.author).name);
                }
            return new Object[]{out, names, l.me()};
        }, got -> {
            @SuppressWarnings("unchecked") List<Locked.Item> list = (List<Locked.Item>) got[0];
            @SuppressWarnings("unchecked") java.util.Map<Integer, String> names = (java.util.Map<Integer, String>) got[1];
            int me = (int) got[2];
            nFiles = list.size();
            page(b.name);
            top(b, 2);
            say("Sealed on the phone that sent them: the Loyd keeps only locked pieces. Up to 25 MB each.", 14);
            if (list.isEmpty()) say("None yet.", 15);
            for (Locked.Item it : list) {
                LinearLayout c = card(it.author == me ? look.accent2 : 0, false, null);
                text(c, it.title, 15, look.text).setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
                text(c, Locked.sizeOf(it.file.optLong("size")) + " · " + names.get(it.author)
                        + (it.waiting ? " · waiting to be sent" : it.at.length() < 10 ? "" : " · " + when(it.at)), 13, look.soft).setPadding(0, dp(2), 0, 0);
                links(c, it.waiting ? null : "Inspect", (Runnable) () -> inspect(b, it, names.get(it.author), () -> files(b)),
                        it.waiting ? null : "Save", (Runnable) () -> saveFile(it),
                        b.mine || it.author == me ? "Delete" : null, (Runnable) () -> confirm("Delete " + it.title + " for everyone?",
                                "Delete", () -> App.run(this, () -> {
                                    locked().delete(b.id, it.id);
                                    return true;
                                }, ok -> files(b))));
            }
            main(button("Add a file", () -> pickFile(b.id)));
        });
    }

    /** One of my hot links, changed: its name, where it goes, or both. */
    private void editLink(Locked.Board b, Locked.Item p) {
        at = TAB;
        page("Edit hot link");
        up(b.name, () -> hotLinks(b));
        say("Everyone in the room sees the change.", 14);
        EditText name = field("Name, like Community Playlist", InputType.TYPE_TEXT_FLAG_CAP_WORDS);
        name.setText(p.title);
        EditText url = field("Link", InputType.TYPE_TEXT_VARIATION_URI);
        url.setText(p.url);
        main(button("Save", () -> {
            String link = Locked.firstLink(url.getText().toString().trim());
            if (link.isEmpty()) {
                url.setError("That needs to be a web link, starting https://");
                return;
            }
            String named = name.getText().toString();
            App.run(this, () -> {
                locked().editPin(b.id, p.id, named, link, Instant.now().toString());
                return true;
            }, ok -> sync(() -> hotLinks(b)));
        }));
        button("Don't change it", () -> hotLinks(b));
    }

    // ---- inspect: a link or a file looked at here, in the room, before it is opened or saved
    /** What a link says about itself, or a file opened on this phone. Nothing goes anywhere until a button is tapped. */
    private void inspect(Locked.Board b, Locked.Item it, String who, Runnable back) {
        at = TAB;
        String from = (who == null ? "" : ("You".equals(who) ? "You" : who) + " \u00b7 ") + when(it.at)
                + (it.edited.isEmpty() ? "" : " \u00b7 edited");
        if (!it.isFile()) {
            String[] clean = Locked.clean(it.url);
            Uri u = Uri.parse(it.url);
            boolean secure = "https".equals(u.getScheme());
            String site = u.getHost() == null ? it.url : u.getHost().replaceFirst("^(www|m)\\.", "");
            page("Inspect");
            up(b.name, back);
            LinearLayout c = card(look.accent2, true, null);
            if (it.pin() && !it.title.isEmpty()) text(c, it.title, 13, look.accent2).setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
            text(c, site, 19, look.text).setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
            TextView full = text(c, it.url, 14, look.soft);
            full.setPadding(0, dp(3), 0, 0);
            full.setTextIsSelectable(true);
            tags(c, secure ? "Secure link" : "Not secure", secure ? look.good : look.warn,
                    clean[1].isEmpty() ? null : "Tracking tag", look.warn, it.pin() ? "Hot link" : null, look.accent2);
            text(c, from, 12, look.faint).setPadding(0, dp(4), 0, 0);
            if (!secure) notice("This link isn't secure: what you send or read there can be seen on the way.");
            if (!clean[1].isEmpty()) notice("It carries " + (clean[1].contains(",") ? "tags" : "a tag") + " (" + clean[1]
                    + ") that only " + (clean[1].contains(",") ? "tell" : "tells") + " the site who shared it. You can open it without.");
            main(button(clean[1].isEmpty() ? "Open" : "Open without the tag", () -> link(clean[0])));
            if (!clean[1].isEmpty()) button("Open as it was shared", () -> link(it.url));
            button("Copy link", () -> copy(clean[0]));
            askLoyd(b, it, "link", () -> new org.json.JSONObject().put("link", it.url));
            return;
        }
        page("Inspect");
        up(b.name, back);
        say("Opening it here\u2026", 14);
        App.run(this, () -> locked().getFile(it), bytes -> {
            page("Inspect");
            up(b.name, back);
            android.graphics.BitmapFactory.Options o = new android.graphics.BitmapFactory.Options();
            o.inJustDecodeBounds = true;
            android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.length, o);
            boolean picture = o.outWidth > 0 && o.outHeight > 0;
            boolean words = !picture && Locked.readsAsText(bytes);
            String kind = !picture ? (words ? "Text" : "File") : "image/png".equals(o.outMimeType) ? "PNG picture"
                    : "image/jpeg".equals(o.outMimeType) ? "JPEG photo" : "image/gif".equals(o.outMimeType) ? "GIF picture"
                    : "image/webp".equals(o.outMimeType) ? "WebP picture" : "Picture";
            LinearLayout c = card(look.accent2, true, null);
            text(c, it.title, 17, look.text).setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
            text(c, kind + (picture ? " \u00b7 " + o.outWidth + " by " + o.outHeight : "") + " \u00b7 "
                    + Locked.sizeOf(bytes.length), 14, look.soft).setPadding(0, dp(3), 0, 0);
            tags(c, "Checked: exactly what was sent", look.good);
            text(c, from, 12, look.faint).setPadding(0, dp(4), 0, 0);
            android.graphics.Bitmap small = null;
            if (picture) {
                small = shrink(bytes, o, 2048);
                if (small != null) {
                    android.widget.ImageView see = new android.widget.ImageView(this);
                    see.setImageBitmap(small);
                    see.setAdjustViewBounds(true);
                    see.setContentDescription("The picture " + it.title);
                    LinearLayout.LayoutParams wide = new LinearLayout.LayoutParams(-1, -2);
                    wide.setMargins(0, dp(6), 0, dp(6));
                    column.addView(see, wide);
                } else say("This picture is too big to show here. Save it to open it.", 14);
            } else if (words) {
                String all = new String(bytes, 0, Math.min(bytes.length, 60000), java.nio.charset.StandardCharsets.UTF_8);
                boolean cut = all.length() > 20000 || bytes.length > 60000;
                LinearLayout t = card(0, false, null);
                TextView read = text(t, cut ? all.substring(0, Math.min(all.length(), 20000)) : all, 13, look.text);
                read.setTypeface(android.graphics.Typeface.MONOSPACE);
                read.setTextIsSelectable(true);
                if (cut) say("That is the start of it. Save the file to read the rest.", 13);
            } else say("This kind of file can't be shown here. Save it to open it with another app.", 14);
            main(button("Save file", () -> saveFile(it)));
            final android.graphics.Bitmap seen = small;
            final int wide = o.outWidth, high = o.outHeight;
            askLoyd(b, it, "file", () -> {
                org.json.JSONObject body = new org.json.JSONObject().put("name", it.title).put("size", bytes.length);
                byte[] send;
                if (picture && seen != null) {
                    send = forLoyd(seen);
                    body.put("small", true).put("of", new org.json.JSONObject().put("width", wide).put("height", high).put("what", kind));
                } else send = java.util.Arrays.copyOf(bytes, Math.min(bytes.length, words ? 150000 : 4096));
                return body.put("data", android.util.Base64.encodeToString(send, android.util.Base64.NO_WRAP));
            });
        }, back);
    }

    /** A picture small enough to show: at most this many pixels on its longer side, or null when it won't fit in memory. */
    private static android.graphics.Bitmap shrink(byte[] bytes, android.graphics.BitmapFactory.Options bounds, int most) {
        android.graphics.BitmapFactory.Options o = new android.graphics.BitmapFactory.Options();
        o.inSampleSize = 1;
        while (Math.max(bounds.outWidth, bounds.outHeight) / o.inSampleSize > most) o.inSampleSize *= 2;
        try {
            return android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.length, o);
        } catch (OutOfMemoryError e) {
            return null;
        }
    }

    /** The picture as Loyd gets it: made small, so it is quick to send and to look at. */
    private static byte[] forLoyd(android.graphics.Bitmap seen) {
        int side = 1024;
        while (true) {
            float by = Math.min(1f, side / (float) Math.max(seen.getWidth(), seen.getHeight()));
            android.graphics.Bitmap less = by == 1f ? seen : android.graphics.Bitmap.createScaledBitmap(seen,
                    Math.max(1, Math.round(seen.getWidth() * by)), Math.max(1, Math.round(seen.getHeight() * by)), true);
            for (int quality = 80; quality >= 40; quality -= 20) {
                java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
                less.compress(android.graphics.Bitmap.CompressFormat.JPEG, quality, out);
                if (out.size() <= 150000 || (side <= 256 && quality <= 40)) return out.toByteArray();
            }
            side /= 2;
        }
    }

    private void copy(String words) {
        getSystemService(android.content.ClipboardManager.class)
                .setPrimaryClip(android.content.ClipData.newPlainText("link", words));
        if (Build.VERSION.SDK_INT < 33) android.widget.Toast.makeText(this, "Copied", android.widget.Toast.LENGTH_SHORT).show();
    }

    /** Loyd looks too, when asked: this one link or file goes to your own Loyd, which says what it is. */
    private void askLoyd(Locked.Board b, Locked.Item it, String what, App.Work<org.json.JSONObject> body) {
        group("Loyd", look.accent, 0);
        String home = Own.address(this);
        if (home == null) {
            say("Loyd can look at this too, once your own Loyd's address is set on the main screen.", 13);
            return;
        }
        say("Ask Loyd sends this one " + what + " to your own Loyd (" + host(home) + ") so it can look. "
                + "Nothing else leaves the room, and Loyd keeps no copy.", 13);
        Button[] ask = new Button[1];
        ask[0] = button("Ask Loyd to look", () -> {
            ask[0].setEnabled(false);
            ask[0].setText("Loyd is looking\u2026");
            App.run(this, () -> Own.inspect(this, body.run()), got -> {
                ask[0].setText("Ask Loyd again");
                ask[0].setEnabled(true);
                String says = got.optString("says").trim(), by = got.optString("by"), note = got.optString("note");
                LinearLayout c = card(look.accent, true, null);
                text(c, by.isEmpty() ? "What it says about itself" : "Loyd says", 13, look.accent).setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
                TextView said = text(c, says, 15, look.text);
                said.setPadding(0, dp(3), 0, dp(2));
                said.setTextIsSelectable(true);
                if (!note.isEmpty() || !by.isEmpty()) text(c, note.isEmpty() ? by : note, 12, look.faint);
                links(c, b.needsKey || says.isEmpty() ? null : "Post it in the room", (Runnable) () -> App.run(this, () -> {
                    locked().write(b.id, (by.isEmpty() ? "Inspected: " : "Loyd looked at this: ") + says, "", it.id, Instant.now().toString());
                    return true;
                }, ok -> sync(() -> open(b.id))), "Copy", (Runnable) () -> copy(says));
                toEnd();
            }, () -> {
                ask[0].setText("Ask Loyd to look");
                ask[0].setEnabled(true);
            });
        });
    }

    // ---- terminal
    /**
     * The room's terminals. Everyone sees the ones shown here and watches; the sandbox the owner opened
     * for you is yours to type in. The owner also gets where the terminal stands on their computer and
     * the next step, asked of their own Loyd as the window would (binsky 2027-01-02: "Not an option to
     * enable terminal in rooms that I can see").
     */
    private void terminal(Locked.Board b) {
        at = BOARD;
        App.run(this, () -> {
            org.json.JSONArray shown = locked().terminals(b.id);
            org.json.JSONObject own = null;
            String why = null;
            if (b.mine) {
                try {
                    own = Own.ask(this, "GET", "api/term/room?board=" + b.id, null);
                } catch (Locked.Refused e) {
                    why = e.status == 404 ? "Your Loyd is older than this. Update it, then come back."
                            : e.status == 400 || e.status == 403 ? "This room is kept on " + host(b.server) + ", and the Loyd "
                            + "this app is signed in to isn't in it. Its terminal is switched on from the Loyd window there."
                            : e.getMessage();
                } catch (java.io.IOException e) {
                    why = "Your own Loyd isn't reachable right now.";
                }
            }
            return new Object[]{shown, own, why};
        }, got -> {
            org.json.JSONArray shown = (org.json.JSONArray) got[0];
            org.json.JSONObject own = (org.json.JSONObject) got[1];
            String why = (String) got[2];
            page(b.name);
            top(b, 4);
            say("A terminal shown here comes from its owner's Loyd as plain text over your connection to it. It isn't "
                    + "sealed like the talk.", 14);
            if (shown.length() == 0)
                say(b.mine ? "None shown here yet." : "None shown right now. When the owner shows a terminal, or opens a "
                        + "sandbox for you, it is here.", 15);
            for (int i = 0; i < shown.length(); i++) {
                org.json.JSONObject t = shown.optJSONObject(i);
                if (t == null) continue;
                String id = t.optString("id");
                boolean yours = t.optBoolean("yours"), done = t.optBoolean("done");
                org.json.JSONObject mine = Locked.termOf(own, id);
                LinearLayout c = card(yours ? look.accent : look.accent2, false, done ? null : () -> startActivity(
                        new Intent(this, TermActivity.class).putExtra(TermActivity.BOARD, b.id).putExtra(TermActivity.ID, id)));
                text(c, Locked.termName(t, own), 15, look.text).setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
                text(c, done ? "Ended" : yours ? "Tap to type in it. It holds only this project's folder, with no network."
                        : "Tap to watch. Nobody but its owner types in it.", 13, look.soft).setPadding(0, dp(2), 0, 0);
                if (mine != null && !done) {
                    boolean sandbox = !mine.isNull("sandbox");
                    links(c, sandbox ? "Take it back" : "Stop showing", (Runnable) () -> ownDo(b, sandbox ? "api/term/end" : "api/term/show",
                            sandbox ? Locked.body("id", id) : Locked.body("id", id, "board", org.json.JSONObject.NULL)));
                }
            }
            if (b.mine) mineTerminal(b, own, why);
        });
    }

    /** The owner's part: is the terminal on their computer there, is it on, and the button that comes next. */
    private void mineTerminal(Locked.Board b, org.json.JSONObject own, String why) {
        group("On your computer", look.accent, 0);
        if (own == null) {
            say(why == null ? "Your own Loyd didn't answer." : why, 15);
            button("Check again", () -> terminal(b));
            return;
        }
        org.json.JSONObject desk = own.optJSONObject("desk"), of = own.optJSONObject("project");
        String folder = own.isNull("folder") ? null : own.optString("folder");
        if (desk == null) {
            notice("Not connected. The terminal runs on your computer, through Loyd's helper there, and the helper "
                    + "isn't running. On that computer, open Loyd Window once. It stays connected after that.");
            button("Check again", () -> terminal(b));
            return;
        }
        if (of == null) {
            say("This room isn't a project's room, so it has no terminal. A terminal opens in a project's folder: open the "
                    + "project on the app's first screen and make this its room (Sharing and resources).", 15);
            return;
        }
        String name = of.optString("name", "the project");
        if (!desk.optBoolean("terminal")) {
            say("The terminal on your computer is off.", 15);
            main(button("Turn it on", () -> confirm("Switch on a terminal on your computer? It runs as you, in your code "
                    + "folders, and only your own sign-in can use it. Friends watch what you show, and type only in a "
                    + "sandbox you open for them.", "Turn it on", () -> ownDo(b, "api/desk", Locked.body("terminal", true)))));
            return;
        }
        say("The terminal on your computer is on. Open it" + (folder == null ? "" : " in " + folder)
                + ", then press Show in the room there and everyone here watches.", 15);
        main(button("Open the terminal", () -> startActivity(new Intent(this, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP).putExtra(MainActivity.TERMINAL, true)
                .putExtra(MainActivity.PLACE, of.optString("place")).putExtra(MainActivity.ID, of.optString("project"))
                .putExtra(MainActivity.NAME, name))));
        org.json.JSONArray people = own.optJSONArray("people");
        for (int i = 0; people != null && i < people.length(); i++) {
            org.json.JSONObject p = people.optJSONObject(i);
            if (p == null) continue;
            String who = p.optString("name", "them");
            button("Open a sandbox for " + who, () -> {
                if (folder == null) {
                    confirm("Pick " + name + "'s folder on your computer first. In the Loyd window: the project, its Code "
                            + "tab, Your computer, then Use this folder.", "OK", () -> { });
                    return;
                }
                confirm("Open a sandbox for " + who + "? They can type in it. It holds only " + folder + ", with no "
                        + "network, no GPU and no other files. End it with Take it back.", "Open it", () -> ownDo(b,
                        "api/term/sandbox", Locked.body("board", b.id, "person", p.optInt("id"), "cols", 80, "rows", 24,
                                "title", name)));
            });
        }
        button("Turn it off", () -> ownDo(b, "api/desk", Locked.body("terminal", false)));
    }

    /** One step on your own Loyd, then the tab again with what it says now. */
    private void ownDo(Locked.Board b, String path, org.json.JSONObject body) {
        App.run(this, () -> Own.ask(this, "POST", path, body), ok -> terminal(b), () -> terminal(b));
    }

    private void link(String url) {
        Uri to = Uri.parse(url);
        if (!"https".equals(to.getScheme()) && !"http".equals(to.getScheme())) return;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, to));
        } catch (ActivityNotFoundException ignored) {
            // nothing on the phone opens it
        }
    }

    // ---- people
    private void members(Locked.Board b) {
        App.run(this, () -> {
            Locked l = locked();
            List<Locked.Person> members = l.members(b.id);
            java.util.Set<Integer> invited = new java.util.HashSet<>();
            for (Locked.Person p : members) if (l.byInvite(p.id)) invited.add(p.id);
            return new Object[]{members, l.people(), invited};
        }, got -> {
            @SuppressWarnings("unchecked") List<Locked.Person> members = (List<Locked.Person>) got[0];
            @SuppressWarnings("unchecked") List<Locked.Person> everyone = (List<Locked.Person>) got[1];
            @SuppressWarnings("unchecked") java.util.Set<Integer> invited = (java.util.Set<Integer>) got[2];
            page(b.name);
            top(b, 3);
            if (b.mine) main(button("Invite by text", () -> inviteScreen(b)));
            for (Locked.Person p : members) {
                say(p.name + (p.id == b.owner ? " (made it)" : "") + (p.name.equals("You") ? ""
                        : !p.verified ? " · not checked" : invited.contains(p.id) ? " · checked by your invite" : ""), 16);
                if (!p.verified && !p.name.equals("You") && p.fingerprint != null) button("Check " + p.name, () -> verify(p));
                if (b.mine && p.id != b.owner)
                    button("Remove " + p.name, () -> confirm("Remove " + p.name + "? They keep what they already saw.",
                            "Remove", () -> App.run(this, () -> {
                                locked().remove(b.id, p.id);
                                return true;
                            }, ok -> members(b))));
            }
            if (b.mine) {
                say("Add someone", 18);
                for (Locked.Person p : everyone) {
                    boolean on = false;
                    for (Locked.Person m : members) on |= m.id == p.id;
                    if (on) continue;
                    if (p.fingerprint == null) say(p.name + " hasn't set up their phone yet", 14);
                    else if (!p.verified) button("Check " + p.name, () -> verify(p));
                    else button("Add " + p.name, () -> App.run(this, () -> {
                        locked().invite(b.id, p.id);
                        return true;
                    }, ok -> members(b)));
                }
            }
            group("Careful", look.bad, 0);
            button(b.mine ? "Delete this room" : "Leave this room", () -> confirm(
                    b.mine ? "Delete this room and everything in it, for everyone?" : "Leave this room?",
                    b.mine ? "Delete" : "Leave", () -> App.run(this, () -> {
                        if (b.mine) locked().deleteBoard(b.id); else locked().remove(b.id, locked().me());
                        return true;
                    }, ok -> list()))).setTextColor(look.bad);
            whenLetIn(() -> members(b));
        });
    }

    /** My answer to someone who asks to be let on a Loyd of mine; the page comes back either way. */
    private void answer(Locked l, Locked.Ask a, boolean let) {
        App.run(this, () -> {
            l.answer(a.id, let);
            if (let) l.sync();                              // they are in the list below at once
            return true;
        }, ok -> people(), this::people);
    }

    /** People and codes, from the list: the people on every Loyd this phone is on, not only the first. */
    private void people() {
        at = BOARD;
        cur = null;
        App.run(this, () -> {
            List<Object[]> each = new java.util.ArrayList<>();          // {the Loyd, its people, my code there, my name there, its address, who asks to be let on}
            for (Locked l : App.all(this))
                if (l.ready()) each.add(new Object[]{l, l.people(), l.myFingerprint(), l.myName(), l.server(), l.asking()});
            return each;
        }, each -> {
            page("People and codes");
            up("Rooms", this::list);
            boolean several = each.size() > 1, oneCode = true;
            for (Object[] e : each) oneCode &= e[2].equals(each.get(0)[2]);
            // Someone asking to be let on comes first: it is the one thing here that waits on you.
            for (Object[] e : each) {
                Locked l = (Locked) e[0];
                @SuppressWarnings("unchecked") List<Locked.Ask> asks = (List<Locked.Ask>) e[5];
                for (Locked.Ask a : asks) {
                    LinearLayout c = card(look.warn, true, null);
                    title(c, a.name + " asks to connect", null);
                    tags(c, "to " + host((String) e[4]), look.soft, a.login.isEmpty() ? null : a.login + " on Tailscale", look.accent2,
                            a.label.isEmpty() ? null : a.label, look.soft);
                    text(c, "Say yes and they become a person on this Loyd. They see nothing until you add them to a room, "
                            + "and you check their code first.", 13, look.soft).setPadding(0, dp(4), 0, 0);
                    links(c, "Let in", (Runnable) () -> answer(l, a, true), "No", (Runnable) () -> answer(l, a, false));
                }
            }
            if (oneCode && !each.isEmpty()) myCode((String) each.get(0)[3], (String) each.get(0)[2]);
            for (Object[] e : each) {
                Locked l = (Locked) e[0];
                @SuppressWarnings("unchecked") List<Locked.Person> everyone = (List<Locked.Person>) e[1];
                if (several) group("On " + host((String) e[4]), look.accent2, everyone.size());
                if (!oneCode) myCode((String) e[3], (String) e[2]);
                if (everyone.isEmpty() && several) say("Nobody else here yet.", 14);
                for (Locked.Person p : everyone) {
                    if (p.fingerprint == null) say(p.name + " · no phone set up yet", 14);
                    else if (p.verified) say(p.name + " · checked", 16);
                    else button((p.changed ? "Their key CHANGED: " : "Check ") + p.name, () -> {
                        cur = l;                            // the check is kept on the Loyd this person is on
                        verify(p);
                    });
                }
            }
        });
    }

    private void myCode(String name, String code) {
        say("Your code (" + name + ")", 14);
        say(grouped(code), 16).setTypeface(android.graphics.Typeface.MONOSPACE);
    }

    private void verify(Locked.Person p) {
        at = BOARD;
        App.run(this, () -> locked().myFingerprint(), mine -> {
            page("Check " + p.name);
            if (p.changed) say("Their key is different from the one you checked before. That happens after a "
                    + "fresh start, and also if someone is pretending to be them.", 15);
            say("Be with them, or on a call where you know their voice. This is the code " + p.name
                    + " should see as their own:", 15);
            say(grouped(p.fingerprint), 18).setTypeface(android.graphics.Typeface.MONOSPACE);
            say("And they should compare yours:", 15);
            say(grouped(mine), 16).setTypeface(android.graphics.Typeface.MONOSPACE);
            button("It matches", () -> App.run(this, () -> {
                locked().verify(p.id, p.fingerprint);
                return true;
            }, ok -> sync(this::list)));
            button("Not now", this::list);
        });
    }

    @Override
    public void onBackPressed() {
        if (backTo != null) backTo.run();
        else if (at.equals(TAB) && board != null) open(board);
        else if (!at.equals(LIST)) list();
        else super.onBackPressed();
    }
}
