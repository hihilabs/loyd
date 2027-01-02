package xyz.hihilabs.own;

import org.json.JSONObject;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

/**
 * Runs the app's locked-board code, off the phone, against a real board server (two people, two phones).
 * Never point it at a live server: it replaces both accounts' keys.
 *   Check room
 *   Check invite <server> <codeA>
 *   Check live <server> <codeA>      (a room that is open on both phones, and a friend let in meanwhile)
 *   Check ask <server> <codeA>
 *   Check files <server> <codeA>
 *   Check desktop <server> <codeA>   (the window's side runs in tests/locked_window.js)
 *   Check edit <server> <codeA> <codeB>
 *   Check two <server1> <server2> <codeA@1> <codeA@2> <codeB@2> <codeB@2 again>
 *   Check term <server> <codeA>      (prints the room; waits for the owner's window to show a terminal in it)
 *   Check vectors <locked-vectors.json>
 *   Check server <http://host:port/> <codeA> <codeB> <codeA2> <codeB2>
 */
final class Check {
    static final class Memory implements Locked.Store {
        String saved;
        public String load() { return saved; }
        public void save(String s) { saved = s; }
    }

    static int passed;

    static void ok(boolean yes, String what) {
        if (!yes) throw new AssertionError("FAILED: " + what);
        passed++;
        System.out.println("ok  " + what);
    }

    interface Call { void run() throws Exception; }

    static String refused(Call c) throws Exception {
        try {
            c.run();
        } catch (Locked.Refused e) {
            return e.getMessage();
        }
        throw new AssertionError("FAILED: should have been refused");
    }

    public static void main(String[] args) throws Exception {
        if (args[0].equals("room")) room();
        else if (args[0].equals("invite")) invite(args[1], args[2]);
        else if (args[0].equals("live")) live(args[1], args[2]);
        else if (args[0].equals("ask")) ask(args[1], args[2]);
        else if (args[0].equals("files")) files(args[1], args[2]);
        else if (args[0].equals("desktop")) desktop(args[1], args[2]);
        else if (args[0].equals("edit")) edit(args[1], args[2], args[3]);
        else if (args[0].equals("two")) two(args[1], args[2], args[3], args[4], args[5], args[6]);
        else if (args[0].equals("vectors")) vectors(args[1]);
        else if (args[0].equals("term")) term(args[1], args[2]);
        else server(args[1], args[2], args[3], args[4], args[5]);
        System.out.println(passed + " passed");
    }

    static void vectors(String file) throws Exception {
        JSONObject v = new JSONObject(Files.readString(Path.of(file)));
        byte[] priv = Crypto.unb64(v.getString("enc_private")), info = Crypto.utf8(v.getString("envelope_info"));
        byte[] sealed = Crypto.unb64(v.getString("sealed")), key = Crypto.unb64(v.getString("board_key"));
        ok(Crypto.b64(Crypto.encPublic(priv)).equals(v.getString("enc_public")), "x25519 public");
        ok(Crypto.b64(Crypto.signPublic(Crypto.unb64(v.getString("sign_private")))).equals(v.getString("sign_public")),
                "ed25519 public");
        ok(java.util.Arrays.equals(Crypto.hpkeOpen(priv, sealed, info), key), "their envelope opens");
        ok(java.util.Arrays.equals(Crypto.hpkeOpen(priv, Crypto.hpkeSeal(Crypto.encPublic(priv), key, info), info), key),
                "our envelope opens");
        ok(Crypto.verify(Crypto.unb64(v.getString("sign_public")), Crypto.unb64(v.getString("signature")),
                Crypto.join(info, sealed)), "their signature");
        ok(new String(Crypto.open(key, Crypto.unb64(v.getString("item_data")), v.getString("item_aad")), "UTF-8")
                .equals(v.getString("item_json")), "their item opens");
        byte[] code = Crypto.random(20);
        ok(java.util.Arrays.equals(Crypto.unbase32(Crypto.base32(code)), code), "recovery code round trip");
    }

