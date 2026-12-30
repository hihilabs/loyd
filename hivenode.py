"""
Loyd in the Hi Hi hive (2026-12-21): a standalone Loyd checks in with Hi Hi as a worker
node and answers ai_task jobs, so a request sent from Hi Hi (on the phone too) can be
answered by the Loyd on this box.

It speaks the protocol Hi Hi's workers already use (worker_bundle/worker.py, 2.10.0), so
Hi Hi needs no change: heartbeat every 30 s with X-Worker-Key, poll /api/jobs/pending/,
claim, then complete or error. Two ai_task shapes, as in worker.py's handle_ai_task:

  chat round   {messages, tools?, max_tokens?}  Hi Hi runs the tool loop; this node
               only infers one round and hands back the assistant message.
  one-shot     {prompt, context?, system?, ...} Loyd answers with his own tools,
               read-only (nobody is at this box to say yes to a write), audited as
               hive:<job id>.

  LOYD_HIVE_URL    Hi Hi's workers address, e.g. https://hihilabs.xyz/workers. Unset = off.
  LOYD_HIVE_NAME   this node's name in Hi Hi (WORKER_NAME in the config Hi Hi shows)
  LOYD_HIVE_KEY    its key (HIHI_WORKER_KEY there). Never printed.
  LOYD_HIVE_GPU    optional GPU name to show in the hive, e.g. "NVIDIA GeForce RTX 4060 Ti"
  LOYD_HIVE_POLL   seconds between job polls (default 10; Hi Hi can send its own)

The model is the one Loyd already uses (OLLAMA_URL, OLLAMA_AI_MODEL, LOYD_LLM_API);
Hi Hi can name another per node (role_model). Stdlib only.
"""
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import profiles                                    # noqa: E402
profiles.apply()
import hihibrain
from loyd_core import LoydAgent, build_system      # noqa: E402

VERSION = "loyd-hive-1"
HEARTBEAT_S = 30


def _log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


