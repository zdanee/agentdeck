"""Claude usage limits, who spends them, and whether they last until the reset.

limits    Claude Code gives the status-line command rate_limits.five_hour / seven_day
          {used_percentage, resets_at}; deck tabs record them (hooks.statusline) in
          ~/claude/.deck/usage/<session>.json and samples in usage/history.jsonl.
shares    every assistant message in ~/.claude/projects/*/*.jsonl has a timestamp, model and token
          usage. Tokens are weighted (input 1, output 5, cache write 1.25 (5m) / 2 (1h), cache read
          0.1) and turned into dollars per model with a price calibrated from the transcripts'
          own cost-state records. Shares are of that cost inside the window, so they are estimates:
          the limit itself is the percentage Claude Code reports.
pace      5 h: recent rate (last 30 min of samples, else the window average) -> ETA to 100 %
          vs. the reset. 7 d: used % vs. the even pace (elapsed / 7 days)."""
import glob, json, os, time
from datetime import datetime

from . import claude, core

USAGE = os.path.join(core.STATE, "usage")
HISTORY = os.path.join(USAGE, "history.jsonl")
PROJECTS = os.path.join(claude.CLAUDE, "projects")
W5, W7 = 5 * 3600, 7 * 86400


def units(u):
    """weighted token units of one usage record"""
    cc = u.get("cache_creation") or {}
    c1h = cc.get("ephemeral_1h_input_tokens", 0) or 0
    c5m = cc.get("ephemeral_5m_input_tokens")
    if c5m is None:
        c5m = (u.get("cache_creation_input_tokens", 0) or 0) - c1h
    return ((u.get("input_tokens", 0) or 0) + 5 * (u.get("output_tokens", 0) or 0) + 1.25 * c5m + 2 * c1h
            + 0.1 * (u.get("cache_read_input_tokens", 0) or 0))


def _mu_units(m):
    return (m.get("inputTokens", 0) + 5 * m.get("outputTokens", 0)
            + 1.25 * m.get("cacheCreationEphemeral5mInputTokens", m.get("cacheCreationInputTokens", 0))
            + 2 * m.get("cacheCreationEphemeral1hInputTokens", 0) + 0.1 * m.get("cacheReadInputTokens", 0))


# --- limits ---------------------------------------------------------------------

def latest():
    """newest status-line record that carries rate limits"""
    best = None
    for f in glob.glob(os.path.join(USAGE, "*.json")):
        d = core.load(f)
        if d and d.get("rate_limits") and (not best or d.get("_seen", 0) > best.get("_seen", 0)):
            best = d
    return best


def record_sample(ev):
    """append (t, 5h %, 7d %) when the numbers change (called from the status-line hook)"""
    rl = ev.get("rate_limits") or {}
    if not rl:
        return
    s = {"t": round(time.time()), "h5": rl.get("five_hour", {}).get("used_percentage"),
         "r5": rl.get("five_hour", {}).get("resets_at"), "d7": rl.get("seven_day", {}).get("used_percentage"),
         "r7": rl.get("seven_day", {}).get("resets_at")}
    last = None
    try:
        with open(HISTORY, "rb") as f:
            f.seek(max(0, os.path.getsize(HISTORY) - 400))
            last = json.loads(f.read().decode().strip().splitlines()[-1])
    except (OSError, ValueError, IndexError):
        pass
    if last and all(last.get(k) == s[k] for k in ("h5", "r5", "d7", "r7")):
        return
    with open(HISTORY, "a") as f:
        f.write(json.dumps(s) + "\n")


def samples(since):
    out = []
    try:
        for line in open(HISTORY):
            try:
                s = json.loads(line)
            except ValueError:
                continue
            if s["t"] >= since:
                out.append(s)
    except OSError:
        pass
    return out


# --- transcripts -----------------------------------------------------------------

