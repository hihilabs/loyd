"""
A live terminal in a project's room (2027-01-01, binsky: "everything is a room", with a built-in
terminal in it, and "combine as much as possible").

The window's Shell used to run one command at a time. This is a real terminal instead: a login
shell on a pseudo-terminal, so `vim`, `htop`, `ssh`, Ctrl-C and tab completion all work. The page
draws it (gui/vendor/xterm.js) and sends keys; what the shell writes is kept here, the last
KEEP characters, so a page that opens later, or a second one, picks up where it is.

Who may have one: an operator signed in to this box's window, on a box where changing things is
on (LOYD_MODE=operator), never a hosted copy. It runs where Loyd's own commands run: this
machine, or LOYD_REMOTE over ssh. Loyd's secret-named variables are taken out of its
environment, so a shared screen never shows a token. Watching and sandboxes for invited friends
build on this later (binsky 2027-01-01: friends watch; a friend types only in a sandbox the owner
opens, with that project's folder and nothing else).

On a standard install Loyd's own machine is his container, so a terminal there sees none of your
folders. With the Loyd window's helper on your computer (deploy/desktop/loyd-work) switched on, a
room's terminal opens there instead: a shell as you, in one of your code folders. The helper
starts it and hands this server the pseudo-terminal (a file descriptor over its socket), so
everything below works the same; ending it goes back through the helper. That one isn't Loyd's
shell, so LOYD_MODE doesn't switch it: your own operator sign-in and the helper's switch do.

Watching and sandboxes (binsky 2027-01-01: "Watch, plus a sandbox for them"). The owner can
show a terminal in a project's room: everyone in that room can then watch it from their own
browser (their room sign-in, never a window sign-in), but nobody else types. The owner can also
open a sandbox for one friend in the room: a shell in a bubblewrap jail on the owner's computer
that holds only that project's folder, with no GPU, no other files, no network and none of the
owner's variables. That friend types in it; the owner watches and takes it back with End. What
a terminal shows travels from this Loyd to the room's browsers as plain text over their
connection to it: it is not sealed like the room's talk, and the room says so.

A terminal lives until its shell exits, someone ends it, or nobody has looked at it for IDLE_S.
Closing the window doesn't end it; restarting Loyd does. Stdlib only.
"""
import codecs
import errno
import fcntl
import os
import pty
import secrets
import shlex
import signal
import struct
import termios
import threading
import time
import warnings

import audit
import secretguard
import tools

MOST = 6                        # terminals at once on this box
KEEP = 400_000                  # characters kept to scroll back and to catch up a page that opens later
PIECE = 64_000                  # characters in one answer to a page
IDLE_S = 12 * 3600
WRITE_MOST = 16_000             # characters in one write: a paste, not a file


class Refused(Exception):
    """Said to the person as it is."""


def may_desk(operator):
    """None when this person may open a terminal on their computer through the helper."""
    if tools.HOSTED:
        return "A hosted copy has no computer of yours to open a terminal on."
    if not operator:
        return "You are signed in read-only, so there is no terminal for you here."
    return None


def may(operator):
    """None when this person may open a terminal here, else why not."""
    if tools.HOSTED:
        return "A hosted copy has no machine of yours to open a terminal on."
    if not operator:
        return "You are signed in read-only, so there is no terminal for you here."
    if tools.mode() != "operator":
        return "Changing things is off on this machine (LOYD_MODE), so it has no terminal."
    return None


def _argv(cwd):
    target = getattr(tools, "_REMOTE", "")
    if target:
        go = f"cd {shlex.quote(cwd)} 2>/dev/null; exec \"${{SHELL:-bash}}\" -l" if cwd else 'exec "${SHELL:-bash}" -l'
        return ["ssh", "-tt", "-o", "ConnectTimeout=8", "-p", getattr(tools, "_REMOTE_PORT", "22"), target, go]
    shell = os.environ.get("SHELL") or "/bin/bash"
    if not os.access(shell, os.X_OK):
        shell = "/bin/sh"
    return [shell, "-l"] if os.path.basename(shell) in ("bash", "zsh", "sh", "fish", "dash") else [shell]


def _env(cols, rows):
    env = secretguard.clean_env()
    env.update(TERM="xterm-256color", COLORTERM="truecolor", COLUMNS=str(cols), LINES=str(rows), LOYD_TERMINAL="1")
    env.setdefault("LANG", "C.UTF-8")
    return env


def _size(fd, cols, rows):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def _fit(cols, rows):
    try:
        return max(20, min(int(cols), 500)), max(5, min(int(rows), 200))
    except (TypeError, ValueError):
        return 100, 30