    /** The room view needs no server: hot links apart, replies under the note they answer. */
    static void room() {
        java.util.List<Locked.Item> items = new java.util.ArrayList<>();
        String[][] rows = {{"a", null, "talk"}, {"b", null, "talk"}, {"p", null, "pin"}, {"c", "a", "talk"},
                {"d", "c", "talk"}, {"e", "gone", "talk"}, {"x", "y", "talk"}, {"y", "x", "talk"}};
        for (String[] r : rows) {
            Locked.Item it = new Locked.Item();
            it.id = r[0];
            it.replyTo = r[1];
            it.kind = r[2];
            items.add(it);
        }
        Locked.Room room = Locked.room(items);
        StringBuilder order = new StringBuilder();
        for (Locked.Item it : room.talk) order.append(it.id).append(room.depth.get(it.id));
        ok(room.pins.size() == 1 && room.pins.get(0).id.equals("p"), "hot links kept apart from the talk");
        ok(order.toString().startsWith("a0c1d1b0e0"), "replies (and replies to replies) under their note: " + order);
        ok(room.talk.size() == 7, "a loop of replies loses nothing");
        ok(Locked.firstLink("look https://x.com/a?b=1, nice").equals("https://x.com/a?b=1"), "a pasted link is found");
        ok(Locked.firstLink("no link here").isEmpty(), "no link, no link");
        String[] clean = Locked.clean("https://youtube.com/shorts/9cl9?si=abc&t=10&utm_source=x#top");
        ok(clean[0].equals("https://youtube.com/shorts/9cl9?t=10#top") && clean[1].equals("si, utm_source"),
                "inspect finds a link's tracking tags and the link without them: " + clean[0]);
        ok(Locked.clean("https://example.com/a?id=2")[1].isEmpty() && Locked.clean("https://example.com/a?si=1")[0].equals("https://example.com/a"),
                "and leaves a plain link alone");
        ok(Locked.readsAsText("# Plan\n\nBuy wood, caf\u00e9.\n".getBytes(java.nio.charset.StandardCharsets.UTF_8))
                && !Locked.readsAsText(new byte[]{(byte) 0x89, 'P', 'N', 'G', 13, 10, 26, 10, 0, 0}) && !Locked.readsAsText(new byte[0]),
                "inspect tells words from other files");
        // a room's Terminal tab: what each row is called, and which rows are the owner's to end
        JSONObject own = new JSONObject("{\"terminals\":[{\"id\":\"t1\",\"sandbox\":null},{\"id\":\"t2\",\"sandbox\":7}],"
                + "\"people\":[{\"id\":7,\"name\":\"Dexter\"}]}");
        ok(Locked.termName(new JSONObject("{\"id\":\"t1\",\"sandbox\":false,\"yours\":false}"), own).equals("A live terminal"),
                "a shown terminal is a live terminal");
        ok(Locked.termName(new JSONObject("{\"id\":\"t2\",\"sandbox\":true,\"yours\":false}"), own).equals("Dexter\u2019s sandbox"),
                "the owner sees whose sandbox it is");
        ok(Locked.termName(new JSONObject("{\"id\":\"t2\",\"sandbox\":true,\"yours\":false}"), null).equals("A sandbox"),
                "a friend sees only that it is a sandbox");
        ok(Locked.termName(new JSONObject("{\"id\":\"t2\",\"sandbox\":true,\"yours\":true}"), null).equals("Your sandbox"),
                "the one it is for sees it as theirs");
        ok(Locked.termOf(own, "t2").optInt("sandbox") == 7 && Locked.termOf(own, "nope") == null && Locked.termOf(null, "t1") == null,
                "only the owner's own terminals get Take it back or Stop showing");
        ok(Locked.body("id", "t1", "board", JSONObject.NULL).toString().equals("{\"id\":\"t1\",\"board\":null}")
                || Locked.body("id", "t1", "board", JSONObject.NULL).toString().equals("{\"board\":null,\"id\":\"t1\"}"),
                "Stop showing sends the room as null");
    }

