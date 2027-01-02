package xyz.hihilabs.own;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.security.GeneralSecurityException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Iterator;
import java.util.List;
import java.util.UUID;

/**
 * The phone's half of the locked boards. The server files sealed bytes; everything that can be
 * trusted is decided here: a board key goes only to a person whose fingerprint was checked, and
 * is taken only when signed by one. No Android here, so it can be tested against the real server.
 * Not thread safe: the app runs every call on one thread.
 */
final class Locked {
    /** The wire. The token is null only when pairing. */
    interface Http {
        Reply call(String method, String url, String token, String body) throws IOException;
    }

    static final class Reply {
        final int status;
        final String body;

        Reply(int status, String body) {
            this.status = status;
            this.body = body;
        }
    }

    /** Where the state lives between runs (encrypted at rest on the phone). */
    interface Store {
        String load() throws Exception;
        void save(String state) throws Exception;
    }

    static final class Refused extends Exception {
        final int status;

        Refused(String message, int status) {
            super(message);
            this.status = status;
        }
    }

    static final class Person {
        int id;
        String name, fingerprint;       // fingerprint null: they have no keys yet
        boolean verified, changed;      // changed: checked before, and the server's key differs now
    }

    static final class Board {
        String id, name, server = "";
        int owner, epoch;
        boolean mine, needsKey, needsRotation;
        // For the list of rooms: notes from others since it was last opened here, whether it is a
        // project's room (as last heard from its Loyd), and who made it.
        int unseen;
        boolean project;
        String from = "";
        // Who else is in it, as of the last sync: what makes a room private (only you) or shared.
        // people is 0 when nothing has said yet (a room not synced since an older app).
        int people;
        List<String> with = new ArrayList<>();

        static final int UNKNOWN = 0, PRIVATE = 1, SHARED = 2;

        int level() { return people == 1 ? PRIVATE : people > 1 || !mine ? SHARED : UNKNOWN; }

        /** "You and Dexter", "You, Dexter and Sam", "You and 4 others"; or who made it when names aren't known. */
        String who() {
            if (level() != SHARED) return level() == PRIVATE ? "Only you are in it" : "";
            if (with.isEmpty() || with.size() > 3) {
                int others = Math.max(people, with.size() + 1) - 1;
                return others < 1 ? "from " + from : others == 1 ? "You and 1 other person" : "You and " + others + " other people";
            }
            StringBuilder out = new StringBuilder("You");
            for (int i = 0; i < with.size(); i++) out.append(i == with.size() - 1 ? " and " : ", ").append(with.get(i));
            return out.toString();
        }
    }

    /** What a note is for. Old notes, and notes from older apps, carry no kind and are talk. */
    static final String TALK = "talk", PIN = "pin", BUTTON = "button", FILE = "file";
    // What a button does on the phone that taps it. Nothing runs on anyone else's machine.
    static final String CALL = "call", MAP = "map", TEXT = "text";
    static final int MAX_FILE = 25 * 1024 * 1024, PIECE = 192 * 1024;

    static final class Item {
        String id, board, kind = TALK, text = "", url = "", title = "", replyTo, at = "";
        String edited = "";             // when its author last changed it; "" when never
        boolean changing;               // a change of mine that is still waiting to be sent
        String act = "", value = "";    // a button: call, map or text, and the number or address
        JSONObject file;                // a file: id, key, size, pieces, type, sha256 (inside the sealed note)
        int author;
        boolean waiting, unreadable;    // waiting: still in the outbox

        /** Up top with the hot links: a pinned link or a button. */
        boolean pin() { return PIN.equals(kind) || BUTTON.equals(kind); }

        boolean button() { return BUTTON.equals(kind); }

        boolean isFile() { return FILE.equals(kind); }
    }

    /** A board read as a room: its hot links, and its talk with each reply under the note it answers. */
    static final class Room {
        final List<Item> pins = new ArrayList<>(), talk = new ArrayList<>();
        final java.util.Map<String, Integer> depth = new java.util.HashMap<>();
        final java.util.Map<String, Item> byId = new java.util.HashMap<>();

        boolean pinned(String url) {
            for (Item p : pins) if (!p.button() && p.url.equals(url)) return true;
            return false;
        }
    }

    /** Pins first, then talk in order, replies right after what they answer (one level of indent is
     * enough on a phone: a reply to a reply sits under the same note). Pure, so the check can run it. */
    static Room room(List<Item> items) {
        Room r = new Room();
        java.util.Map<String, List<Item>> replies = new java.util.LinkedHashMap<>();
        List<Item> top = new ArrayList<>();
        for (Item it : items) {
            r.byId.put(it.id, it);
            if (it.pin() && !it.unreadable) r.pins.add(it);
        }
        for (Item it : items) {
            if (it.pin() && !it.unreadable) continue;
            String root = it.replyTo;
            for (int hops = 0; root != null && hops < 20; hops++) {            // climb to the note that started it
                Item up = r.byId.get(root);
                if (up == null || up.pin()) { root = null; break; }
                if (up.replyTo == null || !r.byId.containsKey(up.replyTo)) break;
                root = up.replyTo;
            }
            if (root == null || root.equals(it.id)) top.add(it);
            else {
                if (!replies.containsKey(root)) replies.put(root, new ArrayList<>());
                replies.get(root).add(it);
            }
        }
        for (Item it : top) {
            r.talk.add(it);
            r.depth.put(it.id, 0);
            List<Item> under = replies.get(it.id);
            if (under != null) for (Item u : under) {
                r.talk.add(u);
                r.depth.put(u.id, 1);
            }
        }
        for (Item it : items)                                   // never lose one, even in a loop of replies
            if (!r.depth.containsKey(it.id) && !(it.pin() && !it.unreadable)) {
                r.talk.add(it);
                r.depth.put(it.id, 0);
            }
        return r;
    }

    private static final java.util.regex.Pattern LINK = java.util.regex.Pattern.compile("https?://[^\\s<>\"]+");

    /** The first web link in what was typed, so a pasted link opens with a tap. "" when there is none. */
    static String firstLink(String text) {
        java.util.regex.Matcher m = LINK.matcher(text == null ? "" : text);
        if (!m.find()) return "";
        return m.group().replaceAll("[.,;:!?)\\]]+$", "");
    }

    private final Http http;
    private final Store store;
    private JSONObject s;

    Locked(Http http, Store store) throws Exception {
        this.http = http;
        this.store = store;
        String saved = store.load();
        s = saved == null ? new JSONObject() : new JSONObject(saved);
        for (String k : new String[]{"boards", "people", "verified", "checked", "invites", "by_invite"})
            if (!s.has(k)) s.put(k, new JSONObject());
        if (!s.has("outbox")) s.put("outbox", new JSONArray());
    }

    private void save() throws Exception { store.save(s.toString()); }

    boolean paired() { return s.has("token"); }
    boolean ready() { return paired() && s.has("enc") && s.has("pid"); }
    int me() { return s.optInt("user"); }
    /** My name inside everything sealed or signed, the same on every server. */
    String personId() { return s.optString("pid"); }
    String myName() { return s.optString("name"); }
    String server() { return s.optString("server"); }
    /** This phone's sign-in on that Loyd, for the one page that asks it as this person (a room's terminal). */
    String token() { return s.optString("token", ""); }
    int waiting() throws JSONException { return s.getJSONArray("outbox").length(); }

    // ---- the wire
    private JSONObject api(String method, String path, JSONObject body) throws Exception {
        Reply r = http.call(method, s.getString("server") + "ideas/api/" + path, s.optString("token", null),
                body == null ? null : body.toString());
        JSONObject out;
        try {
            out = new JSONObject(r.body);
        } catch (JSONException e) {
            throw new Refused("The server didn't answer like a room server (" + r.status + ").", r.status);
        }
        if (r.status == 401) {
            s.remove("token");
            save();
        }
        if (r.status != 200) throw new Refused(out.optString("error", "refused (" + r.status + ")"), r.status);
        return out;
    }

    /**
     * The terminals shown in a room, as its Loyd lists them to this person: id, title, done, sandbox
     * (one the owner opened for somebody) and yours (that somebody is you). An older Loyd has none.
     */
    JSONArray terminals(String board) throws Exception {
        try {
            JSONArray out = api("GET", "boards/" + board + "/terminals", null).optJSONArray("terminals");
            return out == null ? new JSONArray() : out;
        } catch (Refused e) {
            if (e.status == 404 || e.status == 405) return new JSONArray();
            throw e;
        }
    }

    /** The owner's own record of a terminal shown in the room (from their Loyd's term/room), or null. */
    static JSONObject termOf(JSONObject own, String id) {
        JSONArray mine = own == null ? null : own.optJSONArray("terminals");
        for (int i = 0; mine != null && i < mine.length(); i++) {
            JSONObject t = mine.optJSONObject(i);
            if (t != null && id.equals(t.optString("id"))) return t;
        }
        return null;
    }

