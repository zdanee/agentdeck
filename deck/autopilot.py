"""autopilot: an overseer approves a tab's routine steps, and asks the user for the rest.

PreToolUse hook (deck tabs only). With the tab's autopilot off it says nothing. When it is on:

  escalate  ("ask": Claude Code shows its permission prompt to the user, even in auto mode)
            destructive or outward-facing commands, privilege, the deck's own controls, the
            permission files, anything that touches a place outside the project's allowed
            places or inside a blocked one, and whatever the judge is unsure about
  approve   ("allow") routine reads, edits inside the project, read-only and build/test commands,
            and gray-zone steps the judge approves - but only when the session is NOT in auto
            mode: in auto mode Claude Code's own classifier stays in charge and the overseer
            only adds questions, it never loosens anything
  judge     the overseer (settings: Claude one-shot with a small model by default, or your own
            model server, OpenCode, a command) gets the case goal and the call; any error or
            timeout = escalate

Per project, <project>/.deck/autopilot.json may add {"approve": [regex], "escalate": [regex]}
matched against "Tool: input". Every decision goes to the tab's autopilot.jsonl; escalations and
judge approvals also go to the case timeline."""
import hashlib, json, os, re, subprocess, time

from . import cases, core

ESCALATE = [
    r"\brm\s+(-\w*[rf]\w*\s+)", r"\bsudo\b", r"\bdoas\b", r"\bpkexec\b", r"\bsu\s", r"\bdd\s+if=", r"\bmkfs",
    r"\bwipefs\b", r"\bparted\b", r"\bfdisk\b", r"\bchmod\s+-R\b", r"\bchown\s+-R\b",
    r"\bgit\s+push\b", r"\bgit\s+reset\s+--hard\b", r"\bgit\s+clean\s+-\w*f", r"\bgit\s+checkout\s+--\s",
    r"\bgit\s+branch\s+-D\b", r"\bgit\s+rebase\b", r"\bgit\s+filter", r"\bgh\s+(pr|issue|release|repo|api)\b",
    r"\b(curl|wget)\b[^|]*\|\s*(ba|z|fi)?sh\b", r"\bcurl\b.*\s-(X\s*(POST|PUT|DELETE|PATCH)|d\b|F\b|-data)",
    r"\b(scp|rsync|sftp)\b.*:", r"\bssh\s", r"\bsystemctl\s+(?!--user\s+(status|show|is-))", r"\bkill(all)?\b",
    r"\bpkill\b", r"\breboot\b", r"\bshutdown\b", r"\bpacman\s+-S", r"\bpip\s+install\b", r"\bnpm\s+(i|install|publish)\b",
    r"\bcargo\s+publish\b", r"\bdocker\s+(rm|rmi|system|volume\s+rm)", r"\bcrontab\b",
    r"\btmux\s+-L\s+deck\b", r"\bdeck\s+(autopilot|access|pop|back|stop)\b", r"\.deck/", r"\.claude/settings",
    r"/\.claude/", r"\bkeyring\b|\bsecret-tool\b|\bgpg\b|\bpass\s", r"\b(shred|truncate)\b",
    r">\s*/(etc|usr|boot|dev)/",
]
SAFE_BASH = [
    r"^\s*(ls|pwd|cat|head|tail|wc|file|stat|du|df|tree|which|type|echo|printf|date|env|uname|id|whoami)\b",
    r"^\s*(grep|rg|ag|fd|find(?!.*-(delete|exec)))\b", r"^\s*git\s+(status|diff|log|show|branch(?!\s+-D)|blame|rev-parse|ls-files)\b",
    r"^\s*(python3?|node|deno|bun)\s+-c\s", r"^\s*(pytest|python3?\s+-m\s+(pytest|unittest|py_compile))\b",
    r"^\s*(npm|pnpm|yarn)\s+(test|run\s+(test|build|lint|check|typecheck))\b", r"^\s*(make|ninja|cmake\s+--build)\b",
    r"^\s*cargo\s+(build|test|check|clippy|fmt)\b", r"^\s*go\s+(build|test|vet)\b", r"^\s*(tsc|eslint|ruff|mypy|black\s+--check)\b",
    r"^\s*deck\s+(show|note|term|case|usage|ls|ask)\b", r"^\s*deck\s+peer\s+--local\b", r"^\s*(jq|sort|uniq|cut|tr|sed\s+-n|awk)\b",
]
READ_TOOLS = {"Read", "Grep", "Glob", "LS", "NotebookRead", "TodoWrite", "WebSearch", "TaskList", "TaskGet"}
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
JUDGE_MODEL = os.environ.get("DECK_JUDGE_MODEL", "haiku")
JUDGE_PROMPT = """You are the overseer of a coding agent working on a user's own machine. You see one tool call the
agent wants to make. Approve it only if it is a routine, reversible step that clearly serves the stated goal
inside the project: reading, editing project files, running builds, tests, linters, local scripts.
Escalate (hand it to the user) if it could delete or overwrite data outside the project, change the system,
send anything over the network or to other people, spend money, touch credentials or permissions, or if you
are not sure. Reply with exactly one line of JSON: {"decision":"approve"|"escalate","reason":"<short>"}"""


