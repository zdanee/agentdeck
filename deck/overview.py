"""compact overview of all tabs, and answering them from there.

The question of a waiting agent is read from its pane: after the last full-width rule come the
question lines, numbered options ("❯ 1. Yes", continuation lines indented) and a hint line.
Answering sends that option's number to the pane, exactly as if typed; a free prompt is typed
into an idle agent. Only digits, Escape and text-plus-Enter are ever sent."""
import re

from . import core

RULE = re.compile(r"^\s*[─━]{20,}\s*$")
DASH = re.compile(r"^\s*[╌┄]{20,}\s*$")
OPT = re.compile(r"^\s*(?:[❯›>]\s*)?(\d{1,2})\.\s+(.*\S)\s*$")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def capture(pane, lines=80):
    return ANSI.sub("", core.tmux("capture-pane", "-p", "-J", "-t", pane, "-S", f"-{lines}")).splitlines()


def question(lines):
    """{title, text, options:[{n, label}], hint} from the bottom of a waiting agent's pane"""
    last_rule = None
    for i, l in enumerate(lines):
        if RULE.match(l):
            last_rule = i
    if last_rule is None:
        return None
    body = [l for l in lines[last_rule + 1:]]
    opts, text, hint, cur = [], [], None, None
    for l in body:
        if not l.strip() or DASH.match(l):
            continue
        m = OPT.match(l)
        if m:
            cur = {"n": int(m.group(1)), "label": m.group(2)}
            opts.append(cur)
        elif cur is not None and l.startswith("   ") and not re.search(r"esc to|ctrl\+|tab to", l):
            cur["label"] += " " + l.strip()
        elif cur is not None:
            hint = l.strip()
        else:
            text.append(re.sub(r"^\s*│\s?", "", l).rstrip())
    if not opts:
        return None
    title = text[0].strip() if text else ""
    return {"title": title, "text": "\n".join(t for t in text[1:]).strip(), "options": opts, "hint": hint}


def trust_question(lines):
    """Claude Code's first-run "do you trust this folder?" dialog (no numbers, a ❯ cursor)"""
    last = lines[-25:]
    txt = "\n".join(last)
    if "Yes, I trust this folder" not in txt or "No, exit" not in txt:
        return None
    folder = ""
    for i, l in enumerate(last):
        if "Accessing workspace" in l and i + 1 < len(last):
            folder = last[i + 1].strip()
    return {"title": "Trust this folder?", "kind": "trust",
            "text": f"{folder}\nClaude Code asks once per new folder before it works there.",
            "options": [{"n": 1, "label": "Yes, I trust this folder"}, {"n": 2, "label": "No, exit"}], "hint": None}


OC_OPTS = ["Allow once", "Allow always", "Reject"]


def opencode_question(lines):
    """OpenCode's "△ Permission required" box: options picked with arrows + Enter"""
    start = None
    for i, l in enumerate(lines):
        if "Permission required" in l:
            start = i
    if start is None or not any("Allow once" in l and "Reject" in l for l in lines[start:]):
        return None
    body = []
    for l in lines[start + 1:]:
        if "Allow once" in l:
            break
        t = re.sub(r"^\s*[┃│]\s?", "", l).rstrip()
        t = re.split(r"\s{6,}", t)[0]        # cut off OpenCode's right-hand sidebar
        if t.strip():
            body.append(t.strip())
    title = body[0].lstrip("# ").strip() if body else "Permission required"
    return {"title": f"OpenCode: {title}", "kind": "opencode", "text": "\n".join(body[1:]),
            "options": [{"n": i + 1, "label": o} for i, o in enumerate(OC_OPTS)], "hint": None}


def _oc_selected(pane):
    raw = core.tmux("capture-pane", "-p", "-e", "-t", pane)
    for l in raw.splitlines():
        if "Allow once" in l and "Reject" in l:
            for i, o in enumerate(OC_OPTS):
                m = re.search(r"\x1b\[([0-9;]*)m" + re.escape(o), l)
                if m and "128;128;128" not in m.group(1):
                    return i
    return None


