"""notification center: questions agents leave for the user, answered later from the home tab or the web.

An agent runs `deck ask "QUESTION" [-o OPTION]...` and carries on (or ends its turn). The question
appears in the notification center (home tab, web overview), as a desktop notification and in the ▦
count on the bar. The user answers (an option or free text), dismisses it, or jumps to the tab.
An answer is typed into the agent as a message once that agent is idle:
    [deck] You asked: "QUESTION" - the user answered: ANSWER
Agents waiting at a permission prompt show up in the center too (live, from overview.snapshot()).

Store: ~/claude/.deck/notify.json  {id: {id, tab, title, question, options, time, status, answer, delivered}}
status: open / answered / dismissed."""
import fcntl, json, os, secrets, subprocess, time
from contextlib import contextmanager

from . import core

PATH = os.path.join(core.STATE, "notify.json")
KEEP = 200


@contextmanager
def _locked():
    os.makedirs(core.STATE, exist_ok=True)
    with open(PATH + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = core.load(PATH, {}) or {}
        yield d
        if len(d) > KEEP:   # forget the oldest finished ones
            done = sorted((v["time"], k) for k, v in d.items() if v["status"] != "open")
            for _, k in done[:len(d) - KEEP]:
                d.pop(k, None)
        core.save(PATH, d)


def items(status=None):
    d = core.load(PATH, {}) or {}
    out = sorted(d.values(), key=lambda v: v["time"], reverse=True)
    return [v for v in out if status is None or v["status"] == status]


def pending():
    return items("open")


def ask(tab, question, options=()):
    question = question.strip()[:4000]
    if not question:
        raise ValueError("empty question")
    reg = core.registry().get(tab, {})
    title = reg.get("title") or os.path.basename(reg.get("cwd", "")) or tab
    w = core.window_of(tab)
    if w:
        title = core.tmux("display", "-p", "-t", w, "#{@title}") or title
    nid = secrets.token_hex(4)
    with _locked() as d:
        d[nid] = {"id": nid, "tab": tab, "title": title, "question": question,
                  "options": [o.strip()[:300] for o in options if o.strip()][:9],
                  "time": time.time(), "status": "open", "answer": None, "delivered": False}
    subprocess.Popen(["notify-send", "-a", "Agent Deck", "-i", "dialog-question", f"{title[:40]} asks",
                      question[:200]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return nid


def answer(nid, text):
    text = (text or "").strip()[:8000]
    if not text:
        raise ValueError("empty answer")
    with _locked() as d:
        n = d.get(nid)
        if not n or n["status"] != "open":
            raise ValueError("this question is no longer open")
        n.update(status="answered", answer=text, answered=time.time())


def dismiss(nid):
    with _locked() as d:
        if nid in d and d[nid]["status"] == "open":
            d[nid].update(status="dismissed", answered=time.time())


def deliver(states):
    """daemon: type answered questions into their agents once idle (tabs that are gone: dropped)"""
    gone = [n for n in pending() if n["tab"] not in states and time.time() - n["time"] > 10]
    if gone and states:
        with _locked() as d:
            for n in gone:
                d[n["id"]].update(status="dismissed", answer=None, why="tab closed")
    todo = [n for n in items("answered") if not n["delivered"]]
    if not todo:
        return
    from . import overview
    done = set()
    with _locked() as d:
        for n in sorted(todo, key=lambda n: n["time"]):
            st = states.get(n["tab"])
            if n["tab"] in done:
                continue
            if st is None:
                d[n["id"]]["delivered"] = "tab gone"
            elif st == "idle":
                q = n["question"] if len(n["question"]) < 300 else n["question"][:300] + "…"
                flat = lambda t: " / ".join(l.strip() for l in t.splitlines() if l.strip())
                try:
                    overview.prompt(n["tab"], f'[deck] You asked: "{flat(q)}" - the user answered: {flat(n["answer"])}')
                    d[n["id"]]["delivered"] = True
                    done.add(n["tab"])
                except ValueError:
                    pass
