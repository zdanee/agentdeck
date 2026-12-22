"""deck: a tmux harness for many Claude Code sessions.

  deck                      open the deck: the terminal (attach) or the web page, as set up
  deck attach / deck open   the deck in this terminal / in a new terminal window or the browser
  deck setup                the setup wizard: Claude login, import, agents, settings
  deck settings             the same, opened at the settings (home: Settings); uninstall is there too
  deck uninstall            remove Agent Deck (asks first; the sessions stay resumable)
  deck import FILE.md       projects and sessions from a Markdown list (deck import --template)
  deck install-units        (re)write the systemd user units for this checkout
  deck new [DIR] [--resume ID] [--title T]   new tab with claude in DIR
  deck remote on|off [TAB]  Claude Remote Control for the tab (claude.ai/code, Claude app)
  deck peer [--local] "PROMPT"  a second opinion from OpenCode (cloud, or --local: offline model)
  deck new [DIR] [--agent claude|opencode|local]
  deck adopt SESSION_ID      move a session running elsewhere into a tab (waits until it ends)
  deck ls                   tabs and their state
  deck restore              reopen the tabs that were open before a reboot / server restart
  deck import [N]           open the sessions of a cc-session snapshot (Konsole) as tabs
  deck ask "QUESTION" [-o OPT]...   (agents) leave a question in the notification center
  deck notifications        the latest questions and answers
  deck autopilot on|off|log [TAB]   an overseer approves routine steps, asks you for the rest
  deck pop [TAB] / back [TAB]   a tab in its own terminal window (gone from the main bar) / back
  deck overview             all tabs at a glance; answer waiting ones (F4, [▦] on the bar)
  deck usage                5-hour / weekly limits, pace, and each session's share
  deck case ...              cases of the project (deck case help)
  deck access [TAB]         who may read/edit what, for a tab (interactive; [access] on the bar)
  deck web [--open]         the web interface (prints the link with its token)
  deck stop                 stop the deck server (asks; every agent in it stops)

for the agent (inside a tab):
  deck show FILE [--title T]   put a file in the context pane (text, markdown, code, image, 3D)
  deck note [TEXT | -]         put a markdown note there (- = stdin)
  deck term CMD...             run a command in the tab's shell pane, visibly
"""
import glob, json, os, re, shlex, subprocess, sys, time

from . import claude, core, outputs

DOT = {"busy": "●", "waiting": "◐", "idle": "○", "none": "✕", "starting": "…"}