    /** What to call a terminal in the room's list. Only its owner knows whose sandbox a sandbox is. */
    static String termName(JSONObject t, JSONObject own) {
        if (t.optBoolean("yours")) return "Your sandbox";
        if (!t.optBoolean("sandbox")) return "A live terminal";
        JSONObject mine = termOf(own, t.optString("id"));
        JSONArray people = own == null ? null : own.optJSONArray("people");
        for (int i = 0; mine != null && people != null && i < people.length(); i++) {
            JSONObject p = people.optJSONObject(i);
            if (p != null && !mine.isNull("sandbox") && p.optInt("id", -1) == mine.optInt("sandbox", -2))
                return p.optString("name", "Someone") + "\u2019s sandbox";
        }
        return "A sandbox";
    }

    /** A small JSON body from name, value pairs. */
    static JSONObject body(Object... pairs) {
        JSONObject out = new JSONObject();
        try {
            for (int i = 0; i + 1 < pairs.length; i += 2) out.put((String) pairs[i], pairs[i + 1]);
        } catch (JSONException e) {
            throw new IllegalArgumentException(e);
        }
        return out;
    }

    // ---- pairing and keys
    /** Trades the code from /ideas/phones/ for this phone's token. */
    void pair(String server, String code, String label) throws Exception {
        if (!server.equals(server()) && s.has("server")) forget();     // another server, other boards
        s.put("server", server);
        s.remove("token");
        JSONObject r = api("POST", "pair", new JSONObject().put("code", code).put("label", label));
        if (s.has("user") && s.getInt("user") != r.getInt("user")) forget();   // somebody else's keys
        s.put("server", server).put("token", r.getString("token"))
                .put("user", r.getInt("user")).put("name", r.getString("name"));
        save();
    }

    /** True when this board lives on this server. */
    boolean holds(String board) throws JSONException { return s.getJSONObject("boards").has(board); }

    /**
     * Whichever of the phone's Loyds holds this room, else the first one. A room is read and written
     * on its own Loyd: asking the first one for a room that lives on another says it is gone.
     */
    static Locked holding(List<Locked> all, String board) throws JSONException {
        for (Locked l : all) if (l.holds(board)) return l;
        return all.get(0);
    }

    /** Loyds in the order a person would pick from: their own Loyd first when it is among them, the rest as they were. */
    static List<String> ownFirst(List<String> servers, String own) {
        List<String> out = new ArrayList<>(servers);
        if (own != null && out.remove(own)) out.add(0, own);
        return out;
    }

    /**
     * The same person on one more board server: this phone's keys, person id and who was checked, taken
     * from the phone's first server, so friends see one person everywhere and one recovery code opens all.
     * Refused when this account already holds someone else's keys.
     */
    void adopt(Locked from) throws Exception {
        if (!from.ready()) throw new Refused("Set up rooms on your first Loyd before adding another.", 409);
        if (!paired()) throw new Refused("Pair with this Loyd first.", 401);
        if (ready() && personId().equals(from.personId())) return;
        JSONObject me = api("GET", "me", null);
        for (String k : new String[]{"pid", "enc", "sign", "rk"}) s.put(k, from.s.getString(k));
        s.put("verified", new JSONObject(from.s.getJSONObject("verified").toString()));
        if (me.isNull("key")) putKey(false);
        else if (!me.getJSONObject("key").getString("person").equals(personId())
                || !myPublic("enc").equals(me.getJSONObject("key").getString("enc_public"))) {
            for (String k : new String[]{"pid", "enc", "sign", "rk"}) s.remove(k);
            throw new Refused("Your account on " + server() + " already has other keys. Restore them there with "
                    + "that recovery code instead.", 409);
        }
        save();
    }

    private void forget() throws JSONException {
        for (String k : new String[]{"enc", "sign", "rk", "pid"}) s.remove(k);
        s.put("boards", new JSONObject()).put("people", new JSONObject())
                .put("verified", new JSONObject()).put("checked", new JSONObject()).put("outbox", new JSONArray());
    }

    /** True when this account already has keys that this phone must restore with the recovery code. */
    boolean needsRecovery() throws Exception {
        JSONObject me = api("GET", "me", null);
        if (me.isNull("key")) return false;
        return !s.has("enc") || !s.has("pid") || !me.getJSONObject("key").getString("person").equals(personId())
                || !myPublic("enc").equals(me.getJSONObject("key").getString("enc_public"));
    }

    private String myPublic(String which) throws Exception {
        byte[] priv = Crypto.unb64(s.getString(which));
        return Crypto.b64(which.equals("enc") ? Crypto.encPublic(priv) : Crypto.signPublic(priv));
    }

    /** Makes this person's keys and returns the recovery code, which is shown once and not kept. */
    String newKeys(boolean replace) throws Exception {
        byte[] code = Crypto.random(20);
        JSONObject before = new JSONObject(s.toString());
        forgetBoards();
        s.put("pid", UUID.randomUUID().toString()).put("enc", Crypto.b64(Crypto.newEncPrivate())).put("sign", Crypto.b64(Crypto.newSignPrivate()))
                .put("rk", Crypto.b64(Crypto.recoveryKey(code)));
        try {
            putKey(replace);
        } catch (Exception e) {
            s = before;
            throw e;
        }
        save();
        return Crypto.base32(code).replaceAll("(.{4})(?=.)", "$1-");
    }

    private void forgetBoards() throws JSONException {
        s.put("boards", new JSONObject()).put("verified", new JSONObject()).put("checked", new JSONObject()).put("outbox", new JSONArray());
    }

    private String recoveryAad() throws JSONException { return "hihi-locked-v1|recovery|" + s.getString("pid"); }

    private void putKey(boolean replace) throws Exception {
        JSONObject secret = new JSONObject().put("enc", s.getString("enc")).put("sign", s.getString("sign"))
                .put("verified", s.getJSONObject("verified"));
        byte[] blob = Crypto.seal(Crypto.unb64(s.getString("rk")), Crypto.utf8(secret.toString()), recoveryAad());
        JSONObject body = new JSONObject().put("person", personId()).put("enc_public", myPublic("enc")).put("sign_public", myPublic("sign"))
                .put("recovery_blob", Crypto.b64(blob));
        if (replace) body.put("replace", true);
        api("PUT", "key", body);
    }

    void restore(String typed) throws Exception {
        byte[] code = Crypto.unbase32(typed);
        if (code == null) throw new Refused("A recovery code is 32 letters and numbers.", 400);
        JSONObject me = api("GET", "me", null);
        if (me.isNull("key")) throw new Refused("This account has no keys to restore.", 409);
        byte[] rk = Crypto.recoveryKey(code);
        JSONObject secret;
        String had = s.optString("pid", null);
        s.put("pid", me.getString("person"));
        try {
            secret = new JSONObject(new String(Crypto.open(rk, Crypto.unb64(me.getString("recovery_blob")),
                    recoveryAad()), "UTF-8"));
        } catch (GeneralSecurityException e) {
            if (had == null) s.remove("pid"); else s.put("pid", had);
            throw new Refused("That recovery code doesn't open these keys.", 403);
        }
        forgetBoards();
        s.put("enc", secret.getString("enc")).put("sign", secret.getString("sign")).put("rk", Crypto.b64(rk))
                .put("verified", secret.getJSONObject("verified"));
        if (!myPublic("enc").equals(me.getJSONObject("key").getString("enc_public"))
                || !myPublic("sign").equals(me.getJSONObject("key").getString("sign_public"))) {
            s.remove("enc");
            throw new Refused("The server's keys don't match your recovery copy. Don't use this room server.", 409);
        }
        save();
    }

    // ---- people and trust
    String myFingerprint() throws Exception {
        return Crypto.fingerprint(Crypto.unb64(myPublic("enc")), Crypto.unb64(myPublic("sign")));
    }

    private static String fingerprintOf(JSONObject person) throws Exception {
        if (person == null || !person.has("enc_public")) return null;
        return Crypto.fingerprint(Crypto.unb64(person.getString("enc_public")),
                Crypto.unb64(person.getString("sign_public")));
    }

    private boolean trusted(int user) throws Exception {
        JSONObject row = s.getJSONObject("people").optJSONObject(String.valueOf(user));
        if (row == null || !row.has("person")) return false;
        String seen = s.getJSONObject("verified").optString(row.getString("person"), null);
        return seen != null && seen.equals(fingerprintOf(row));       // person id and key, pinned together
    }

    Person person(int id) throws Exception {
        JSONObject row = s.getJSONObject("people").optJSONObject(String.valueOf(id));
        Person p = new Person();
        p.id = id;
        p.name = id == me() ? "You" : row == null ? "Someone who left" : row.getString("name");
        p.fingerprint = fingerprintOf(row);
        p.verified = trusted(id);
        p.changed = !p.verified && (s.getJSONObject("checked").has(String.valueOf(id))
                || row != null && s.getJSONObject("verified").has(row.optString("person")));
        return p;
    }

