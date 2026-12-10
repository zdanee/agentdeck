"""Claude Code hooks for deck tabs (loaded with `claude --settings conf/claude-settings.json`,
so they run in deck tabs only). They never block the agent: any failure exits 0 quietly.

post-tool      images the agent looks at go to the tab's context pane: files it Reads, images a
               tool returns (screenshots from MCP tools), image files a shell command just wrote
session-start  the tab's case brief goes into the agent's context"""
import base64, hashlib, json, os, re, sys, time

from . import cases, core, outputs

IMG = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
PATH_RE = re.compile(r"""(?:^|[\s'"=:(])((?:~|/|\./)?[^\s'"<>|;&=:()]*?\.(?:png|jpe?g|gif|webp|bmp))(?=$|[\s'"<>|;&)])""", re.I)


def _seen(tab, key):
    """remember the last few images per tab; True when this one was shown already"""
    p = os.path.join(core.tab_dir(tab), "auto-seen.json")
    seen = core.load(p, [])
    if key in seen:
        return True
    core.save(p, (seen + [key])[-50:])
    return False


def _show_file(tab, path, why):
    try:
        st = os.stat(path)
    except OSError:
        return
    if st.st_size < 64 or st.st_size > 40 << 20:
        return
    if _seen(tab, f"{os.path.realpath(path)}:{st.st_mtime_ns}:{st.st_size}"):
        return
    outputs.add(tab, src=path, kind="image", title=f"{why}: {os.path.basename(path)}")


def _images_in(obj, out):
    """base64 image blocks anywhere in a tool response"""
    if isinstance(obj, dict):
        if obj.get("type") == "image":
            src = obj.get("source") or {}
            data = src.get("data") or obj.get("data")
            mt = src.get("media_type") or obj.get("mimeType") or "image/png"
            if isinstance(data, str) and len(data) > 100:
                out.append((data, mt))
        for v in obj.values():
            _images_in(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _images_in(v, out)


def post_tool(ev, tab):
    name = ev.get("tool_name", "")
    ti = ev.get("tool_input") or {}
    if name == "Read":
        fp = ti.get("file_path", "")
        if fp.lower().endswith(IMG):
            _show_file(tab, fp, "viewed")
        return
    if name == "Bash":
        cmd = ti.get("command", "")
        cwd = ev.get("cwd") or os.getcwd()
        for m in PATH_RE.findall(cmd):
            p = os.path.join(cwd, os.path.expanduser(m)) if not m.startswith("/") else m
            try:
                if time.time() - os.path.getmtime(p) < 120:      # written by this command
                    _show_file(tab, p, "made")
            except OSError:
                pass
        return
    # MCP tools (browser / desktop screenshots): images inside the response
    found = []
    _images_in(ev.get("tool_response"), found)
    for data, mt in found[:4]:
        try:
            raw = base64.b64decode(data)
        except ValueError:
            continue
        h = hashlib.sha1(raw).hexdigest()[:12]
        if _seen(tab, h):
            continue
        ext = {"image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}.get(mt, ".png")
        tmp = os.path.join(core.tab_dir(tab), f"shot-{h}{ext}")
        with open(tmp, "wb") as f:
            f.write(raw)
        short = name.split("__")[-1]
        outputs.add(tab, src=tmp, kind="image", title=f"{short}", name=f"{short}{ext}")
        os.remove(tmp)


def session_start(ev, tab):
    project, cid = cases.of_tab(tab)
    if ev.get("session_id") and cid:
        cases.add_session(project, cid, ev["session_id"])
    if cid:
        ctx = (cases.brief(project, cid) + "\n\nThis tab works on the case above. Log what matters with "
               "`deck case log decision|finding|action|note TEXT`; when done, `deck case status solved --outcome TEXT`.")
    else:
        ctx = ("This deck tab has no case yet. When the work has a goal worth remembering, open one with "
               "`deck case new TITLE --goal TEXT` (see the deck skill); `deck case search WORDS` finds past cases.")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": ctx}}))


def statusline(raw):
    """record what Claude Code reports (limits, context, cost) and print a short status line"""
    ev = json.loads(raw)
    sid = ev.get("session_id") or "unknown"
    d = os.path.join(core.STATE, "usage")
    os.makedirs(d, exist_ok=True)
    ev["_seen"] = time.time()
    tmp = os.path.join(d, f".{sid}.json.new")
    with open(tmp, "w") as f:
        json.dump(ev, f)
    os.replace(tmp, os.path.join(d, f"{sid}.json"))
    from . import usage
    usage.record_sample(ev)
    rl = ev.get("rate_limits") or {}
    parts = [ev.get("model", {}).get("display_name", "")]
    cw = ev.get("context_window") or {}
    if cw.get("used_percentage") is not None:
        parts.append(f"ctx {cw['used_percentage']}%")
    if rl.get("five_hour"):
        parts.append(f"5h {rl['five_hour'].get('used_percentage', 0):.0f}%")
    if rl.get("seven_day"):
        parts.append(f"wk {rl['seven_day'].get('used_percentage', 0):.0f}%")
    print(" · ".join(p for p in parts if p))


def main(which):
    if which == "statusline":       # no DECK_TAB needed, and it must always print
        try:
            statusline(sys.stdin.read())
        except Exception as e:
            print("deck")
        return
    try:
        tab = os.environ.get("DECK_TAB")
        if not tab:
            return
        ev = json.load(sys.stdin)
        if which == "post-tool":
            post_tool(ev, tab)
        elif which == "pre-tool":
            from . import autopilot
            autopilot.hook(ev, tab)
        elif which == "session-start":
            session_start(ev, tab)
    except Exception as e:          # a hook must never break the agent
        try:
            with open(os.path.join(core.STATE, "hook-errors.log"), "a") as f:
                f.write(f"{time.strftime('%F %T')} {which}: {e!r}\n")
        except OSError:
            pass
