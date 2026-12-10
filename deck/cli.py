"""deck: a tmux harness for many Claude Code sessions.

  deck                      open the deck (attach; starts it when needed)
  deck new [DIR] [--resume ID] [--title T]   new tab with claude in DIR
  deck ls                   tabs and their state
  deck restore              reopen the tabs that were open before a reboot / server restart
  deck import [N]           open the sessions of a cc-session snapshot (Konsole) as tabs
  deck access [TAB]         who may read/edit what, for a tab (interactive; [access] on the bar)
  deck web [--open]         the web interface (prints the link with its token)
  deck stop                 stop the deck server (asks; every agent in it stops)

for the agent (inside a tab):
  deck show FILE [--title T]   put a file in the context pane (text, markdown, code, image, 3D)
  deck note [TEXT | -]         put a markdown note there (- = stdin)
  deck term CMD...             run a command in the tab's shell pane, visibly
"""
import json, os, shlex, subprocess, sys, time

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
    cwd, resume, title, client = os.getcwd(), None, None, None
    i = 0
    while i < len(a):
        if a[i] == "--resume":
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
    tab = core.open_tab(cwd, resume=resume, title=title, select=not client)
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
        core.open_tab(r["cwd"], resume=r.get("session"), title=r.get("title"), tab=tab, case=r.get("case"),
                      select=False)
        n += 1
    return n


def cmd_import(a):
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
    cmd = ["tmux", "-L", core.SOCKET, "-f", core.CONF, "new-session", "-t", core.MAIN, "-s", name,
           ";", "set", "destroy-unattached", "on", ";", "set", "status", "off"]
    if target:
        cmd += [";", "select-window", "-t", f"{name}:{target}"]
    os.execvp("tmux", cmd)


def cmd_web(a):
    from . import web
    if a and a[0] == "serve":
        return web.main()
    subprocess.run(["systemctl", "--user", "start", "deck-web.service"])
    print(web.url())
    if "--open" in a:
        subprocess.Popen(["xdg-open", web.url()], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


def cmd_pane_agent(a):
    # the agent pane: run claude inside fish, keep the shell when it exits
    os.execvp("fish", ["fish", "-C", a[0]])


def cmd_stop():
    if input("stop the deck? every agent in it stops (type yes): ").strip() != "yes":
        return
    subprocess.run(["systemctl", "--user", "stop", "deck.service"])


def main():
    a = sys.argv[1:]
    if not a:
        return attach()
    c, rest = a[0], a[1:]
    if c in ("-h", "--help", "help"):
        print(__doc__)
    elif c == "new":
        cmd_new(rest)
    elif c == "ls":
        cmd_ls()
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