    List<Person> people() throws Exception {
        List<Person> out = new ArrayList<>();
        for (String id : keys(s.getJSONObject("people")))
            if (Integer.parseInt(id) != me()) out.add(person(Integer.parseInt(id)));
        Collections.sort(out, (a, b) -> a.name.compareToIgnoreCase(b.name));
        return out;
    }

    /** The person compared this fingerprint with the other phone and said it matches. */
    void verify(int user, String fingerprint) throws Exception {
        if (!fingerprint.equals(person(user).fingerprint))
            throw new Refused("Their key changed while you were looking. Compare again.", 409);
        String id = personIdOf(user);
        s.getJSONObject("verified").put(id, fingerprint);
        s.getJSONObject("checked").put(String.valueOf(user), id);
        save();
        putKey(false);                      // the recovery copy remembers who was checked
    }

    private static List<String> keys(JSONObject o) {
        List<String> out = new ArrayList<>();
        for (Iterator<String> i = o.keys(); i.hasNext(); ) out.add(i.next());
        return out;
    }

    private String personIdOf(int user) throws Exception {
        if (user == me()) return personId();
        return s.getJSONObject("people").getJSONObject(String.valueOf(user)).getString("person");
    }

    private void keepPerson(JSONObject row) throws JSONException {
        JSONObject p = new JSONObject().put("name", row.getString("name"));
        if (!row.isNull("key")) {
            JSONObject key = row.getJSONObject("key");
            p.put("person", key.getString("person")).put("enc_public", key.getString("enc_public")).put("sign_public", key.getString("sign_public"));
        }
        s.getJSONObject("people").put(String.valueOf(row.getInt("id")), p);
    }

    // ---- sync
    /** Send what is waiting, then bring in what is new. */
    void sync() throws Exception {
        JSONObject me = api("GET", "me", null);
        JSONArray people = api("GET", "people", null).getJSONArray("people");
        for (int i = 0; i < people.length(); i++) keepPerson(people.getJSONObject(i));
        joined();
        JSONArray listed = me.getJSONArray("boards");
        JSONObject boards = s.getJSONObject("boards");
        List<String> gone = keys(boards);
        for (int i = 0; i < listed.length(); i++) {
            JSONObject card = listed.getJSONObject(i);
            String id = card.getString("id");
            gone.remove(id);
            JSONObject b = boards.optJSONObject(id);
            if (b == null) {
                b = new JSONObject().put("keys", new JSONObject()).put("items", new JSONObject()).put("cursor", 0);
                boards.put(id, b);
            }
            for (String k : new String[]{"owner", "epoch", "needs_rotation", "name_data", "name_epoch"})
                b.put(k, card.get(k));
            if (card.has("people")) b.put("people", card.getInt("people"));    // newer Loyds say how many are in it
            takeKeys(id, b);
            takeItems(id, b);
        }
        for (String id : gone) boards.remove(id);
        save();
        flush();
        checkInvites();
        for (String id : keys(boards)) {
            handOn(id);
            if (board(id).getInt("owner") != me() && key(board(id), board(id).getInt("epoch")) != null) s.remove("let_in");
        }
        try {
            s.put("asks", api("GET", "asks", null).getJSONArray("asks"));
        } catch (Refused e) {
            if (e.status == 401) throw e;
            s.remove("asks");                               // I'm a guest here, or this Loyd is from before asks
        }
        save();
    }

    // ---- Loyds near this one, and asking to connect
    /** A Loyd that a Loyd of mine can see on its owner's Tailscale (nearby.py there). */
    static final class Near {
        String address, name, owner = "";
        boolean mine, here, asks, signin;
    }

    /**
     * The Loyds this Loyd can see. Empty from a Loyd I'm a guest on, or one from before it could look.
     * sees[0] is set when this Loyd could read its Tailscale at all.
     */
    List<Near> nearby(boolean fresh, boolean[] sees) throws Exception {
        List<Near> out = new ArrayList<>();
        JSONObject got;
        try {
            got = api("GET", "nearby" + (fresh ? "?fresh=1" : ""), null);
        } catch (Refused e) {
            if (e.status == 403 || e.status == 404) return out;
            throw e;
        }
        if (got.optBoolean("tailscale") && sees != null) sees[0] = true;
        JSONArray rows = got.optJSONArray("loyds");
        for (int i = 0; rows != null && i < rows.length(); i++) {
            JSONObject r = rows.getJSONObject(i);
            Near n = new Near();
            n.address = r.optString("address");
            n.name = r.optString("name");
            n.owner = r.optString("owner");
            n.mine = r.optBoolean("mine");
            n.here = r.optBoolean("here");
            n.asks = r.optBoolean("asks");
            n.signin = r.optBoolean("signin");
            if (n.address.startsWith("https://") && n.address.endsWith("/")) out.add(n);
        }
        return out;
    }

    /** Someone asking to be let on to this Loyd, as last heard in a sync. */
    static final class Ask {
        String id, name, login = "", label = "";
    }

    List<Ask> asking() throws JSONException {
        List<Ask> out = new ArrayList<>();
        JSONArray rows = s.optJSONArray("asks");
        for (int i = 0; rows != null && i < rows.length(); i++) {
            JSONObject r = rows.getJSONObject(i);
            Ask a = new Ask();
            a.id = r.getString("id");
            a.name = r.optString("name");
            a.login = r.optString("login");
            a.label = r.optString("label");
            out.add(a);
        }
        return out;
    }

    /** Yes makes them a person here, to add to rooms once their code is checked. No tells their phone so. */
    void answer(String ask, boolean let) throws Exception {
        api("POST", "asks/" + ask, new JSONObject().put("let", let));
        JSONArray rows = s.optJSONArray("asks"), left = new JSONArray();
        for (int i = 0; rows != null && i < rows.length(); i++)
            if (!rows.getJSONObject(i).getString("id").equals(ask)) left.put(rows.getJSONObject(i));
        s.put("asks", left);
        save();
    }

    private static JSONObject open(Http http, String server, String path, JSONObject body) throws Exception {
        Reply r = http.call("POST", server + "ideas/api/" + path, null, body.toString());
        JSONObject out;
        try {
            out = new JSONObject(r.body);
        } catch (JSONException e) {
            throw new Refused("Nothing like a Loyd answered there (" + r.status + ").", r.status);
        }
        if (r.status != 200) throw new Refused(out.optString("error", "refused (" + r.status + ")"), r.status);
        return out;
    }

    /** What the asking phone shows instead of its secret: 64 hex characters; the Loyd keeps only their hash. */
    static String askAuth(byte[] secret) { return Crypto.hex(secret); }

    /**
     * Asks a Loyd this phone has no way in to yet to let me on, by the name I go by. Nothing comes back but
     * "asked": whoever runs that Loyd says yes or no. The secret stays on this phone and is the only thing
     * that can pick the answer up.
     */
    static void ask(Http http, String server, String id, byte[] secret, String name, String label) throws Exception {
        open(http, server, "ask", new JSONObject().put("id", id).put("digest", Crypto.sha256hex(askAuth(secret)))
                .put("name", name).put("label", label));
    }

    /** Where my ask stands: "waiting", "in", "no", or "gone" when it ran out or that Loyd forgot it. */
    static String askState(Http http, String server, String id, byte[] secret) throws Exception {
        try {
            return open(http, server, "ask/state", new JSONObject().put("id", id).put("auth", askAuth(secret))).optString("state");
        } catch (Refused e) {
            if (e.status == 404) return "gone";
            throw e;
        }
    }

    static void askDrop(Http http, String server, String id, byte[] secret) throws Exception {
        try {
            open(http, server, "ask/drop", new JSONObject().put("id", id).put("auth", askAuth(secret)));
        } catch (Refused e) {
            if (e.status != 404) throw e;
        }
    }

    /** After a yes: trades the ask's secret for this phone's token there. */
    void pairAsk(String server, String id, byte[] secret, String label) throws Exception {
        if (!server.equals(server()) && s.has("server")) forget();
        s.put("server", server);
        s.remove("token");
        JSONObject r = api("POST", "pair", new JSONObject().put("ask", id).put("auth", askAuth(secret)).put("label", label));
        if (s.has("user") && s.getInt("user") != r.getInt("user")) forget();
        s.put("server", server).put("token", r.getString("token"))
                .put("user", r.getInt("user")).put("name", r.getString("name"));
        save();
    }

