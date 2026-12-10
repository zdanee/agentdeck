"""cases: units of work inside a project, kept with the project.

<project>/.deck/cases/<id>/
  case.json        title, goal, status, private, sessions, outcome, created/updated
  timeline.jsonl   {time, kind, text, session}   kind: finding / decision / action / note / status
  notes.md         narrative notes (agent and user)
  .gitignore       only for private cases ("*": never committed by accident)

The knowledge base is every non-private case under the home base (~/claude/*/.deck/cases):
`deck case search` ranks them by words, so a new session can start from what was learned before.
A tab is linked to one case (tabs.json "case" = "<project>::<id>")."""
import glob, json, os, re, time

from . import core

STATUSES = ("open", "paused", "solved", "abandoned")
KINDS = ("finding", "decision", "action", "note", "status")


def now():
    return time.strftime("%Y-%m-%d %H:%M")


def cases_dir(project):
    return os.path.join(project, ".deck", "cases")


def case_dir(project, cid):
    return os.path.join(cases_dir(project), cid)


def slug(s, n=40):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:n].strip("-") or "case"


def ref(project, cid):
    return f"{project}::{cid}"


def parse_ref(r):
    if not r or "::" not in r:
        return None, None
    p, c = r.split("::", 1)
    return p, c


def get(project, cid):
    d = core.load(os.path.join(case_dir(project, cid), "case.json"))
    if d:
        d["project"] = project
    return d


def save(project, case):
    case = dict(case)
    case.pop("project", None)
    case["updated"] = now()
    core.save(os.path.join(case_dir(project, case["id"]), "case.json"), case)


def create(project, title, goal="", private=False, session=None):
    project = os.path.abspath(project)
    base = time.strftime("%Y%m%d-") + slug(title)
    cid, i = base, 2
    while os.path.exists(case_dir(project, cid)):
        cid, i = f"{base}-{i}", i + 1
    case = {"id": cid, "title": title, "goal": goal, "status": "open", "private": bool(private),
            "created": now(), "sessions": [session] if session else [], "outcome": "", "tags": []}
    os.makedirs(case_dir(project, cid), exist_ok=True)
    save(project, case)
    with open(os.path.join(case_dir(project, cid), "notes.md"), "w") as f:
        f.write(f"# {title}\n\n{goal}\n" if goal else f"# {title}\n")
    set_private(project, cid, private)
    log(project, cid, "status", "opened" + (f": {goal}" if goal else ""), session)
    return get(project, cid)


def list_cases(project):
    out = []
    for p in sorted(glob.glob(os.path.join(cases_dir(project), "*", "case.json"))):
        d = core.load(p)
        if d:
            d["project"] = project
            out.append(d)
    return sorted(out, key=lambda c: c.get("updated", ""), reverse=True)


def timeline(project, cid, limit=None):
    out = []
    try:
        for line in open(os.path.join(case_dir(project, cid), "timeline.jsonl")):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return out[-limit:] if limit else out


def log(project, cid, kind, text, session=None):
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    e = {"time": now(), "kind": kind, "text": text.strip()}
    if session:
        e["session"] = session
    with open(os.path.join(case_dir(project, cid), "timeline.jsonl"), "a") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")
    c = get(project, cid)
    if c:
        save(project, c)
    return e


def set_status(project, cid, status, outcome=None, session=None):
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    c = get(project, cid)
    c["status"] = status
    if outcome:
        c["outcome"] = outcome
    save(project, c)
    log(project, cid, "status", status + (f": {outcome}" if outcome else ""), session)


def set_private(project, cid, private):
    c = get(project, cid)
    c["private"] = bool(private)
    save(project, c)
    gi = os.path.join(case_dir(project, cid), ".gitignore")
    if private:
        with open(gi, "w") as f:
            f.write("# private case: kept out of git and out of the knowledge base\n*\n")
    elif os.path.exists(gi):
        os.remove(gi)


def add_session(project, cid, session):
    c = get(project, cid)
    if c and session and session not in c.get("sessions", []):
        c.setdefault("sessions", []).append(session)
        save(project, c)
        return True
    return False


def notes(project, cid):
    try:
        return open(os.path.join(case_dir(project, cid), "notes.md")).read()
    except OSError:
        return ""


def append_notes(project, cid, text):
    with open(os.path.join(case_dir(project, cid), "notes.md"), "a") as f:
        f.write("\n" + text.strip() + "\n")


# --- tab link -----------------------------------------------------------------

def of_tab(tab):
    r = core.registry().get(tab or "", {})
    p, c = parse_ref(r.get("case"))
    return (p, c) if p and get(p, c) else (None, None)


def attach(tab, project, cid):
    with core.registry_lock() as reg:
        reg.setdefault(tab, {})["case"] = ref(project, cid) if cid else None
        session = reg[tab].get("session")
    if cid and session:
        add_session(project, cid, session)
    wid = core.window_of(tab)
    if wid:
        c = get(project, cid) if cid else None
        core.tmux("set", "-w", "-t", wid, "@case", c["title"] if c else "")
        if not c:
            core.tmux("set", "-w", "-u", "-t", wid, "@case")


# --- knowledge base -----------------------------------------------------------

def all_projects():
    out = [core.HOME] if os.path.isdir(cases_dir(core.HOME)) else []
    for d in sorted(glob.glob(os.path.join(core.HOME, "*", ".deck", "cases"))):
        out.append(os.path.dirname(os.path.dirname(d)))
    return out


WORD = re.compile(r"[\w-]{3,}", re.UNICODE)


def search(query, limit=8, project=None, include_private=False, also=None):
    """project: only that one; also: a project to add to the home-base ones (the current tab's)"""
    words = {w.lower() for w in WORD.findall(query)}
    hits = []
    projs = [project] if project else all_projects()
    if also and os.path.isdir(cases_dir(also)) and also not in projs:
        projs.append(also)
    for proj in projs:
        for c in list_cases(proj):
            if c.get("private") and not include_private:
                continue
            tl = timeline(proj, c["id"])
            text = " ".join([c.get("title", ""), c.get("goal", ""), c.get("outcome", ""),
                             notes(proj, c["id"]), *(e["text"] for e in tl)]).lower()
            score = sum(text.count(w) for w in words)
            score += 5 * sum(w in c.get("title", "").lower() for w in words)
            if score:
                hits.append((score, c, tl))
    hits.sort(key=lambda h: -h[0])
    return [{"score": s, "case": c, "decisions": [e for e in tl if e["kind"] in ("decision", "finding")][-5:]}
            for s, c, tl in hits[:limit]]


def brief(project, cid, timeline_items=12):
    """compact markdown of a case, for an agent (SessionStart) or the user"""
    c = get(project, cid)
    if not c:
        return ""
    lines = [f"## Case: {c['title']}  ({c['status']}{', private' if c.get('private') else ''})",
             f"id {c['id']} in {project}"]
    if c.get("goal"):
        lines.append(f"Goal: {c['goal']}")
    if c.get("outcome"):
        lines.append(f"Outcome: {c['outcome']}")
    tl = timeline(project, cid, timeline_items)
    if tl:
        lines.append("Recent timeline:")
        lines += [f"- {e['time']} [{e['kind']}] {e['text']}" for e in tl]
    n = notes(project, cid).strip()
    if n and n.count("\n") > 1:
        lines.append("Notes (notes.md):")
        lines.append(n[-1500:])
    return "\n".join(lines)