class Hive:
    def __init__(self, url, name, key, env=None):
        env = os.environ if env is None else env
        self.url = url.rstrip("/")
        self.name = name
        self.key = key
        self.gpu = env.get("LOYD_HIVE_GPU", "").strip()
        self.model = env.get("OLLAMA_AI_MODEL", "qwen3.5:4b")
        self.model_url = env.get("OLLAMA_URL", "http://localhost:11434")
        self.api = (env.get("LOYD_LLM_API", "") or "ollama").strip().lower()
        try:
            self.poll = max(1, min(60, int(env.get("LOYD_HIVE_POLL", "10"))))
        except ValueError:
            self.poll = 10
        self.role_model = None
        self.busy = 0
        self.current = None
        self.last_error = None
        self.done = 0
        self.failed = 0
        self.stopping = False

    # ── Hi Hi calls ──────────────────────────────────────────────────────────
    def call(self, method, path, body=None, timeout=20):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"X-Worker-Key": self.key, "Content-Type": "application/json",
                                              "User-Agent": VERSION})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        return json.loads(raw) if raw else {}

    def capabilities(self):
        caps = ["ai_task", "loyd", "ollama" if self.api == "ollama" else "openai",
                f"model:{self.role_model or self.model}"]
        caps += ["gpu"] if self.gpu else ["cpu"]
        return caps

    def heartbeat(self):
        body = {"name": self.name, "version": VERSION, "worker_type": "pull",
                "active_jobs": self.busy, "current_job": self.current, "last_error": self.last_error,
                "gpu": self.gpu or None, "capabilities": self.capabilities(), "gpu_state": None}
        try:
            reply = self.call("POST", "/api/heartbeat/", body, timeout=15)
        except urllib.error.HTTPError as e:
            _log(f"heartbeat refused: {e.code} (check LOYD_HIVE_NAME and LOYD_HIVE_KEY)")
            return False
        except Exception as e:
            _log(f"heartbeat failed: {type(e).__name__}: {e}")
            return False
        model = (reply.get("role_model") or "").strip() or None
        if model != self.role_model:
            _log(f"Hi Hi set this node's model to {model or self.model}")
        self.role_model = model
        try:
            self.poll = max(1, min(60, int(reply.get("poll_interval") or self.poll)))
        except (TypeError, ValueError):
            pass
        if reply.get("command"):
            # Restart/update/stop from the dashboard are not taken here: this box is
            # updated by its owner (Hi Hi app, `Update Loyd`), never remotely.
            _log(f"ignored a '{reply['command']}' command from Hi Hi (update this box locally)")
        return True

    def pending(self):
        try:
            return self.call("GET", f"/api/jobs/pending/?worker={self.name}&type=ai_task").get("jobs", [])
        except Exception as e:
            _log(f"poll failed: {type(e).__name__}: {e}")
            return []

    def claim(self, job_id):
        try:
            self.call("POST", f"/api/jobs/{job_id}/claim/", {"worker": self.name})
            return True
        except urllib.error.HTTPError as e:
            if e.code != 409:
                _log(f"claim #{job_id} failed: {e.code}")
            return False
        except Exception as e:
            _log(f"claim #{job_id} failed: {type(e).__name__}: {e}")
            return False

    # ── the work ─────────────────────────────────────────────────────────────
    def agent(self, tools=None, execute=None, system=None):
        kw = {"system": system} if system else {}
        return LoydAgent(model=self.role_model or self.model, ollama_url=self.model_url, api=self.api,
                         tool_schemas=tools or [], execute=execute, max_iters=8, timeout=300, **kw)

    def chat_round(self, payload):
        a = self.agent(tools=payload.get("tools") or [])
        msg, _ = a._chat(payload["messages"], tools=payload.get("tools") or [])
        out = {"role": "assistant", "content": msg.get("content") or ""}
        calls = []
        for c in msg.get("tool_calls") or []:                # Hi Hi's loop expects Ollama's shape
            f = c.get("function", {})
            args = f.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            calls.append({"function": {"name": f.get("name"), "arguments": args}})
        if calls:
            out["tool_calls"] = calls
        return {"message": out, "backend": "local", "model": a.model}

    def one_shot(self, payload, job_id):
        import tools                                       # Loyd's own tools, only when needed
        actor = f"hive:{job_id}"
        system = build_system(tools.where(), "readonly")
        if payload.get("system"):
            system += "\nFrom Hi Hi: " + str(payload["system"])[:2000]
        menu = [s for s in tools.TOOL_SCHEMAS if s["function"]["name"] not in tools.SYNTH]   # no music for the hive
        if tools.HIVE:                                     # nobody here to say yes to a shared write
            menu = [s for s in menu if s["function"]["name"] not in hihibrain.WRITES]
        offered = {s["function"]["name"] for s in menu}

        def execute(n, args):
            if n in tools.SYNTH:
                return f"DENIED: {n} is for the person at this computer, not for hive jobs."
            if tools.HIVE and n in hihibrain.WRITES and n not in offered:
                return f"DENIED: {n} writes to the shared memory, and nobody is here to say yes."
            return tools.execute_tool(n, args, actor=actor, readonly=True)

        a = self.agent(tools=menu, system=system, execute=execute)
        q = (str(payload.get("prompt") or "") + "\n\n" + str(payload.get("context") or "")).strip()
        text = a.run(q)
        if a.last_outcome == "error":
            raise RuntimeError(text)
        return {"text": text, "backend": "local", "model": a.model, "tokens_in": 0, "tokens_out": 0,
                "tags": payload.get("tags", [])}

    def run_job(self, job):
        job_id = job["id"]
        payload = job.get("payload") or {}
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                payload = {"prompt": payload}
        self.busy, self.current = 1, {"id": job_id, "phase": "thinking"}
        t0 = time.time()
        try:
            if "messages" in payload:
                result = self.chat_round(payload)
            elif payload.get("prompt"):
                result = self.one_shot(payload, job_id)
            else:
                raise ValueError("no prompt or messages in payload")
            result["elapsed_s"] = round(time.time() - t0, 2)
            self.call("POST", f"/api/jobs/{job_id}/complete/", result, timeout=30)
            self.done += 1
            self.last_error = None
            _log(f"job #{job_id} done in {result['elapsed_s']} s")
        except Exception as e:
            self.failed += 1
            self.last_error = f"{type(e).__name__}: {e}"[:300]
            _log(f"job #{job_id} failed: {self.last_error}")
            try:
                self.call("POST", f"/api/jobs/{job_id}/error/", {"error": self.last_error})
            except Exception:
                pass
        finally:
            self.busy, self.current = 0, None

    def tick(self):
        """Claim and run at most one job. True if one ran."""
        for job in self.pending():
            if (job.get("type") or "ai_task") != "ai_task":
                continue
            if self.claim(job["id"]):
                self.run_job(job)
                return True
        return False

    def loop(self):
        _log(f"Loyd joining the Hi Hi hive as {self.name} at {self.url} "
             f"(model {self.model}, {'GPU ' + self.gpu if self.gpu else 'CPU'})")
        import tools                                       # how its read-only jobs are kept from Loyd's tokens
        _log(tools.readonly_isolation())
        last_beat = 0.0
        while not self.stopping:
            if time.time() - last_beat >= HEARTBEAT_S:
                if self.heartbeat() and last_beat == 0.0:
                    _log("checked in with Hi Hi")
                last_beat = time.time()
            ran = self.tick()
            if not ran:
                for _ in range(self.poll * 10):
                    if self.stopping:
                        break
                    time.sleep(0.1)


def from_env(env=None):
    env = os.environ if env is None else env
    url, name, key = (env.get(k, "").strip() for k in ("LOYD_HIVE_URL", "LOYD_HIVE_NAME", "LOYD_HIVE_KEY"))
    if not (url and name and key):
        return None
    if not url.startswith("https://") and "127.0.0.1" not in url and "localhost" not in url:
        raise SystemExit("LOYD_HIVE_URL must be https (the key travels with every call).")
    return Hive(url, name, key, env)


def main():
    hive = from_env()
    if hive is None:
        print("Not in the hive: set LOYD_HIVE_URL, LOYD_HIVE_NAME and LOYD_HIVE_KEY.", file=sys.stderr)
        sys.exit(2)

    def stop(*_):
        hive.stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    hive.loop()


if __name__ == "__main__":
    main()