def tail(lines, n=6):
    """the last meaningful lines of the conversation (above the input box)"""
    cut = len(lines)
    for i in range(len(lines) - 1, -1, -1):
        if RULE.match(lines[i]):
            cut = i
            break
    # the input box has a rule above and below: step over it
    for i in range(cut - 1, -1, -1):
        if RULE.match(lines[i]):
            cut = i
            break
    out = [l.rstrip() for l in lines[:cut] if l.strip() and not DASH.match(l)]
    return out[-n:]


def snapshot():
    reg = core.registry()
    out = []
    for w in core.windows():
        tab = w["@deck_id"]
        if tab in ("", "home"):
            continue
        pane = core.pane_by_role(tab, "agent")
        lines = capture(pane) if pane else []
        st = w["@state"] or "none"
        q = (question(lines) or trust_question(lines) or opencode_question(lines)) if st == "waiting" else None
        from . import autopilot
        ap = core.tmux("display", "-p", "-t", w["window_id"], "#{@autopilot}") == "1"
        last = [e for e in autopilot.history(tab, 20) if e.get("decision")][-1:] if ap else []
        out.append({"id": tab, "wid": w["window_id"], "title": w["@title"], "state": st, "color": w["@color"],
                    "remote": bool(reg.get(tab, {}).get("remote")), "remote_url": reg.get(tab, {}).get("remote_url"), "agent": reg.get(tab, {}).get("agent", "claude"),
                    "autopilot": ap, "autopilot_last": last[0] if last else None,
                    "cwd": reg.get(tab, {}).get("cwd", w["pane_current_path"]), "case": w["@case"],
                    "question": q, "tail": tail(lines, 4)})
    order = {"waiting": 0, "busy": 1, "starting": 2, "idle": 3}
    return sorted(out, key=lambda c: order.get(c["state"], 4))


def answer(tab, key):
    """key: an option number shown in the question, or 'esc'"""
    pane = core.pane_by_role(tab, "agent")
    if not pane:
        raise ValueError("no such tab")
    w = core.window_of(tab)
    if core.tmux("display", "-p", "-t", w, "#{@state}") != "waiting":
        raise ValueError("that agent is not waiting for an answer any more")
    if key == "esc":
        core.tmux("send-keys", "-t", pane, "Escape")
        return
    lines = capture(pane)
    q = question(lines) or trust_question(lines) or opencode_question(lines)
    if not q or not any(str(o["n"]) == str(key) for o in q["options"]):
        raise ValueError("the question changed; look again")
    if q.get("kind") == "opencode":     # arrows to the option, check, then Enter
        want = int(key) - 1
        cur = _oc_selected(pane)
        if cur is None:
            raise ValueError("cannot tell which option is selected; answer in the tab")
        for _ in range(abs(want - cur)):
            core.tmux("send-keys", "-t", pane, "Right" if want > cur else "Left")
        import time
        time.sleep(0.3)
        if _oc_selected(pane) != want:
            raise ValueError("could not select that option; answer in the tab")
        core.tmux("send-keys", "-t", pane, "Enter")
        return
    if q.get("kind") == "trust":     # move the ❯ cursor to the chosen line, then Enter
        on_yes = any(re.match(r"^\s*❯\s*Yes, I trust", l) for l in lines[-25:])
        want_yes = str(key) == "1"
        if on_yes != want_yes:
            core.tmux("send-keys", "-t", pane, "Down" if want_yes else "Up")
        core.tmux("send-keys", "-t", pane, "Enter")
        return
    core.tmux("send-keys", "-t", pane, "-l", str(int(key)))


def prompt(tab, text):
    """type a message into an idle agent and send it"""
    pane = core.pane_by_role(tab, "agent")
    if not pane:
        raise ValueError("no such tab")
    st = core.tmux("display", "-p", "-t", core.window_of(tab), "#{@state}")
    if st not in ("idle", "waiting"):
        raise ValueError(f"the agent is {st}; send when it is idle")
    text = text.replace("\r", "").strip()
    if not text:
        return
    core.tmux("send-keys", "-t", pane, "-l", text)
    core.tmux("send-keys", "-t", pane, "Enter")