    /** Editing: my own note changes for everyone, keeps its place and replies, and works offline. */
    static void edit(String url, String codeA, String codeB) throws Exception {
        Locked a = new Locked(new Wire(), new Memory()), b = new Locked(new Wire(), new Memory());
        a.pair(url, codeA, "A");
        b.pair(url, codeB, "B");
        a.newKeys(a.needsRecovery());
        b.newKeys(b.needsRecovery());
        String board = a.createBoard("Edits");
        a.sync();
        a.verify(b.me(), b.myFingerprint());
        a.invite(board, b.me());
        b.sync();
        b.verify(a.me(), a.myFingerprint());
        b.sync();
        a.write(board, "see https://exmaple.com/v soon", "https://exmaple.com/v", null, "2027-01-02T00:00:00Z");
        a.flush();
        b.sync();
        String note = b.items(board).get(0).id;
        b.write(board, "will do", "", note, "2027-01-02T00:01:00Z");
        b.flush();
        b.seen(board);
        a.sync();

        a.edit(board, note, "see https://example.com/v soon", "2027-01-02T00:02:00Z");
        Locked.Item mine = one(a, board, note);
        ok(mine.changing && mine.text.equals("see https://example.com/v soon") && mine.url.equals("https://example.com/v")
                && !mine.waiting && a.items(board).size() == 2, "my edit shows at once, its link found again, and waits to be sent");
        ok(one(b, board, note).text.contains("exmaple"), "nobody else sees it before it is sent");
        a.edit(board, note, "see https://example.com/v tonight", "2027-01-02T00:03:00Z");
        ok(a.waiting() == 1, "a second change replaces the one that waits");
        ok(a.flush() == 0 && !one(a, board, note).changing && one(a, board, note).edited.equals("2027-01-02T00:03:00Z"),
                "sent, and marked edited");
        b.sync();
        Locked.Room seen = Locked.room(b.items(board));
        ok(seen.talk.get(0).id.equals(note) && seen.talk.get(0).text.equals("see https://example.com/v tonight")
                && !seen.talk.get(0).edited.isEmpty() && seen.talk.get(0).at.equals("2027-01-02T00:00:00Z"),
                "the friend reads the new words, in the same place, marked edited");
        ok(seen.talk.size() == 2 && seen.depth.get(seen.talk.get(1).id) == 1, "the reply still sits under it");
        ok(!b.unseen().containsKey(board), "an edit doesn't count as a new note");
        ok(refused(() -> b.edit(board, note, "mine now", "x")).contains("who wrote"), "only its writer can change a note");
        ok(refused(() -> a.edit(board, note, "   ", "x")).contains("delete it"), "a note can't be edited down to nothing");

        a.write(board, "drfat", "", null, "2027-01-02T00:04:00Z");
        String draft = a.items(board).stream().filter(i -> i.waiting).findFirst().get().id;
        a.edit(board, draft, "draft", "2027-01-02T00:05:00Z");
        ok(a.waiting() == 1 && one(a, board, draft).text.equals("draft") && one(a, board, draft).waiting, "a note not sent yet is changed where it waits");
        a.flush();
        b.sync();
        ok(one(b, board, draft).text.equals("draft") && one(b, board, draft).edited.isEmpty(), "and goes out once, not marked edited");

        a.write(board, Locked.PIN, "Vidoes", "https://example.com/v", "Vidoes", null, "2027-01-02T00:06:00Z");
        a.flush();
        String pin = Locked.room(a.items(board)).pins.get(0).id;
        a.editPin(board, pin, "Videos", "https://example.com/videos", "2027-01-02T00:07:00Z");
        a.flush();
        b.sync();
        Locked.Item link = Locked.room(b.items(board)).pins.get(0);
        ok(link.title.equals("Videos") && link.url.equals("https://example.com/videos") && link.text.equals("Videos"),
                "a hot link's name and address change for everyone");
        ok(refused(() -> a.editPin(board, pin, "Videos", "not a link", "x")).contains("web link"), "a hot link stays a link");
        ok(refused(() -> a.edit(board, pin, "words", "x")).contains("written note"), "a hot link isn't changed as a note");

        a.edit(board, note, "never sent", "2027-01-02T00:08:00Z");
        a.delete(board, note);
        ok(a.waiting() == 0 && a.items(board).stream().noneMatch(i -> i.id.equals(note)), "deleting a note drops the change that waited");
        b.sync();
        ok(b.items(board).stream().noneMatch(i -> i.id.equals(note)), "and it is gone for the friend");
        b.delete(board, b.items(board).stream().filter(i -> i.text.equals("will do")).findFirst().get().id);
        a.edit(board, draft, "draft two", "2027-01-02T00:09:00Z");
        b.sync();
        a.flush();
        a.sync();
        b.sync();
        ok(b.items(board).stream().anyMatch(i -> i.text.equals("draft two")), "later edits keep working");
    }

    static Locked.Item one(Locked l, String board, String id) throws Exception {
        for (Locked.Item it : l.items(board)) if (it.id.equals(id)) return it;
        throw new AssertionError("FAILED: no such note " + id);
    }

    /**
     * A room's Terminal tab, against a real Loyd: the room starts with none; once its owner's window
     * shows a terminal there (this waits up to a minute for that), the phone lists it to watch.
     */
    static void term(String url, String codeA) throws Exception {
        Locked a = new Locked(new Wire(), new Memory());
        a.pair(url, codeA, "A");
        a.newKeys(false);
        String board = a.createBoard("Garden talk");
        ok(a.terminals(board).length() == 0, "a new room shows no terminals");
        ok(!a.token().isEmpty() && a.server().equals(url), "the terminal page gets this room's sign-in and its Loyd");
        System.out.println("BOARD " + board);
        org.json.JSONArray shown = a.terminals(board);
        for (int i = 0; i < 120 && shown.length() == 0; i++) {
            Thread.sleep(500);
            shown = a.terminals(board);
        }
        ok(shown.length() == 1, "the terminal its owner showed is listed");
        JSONObject t = shown.getJSONObject(0);
        ok(!t.optBoolean("yours") && !t.optBoolean("sandbox") && !t.optBoolean("done") && !t.has("cwd"),
                "it is one to watch, with nothing of the owner's folders");
        ok(Locked.termName(t, null).equals("A live terminal"), "and it reads as a live terminal");
        System.out.println("TERM " + t.getString("id"));
    }

