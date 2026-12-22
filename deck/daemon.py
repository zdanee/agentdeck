"""keeps the tab bar honest: every 2 s it finds the claude session in each tab's agent pane,
sets the tab's state dot and title, and records it in tabs.json (for deck restore).
a tab that starts waiting for permission while you look elsewhere gives a desktop notification."""
import os, re, subprocess, time

from . import claude, core


_home_fixed = 0.0


def tick(prev):
    if not core.running():
        return prev
    global _home_fixed
    # the home tab is never missing (its program died, etc.); at most once a minute, so a home that
    # cannot start never turns into a window-creating loop (that once brought the tmux server down)
    if time.time() - _home_fixed > 60:
        try:
            if core.ensure_home():
                _home_fixed = time.time()
        except Exception:
            pass
    live = claude.live_sessions()
    spid = core.tmux("display", "-p", "#{pid}")
    with core.registry_lock() as reg:
        return _tick(prev, live, spid, reg)


TW = 20            # title width per row in a tab box on the bar
RIGHT1 = 49        # visible width of the usage text, so both bar rows are equally wide on the right


def split_title(title, width=TW):
    """the tab title over two rows of exactly width characters"""
    import textwrap
    words = textwrap.wrap(title or "", width, break_long_words=True) or [""]
    one = words[0]
    rest = " ".join(words[1:])
    two = rest if len(rest) <= width else rest[:width - 1] + "…"
    return one.ljust(width), two.ljust(width)


def bar_labels(windows):
    """@t1/@t2 for every tab (only when they change)"""
    for w in windows:
        t1, t2 = split_title(w["@title"] or w["window_name"])
        if w.get("@t1") != t1 or w.get("@t2") != t2:
            core.tmux("set", "-w", "-t", w["window_id"], "@t1", t1)
            core.tmux("set", "-w", "-t", w["window_id"], "@t2", t2)


def _screen_state(tab, prev):
    """agents without session files (OpenCode): waiting when a permission box shows, busy while
    the screen changes (spinners, streaming), idle when it has been still for two ticks"""
    from . import overview
    import hashlib
    pane = core.pane_by_role(tab, "agent")
    if not pane:
        return "none"
    lines = overview.capture(pane, 60)
    if overview.opencode_question(lines):
        return "waiting"
    if any("esc interrupt" in l for l in lines[-6:]):
        return "busy"              # OpenCode shows this exactly while it works
    h = hashlib.md5("\n".join(lines).encode()).hexdigest()
    hs = prev.setdefault("_hash", {})
    old, still = hs.get(tab, (None, 0))
    still = still + 1 if h == old else 0
    hs[tab] = (h, still)
    return "idle" if still >= 2 else "busy"


