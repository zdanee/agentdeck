"""import projects and sessions from a Markdown list (deck import FILE.md, or the setup wizard)

    ## Projects                       folders to list on the home tab
    - ~/code/website
    - /srv/api — Backend API

    ## Sessions                       tabs to open
    - ~/code/website — Landing page           continues the folder's newest Claude session
    - ~/code/api 3f2c1a7e-0b4d-4c4e-9a51-2f0e8d1b6c77 — Fix auth     resumes that session
    - ~/code/tools [opencode] — Cleanup       agent: [claude] [opencode] [local]
    - ~/code/new [new] — Fresh start          a new session

Sections are recognised by their heading (projects / folders, sessions / tabs); anything else in
the file is ignored. A path is the first word starting with ~ or / (backticks are fine); the title
follows " — ", " -- " or " - ". Folders that do not exist are skipped and reported."""
import glob, json, os, re

from . import config

UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")


def parse(text):
    """-> {"projects": [{path, title}], "sessions": [{path, title, session, agent, new}], "skipped": [line]}"""
    out = {"projects": [], "sessions": [], "skipped": []}
    section = None
    for line in text.splitlines():
        h = re.match(r"^\s*#+\s*(.+?)\s*$", line)
        if h:
            name = h.group(1).lower()
            section = ("projects" if re.search(r"project|folder", name) else
                       "sessions" if re.search(r"session|tab", name) else None)
            continue
        item = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$", line)
        if not item or not section:
            continue
        body = item.group(1).replace("`", "")
        m = re.search(r"(?:^|\s)([~/][^\s]*)", body)
        if not m:
            out["skipped"].append(line.strip())
            continue
        path = os.path.abspath(os.path.expanduser(m.group(1).rstrip(",;:")))
        title = ""
        t = re.split(r"\s+(?:—|--|-)\s+", body, maxsplit=1)
        if len(t) == 2:
            title = t[1].strip()
        tags = set(re.findall(r"\[(\w+)\]", body.lower()))
        if not os.path.isdir(path):
            out["skipped"].append(f"{line.strip()}   (no such folder)")
            continue
        if section == "projects":
            out["projects"].append({"path": path, "title": title})
        else:
            sid = UUID.search(body)
            agent = next((a for a in ("opencode", "local", "claude") if a in tags), "claude")
            out["sessions"].append({"path": path, "title": title, "session": sid.group(0) if sid else None,
                                    "agent": agent, "new": "new" in tags})
    return out


def newest_session(cwd):
    """id of the folder's newest Claude session that can be resumed (None if there is none)"""
    from . import claude
    files = sorted(glob.glob(os.path.join(claude.project_dir(cwd), "*.jsonl")), key=os.path.getmtime, reverse=True)
    for f in files:
        if os.path.getsize(f) > 200:
            return os.path.basename(f)[:-6]
    return None


def apply(parsed, open_tabs=True):
    """add the projects to the settings and open the sessions as tabs; returns a short report"""
    from . import core
    cfg = config.load()
    known = set(cfg["projects"])
    added = 0
    for p in parsed["projects"] + [{"path": s["path"]} for s in parsed["sessions"]]:
        under_home = p["path"] == core.HOME or p["path"].startswith(core.HOME + os.sep)
        if p["path"] not in known and not under_home:
            cfg["projects"].append(p["path"])
            known.add(p["path"])
            added += 1
    config.save(cfg)
    opened = 0
    if open_tabs and parsed["sessions"]:
        core.ensure_main()
        for s in parsed["sessions"]:
            sid = None if s["new"] or s["agent"] != "claude" else (s["session"] or newest_session(s["path"]))
            core.open_tab(s["path"], resume=sid, title=s["title"] or None, agent=s["agent"], select=False)
            opened += 1
    return f"{added} project folder(s) added, {opened} tab(s) opened, {len(parsed['skipped'])} line(s) skipped"


def claude_folders(limit=40):
    """folders Claude Code has sessions for, newest first: [(cwd, mtime, n_sessions)]"""
    base = os.path.expanduser("~/.claude/projects")
    rows = []
    for d in glob.glob(os.path.join(base, "*")):
        files = sorted(glob.glob(os.path.join(d, "*.jsonl")), key=os.path.getmtime, reverse=True)
        if not files:
            continue
        cwd = None
        for f in files[:3]:
            try:
                with open(f) as fh:
                    for _, line in zip(range(40), fh):
                        c = json.loads(line).get("cwd")
                        if c:
                            cwd = c
                            break
            except (OSError, ValueError):
                continue
            if cwd:
                break
        if cwd and os.path.isdir(cwd):
            rows.append((cwd, os.path.getmtime(files[0]), len(files)))
    rows.sort(key=lambda r: r[1], reverse=True)
    return rows[:limit]


def template():
    """a starting import file: your Claude Code folders as projects, sessions as examples"""
    import time
    rows = claude_folders()
    home = os.path.expanduser("~")
    short = lambda p: "~" + p[len(home):] if p.startswith(home) else p
    lines = ["# Agent Deck import", "",
             "Edit this list, then import it: `deck import FILE.md` (or in `deck setup`).",
             "Folders below come from your Claude Code history (newest first); delete what you don't want.", "",
             "## Projects", ""]
    lines += [f"- {short(c)}" for c, _, _ in rows] or ["- ~/code/example — a folder to list on the home tab"]
    lines += ["", "## Sessions", "",
              "One line = one tab when you import. Without a session id the folder's newest Claude",
              "session continues; [new] starts fresh; [opencode] or [local] picks another agent.", ""]
    for c, mt, n in rows[:5]:
        lines.append(f"<!-- - {short(c)} — last used {time.strftime('%Y-%m-%d', time.localtime(mt))}, {n} session(s) -->")
    return "\n".join(lines) + "\n"
