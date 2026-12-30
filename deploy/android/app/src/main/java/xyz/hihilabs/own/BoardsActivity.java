package xyz.hihilabs.own;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.WindowManager;
import android.widget.EditText;

import java.time.Instant;
import java.util.List;

/** The locked boards: notes only this app can read. Pair, keys, boards, people. */
public class BoardsActivity extends Screen {
    private static final String LIST = "list", BOARD = "board";
    private String at = LIST, board;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        page("Locked boards");
        start();
    }

    private Locked locked() throws Exception { return App.locked(this); }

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
            else sync(this::list);
        }, this::pairScreen);
    }

    private void pairScreen() {
        page("Locked boards");
        say("Notes here are sealed on your phone. The server that carries them cannot read them.\n\n"
                + "Your own Hi Hi can carry them: through Tailscale it needs no code, or type the one from "
                + "Ideas, then Pair a phone, in your Hi Hi window. On another board server, use the code it shows.", 15);
        String home = Own.address(this);
        if (home != null) button("Use my own Hi Hi", () -> App.run(this, () -> {
            locked().pair(home, "", Build.MODEL);
            return true;
        }, ok -> start()));
        EditText server = field("Board server", InputType.TYPE_TEXT_VARIATION_URI);
        server.setText(home != null ? home.replaceAll("^https://|/$", "") : "hihilabs.xyz");
        EditText code = field("16-character code (none needed through Tailscale)", InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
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
        say("This makes the keys that open your boards. You get a recovery code, shown once. "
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
            sync(this::list);
        });
    }

    private void restoreScreen() {
        page("Welcome back");
        say("This account already has keys. Type your recovery code to open your boards on this phone.", 15);
        EditText code = field("Recovery code", InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        button("Restore", () -> {
            String typed = code.getText().toString();
            App.run(this, () -> {
                locked().restore(typed);
                return true;
            }, ok -> sync(this::list));
        });
        button("I lost the code", () -> confirm("Start over with new keys? What you wrote on locked boards "
                + "before can no longer be opened by you.", "Start over",
                () -> App.run(this, () -> locked().newKeys(true), this::codeScreen)));
    }

    /** Sync, then draw; with no signal, draw what the phone already has. */
    private void sync(Runnable draw) {
        App.run(this, () -> {
            locked().sync();
            return true;
        }, ok -> draw.run(), () -> {
            App.run(this, () -> locked().paired(), paired -> {
                if (paired) draw.run(); else pairScreen();
            });
        });
    }

    // ---- the list
    private void list() {
        at = LIST;
        App.run(this, () -> {
            Locked l = locked();
            return new Object[]{l.boards(), l.waiting()};
        }, got -> {
            @SuppressWarnings("unchecked") List<Locked.Board> boards = (List<Locked.Board>) got[0];
            page("Locked boards");
            if ((int) got[1] > 0) say(got[1] + " waiting to be sent", 14);
            if (boards.isEmpty()) say("No boards yet.", 15);
            for (Locked.Board b : boards)
                button(b.needsKey ? b.name + " (needs a check)" : b.name, () -> open(b.id));
            EditText name = field("New board's name", InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
            button("Make board", () -> {
                String n = name.getText().toString().trim();
                if (n.isEmpty()) return;
                App.run(this, () -> locked().createBoard(n), this::open);
            });
            EditText words = field("Search your locked notes", 0);
            button("Search", () -> search(words.getText().toString()));
            button("People and codes", this::people);
            button("Refresh", () -> sync(this::list));
        });
    }

    private void search(String words) {
        at = BOARD;
        App.run(this, () -> locked().search(words), found -> {
            page("Found " + found.size());
            for (Locked.Item it : found) button(line(it), () -> open(it.board));
            button("Back", this::list);
        });
    }

    private static String line(Locked.Item it) {
        if (it.unreadable) return "(can't be opened on this phone)";
        return it.url.isEmpty() ? it.text : it.text.isEmpty() ? it.url : it.text + "\n" + it.url;
    }

    // ---- one board
    private void open(String id) {
        board = id;
        at = BOARD;
        App.run(this, () -> {
            Locked l = locked();
            List<Locked.Item> items = l.items(id);
            String[] who = new String[items.size()];
            for (int i = 0; i < who.length; i++) who[i] = l.person(items.get(i).author).name;
            Locked.Board found = null;
            for (Locked.Board b : l.boards()) if (b.id.equals(id)) found = b;
            if (found == null) throw new Locked.Refused("That board isn't there any more.", 404);
            int on = l.waitingOn(id);
            return new Object[]{found, items, who, on == 0 ? null : l.person(on)};
        }, got -> {
            Locked.Board b = (Locked.Board) got[0];
            @SuppressWarnings("unchecked") List<Locked.Item> items = (List<Locked.Item>) got[1];
            String[] who = (String[]) got[2];
            Locked.Person check = (Locked.Person) got[3];
            page(b.name);
            if (b.needsKey && check != null) {
                say("To open this board, compare codes with " + check.name + " first.", 15);
                button("Check " + check.name, () -> verify(check));
            } else if (b.needsKey) {
                say("Waiting for someone on this board to send you its key.", 15);
            }
            for (int i = 0; i < items.size(); i++) {
                Locked.Item it = items.get(i);
                String when = it.waiting ? "waiting to be sent" : it.at.length() < 10 ? "" : it.at.substring(0, 10);
                say(who[i] + " · " + when, 12);
                say(line(it), 16).setTextIsSelectable(true);
                if (!it.url.isEmpty()) button("Open link", () -> link(it.url));
                if (it.author == 0 || who[i].equals("You") || b.mine)
                    button("Delete", () -> confirm("Delete this note for everyone?", "Delete", () -> App.run(this, () -> {
                        locked().delete(id, it.id);
                        return true;
                    }, ok -> open(id))));
            }
            EditText note = field("Write a note or paste a link", InputType.TYPE_TEXT_FLAG_MULTI_LINE
                    | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
            button("Add", () -> {
                String words = note.getText().toString().trim();
                if (words.isEmpty()) return;
                App.run(this, () -> {
                    locked().write(id, words, "", null, Instant.now().toString());
                    return true;
                }, ok -> sync(() -> open(id)));
            });
            button("People on this board", () -> members(b));
            button("Refresh", () -> sync(() -> open(id)));
            button("Back", this::list);
        });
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
            return new Object[]{l.members(b.id), l.people()};
        }, got -> {
            @SuppressWarnings("unchecked") List<Locked.Person> members = (List<Locked.Person>) got[0];
            @SuppressWarnings("unchecked") List<Locked.Person> everyone = (List<Locked.Person>) got[1];
            page("On " + b.name);
            for (Locked.Person p : members) {
                say(p.name + (p.id == b.owner ? " (made it)" : "") + (p.verified || p.name.equals("You") ? "" : " · not checked"), 16);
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
            button(b.mine ? "Delete this board" : "Leave this board", () -> confirm(
                    b.mine ? "Delete this board and everything on it, for everyone?" : "Leave this board?",
                    b.mine ? "Delete" : "Leave", () -> App.run(this, () -> {
                        if (b.mine) locked().deleteBoard(b.id); else locked().remove(b.id, locked().me());
                        return true;
                    }, ok -> list())));
            button("Back", () -> open(b.id));
        });
    }

    private void people() {
        at = BOARD;
        App.run(this, () -> {
            Locked l = locked();
            return new Object[]{l.people(), l.myFingerprint(), l.myName()};
        }, got -> {
            @SuppressWarnings("unchecked") List<Locked.Person> everyone = (List<Locked.Person>) got[0];
            page("People and codes");
            say("Your code (" + got[2] + ")", 14);
            say(grouped((String) got[1]), 16).setTypeface(android.graphics.Typeface.MONOSPACE);
            for (Locked.Person p : everyone) {
                if (p.fingerprint == null) say(p.name + " · no phone set up yet", 14);
                else if (p.verified) say(p.name + " · checked", 16);
                else button((p.changed ? "Their key CHANGED: " : "Check ") + p.name, () -> verify(p));
            }
            button("Back", this::list);
        });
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
        if (at.equals(BOARD)) list();
        else super.onBackPressed();
    }
}