def _tick(prev, live, spid, reg):
    changed = False
    seen = set()
    agents = {p["window_id"]: p for p in core.fmt_rows("list-panes", ["window_id", "pane_pid", "@role"], "-a")
              if p["@role"] == "agent"}
    # a popped-out tab whose terminal window was closed goes back to main by itself
    for sess in core.fmt_rows("list-sessions", ["session_name", "session_attached", "session_created"]):
        if sess["session_name"].startswith("pop-") and sess["session_attached"] == "0" \
                and time.time() - int(sess["session_created"] or 0) > 8:
            core.push_back(sess["session_name"][4:])
    active = set(core.tmux("list-clients", "-F", "#{window_id}").split())
    states = {}
    for w in core.windows():
        tab = w["@deck_id"]
        if tab in ("", "home"):
            continue
        seen.add(tab)
        p = agents.get(w["window_id"])
        if reg.get(tab, {}).get("agent", "claude") != "claude":
            st = _screen_state(tab, prev)
            states[tab] = st
            if st != w["@state"]:
                core.tmux("set", "-w", "-t", w["window_id"], "@state", st)
                if st == "waiting" and w["window_id"] not in active:
                    subprocess.Popen(["notify-send", "-a", "Agent Deck", "-i", "dialog-question",
                                      f"{w['@title'][:40]}", "is waiting for you"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            r = reg[tab]
            if r.get("server") != spid or r.get("closed"):
                r["server"] = spid; r.pop("closed", None)
            continue
        d = claude.session_under(p["pane_pid"], live) if p else None
        st = claude.state_of(d)
        if st == "none" and w["@state"] == "starting" and tab in prev.get("_young", {}) \
                and time.time() - prev["_young"][tab] < 20:
            st = "starting"
        if st in ("none", "starting") and p:
            from . import overview
            if overview.trust_question(overview.capture(core.pane_by_role(tab, "agent") or "", 30)):
                st = "waiting"       # the folder trust dialog: also a question for the user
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
    # tabs from before accent colours get one (kept in the registry for restores)
    for w in core.windows():
        if w["@deck_id"] not in ("", "home") and not w["@color"]:
            c = reg.get(w["@deck_id"], {}).get("color") or core.pick_color()
            core.apply_color(w["window_id"], c)
            if w["@deck_id"] in reg:
                reg[w["@deck_id"]]["color"] = c; changed = True
    # browser-only watchers: park the context pane (the web page has its own context panel);
    # as soon as a terminal shows the tab, it comes back
    watchers = {}
    for c in core.fmt_rows("list-clients", ["window_id", "session_name"]):
        watchers.setdefault(c["window_id"], []).append(c["session_name"].startswith("web-"))
    for w in core.windows():
        tab = w["@deck_id"]
        if tab in ("", "home"):
            continue
        seen_by = watchers.get(w["window_id"])
        try:
            if seen_by and all(seen_by):
                if core.pane_by_role(tab, "viewer"):
                    core.park_viewer(tab)
            elif seen_by and core.parked_viewer(tab):
                core.unpark_viewer(tab)
        except Exception:
            pass
    # parked context panes of tabs that are gone
    for r in core.fmt_rows("list-panes", ["pane_id", "@park_of", "session_name"], "-a"):
        if r["session_name"] == core.PARK and r["@park_of"] and r["@park_of"] not in seen:
            core.tmux("kill-pane", "-t", r["pane_id"])
    # Remote Control tabs: catch the claude.ai/code link while it is on screen
    for w in core.windows():
        r = reg.get(w["@deck_id"])
        if r and r.get("remote") and not r.get("remote_url"):
            pane = core.pane_by_role(w["@deck_id"], "agent")
            m = re.search(r"https://claude\.ai/code/session_\w+", core.tmux("capture-pane", "-p", "-J", "-t", pane, "-S", "-200")) if pane else None
            if m:
                r["remote_url"] = m.group(0)
        elif r and not r.get("remote") and r.get("remote_url"):
            r.pop("remote_url")
    # answers given in the notification center reach their agent once it is idle
    from . import notify
    notify.deliver(states)
    n_wait = sum(1 for st in states.values() if st == "waiting") + len(notify.pending())
    if str(n_wait) != prev.get("_nwait"):
        core.tmux("set", "-g", "@waiting", str(n_wait))
        core.tmux("set", "-g", "@ov", (f" ▦ {n_wait} wait" if n_wait else " ▦ quiet ").ljust(9)[:9])
    try:
        rows = core.fmt_rows("list-windows", ["window_id", "@title", "window_name", "@t1", "@t2"], "-a")
        bar_labels({r["window_id"]: r for r in rows}.values())
    except Exception:
        pass
    young = prev.get("_young", {})
    for tab in seen:
        young.setdefault(tab, time.time())
    return {"_young": young, "_nwait": str(n_wait), "_hash": prev.get("_hash", {}), **states}


def usage_tick(state):
    """every 30 s: the usage line on the bar, notifications when the pace is too fast"""
    from . import usage
    rep = usage.report()
    line = usage.short_line(rep)
    core.tmux("set", "-g", "@usage", line)
    visible = len(re.sub(r"#\[[^\]]*\]", "", line))
    core.tmux("set", "-g", "@usage1", " " * max(0, RIGHT1 - visible) + line)
    sent = core.load(os.path.join(usage.USAGE, "notified.json"), {})
    msgs = []
    h, w = rep["five_hour"], rep["seven_day"]
    if h:
        key = f"h5:{h['resets_at']}"
        for th in (80, 90, 95):
            if h["pct"] >= th and sent.get(f"{key}:{th}") is None:
                sent[f"{key}:{th}"] = 1
                msgs.append(f"5-hour limit at {h['pct']:.0f}%, resets in {h['reset_in_text']}")
        if h["status"] != "green" and sent.get(f"{key}:pace") is None:
            sent[f"{key}:pace"] = 1
            msgs.append(rep["warnings"][0])
    if w:
        day = time.strftime("%Y-%m-%d")
        if w["status"] != "green" and sent.get(f"d7:{day}") is None:
            sent[f"d7:{day}"] = 1
            msgs.append([m for m in rep["warnings"] if m.startswith("weekly")][0])
        for th in (80, 90):
            if w["pct"] >= th and sent.get(f"d7:{w['resets_at']}:{th}") is None:
                sent[f"d7:{w['resets_at']}:{th}"] = 1
                msgs.append(f"weekly limit at {w['pct']:.0f}%, resets in {w['reset_in_text']}")
    for m in msgs[:2]:
        subprocess.Popen(["notify-send", "-a", "Agent Deck", "-i", "dialog-warning", "Claude usage", m],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if msgs:
        core.save(os.path.join(usage.USAGE, "notified.json"), dict(list(sent.items())[-200:]))


def main():
    prev = {}
    last_usage = 0
    while True:
        if time.time() - last_usage > 30:
            last_usage = time.time()
            try:
                usage_tick(prev)
            except Exception as e:
                print("usage:", e, flush=True)
        try:
            prev = tick(prev)
        except Exception as e:      # keep going; a tab may vanish mid-tick
            print("tick:", e, flush=True)
        time.sleep(2)
