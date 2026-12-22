"""folder access for a tab, through Claude Access (~/claude/claude-access/access.py).

The same settings files Claude Code reads: ~/.claude/settings.json (all projects),
<project>/.claude/settings.json (shared) and settings.local.json (local). Changes apply when the
agent starts, so changing a tab's access marks it "restart needed" (↻) until it is restarted.

Deliberately no plain CLI for granting: only the TUI popup and the web page change access,
so an agent in a tab cannot widen its own reach with one shell command."""
import importlib.util, os

from . import core

# Claude Access's settings model: DECK_ACCESS, a checkout in ~/claude/claude-access, or the bundled copy
_EXT = os.path.expanduser(os.environ.get("DECK_ACCESS", "~/claude/claude-access/access.py"))
LIB = _EXT if os.path.isfile(_EXT) else os.path.join(os.path.dirname(__file__), "claude_access.py")
_mod = None


def mod():
    global _mod
    if _mod is None:
        spec = importlib.util.spec_from_file_location("claude_access", LIB)
        _mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_mod)
    return _mod


def view(cwd):
    a = mod()
    places = []
    for p in a.collect(cwd):
        places.append({
            "path": p.path, "access": sorted(p.access), "text": p.access_text,
            "scope": p.source.key if p.source else "implicit",
            "scope_label": p.source.label if p.source else "implicit",
            "everything": p.everything, "blocked": "block" in p.access,
            "exists": p.everything or os.path.exists(p.path),
        })
    block, sf = a.get_block_outside(cwd)
    return {"cwd": cwd, "places": places, "block_outside": block,
            "block_scope": sf.key if sf else None,
            "levels": [{"key": k, "label": l} for k, l in a.LEVELS],
            "scopes": [{"key": f.key, "label": f.label, "path": f.path} for f in a.settings_files(cwd)]}


def _file(cwd, scope):
    for f in mod().settings_files(cwd):
        if f.key == scope:
            return f
    raise ValueError(f"unknown scope {scope}")


def grant(cwd, folder, level, scope="local"):
    a = mod()
    if level not in dict(a.LEVELS):
        raise ValueError(f"unknown level {level}")
    folder = os.path.normpath(os.path.abspath(os.path.expanduser(folder)))
    a.grant(_file(cwd, scope), folder, level)
    mark_restart(cwd, scope)


def revoke(cwd, path, scope):
    a = mod()
    for p in a.collect(cwd):
        if p.source and p.source.key == scope and p.path == path:
            a.revoke(p)
            mark_restart(cwd, scope)
            return True
    return False


def set_block(cwd, value):
    a = mod()
    _, sf = a.get_block_outside(cwd)
    sf = sf or a.settings_files(cwd)[0]
    a.set_block_outside(sf, bool(value))
    mark_restart(cwd, sf.key)


def mark_restart(cwd, scope):
    """user-level changes touch every tab; project-level ones the tabs of that folder"""
    if not core.running():
        return
    for w in core.windows():
        tab = w["@deck_id"]
        if tab in ("", "home"):
            continue
        tcwd = core.registry().get(tab, {}).get("cwd") or w["pane_current_path"]
        if scope == "user" or os.path.normpath(tcwd) == os.path.normpath(cwd):
            core.tmux("set", "-w", "-t", w["window_id"], "@restart", "1")


def restart_agent(tab):
    """restart the tab's claude with its session resumed, so new settings apply"""
    wid = core.window_of(tab)
    pane = core.pane_by_role(tab, "agent")
    if not wid or not pane:
        raise ValueError("no such tab")
    r = core.registry().get(tab, {})
    cwd = r.get("cwd") or core.tmux("display", "-p", "-t", pane, "#{pane_current_path}")
    kind = r.get("agent", "claude")
    if kind == "claude":
        sess = r.get("session") if core.resumable(cwd, r.get("session")) else None
    else:
        sess = "continue"
    remote = (core.tmux("display", "-p", "-t", wid, "#{@title}") or "deck") if r.get("remote") and kind == "claude" else None
    cmd = f"{core.DECK} pane-agent {core.shlex.quote(core.agent_cmd(sess, None, kind, remote))}"
    core.tmux("respawn-pane", "-k", "-t", pane, "-c", cwd, "-e", f"DECK_TAB={tab}", "-e", f"DECK_HOME={core.HOME}",
              cmd, check=True)
    core.tmux("set", "-p", "-t", pane, "@role", "agent")
    core.tmux("set", "-w", "-u", "-t", wid, "@restart")
    core.tmux("set", "-w", "-t", wid, "@state", "starting")