def die(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


def select_for(client, wid):
    """show a window in the client that asked (each client has its own grouped session)"""
    if client:
        sess = core.tmux("display", "-p", "-c", client, "#{client_session}")
        if sess:
            core.tmux("select-window", "-t", f"{sess}:{wid}")
            return
    core.tmux("select-window", "-t", wid)


def attach():
    core.ensure_main()
    if os.environ.get("TMUX") and "/deck," in os.environ["TMUX"]:
        die("already inside the deck")
    name = f"view-{os.getpid()}"
    os.execvp("tmux", ["tmux", "-L", core.SOCKET, "-f", core.CONF, "new-session", "-t", core.MAIN, "-s", name,
                       ";", "set", "destroy-unattached", "on"])


def cmd_new(a):
    cwd, resume, title, client, agent = os.getcwd(), None, None, None, "claude"
    i = 0
    while i < len(a):
        if a[i] == "--agent":
            agent = a[i + 1]; i += 2
            if agent not in core.AGENTS:
                die(f"agents: {', '.join(core.AGENTS)}")
        elif a[i] == "--resume":
            resume = a[i + 1]; i += 2
        elif a[i] == "--title":
            title = a[i + 1]; i += 2
        elif a[i] == "--client":
            client = a[i + 1]; i += 2
        else:
            cwd = a[i]; i += 1
    core.ensure_main()
    if cwd == core.HOME or not os.path.isdir(cwd):
        cwd = cwd if os.path.isdir(cwd) else core.HOME
    if agent != "claude" and not title:
        title = f"{os.path.basename(cwd)} · {'OpenCode' if agent == 'opencode' else 'local model'}"
    tab = core.open_tab(cwd, resume=resume, title=title, select=not client, agent=agent)
    if client:
        select_for(client, core.window_of(tab))
    print(tab)


def cmd_ls():
    if not core.running():
        die("the deck is not running")
    reg = core.registry()
    for w in core.windows():
        if w["@deck_id"] in ("", "home"):
            continue
        r = reg.get(w["@deck_id"], {})
        print(f"{DOT.get(w['@state'] or 'none', '?')} {w['window_index']:>2} {w['@deck_id']}  "
              f"{w['@title'][:40]:40} {r.get('session') or '-':36}  {r.get('cwd', '')}")


def server_pid():
    return core.tmux("display", "-p", "#{pid}")


def restore_snapshot():
    """tabs from the registry that belonged to an earlier server: reopen them"""
    core.ensure_main()
    spid = server_pid()
    live = {d["sessionId"] for d in claude.live_sessions().values()}
    open_ids = {w["@deck_id"] for w in core.windows()}
    n = 0
    reg = core.registry()
    for tab, r in sorted(reg.items(), key=lambda kv: kv[1].get("opened", "")):
        if r.get("server") == spid or tab in open_ids or r.get("closed"):
            continue
        if r.get("session") in live:
            continue        # running somewhere else (a Konsole tab?)
        kind = r.get("agent", "claude")
        core.open_tab(r["cwd"], resume=r.get("session") if kind == "claude" else "continue", title=r.get("title"),
                      tab=tab, case=r.get("case"), select=False, agent=kind)
        n += 1
    return n


def cmd_import(a):
    """projects + sessions from a Markdown list, or the sessions of a cc-session snapshot"""
    if a and a[0] == "--template":
        from . import importmd
        text = importmd.template()
        if len(a) > 1:
            with open(a[1], "w") as f:
                f.write(text)
            print(f"written: {a[1]} - edit it, then: deck import {a[1]}")
        else:
            print(text, end="")
        return
    if a and (a[0].endswith(".md") or os.path.isfile(a[0])):
        from . import importmd
        parsed = importmd.parse(open(a[0]).read())
        for line in parsed["skipped"]:
            print(f"  skipped: {line}")
        print(importmd.apply(parsed))
        return
    cmd_import_snapshot(a)


def cmd_import_snapshot(a):
    """sessions from a cc-session snapshot (the Konsole way) as tabs"""
    snapdir = os.path.expanduser("~/.local/state/cc-session")
    boot = open("/proc/sys/kernel/random/boot_id").read().strip()
    last = {}
    for f in sorted(os.listdir(snapdir)) if os.path.isdir(snapdir) else []:
        d = core.load(os.path.join(snapdir, f))
        if d:
            last[d["boot"]] = (os.path.getmtime(os.path.join(snapdir, f)), d)
    snaps = [d for _, d in sorted(last.values(), key=lambda x: x[0], reverse=True)]
    if not snaps:
        die("no cc-session snapshot")
    n = int(a[0]) if a else 0      # 0 = the current boot's newest, 1 = previous boot, ...
    snap = snaps[min(n, len(snaps) - 1)]
    core.ensure_main()
    live = {d["sessionId"] for d in claude.live_sessions().values()}
    opened = 0
    for s in snap["sessions"]:
        if s["sessionId"] in live:
            print(f"  skip (running elsewhere): {s.get('name')}")
            continue
        core.open_tab(s["cwd"], resume=s["sessionId"], title=s.get("name"), select=False)
        opened += 1
    print(f"opened {opened} tab(s) from the snapshot of {snap['saved']}")


def cmd_open():
    """the menu entry: the web page, or the deck in a new terminal window"""
    if core.CFG.get("view") == "web":
        return cmd_web(["--open"])
    if not core.open_terminal([core.DECK, "attach"]):
        die("no terminal program found; run `deck` in a terminal")


def cmd_install_units(a):
    """render systemd/*.service for this checkout into ~/.config/systemd/user and enable them"""
    import shutil
    if not shutil.which("systemctl"):
        die("no systemd here: the deck starts its tmux server itself when you run deck")
    tmux_bin = shutil.which("tmux") or "/usr/bin/tmux"
    dst = os.path.expanduser("~/.config/systemd/user")
    os.makedirs(dst, exist_ok=True)
    for f in sorted(glob.glob(os.path.join(core.CODE, "systemd", "*.service"))):
        text = open(f).read().replace("@CODE@", core.CODE).replace("@TMUX@", tmux_bin)
        out = os.path.join(dst, os.path.basename(f))
        if os.path.islink(out):
            os.unlink(out)
        with open(out + ".new", "w") as fh:
            fh.write(text)
        os.replace(out + ".new", out)
        print(f"  {out}")
    subprocess.run(["systemctl", "--user", "daemon-reload"])
    subprocess.run(["systemctl", "--user", "enable", "deck.service", "deck-daemon.service"], capture_output=True)
    if "--start" in a:
        subprocess.run(["systemctl", "--user", "start", "deck.service"])
    print("units installed (deck.service starts with your login; deck-web.service when you use the web page)")


def cmd_close_ask(a):
    wid, client = a[0], a[1] if len(a) > 1 else None
    tab = core.tmux("display", "-p", "-t", wid, "#{@deck_id}")
    title = core.tmux("display", "-p", "-t", wid, "#{@title}")
    if tab == "home":
        core.tmux("display-message", *(["-c", client] if client else []), "the home tab stays")
        return
    args = ["-c", client] if client else []
    core.tmux("confirm-before", *(["-t", client] if client else []), "-p",
              f"close '{title[:30]}'? its agent stops, the session can be resumed later (y/n)",
              f"run -b '{core.DECK} close {wid}'")


def cmd_close(a):
    wid = a[0]
    tab = core.tmux("display", "-p", "-t", wid, "#{@deck_id}")
    with core.registry_lock() as reg:
        if tab in reg:
            reg[tab]["closed"] = core.now()
    core.tmux("kill-window", "-t", wid)


def tab_or_die():
    tab = core.current_tab()
    if not tab or tab == "home":
        die("not inside a deck tab (DECK_TAB is not set)")
    return tab


def cmd_show(a):
    tab = tab_or_die()
    title = None
    if "--title" in a:
        i = a.index("--title"); title = a[i + 1]; del a[i:i + 2]
    if not a:
        die("deck show FILE [--title T]")
    for f in a:
        if not os.path.isfile(f):
            die(f"no such file: {f}")
        it = outputs.add(tab, src=f, title=title)

        print(f"shown: {it['title']} ({it['kind']})")


def cmd_note(a):
    tab = tab_or_die()
    text = sys.stdin.read() if (not a or a == ["-"]) else " ".join(a)
    it = outputs.add(tab, text=text, kind="markdown")
    print(f"noted: {it['title']}")


def cmd_term(a):
    tab = tab_or_die()
    if not a:
        die("deck term CMD...")
    pane = core.pane_by_role(tab, "shell")
    if not pane:
        die("this tab has no shell pane")
    cmd = a[0] if len(a) == 1 else " ".join(shlex.quote(x) for x in a)
    core.tmux("send-keys", "-t", pane, "-l", cmd)
    core.tmux("send-keys", "-t", pane, "Enter")
    print(f"running in the shell pane: {cmd}")


def cmd_web_attach(a):
    """ttyd runs this per browser view: its own grouped session, showing one tab"""
    import re
    target = a[0] if a and re.fullmatch(r"@\d+", a[0]) else None
    core.ensure_main()
    name = f"web-{os.getpid()}"
    group = core.MAIN
    if target:   # a popped-out tab lives in its own session: join that one
        s = core.tmux("display", "-p", "-t", target, "#{session_name}")
        if s.startswith("pop-"):
            group = s
    cmd = ["tmux", "-L", core.SOCKET, "-f", core.CONF, "new-session", "-t", group, "-s", name,
           ";", "set", "destroy-unattached", "on", ";", "set", "status", "off"]
    if target:
        cmd += [";", "select-window", "-t", f"{name}:{target}"]
    os.execvp("tmux", cmd)


def cmd_web(a):
    from . import web
    if a and a[0] == "serve":
        return web.main()
    core.start_service("deck-web.service", ["web", "serve"])
    print(web.url())
    if "--open" in a:
        subprocess.Popen(["xdg-open", web.url()], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


CASE_HELP = """deck case                          the tab's case: goal, status, recent timeline
deck case new TITLE [--goal G] [--private]   open a case in this project and link it to the tab
deck case open ID                  link an existing case of this project to the tab
deck case log KIND TEXT            KIND: finding | decision | action | note
deck case note TEXT                append to the case's notes.md
deck case status STATUS [--outcome TEXT]     open | paused | solved | abandoned
deck case private on|off           private: out of git and out of the knowledge base
deck case list                     cases of this project
deck case search WORDS             past cases across ~/claude (not private ones)
deck case detach                   unlink the tab from its case"""


def _opt(a, name, default=None):
    if name in a:
        i = a.index(name)
        v = a[i + 1] if i + 1 < len(a) else ""
        del a[i:i + 2]
        return v
    return default


def cmd_case(a):
    from . import cases
    if a and a[0] == "ui":
        from . import case_tui
        return case_tui.main(a[1] if len(a) > 1 else None)
    tab = core.current_tab()
    reg = core.registry().get(tab or "", {})
    project = reg.get("cwd") or os.getcwd()
    session = reg.get("session")
    p, cid = cases.of_tab(tab) if tab else (None, None)
    sub = a[0] if a else "show"
    rest = a[1:]
    if sub in ("-h", "--help", "help"):
        print(CASE_HELP)
    elif sub == "show":
        if not cid:
            print("no case linked to this tab.  deck case new TITLE --goal TEXT  |  deck case list")
        else:
            print(cases.brief(p, cid))
    elif sub == "new":
        goal = _opt(rest, "--goal", "")
        private = "--private" in rest
        rest = [x for x in rest if x != "--private"]
        if not rest:
            die("deck case new TITLE [--goal G] [--private]")
        c = cases.create(project, " ".join(rest), goal, private, session)
        if tab and tab != "home":
            cases.attach(tab, project, c["id"])
        print(f"case {c['id']} opened in {project}" + (" and linked to this tab" if tab else ""))
    elif sub == "open":
        if not rest or not cases.get(project, rest[0]):
            die("no such case in this project (deck case list)")
        if not tab or tab == "home":
            die("not inside a deck tab")
        cases.attach(tab, project, rest[0])
        print(cases.brief(project, rest[0]))
    elif sub == "detach":
        if tab:
            cases.attach(tab, None, None)
        print("unlinked")
    elif sub in ("log", "note", "status", "private"):
        if not cid:
            die("no case linked to this tab (deck case new / deck case open)")
        if sub == "log":
            if len(rest) < 2:
                die("deck case log finding|decision|action|note TEXT")
            e = cases.log(p, cid, rest[0], " ".join(rest[1:]), session)
            print(f"logged {e['kind']}")
        elif sub == "note":
            cases.append_notes(p, cid, " ".join(rest) if rest and rest != ["-"] else sys.stdin.read())
            print("noted")
        elif sub == "status":
            outcome = _opt(rest, "--outcome")
            if not rest:
                die("deck case status open|paused|solved|abandoned [--outcome TEXT]")
            cases.set_status(p, cid, rest[0], outcome, session)
            print(f"status: {rest[0]}")
        else:
            cases.set_private(p, cid, (rest or ["on"])[0] in ("on", "yes", "1", "true"))
            print("private" if cases.get(p, cid)["private"] else "not private")
    elif sub == "list":
        for c in cases.list_cases(project):
            mark = "*" if c["id"] == cid else " "
            print(f"{mark} {c['id']:44} {c['status']:9} {'private ' if c.get('private') else ''}{c['title']}")
    elif sub == "search":
        if not rest:
            die("deck case search WORDS")
        for h in cases.search(" ".join(rest), also=project):
            c = h["case"]
            print(f"## {c['title']}  ({c['status']})  {c['project']}::{c['id']}")
            if c.get("goal"):
                print(f"   goal: {c['goal']}")
            if c.get("outcome"):
                print(f"   outcome: {c['outcome']}")
            for e in h["decisions"]:
                print(f"   - [{e['kind']}] {e['text'][:200]}")
    else:
        die(CASE_HELP)


def cmd_usage(a):
    from . import usage
    r = usage.report()
    out = []
    bar = lambda p, w=40: "█" * round(w * min(p, 100) / 100) + "░" * (w - round(w * min(p, 100) / 100))
    if r["five_hour"]:
        h = r["five_hour"]
        out.append(f"5-hour  {bar(h['pct'])} {h['pct']:3.0f}%   resets in {h['reset_in_text']}")
        out.append(f"        pace {h['rate_per_hour']:.0f}%/h" + (f", 100% in {h['eta_text']}" if h["eta_text"] else "")
                   + f"   [{h['status']}]")
    if r["seven_day"]:
        w = r["seven_day"]
        out.append(f"weekly  {bar(w['pct'])} {w['pct']:3.0f}%   resets in {w['reset_in_text']}")
        out.append(f"        even pace now {w['even_pct']:.0f}%, at this pace {w['projected']:.0f}% by the reset   [{w['status']}]")
    if not r["five_hour"] and not r["seven_day"]:
        out.append("no limit data yet: it comes from the status line of deck tabs (send a message in one)")
    elif r["age"] and r["age"] > 600:
        out.append(f"(limits as of {int(r['age'] // 60)} min ago, from the last active deck tab)")
    for wmsg in r["warnings"]:
        out.append("! " + wmsg)
    out.append("")
    out.append(f"{'5h':>6} {'week':>6}  session (share of estimated cost in the window)")
    for s in r["sessions"][:14]:
        mark = "●" if s["live"] else " "
        out.append(f"{s['share5'] * 100:5.1f}% {s['share7'] * 100:5.1f}%  {mark} {s['title'][:52]}")
    print("\n".join(out))
    if "--wait" in a:
        input("\n[Enter] close")


def cmd_pane_agent(a):
    # the agent pane: run the agent inside the shell, keep the shell when it exits
    if os.path.basename(core.SHELL) == "fish":
        os.execvp(core.SHELL, [core.SHELL, "-C", a[0]])
    os.execvp(core.SHELL, [core.SHELL, "-c", f"{a[0]}; exec {core.SHELL} -l"])


def cmd_uninstall():
    from . import uninstall
    print("Uninstall Agent Deck. It will:")
    for x in uninstall.plan():
        print(f"  - {x}")
    print("It keeps:")
    for x in uninstall.keeps():
        print(f"  - {x}")
    if input("type uninstall to go on: ").strip().lower() != "uninstall":
        print("nothing changed")
        return
    uninstall.run()


def cmd_stop():
    if input("stop the deck? every agent in it stops (type yes): ").strip() != "yes":
        return
    if not core._systemctl("stop", "deck.service"):
        core.tmux("kill-server")          # a plain server (no systemd)


def cmd_peer(a):
    """deck peer [--local] [-f FILE]... "PROMPT": a one-shot second opinion from OpenCode (read-only
    "peer" agent from conf/opencode.json: short prompt, only read/grep/glob/list). Cloud: the free OpenCode model (may train on what it sees). --local: the model on
    this PC, nothing leaves the machine. Private cases may only use --local."""
    local = "--local" in a
    files, words, i = [], [], 0
    a = [x for x in a if x != "--local"]
    while i < len(a):
        if a[i] in ("-f", "--file") and i + 1 < len(a):
            files.append(a[i + 1]); i += 2
        else:
            words.append(a[i]); i += 1
    prompt = " ".join(words).strip()
    if not prompt:
        die('deck peer [--local] [-f FILE]... "PROMPT"')
    if int(os.environ.get("DECK_PEER_DEPTH", "0")) >= 2:
        die("peer calls are limited to two levels")
    tab = os.environ.get("DECK_TAB")
    if tab and not local:
        from . import cases
        p, cid = cases.of_tab(tab)
        if cid and (cases.get(p, cid) or {}).get("private"):
            die("this tab's case is private: use deck peer --local (nothing leaves the machine)")
    if local:
        from . import config
        ep = config.endpoint(core.CFG, config.split_model(core.LOCAL_MODEL)[0])
        if not ep:
            die(f"no model server for {core.LOCAL_MODEL}: add one with deck setup (Agents)")
        try:
            config.list_models(ep["url"], ep.get("key", ""), timeout=3)
        except (OSError, ValueError) as e:
            die(f"the model server {ep['name']} ({ep['url']}) does not answer: {e}")
    model = core.LOCAL_MODEL if local else "opencode/big-pickle"
    env = {**os.environ, "OPENCODE_CONFIG": core.rendered("opencode.json"),
           "DECK_PEER_DEPTH": str(int(os.environ.get("DECK_PEER_DEPTH", "0")) + 1)}
    cmd = [core.opencode_bin(), "run", "-m", model, "--agent", "peer", "--dir", os.getcwd()]
    for f in files:
        cmd.append(f"--file={os.path.abspath(f)}")
    try:
        r = subprocess.run(cmd + ["--", prompt], env=env, capture_output=True, text=True, timeout=600,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        die("the peer took longer than 10 minutes")
    clean = lambda t: re.sub(r"\x1b\[[0-9;]*m", "", t or "").strip()
    out = re.sub(r"(?m)^>\s.*\n?", "", clean(r.stdout)).strip()     # OpenCode's "> plan · model" header
    print(out or clean(r.stderr)[-3000:])
    if tab:
        from . import cases
        p, cid = cases.of_tab(tab)
        if cid:
            cases.log(p, cid, "note", f"asked peer ({model}): {prompt[:120]}")
    sys.exit(r.returncode)


def cmd_adopt(a):
    """deck adopt SESSION_ID [--title T]: move a Claude session that runs elsewhere into a deck tab.
    If it is still running, wait (detached, as a systemd --user unit) until that process exits, so
    the conversation is never open in two places; then open a tab that resumes it."""
    if not a:
        die("deck adopt SESSION_ID [--title T]")
    sid, title = a[0], _opt(a, "--title", None)
    if not re.fullmatch(r"[0-9a-f-]{36}", sid):
        die("not a session id")
    running = lambda: [d for d in claude.live_sessions().values() if d.get("sessionId") == sid]
    live = running()
    if live and "--wait" not in a:
        args = ["systemd-run", "--user", "--collect", f"--unit=deck-adopt-{sid[:8]}", core.DECK, "adopt", sid, "--wait"]
        if title:
            args += ["--title", title]
        subprocess.run(args, check=True, capture_output=True)
        print(f"session {sid[:8]} is still running (pid {live[0]['pid']}): it moves into a deck tab as soon as that "
              "process ends (unit deck-adopt-" + sid[:8] + ")")
        return
    if "--wait" in a:
        while running():
            time.sleep(2)
        time.sleep(2)
    cwd = None
    for f in glob.glob(os.path.expanduser(f"~/.claude/projects/*/{sid}.jsonl")):
        for line in open(f):
            try:
                cwd = json.loads(line).get("cwd")
            except ValueError:
                continue
            if cwd:
                break
    if not cwd or not os.path.isdir(cwd):
        die("could not find that session's folder")
    core.ensure_main()
    tab = core.open_tab(cwd, resume=sid, title=title or claude.title_of(
        os.path.join(claude.project_dir(cwd), f"{sid}.jsonl")), select=False)
    subprocess.Popen(["notify-send", "-a", "Agent Deck", "-i", "dialog-information", "Session moved into the deck",
                      title or sid[:8]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"opened as tab {tab}")


def main():
    a = sys.argv[1:]
    if not a:
        if core.CFG.get("view") == "web" and not os.environ.get("SSH_CONNECTION"):
            return cmd_web(["--open"])
        return attach()
    c, rest = a[0], a[1:]
    if c in ("-h", "--help", "help"):
        print(__doc__)
    elif c == "new":
        cmd_new(rest)
    elif c == "attach":
        attach()
    elif c == "open":
        cmd_open()
    elif c == "setup":
        from . import setup_tui
        setup_tui.main()
    elif c == "settings":
        from . import setup_tui
        setup_tui.main(settings=True)
    elif c == "uninstall":
        cmd_uninstall()
    elif c == "install-units":
        cmd_install_units(rest)
    elif c == "ls":
        cmd_ls()
    elif c == "remote":
        if not sys.stdin.isatty():
            die("deck remote is interactive (overview: r, web: ☁ on the card)")
        from . import remote
        if not rest or rest[0] not in ("on", "off"):
            die("deck remote on|off [TAB]")
        tab = (rest[1] if len(rest) > 1 else None) or core.current_tab()
        try:
            remote.set_enabled(tab, rest[0] == "on")
        except ValueError as e:
            die(str(e))
        print(f"Remote Control {rest[0]}: the agent restarts with its conversation"
              + ("; it shows up in claude.ai/code and the Claude app" if rest[0] == "on" else ""))
    elif c == "peer":
        cmd_peer(rest)
    elif c == "adopt":
        cmd_adopt(rest)
    elif c == "restore":
        print(f"reopened {restore_snapshot()} tab(s)")
    elif c == "import":
        cmd_import(rest)
    elif c == "show":
        cmd_show(rest)
    elif c == "note":
        cmd_note(rest)
    elif c == "term":
        cmd_term(rest)
    elif c == "close-ask":
        cmd_close_ask(rest)
    elif c == "close":
        cmd_close(rest)
    elif c == "stop":
        cmd_stop()
    elif c == "viewer":
        from . import viewer
        viewer.main(rest[0] if rest else None)
    elif c == "home":
        from . import home
        home.main()
    elif c == "daemon":
        from . import daemon
        daemon.main()
    elif c == "ask":
        # an agent leaves a question for the user in the notification center
        from . import notify
        tab = os.environ.get("DECK_TAB") or core.current_tab()
        q, opts, i = [], [], 0
        while i < len(rest):
            if rest[i] in ("-o", "--option") and i + 1 < len(rest):
                opts.append(rest[i + 1]); i += 2
            else:
                q.append(rest[i]); i += 1
        if not q or not tab or tab == "home" or q[0] in ("-h", "--help", "help"):
            die('deck ask "QUESTION" [-o OPTION]...   (from inside a deck tab)')
        notify.ask(tab, " ".join(q), opts)
        print("asked. The user's answer will arrive later as a message starting with [deck]; "
              "carry on with what does not depend on it, or end your turn.")
    elif c == "notifications":
        from . import notify
        for n in notify.items()[:20]:
            print(f"{time.strftime('%m-%d %H:%M', time.localtime(n['time']))}  {n['status']:9} {n['title'][:24]:24}  {n['question'][:60]}"
                  + (f"  -> {n['answer'][:40]}" if n.get("answer") else ""))
    elif c == "autopilot":
        # interactive only, like access: an agent must not switch on its own overseer
        if not sys.stdin.isatty():
            die("deck autopilot is interactive (overview: a, web: ✈ on the card)")
        from . import autopilot
        tab = (rest[1] if len(rest) > 1 else None) or core.current_tab()
        if not rest or rest[0] not in ("on", "off", "log"):
            die("deck autopilot on|off|log [TAB]")
        if rest[0] == "log":
            for e in autopilot.history(tab, 30):
                print(f"{e['time']}  {e.get('decision', e.get('event', '')):5} {e.get('by', ''):5} {e.get('what', '')[:70]}  {e.get('reason', '')[:60]}")
        else:
            autopilot.set_enabled(tab, rest[0] == "on")
            print(f"autopilot {rest[0]}")
    elif c in ("pop", "back"):
        tab = rest[0] if rest else core.current_tab()
        if not tab or tab == "home":
            die("which tab? (deck ls)")
        if c == "pop":
            core.pop_out(tab)
        else:
            core.push_back(tab)
    elif c == "pop-overview":
        core.open_terminal([core.DECK, "overview", "--loop"])
    elif c == "overview":
        from . import overview_tui
        overview_tui.main(loop="--loop" in rest)
    elif c == "usage":
        cmd_usage(rest)
    elif c == "case":
        cmd_case(rest)
    elif c == "hook":
        from . import hooks
        hooks.main(rest[0] if rest else "")
    elif c == "access":
        # interactive only: the popup / a terminal (granting has no plain CLI on purpose)
        if not sys.stdin.isatty():
            die("deck access is interactive (the [access] button, or the web page)")
        from . import access_tui
        access_tui.main(rest[0] if rest else None)
    elif c == "web":
        cmd_web(rest)
    elif c == "web-attach":
        cmd_web_attach(rest)
    elif c == "pane-agent":
        cmd_pane_agent(rest)
    else:
        die(f"unknown command: {c}\n\n{__doc__}")
