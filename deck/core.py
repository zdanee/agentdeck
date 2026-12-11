"""paths, the tmux wrapper and the tab registry.

layout:
  ~/claude                      home base (DECK_HOME): every project lives below it
  ~/claude/.deck/               harness state
    tabs.json                   tab id -> {cwd, session, title, case}  (kept by the daemon)
    tabs/<id>/out/              context outputs of one tab (index.jsonl + files)
  ~/claude/agentdeck            this code

tmux: its own server (-L deck) run by systemd (deck.service). Session "main" owns the
windows; every attached client gets its own grouped session, so the desktop and the
browser can look at different tabs. A tab = one window: agent | viewer / scratch shell.
"""
import json, os, secrets, shlex, subprocess, time

HOME = os.path.expanduser(os.environ.get("DECK_HOME", "~/claude"))
STATE = os.path.join(HOME, ".deck")
CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONF = os.path.join(CODE, "conf", "tmux.conf")
SOCKET = "deck"
MAIN = "main"
DECK = os.path.join(CODE, "bin", "deck")
os.environ.setdefault("DECK_BIN", DECK)        # tmux.conf runs "$DECK_BIN ..."
# where the deck differs per machine (all optional; Dr w(AI)tson sets them in /etc/drwatson/deck.env)
SHELL = os.environ.get("DECK_SHELL", "fish")                 # the shell pane / around the agent
LAUNCHER = os.environ.get("DECK_LAUNCHER", "")               # "LAUNCHER KIND CMD..." starts agents
SYSTEMCTL = ["systemctl"] if os.environ.get("DECK_SYSTEMD") == "system" else ["systemctl", "--user"]
HOME_HOOK = os.environ.get("DECK_HOME_HOOK", "")             # run once the home tab exists


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def load(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".new"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


# --- tmux ---------------------------------------------------------------------

def tmux(*args, check=False):
    r = subprocess.run(["tmux", "-L", SOCKET, "-f", CONF, *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"tmux {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.rstrip("\n")


def running():
    return subprocess.run(["tmux", "-L", SOCKET, "has-session", "-t", MAIN],
                          capture_output=True).returncode == 0


def server_up():
    return subprocess.run(["tmux", "-L", SOCKET, "list-sessions"], capture_output=True).returncode == 0


def fmt_rows(cmd, fields, *args):
    """run a tmux list-* command, return a list of dicts"""
    sep = "~^~"     # printable: tmux before 3.6 prints control characters escaped
    out = tmux(cmd, *args, "-F", sep.join("#{%s}" % f for f in fields))
    return [dict(zip(fields, l.split(sep))) for l in out.splitlines() if l]


def windows():
    """every deck window once, wherever it is: in main, or popped out into its own session
    (session = "main" or "pop-<tab>"); main's windows first, in tab order"""
    rows = fmt_rows("list-windows", ["window_id", "window_index", "window_name", "@deck_id", "@state",
                                     "@title", "@restart", "@case", "pane_current_path", "session_name", "@color"], "-a")
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: (r["session_name"] != MAIN, not r["session_name"].startswith("pop-"),
                                         int(r["window_index"] or 0))):
        if r["window_id"] in seen or not (r["session_name"] == MAIN or r["session_name"].startswith("pop-")):
            continue
        seen.add(r["window_id"])
        r["popped"] = r["session_name"].startswith("pop-")
        out.append(r)
    return out


def panes(target=None):
    args = ["-t", target] if target else ["-a"]
    return fmt_rows("list-panes", ["pane_id", "pane_index", "pane_pid", "pane_title", "window_id",
                                   "@deck_id", "pane_current_path", "pane_dead"], *args)


def window_of(tab):
    for w in windows():
        if w["@deck_id"] == tab:
            return w["window_id"]
    return None


def pane_by_role(tab, role):
    """role: agent / viewer / shell (stored as the pane option @role)"""
    wid = window_of(tab)
    if not wid:
        return None
    for p in fmt_rows("list-panes", ["pane_id", "@role"], "-t", wid):
        if p["@role"] == role:
            return p["pane_id"]
    return None


def current_tab():
    """the tab this process runs in (env first, then the tmux pane)"""
    if os.environ.get("DECK_TAB"):
        return os.environ["DECK_TAB"]
    pane = os.environ.get("TMUX_PANE")
    if pane and "/deck," in os.environ.get("TMUX", ""):
        return tmux("display", "-p", "-t", pane, "#{@deck_id}") or None
    return None


# --- tabs ---------------------------------------------------------------------

def registry():
    return load(os.path.join(STATE, "tabs.json"), {})


def save_registry(reg):
    save(os.path.join(STATE, "tabs.json"), reg)


class registry_lock:
    """with registry_lock() as reg: ... (read-modify-write under a file lock)"""
    def __enter__(self):
        import fcntl
        os.makedirs(STATE, exist_ok=True)
        self.f = open(os.path.join(STATE, "tabs.lock"), "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        self.reg = registry()
        return self.reg

    def __exit__(self, *exc):
        if exc[0] is None:
            save_registry(self.reg)
        self.f.close()


def tab_dir(tab):
    return os.path.join(STATE, "tabs", tab)


def new_id():
    return secrets.token_hex(3)


PROMPT = ("You run inside an Agent Deck tab (DECK_TAB is set). Next to this conversation the user sees a "
          "context pane: put files, images, 3D models and notes there with `deck show FILE` / `deck note TEXT`, "
          "and run commands visibly in the tab's shell pane with `deck term CMD`. A question that can wait (the user "
          "may be in another tab) goes to the notification center with `deck ask \"QUESTION\" -o OPTION ...`; the answer "
          "comes back later as a message starting with [deck]. Work is tracked in cases "
          "(`deck case`): log decisions and findings there (see the deck skill).")


def resumable(cwd, session):
    """a session can be resumed only when its transcript exists (a session that never got a
    message has none)"""
    if not session:
        return False
    from . import claude
    f = os.path.join(claude.project_dir(cwd), f"{session}.jsonl")
    return os.path.exists(f) and os.path.getsize(f) > 200


AGENTS = {"claude": "Claude Code", "opencode": "OpenCode (free cloud model)",
          "local": "OpenCode + local model (offline)"}
LOCAL_MODEL = os.environ.get("DECK_LOCAL_MODEL", "ollama/qwen3:4b")
OPENCODE_CONF = os.path.join(CODE, "conf", "opencode.json")


def opencode_bin():
    import shutil
    return shutil.which("opencode") or os.path.expanduser("~/.opencode/bin/opencode")


def rendered(name):
    """conf/NAME with @DECK@ / @CODE@ filled in, written to the state folder"""
    src = open(os.path.join(CODE, "conf", name)).read().replace("@DECK@", DECK).replace("@CODE@", CODE)
    dst = os.path.join(STATE, name)
    try:
        if open(dst).read() == src:
            return dst
    except OSError:
        pass
    os.makedirs(STATE, exist_ok=True)
    with open(dst + ".tmp", "w") as f:
        f.write(src)
    os.replace(dst + ".tmp", dst)
    return dst


def agent_cmd(resume=None, extra=None, agent="claude", remote=None):
    cmd = _agent_cmd(resume, extra, agent, remote)
    return f"{LAUNCHER} {agent} {cmd}" if LAUNCHER else cmd


def _agent_cmd(resume=None, extra=None, agent="claude", remote=None):
    if agent in ("opencode", "local"):
        cmd = f"env OPENCODE_CONFIG={shlex.quote(rendered('opencode.json'))} {shlex.quote(opencode_bin())}"
        if agent == "local":
            cmd += f" -m {shlex.quote(LOCAL_MODEL)}"
        if resume:
            cmd += " -c"      # OpenCode: continue the folder's last session
        return cmd
    cmd = "claude" + (f" --resume {shlex.quote(resume)}" if resume else "")
    cmd += " --append-system-prompt " + shlex.quote(PROMPT)
    cmd += " --settings " + shlex.quote(rendered("claude-settings.json"))
    if remote:     # Remote Control: the session also shows in claude.ai/code and the Claude app
        cmd += " --remote-control " + shlex.quote(remote[:60])
    if extra:
        cmd += " " + " ".join(shlex.quote(a) for a in extra)
    return cmd


# --- tab accent colours (amber stays reserved for "waiting for you") ---------------
PALETTE = ["#e06c75", "#c678dd", "#61afef", "#56b6c2", "#98c379", "#ff79c6", "#8be9fd", "#bd93f9",
           "#50fa7b", "#f78c6c", "#82aaff", "#c3e88d", "#ff5370", "#a0d8b3", "#f07178", "#7fdbca"]


def _hue(c):
    import colorsys
    return colorsys.rgb_to_hsv(*(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)))[0]


def pick_color(exclude=()):
    """a random palette colour whose hue is far from the tabs' colours already in use"""
    import random
    used = set(exclude) | ({r["@color"] for r in fmt_rows("list-windows", ["@color"], "-a")} - {""}
                           if running() else set())
    free = [c for c in PALETTE if c not in used] or PALETTE
    if not used:
        return random.choice(free)
    dist = lambda c: min(min(abs(_hue(c) - _hue(u)), 1 - abs(_hue(c) - _hue(u))) for u in used)
    best = sorted(free, key=dist, reverse=True)[:3]
    return random.choice(best)


def apply_color(wid, color):
    """the tab's accent: its bar entry, its pane borders (and the web and overview read @color)"""
    tmux("set", "-w", "-t", wid, "@color", color)
    tmux("set", "-w", "-t", wid, "pane-active-border-style", f"fg={color}")


def open_tab(cwd, resume=None, title=None, tab=None, case=None, select=True, extra=None, agent="claude"):
    """create a tab: agent pane (claude) | viewer over a scratch shell"""
    cwd = os.path.abspath(os.path.expanduser(cwd))
    tab = tab or new_id()
    os.makedirs(os.path.join(tab_dir(tab), "out"), exist_ok=True)
    env = ["-e", f"DECK_TAB={tab}", "-e", f"DECK_HOME={HOME}"]
    # the agent pane: claude, then a shell when it exits (the tab stays)
    kind = agent if agent in AGENTS else "claude"
    if resume and kind == "claude" and not resumable(cwd, resume):
        resume = None
    prev = registry().get(tab, {})
    remote = (title or prev.get("title") or os.path.basename(cwd)) if prev.get("remote") and kind == "claude" else None
    agent = f"{DECK} pane-agent {shlex.quote(agent_cmd(resume, extra, kind, remote))}"
    name = (title or os.path.basename(cwd))[:24]
    wid = tmux("new-window", "-d", "-P", "-F", "#{window_id}", "-t", f"{MAIN}:",
               "-n", name, "-c", cwd, *env, agent, check=True)
    tmux("set", "-w", "-t", wid, "@deck_id", tab)
    tmux("set", "-w", "-t", wid, "@title", title or os.path.basename(cwd))
    tmux("set", "-w", "-t", wid, "@state", "starting")
    tmux("set", "-w", "-t", wid, "@agent", kind)
    if remote:
        tmux("set", "-w", "-t", wid, "@remote", "1")
    color = registry().get(tab, {}).get("color") or pick_color()
    apply_color(wid, color)
    if case:
        from . import cases
        cp, cid = cases.parse_ref(case)
        c = cases.get(cp, cid) if cp else None
        if c:
            tmux("set", "-w", "-t", wid, "@case", c["title"])
    agent_pane = tmux("display", "-p", "-t", wid, "#{pane_id}")
    tmux("set", "-p", "-t", agent_pane, "@role", "agent")
    tmux("select-pane", "-t", agent_pane, "-T", "agent")
    viewer = tmux("split-window", "-h", "-d", "-P", "-F", "#{pane_id}", "-l", "38%", "-t", agent_pane,
                  "-c", cwd, *env, f"{DECK} viewer", check=True)
    tmux("set", "-p", "-t", viewer, "@role", "viewer")
    tmux("select-pane", "-t", viewer, "-T", "context")
    shell = tmux("split-window", "-v", "-d", "-P", "-F", "#{pane_id}", "-l", "30%", "-t", viewer,
                 "-c", cwd, *env, SHELL, check=True)
    tmux("set", "-p", "-t", shell, "@role", "shell")
    tmux("select-pane", "-t", shell, "-T", "shell")
    tmux("select-pane", "-t", agent_pane)
    with registry_lock() as reg:
        reg[tab] = {"cwd": cwd, "session": resume, "title": title, "case": case, "opened": now(), "color": color, "agent": kind, "remote": bool(remote),
                    "server": tmux("display", "-p", "#{pid}")}
    if select:
        tmux("select-window", "-t", wid)
    return tab


def ensure_main():
    """the main session with its home tab (window 0)"""
    if running():
        return
    if not server_up():
        # normally systemd starts the server; fall back to a plain one
        subprocess.run([*SYSTEMCTL, "start", "deck.service"], capture_output=True)
        for _ in range(20):
            if server_up():
                break
            time.sleep(0.1)
    # a roomy start size: the home hook lays out its panes before any client is attached
    tmux("new-session", "-d", "-s", MAIN, "-n", "home", "-x", "200", "-y", "50", "-c", HOME, "-e", f"DECK_HOME={HOME}",
         f"{DECK} home", check=True)
    tmux("set", "-w", "-t", f"{MAIN}:0", "@deck_id", "home")
    tmux("set", "-w", "-t", f"{MAIN}:0", "@title", "home")
    if HOME_HOOK:      # e.g. Dr w(AI)tson: its setup panel + a shell next to the desk
        subprocess.run([HOME_HOOK, tmux("display", "-p", "-t", f"{MAIN}:0", "#{window_id}")],
                       env={**os.environ, "DECK_HOME": HOME})


# --- pop out / push back (one tab in its own terminal window) ----------------------

def pop_session(tab):
    return f"pop-{tab}"


def pop_out(tab, terminal=True):
    """move the tab's window out of main into its own session and open a terminal window on it"""
    wid = window_of(tab)
    if not wid or tab == "home":
        raise ValueError("no such tab")
    sess = pop_session(tab)
    if subprocess.run(["tmux", "-L", SOCKET, "has-session", "-t", f"={sess}"], capture_output=True).returncode:
        tmux("new-session", "-d", "-s", sess, "-n", "placeholder", check=True)
        tmux("move-window", "-d", "-s", wid, "-t", f"{sess}:", check=True)
        tmux("kill-window", "-t", f"={sess}:placeholder")
    tmux("set", "-t", sess, "@popped", "1")
    if terminal:
        open_terminal(["tmux", "-L", SOCKET, "-f", CONF, "attach", "-t", f"={sess}"])
    return sess


def push_back(tab):
    """move a popped tab back into main and close its window"""
    sess = pop_session(tab)
    wid = window_of(tab)
    if wid and tmux("display", "-p", "-t", wid, "#{session_name}") == sess:
        tmux("move-window", "-d", "-s", wid, "-t", f"{MAIN}:", check=True)
    tmux("kill-session", "-t", f"={sess}")


def open_terminal(cmd):
    """a new terminal window (Konsole when there is one)"""
    import shutil
    term = shutil.which("konsole")
    args = [term, "-e", *cmd] if term else ["xdg-terminal-exec", *cmd]
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


# --- switching tabs from inside a deck UI (home desk, overview popup) -----------------

GOTO = os.path.join(STATE, "run", "web-goto.json")


def goto(wid, from_window=None):
    """show window wid to the user who clicked. A plain select-window would hit whatever
    session tmux used last - in the browser that is the hidden session behind the home view,
    which then shows the tab instead of home. So: take the most recently active client that is
    looking at from_window (else any); a terminal client is switched, a browser view is asked
    (through /api/state) to select the tab in the page."""
    rows = fmt_rows("list-clients", ["client_activity", "client_name", "session_name", "window_id"])
    pool = [r for r in rows if from_window and r["window_id"] == from_window] or rows
    if not pool:
        tmux("select-window", "-t", wid)
        return
    c = max(pool, key=lambda r: int(r["client_activity"] or 0))
    if c["session_name"].startswith("web-"):
        os.makedirs(os.path.dirname(GOTO), exist_ok=True)
        save(GOTO, {"wid": wid, "t": time.time()})
        return
    if tmux("display", "-p", "-t", wid, "#{session_name}").startswith("pop-"):
        tmux("switch-client", "-c", c["client_name"], "-t", wid)
        return
    tmux("select-window", "-t", f"{c['session_name']}:{wid}")


# --- the context pane is parked while only browsers watch a tab ----------------------

PARK = "parked"


def parked_viewer(tab):
    """pane id of the tab's context pane while it is parked (else None)"""
    for r in fmt_rows("list-panes", ["pane_id", "@park_of", "session_name"], "-a"):
        if r["@park_of"] == tab and r["session_name"] == PARK:
            return r["pane_id"]
    return None


def park_viewer(tab):
    """move the context pane out of the tab (the browser has its own context panel)"""
    v = pane_by_role(tab, "viewer")
    if not v:
        return
    if subprocess.run(["tmux", "-L", SOCKET, "has-session", "-t", f"={PARK}"], capture_output=True).returncode:
        tmux("new-session", "-d", "-s", PARK, "-n", "keep", "sleep", "infinity")
    tmux("set", "-p", "-t", v, "@park_of", tab)
    tmux("break-pane", "-d", "-s", v, "-t", f"{PARK}:")


def unpark_viewer(tab):
    """put the context pane back above the shell pane, as it was"""
    v = parked_viewer(tab)
    sh = pane_by_role(tab, "shell")
    if not v or not sh:
        return
    tmux("join-pane", "-d", "-v", "-b", "-l", "70%", "-s", v, "-t", sh)
    tmux("set", "-p", "-u", "-t", v, "@park_of")