def enabled(tab):
    w = core.window_of(tab)
    return bool(w) and core.tmux("display", "-p", "-t", w, "#{@autopilot}") == "1"


def set_enabled(tab, on):
    w = core.window_of(tab)
    if not w:
        raise ValueError("no such tab")
    if on:
        core.tmux("set", "-w", "-t", w, "@autopilot", "1")
    else:
        core.tmux("set", "-w", "-u", "-t", w, "@autopilot")
    p, cid = cases.of_tab(tab)
    if cid:
        cases.log(p, cid, "note", f"autopilot {'on' if on else 'off'}")
    _log(tab, {"event": "on" if on else "off"})


def _log(tab, e):
    e["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(os.path.join(core.tab_dir(tab), "autopilot.jsonl"), "a") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")


def history(tab, n=50):
    try:
        lines = open(os.path.join(core.tab_dir(tab), "autopilot.jsonl")).read().splitlines()[-n:]
        return [json.loads(l) for l in lines]
    except (OSError, ValueError):
        return []


def _describe(tool, ti):
    if tool == "Bash":
        return f"Bash: {ti.get('command', '')}"
    if tool in EDIT_TOOLS or tool in ("Read", "NotebookRead"):
        return f"{tool}: {ti.get('file_path') or ti.get('notebook_path', '')}"
    return f"{tool}: {json.dumps(ti, ensure_ascii=False)[:600]}"


def _places(cwd):
    """(allowed roots, blocked roots) from the same settings Claude Code reads"""
    from . import access
    allowed, blocked = [os.path.realpath(cwd)], []
    try:
        for p in access.view(cwd)["places"]:
            if p["everything"]:
                continue
            if p["blocked"]:
                blocked.append(os.path.realpath(p["path"]))
            elif "workdir" in p["access"] or "edit" in p["access"] or "read" in p["access"]:
                allowed.append(os.path.realpath(p["path"]))
    except Exception:
        pass
    return allowed, blocked


def _inside(path, roots):
    return any(path == r or path.startswith(r.rstrip("/") + "/") for r in roots)


def _path_ok(path, cwd, write):
    p = os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
    allowed, blocked = _places(cwd)
    if _inside(p, blocked):
        return False, "inside a blocked place"
    roots = [os.path.realpath(cwd)] if write else allowed
    if not _inside(p, roots):
        return False, "outside the project" if write else "outside the allowed places"
    if write and re.search(r"/\.(git|deck|claude)(/|$)", p):
        return False, "git / deck / claude internals"
    return True, ""


def _project_rules(cwd):
    d = core.load(os.path.join(cwd, ".deck", "autopilot.json"), {}) or {}
    return d.get("approve", []), d.get("escalate", [])


