"""what Claude Code tells us about its sessions.

~/.claude/sessions/<pid>.json   one per running claude: sessionId, cwd, name, status
                                (busy / idle / waiting + waitingFor)
~/.claude/projects/<enc cwd>/<session>.jsonl   transcripts; "ai-title"/"custom-title" lines
"""
import glob, json, os, re

CLAUDE = os.path.expanduser("~/.claude")


def _ppid(pid):
    try:
        return int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def _proc_start(pid):
    try:
        return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def live_sessions():
    """pid -> session info, only for processes that still exist"""
    out = {}
    for f in glob.glob(f"{CLAUDE}/sessions/*.json"):
        try:
            d = json.load(open(f))
        except (OSError, ValueError):
            continue
        pid = d.get("pid")
        if not pid or not d.get("sessionId"):
            continue
        ps = _proc_start(pid)
        if ps is None or (d.get("procStart") and str(d["procStart"]) != ps):
            continue
        out[pid] = d
    return out


def session_under(pane_pid, live=None):
    """the claude session running somewhere below a pane's process"""
    live = live_sessions() if live is None else live
    pane_pid = int(pane_pid)
    for pid, d in live.items():
        p, depth = pid, 0
        while p > 1 and depth < 6:
            if p == pane_pid:
                return d
            p, depth = _ppid(p), depth + 1
    # a tab can also show a background job: `claude attach JOBID` below the pane, the session
    # itself runs elsewhere (kind "bg", jobId)
    job = _attached_job(pane_pid)
    if job:
        for d in live.values():
            if d.get("jobId", "").startswith(job) or (d.get("jobId") and job.startswith(d["jobId"])):
                return d
    return None


def _attached_job(pane_pid, depth=0):
    """the job id of a `claude attach ID` process below pane_pid (a few levels deep)"""
    if depth > 4:
        return None
    try:
        kids = open(f"/proc/{pane_pid}/task/{pane_pid}/children").read().split()
    except OSError:
        return None
    for k in kids:
        try:
            argv = open(f"/proc/{k}/cmdline", "rb").read().split(b"\0")
        except OSError:
            continue
        a = [x.decode(errors="replace") for x in argv if x]
        if len(a) >= 3 and os.path.basename(a[0]) in ("claude", "node") and "attach" in a:
            i = a.index("attach")
            if i + 1 < len(a) and re.fullmatch(r"[0-9a-f]{4,}", a[i + 1]):
                return a[i + 1]
        j = _attached_job(int(k), depth + 1)
        if j:
            return j
    return None


def state_of(d):
    """busy / waiting / idle / none"""
    if not d:
        return "none"
    st = d.get("status") or "idle"
    return "waiting" if st == "waiting" or d.get("waitingFor") else st


def project_dir(cwd):
    return os.path.join(CLAUDE, "projects", re.sub(r"[^A-Za-z0-9]", "-", cwd))


def title_of(path, tail=400_000):
    """last ai/custom title in a transcript"""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - tail))
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    title = None
    for line in data.splitlines():
        if '"custom-title"' in line or '"ai-title"' in line:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            title = d.get("customTitle") or d.get("aiTitle") or title
    return title


def past_sessions(cwd, limit=30):
    """recent transcripts of a folder: [{session, title, mtime}] newest first"""
    files = sorted(glob.glob(os.path.join(project_dir(cwd), "*.jsonl")), key=os.path.getmtime, reverse=True)
    out = []
    for f in files[:limit]:
        if os.path.getsize(f) < 200:
            continue
        out.append({"session": os.path.basename(f)[:-6], "title": title_of(f), "mtime": os.path.getmtime(f)})
    return out
