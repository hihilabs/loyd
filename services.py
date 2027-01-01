"""
Task services for the Loyd window (2027-01-01). binsky: "maybe just connect to service...
this could even piggyback on Google's tasks... and I'm sure there's others like that out
there that are free. So why not make it a tool that could leverage all of them?"

Every service has the same small shape, so the window treats them all alike: a service's
lists are projects, its tasks are tasks, and a task is open or done. A new service is one
class here with five methods (lists, tasks, add, mark, who) and one entry in KINDS.

  google    Google Tasks. Free (a courtesy limit of 50,000 calls a day). Google wants an
            OAuth client, so the person makes their own free one ("Desktop app") in Google
            Cloud and pastes its id and secret; the window then signs in through the browser.
  todoist   Todoist, free plan. One personal token from Todoist's Settings, Integrations,
            Developer. Its API is v1 (the old REST v2 is gone).

Rules, the same as for another Loyd's token:
  * a service's keys stay on this box (gui-places.json, 0600) and go only to that service;
  * only an operator connects one or changes a task in it; a read-only sign-in only looks;
  * nothing here is a metered API. Both services are free for one person's own lists.

Stdlib only. Addresses are class attributes so the tests can point them at a stand-in.
"""
import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "hihi-window/1"


class Trouble(Exception):
    """What went wrong, in words a person can act on."""

    def __init__(self, text, signed_out=False, code=0):
        super().__init__(text)
        self.signed_out = signed_out                    # the key stopped working: sign in again
        self.code = code


def _call(url, method="GET", body=None, headers=None, form=None, what="The service", timeout=30):
    data, h = None, {"User-Agent": UA, "Accept": "application/json", **(headers or {})}
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(4 * 1024 * 1024)
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read(65536) or b"{}")
        except ValueError:
            said = {}
        if e.code in (401, 403):
            raise Trouble(f"{what} refused the key ({e.code}). Connect it again.", signed_out=True, code=e.code)
        if e.code == 429:
            raise Trouble(f"{what} says too many tries just now. Wait a minute.")
        err = said.get("error") if isinstance(said, dict) else None
        if isinstance(err, dict):
            err = err.get("message")
        raise Trouble(f"{what} answered {e.code}{': ' + str(err)[:200] if err else '.'}", code=e.code)
    except (OSError, ValueError) as e:
        raise Trouble(f"Can't reach {what}: {getattr(e, 'reason', None) or e}")
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        raise Trouble(f"{what} sent something that isn't JSON.")


class Service:
    """One account on one service. Subclasses fill these in."""
    kind = label = ""

    def keys(self):
        """What to keep on this box to come back (tokens). Never shown to anyone."""
        raise NotImplementedError

    def who(self):
        """A short name for the account, to name the place by."""
        return ""

    def lists(self):
        """[{"id", "name"}]"""
        raise NotImplementedError

    def tasks(self, list_id):
        """[{"id", "title", "done", "due", "about", "url", "priority"}]"""
        raise NotImplementedError

    def open_counts(self, list_ids):
        """{list id: open tasks}. One call per list unless a service can do better."""
        return {lid: sum(not t["done"] for t in self.tasks(lid)) for lid in list_ids}

    def add(self, list_id, title, about=""):
        """-> the new task's id"""
        raise NotImplementedError

    def mark(self, list_id, task_id, done):
        raise NotImplementedError


# ── Google Tasks ─────────────────────────────────────────────────────────────

