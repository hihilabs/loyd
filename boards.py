"""Locked boards served by your own Loyd: the board server half of LOCKED_BOARDS.md (hihi.labs
apps/ideas/), so the Loyd app's locked boards work with no hihilabs account.

The server only files sealed bytes and says who is on which board. It never holds a key that
opens them, so nothing here reads, searches or checks a note. It follows hihi.labs'
apps/ideas/locked.py call for call; the app's own check (deploy/android/check/Check.java) runs
against both.

Who is who. A phone pairs one of two ways:
  * a 16-character code from the window (Ideas, then "Pair a phone"), for whoever is signed in
    there, or
  * no code at all, through `tailscale serve`, which tells us the caller's Tailscale login and
    strips any copy a caller sends. Only on when LOYD_TAILSCALE_SIGNIN=on, which says the copy
    is reachable only through tailscale serve. LOYD_TAILSCALE_USERS lists the logins allowed;
    left empty, the first login to pair is the owner and the only one let in.
A third way in is to ask (2027-01-02): a phone that can reach this Loyd but has no code and isn't
let in by Tailscale leaves its name and a hash of a secret it made (`ask`). Whoever runs this Loyd
sees the ask on their phone or in the window and says yes or no. After a yes the asking phone
pairs with its secret, as a new person who sees nothing until someone adds them to a room: the
same standing as a friend who came in by an invite link.
Stdlib only."""
import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import time
import uuid

import localbrain

MAX_ITEM = 256 * 1024
MAX_OWNER_TOTAL = 200 * 1024 * 1024
MAX_BOARDS = 50
MAX_TOKENS = 10
MAX_INVITES = 20                 # open invites on one board
FILE_PIECE = 192 * 1024 + 28     # one sealed piece of a file: 192 KB, a nonce and a tag (fits a request)
MAX_FILE = 25 * 1024 * 1024 + 200 * 28     # 25 MB a file, sealed
INVITE_DAYS = 7
MAX_ASKS = 20                    # asks waiting for an answer on this Loyd
ASK_DAYS = 7
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_MINUTES = 15


