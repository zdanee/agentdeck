"""the deck's settings: ~/.config/agentdeck/config.json (written by `deck setup`)

  home          the home base: projects live below it, the deck's state in <home>/.deck
  projects      more project folders, anywhere (shown on the home tab next to those under home)
  shell         shell of the shell pane and around the agent ("" = your login shell)
  view          what `deck` / the menu entry opens: "terminal" or "web"
  panes         {"context": bool, "shell": bool}: the panes a new tab gets next to the agent
                (a hidden context pane still opens when an agent shows something)
  endpoints     OpenAI-compatible model servers, local or on the network (Ollama, llama.cpp,
                vLLM, LM Studio...): [{"name", "url", "key", "models": [..], "context": int}]
  local_model   "<endpoint>/<model>" for the "own model" agent (OpenCode on that model)
  autopilot     {"overseer": "claude" | "endpoint" | "opencode" | "command",
                 "model": "<endpoint>/<model>" (endpoint / opencode), "command": "..." (command)}
                the overseer decides an autopilot tab's gray-zone steps; anything it is unsure
                about still goes to you

Environment variables (DECK_HOME, DECK_SHELL, DECK_LOCAL_MODEL) override the file."""
import copy, json, os, re

PATH = os.path.join(os.path.expanduser(os.environ.get("XDG_CONFIG_HOME", "~/.config")), "agentdeck", "config.json")

DEFAULTS = {
    "home": "~/claude",
    "projects": [],
    "shell": "",
    "view": "terminal",
    "panes": {"context": True, "shell": True},
    "endpoints": [],
    "local_model": "",
    "autopilot": {"overseer": "claude", "model": "", "command": ""},
}
OVERSEERS = {"claude": "Claude (a fresh one-shot session, small model)",
             "endpoint": "your own model (an endpoint below)",
             "opencode": "OpenCode (free cloud model)",
             "command": "a command of your own (gets the question on stdin, prints JSON)"}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load():
    try:
        with open(PATH) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    return _merge(DEFAULTS, data)


def save(cfg):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + ".new"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    os.chmod(tmp, 0o600)            # endpoint keys may be in it
    os.replace(tmp, PATH)


def exists():
    return os.path.exists(PATH)


def slug(name):
    return re.sub(r"[^a-z0-9_-]+", "-", (name or "model").lower()).strip("-") or "model"


def endpoint(cfg, name):
    for e in cfg.get("endpoints", []):
        if slug(e.get("name")) == slug(name):
            return e
    return None


def split_model(ref):
    """'server/qwen3:32b' -> ('server', 'qwen3:32b')"""
    ep, _, model = (ref or "").partition("/")
    return ep, model


def opencode_providers(cfg):
    """the endpoints as OpenCode providers (openai-compatible)"""
    out = {}
    for e in cfg.get("endpoints", []):
        opts = {"baseURL": e["url"].rstrip("/")}
        if e.get("key"):
            opts["apiKey"] = e["key"]
        out[slug(e["name"])] = {
            "npm": "@ai-sdk/openai-compatible", "name": e["name"], "options": opts,
            "models": {m: {"name": m, "tool_call": True, "reasoning": True,
                           "limit": {"context": int(e.get("context") or 16384), "output": 4096}}
                       for m in e.get("models", [])}}
    return out


def login_shell():
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_shell or "bash"
    except (KeyError, ImportError):
        return os.environ.get("SHELL", "bash")


def list_models(url, key="", timeout=4):
    """model ids an OpenAI-compatible server offers (GET <url>/models); raises OSError/ValueError"""
    import urllib.request
    req = urllib.request.Request(url.rstrip("/") + "/models",
                                 headers={"Authorization": f"Bearer {key}"} if key else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    return sorted(m["id"] for m in data.get("data", []) if m.get("id"))


def chat(ref, system, user, cfg=None, timeout=60, max_tokens=300):
    """one answer from '<endpoint>/<model>' (chat/completions); raises on errors"""
    import urllib.request
    cfg = cfg or load()
    name, model = split_model(ref)
    e = endpoint(cfg, name)
    if not e or not model:
        raise ValueError(f"no endpoint for {ref!r}")
    body = {"model": model, "max_tokens": max_tokens, "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    headers = {"Content-Type": "application/json"}
    if e.get("key"):
        headers["Authorization"] = f"Bearer {e['key']}"
    req = urllib.request.Request(e["url"].rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        msg = json.load(r)["choices"][0]["message"]
    text = msg.get("content") or ""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