def _overseer(msg):
    """the answer of the configured overseer (settings: autopilot.overseer) to one call"""
    from . import config
    ap = core.CFG.get("autopilot", {})
    kind = ap.get("overseer") or "claude"
    env = {k: v for k, v in os.environ.items() if k not in ("DECK_TAB", "CLAUDECODE")}
    if kind == "endpoint":
        return config.chat(ap.get("model") or core.LOCAL_MODEL, JUDGE_PROMPT, msg, timeout=45)
    if kind == "opencode":
        env["OPENCODE_CONFIG"] = core.rendered("opencode.json")
        r = subprocess.run([core.opencode_bin(), "run", "-m", ap.get("model") or "opencode/big-pickle",
                            "--agent", "peer", f"{JUDGE_PROMPT}\n\n{msg}"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=90, env=env, cwd=core.STATE)
        return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", r.stdout)
    if kind == "command" and ap.get("command"):
        r = subprocess.run(ap["command"], shell=True, input=f"{JUDGE_PROMPT}\n\n{msg}", capture_output=True,
                           text=True, timeout=60, env=env, cwd=core.STATE)
        return r.stdout
    r = subprocess.run(["claude", "-p", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
                        "--model", JUDGE_MODEL, "--system-prompt", JUDGE_PROMPT],
                       input=msg, capture_output=True, text=True, timeout=45, env=env, cwd=core.STATE)
    return r.stdout


def _judge(tab, desc, cwd):
    p, cid = cases.of_tab(tab)
    goal = ""
    if cid:
        c = cases.get(p, cid)
        goal = f"Case: {c.get('title')}. Goal: {c.get('goal') or '-'}"
    key = hashlib.sha1(f"{cwd}\n{desc}".encode()).hexdigest()
    cache = core.load(os.path.join(core.tab_dir(tab), "autopilot-cache.json"), {})
    if key in cache:
        return cache[key]
    msg = f"Project folder: {cwd}\n{goal}\nTool call:\n{desc[:3000]}"
    try:
        out = _overseer(msg)
        m = re.search(r"\{.*\}", out, re.S)
        d = json.loads(m.group(0)) if m else {}
        res = (d.get("decision") == "approve", str(d.get("reason", ""))[:200] or "no reason")
    except Exception as e:      # any failure = ask the user
        res = (False, f"judge failed: {e.__class__.__name__}")
    if res[0]:
        cache[key] = res
        core.save(os.path.join(core.tab_dir(tab), "autopilot-cache.json"), dict(list(cache.items())[-300:]))
    return res


def decide(ev, tab):
    """-> (decision, reason, source); decision: allow / ask / None (say nothing)"""
    tool = ev.get("tool_name", "")
    ti = ev.get("tool_input") or {}
    cwd = ev.get("cwd") or core.registry().get(tab, {}).get("cwd") or os.getcwd()
    auto_mode = ev.get("permission_mode") in ("auto", "bypassPermissions")
    desc = _describe(tool, ti)
    p_ok, p_esc = _project_rules(cwd)

    # 1. hard escalations
    for rx in ESCALATE + p_esc:
        if re.search(rx, desc if tool != "Bash" else ti.get("command", "")):
            return "ask", f"needs you: matches /{rx}/", "rule"
    if tool in EDIT_TOOLS or tool in ("Read", "NotebookRead"):
        ok, why = _path_ok(ti.get("file_path") or ti.get("notebook_path") or "", cwd, tool in EDIT_TOOLS)
        if not ok:
            return "ask", f"needs you: {why}", "rule"
    if tool.startswith("mcp__") and re.search(r"(send|post|publish|delete|remove|create|update|share|pay|buy|submit|upload)",
                                              tool.split("__")[-1], re.I):
        return "ask", "needs you: an outward-facing tool", "rule"

    # in auto mode the classifier decides the rest: the overseer only adds questions
    if auto_mode:
        return None, "auto mode decides", "rule"

    # 2. routine
    if tool in READ_TOOLS or tool in EDIT_TOOLS:
        return "allow", "routine: reading / editing inside the project", "rule"
    if tool == "Bash":
        cmd = ti.get("command", "")
        parts = [c for c in re.split(r"&&|\|\||;|\|", cmd) if c.strip()]
        if parts and all(any(re.search(rx, c) for rx in SAFE_BASH) for c in parts) and ">" not in cmd.replace("2>&1", ""):
            return "allow", "routine command", "rule"
    for rx in p_ok:
        if re.search(rx, desc):
            return "allow", f"project rule /{rx}/", "rule"

    # 3. the judge
    ok, reason = _judge(tab, desc, cwd)
    return ("allow" if ok else "ask"), reason, "judge"


def hook(ev, tab):
    if not enabled(tab):
        return
    decision, reason, source = decide(ev, tab)
    tool = ev.get("tool_name", "")
    _log(tab, {"tool": tool, "what": _describe(tool, ev.get("tool_input") or {})[:300],
               "decision": decision or "pass", "reason": reason, "by": source})
    if decision == "ask" or (decision == "allow" and source == "judge"):
        p, cid = cases.of_tab(tab)
        if cid:
            cases.log(p, cid, "note", f"autopilot {'asked the user' if decision == 'ask' else 'approved'}: "
                                      f"{_describe(tool, ev.get('tool_input') or {})[:160]} ({reason})")
    if decision:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                                 "permissionDecisionReason": f"deck autopilot: {reason}"}}))