class Ledger:
    """incremental reader of all transcripts: (time, session, model, units) per message"""

    def __init__(self):
        self.files = {}        # path -> [offset, session, title]
        self.rows = []         # (t, session, model, units)
        self.cal = {}          # model -> (cost, units) from cost-state records

    def scan(self, horizon=W7 + 3600):
        cut = time.time() - horizon
        for f in glob.glob(os.path.join(PROJECTS, "*", "*.jsonl")):
            try:
                st = os.stat(f)
            except OSError:
                continue
            if st.st_mtime < cut:
                continue
            off = self.files.get(f, [0])[0]
            if st.st_size < off:
                off = 0
            if st.st_size == off:
                continue
            sid = os.path.basename(f)[:-6]
            with open(f, "rb") as fh:
                fh.seek(off)
                data = fh.read()
            end = data.rfind(b"\n") + 1
            for line in data[:end].splitlines():
                if b'"usage"' not in line and b'"cost-state"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("type") == "assistant":
                    m = d.get("message") or {}
                    u = m.get("usage")
                    ts = d.get("timestamp")
                    if not u or not ts:
                        continue
                    try:
                        t = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
                    except ValueError:
                        continue
                    if t >= cut:
                        self.rows.append((t, d.get("sessionId") or sid, m.get("model", "?"), units(u)))
                elif d.get("type") == "cost-state":
                    for model, mu in (d.get("modelUsage") or {}).items():
                        un = _mu_units(mu)
                        if un > 1e5 and mu.get("costUSD"):
                            self.cal[model] = (mu["costUSD"], un)
            self.files[f] = [off + end]
        self.rows = [r for r in self.rows if r[0] >= cut]

    def price(self, model):
        if model in self.cal:
            c, u = self.cal[model]
            return c / u
        known = [c / u for c, u in self.cal.values()]
        return max(known) if known else 5e-6

    def costs(self, since):
        """session -> dollars since a time"""
        out = {}
        for t, sid, model, un in self.rows:
            if t >= since:
                out[sid] = out.get(sid, 0) + un * self.price(model)
        return out


_ledger = Ledger()


# --- the report ----------------------------------------------------------------------

def _fmt_dur(s):
    s = int(max(0, s))
    if s >= 86400:
        return f"{s // 86400}d {s % 86400 // 3600}h"
    if s >= 3600:
        return f"{s // 3600}h {s % 3600 // 60:02d}m"
    return f"{s // 60}m"


def titles():
    """session id -> (title, deck tab title or None, live)"""
    out = {}
    live = {d["sessionId"]: d for d in claude.live_sessions().values()}
    tabs = {r.get("session"): r for r in core.registry().values() if r.get("session")}
    for sid, d in live.items():
        f = glob.glob(os.path.join(PROJECTS, "*", f"{sid}.jsonl"))
        t = claude.title_of(f[0]) if f else None
        out[sid] = (t or d.get("name") or sid[:8], tabs.get(sid, {}).get("title"), True)
    return out, live, tabs


