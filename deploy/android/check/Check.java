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
 *   Check two <server1> <server2> <codeA@1> <codeA@2> <codeB@2> <codeB@2 again>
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
        else if (args[0].equals("two")) two(args[1], args[2], args[3], args[4], args[5], args[6]);
        else if (args[0].equals("vectors")) vectors(args[1]);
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
    }

    /** A board's maker texts an invite; a friend with no account joins by the link alone. */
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