class Term:
    all = {}
    lock = threading.Lock()

    def __init__(self, user, tab, cwd, cols, rows, title="", desk=None):
        self.id = secrets.token_urlsafe(12)
        self.user, self.tab, self.title = user, str(tab or "")[:200], str(title or "")[:200]
        self.cols, self.rows = _fit(cols, rows)
        self.t0 = self.seen = time.time()
        self.text, self.cut, self.code, self.ended = "", 0, None, False
        self.fresh = True                                   # False once a page picks it up again
        self.news = threading.Condition()
        self.desk, self.rid = desk, None
        self.board, self.guest = None, None                 # shown in a room; the friend a sandbox is for
        if desk:                                            # on your computer, through its helper
            self.fd, self.rid, self.cwd = desk.open(cwd, self.cols, self.rows)
            self.pid = None
            threading.Thread(target=self._read, daemon=True).start()
            audit.record(f"gui:{user}", "terminal_open", {"cwd": self.cwd, "tab": self.tab, "on": "desk"}, "ok", 0, 0, False)
            return
        home = os.path.expanduser("~")
        start = cwd if cwd and not getattr(tools, "_REMOTE", "") and os.path.isdir(cwd) else home
        self.cwd = cwd or ""
        argv, env = _argv(cwd), _env(self.cols, self.rows)
        # Forking a threaded server is safe here: the child only resets signals and execs, so it
        # never waits on a lock another thread held.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            pid, fd = pty.fork()
        if pid == 0:                                        # the child: only exec from here on
            try:
                # What this server ignores (SIGPIPE always, SIGINT when started in the background)
                # a child would ignore too, and Ctrl-C would never stop anything.
                for sig in (signal.SIGINT, signal.SIGQUIT, signal.SIGPIPE, signal.SIGTSTP, signal.SIGTTIN,
                            signal.SIGTTOU, signal.SIGXFSZ, signal.SIGHUP, signal.SIGTERM, signal.SIGCHLD):
                    signal.signal(sig, signal.SIG_DFL)
                signal.pthread_sigmask(signal.SIG_SETMASK, [])
                os.chdir(start)
                os.execvpe(argv[0], argv, env)
            except BaseException:
                os._exit(127)
        self.pid, self.fd = pid, fd
        _size(fd, self.cols, self.rows)
        threading.Thread(target=self._read, daemon=True).start()
        audit.record(f"gui:{user}", "terminal_open", {"cwd": self.cwd, "tab": self.tab}, "ok", 0, 0, False)

    # ── the shell's side ───────────────────────────────────────────────────
    def _read(self):
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            try:
                raw = os.read(self.fd, 65536)
            except OSError as e:
                raw = b"" if e.errno in (errno.EIO, errno.EBADF) else b""
            with self.news:
                more = dec.decode(raw, final=not raw)
                if more:
                    self.text += more
                    if len(self.text) > KEEP * 1.25:
                        self.cut += len(self.text) - KEEP
                        self.text = self.text[-KEEP:]
                self.news.notify_all()
            if not raw:
                break
        if self.desk:
            code = self.desk.code(self.rid)
        else:
            try:
                _, status = os.waitpid(self.pid, 0)
                code = os.waitstatus_to_exitcode(status)
            except ChildProcessError:
                code = -1
        try:
            os.close(self.fd)
        except OSError:
            pass
        with self.news:
            self.code = code
            self.news.notify_all()
        audit.record(f"gui:{self.user}", "terminal_close", {"cwd": self.cwd, "tab": self.tab},
                     "ok" if code == 0 else "error", self.cut + len(self.text), time.time() - self.t0, False)

    # ── the page's side ────────────────────────────────────────────────────
    def since(self, at, wait):
        """What the shell wrote after character `at`, waiting up to `wait` seconds for more."""
        self.seen = time.time()
        with self.news:
            self.news.wait_for(lambda: self.code is not None or self.cut + len(self.text) > at, wait)
            start = max(int(at), self.cut)
            piece = self.text[start - self.cut:][:PIECE]
            end = start + len(piece)
            return {"data": piece, "at": end, "missed": start - at if at < self.cut else 0,
                    "done": self.code is not None and end == self.cut + len(self.text), "code": self.code}

    def write(self, data):
        data = str(data or "")
        if len(data) > WRITE_MOST:
            raise Refused("That is too much to type in one go. Put it in a file instead.")
        if self.code is not None:
            raise Refused("This terminal has ended.")
        self.seen = time.time()
        raw = data.encode("utf-8", "replace")
        while raw:
            try:
                n = os.write(self.fd, raw)
            except OSError as e:
                raise Refused(f"The terminal didn't take that: {e.strerror}.")
            raw = raw[n:]

    def resize(self, cols, rows):
        self.cols, self.rows = _fit(cols, rows)
        if self.code is None:
            try:
                _size(self.fd, self.cols, self.rows)      # the kernel tells the shell (SIGWINCH)
                if self.pid:
                    os.killpg(os.getpgid(self.pid), signal.SIGWINCH)
            except OSError:
                pass

    def end(self):
        if self.code is not None:
            return
        self.ended = True
        if self.desk:
            threading.Thread(target=self.desk.end, args=(self.rid,), daemon=True).start()
            return
        for sig in (signal.SIGHUP, signal.SIGTERM):
            try:
                os.killpg(os.getpgid(self.pid), sig)
            except OSError:
                pass

        def hard():
            if self.code is None:
                try:
                    os.killpg(os.getpgid(self.pid), signal.SIGKILL)
                except OSError:
                    pass
        t = threading.Timer(3, hard)
        t.daemon = True
        t.start()

    def about(self):
        return {"id": self.id, "tab": self.tab, "title": self.title, "cwd": self.cwd, "since": round(self.t0),
                "cols": self.cols, "rows": self.rows, "done": self.code is not None, "new": self.fresh,
                "on": "desk" if self.desk else "here", "room": self.board, "sandbox": self.guest}

    def seen_by(self, person):
        """What a person in the room sees of it: no folder of the owner's, no owner id."""
        return {"id": self.id, "title": self.title, "since": round(self.t0), "cols": self.cols, "rows": self.rows,
                "done": self.code is not None, "sandbox": self.guest is not None, "yours": self.guest == person}