class Google(Service):
    kind, label = "google", "Google Tasks"
    AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN = "https://oauth2.googleapis.com/token"
    API = "https://tasks.googleapis.com/tasks/v1"
    SCOPE = "https://www.googleapis.com/auth/tasks"

    def __init__(self, keys):
        self.client_id, self.client_secret = keys["client_id"], keys["client_secret"]
        self.refresh = keys["refresh_token"]
        self._access, self._until, self._lock = "", 0, threading.Lock()

    def keys(self):
        return {"client_id": self.client_id, "client_secret": self.client_secret, "refresh_token": self.refresh}

    # signing in: the person's browser goes to Google and comes back to this box
    @classmethod
    def sign_in_url(cls, client_id, redirect, state, verifier):
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return cls.AUTH + "?" + urllib.parse.urlencode({
            "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": cls.SCOPE,
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
            "access_type": "offline", "prompt": "consent"})

    @classmethod
    def finish(cls, client_id, client_secret, code, redirect, verifier):
        got = _call(cls.TOKEN, "POST", form={
            "code": code, "client_id": client_id, "client_secret": client_secret, "redirect_uri": redirect,
            "grant_type": "authorization_code", "code_verifier": verifier}, what="Google")
        if not got.get("refresh_token"):
            raise Trouble("Google signed in but gave no lasting key. Remove your Google app under "
                          "myaccount.google.com/permissions, then connect again.")
        g = cls({"client_id": client_id, "client_secret": client_secret, "refresh_token": got["refresh_token"]})
        g._access, g._until = got.get("access_token") or "", time.time() + int(got.get("expires_in") or 0) - 60
        return g

    def _token(self):
        with self._lock:
            if self._access and time.time() < self._until:
                return self._access
            try:
                got = _call(self.TOKEN, "POST", form={
                    "client_id": self.client_id, "client_secret": self.client_secret,
                    "refresh_token": self.refresh, "grant_type": "refresh_token"}, what="Google")
            except Trouble as e:
                if e.code in (400, 401) or e.signed_out:
                    # invalid_grant: revoked, or 7 days up while the Google app is still in Testing
                    raise Trouble("Google signed Loyd out. It does that after 7 days while your Google app "
                                  "is in Testing. Press Sign in again; publishing the app stops it.", signed_out=True)
                raise
            self._access, self._until = got["access_token"], time.time() + int(got.get("expires_in") or 3600) - 60
            return self._access

    def _api(self, path, method="GET", body=None):
        return _call(self.API + path, method, body, {"Authorization": f"Bearer {self._token()}"}, what="Google Tasks")

    def who(self):
        return ""

    def lists(self):
        out, page = [], ""
        for _ in range(5):
            got = self._api("/users/@me/lists?maxResults=100" + (f"&pageToken={urllib.parse.quote(page)}" if page else ""))
            out += [{"id": x["id"], "name": x.get("title") or "Untitled"} for x in got.get("items") or []]
            page = got.get("nextPageToken") or ""
            if not page:
                break
        return out

    def tasks(self, list_id):
        out, page, lid = [], "", urllib.parse.quote(list_id, safe="")
        for _ in range(3):                              # 300 is plenty for one list on a screen
            got = self._api(f"/lists/{lid}/tasks?maxResults=100&showCompleted=true&showHidden=true"
                            + (f"&pageToken={urllib.parse.quote(page)}" if page else ""))
            for t in got.get("items") or []:
                if t.get("deleted") or not (t.get("title") or "").strip():
                    continue
                out.append({"id": t["id"], "title": t["title"], "done": t.get("status") == "completed",
                            "due": (t.get("due") or "")[:10] or None, "about": t.get("notes") or "",
                            "url": t.get("webViewLink"), "priority": ""})
            page = got.get("nextPageToken") or ""
            if not page:
                break
        return out

    def add(self, list_id, title, about=""):
        got = self._api(f"/lists/{urllib.parse.quote(list_id, safe='')}/tasks", "POST",
                        {"title": title, **({"notes": about} if about else {})})
        return got["id"]

    def mark(self, list_id, task_id, done):
        self._api(f"/lists/{urllib.parse.quote(list_id, safe='')}/tasks/{urllib.parse.quote(task_id, safe='')}", "PATCH",
                  {"status": "completed"} if done else {"status": "needsAction", "completed": None})


# ── Todoist ──────────────────────────────────────────────────────────────────

# Todoist counts priority 4 as the most urgent; the window's words for 1..4.
TODOIST_PRIORITY = {4: "urgent", 3: "high", 2: "medium", 1: ""}
PRIORITY_TODOIST = {"urgent": 4, "high": 3, "medium": 2, "low": 1}


class Todoist(Service):
    kind, label = "todoist", "Todoist"
    API = "https://api.todoist.com/api/v1"

    def __init__(self, keys):
        self.token = keys["token"]

    def keys(self):
        return {"token": self.token}

    def _api(self, path, method="GET", body=None):
        return _call(self.API + path, method, body, {"Authorization": f"Bearer {self.token}"}, what="Todoist")

    def _all(self, path):
        """Every page of a list answer ({"results", "next_cursor"})."""
        out, cursor = [], ""
        for _ in range(10):
            sep = "&" if "?" in path else "?"
            got = self._api(path + (f"{sep}cursor={urllib.parse.quote(cursor)}" if cursor else ""))
            if isinstance(got, list):                   # an answer with no pages
                return got
            out += got.get("results") or []
            cursor = got.get("next_cursor") or ""
            if not cursor:
                break
        return out

    def lists(self):
        return [{"id": str(p["id"]), "name": p.get("name") or "Untitled"}
                for p in self._all("/projects?limit=200") if not p.get("is_archived")]

    @staticmethod
    def _task(t):
        due = t.get("due") or {}
        return {"id": str(t["id"]), "title": t.get("content") or "", "done": bool(t.get("checked")),
                "due": (due.get("date") or "")[:10] or None, "about": t.get("description") or "",
                "url": f"https://app.todoist.com/app/task/{t['id']}",
                "priority": TODOIST_PRIORITY.get(t.get("priority"), "")}

    def tasks(self, list_id):
        return [self._task(t) for t in self._all(f"/tasks?limit=200&project_id={urllib.parse.quote(list_id)}")]

    def open_counts(self, list_ids):
        counts = dict.fromkeys(list_ids, 0)
        for t in self._all("/tasks?limit=200"):         # open tasks only, every project in one go
            pid = str(t.get("project_id"))
            if pid in counts:
                counts[pid] += 1
        return counts

    def add(self, list_id, title, about="", priority=""):
        body = {"content": title, "project_id": list_id, **({"description": about} if about else {})}
        if priority in PRIORITY_TODOIST:
            body["priority"] = PRIORITY_TODOIST[priority]
        return str(self._api("/tasks", "POST", body)["id"])

    def mark(self, list_id, task_id, done):
        self._api(f"/tasks/{urllib.parse.quote(task_id, safe='')}/{'close' if done else 'reopen'}", "POST")


KINDS = {c.kind: c for c in (Google, Todoist)}


def check_todoist(token):
    """A Todoist token, checked before it is kept."""
    token = str(token or "").strip()
    if not token or not token.isascii() or any(c.isspace() for c in token):
        raise Trouble("Paste the API token from Todoist: Settings, Integrations, Developer.")
    t = Todoist({"token": token})
    t.lists()                                           # refuses here if it is wrong
    return t


def new_sign_in():
    """state and PKCE verifier for one trip to Google and back."""
    return secrets.token_urlsafe(24), secrets.token_urlsafe(48)