def report():
    now = time.time()
    rec = latest()
    rl = (rec or {}).get("rate_limits") or {}
    h5, d7 = rl.get("five_hour") or {}, rl.get("seven_day") or {}
    rep = {"now": now, "age": now - rec["_seen"] if rec else None, "five_hour": None, "seven_day": None,
           "sessions": [], "warnings": []}
    _ledger.scan()

    if h5.get("resets_at"):
        reset, pct = h5["resets_at"], h5.get("used_percentage") or 0
        start = reset - W5
        if reset < now:                       # window already rolled over: last value is stale
            pct, start, reset = 0, now, now + W5
        el = max(60, now - start)
        rate = pct / el                        # % per second, window average
        recent = [s for s in samples(now - 1800) if s.get("r5") == h5["resets_at"] and s.get("h5") is not None]
        if len(recent) >= 2 and recent[-1]["t"] - recent[0]["t"] >= 300:
            rate = max(0, (recent[-1]["h5"] - recent[0]["h5"]) / (recent[-1]["t"] - recent[0]["t"]))
        eta = (100 - pct) / rate if rate > 0 else None
        # early in a window the pace is noise: warn only from 20 % or after the first hour
        status = "green"
        if eta is not None and eta < reset - now and (pct >= 20 or el >= 3600):
            status = "red" if pct >= 50 and (reset - now - eta) > 1800 else "amber"
        rep["five_hour"] = {"pct": pct, "resets_at": reset, "reset_in": reset - now, "reset_in_text": _fmt_dur(reset - now),
                            "eta": eta, "eta_text": _fmt_dur(eta) if eta else None, "status": status,
                            "rate_per_hour": rate * 3600}
        if status != "green":
            rep["warnings"].append(f"5-hour limit: at this pace it runs out in {_fmt_dur(eta)}, "
                                   f"{_fmt_dur(reset - now - eta)} before the reset")
    if d7.get("resets_at"):
        reset, pct = d7["resets_at"], d7.get("used_percentage") or 0
        start = reset - W7
        el = max(3600, now - start)
        even = 100 * el / W7
        projected = pct * W7 / el
        status = "green" if pct <= even * 1.1 else ("amber" if projected < 115 else "red")
        rep["seven_day"] = {"pct": pct, "resets_at": reset, "reset_in": reset - now, "reset_in_text": _fmt_dur(reset - now),
                            "even_pct": even, "projected": projected, "status": status,
                            "runs_out_in": _fmt_dur((100 - pct) / (pct / el)) if pct > 0 and projected > 100 else None}
        if status != "green":
            rep["warnings"].append(f"weekly limit: {pct:.0f}% used, an even pace would be {even:.0f}%; "
                                   f"at this pace you reach {projected:.0f}% by the reset")

    # who spends it
    names, live, tabs = titles()
    c5 = _ledger.costs(now - W5) if not rep["five_hour"] else _ledger.costs(rep["five_hour"]["resets_at"] - W5)
    c7 = _ledger.costs(rep["seven_day"]["resets_at"] - W7) if rep["seven_day"] else _ledger.costs(now - W7)
    t5, t7 = sum(c5.values()) or 1, sum(c7.values()) or 1
    for sid in sorted(set(c5) | set(c7), key=lambda s: -c5.get(s, 0) - c7.get(s, 0) / 100):
        name, tab, is_live = names.get(sid, (None, None, False))
        if not name:
            f = glob.glob(os.path.join(PROJECTS, "*", f"{sid}.jsonl"))
            name = (claude.title_of(f[0]) if f else None) or sid[:8]
        rep["sessions"].append({"session": sid, "title": name, "tab": tab, "live": is_live,
                                "share5": c5.get(sid, 0) / t5, "share7": c7.get(sid, 0) / t7,
                                "cost5": c5.get(sid, 0), "cost7": c7.get(sid, 0)})
    rep["sessions"] = [s for s in rep["sessions"] if s["share5"] >= 0.005 or s["share7"] >= 0.005][:25]
    seen = {}
    for s in rep["sessions"]:
        seen[s["title"]] = seen.get(s["title"], 0) + 1
    for s in rep["sessions"]:
        if seen[s["title"]] > 1:
            s["title"] += f" ·{s['session'][:6]}"
    return rep


def short_line(rep=None):
    """for the tmux bar: '5h 6% ✓ · wk 33%'"""
    rep = rep or report()
    parts = []
    col = {"green": "colour114", "amber": "colour214", "red": "colour203"}
    if rep["five_hour"]:
        h = rep["five_hour"]
        parts.append(f"#[fg={col[h['status']]}]5h {h['pct']:.0f}%#[fg=colour245] ↻{h['reset_in_text']}")
    if rep["seven_day"]:
        w = rep["seven_day"]
        parts.append(f"#[fg={col[w['status']]}]wk {w['pct']:.0f}%")
    if rep["age"] and rep["age"] > 1800:
        parts.append("#[fg=colour245](old)")
    return " ".join(parts)