    // ---- while a page is open: small looks between syncs
    /**
     * New notes in one room, for the page showing it. One request while nothing happens; a whole sync only when
     * that is what it takes: a note waits to go, this room's key is missing, someone new wrote, or (on a wide
     * look) an invite is out. Returns the room's mark: another mark means there is something else to draw.
     */
    String look(String id, boolean wide) throws Exception {
        JSONObject b = board(id);
        int was = b.getInt("cursor");
        takeItems(id, b);
        boolean moved = b.getInt("cursor") != was;
        if (moved) save();
        boolean locked = key(b, b.getInt("epoch")) == null;
        if (waiting() > 0 || (locked && (wide || b.optInt("unchecked") == 0)) || (moved && strange(b))
                || (wide && s.getJSONObject("invites").length() > 0)) sync();
        else if (wide) {
            handOn(id);                                     // who is in it, and a key for someone just let in
            save();
        }
        return mark(id);
    }

    /** A note here came from someone this phone hasn't met, or under a key it doesn't have. */
    private boolean strange(JSONObject b) throws JSONException {
        JSONObject items = b.getJSONObject("items");
        for (String id : keys(items)) {
            JSONObject it = items.getJSONObject(id);
            if (key(b, it.getInt("epoch")) == null) return true;
            if (it.getInt("author") != me() && !s.getJSONObject("people").has(String.valueOf(it.getInt("author")))) return true;
        }
        return false;
    }

    /** Everything a room's page shows, boiled down: its notes, who is in it, whether it opens, what waits. */
    String mark(String id) throws Exception {
        JSONObject b = board(id), items = b.getJSONObject("items");
        List<String> ids = keys(items);
        Collections.sort(ids);
        StringBuilder out = new StringBuilder();
        for (String i : ids) out.append(i).append(items.getJSONObject(i).getString("data").hashCode()).append(' ');
        return out.append(b.optJSONArray("members")).append(key(b, b.getInt("epoch")) != null).append(b.optInt("unchecked"))
                .append(b.getInt("name_epoch")).append(waiting()).toString();
    }

    /** Someone is about to get in, here or there: an invite of mine is out, or I wait for a room to open. */
    boolean pending() throws Exception { return hoping() || s.getJSONObject("invites").length() > 0; }

    /** From using an invite until its room opens here. Two weeks at most: an invite lasts one. */
    boolean invited() { return joining() || System.currentTimeMillis() - s.optLong("let_in") < 14 * 86400000L; }

    /** This phone waits to be let in, or for a room's key. A key that waits for codes to be compared is the person's to do. */
    boolean hoping() throws Exception {
        if (invited()) return true;
        for (String id : keys(s.getJSONObject("boards"))) {
            JSONObject b = board(id);
            if (key(b, b.getInt("epoch")) == null && b.optInt("unchecked") == 0) return true;
        }
        return false;
    }

    /** A sync for someone who is about to get in. Null when nothing changed, else the room that opened here, or "". */
    String letIn() throws Exception {
        boolean hoping = hoping();
        java.util.Map<String, String> was = standing();
        sync();
        java.util.Map<String, String> now = standing();
        if (hoping) for (Board b : boards())
            if (!b.needsKey && !"opens".equals(was.get(b.id))) return b.id;
        return was.equals(now) ? null : "";
    }

    private java.util.Map<String, String> standing() throws Exception {
        java.util.Map<String, String> out = new java.util.HashMap<>();
        for (Board b : boards()) {
            out.put(b.id, b.needsKey ? "waits" : "opens");
            out.put(b.id + " people", String.valueOf(b.people));
        }
        out.put("waiting", invited() + " " + keys(s.getJSONObject("invites")));
        return out;
    }

    // ---- invites by text
    static final class Invite {
        String id, board, expires = "";
        boolean used, bad;
    }

    /**
     * An invite to one of my boards, as a link to send by text. The secret stays in the link and on this
     * phone; the server keeps a hash of the part that lets a phone pair once. My fingerprint rides along,
     * so the invited phone knows me without a code read out in person.
     */
    String invite(String board) throws Exception { return inviteWith(board)[1]; }

    /** {id, link}: the id is what a Tailscale share link is tied to (shareLink). */
    String[] inviteWith(String board) throws Exception {
        if (board(board).getInt("owner") != me()) throw new Refused("Only the person who made the room invites people.", 403);
        byte[] secret = Crypto.random(32);
        String id = UUID.randomUUID().toString();
        api("POST", "boards/" + board + "/invites", new JSONObject().put("id", id)
                .put("digest", Crypto.sha256hex(Crypto.inviteAuth(secret))));
        s.getJSONObject("invites").put(id, new JSONObject().put("board", board).put("secret", Crypto.b64(secret)));
        save();
        return new String[]{id, inviteLink(server(), id, secret, myFingerprint())};
    }

    // ---- the Tailscale handshake (tailshare.py on the Loyd): it makes the link that shares its machine
    /** {on, device}: whether this Loyd holds a Tailscale key. An older Loyd has no such door: off. */
    JSONObject share() throws Exception {
        try {
            return api("GET", "share", null);
        } catch (Refused e) {
            return new JSONObject().put("on", false);
        }
    }

    /** The one-time Tailscale link that goes out with one invite. */
    String shareLink(String board, String invite) throws Exception {
        return api("POST", "boards/" + board + "/invites/" + invite + "/share", new JSONObject()).getString("url");
    }

    /** {invite id: {state: waiting | accepted, by}} for the invites that went out with a share link. */
    JSONObject shares(String board) throws Exception {
        try {
            return api("GET", "boards/" + board + "/shares", null).getJSONObject("shares");
        } catch (Refused e) {
            return new JSONObject();
        }
    }

    /**
     * What the friend reads. With a share link it is two steps, the Tailscale one first: the room link is
     * this Loyd's Tailscale address, which doesn't exist for them until step 1 is done. The same words as
     * the window's (gui/locked.js inviteText).
     */
    static String inviteText(String name, String link, String share) {
        String head = "Join my room \"" + name + "\" on Loyd. Only the people in it can read it.\n\n";
        if (share == null || share.isEmpty()) return head + "Open this link in your usual browser: " + link + "\n\nThe link works once, for a week.";
        return head
                + "1. No Tailscale yet? Install it first and sign in, it is free: https://tailscale.com/download\n\n"
                + "2. Tap this to add my Loyd to your Tailscale. You stay signed in to your own account and nothing else of yours changes.\n" + share + "\n\n"
                + "3. With Tailscale on, open the room in your usual browser:\n" + link + "\n\n"
                + "If step 3 shows an error page, Tailscale is off or step 2 has not finished. Turn it on, then tap step 3 again. "
                + "The room link works once, for a week.";
    }

    static String inviteLink(String server, String id, byte[] secret, String fingerprint) {
        return server + "#j=" + id + "&k=" + Crypto.b64url(secret) + "&f=" + fingerprint;
    }