class Refused(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ── storage (tables made by brainfile step 2) ────────────────────────────────

def _q(sql, args=(), write=False):
    return localbrain._q(sql, args, write)


def _one(sql, args=()):
    rows = _q(sql, args)
    return rows[0] if rows else None


def _tx(fn):
    """Run fn(con) in one transaction, under the brain's lock."""
    with localbrain._LOCK:
        con = localbrain._connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            out = fn(con)
            con.commit()
            return out
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()


def _digest(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


# ── checks on what arrives ───────────────────────────────────────────────────

def _b64(value, what, size=None, most=None):
    if not isinstance(value, str) or not value or (most and len(value) > most):
        raise Refused(f"{what} is missing or too big")
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise Refused(f"{what} is not base64") from None
    if size and len(raw) != size:
        raise Refused(f"{what} has the wrong size")
    return value


def _int(value, what):
    if type(value) is not int or value < 1:
        raise Refused(f"{what} must be a whole number")
    return value


def _uuid(value, what):
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise Refused(f"{what} is not an id") from None


# ── people and pairing ───────────────────────────────────────────────────────

def _person_row(login, name, fallback=None):
    row = _one("SELECT * FROM board_people WHERE login=?", (login,))
    if row:
        if name and name != row["name"]:
            _q("UPDATE board_people SET name=? WHERE id=?", (name[:80], row["id"]), write=True)
        return row["id"]
    return _q("INSERT INTO board_people (login, name, created) VALUES (?,?,?)",
              (login, (name or fallback or login)[:80], time.time()), write=True)


def code_for(user):
    """A fresh pairing code for the person signed in to the window as `user`."""
    pid = _person_row("window:" + user, user)
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(16))
    _q("DELETE FROM board_pairings WHERE person=?", (pid,), write=True)
    _q("INSERT INTO board_pairings (person, digest, expires) VALUES (?,?,?)",
       (pid, _digest(code), time.time() + CODE_MINUTES * 60), write=True)
    return "-".join(code[i:i + 4] for i in range(0, 16, 4))


def tailscale_on():
    return os.getenv("LOYD_TAILSCALE_SIGNIN", "").strip().lower() in ("on", "1", "true", "yes")


def _allowed(login):
    listed = {x.strip().lower() for x in os.getenv("LOYD_TAILSCALE_USERS", "").split(",") if x.strip()}
    if listed:
        return login.lower() in listed
    owner = _one("SELECT value FROM settings WHERE key='tailscale_owner'")
    if owner is None:                                     # the first one in is the owner
        _q("INSERT OR IGNORE INTO settings (key, value) VALUES ('tailscale_owner', ?)", (login.lower(),), write=True)
        owner = _one("SELECT value FROM settings WHERE key='tailscale_owner'")
    return owner["value"] == login.lower()


def pair(body, headers):
    label = str(body.get("label") or "Phone").strip()[:60]
    code = "".join(c for c in str(body.get("code") or "").upper() if c.isalnum())
    if body.get("invite"):
        pid = _accept(body)
    elif body.get("ask"):
        pid = _asked(body)
    elif code:
        row = _one("SELECT * FROM board_pairings WHERE digest=?", (_digest(code),))
        if row is None or row["expires"] < time.time():
            raise Refused("that code is wrong or has expired", 403)
        _q("DELETE FROM board_pairings WHERE digest=?", (_digest(code),), write=True)      # once only
        pid = row["person"]
    else:
        login = (headers.get("Tailscale-User-Login") or "").strip()
        if not tailscale_on():
            raise Refused("type the code from Ideas, then Pair a phone, in your Loyd window", 403)
        if not login:
            raise Refused("open your Loyd through Tailscale (tailscale serve) to pair without a code", 403)
        if not _allowed(login):
            raise Refused("this Loyd doesn't let that Tailscale account in", 403)
        pid = _person_row("tailscale:" + login.lower(), (headers.get("Tailscale-User-Name") or "").strip(),
                          fallback=login)
    raw = "hihilk_" + secrets.token_urlsafe(32)
    _q("INSERT INTO board_tokens (person, label, digest, created) VALUES (?,?,?,?)",
       (pid, label, _digest(raw), time.time()), write=True)
    _q("DELETE FROM board_tokens WHERE person=? AND id NOT IN (SELECT id FROM board_tokens WHERE person=? "
       "ORDER BY created DESC, id DESC LIMIT ?)", (pid, pid, MAX_TOKENS), write=True)
    return {"token": raw, "user": pid, "name": _name(pid)}


def _accept(body):
    """A texted invite, used once: a new person on this Loyd, named by themselves. Being let in to the
    board still waits on the maker's phone checking their proof (invite_proof)."""
    iid = _uuid(body.get("invite"), "invite")
    auth = str(body.get("auth") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", auth):
        raise Refused("that invite link is broken", 403)
    name = " ".join(str(body.get("name") or "").split())[:60]
    if not name:
        raise Refused("say what they should call you", 400)

    def go(con):
        row = con.execute("SELECT * FROM board_invites WHERE id=? AND digest=?", (iid, _digest(auth))).fetchone()
        if row is None or row["expires"] < time.time():
            raise Refused("that invite is wrong or has expired: ask for a new one", 403)
        if row["person"] is not None:
            raise Refused("that invite has been used: ask for a new one", 403)
        con.execute("INSERT INTO board_people (login, name, created) VALUES (?,?,?)",
                    ("invite:" + iid, name, time.time()))
        pid = con.execute("SELECT id FROM board_people WHERE login=?", ("invite:" + iid,)).fetchone()[0]
        con.execute("UPDATE board_invites SET person=? WHERE id=?", (pid, iid))
        return pid
    return _tx(go)


# ── asking to connect ────────────────────────────────────────────────────────

def _ask_row(body):
    """The ask this phone made, found by its id and the secret only that phone holds."""
    aid = _uuid(body.get("ask") or body.get("id"), "ask")
    auth = str(body.get("auth") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", auth):
        raise Refused("that ask is broken: ask again", 403)
    _q("DELETE FROM board_asks WHERE expires<?", (time.time(),), write=True)
    row = _one("SELECT * FROM board_asks WHERE id=? AND digest=?", (aid, _digest(auth)))
    if row is None:
        raise Refused("that ask is gone: ask again", 404)
    return row


def ask(body, headers):
    """Someone who can reach this Loyd asks to be let on. Nothing is given here: the answer is the
    owner's. One ask per Tailscale login, so asking again replaces the first rather than piling up."""
    aid = _uuid(body.get("id"), "id")
    digest = str(body.get("digest") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise Refused("digest is missing")
    name = " ".join(str(body.get("name") or "").split())[:60]
    if not name:
        raise Refused("say what they should call you", 400)
    label = " ".join(str(body.get("label") or "").split())[:60]
    login = (headers.get("Tailscale-User-Login") or "").strip().lower()[:120] if tailscale_on() else ""

    def go(con):
        con.execute("DELETE FROM board_asks WHERE expires<?", (time.time(),))
        if login:
            con.execute("DELETE FROM board_asks WHERE login=? AND state='waiting'", (login,))
        if con.execute("SELECT 1 FROM board_asks WHERE id=?", (aid,)).fetchone():
            raise Refused("that ask exists", 409)
        n = con.execute("SELECT COUNT(*) FROM board_asks WHERE state='waiting'").fetchone()[0]
        if n >= MAX_ASKS:
            raise Refused("a lot of people are waiting on this Loyd already: try again later", 429)
        con.execute("INSERT INTO board_asks (id, digest, name, login, label, created, expires) VALUES (?,?,?,?,?,?,?)",
                    (aid, digest, name, login, label, time.time(), time.time() + ASK_DAYS * 86400))
    _tx(go)
    return {"ok": True, "days": ASK_DAYS}


def ask_state(body):
    """Where the asking phone's ask stands: waiting, in (pair with it now) or no."""
    return {"state": _ask_row(body)["state"]}


def ask_drop(body):
    """The asking phone takes its ask back. Someone already let in stays a person here."""
    _q("DELETE FROM board_asks WHERE id=?", (_ask_row(body)["id"],), write=True)
    return {"ok": True}


def _asked(body):
    """After a yes: the asking phone pairs with its secret. It may do so again until the ask runs out
    (a phone that lost the answer on the way); the secret never left that phone."""
    row = _ask_row(body)
    if row["state"] != "in" or row["person"] is None:
        raise Refused("nobody on this Loyd has said yes yet" if row["state"] == "waiting"
                      else "this Loyd's owner said no", 403)
    return row["person"]


def _runs_it(me):
    if _guest(me):
        raise Refused("only the people who run this Loyd answer that", 403)


def waiting_asks():
    rows = _q("SELECT * FROM board_asks WHERE state='waiting' AND expires>=? ORDER BY created", (time.time(),))
    return [{"id": r["id"], "name": r["name"], "login": r["login"], "label": r["label"],
             "created": _iso(r["created"])} for r in rows]


def asks_(me, _body, _q_):
    """Who is waiting for an answer, for the people who run this Loyd."""
    _runs_it(me)
    return {"asks": waiting_asks()}


def ask_answer(me, aid, data):
    """Yes makes them a person on this Loyd, with a guest's standing. No is kept until the ask runs
    out, so their phone can tell them."""
    _runs_it(me)
    aid = _uuid(aid, "ask")
    let = data.get("let")
    if type(let) is not bool:
        raise Refused("let must be true or false")

    def go(con):
        row = con.execute("SELECT * FROM board_asks WHERE id=? AND expires>=?", (aid, time.time())).fetchone()
        if row is None or row["state"] != "waiting":
            raise Refused("that ask is gone or already answered", 404)
        if not let:
            con.execute("UPDATE board_asks SET state='no', answered_by=? WHERE id=?", (me, aid))
            return None
        con.execute("INSERT INTO board_people (login, name, created) VALUES (?,?,?)",
                    ("asked:" + aid, row["name"], time.time()))
        pid = con.execute("SELECT id FROM board_people WHERE login=?", ("asked:" + aid,)).fetchone()[0]
        con.execute("UPDATE board_asks SET state='in', person=?, answered_by=? WHERE id=?", (pid, me, aid))
        return pid
    pid = _tx(go)
    return {"ok": True, "user": pid}


def invites_(me, pk, data, method):
    """The maker's open invites to a board: make one (a hash of its pairing part), or list them."""
    b = _board(me, pk)
    if b["owner"] != me:
        raise Refused("only the person who made the room invites people", 403)
    if method == "POST":
        iid = _uuid(data.get("id"), "id")
        digest = str(data.get("digest") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise Refused("digest is missing")

        def go(con):
            con.execute("DELETE FROM board_invites WHERE expires<?", (time.time(),))
            n = con.execute("SELECT COUNT(*) FROM board_invites WHERE board=?", (b["id"],)).fetchone()[0]
            if n >= MAX_INVITES:
                raise Refused("that's a lot of open invites: take some back first", 413)
            con.execute("INSERT INTO board_invites (id, board, inviter, digest, expires, created) VALUES (?,?,?,?,?,?)",
                        (iid, b["id"], me, digest, time.time() + INVITE_DAYS * 86400, time.time()))
        _tx(go)
    rows = _q("SELECT * FROM board_invites WHERE board=? AND expires>=? ORDER BY created", (b["id"], time.time()))
    return {"invites": [{"id": r["id"], "user": r["person"], "proof": r["proof"], "expires": _iso(r["expires"])}
                        for r in rows]}


def invite_(me, pk, iid, method):
    """Take an invite back (the maker), or it is done."""
    b = _board(me, pk)
    if b["owner"] != me:
        raise Refused("only the person who made the room invites people", 403)
    _q("DELETE FROM board_invites WHERE board=? AND id=?", (b["id"], _uuid(iid, "invite")), write=True)
    return {"ok": True}


def invite_proof(me, data, _q_):
    """The invited phone's proof that its keys came with the link: checked by the maker's phone only."""
    iid = _uuid(data.get("id"), "id")
    proof = _b64(data.get("proof"), "proof", size=None, most=100)
    row = _one("SELECT * FROM board_invites WHERE id=?", (iid,))
    if row is None or row["person"] != me:
        raise Refused("no such invite", 404)
    _q("UPDATE board_invites SET proof=? WHERE id=?", (proof, iid), write=True)
    return {"ok": True}


def who(headers):
    """The person a phone's token belongs to, or None."""
    auth = headers.get("Authorization") or ""
    if not auth.startswith("Bearer hihilk_"):
        return None
    row = _one("SELECT person FROM board_tokens WHERE digest=?", (_digest(auth[7:].strip()),))
    return row["person"] if row else None


def _name(pid):
    row = _one("SELECT name FROM board_people WHERE id=?", (pid,))
    return row["name"] if row else ""


def _key(row):
    return ({"person": row["person_id"], "enc_public": row["enc_public"], "sign_public": row["sign_public"]}
            if row else None)


def _keys():
    return {r["person"]: r for r in _q("SELECT * FROM board_keys")}


def _person_id(pid, con=None):
    """Inside a transaction pass its con: the brain's lock is already held there."""
    row = (con.execute("SELECT person_id FROM board_keys WHERE person=?", (pid,)).fetchone() if con
           else _one("SELECT person_id FROM board_keys WHERE person=?", (pid,)))
    if row is None:
        raise Refused("set up keys first", 409)
    return row["person_id"]


# ── boards ───────────────────────────────────────────────────────────────────

def _card(b):
    # people: how many are in the room, so a device can show a room only you are in (private) apart
    # from one others read (shared) without asking for each room's members.
    people = _one("SELECT COUNT(*) n FROM board_members WHERE board=?", (b["id"],))["n"]
    return {"id": b["id"], "owner": b["owner"], "epoch": b["epoch"], "name_data": b["name_data"],
            "name_epoch": b["name_epoch"], "needs_rotation": bool(b["needs_rotation"]), "seq": b["seq"],
            "people": people}


def _my_boards(me):
    return _q("SELECT b.* FROM locked_boards b JOIN board_members m ON m.board=b.id WHERE m.person=? "
              "ORDER BY b.created", (me,))


def _board(me, pk):
    pk = _uuid(pk, "board")
    b = _one("SELECT b.* FROM locked_boards b JOIN board_members m ON m.board=b.id WHERE m.person=? AND b.id=?",
             (me, pk))
    if b is None:
        raise Refused("no such room", 404)
    return b


def me_(me, _body, _q_):
    k = _one("SELECT * FROM board_keys WHERE person=?", (me,))
    return {"user": me, "person": k["person_id"] if k else None, "name": _name(me), "key": _key(k),
            "recovery_blob": k["recovery_blob"] if k else None, "boards": [_card(b) for b in _my_boards(me)]}


def key_(me, data, _q_):
    fields = {"person_id": _uuid(data.get("person"), "person"),
              "enc_public": _b64(data.get("enc_public"), "enc_public", size=32),
              "sign_public": _b64(data.get("sign_public"), "sign_public", size=32),
              "recovery_blob": _b64(data.get("recovery_blob"), "recovery_blob", most=16384)}

    def go(con):
        clash = con.execute("SELECT 1 FROM board_keys WHERE person_id=? AND person!=?",
                            (fields["person_id"], me)).fetchone()
        if clash:
            raise Refused("that person id belongs to another account", 409)
        row = con.execute("SELECT person_id, enc_public, sign_public FROM board_keys WHERE person=?", (me,)).fetchone()
        if row is None:
            con.execute("INSERT INTO board_keys (person, person_id, enc_public, sign_public, recovery_blob) "
                        "VALUES (?,?,?,?,?)", (me, *fields.values()))
            return
        changed = tuple(row) != (fields["person_id"], fields["enc_public"], fields["sign_public"])
        if changed and data.get("replace") is not True:
            raise Refused("this account already has keys: restore them with the recovery code", 409)
        con.execute("UPDATE board_keys SET person_id=?, enc_public=?, sign_public=?, recovery_blob=? WHERE person=?",
                    (*fields.values(), me))
        if changed:                                      # sealed to the old key: nothing can open them
            con.execute("DELETE FROM board_envelopes WHERE person=?", (me,))
    _tx(go)
    return {"ok": True}


def _guest(me):
    """Someone who came in by an invite link or by asking, not a person this Loyd's owner signed in or let in
    by Tailscale."""
    row = _one("SELECT login FROM board_people WHERE id=?", (me,))
    return bool(row) and row["login"].startswith(("invite:", "asked:"))


def people_(me, _body, _q_):
    """Everyone's public keys, for checking who wrote what. A guest sees only the people they share a room with
    and whoever invited them: one friend of the owner never learns the names of the owner's other friends."""
    keys = _keys()
    rows = _q("SELECT id, name FROM board_people ORDER BY name")
    if _guest(me):
        near = {r["person"] for r in _q("SELECT DISTINCT b.person FROM board_members a JOIN board_members b "
                                        "ON a.board=b.board WHERE a.person=?", (me,))}
        near |= {r["inviter"] for r in _q("SELECT inviter FROM board_invites WHERE person=?", (me,))}
        near |= {r["answered_by"] for r in _q("SELECT answered_by FROM board_asks WHERE person=?", (me,))}
        rows = [p for p in rows if p["id"] in near]
    return {"people": [{"id": p["id"], "name": p["name"], "key": _key(keys.get(p["id"]))}
                       for p in rows if p["id"] != me]}


def _envelope(con, data, board, epoch, to, sender):
    con.execute("INSERT INTO board_envelopes (board, epoch, person, sender, sender_person, sealed, signature) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(board, epoch, person) DO UPDATE SET sender=excluded.sender, "
                "sender_person=excluded.sender_person, sealed=excluded.sealed, signature=excluded.signature",
                (board, epoch, to, sender, _person_id(sender, con),
                 _b64(data.get("sealed"), "sealed", size=80, most=200),
                 _b64(data.get("signature"), "signature", size=64, most=100)))


def boards_(me, data, _q_, method="GET"):
    if method == "GET":
        return {"boards": [_card(b) for b in _my_boards(me)]}
    pk = _uuid(data.get("id"), "id")
    if _guest(me):          # a friend in by a link uses the rooms they were asked into, not this Loyd's disk
        raise Refused("rooms on this Loyd are made by the person who runs it: ask them for one", 403)
    _person_id(me)
    if _one("SELECT COUNT(*) n FROM locked_boards WHERE owner=?", (me,))["n"] >= MAX_BOARDS:
        raise Refused("too many rooms")
    name = _b64(data.get("name_data"), "name_data", most=2048)

    def go(con):
        if con.execute("SELECT 1 FROM locked_boards WHERE id=?", (pk,)).fetchone():
            raise Refused("that room exists", 409)
        con.execute("INSERT INTO locked_boards (id, owner, name_data, created) VALUES (?,?,?,?)",
                    (pk, me, name, time.time()))
        con.execute("INSERT INTO board_members (board, person, created) VALUES (?,?,?)", (pk, me, time.time()))
        _envelope(con, data.get("envelope") or {}, pk, 1, me, me)
    _tx(go)
    return _card(_one("SELECT * FROM locked_boards WHERE id=?", (pk,)))


def board_(me, pk, method):
    b = _board(me, pk)
    if b["owner"] != me:
        raise Refused("only the person who made the room deletes it", 403)

    def go(con):
        for t in ("board_items", "board_envelopes", "board_members", "board_files", "board_file_chunks",
                  "board_invites"):
            con.execute(f"DELETE FROM {t} WHERE board=?", (b["id"],))
        con.execute("DELETE FROM locked_boards WHERE id=?", (b["id"],))
        con.execute("DELETE FROM settings WHERE key=?", ("board_help:" + b["id"],))    # its Allow help switch (roomhelp.py)
    _tx(go)
    return {"ok": True}


def members_(me, pk, data, method):
    b = _board(me, pk)
    if method == "POST":
        if b["owner"] != me:
            raise Refused("only the person who made the room adds people", 403)
        wanted = _int(data.get("user"), "user")
        if not _one("SELECT 1 FROM board_people WHERE id=?", (wanted,)):
            raise Refused("they have not paired a phone with this Loyd yet", 404)
        _q("INSERT OR IGNORE INTO board_members (board, person, created) VALUES (?,?,?)",
           (b["id"], wanted, time.time()), write=True)
    keys = _keys()
    sealed = {r["person"] for r in _q("SELECT person FROM board_envelopes WHERE board=? AND epoch=?",
                                      (b["id"], b["epoch"]))}
    rows = _q("SELECT m.person, p.name FROM board_members m JOIN board_people p ON p.id=m.person "
              "WHERE m.board=? ORDER BY m.created, m.rowid", (b["id"],))
    return {"members": [{"id": r["person"], "name": r["name"], "key": _key(keys.get(r["person"])),
                         "has_current_key": r["person"] in sealed} for r in rows]}


def member_(me, pk, user):
    b = _board(me, pk)
    if me not in (b["owner"], user):
        raise Refused("only the person who made the room removes people", 403)
    if user == b["owner"]:
        raise Refused("the person who made the room stays; delete the room instead")

    def go(con):
        if not con.execute("SELECT 1 FROM board_members WHERE board=? AND person=?", (b["id"], user)).fetchone():
            raise Refused("not in this room", 404)
        con.execute("DELETE FROM board_members WHERE board=? AND person=?", (b["id"], user))
        con.execute("DELETE FROM board_envelopes WHERE board=? AND person=?", (b["id"], user))
        con.execute("UPDATE locked_boards SET needs_rotation=1 WHERE id=?", (b["id"],))
    _tx(go)
    return {"ok": True}


def keys_(me, pk, data, method):
    if method == "GET":
        b = _board(me, pk)
        rows = _q("SELECT * FROM board_envelopes WHERE board=? AND person=? ORDER BY epoch", (b["id"], me))
        return {"epoch": b["epoch"], "envelopes": [
            {"epoch": e["epoch"], "sender": e["sender"], "sender_person": e["sender_person"],
             "sealed": e["sealed"], "signature": e["signature"]} for e in rows]}
    epoch = _int(data.get("epoch"), "epoch")
    rows = data.get("envelopes")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise Refused("envelopes must be a list")

    def go(con):
        b = con.execute("SELECT b.* FROM locked_boards b JOIN board_members m ON m.board=b.id "
                        "WHERE m.person=? AND b.id=?", (me, _uuid(pk, "board"))).fetchone()
        if b is None:
            raise Refused("no such room", 404)
        b = dict(b)
        on = {r[0] for r in con.execute("SELECT person FROM board_members WHERE board=?", (b["id"],))}
        with_keys = {r[0] for r in con.execute("SELECT person FROM board_keys")} & on
        targets = [r.get("user") for r in rows]
        if not set(targets) <= with_keys or len(set(targets)) != len(targets):
            raise Refused("each envelope is for one member who has keys", 409)
        mine = {r[0] for r in con.execute("SELECT epoch FROM board_envelopes WHERE board=? AND person=?",
                                          (b["id"], me))}
        if epoch == b["epoch"] + 1:                       # a new board key
            if b["epoch"] not in mine:
                raise Refused("you do not hold the current key", 403)
            if set(targets) != with_keys:
                raise Refused("a new key is sealed to everyone in the room", 409)
            b["epoch"] = epoch
            if data.get("name_data"):
                con.execute("UPDATE locked_boards SET name_data=?, name_epoch=? WHERE id=?",
                            (_b64(data["name_data"], "name_data", most=2048), epoch, b["id"]))
            con.execute("UPDATE locked_boards SET epoch=?, needs_rotation=0 WHERE id=?", (epoch, b["id"]))
        elif epoch > b["epoch"] or epoch not in mine:     # hand on a key: only one you hold
            raise Refused("you do not hold that key", 403)
        taken = {r[0] for r in con.execute("SELECT person FROM board_envelopes WHERE board=? AND epoch=?",
                                           (b["id"], epoch))}
        if taken & set(targets):
            raise Refused("they already have that key", 409)
        for row in rows:
            _envelope(con, row, b["id"], epoch, row["user"], me)
        return b["epoch"]
    return {"ok": True, "epoch": _tx(go)}


def _item(r):
    return {"id": r["item"], "author": r["author"], "author_person": r["author_person"], "epoch": r["epoch"],
            "data": r["data"], "seq": r["seq"], "deleted": bool(r["deleted"]),
            "created_at": _iso(r["created"]), "updated_at": _iso(r["updated"])}


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(t or 0))


def _writable(b, epoch):
    if b["needs_rotation"]:
        raise Refused("someone left this room: make a new key first", 409)
    if epoch != b["epoch"]:
        raise Refused("use the current room key", 409)


def _room(con, owner, data, size=None):
    """Notes and files on a person's boards share one allowance; a file counts at its full size from
    the moment it is started."""
    used = con.execute("SELECT COALESCE(SUM(LENGTH(i.data)),0) FROM board_items i JOIN locked_boards b "
                       "ON b.id=i.board WHERE b.owner=?", (owner,)).fetchone()[0]
    used += con.execute("SELECT COALESCE(SUM(f.size),0) FROM board_files f JOIN locked_boards b "
                        "ON b.id=f.board WHERE b.owner=?", (owner,)).fetchone()[0]
    if used + (len(data) if size is None else size) > MAX_OWNER_TOTAL:
        raise Refused("the room is full", 413)


def _stamp(con, board):
    con.execute("UPDATE locked_boards SET seq=seq+1 WHERE id=?", (board,))
    return con.execute("SELECT seq FROM locked_boards WHERE id=?", (board,)).fetchone()[0]


def _locked(con, me, pk):
    b = con.execute("SELECT b.* FROM locked_boards b JOIN board_members m ON m.board=b.id "
                    "WHERE m.person=? AND b.id=?", (me, _uuid(pk, "board"))).fetchone()
    if b is None:
        raise Refused("no such room", 404)
    return dict(b)


def items_(me, pk, data, method, query):
    if method == "GET":
        b = _board(me, pk)
        since = str(query.get("since", "0"))
        since = int(since) if since.isdigit() and len(since) < 18 else 0
        rows = _q("SELECT * FROM board_items WHERE board=? AND seq>? ORDER BY seq LIMIT 201", (b["id"], since))
        return {"items": [_item(r) for r in rows[:200]], "more": len(rows) > 200}
    item_id = _uuid(data.get("id"), "id")
    epoch = _int(data.get("epoch"), "epoch")
    sealed = _b64(data.get("data"), "data", most=MAX_ITEM)

    def go(con):
        b = _locked(con, me, pk)
        row = con.execute("SELECT * FROM board_items WHERE board=? AND item=?", (b["id"], item_id)).fetchone()
        if row is not None:                               # the phone's outbox sending again
            if row["author"] == me and row["data"] == sealed:
                return dict(row)
            raise Refused("that item exists", 409)
        _writable(b, epoch)
        _room(con, b["owner"], sealed)
        now = time.time()
        con.execute("INSERT INTO board_items (board, item, author, author_person, epoch, data, seq, deleted, "
                    "created, updated) VALUES (?,?,?,?,?,?,?,0,?,?)",
                    (b["id"], item_id, me, _person_id(me, con), epoch, sealed, _stamp(con, b["id"]), now, now))
        return dict(con.execute("SELECT * FROM board_items WHERE board=? AND item=?", (b["id"], item_id)).fetchone())
    return _item(_tx(go))


def item_(me, pk, item_id, data, method):
    item_id = _uuid(item_id, "item")

    def go(con):
        b = _locked(con, me, pk)
        row = con.execute("SELECT * FROM board_items WHERE board=? AND item=? AND deleted=0",
                          (b["id"], item_id)).fetchone()
        if row is None:
            raise Refused("no such item", 404)
        if method == "DELETE":
            if me not in (row["author"], b["owner"]):
                raise Refused("not yours", 403)
            con.execute("UPDATE board_items SET data='', deleted=1, seq=?, updated=? WHERE board=? AND item=?",
                        (_stamp(con, b["id"]), time.time(), b["id"], item_id))
        else:
            if row["author"] != me:
                raise Refused("not yours", 403)
            epoch = _int(data.get("epoch"), "epoch")
            _writable(b, epoch)
            sealed = _b64(data.get("data"), "data", most=MAX_ITEM)
            _room(con, b["owner"], sealed)
            con.execute("UPDATE board_items SET data=?, author_person=?, epoch=?, seq=?, updated=? "
                        "WHERE board=? AND item=?", (sealed, _person_id(me, con), epoch, _stamp(con, b["id"]),
                                                     time.time(), b["id"], item_id))
        return dict(con.execute("SELECT * FROM board_items WHERE board=? AND item=?", (b["id"], item_id)).fetchone())
    return _item(_tx(go))


# ── files: sealed pieces, stored as they come; the key and the name are in a sealed note ─────────────

def files_(me, pk, data, _method):
    """Start a file: its id, its sealed size and how many pieces. Sending again is harmless."""
    fid = _uuid(data.get("id"), "id")
    size, chunks = _int(data.get("size"), "size"), _int(data.get("chunks"), "chunks")
    if size > MAX_FILE:
        raise Refused("files go up to 25 MB", 413)
    if chunks > size // 28 or size > chunks * FILE_PIECE:     # each piece has a nonce and a tag (28 bytes)
        raise Refused("size and pieces don't fit together")

    def go(con):
        b = _locked(con, me, pk)
        row = con.execute("SELECT * FROM board_files WHERE board=? AND file=?", (b["id"], fid)).fetchone()
        if row is not None:
            if row["author"] == me and row["size"] == size and row["chunks"] == chunks:
                return
            raise Refused("that file exists", 409)
        _room(con, b["owner"], None, size)
        con.execute("INSERT INTO board_files (board, file, author, size, chunks, created) VALUES (?,?,?,?,?,?)",
                    (b["id"], fid, me, size, chunks, time.time()))
    _tx(go)
    return file_(me, pk, fid, "GET")


def file_(me, pk, fid, method):
    """How far a file has come (GET), or take it away (DELETE: whoever sent it, or the board's maker)."""
    b = _board(me, pk)
    fid = _uuid(fid, "file")
    row = _one("SELECT * FROM board_files WHERE board=? AND file=?", (b["id"], fid))
    if row is None:
        raise Refused("no such file", 404)
    if method == "DELETE":
        if me not in (row["author"], b["owner"]):
            raise Refused("not yours", 403)

        def go(con):
            con.execute("DELETE FROM board_file_chunks WHERE board=? AND file=?", (b["id"], fid))
            con.execute("DELETE FROM board_files WHERE board=? AND file=?", (b["id"], fid))
        _tx(go)
        return {"ok": True}
    have = _one("SELECT COUNT(*) n FROM board_file_chunks WHERE board=? AND file=?", (b["id"], fid))["n"]
    return {"id": fid, "author": row["author"], "size": row["size"], "chunks": row["chunks"], "have": have}


def piece_(me, pk, fid, n, data, method):
    """One sealed piece: the sender puts it, anyone on the board gets it."""
    fid = _uuid(fid, "file")
    if method == "GET":
        b = _board(me, pk)
        row = _one("SELECT data FROM board_file_chunks WHERE board=? AND file=? AND n=?", (b["id"], fid, n))
        if row is None:
            raise Refused("that piece isn't here", 404)
        return {"data": base64.b64encode(row["data"]).decode()}
    raw = base64.b64decode(_b64(data.get("data"), "data", most=(FILE_PIECE + 2) // 3 * 4 + 4))
    if not 28 <= len(raw) <= FILE_PIECE:
        raise Refused("data has the wrong size")

    def go(con):
        b = _locked(con, me, pk)
        f = con.execute("SELECT * FROM board_files WHERE board=? AND file=?", (b["id"], fid)).fetchone()
        if f is None:
            raise Refused("no such file", 404)
        if f["author"] != me:
            raise Refused("not yours", 403)
        if n >= f["chunks"]:
            raise Refused("that file has fewer pieces")
        others = con.execute("SELECT COALESCE(SUM(LENGTH(data)),0) FROM board_file_chunks WHERE board=? AND file=? "
                             "AND n<>?", (b["id"], fid, n)).fetchone()[0]
        if others + len(raw) > f["size"]:
            raise Refused("more than the file's size", 413)
        con.execute("INSERT OR REPLACE INTO board_file_chunks (board, file, n, data) VALUES (?,?,?,?)",
                    (b["id"], fid, n, raw))
    _tx(go)
    return {"ok": True}


def rooms_(me, _body, _q_):
    """Which of my boards are a project's room, so the phone can offer "Open the project"."""
    import rooms
    return {"rooms": rooms.for_person(me)}


def nearby_(me, _body, query):
    """The Loyds this one can see on its owner's Tailscale (nearby.py), for the phone's Add a Loyd page.
    Only for the people who run this Loyd: a guest never learns what else is on the owner's network."""
    _runs_it(me)
    import nearby
    return nearby.found(fresh=query.get("fresh") == "1")


# ── the door ─────────────────────────────────────────────────────────────────

_ID = r"([0-9a-fA-F-]{36})"
ROUTES = [
    (r"me", ("GET",), lambda me, m, d, q, how: me_(me, d, q)),
    (r"key", ("PUT",), lambda me, m, d, q, how: key_(me, d, q)),
    (r"people", ("GET",), lambda me, m, d, q, how: people_(me, d, q)),
    (r"rooms", ("GET",), lambda me, m, d, q, how: rooms_(me, d, q)),
    (r"nearby", ("GET",), lambda me, m, d, q, how: nearby_(me, d, q)),
    (r"asks", ("GET",), lambda me, m, d, q, how: asks_(me, d, q)),
    (rf"asks/{_ID}", ("POST",), lambda me, m, d, q, how: ask_answer(me, m[0], d)),
    (r"boards", ("GET", "POST"), lambda me, m, d, q, how: boards_(me, d, q, how)),
    (rf"boards/{_ID}", ("DELETE",), lambda me, m, d, q, how: board_(me, m[0], how)),
    (rf"boards/{_ID}/members", ("GET", "POST"), lambda me, m, d, q, how: members_(me, m[0], d, how)),
    (rf"boards/{_ID}/members/(\d+)", ("DELETE",), lambda me, m, d, q, how: member_(me, m[0], int(m[1]))),
    (rf"boards/{_ID}/invites", ("GET", "POST"), lambda me, m, d, q, how: invites_(me, m[0], d, how)),
    (rf"boards/{_ID}/invites/{_ID}", ("DELETE",), lambda me, m, d, q, how: invite_(me, m[0], m[1], how)),
    (rf"boards/{_ID}/files", ("POST",), lambda me, m, d, q, how: files_(me, m[0], d, how)),
    (rf"boards/{_ID}/files/{_ID}", ("GET", "DELETE"), lambda me, m, d, q, how: file_(me, m[0], m[1], how)),
    (rf"boards/{_ID}/files/{_ID}/(\d{{1,4}})", ("GET", "PUT"),
     lambda me, m, d, q, how: piece_(me, m[0], m[1], int(m[2]), d, how)),
    (r"invite/proof", ("POST",), lambda me, m, d, q, how: invite_proof(me, d, q)),
    (rf"boards/{_ID}/keys", ("GET", "POST"), lambda me, m, d, q, how: keys_(me, m[0], d, how)),
    (rf"boards/{_ID}/items", ("GET", "POST"), lambda me, m, d, q, how: items_(me, m[0], d, how, q)),
    (rf"boards/{_ID}/items/{_ID}", ("PUT", "DELETE"), lambda me, m, d, q, how: item_(me, m[0], m[1], d, how)),
]


OPEN = {"pair": pair, "ask": ask, "ask/state": lambda d, h: ask_state(d), "ask/drop": lambda d, h: ask_drop(d)}


def handle(method, path, headers, body, query):
    """(status, answer) for /ideas/api/<path>. body is the raw request body."""
    if not localbrain.enabled():
        return 404, {"error": "locked boards need Loyd's own memory (LOYD_BRAIN_DB)"}
    try:
        data = json.loads(body or b"{}") if method in ("POST", "PUT") else {}
    except ValueError:
        return 400, {"error": "not JSON"}
    if not isinstance(data, dict):
        return 400, {"error": "not a JSON object"}
    try:
        if path in OPEN:                     # before a phone has a token: pairing, and asking to be let on
            if method != "POST":
                return 405, {"error": "method not allowed"}
            return 200, OPEN[path](data, headers)
        me = who(headers)
        if me is None:
            return 401, {"error": "sign this phone in again"}
        for pattern, methods, fn in ROUTES:
            m = re.fullmatch(pattern, path)
            if m:
                if method not in methods:
                    return 405, {"error": "method not allowed"}
                return 200, fn(me, m.groups(), data, query, method)
        return 404, {"error": "nothing here"}
    except Refused as e:
        return e.status, {"error": str(e)}