    /**
     * The phone's side of the window joining as a second device: sets up a room, prints the recovery
     * code, waits for the window to write, then reads what the window wrote.
     */
    static void desktop(String url, String codeA) throws Exception {
        Locked a = new Locked(new Wire(), new Memory());
        a.pair(url, codeA, "A");
        String recovery = a.newKeys(false);
        String board = a.createBoard("Band room");
        String link = a.invite(board);
        java.util.Map<String, String> q = new java.util.HashMap<>();
        for (String kv : link.substring(link.indexOf('#') + 1).split("&")) q.put(kv.split("=")[0], kv.split("=")[1]);
        Locked g = new Locked(new Wire(), new Memory());
        g.pairInvite(url, q.get("j"), q.get("k"), q.get("f"), "Geoff", "Pixel");
        g.newKeys(false);
        g.sync();
        a.sync();
        g.sync();
        a.write(board, "first https://example.com/set", Locked.firstLink("first https://example.com/set"), null, "2027-01-01T00:00:00Z");
        a.write(board, Locked.PIN, "Playlist", "https://example.com/list", "Playlist", null, "2027-01-01T00:00:01Z");
        a.writeButton(board, "Geoff", Locked.CALL, "+1 503 555 0100", "2027-01-01T00:00:02Z");
        a.putFile(board, "notes.txt", "text/plain", Crypto.utf8("sealed on the phone"), "", "2027-01-01T00:00:03Z");
        a.flush();
        g.write(board, "hi from geoff", "", null, "2027-01-01T00:00:04Z");
        g.flush();
        System.out.println("INVITE " + a.invite(board));
        System.out.println("RECOVERY " + recovery);
        System.out.println("BOARD " + board);
        System.out.flush();
        new java.io.BufferedReader(new java.io.InputStreamReader(System.in)).readLine();
        a.sync();
        List<Locked.Item> items = a.items(board);
        Locked.Item said = null, file = null;
        for (Locked.Item it : items) {
            if (it.text.equals("from the window")) said = it;
            if (it.isFile() && it.title.equals("window.bin")) file = it;
        }
        ok(said != null && said.author == a.me(), "the phone reads what the window wrote, as me");
        ok(a.boards().stream().anyMatch(b -> "Window room".equals(b.name)), "and opens the room the window made (its envelope and signature)");
        ok(a.members(board).stream().anyMatch(p -> p.name.equals("Sam") && p.verified),
                "the phone let in the person who joined from a browser by its invite");
        ok(file != null && a.getFile(file).length == 300000, "and opens the window's file");
        g.sync();
        ok(g.items(board).stream().anyMatch(it -> it.text.equals("from the window")), "so does the friend");
    }

    /** Files and buttons in a room: sealed in pieces, read back whole, and refused when changed. */
    static void files(String url, String codeA) throws Exception {
        Memory am = new Memory();
        Locked a = new Locked(new Wire(), am);
        a.pair(url, codeA, "A");
        a.newKeys(false);
        String board = a.createBoard("Band");
        String link = a.invite(board);
        java.util.Map<String, String> q = new java.util.HashMap<>();
        for (String kv : link.substring(link.indexOf('#') + 1).split("&")) q.put(kv.split("=")[0], kv.split("=")[1]);
        Locked g = new Locked(new Wire(), new Memory());
        g.pairInvite(url, q.get("j"), q.get("k"), q.get("f"), "Geoff", "Pixel");
        g.newKeys(false);
        g.sync();
        a.sync();
        g.sync();
        byte[] song = Crypto.random(500_000), empty = new byte[0];
        a.putFile(board, "demo/take 2.mp3", "audio/mpeg", song, "new take", "2027-01-01T00:00:00Z");
        a.putFile(board, "empty.txt", "text/plain", empty, "", "2027-01-01T00:00:01Z");
        a.flush();
        g.sync();
        List<Locked.Item> seen = g.items(board);
        Locked.Item f = null, e = null;
        for (Locked.Item it : seen) if (it.isFile()) { if (it.title.startsWith("demo")) f = it; else e = it; }
        ok(f != null && e != null && f.title.equals("demo_take 2.mp3") && f.text.contains("488 KB"),
                "a file arrives as a note, with its name made safe and its size");
        ok(f.file.getInt("pieces") == 3, "in sealed pieces of 192 KB");
        ok(java.util.Arrays.equals(g.getFile(f), song), "the friend opens it whole");
        ok(g.getFile(e).length == 0, "an empty file works too");
        // Someone on the server swaps two pieces: the phone notices and opens nothing.
        String token = new JSONObject(am.saved).getString("token"), fid = f.file.getString("id");
        Wire w = new Wire();
        String p1 = new JSONObject(w.call("GET", url + "ideas/api/boards/" + board + "/files/" + fid + "/1", token, null).body)
                .getString("data");
        w.call("PUT", url + "ideas/api/boards/" + board + "/files/" + fid + "/0", token, new JSONObject().put("data", p1).toString());
        Locked.Item swapped = f;
        ok(refused(() -> g.getFile(swapped)).contains("changed"), "a swapped piece is refused");
        ok(refused(() -> a.putFile(board, "big", "", new byte[Locked.MAX_FILE + 1], "", "x")).contains("25 MB"),
                "files go up to 25 MB");
        a.delete(board, f.id);
        g.sync();
        ok(refused(() -> g.getFile(swapped)).contains("isn't here"), "deleting the note takes the file away");
        a.writeButton(board, "Geoff", Locked.CALL, "+1 (503) 555-0100", "2027-01-01T00:00:02Z");
        a.writeButton(board, "Practice space", Locked.MAP, "1 Main St, Portland", "2027-01-01T00:00:03Z");
        ok(refused(() -> a.writeButton(board, "x", Locked.CALL, "not a number", "x")).contains("phone number"),
                "a call button needs a number");
        ok(refused(() -> a.writeButton(board, "x", "run", "rm -rf /", "x")).contains("calls"), "and only does what a phone does");
        a.flush();
        g.sync();
        Locked.Room room = Locked.room(g.items(board));
        ok(room.pins.size() == 2 && room.pins.get(0).button() && room.pins.get(0).act.equals(Locked.CALL)
                && room.pins.get(1).value.equals("1 Main St, Portland"), "buttons sit up top for everyone");
        ok(room.pins.get(0).text.equals("Geoff: Call +1 (503) 555-0100"), "an older app reads a button as a plain note");
    }