# ── the box's terminals ──────────────────────────────────────────────────────

def _tidy():
    now = time.time()
    with Term.lock:
        for t in list(Term.all.values()):
            if t.code is None and now - t.seen > IDLE_S:
                t.end()
            if t.code is not None and now - t.seen > 60:
                del Term.all[t.id]


def open_term(user, operator, tab, cwd="", cols=100, rows=30, title="", desk=None):
    """This person's terminal for this tab: the one already running, or a new one.
    desk: open it on the person's computer through the window's helper (see the top)."""
    why = may_desk(operator) if desk else may(operator)
    if why:
        raise Refused(why)
    _tidy()
    with Term.lock:
        for t in Term.all.values():
            if t.user == user and t.tab == tab and t.code is None and bool(t.desk) == bool(desk):
                t.seen = time.time()
                t.fresh = False
                return t
        if sum(t.code is None for t in Term.all.values()) >= MOST:
            raise Refused(f"{MOST} terminals are open on this box already. End one first.")
    t = Term(user, tab, cwd, cols, rows, title, desk)
    with Term.lock:
        Term.all[t.id] = t
    return t


def open_sandbox(user, operator, board, guest, cwd, cols=100, rows=30, title="", desk=None):
    """A sandbox on the owner's computer for one person in the room (see the top)."""
    why = may_desk(operator) if desk else "A sandbox opens on your computer, through the Loyd window's helper."
    if why:
        raise Refused(why)
    _tidy()
    with Term.lock:
        if sum(t.code is None for t in Term.all.values()) >= MOST:
            raise Refused(f"{MOST} terminals are open on this box already. End one first.")
        for t in Term.all.values():
            if t.board == board and t.guest == guest and t.code is None:
                t.seen = time.time()
                return t
    t = Term(user, "sandbox:" + str(board), cwd, cols, rows, title, desk)
    t.board, t.guest = board, guest
    with Term.lock:
        Term.all[t.id] = t
    audit.record(f"gui:{user}", "sandbox_open", {"room": board, "for": guest, "cwd": t.cwd}, "ok", 0, 0, False)
    return t


def show_in(user, tid, board):
    """Shows this person's terminal in a room (board), or stops showing it (None)."""
    t = get(user, tid)
    if t.guest is not None:
        raise Refused("A sandbox stays in the room it was opened for.")
    t.board = board
    audit.record(f"gui:{user}", "terminal_shown" if board else "terminal_hidden", {"room": board, "tab": t.tab}, "ok", 0, 0, False)
    return t


def in_room(board, person):
    """The terminals shown in a room, as someone in it sees them."""
    _tidy()
    with Term.lock:
        return [t.seen_by(person) for t in Term.all.values() if t.board == board and (t.code is None or time.time() - t.seen < 60)]


def for_room(board, tid):
    """A terminal shown in this room, or Refused. A page watching it keeps it from going idle."""
    t = Term.all.get(str(tid or ""))
    if not t or t.board != board:
        raise Refused("That terminal isn't shown in this room any more.")
    return t


def get(user, tid):
    """A person's own terminal. Someone else's is as good as not there."""
    t = Term.all.get(str(tid or ""))
    if not t or t.user != user:
        raise Refused("That terminal isn't open any more.")
    return t


def mine(user):
    _tidy()
    with Term.lock:
        return [t.about() for t in Term.all.values() if t.user == user and t.code is None]


def end_all():
    with Term.lock:
        for t in Term.all.values():
            t.end()
