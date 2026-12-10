"""Claude remote (roadmap C): a tab's Claude also reachable from claude.ai/code and the Claude app
(Claude Code Remote Control). Switching restarts the agent with its conversation resumed, adding or
dropping `--remote-control <tab title>`. Only from the UI or a real terminal: it opens the session to
your account from outside this machine, so an agent must not switch it on by itself."""
from . import access, claude, core


def enabled(tab):
    return bool(core.registry().get(tab, {}).get("remote"))


def set_enabled(tab, on):
    r = core.registry().get(tab)
    w = core.window_of(tab)
    if not r or not w:
        raise ValueError("no such tab")
    if r.get("agent", "claude") != "claude":
        raise ValueError("Remote Control is a Claude Code feature (this tab runs OpenCode)")
    pane = core.pane_by_role(tab, "agent")
    d = claude.session_under(core.tmux("display", "-p", "-t", pane, "#{pane_pid}")) if pane else None
    if d and d.get("kind") == "bg":
        raise ValueError("this tab shows a background job: type /remote-control in it instead")
    if d and claude.state_of(d) == "busy":
        raise ValueError("the agent is working; switch when it is idle (it restarts)")
    with core.registry_lock() as reg:
        reg[tab]["remote"] = bool(on)
        reg[tab].pop("remote_url", None)      # a new link comes with the restart
    if on:
        core.tmux("set", "-w", "-t", w, "@remote", "1")
    else:
        core.tmux("set", "-w", "-u", "-t", w, "@remote")
    access.restart_agent(tab)
    from . import cases
    p, cid = cases.of_tab(tab)
    if cid:
        cases.log(p, cid, "note", f"Remote Control {'on' if on else 'off'}")