    /** A board's maker texts an invite; a friend with no account joins by the link alone. */
    /** What the phone's page does by itself while it is open (BoardsActivity.tick), and what it costs. */
    static void live(String url, String codeA) throws Exception {
        int[] calls = {0};
        Wire wire = new Wire();
        Locked a = new Locked((method, to, token, body) -> {
            calls[0]++;
            return wire.call(method, to, token, body);
        }, new Memory());
        a.pair(url, codeA, "A");
        a.newKeys(false);
        String board = a.createBoard("Band");
        a.write(board, "welcome", "", null, "2027-01-01T00:00:00Z");
        a.sync();
        String still = a.look(board, false);
        calls[0] = 0;
        ok(!a.pending() && a.look(board, false).equals(still) && calls[0] == 1, "a quiet look is one request, and nothing to draw");
        ok(a.look(board, true).equals(still) && calls[0] == 3, "a wide look asks who is in the room too");
        String link = a.invite(board);
        java.util.Map<String, String> q = new java.util.HashMap<>();
        for (String kv : link.substring(link.indexOf('#') + 1).split("&")) q.put(kv.split("=")[0], kv.split("=")[1]);
        ok(a.pending() && !a.hoping() && a.letIn() == null, "an invite that is out is watched; nothing changed yet");
        Locked g = new Locked(new Wire(), new Memory());
        g.pairInvite(url, q.get("j"), q.get("k"), q.get("f"), "Geoff", "Pixel");
        g.newKeys(false);
        ok(g.letIn() == null && g.hoping() && g.boards().isEmpty(), "the friend waits to be let in, and keeps looking");
        String later = a.look(board, true);
        ok(!later.equals(still) && !a.pending() && a.boards().get(0).people == 2, "the maker's open room lets them in, and its page changes");
        ok(board.equals(g.letIn()) && !g.pending() && g.letIn() == null, "the room opens on the friend's phone by itself, once");
        String mine = g.look(board, false);
        a.write(board, "hi Geoff", "", null, "2027-01-01T00:01:00Z");
        a.flush();
        String then = g.look(board, false);
        ok(!then.equals(mine) && g.items(board).size() == 2, "a new note arrives on a look");
        a.edit(board, a.items(board).get(1).id, "hi, Geoff", "2027-01-01T00:02:00Z");
        a.flush();
        ok(!g.look(board, false).equals(then) && g.items(board).get(1).text.equals("hi, Geoff"), "so does a change");
        a.delete(board, a.items(board).get(1).id);
        g.look(board, false);
        ok(g.items(board).size() == 1, "and a note taken away");
        String third = a.invite(board);
        for (String kv : third.substring(third.indexOf('#') + 1).split("&")) q.put(kv.split("=")[0], kv.split("=")[1]);
        Locked h = new Locked(new Wire(), new Memory());
        h.pairInvite(url, q.get("j"), q.get("k"), q.get("f"), "Sam", "Pixel");
        h.newKeys(false);
        h.sync();
        a.look(board, true);
        h.sync();
        h.write(board, "hello all", "", null, "2027-01-01T00:03:00Z");
        h.flush();
        g.look(board, false);
        ok(g.person(h.me()).name.equals("Sam"), "a note from someone new brings their name along");
        a.remove(board, h.me());
        a.write(board, "just us", "", null, "2027-01-01T00:04:00Z");
        a.flush();
        g.look(board, false);
        ok(g.items(board).get(g.items(board).size() - 1).text.equals("just us"), "a note under a new key opens on the same look");
    }