    /** My open invites to a board, as the server lists them. */
    List<Invite> invites(String board) throws Exception {
        JSONArray rows = api("GET", "boards/" + board + "/invites", null).getJSONArray("invites");
        List<Invite> out = new ArrayList<>();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject r = rows.getJSONObject(i);
            Invite v = new Invite();
            v.id = r.getString("id");
            v.board = board;
            v.expires = r.optString("expires");
            v.used = !r.isNull("user");
            JSONObject mine = s.getJSONObject("invites").optJSONObject(v.id);
            v.bad = mine != null && mine.optBoolean("bad");
            out.add(v);
        }
        return out;
    }

    void takeBack(String board, String id) throws Exception {
        api("DELETE", "boards/" + board + "/invites/" + id, null);
        s.getJSONObject("invites").remove(id);
        save();
    }

    /** Someone used one of my invites: if their keys carry the link's proof, they are checked and let in. */
    private void checkInvites() throws Exception {
        JSONObject mine = s.getJSONObject("invites");
        java.util.Set<String> asked = new java.util.HashSet<>();
        for (String id : keys(mine)) {
            String board = mine.getJSONObject(id).getString("board");
            if (!s.getJSONObject("boards").has(board)) {
                mine.remove(id);                            // the board is gone
                continue;
            }
            if (!asked.add(board)) continue;
            JSONArray rows = api("GET", "boards/" + board + "/invites", null).getJSONArray("invites");
            java.util.Set<String> open = new java.util.HashSet<>();
            for (int i = 0; i < rows.length(); i++) {
                JSONObject r = rows.getJSONObject(i);
                open.add(r.getString("id"));
                JSONObject kept = mine.optJSONObject(r.getString("id"));
                if (kept == null || r.isNull("user") || r.isNull("proof") || kept.optBoolean("bad")) continue;
                int user = r.getInt("user");
                JSONObject p = s.getJSONObject("people").optJSONObject(String.valueOf(user));
                if (p == null || !p.has("enc_public")) continue;      // their keys aren't up yet
                String want = Crypto.inviteProof(Crypto.unb64(kept.getString("secret")), p.getString("person"),
                        p.getString("enc_public"), p.getString("sign_public"));
                if (!java.security.MessageDigest.isEqual(Crypto.utf8(want), Crypto.utf8(r.getString("proof")))) {
                    kept.put("bad", true);                  // not the keys that came with my link: never let in
                    save();
                    continue;
                }
                String fp = fingerprintOf(p);
                s.getJSONObject("verified").put(p.getString("person"), fp);
                s.getJSONObject("checked").put(String.valueOf(user), p.getString("person"));
                s.getJSONObject("by_invite").put(p.getString("person"), true);
                save();
                api("POST", "boards/" + board + "/members", new JSONObject().put("user", user));
                api("DELETE", "boards/" + board + "/invites/" + r.getString("id"), null);
                mine.remove(r.getString("id"));
                save();
                putKey(false);                              // the recovery copy remembers who was checked
            }
            for (String id2 : keys(mine))                   // expired or taken back elsewhere
                if (mine.getJSONObject(id2).getString("board").equals(board) && !open.contains(id2)) mine.remove(id2);
        }
        save();
    }

    /** Pairs this phone with the Loyd in an invite link, as a new person with the name they gave. */
    void pairInvite(String server, String id, String secretB64url, String fingerprint, String name, String label)
            throws Exception {
        byte[] secret;
        try {
            secret = Crypto.unb64url(secretB64url);
        } catch (IllegalArgumentException e) {
            throw new Refused("That invite link is broken. Ask for a new one.", 400);
        }
        if (secret.length != 32 || !fingerprint.matches("[0-9a-f]{64}"))
            throw new Refused("That invite link is broken. Ask for a new one.", 400);
        if (!server.equals(server()) && s.has("server")) forget();
        s.put("server", server);
        s.remove("token");
        JSONObject r = api("POST", "pair", new JSONObject().put("invite", id).put("auth", Crypto.inviteAuth(secret))
                .put("name", name).put("label", label));
        if (s.has("user") && s.getInt("user") != r.getInt("user")) forget();
        s.put("server", server).put("token", r.getString("token")).put("user", r.getInt("user")).put("name", r.getString("name"))
                .put("joining", new JSONObject().put("id", id).put("secret", Crypto.b64(secret)).put("host", fingerprint));
        save();
    }

    /** True while this phone is waiting to be let in through an invite. */
    boolean joining() { return s.has("joining"); }

    /**
     * After an invite: send the proof that these keys came with the link, and take the inviter as checked
     * (their fingerprint was in the link). Runs inside sync, once keys exist.
     */
    private void joined() throws Exception {
        JSONObject j = s.optJSONObject("joining");
        if (j == null || !ready()) return;
        if (!j.optBoolean("sent")) {
            api("POST", "invite/proof", new JSONObject().put("id", j.getString("id")).put("proof",
                    Crypto.inviteProof(Crypto.unb64(j.getString("secret")), personId(), myPublic("enc"), myPublic("sign"))));
            j.put("sent", true);
            save();
        }
        for (String user : keys(s.getJSONObject("people"))) {
            JSONObject p = s.getJSONObject("people").getJSONObject(user);
            if (!j.getString("host").equals(fingerprintOf(p))) continue;
            s.getJSONObject("verified").put(p.getString("person"), j.getString("host"));
            s.getJSONObject("checked").put(user, p.getString("person"));
            s.getJSONObject("by_invite").put(p.getString("person"), true);
            s.remove("joining");
            s.put("let_in", System.currentTimeMillis());    // known to each other; the room itself is still to come
            save();
            putKey(false);
            return;
        }
    }

    /** True when this person was checked through an invite link rather than face to face. */
    boolean byInvite(int user) throws Exception {
        JSONObject p = s.getJSONObject("people").optJSONObject(String.valueOf(user));
        return p != null && p.has("person") && s.getJSONObject("by_invite").has(p.getString("person"));
    }

    private String envelopeInfo(String board, int epoch, String recipient) {
        return "hihi-locked-v1|board-key|" + board + "|" + epoch + "|" + recipient;
    }

    /** Takes the board keys sealed to me, but only ones signed by me or a person I checked. */
    private void takeKeys(String id, JSONObject b) throws Exception {
        JSONArray rows = api("GET", "boards/" + id + "/keys", null).getJSONArray("envelopes");
        JSONObject have = b.getJSONObject("keys");
        b.remove("unchecked");
        for (int i = 0; i < rows.length(); i++) {
            JSONObject e = rows.getJSONObject(i);
            String epoch = String.valueOf(e.getInt("epoch"));
            if (have.has(epoch)) continue;
            int sender = e.getInt("sender");
            String signer;
            if (sender == me()) signer = myPublic("sign");
            else if (trusted(sender) && personIdOf(sender).equals(e.getString("sender_person"))) signer = s.getJSONObject("people").getJSONObject(String.valueOf(sender))
                    .getString("sign_public");
            else {
                b.put("unchecked", sender);             // waits until I check this person
                continue;
            }
            byte[] info = Crypto.utf8(envelopeInfo(id, e.getInt("epoch"), personId()));
            byte[] sealed = Crypto.unb64(e.getString("sealed"));
            if (!Crypto.verify(Crypto.unb64(signer), Crypto.unb64(e.getString("signature")), Crypto.join(info, sealed)))
                continue;
            try {
                have.put(epoch, Crypto.b64(Crypto.hpkeOpen(Crypto.unb64(s.getString("enc")), sealed, info)));
            } catch (GeneralSecurityException bad) {
                b.put("unchecked", sender);
            }
        }
    }

    /** Items are kept sealed and opened when shown, so one that arrives before its key is not lost. */
    private void takeItems(String id, JSONObject b) throws Exception {
        boolean more = true;
        while (more) {
            JSONObject page = api("GET", "boards/" + id + "/items?since=" + b.getInt("cursor"), null);
            JSONArray rows = page.getJSONArray("items");
            for (int i = 0; i < rows.length(); i++) {
                keep(b, rows.getJSONObject(i));
                b.put("cursor", Math.max(b.getInt("cursor"), rows.getJSONObject(i).getInt("seq")));
            }
            more = page.getBoolean("more") && rows.length() > 0;
        }
    }

    private void keep(JSONObject b, JSONObject row) throws JSONException {
        JSONObject items = b.getJSONObject("items");
        // Someone else's new note on a board this phone already had: counted for "new in a room".
        // Not on the first sync of a board, or its whole history would count as new.
        if (!row.getBoolean("deleted") && !items.has(row.getString("id")) && b.getInt("cursor") > 0
                && row.getInt("author") != me())
            b.put("unseen", b.optInt("unseen") + 1);
        // The server's times are whole seconds, so two quick notes tie. The order they first came in settles it;
        // an edit gets a new seq but keeps its place.
        JSONObject had = items.optJSONObject(row.getString("id"));
        int first = had != null ? had.optInt("first") : row.optInt("seq");
        if (row.getBoolean("deleted")) items.remove(row.getString("id"));
        else items.put(row.getString("id"), new JSONObject().put("author", row.getInt("author"))
                .put("person", row.getString("author_person"))
                .put("epoch", row.getInt("epoch")).put("data", row.getString("data"))
                .put("created", row.getString("created_at")).put("first", first));
    }

    // ---- boards
    private byte[] key(JSONObject board, int epoch) throws JSONException {
        String k = board.getJSONObject("keys").optString(String.valueOf(epoch), null);
        return k == null ? null : Crypto.unb64(k);
    }

    private JSONObject board(String id) throws Exception {
        JSONObject b = s.getJSONObject("boards").optJSONObject(id);
        if (b == null) throw new Refused("That room isn't there any more.", 404);
        return b;
    }

    private String nameOf(String id, JSONObject b) throws Exception {
        byte[] k = key(b, b.getInt("name_epoch"));
        if (k == null) return null;
        try {
            return new String(Crypto.open(k, Crypto.unb64(b.getString("name_data")),
                    "hihi-locked-v1|name|" + id + "|" + b.getInt("name_epoch")), "UTF-8");
        } catch (GeneralSecurityException e) {
            return null;
        }
    }

    private String sealName(String id, String name, byte[] key, int epoch) throws Exception {
        return Crypto.b64(Crypto.seal(key, Crypto.utf8(name), "hihi-locked-v1|name|" + id + "|" + epoch));
    }

    List<Board> boards() throws Exception {
        List<Board> out = new ArrayList<>();
        for (String id : keys(s.getJSONObject("boards"))) {
            JSONObject j = board(id);
            Board b = new Board();
            b.id = id;
            b.server = server();
            b.owner = j.getInt("owner");
            b.mine = b.owner == me();
            b.epoch = j.getInt("epoch");
            b.needsRotation = j.getBoolean("needs_rotation");
            b.needsKey = key(j, b.epoch) == null;
            String name = nameOf(id, j);
            b.name = name != null ? name : "Room from " + person(j.optInt("unchecked", b.owner)).name;
            b.unseen = j.optInt("unseen");
            b.project = s.optJSONObject("rooms") != null && s.optJSONObject("rooms").has(id);
            b.from = person(b.owner).name;
            JSONArray in = j.optJSONArray("members");       // kept by every sync (handOn)
            b.people = in != null ? in.length() : j.optInt("people");
            if (in != null) for (int i = 0; i < in.length(); i++) if (in.getInt(i) != me()) b.with.add(person(in.getInt(i)).name);
            out.add(b);
        }
        Collections.sort(out, (a, b) -> a.name.compareToIgnoreCase(b.name));
        return out;
    }

    /** The person whose key is waiting on a check before this board can open, or 0. */
    int waitingOn(String board) throws Exception { return board(board).optInt("unchecked"); }

    private JSONObject envelope(String board, int epoch, int user, byte[] encPublic, byte[] key) throws Exception {
        byte[] info = Crypto.utf8(envelopeInfo(board, epoch, personIdOf(user)));
        byte[] sealed = Crypto.hpkeSeal(encPublic, key, info);
        byte[] signature = Crypto.sign(Crypto.unb64(s.getString("sign")), Crypto.join(info, sealed));
        return new JSONObject().put("user", user).put("sealed", Crypto.b64(sealed))
                .put("signature", Crypto.b64(signature));
    }

    private byte[] encPublicOf(int user) throws Exception {
        if (user == me()) return Crypto.unb64(myPublic("enc"));
        return Crypto.unb64(s.getJSONObject("people").getJSONObject(String.valueOf(user)).getString("enc_public"));
    }

    String createBoard(String name) throws Exception {
        String id = UUID.randomUUID().toString();
        byte[] key = Crypto.random(32);
        api("POST", "boards", new JSONObject().put("id", id).put("name_data", sealName(id, name, key, 1))
                .put("envelope", envelope(id, 1, me(), encPublicOf(me()), key)));
        sync();
        board(id).getJSONObject("keys").put("1", Crypto.b64(key));
        save();
        return id;
    }

    List<Person> members(String board) throws Exception {
        JSONArray rows = api("GET", "boards/" + board + "/members", null).getJSONArray("members");
        List<Person> out = new ArrayList<>();
        for (int i = 0; i < rows.length(); i++) {
            keepPerson(rows.getJSONObject(i));
            out.add(person(rows.getJSONObject(i).getInt("id")));
        }
        save();
        return out;
    }

    private void keepMembers(JSONObject b, JSONArray rows) throws JSONException {
        JSONArray ids = new JSONArray();
        for (int i = 0; i < rows.length(); i++) ids.put(rows.getJSONObject(i).getInt("id"));
        b.put("members", ids);
    }

    /** The board that is just me and this checked person, made the first time: where one idea for them goes. */
    String boardFor(int user) throws Exception {
        if (!trusted(user)) throw new Refused("Check their code first.", 403);
        sync();
        for (Board b : boards()) {
            JSONArray m = board(b.id).optJSONArray("members");
            if (b.mine && m != null && m.length() == 2 && (m.getInt(0) == user || m.getInt(1) == user)) return b.id;
        }
        String id = createBoard(myName() + " and " + person(user).name);
        invite(id, user);
        return id;
    }

    /** The owner adds a person they have checked, and hands them every key so they see the history. */
    void invite(String board, int user) throws Exception {
        if (!trusted(user)) throw new Refused("Check their code first.", 403);
        api("POST", "boards/" + board + "/members", new JSONObject().put("user", user));
        handOn(board);
    }

    /** Gives checked members any board keys they lack. */
    private void handOn(String id) throws Exception {
        JSONObject b = board(id);
        JSONArray rows = api("GET", "boards/" + id + "/members", null).getJSONArray("members");
        keepMembers(b, rows);
        if (b.getBoolean("needs_rotation") || key(b, b.getInt("epoch")) == null) return;
        for (int i = 0; i < rows.length(); i++) {
            JSONObject m = rows.getJSONObject(i);
            keepPerson(m);
            int user = m.getInt("id");
            if (user == me() || m.getBoolean("has_current_key") || !trusted(user)) continue;
            for (String epoch : keys(b.getJSONObject("keys"))) {
                try {
                    api("POST", "boards/" + id + "/keys", new JSONObject().put("epoch", Integer.parseInt(epoch))
                            .put("envelopes", new JSONArray().put(envelope(id, Integer.parseInt(epoch), user,
                                    encPublicOf(user), key(b, Integer.parseInt(epoch))))));
                } catch (Refused e) {
                    if (e.status != 409) throw e;       // they already have that one
                }
            }
        }
    }

    /** A new board key after someone left. Refuses until every remaining member is checked. */
    void rotate(String id) throws Exception {
        JSONObject b = board(id);
        int next = b.getInt("epoch") + 1;
        String name = nameOf(id, b);
        byte[] key = Crypto.random(32);
        JSONArray envelopes = new JSONArray();
        for (Person m : members(id)) {
            if (m.fingerprint == null) continue;
            if (m.id != me() && !m.verified) throw new Refused("Check " + m.name + "'s code first.", 403);
            envelopes.put(envelope(id, next, m.id, encPublicOf(m.id), key));
        }
        JSONObject body = new JSONObject().put("epoch", next).put("envelopes", envelopes);
        if (name != null) body.put("name_data", sealName(id, name, key, next)).put("name_epoch", next);
        api("POST", "boards/" + id + "/keys", body);
        b.put("epoch", next).put("needs_rotation", false);
        if (name != null) b.put("name_data", body.getString("name_data")).put("name_epoch", next);
        b.getJSONObject("keys").put(String.valueOf(next), Crypto.b64(key));
        save();
    }

    /** The owner removes someone (or a member leaves); what is written after needs a new key. */
    void remove(String board, int user) throws Exception {
        api("DELETE", "boards/" + board + "/members/" + user, null);
        if (user == me()) {
            s.getJSONObject("boards").remove(board);
            save();
            return;
        }
        board(board).put("needs_rotation", true);
        save();
        rotate(board);
    }

    void deleteBoard(String board) throws Exception {
        api("DELETE", "boards/" + board, null);
        s.getJSONObject("boards").remove(board);
        save();
    }

    // ---- writing: everything goes through the outbox, so it survives no signal
    /** Keeps a note on the phone until it can be sealed and sent. Works offline. */
    void write(String board, String text, String url, String replyTo, String at) throws Exception {
        write(board, TALK, text, url, "", replyTo, at);
    }

    /** Any kind of note. Older apps ignore "kind" and show the text and link, so a hot link reads
     * fine there too. */
    void write(String board, String kind, String text, String url, String title, String replyTo, String at)
            throws Exception {
        write(board, kind, text, url, title, replyTo, at, null);
    }

    private void write(String board, String kind, String text, String url, String title, String replyTo, String at,
                       JSONObject more) throws Exception {
        board(board);
        JSONObject plain = new JSONObject().put("v", 1).put("text", text).put("url", url).put("title", title)
                .put("reply_to", replyTo == null ? JSONObject.NULL : replyTo).put("at", at);
        if (!TALK.equals(kind)) plain.put("kind", kind);
        if (more != null) for (String k : keys(more)) plain.put(k, more.get(k));
        if (Crypto.utf8(plain.toString()).length > 150000) throw new Refused("That is too long for one note.", 413);
        s.getJSONArray("outbox").put(new JSONObject().put("board", board)
                .put("id", UUID.randomUUID().toString()).put("plain", plain));
        save();
    }

    static boolean buttonKind(String act) { return CALL.equals(act) || MAP.equals(act) || TEXT.equals(act); }

    /**
     * A button for everyone on the board: Call, Directions or Text, with the number or address. An older
     * app shows it as a note that says the same.
     */
    void writeButton(String board, String label, String act, String value, String at) throws Exception {
        label = label.trim();
        value = value.trim();
        if (!buttonKind(act)) throw new Refused("A button calls, gives directions or sends a text.", 400);
        if (label.isEmpty() || value.isEmpty()) throw new Refused("A button needs a name and a number or address.", 400);
        if (label.length() > 60 || value.length() > 300) throw new Refused("That is too long for a button.", 400);
        if (!MAP.equals(act) && !value.matches("[+0-9 ()*#.-]{3,40}"))
            throw new Refused("That doesn't look like a phone number.", 400);
        String says = (CALL.equals(act) ? "Call " : MAP.equals(act) ? "Directions to " : "Text ") + value;
        write(board, BUTTON, label + ": " + says, "", label, null, at, new JSONObject().put("do", act).put("value", value));
    }

    // ---- files: sealed here in pieces with a key of their own; the key, name and hash ride in a sealed note

    private static boolean fileOk(JSONObject f) {
        if (f == null) return false;
        try {
            return f.getString("id").matches("[0-9a-f-]{36}") && Crypto.unb64(f.getString("key")).length == 32
                    && f.getLong("size") >= 0 && f.getLong("size") <= MAX_FILE && f.getInt("pieces") >= 1
                    && f.getInt("pieces") <= MAX_FILE / PIECE + 1 && f.getString("sha256").matches("[0-9a-f]{64}");
        } catch (JSONException | IllegalArgumentException e) {
            return false;
        }
    }

    private static String pieceAad(String board, String file, int n, int pieces) {
        return "hihi-locked-v1|file|" + board + "|" + file + "|" + n + "|" + pieces;
    }

    /** Seals a file, sends its pieces, then posts the note that carries its key. Needs the network. */
    void putFile(String board, String name, String type, byte[] bytes, String text, String at) throws Exception {
        board(board);
        if (bytes.length > MAX_FILE) throw new Refused("Files go up to 25 MB.", 413);
        name = name.replaceAll("[\\/\u0000-\u001f]", "_").trim();
        if (name.isEmpty()) name = "file";
        if (name.length() > 120) name = name.substring(0, 120);
        byte[] key = Crypto.random(32);
        String id = UUID.randomUUID().toString();
        int pieces = Math.max(1, (bytes.length + PIECE - 1) / PIECE);
        List<byte[]> sealed = new ArrayList<>();
        long size = 0;
        for (int n = 0; n < pieces; n++) {
            int from = n * PIECE, to = Math.min(bytes.length, from + PIECE);
            byte[] piece = Crypto.seal(key, java.util.Arrays.copyOfRange(bytes, from, to), pieceAad(board, id, n, pieces));
            sealed.add(piece);
            size += piece.length;
        }
        api("POST", "boards/" + board + "/files", new JSONObject().put("id", id).put("size", size).put("chunks", pieces));
        for (int n = 0; n < pieces; n++)
            api("PUT", "boards/" + board + "/files/" + id + "/" + n, new JSONObject().put("data", Crypto.b64(sealed.get(n))));
        JSONObject file = new JSONObject().put("id", id).put("key", Crypto.b64(key)).put("size", bytes.length)
                .put("pieces", pieces).put("type", type == null ? "" : type).put("sha256", Crypto.sha256hex(bytes));
        String says = (text == null || text.trim().isEmpty() ? "" : text.trim() + "\n") + "File: " + name + " (" + sizeOf(bytes.length) + ")";
        write(board, FILE, says, "", name, null, at, new JSONObject().put("file", file));
    }

    /** A file from the room, opened here: every piece checked, then the whole against its hash. */
    byte[] getFile(Item it) throws Exception {
        if (!it.isFile()) throw new Refused("That note has no file.", 400);
        JSONObject f = it.file;
        byte[] key = Crypto.unb64(f.getString("key"));
        int pieces = f.getInt("pieces");
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        for (int n = 0; n < pieces; n++) {
            byte[] piece = Crypto.unb64(api("GET", "boards/" + it.board + "/files/" + f.getString("id") + "/" + n, null)
                    .getString("data"));
            try {
                out.write(Crypto.open(key, piece, pieceAad(it.board, f.getString("id"), n, pieces)));
            } catch (GeneralSecurityException e) {
                throw new Refused("That file was changed on the way. It wasn't opened.", 422);
            }
        }
        byte[] all = out.toByteArray();
        if (all.length != f.getLong("size") || !Crypto.sha256hex(all).equals(f.getString("sha256")))
            throw new Refused("That file was changed on the way. It wasn't opened.", 422);
        return all;
    }

    static String sizeOf(long n) {
        if (n < 1024) return n + " bytes";
        if (n < 1024 * 1024) return (n + 512) / 1024 + " KB";
        return String.format(java.util.Locale.US, "%.1f MB", n / 1048576.0);
    }

    /** Changes what one of my own notes says. The note keeps its place and its replies; everyone sees
     * "edited". Works offline like writing does: the change waits in the outbox. */
    void edit(String board, String item, String text, String at) throws Exception {
        String words = text.trim();
        if (words.isEmpty()) throw new Refused("A note needs some words. To take it away, delete it.", 400);
        change(board, item, at, plain -> {
            String kind = plain.optString("kind", TALK);
            if (PIN.equals(kind) || BUTTON.equals(kind) || FILE.equals(kind))
                throw new Refused("Only a written note can be changed here.", 400);
            plain.put("text", words).put("url", firstLink(words));
        });
    }

    /** Changes one of my hot links: its name, where it goes, or both. */
    void editPin(String board, String item, String name, String url, String at) throws Exception {
        String link = firstLink(url.trim()), title = name.trim();
        if (link.isEmpty()) throw new Refused("That needs to be a web link, starting https://", 400);
        change(board, item, at, plain -> {
            if (!PIN.equals(plain.optString("kind"))) throw new Refused("That isn't a hot link.", 400);
            plain.put("title", title).put("text", title).put("url", link);
        });
    }

    private interface Change { void to(JSONObject plain) throws Exception; }

    private void change(String board, String item, String at, Change how) throws Exception {
        JSONObject b = board(board);
        JSONArray queue = s.getJSONArray("outbox");
        JSONObject row = b.getJSONObject("items").optJSONObject(item);
        for (int i = 0; i < queue.length(); i++) {          // not sent yet, or changed once already: change what waits
            JSONObject o = queue.getJSONObject(i);
            if (!o.getString("id").equals(item) || !o.getString("board").equals(board)) continue;
            JSONObject plain = o.getJSONObject("plain");
            how.to(plain);
            if (row != null) plain.put("edited", at);
            o.remove("epoch");                              // sealed again with the new words
            o.remove("data");
            save();
            return;
        }
        if (row == null) throw new Refused("That note isn't there any more.", 404);
        if (row.getInt("author") != me()) throw new Refused("Only the person who wrote a note can change it.", 403);
        byte[] key = key(b, row.getInt("epoch"));
        JSONObject plain;
        try {
            if (key == null) throw new GeneralSecurityException("no key");
            plain = new JSONObject(new String(Crypto.open(key, Crypto.unb64(row.getString("data")),
                    itemAad(board, item, row.getInt("epoch"), row.optString("person"))), "UTF-8"));
        } catch (GeneralSecurityException e) {
            throw new Refused("That note can't be opened on this phone, so it can't be changed here.", 409);
        }
        how.to(plain);
        plain.put("edited", at);
        if (Crypto.utf8(plain.toString()).length > 150000) throw new Refused("That is too long for one note.", 413);
        queue.put(new JSONObject().put("board", board).put("id", item).put("plain", plain).put("edit", true));
        save();
    }

    /** True when a file's bytes read as plain words: shown in the room instead of only saved. */
    static boolean readsAsText(byte[] bytes) {
        int n = Math.min(bytes.length, 4096);
        if (n == 0) return false;
        java.nio.charset.CharsetDecoder strict = java.nio.charset.StandardCharsets.UTF_8.newDecoder();
        String head;
        try {
            head = strict.decode(java.nio.ByteBuffer.wrap(bytes, 0, n)).toString();
        } catch (java.nio.charset.CharacterCodingException e) {
            if (n < 4096) return false;
            head = new String(bytes, 0, n - 4, java.nio.charset.StandardCharsets.UTF_8);   // the cut may fall inside a letter
            if (head.indexOf('\uFFFD') >= 0) return false;
        }
        for (int i = 0; i < head.length(); i++) {
            char c = head.charAt(i);
            if (c < 32 && c != '\n' && c != '\r' && c != '\t' && c != '\f') return false;
        }
        return true;
    }

    /** Tags on a link that only tell the site who shared it. Taking them off changes nothing you see. */
    private static final java.util.Set<String> TRACKING = new java.util.HashSet<>(java.util.Arrays.asList(
            "si", "fbclid", "gclid", "dclid", "gbraid", "wbraid", "msclkid", "igshid", "igsh", "mc_cid", "mc_eid",
            "ref_src", "ref_url", "feature", "pp", "share_id", "mibextid", "twclid", "yclid", "_hsenc", "_hsmi",
            "vero_id", "oly_enc_id", "oly_anon_id", "s_cid", "spm"));

    /** {the link without its tracking tags, the tags found (comma separated, "" for none)}. Pure. */
    static String[] clean(String url) {
        int q = url.indexOf('?'), hash = url.indexOf('#');
        if (q < 0 || (hash >= 0 && hash < q)) return new String[]{url, ""};
        String query = url.substring(q + 1, hash < 0 ? url.length() : hash);
        StringBuilder kept = new StringBuilder(), tags = new StringBuilder();
        for (String pair : query.split("&")) {
            if (pair.isEmpty()) continue;
            String k = pair.replaceFirst("=.*", "");
            String low = k.toLowerCase(java.util.Locale.ROOT);
            if (TRACKING.contains(low) || low.startsWith("utm_")) tags.append(tags.length() == 0 ? "" : ", ").append(k);
            else kept.append(kept.length() == 0 ? "" : "&").append(pair);
        }
        if (tags.length() == 0) return new String[]{url, ""};
        return new String[]{url.substring(0, q) + (kept.length() == 0 ? "" : "?" + kept) + (hash < 0 ? "" : url.substring(hash)),
                tags.toString()};
    }

    private String itemAad(String board, String item, int epoch, String author) {
        return "hihi-locked-v1|item|" + board + "|" + item + "|" + epoch + "|" + author;
    }

    /** Sends what waits, oldest first. A note that can't go yet stays. Returns how many stayed. */
    int flush() throws Exception {
        JSONArray queue = s.getJSONArray("outbox"), left = new JSONArray();
        for (int i = 0; i < queue.length(); i++) {
            JSONObject o = queue.getJSONObject(i);
            String id = o.getString("board");
            JSONObject b = s.getJSONObject("boards").optJSONObject(id);
            if (b == null) {
                left.put(o);                    // never dropped quietly: the board may come back on sync
                continue;
            }
            try {
                if (b.getBoolean("needs_rotation")) rotate(id);
                int epoch = b.getInt("epoch");
                byte[] key = key(b, epoch);
                if (key == null) {
                    left.put(o);
                    continue;
                }
                if (o.optInt("epoch") != epoch) {       // sealed once, so sending again is the same bytes
                    o.put("epoch", epoch).put("data", Crypto.b64(Crypto.seal(key,
                            Crypto.utf8(o.getJSONObject("plain").toString()),
                            itemAad(id, o.getString("id"), epoch, personId()))));
                    save();
                }
                JSONArray notify = new JSONArray();
                JSONObject people = s.getJSONObject("people");
                for (String p : keys(people)) notify.put(Integer.parseInt(p));   // the server keeps only members
                if (o.optBoolean("edit"))
                    keep(b, api("PUT", "boards/" + id + "/items/" + o.getString("id"), new JSONObject()
                            .put("epoch", epoch).put("data", o.getString("data"))));
                else keep(b, api("POST", "boards/" + id + "/items", new JSONObject().put("id", o.getString("id"))
                        .put("epoch", epoch).put("data", o.getString("data")).put("notify", notify)));
            } catch (Refused e) {
                if (e.status == 401) throw e;
                if (o.optBoolean("edit") && (e.status == 404 || e.status == 403)) continue;   // deleted meanwhile: nothing to change
                if (e.status == 409 && e.getMessage().equals("that item exists")) continue;
                if (e.status == 409) o.remove("epoch");         // seal again under the key that is current
                left.put(o.put("why", e.getMessage()));
            }
        }
        s.put("outbox", left);
        save();
        return left.length();
    }

    void delete(String board, String item) throws Exception {
        JSONArray queue = s.getJSONArray("outbox"), left = new JSONArray();
        boolean queued = false;
        for (int i = 0; i < queue.length(); i++) {
            if (!queue.getJSONObject(i).getString("id").equals(item)) left.put(queue.getJSONObject(i));
            else if (!queue.getJSONObject(i).optBoolean("edit")) queued = true;
        }
        s.put("outbox", left);
        if (!queued) {
            for (Item it : items(board))                    // a file goes with its note
                if (it.id.equals(item) && it.isFile()) {
                    try {
                        api("DELETE", "boards/" + board + "/files/" + it.file.getString("id"), null);
                    } catch (Refused gone) {
                        if (gone.status != 404) throw gone;
                    }
                }
            api("DELETE", "boards/" + board + "/items/" + item, null);
            board(board).getJSONObject("items").remove(item);
        }
        save();
    }

    private static void fill(Item it, JSONObject plain) {
        it.kind = plain.optString("kind", TALK);
        it.act = plain.optString("do");
        it.value = plain.optString("value");
        it.file = plain.optJSONObject("file");
        if (BUTTON.equals(it.kind) && !(buttonKind(it.act) && !it.value.isEmpty())) it.kind = TALK;
        if (FILE.equals(it.kind) && !fileOk(it.file)) it.kind = TALK;
        if (!PIN.equals(it.kind) && !BUTTON.equals(it.kind) && !FILE.equals(it.kind)) it.kind = TALK;   // kinds this app doesn't know yet read as talk
        it.text = plain.optString("text");
        it.url = plain.optString("url");
        it.title = plain.optString("title");
        it.at = plain.optString("at");
        it.edited = plain.optString("edited");
        it.replyTo = plain.isNull("reply_to") ? null : plain.optString("reply_to", null);
    }

    /** A board's notes, oldest first, with what is still waiting to go at the end. */
    /** Boards with notes from others since they were last opened here: id to how many. */
    java.util.Map<String, Integer> unseen() throws Exception {
        java.util.Map<String, Integer> out = new java.util.HashMap<>();
        JSONObject boards = s.getJSONObject("boards");
        for (String id : keys(boards)) {
            int n = boards.getJSONObject(id).optInt("unseen");
            if (n > 0) out.put(id, n);
        }
        return out;
    }

    /** How many of those the phone has already said; so a quiet sync doesn't ring again. */
    int told(String board) throws Exception { return board(board).optInt("told"); }

    void told(String board, int n) throws Exception {
        board(board).put("told", n);
        save();
    }

    /** The board was opened: nothing on it is new any more. */
    void seen(String board) throws Exception {
        JSONObject b = s.getJSONObject("boards").optJSONObject(board);
        if (b == null || (b.optInt("unseen") == 0 && b.optInt("told") == 0)) return;
        b.put("unseen", 0).put("told", 0);
        save();
    }

    List<Item> items(String board) throws Exception {
        JSONObject b = board(board);
        List<Item> out = new ArrayList<>();
        final JSONObject items = b.getJSONObject("items");
        List<String> ids = keys(items);
        Collections.sort(ids, (x, y) -> {
            JSONObject a = items.optJSONObject(x), c = items.optJSONObject(y);
            int at = a.optString("created").compareTo(c.optString("created"));
            return at != 0 ? at : Integer.compare(a.optInt("first"), c.optInt("first"));
        });
        for (String id : ids) {
            JSONObject row = items.getJSONObject(id);
            Item it = new Item();
            it.id = id;
            it.board = board;
            it.author = row.getInt("author");
            it.at = row.getString("created");
            byte[] key = key(b, row.getInt("epoch"));
            try {
                if (key == null) throw new GeneralSecurityException("no key");
                fill(it, new JSONObject(new String(Crypto.open(key, Crypto.unb64(row.getString("data")),
                        itemAad(board, id, row.getInt("epoch"), row.optString("person"))), "UTF-8")));
            } catch (GeneralSecurityException e) {
                it.unreadable = true;
            }
            out.add(it);
        }
        JSONArray queue = s.getJSONArray("outbox");
        for (int i = 0; i < queue.length(); i++) {
            JSONObject o = queue.getJSONObject(i);
            if (!o.getString("board").equals(board)) continue;
            if (items.has(o.getString("id"))) {
                if (o.optBoolean("edit"))                   // my change, shown at once, sent when it can be
                    for (Item was : out)
                        if (was.id.equals(o.getString("id"))) {
                            fill(was, o.getJSONObject("plain"));
                            was.at = items.getJSONObject(was.id).getString("created");
                            was.changing = true;
                        }
                continue;
            }
            if (o.optBoolean("edit")) continue;             // a change to a note that is gone
            Item it = new Item();
            it.id = o.getString("id");
            it.board = board;
            it.author = me();
            it.waiting = true;
            fill(it, o.getJSONObject("plain"));
            out.add(it);
        }
        return out;
    }

    /** A project this board is the room of, as {place, project, name}, or null. Asked of the board
     * server each time, remembered for when there is no signal; a server without rooms has none. */
    JSONObject roomOf(String board) throws Exception {
        rooms();
        JSONObject all = s.optJSONObject("rooms");
        return all == null ? null : all.optJSONObject(board);
    }

    /** Asks this Loyd which boards are a project's room, and keeps the answer. */
    void rooms() throws Exception {
        try {
            JSONObject all = new JSONObject();
            JSONArray rows = api("GET", "rooms", null).getJSONArray("rooms");
            for (int i = 0; i < rows.length(); i++) all.put(rows.getJSONObject(i).getString("board"), rows.getJSONObject(i));
            s.put("rooms", all);
            save();
        } catch (Refused e) {
            if (e.status == 401) throw e;
            if (e.status == 404) s.remove("rooms");           // a board server that has no rooms
        } catch (java.io.IOException e) {
            // no signal: what was known last time
        }
    }

    /** Search happens here: the server cannot read any of it. */
    List<Item> search(String words) throws Exception {
        String q = words.trim().toLowerCase(java.util.Locale.ROOT);
        List<Item> out = new ArrayList<>();
        if (q.isEmpty()) return out;
        for (String id : keys(s.getJSONObject("boards")))
            for (Item it : items(id))
                if ((it.text + "\n" + it.url + "\n" + it.title).toLowerCase(java.util.Locale.ROOT).contains(q)) out.add(it);
        return out;
    }
}
