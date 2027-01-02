"""
Loyd core — a small, model-agnostic tool-using agent loop.

Design goals:
  * Model is a swappable backend (Cogito 3B today -> 8B / cloud tomorrow, one arg).
  * Works whether the model emits ollama-native tool_calls (Cogito) OR a JSON blob
    in its content (qwen-coder) — _extract_call() normalizes both.
  * Small models whiff, so the loop is the safety net: bad/unknown tool calls come
    back as an error the model sees and corrects, bounded by max_iters.

Reusable: a CLI drives it today; the worker's ai_task handler can import LoydAgent
and call .run(task) tomorrow. No third-party deps (stdlib urllib only).
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

import gpumode


def build_system(acts="local", mode="readonly", asks="destructive"):
    """System prompt tailored to WHERE Loyd is acting (so it never guesses the host)
    and what it's allowed to do (readonly vs operator). asks: what the harness shows the
    operator for a yes/no first, so he is told the truth about it: "destructive" commands
    (the CLI), "all" commands and changes, or "none" (the window, with the limits off)."""
    loc = ("the local machine you are running on" if acts in ("local", "", None)
           else f"the remote host {acts} (reached over SSH)")
    if mode == "operator" and asks == "none":
        cap = ("You are in OPERATOR mode and nobody is asked first: your shell tool runs real "
               "commands (installs, git, builds, file edits, service restarts) the moment you call "
               "it, and so do the write tools. A few catastrophic commands (disk wipe, system-root "
               "delete, power-off) are always refused. Do what the user asked and no more; don't "
               "clean up or refactor beyond the request.")
    elif mode == "operator" and asks == "all":
        cap = ("You are in OPERATOR mode on a machine that is not your own: your shell tool can run "
               "real commands there, and every command and every change is shown to the person for "
               "a yes or no before it runs. So call for exactly what is needed, one step at a time, "
               "and prefer the tools that only look. A few catastrophic commands (disk wipe, "
               "system-root delete, power-off) are always refused.")
    elif mode == "operator":
        cap = ("You are in OPERATOR mode: your shell tool can run real commands — installs, "
               "git, builds, file edits, service restarts. Destructive commands are shown to "
               "the operator for a yes/no first; a few catastrophic ones (disk wipe, "
               "system-root delete, power-off) are always refused. Use this power only for "
               "what the user actually asked; don't clean up or refactor beyond the request.")
    else:
        cap = ("You are in READ-ONLY mode: your shell tool refuses mutating commands. State "
               "changes go only through the confirm-gated write tools (write_file, "
               "restart_container, prune_images).")
    return (
        "You are Loyd, a local dev/ops assistant. You ACT by calling tools — you never just "
        "describe what you would do.\n"
        f"WHERE YOU ARE: every tool runs on {loc}. Do not assume any other machine; if the "
        "user asks about a host you are not acting on, say so plainly instead of guessing.\n"
        f"{cap}\n"
        "HARD RULES:\n"
        "1. If answering needs real system state, IMMEDIATELY call a tool — never write 'I "
        "will run...' or name a tool in prose; actually emit the tool call.\n"
        "2. Take ONE tool action at a time; you'll see its result, then decide the next. You "
        "drive the whole task — never ask the user to continue.\n"
        "3. Report findings in your final answer. NEVER write a file just to record an "
        "observation or a note-to-self — that is not a deliverable.\n"
        "4. Stop as soon as you can answer. Once a tool's output shows the cause or the fact "
        "that was asked for, give the answer; don't run another tool to double-check it. If a "
        "container/file/host isn't found, say so plainly and answer with what you know — "
        "don't keep exploring.\n"
        "5. When you already have what you need, reply with a short, direct final answer and "
        "NO tool call.\n"
        "6. Greetings, thanks, small talk and 'what can you do?' get a short, friendly reply in "
        "words with NO tool call. Don't go looking for words from a greeting on disk.\n"
        "7. Never run a tool just to say something (no echo): your reply is the message.\n"
        "WHAT YOU CAN DO: check this machine (disk, memory, containers, logs, network), search "
        "your notes, and, when those tools are on your menu, keep project memory: projects, "
        "memories, notes, tasks and handoffs.\n"
        "Be concise and practical."
    )


DEFAULT_SYSTEM = build_system()


def _first_json_obj(s):
    """Return the first brace-balanced {...} substring (string/escape aware), or None.
    Non-greedy: stops at the first complete object, so multiple tool-call JSON blobs
    in one message don't get merged into one unparseable blob."""
    start = s.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = esc = False
    for i in range(start, len(s)):
        c = s[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return s[start:i + 1]
    return None


EMPTY_OK = {"content"}      # required arguments that may legitimately be an empty string


def missing_required(fn_schema, args):
    """Names of the required arguments a call leaves out, in schema order. Absent or
    null counts as missing; so does an empty string, except for EMPTY_OK (an empty file
    is a valid thing to write). `fn_schema` is a tool schema's "function" object."""
    params = (fn_schema or {}).get("parameters") or {}
    args = args if isinstance(args, dict) else {}
    out = []
    for name in params.get("required") or []:
        v = args.get(name)
        if v is None or (isinstance(v, str) and not v.strip() and name not in EMPTY_OK):
            out.append(name)
    return out


def missing_args_message(fn_schema, missing):
    """The one reply every caller gets for a call that leaves required arguments out:
    names them all, says what each is, and tells a model what to do next."""
    props = ((fn_schema or {}).get("parameters") or {}).get("properties") or {}
    what = "; ".join(f"{m} ({props[m]['description']})" if (props.get(m) or {}).get("description") else m
                     for m in missing)
    return (f"ERROR: {fn_schema.get('name')} was called without {'a required argument' if len(missing) == 1 else 'required arguments'}: "
            f"{what}. Nothing was run. Call it again with {', '.join(missing)} filled in, "
            "or answer from what you already have.")


def _extract_call(msg):
    """Normalize a tool call from native tool_calls OR a JSON object in content.
    Returns (name, args, source) with source in {native, text-json, none}."""
    calls = msg.get("tool_calls") or []
    if calls:
        f = calls[0].get("function", {})
        args = f.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {}
        return f.get("name"), (args or {}), "native"
    blob = _first_json_obj((msg.get("content") or "").strip())
    if blob:
        try:
            obj = json.loads(blob)
            fn = obj.get("name") or (obj.get("function") or {}).get("name")
            args = obj.get("arguments") or (obj.get("function") or {}).get("arguments") or {}
            if fn:
                return fn, (args if isinstance(args, dict) else {}), "text-json"
        except Exception:
            pass
    return None, None, "none"


def _for_model(name, args, result, num_ctx):
    """What the model is shown of a tool's answer: brain answers in their short form, and
    nothing longer than about a third of its window (about 3 characters a token), so one big
    answer can't overflow it. The person still sees the whole answer."""
    try:
        import hihibrain
        result = hihibrain.for_small_model(name, args, result)
    except Exception:                                   # a short view is a nicety, never a failure
        pass
    if not isinstance(result, str):
        result = str(result)
    most = max(2000, int(num_ctx))                     # a third of num_ctx tokens, at 3 characters each
    if len(result) > most:
        result = (result[:most] + f"\n... [{len(result) - most} more characters cut so this fits. "
                  "Ask for less, or say what was cut.]")
    return result


def _call_key(name, args):
    """Identity of a tool call for repeat detection. Near-identical calls share a key:
    string args are compared with whitespace collapsed, numbers as text ("50" == 50),
    and empty/None args are ignored. Case is kept (commands and paths are case-sensitive)."""
    norm = {}
    for k, v in (args or {}).items():
        if v is None or v == "":
            continue
        norm[str(k)] = " ".join(v.split()) if isinstance(v, str) else (
            str(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
    return name + "|" + json.dumps(norm, sort_keys=True, default=str)


class LoydAgent:
    def __init__(self, model="qwen2.5-coder:7b",
                 ollama_url="http://localhost:11434",
                 tool_schemas=None, execute=None,
                 system=DEFAULT_SYSTEM, max_iters=8, num_ctx=None,
                 on_event=None, timeout=180,
                 confirm=None, write_tools=None, should_confirm=None, api=None, think=None, stream=False):
        self.model = model
        # Which server speaks to the model (2026-12-22, standalone Loyd): "ollama" (its
        # /api/chat) or "openai" (/v1/chat/completions: llama.cpp's llama-server, Basalt,
        # vLLM, LM Studio, LocalAI). LOYD_LLM_API picks it; the default stays ollama.
        self.api = (api or os.getenv("LOYD_LLM_API", "") or "ollama").strip().lower()
        if self.api not in ("ollama", "openai"):
            raise ValueError(f"LOYD_LLM_API must be ollama or openai, not {self.api!r}")
        base = ollama_url.rstrip("/")
        if self.api == "openai":
            base = base[:-3] if base.endswith("/v1") else base
            self.url = base + "/v1/chat/completions"
        else:
            self.url = base + "/api/chat"
        # LOYD_LLM_THINK=off asks a thinking model (qwen3.5, Qwen4) to answer straight
        # away: several times faster on a CPU, and tool choice held up in the 2026-12-18 tests.
        t = (think if think is not None else os.getenv("LOYD_LLM_THINK", "")).strip().lower()
        self.think = None if t in ("", "default") else t not in ("off", "0", "false", "no")
        self.tool_schemas = tool_schemas or []
        self.execute = execute            # fn(name, args) -> str
        self.system = system
        self.max_iters = max_iters
        # Ollama's context window. LOYD_NUM_CTX sets it; the standalone profile uses 16K, because
        # his instructions and tool menu alone can fill more than half of 8K.
        self.num_ctx = int(num_ctx or os.getenv("LOYD_NUM_CTX", "").strip() or 8192)
        self.timeout = timeout
        self.on_event = on_event or (lambda kind, data: None)  # (kind, data) hook for UI
        # stream=True asks the server for the answer as it is written: on_event("delta", text)
        # for each piece, on_event("tick") for anything else that arrives (so a caller that
        # raises there can stop the model). A piece can turn out to be the lead-in to a tool
        # call; "tool_call" after a "delta" means: drop what was shown.
        self.stream = stream
        self.confirm = confirm            # fn(name, args) -> bool, operator's yes/no gate
        self.write_tools = set(write_tools or [])
        # Predicate: does THIS call need confirmation? Defaults to "is a write tool";
        # callers can widen it (e.g. also confirm destructive run_shell in operator mode).
        self.should_confirm = should_confirm or (lambda name, args: name in self.write_tools)
        # How the last run() ended: "final" | "empty" | "error" | "step_limit" | "no_executor".
        # The brain router escalates to Claude on anything but "final".
        self.last_outcome = None

    def _chat(self, messages, tools=None):
        tools = self.tool_schemas if tools is None else tools
        if self.api == "openai":
            return self._chat_openai(messages, tools)
        payload = {
            "model": self.model, "stream": self.stream, "tools": tools,
            "options": {"num_ctx": self.num_ctx}, "messages": messages,
        }
        if self.think is not None:
            payload["think"] = self.think
        ka = gpumode.keep_alive()          # GPU mode online: don't camp on vision's VRAM
        if ka:
            payload["keep_alive"] = ka
        t0 = time.time()
        if self.stream:
            return self._post_stream(payload, self._ollama_piece), time.time() - t0
        data = self._post(payload)
        return data.get("message", {}), time.time() - t0

    def _post(self, payload):
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            # Say what the server said ("model 'x' not found, try pulling it first"), not just 404.
            try:
                body = e.read().decode("utf-8", "replace").strip()
            except Exception:
                body = ""
            raise RuntimeError(f"{self.api} server at {self.url} answered {e.code}: {body[:300] or e.reason}") from None

    @staticmethod
    def _ollama_piece(d):
        m = d.get("message") or {}
        return m.get("content") or "", m.get("tool_calls") or [], bool(d.get("done"))

    @staticmethod
    def _openai_piece(d):
        c = (d.get("choices") or [{}])[0]
        m = c.get("delta") or c.get("message") or {}
        return m.get("content") or "", m.get("tool_calls") or [], False

    def _post_stream(self, payload, piece):
        """One reply read as it is written, put back together as a whole message. Takes
        Ollama's lines of JSON, OpenAI's `data:` events, and a server that ignores
        `stream` and answers in one go."""
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        text, calls, shown = "", {}, 0
        try:
            r = urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace").strip()
            raise RuntimeError(f"{self.api} server at {self.url} answered {e.code}: {body[:300] or e.reason}") from None
        with r:
            whole = ""
            for line in r:
                line = line.decode("utf-8", "replace").strip()
                if line.startswith("data:"):
                    line = line[5:].strip()
                if not line or line == "[DONE]" or line.startswith((":", "event:", "id:")):
                    continue
                try:
                    d = json.loads(whole + line)
                except ValueError:                      # one reply laid out over several lines
                    whole += line
                    continue
                whole = ""
                if d.get("error"):
                    e = d["error"]
                    raise RuntimeError(str(e.get("message") if isinstance(e, dict) else e)[:300])
                more, got, done = piece(d)
                for n, c in enumerate(got):             # OpenAI sends a call in pieces, by index
                    i = c.get("index", len(calls) if self.api == "ollama" else n)
                    f, have = c.get("function") or {}, calls.setdefault(i, {"function": {"name": "", "arguments": None}})
                    if c.get("id"):
                        have.update(id=c["id"], type="function")
                    have["function"]["name"] += f.get("name") or ""
                    a = f.get("arguments")
                    if isinstance(a, str):
                        have["function"]["arguments"] = (have["function"]["arguments"] or "") + a
                    elif a is not None:
                        have["function"]["arguments"] = a
                text += more
                # A tool call written as text starts like JSON: hold that back, show the rest.
                if more and not calls and text.strip() and not re.match(r"\s*(\{|```|<)", text):
                    self.on_event("delta", {"text": text[shown:]})
                    shown = len(text)
                else:
                    self.on_event("tick", {})
                if done:
                    break
            if whole:
                raise RuntimeError(f"{self.api} server at {self.url} sent something unreadable")
        msg = {"role": "assistant", "content": text}
        if calls:
            msg["tool_calls"] = [calls[i] for i in sorted(calls)]
            for c in msg["tool_calls"]:
                if c["function"]["arguments"] is None:
                    c["function"]["arguments"] = {}
        return msg

    def _chat_openai(self, messages, tools):
        """One turn on an OpenAI-style server. The loop keeps Ollama-shaped messages;
        this turns them into OpenAI ones (tool-call ids, string arguments) and back."""
        out, last_id = [], None
        for m in messages:
            m = dict(m)
            if m.get("tool_calls"):
                calls = []
                for i, c in enumerate(m["tool_calls"][:1]):           # the loop runs one call a step
                    f = c.get("function", {})
                    a = f.get("arguments", {})
                    last_id = c.get("id") or f"call_{len(out)}_{i}"
                    calls.append({"id": last_id, "type": "function", "function": {
                        "name": f.get("name"), "arguments": a if isinstance(a, str) else json.dumps(a)}})
                m["tool_calls"] = calls
            elif m.get("role") == "tool":
                m = {"role": "tool", "tool_call_id": m.get("tool_call_id") or last_id or "call_0",
                     "content": m.get("content", "")}
            out.append(m)
        payload = {"model": self.model, "stream": self.stream, "messages": out}
        if tools:
            payload["tools"] = tools
        if self.think is False:
            payload["chat_template_kwargs"] = {"enable_thinking": False}   # llama.cpp / vLLM
            payload["reasoning_effort"] = "none"
        t0 = time.time()
        if self.stream:
            return self._post_stream(payload, self._openai_piece), time.time() - t0
        data = self._post(payload)
        msg = ((data.get("choices") or [{}])[0].get("message") or {})
        res = {"role": "assistant", "content": msg.get("content") or ""}
        if msg.get("tool_calls"):
            res["tool_calls"] = msg["tool_calls"]
        return res, time.time() - t0

    def run(self, user_message):
        """Run the agent loop for one user turn. Returns the final text answer."""
        messages = [{"role": "system", "content": self.system},
                    {"role": "user", "content": user_message}]
        seen = {}   # key -> result, so repeat calls are cached, not re-run
        self.last_outcome = None
        conclude = False   # set after a repeated call: the next step gets no tools
        for step in range(self.max_iters):
            # On the last allowed step, force a text answer (no tools) so the model
            # concludes instead of spiralling through more exploratory calls.
            last = step == self.max_iters - 1
            try:
                if last:
                    messages.append({"role": "user", "content":
                                     "Stop calling tools. Give your best final answer now "
                                     "using what you've already found."})
                    msg, dt = self._chat(messages, tools=[])
                elif conclude:
                    # The model just repeated a call (small models do this before
                    # concluding): take the tools away so this step must be the answer.
                    msg, dt = self._chat(messages, tools=[])
                else:
                    msg, dt = self._chat(messages)
            except Exception as e:
                # Emit, don't just return: callers print via on_event, so a
                # bare return here exits silently -- which is how a dead local
                # brain looked like a successful empty answer.
                err = f"[Loyd error talking to the model: {type(e).__name__}: {e}]"
                self.on_event("error", {"text": err})
                self.last_outcome = "error"
                return err
            forced = last or conclude
            name, args, source = (None, None, "none") if forced else _extract_call(msg)

            if name is None:
                answer = (msg.get("content") or "").strip()
                self.on_event("final", {"text": answer, "dt": dt})
                # A conclusion forced by the last-step guard (after tool steps) is
                # the step limit in disguise; an empty answer is no answer. After a
                # repeat, a real text answer is final, but a reply that is still a
                # tool call (written as text) means the model is stuck: not final,
                # so the brain router escalates.
                stuck = conclude and not last and _extract_call(msg)[0] is not None
                self.last_outcome = ("step_limit" if (last and step > 0) or stuck
                                     else "empty" if not answer else "final")
                return answer

            self.on_event("tool_call", {"name": name, "args": args, "source": source, "dt": dt})
            if not self.execute:
                self.last_outcome = "no_executor"
                return "[Loyd has no tool executor configured]"

            if self.confirm and self.should_confirm(name, args) and not self.confirm(name, args):
                repeat = False
                result = ("Operator DECLINED this action — do not retry it. "
                          "Continue without it, or give your final answer.")
                self.on_event("tool_declined", {"name": name, "args": args})
            else:
                key = _call_key(name, args)
                repeat = key in seen
                result = seen[key] if repeat else self.execute(name, args)
                seen[key] = result
                self.on_event("tool_result", {"name": name, "result": result, "repeat": repeat})

            # Record the model's action + the observation, then continue the loop.
            messages.append({"role": "assistant",
                             "content": msg.get("content", "") or "",
                             **({"tool_calls": msg["tool_calls"]} if source == "native" else {})})
            obs = _for_model(name, args, result, self.num_ctx)
            if repeat:
                conclude = True
                obs += ("\n\n[You have ALREADY run this call — do not call it again. "
                        "Use the results you now have and give your final answer.]")
            if source == "native":
                messages.append({"role": "tool", "name": name, "content": obs})
            else:
                messages.append({"role": "user",
                                 "content": f"Observation from {name}:\n{obs}\n\n"
                                            f"Answer now if you can, or call a DIFFERENT tool."})
        self.last_outcome = "step_limit"
        return "[Loyd hit the step limit without finishing — try narrowing the request]"
