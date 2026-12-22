"""uninstall Agent Deck (Settings → Uninstall, or `deck uninstall`).

Removes the harness, not the work: the systemd units (or the plain background processes), the
`deck` command link, the Claude skill link and the menu entry, and finally the tmux server. The
agents in the tabs stop with the server, but their sessions stay where the agents keep them
(~/.claude/projects for Claude Code), so any other harness or a plain `claude --resume ID` picks
them up. Before that, the open tabs are written to a Markdown list (folder, session id, title)
that `deck import` reads again. Kept: the settings (~/.config/agentdeck), the deck state and the
cases inside the projects, and the code itself unless install.sh put it in ~/.local/share."""
import glob, os, shutil, subprocess, time

from . import config, core

UNITS = ("deck-web.service", "deck-daemon.service", "deck.service")
SHARE = os.path.expanduser("~/.local/share/agentdeck")
LINKS = [os.path.expanduser("~/.local/bin/deck"), os.path.expanduser("~/.claude/skills/deck")]
DESKTOP = os.path.expanduser("~/.local/share/applications/agentdeck.desktop")


def export_path():
    return os.path.expanduser(f"~/agentdeck-sessions-{time.strftime('%Y%m%d-%H%M')}.md")


def open_sessions():
    """the tabs that are open now: [{cwd, session, title, agent}]"""
    if not core.running():
        return []
    reg = core.registry()
    out = []
    for w in core.windows():
        tab = w.get("@deck_id")
        r = reg.get(tab)
        if not tab or tab == "home" or not r:
            continue
        out.append({"cwd": r.get("cwd", ""), "session": r.get("session") or "",
                    "title": r.get("title") or "", "agent": r.get("agent", "claude")})
    return out


def export(path=None):
    """the open tabs as a `deck import` list; returns (path, count)"""
    path = path or export_path()
    rows = open_sessions()
    home = os.path.expanduser("~")
    lines = ["# Agent Deck sessions", "",
             f"The tabs that were open when Agent Deck was uninstalled ({time.strftime('%Y-%m-%d %H:%M')}).",
             "Resume one with `claude --resume ID` in its folder, or read this list with `deck import FILE`.",
             "", "## Sessions", ""]
    for r in rows:
        p = r["cwd"].replace(home, "~", 1) if r["cwd"].startswith(home) else r["cwd"]
        tag = f" [{r['agent']}]" if r["agent"] != "claude" else ""
        sid = f" {r['session']}" if r["session"] else ""
        title = f" — {r['title']}" if r["title"] else ""
        lines.append(f"- {p}{sid}{tag}{title}")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    return path, len(rows)


def code_removable():
    """only the copy install.sh made; a development checkout is never deleted"""
    return os.path.realpath(core.CODE) == os.path.realpath(SHARE)


def plan():
    """what uninstall will do, as lines for the confirmation"""
    items = ["write the open tabs to ~/agentdeck-sessions-<date>.md (folder, session id, title)"]
    have = [u for u in UNITS if os.path.exists(os.path.expanduser(f"~/.config/systemd/user/{u}"))]
    if have:
        items.append("stop, disable and remove the systemd user units: " + ", ".join(have))
    items.append("stop the deck's background processes (status daemon, web server)")
    items += [f"remove {short(p)}" for p in LINKS + [DESKTOP] if os.path.lexists(p)]
    if code_removable():
        items.append(f"delete the installed code {short(SHARE)}")
    items.append("shut down the deck's tmux server: the agents in the tabs stop, their sessions stay "
                 "resumable (claude --resume)")
    return items


def keeps():
    return [f"settings {short(config.PATH)}", f"deck state and cases ({short(core.STATE)}, <project>/.deck/)",
            "Claude Code and every session it saved (~/.claude)"] + \
           ([] if code_removable() else [f"the code in {short(core.CODE)} (a checkout, not an install)"])


def short(p):
    h = os.path.expanduser("~")
    return "~" + p[len(h):] if p.startswith(h) else p


def _quiet(*cmd):
    try:
        subprocess.run(cmd, capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        pass


def run(log=print):
    """do it; the tmux server goes last (this may run inside it), from a detached process"""
    path, n = export()
    log(f"sessions list: {path} ({n} tab(s))")
    if shutil.which("systemctl"):
        for u in UNITS[:2]:                      # web + daemon now; deck.service (the server) last
            _quiet("systemctl", "--user", "disable", "--now", u)
    for pidf in glob.glob(os.path.join(core.STATE, "run", "*.pid")):
        try:
            pid = int(open(pidf).read())
            if core.DECK in open(f"/proc/{pid}/cmdline", "rb").read().decode(errors="replace"):
                os.kill(pid, 15)
            os.remove(pidf)
        except (OSError, ValueError):
            pass
    log("background processes stopped")
    for p in LINKS + [DESKTOP]:
        if os.path.islink(p) or os.path.isfile(p):
            os.remove(p)
            log(f"removed {short(p)}")
    # last: the server and its unit, the unit files, the installed code - after this process is gone
    units = " ".join(os.path.expanduser(f"~/.config/systemd/user/{u}") for u in UNITS)
    steps = [f"sleep 2",
             "systemctl --user disable --now deck.service >/dev/null 2>&1",
             f"tmux -L {core.SOCKET} kill-server >/dev/null 2>&1",
             f"rm -f {units}",
             "systemctl --user daemon-reload >/dev/null 2>&1"]
    if code_removable():
        steps.append(f"rm -rf '{SHARE}'")
    subprocess.Popen(["sh", "-c", "; ".join(steps)], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log("the tmux server shuts down in a moment; Agent Deck is uninstalled")
    return path