    static void invite(String url, String codeA) throws Exception {
        Locked a = new Locked(new Wire(), new Memory());
        a.pair(url, codeA, "A");
        a.newKeys(false);
        String board = a.createBoard("Friends & collaborators");
        a.write(board, "welcome", "", null, "2027-01-01T00:00:00Z");
        a.flush();
        String link = a.invite(board);
        ok(link.startsWith(url + "#j=") && link.contains("&k=") && link.endsWith("&f=" + a.myFingerprint()),
                "the invite is one link, with my fingerprint in it");
        java.util.Map<String, String> q = new java.util.HashMap<>();
        for (String kv : link.substring(link.indexOf('#') + 1).split("&")) q.put(kv.split("=")[0], kv.split("=")[1]);
        String two = Locked.inviteText("Band", link, "https://login.tailscale.com/admin/invite/abc");
        ok(two.indexOf("admin/invite/abc") < two.indexOf("#j=") && two.contains("You stay signed in to your own account")
                && !Locked.inviteText("Band", link, "").contains("Tailscale"),
                "a friend with their own Tailscale reads the Tailscale step first; one who can open this Loyd gets the link alone");
        ok(!a.share().optBoolean("on") && a.shares(board).length() == 0
                && refused(() -> a.shareLink(board, link.substring(link.indexOf("#j=") + 3, link.indexOf("&k=")))).contains("isn't connected"),
                "a Loyd with no Tailscale key says so, and makes no share link");
        ok(a.invites(board).size() == 1 && !a.invites(board).get(0).used, "the invite waits, unused");
        Locked g = new Locked(new Wire(), new Memory());
        ok(refused(() -> g.pairInvite(url, q.get("j"), Crypto.b64url(Crypto.random(32)), q.get("f"), "Geoff", "Pixel"))
                .contains("wrong"), "a made-up secret is refused");
        g.pairInvite(url, q.get("j"), q.get("k"), q.get("f"), "Geoff", "Pixel");
        ok(g.paired() && g.joining() && g.myName().equals("Geoff"), "the friend pairs by the link, under their own name");
        Locked h = new Locked(new Wire(), new Memory());
        ok(refused(() -> h.pairInvite(url, q.get("j"), q.get("k"), q.get("f"), "Someone", "x")).contains("used"),
                "the link works once");
        g.newKeys(false);
        g.sync();
        ok(!g.joining() && g.person(a.me()).verified && g.byInvite(a.me()), "the friend knows the maker from the link");
        a.sync();
        ok(a.person(g.me()).verified && a.byInvite(g.me()) && a.invites(board).isEmpty(), "the maker's phone checks the proof and lets them in");
        g.sync();
        ok(g.boards().size() == 1 && g.boards().get(0).name.equals("Friends & collaborators")
                && g.items(board).get(0).text.equals("welcome"), "the friend reads the room");
        g.write(board, "thanks!", "", null, "2027-01-01T00:01:00Z");
        g.flush();
        a.sync();
        ok(a.items(board).size() == 2, "and writes in it");
        byte[] s1 = Crypto.random(32), s2 = Crypto.random(32);
        ok(!Crypto.inviteProof(s1, "p", "e", "s").equals(Crypto.inviteProof(s2, "p", "e", "s"))
                && !Crypto.inviteProof(s1, "p", "e", "s").equals(Crypto.inviteProof(s1, "p", "e2", "s")),
                "a proof holds only for that link and those keys");
        String second = a.invite(board);
        String sid = second.substring(second.indexOf("#j=") + 3, second.indexOf("&k="));
        a.takeBack(board, sid);
        ok(a.invites(board).isEmpty(), "an invite can be taken back");
    }

