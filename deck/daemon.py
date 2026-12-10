"""keeps the tab bar honest: every 2 s it finds the claude session in each tab's agent pane,
sets the tab's state dot and title, and records it in tabs.json (for deck restore).
a tab that starts waiting for permission while you look elsewhere gives a desktop notification."""
import subprocess, time

from . import claude, core


def tick(prev):
    if not core.running():
        return prev
    live = claude.live_sessions()
    spid = core.tmux("display", "-p", "#{pid}")
    with core.registry_lock() as reg:
        return _tick(prev, live, spid, reg)


def _tick(prev, live, spid, reg):
    changed = False
    seen = set()
    agents = {p["window_id"]: p for p in core.fmt_rows("list-panes", ["window_id", "pane_pid", "@role"],
                                                       "-s", "-t", core.MAIN) if p["@role"] == "agent"}
    active = set(core.tmux("list-clients", "-F", "#{window_id}").split())
    states = {}
    for w in core.windows():
        tab = w["@deck_id"]
        if tab in ("", "home"):
            continue
        seen.add(tab)
        p = agents.get(w["window_id"])
        d = claude.session_under(p["pane_pid"], live) if p else None
        st = claude.state_of(d)
        if st == "none" and w["@state"] == "starting" and tab in prev.get("_young", {}) \
                and time.time() - prev["_young"][tab] < 20:
            st = "starting"
        states[tab] = st
        if st != w["@state"]:
            core.tmux("set", "-w", "-t", w["window_id"], "@state", st)
            if st == "waiting" and w["window_id"] not in active:
                subprocess.Popen(["notify-send", "-a", "Agent Deck", "-i", "dialog-question",
                                  f"{w['@title'][:40]}", "is waiting for you"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        r = reg.setdefault(tab, {"cwd": w["pane_current_path"], "opened": core.now()})
        if d:
            name = d.get("name")
            if name and d.get("nameSource") != "derived" and name != w["@title"]:
                core.tmux("set", "-w", "-t", w["window_id"], "@title", name)
                r["title"] = name; changed = True
            if r.get("session") != d["sessionId"]:
                r["session"] = d["sessionId"]; changed = True
                if r.get("case"):
                    from . import cases
                    p, cid = cases.parse_ref(r["case"])
                    if p and cases.get(p, cid):
                        cases.add_session(p, cid, d["sessionId"])
            if r.get("cwd") != d.get("cwd") and d.get("cwd"):
                r["cwd"] = d["cwd"]; changed = True
        if r.get("server") != spid or r.get("closed"):
            r["server"] = spid; r.pop("closed", None); changed = True
    # tabs of this server that are gone were closed by hand: keep them, but not for restore
    for tab, r in reg.items():
        if r.get("server") == spid and tab not in seen and not r.get("closed"):
            r["closed"] = core.now(); changed = True
    young = prev.get("_young", {})
    for tab in seen:
        young.setdefault(tab, time.time())
    return {"_young": young, **states}


def main():
    prev = {}
    while True:
        try:
            prev = tick(prev)
        except Exception as e:      # keep going; a tab may vanish mid-tick
            print("tick:", e, flush=True)
        time.sleep(2)