    /** One person on two board servers: the second takes the first's keys, so friends see one person. */
    /** Add a Loyd by asking: a phone with no code and no invite asks, the owner's phone says yes, and the
     * asker is a person there with a guest's standing, who can be checked and added to a room. */
    static void ask(String url, String codeA) throws Exception {
        Wire wire = new Wire();
        Locked a = new Locked(wire, new Memory());
        a.pair(url, codeA, "A");
        a.newKeys(false);
        a.sync();
        ok(a.asking().isEmpty(), "nobody is asking yet");
        boolean[] sees = {false};
        a.nearby(false, sees);
        ok(true, "the owner's phone may ask which Loyds are near (this one can see Tailscale: " + sees[0] + ")");

        String id = java.util.UUID.randomUUID().toString();
        byte[] secret = Crypto.random(32);
        Locked.ask(wire, url, id, secret, "Dexter", "Pixel 9");
        ok(Locked.askState(wire, url, id, secret).equals("waiting"), "an ask waits for the owner");
        ok(Locked.askState(wire, url, id, Crypto.random(32)).equals("gone"), "another phone can't see how it stands");
        Locked d = new Locked(wire, new Memory());
        ok(refused(() -> d.pairAsk(url, id, secret, "Pixel 9")).contains("yes"), "and gets nobody in before a yes");
        a.sync();
        ok(a.asking().size() == 1 && a.asking().get(0).name.equals("Dexter") && a.asking().get(0).label.equals("Pixel 9"),
                "the owner's phone hears who asks at its next sync");
        a.answer(id, true);
        ok(a.asking().isEmpty(), "a yes clears it");
        ok(Locked.askState(wire, url, id, secret).equals("in"), "the asking phone hears the yes");
        d.pairAsk(url, id, secret, "Pixel 9");
        ok(d.paired() && d.myName().equals("Dexter"), "and pairs with its secret, under the name it gave");
        d.newKeys(false);
        d.sync();
        ok(d.nearby(false, null).isEmpty() && d.asking().isEmpty(), "let in by asking is a guest: told nothing about the owner's network");
        ok(d.people().size() == 1 && d.people().get(0).id == a.me(), "they see whoever said yes, to compare codes");
        a.sync();
        Locked.Person seen = a.person(d.me());
        ok(seen.name.equals("Dexter") && seen.fingerprint != null && !seen.verified, "the owner sees them, not yet checked");
        a.verify(d.me(), seen.fingerprint);
        d.verify(a.me(), d.person(a.me()).fingerprint);
        String board = a.createBoard("Shared bench");
        a.invite(board, d.me());
        a.write(board, "welcome", "", null, "2027-01-02T00:00:00Z");
        a.flush();
        d.sync();
        ok(d.boards().size() == 1 && d.items(board).get(0).text.equals("welcome"), "once checked and added, they read the room");
        ok(refused(() -> d.createBoard("Mine")).contains("made by the person who runs it"), "but make no rooms on a Loyd that isn't theirs");

        String id2 = java.util.UUID.randomUUID().toString();
        byte[] secret2 = Crypto.random(32);
        Locked.ask(wire, url, id2, secret2, "Mallory", "");
        ok(refused(() -> d.answer(id2, true)).contains("run this Loyd"), "a guest can't let anyone in");
        a.sync();
        a.answer(id2, false);
        ok(Locked.askState(wire, url, id2, secret2).equals("no"), "a no is heard");
        Locked m = new Locked(wire, new Memory());
        ok(refused(() -> m.pairAsk(url, id2, secret2, "")).contains("said no"), "and lets nobody in");
        Locked.askDrop(wire, url, id2, secret2);
        ok(Locked.askState(wire, url, id2, secret2).equals("gone"), "an ask can be taken back");
    }

    static void two(String url1, String url2, String codeA1, String codeA2, String codeB2, String codeB2again)
            throws Exception {
        Locked a = new Locked(new Wire(), new Memory()), a2 = new Locked(new Wire(), new Memory());
        a.pair(url1, codeA1, "A");
        a.newKeys(false);
        ok(refused(() -> a2.adopt(a)).contains("Pair"), "adopting needs pairing first");
        a2.pair(url2, codeA2, "A");
        a2.adopt(a);
        ok(a2.ready() && a2.personId().equals(a.personId()) && a2.myFingerprint().equals(a.myFingerprint()),
                "the same person, same keys, on the second server");
        a2.adopt(a);
        ok(a2.ready(), "adopting again changes nothing");
        Locked b = new Locked(new Wire(), new Memory());
        b.pair(url2, codeB2, "B");
        b.newKeys(false);
        String board = a2.createBoard("On the second one");
        b.sync();
        a2.sync();
        b.verify(a2.me(), a.myFingerprint());              // the code checked once is the same everywhere
        a2.verify(b.me(), b.myFingerprint());
        a2.invite(board, b.me());
        a2.write(board, "hello from server two", "", null, "2026-12-31T00:00:00Z");
        a2.flush();
        b.sync();
        ok(b.items(board).size() == 1 && b.items(board).get(0).text.equals("hello from server two"), "B reads it there");
        ok(a2.holds(board) && !a.holds(board) && a2.boards().get(0).server.equals(url2), "the board stays on its own server");
        // The Rooms list shows both Loyds' rooms together; a tap has to open the room on the Loyd that holds it.
        List<Locked> both = List.of(a, a2);
        ok(refused(() -> a.items(board)).contains("isn't there any more"), "the first Loyd doesn't know a room on the second");
        ok(Locked.holding(both, board) == a2 && Locked.holding(both, board).items(board).size() == 1,
                "a room on the second Loyd opens on the second Loyd");
        // People and codes reads every Loyd: B is only on the second, so the first one alone shows nobody.
        ok(a.people().isEmpty() && a2.people().size() == 1 && a2.people().get(0).verified,
                "people are listed by the Loyd they are on");
        // A new room is offered on each Loyd, your own one first.
        ok(Locked.ownFirst(List.of(url1, url2), url2).equals(List.of(url2, url1))
                && Locked.ownFirst(List.of(url1, url2), null).equals(List.of(url1, url2))
                && Locked.ownFirst(List.of(url1, url2), "https://elsewhere/").equals(List.of(url1, url2)),
                "your own Loyd is offered first for a new room");
        String onFirst = a.createBoard("On the first one");
        ok(Locked.holding(both, onFirst) == a && Locked.holding(both, "no-such-room") == a,
                "a room on the first Loyd, or one nobody holds, goes to the first");
        Locked b2 = new Locked(new Wire(), new Memory());
        b2.pair(url2, codeB2again, "B's other phone");
        ok(refused(() -> b2.adopt(a)).contains("already has other keys") && !b2.ready(), "someone else's account is never taken over");
    }

    static void server(String url, String codeA, String codeB, String codeA2, String codeB2) throws Exception {
        Memory diskA = new Memory(), diskB = new Memory();
        Locked a = new Locked(new Wire(), diskA), b = new Locked(new Wire(), diskB);
        a.pair(url, codeA, "A");
        b.pair(url, codeB, "B");
        ok(a.ready() == false && a.paired(), "paired, no keys yet");
        String recoveryA = a.needsRecovery() ? null : a.newKeys(false);
        b.newKeys(false);
        ok(recoveryA != null && recoveryA.length() == 39, "keys made, recovery code shown once");

        String board = a.createBoard("Dexter's videos");
        ok(a.boards().get(0).name.equals("Dexter's videos"), "board made and named");
        a.write(board, "watch this", "https://example.com/v", null, "2026-12-29T00:00:00Z");
        ok(a.items(board).get(0).waiting, "written offline, waiting");
        ok(a.flush() == 0 && !a.items(board).get(0).waiting, "sent");

        a.sync();
        ok(refused(() -> a.invite(board, b.me())).contains("Check their code"), "no invite before the check");
        a.verify(b.me(), b.myFingerprint());
        a.invite(board, b.me());
        b.sync();
        ok(b.boards().get(0).needsKey && b.waitingOn(board) == a.me(), "B waits until they check A");
        b.verify(a.me(), a.myFingerprint());
        b.sync();
        ok(b.boards().get(0).name.equals("Dexter's videos"), "B opens the board");
        ok(b.items(board).get(0).url.equals("https://example.com/v"), "B reads the history");
        b.write(board, "got it", "", b.items(board).get(0).id, "2026-12-29T00:01:00Z");
        b.flush();
        a.sync();
        ok(a.items(board).size() == 2 && a.items(board).get(1).text.equals("got it"), "A reads the reply");
        ok(a.search("WATCH").size() == 1 && a.search("nothing").isEmpty(), "search on the phone");
        a.write(board, Locked.PIN, "Community Playlist", "https://communityplaylist.com", "Community Playlist", null,
                "2026-12-29T00:01:30Z");
        a.flush();
        b.sync();
        Locked.Room seen = Locked.room(b.items(board));
        ok(seen.pins.size() == 1 && seen.pins.get(0).title.equals("Community Playlist")
                && seen.pinned("https://communityplaylist.com"), "B sees the hot link");
        ok(seen.talk.size() == 2 && seen.depth.get(seen.talk.get(1).id) == 1, "the reply sits under its note");
        ok(b.search("playlist").size() == 1, "hot links are found by name");
        a.delete(board, seen.pins.get(0).id);
        b.sync();
        String onDisk = diskA.saved;
        ok(!onDisk.isEmpty() && new Locked(new Wire(), diskA).items(board).size() == 2, "survives a restart");

        a.pair(url, codeA2, "A new phone");                     // same phone again
        ok(a.ready() && !a.needsRecovery(), "pairing again keeps the keys");
        Memory diskA2 = new Memory();
        Locked a2 = new Locked(new Wire(), diskA2);
        a2.pair(url, codeB2, "second phone");
        ok(a2.me() == a.me() && a2.needsRecovery(), "a new phone asks for the recovery code");
        ok(a.personId().length() == 36 && !a.personId().equals(b.personId()), "each person has their own id");
        ok(refused(() -> a2.restore(Crypto.base32(Crypto.random(20)))).contains("doesn't open"), "wrong code refused");
        a2.restore(recoveryA);
        a2.sync();
        ok(a2.items(board).size() == 2 && a2.person(b.me()).verified, "restored: notes and who was checked");
        ok(a2.personId().equals(a.personId()), "restored: the same person id");

        a.remove(board, b.me());
        a.write(board, "after you left", "", null, "2026-12-29T00:02:00Z");
        ok(a.flush() == 0 && a.boards().get(0).epoch == 2, "removal makes a new key");
        b.sync();
        ok(b.boards().isEmpty(), "B no longer has the board");
        a2.sync();
        ok(a2.items(board).size() == 3 && !a2.items(board).get(2).unreadable, "A's other phone reads under the new key");
        String mine = a.items(board).get(2).id;
        a.delete(board, mine);
        a2.sync();
        ok(a2.items(board).size() == 2, "delete syncs");
        a.deleteBoard(board);
        ok(a.boards().isEmpty(), "board deleted");
        String pair = a.boardFor(b.me());
        ok(a.boardFor(b.me()).equals(pair) && a.boards().size() == 1, "one board for one person, made once");
        a.write(pair, "just for you", "", null, "2026-12-29T00:03:00Z");
        a.flush();
        b.sync();
        ok(b.items(pair).get(0).text.equals("just for you"), "they read the one idea");
        a.deleteBoard(pair);
    }
}
