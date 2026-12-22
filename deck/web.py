"""web interface: http://127.0.0.1:7700 (localhost only, token cookie).

  /                 the page (web/index.html): tabs | terminal | context
  /tty/...          ttyd behind us, on a unix socket only we can reach; one grouped tmux
                    session per browser view (deck web-attach)
  /api/...          state, context items, new / close tabs

safety: bound to 127.0.0.1; every request needs the token cookie (set once from ?t=TOKEN);
Host must be localhost (no DNS rebinding); context content made by agents is served with a
CSP sandbox, so markdown/HTML/SVG from a session can never run script in this page."""
import html, json, os, re, secrets, shutil, socket, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import claude, core, outputs

PORT = int(os.environ.get("DECK_WEB_PORT", "7700"))
WEB = os.path.join(core.CODE, "web")
RUN = os.path.join(core.STATE, "run")
TTYD_SOCK = os.path.join(RUN, "ttyd.sock")
TOKEN_FILE = os.path.join(core.STATE, "web.token")
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
SANDBOX = "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
         ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
         ".webp": "image/webp", ".svg": "image/svg+xml", ".bmp": "image/bmp", ".json": "application/json"}


def token():
    try:
        return open(TOKEN_FILE).read().strip()
    except OSError:
        os.makedirs(core.STATE, exist_ok=True)
        t = secrets.token_urlsafe(24)
        fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.write(fd, t.encode())
        os.close(fd)
        return t


def url():
    return f"http://127.0.0.1:{PORT}/?t={token()}"


# --- data ---------------------------------------------------------------------

def state():
    reg = core.registry()
    tabs = []
    if core.running():
        for w in core.windows():
            tab = w["@deck_id"]
            r = reg.get(tab, {})
            tabs.append({"id": tab, "wid": w["window_id"], "index": int(w["window_index"]),
                         "title": w["@title"] or w["window_name"], "state": w["@state"] or "none",
                         "cwd": r.get("cwd", w["pane_current_path"]), "session": r.get("session"),
                         "count": len(outputs.items(tab)) if tab != "home" else 0,
                         "restart": w["@restart"] == "1", "case": w["@case"], "popped": w["popped"],
                         "color": w["@color"] if re.fullmatch(r"#[0-9a-fA-F]{6}", w["@color"] or "") else ""})
    return {"tabs": tabs, "home": core.HOME, "running": core.running(),
            "goto": core.load(core.GOTO, None)}


def projects():
    from .home import projects as p
    return [{"path": x, "name": os.path.basename(core.HOME) + " (home)" if x == core.HOME else os.path.relpath(x, core.HOME)
             if x.startswith(core.HOME + "/") else x} for x in p()]


def render_text(it, path):
    """markdown / code / text -> a standalone page (served sandboxed)"""
    src = open(path, errors="replace").read(400_000)
    css = ("body{margin:0;padding:14px 18px;background:#0f1720;color:#dbe4ee;font:14px/1.55 system-ui,sans-serif}"
           "pre,code{font:12.5px/1.45 'JetBrains Mono','DejaVu Sans Mono',monospace}"
           "pre{background:#16212d;padding:10px;border-radius:6px;overflow:auto}"
           "a{color:#7cc4ff} table{border-collapse:collapse} td,th{border:1px solid #2b3b4c;padding:3px 8px}"
           "h1,h2,h3{color:#ffd166;margin:.8em 0 .4em} img{max-width:100%}")
    if it["kind"] == "markdown":
        import markdown
        body = markdown.markdown(src, extensions=["fenced_code", "tables", "sane_lists"])
    elif it["kind"] == "code":
        try:
            from pygments import highlight
            from pygments.formatters import HtmlFormatter
            from pygments.lexers import get_lexer_for_filename, TextLexer
            try:
                lexer = get_lexer_for_filename(path)
            except Exception:
                lexer = TextLexer()
            fmt = HtmlFormatter(style="monokai", linenos="table", noclasses=True)
            body = highlight(src, lexer, fmt)
        except ImportError:
            body = f"<pre>{html.escape(src)}</pre>"
    else:
        body = f"<pre>{html.escape(src)}</pre>"
    return f"<!doctype html><meta charset=utf-8><style>{css}</style>{body}"


# --- ttyd ---------------------------------------------------------------------

_ttyd = None


def ttyd_bin():
    """ttyd from PATH, or the static build install.sh puts in ~/.local/bin (not always on a service's PATH)"""
    import shutil
    return shutil.which("ttyd") or shutil.which("ttyd", path=os.path.expanduser("~/.local/bin"))


def start_ttyd():
    global _ttyd
    if not ttyd_bin():
        print("ttyd is not installed: the web page works, but without terminals "
              "(install the ttyd package, or run install.sh again)", flush=True)
        return
    os.makedirs(RUN, mode=0o700, exist_ok=True)
    os.chmod(RUN, 0o700)
    if os.path.exists(TTYD_SOCK):
        os.remove(TTYD_SOCK)
    _ttyd = subprocess.Popen([ttyd_bin(), "-i", TTYD_SOCK, "-b", "/tty", "-W", "-a", "-O",
                              "-t", "fontSize=14", "-t", "disableLeaveAlert=true", "-t", "enableSixel=true",
                              "-t", "titleFixed=Agent Deck",
                              "-t", 'theme={"background":"#0b1118"}',
                              core.DECK, "web-attach"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        if os.path.exists(TTYD_SOCK):
            break
        time.sleep(0.1)


# --- http ---------------------------------------------------------------------

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):
        if os.environ.get("DECK_WEB_LOG"):
            sys.stderr.write("web: " + (fmt % a) + "\n")

    def send(self, code, ctype, body, extra=None):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, data, code=200):
        self.send(code, "application/json", json.dumps(data))

    def authed(self):
        if self.headers.get("Host") not in HOSTS:
            self.send(421, "text/plain", "wrong host")
            return False
        q = parse_qs(urlparse(self.path).query)
        t = token()
        if q.get("t", [""])[0] == t:
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header("Set-Cookie", f"deck={t}; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False
        cookies = dict(c.strip().split("=", 1) for c in (self.headers.get("Cookie") or "").split(";") if "=" in c)
        if secrets.compare_digest(cookies.get("deck", ""), t):
            return True
        self.send(403, "text/html; charset=utf-8",
                  "<h3>Agent Deck</h3><p>Open the link that <code>deck web</code> prints (it carries the token).</p>")
        return False

    # --- ttyd proxy (plain http and the websocket upgrade alike) ---
    def proxy(self):
        try:
            up = socket.socket(socket.AF_UNIX)
            up.connect(TTYD_SOCK)
        except OSError:
            return self.send(502, "text/plain", "ttyd is not running")
        ws = (self.headers.get("Upgrade") or "").lower() == "websocket"
        lines = [f"{self.command} {self.path} HTTP/1.1"]
        for k, v in self.headers.items():
            if k.lower() in ("cookie",) or (not ws and k.lower() == "connection"):
                continue
            lines.append(f"{k}: {v}")
        if not ws:
            lines.append("Connection: close")
        up.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            up.sendall(self.rfile.read(n))
        self.close_connection = True

        def pump_up():
            try:
                while True:
                    b = self.rfile.read1(65536)
                    if not b:
                        break
                    up.sendall(b)
            except OSError:
                pass
            try:
                up.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        if ws:
            threading.Thread(target=pump_up, daemon=True).start()
        try:
            while True:
                b = up.recv(65536)
                if not b:
                    break
                self.wfile.write(b)
                self.wfile.flush()
        except OSError:
            pass
        finally:
            up.close()

    def static(self, rel):
        path = os.path.realpath(os.path.join(WEB, rel))
        if not path.startswith(os.path.realpath(WEB) + os.sep) or not os.path.isfile(path):
            return self.send(404, "text/plain", "not found")
        ext = os.path.splitext(path)[1]
        self.send(200, TYPES.get(ext, "application/octet-stream"), open(path, "rb").read())

    def item(self, tab, n):
        if not re.fullmatch(r"[0-9a-f]{6}", tab or ""):
            return None, None
        for it in outputs.items(tab):
            if str(it["n"]) == n:
                return it, outputs.path_of(tab, it)
        return None, None

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.authed():
            return
        u = urlparse(self.path)
        p = u.path
        q = parse_qs(u.query)
        if p.startswith("/tty/") or p == "/tty":
            return self.proxy()
        if p == "/":
            return self.static("index.html")
        if p.startswith("/static/"):
            return self.static(p[len("/static/"):])
        if p == "/api/state":
            return self.json(state())
        if p == "/api/projects":
            return self.json(projects())
        if p == "/api/sessions":
            cwd = q.get("cwd", [core.HOME])[0]
            return self.json(claude.past_sessions(cwd) if os.path.isdir(cwd) else [])
        if p == "/api/access":
            from . import access
            tab = q.get("tab", [""])[0]
            cwd = core.registry().get(tab, {}).get("cwd") or core.HOME
            v = access.view(cwd)
            wid = core.window_of(tab) if tab not in ("", "home") else None
            v["restart"] = bool(wid and core.tmux("display", "-p", "-t", wid, "#{@restart}") == "1")
            return self.json(v)
        if p == "/api/cases":
            from . import cases
            tab = q.get("tab", [""])[0]
            r = core.registry().get(tab, {})
            project = r.get("cwd") or core.HOME
            linked = cases.of_tab(tab)[1]
            cid = q.get("id", [None])[0]
            out = {"project": project, "linked": linked, "cases": cases.list_cases(project)}
            want = cid or linked
            if want and cases.get(project, want):
                out["case"] = cases.get(project, want)
                out["timeline"] = cases.timeline(project, want)[-60:]
                out["notes"] = cases.notes(project, want)[-6000:]
            return self.json(out)
        if p == "/api/overview":
            from . import overview
            return self.json(overview.snapshot())
        if p == "/api/notifications":
            from . import notify
            return self.json({"open": notify.pending(),
                              "on_the_way": len([n for n in notify.items("answered") if not n["delivered"]])})
        if p == "/api/usage":
            from . import usage
            return self.json(usage.report())
        if p == "/api/items":
            tab = q.get("tab", [""])[0]
            return self.json(outputs.items(tab) if re.fullmatch(r"[0-9a-f]{6}", tab) else [])
        m = re.fullmatch(r"/api/(view|file|preview)/([0-9a-f]{6})/(\d+)", p)
        if m:
            kind, tab, n = m.groups()
            it, path = self.item(tab, n)
            if not it or not os.path.exists(path):
                return self.send(404, "text/plain", "no such item")
            if kind == "view":
                return self.send(200, "text/html; charset=utf-8", render_text(it, path),
                                 {"Content-Security-Policy": SANDBOX})
            if kind == "preview":
                png = outputs.render_model(path, path + ".preview.png", (1200, 900))
                if not png:
                    return self.send(500, "text/plain", "could not render")
                return self.send(200, "image/png", open(png, "rb").read())
            ext = os.path.splitext(path)[1].lower()
            return self.send(200, TYPES.get(ext, "application/octet-stream"), open(path, "rb").read(),
                             {"Content-Security-Policy": SANDBOX})
        self.send(404, "text/plain", "not found")

    def do_POST(self):
        if not self.authed():
            return
        if self.headers.get("X-Deck") != "1":
            return self.send(403, "text/plain", "missing header")
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.send(400, "text/plain", "bad json")
        p = urlparse(self.path).path
        if p == "/api/new":
            cwd = body.get("cwd") or core.HOME
            if not os.path.isdir(cwd):
                return self.json({"error": f"no such folder: {cwd}"}, 400)
            core.ensure_main()
            agent = body.get("agent") if body.get("agent") in core.AGENTS else "claude"
            title = body.get("title")
            if agent != "claude" and not title:
                title = f"{os.path.basename(cwd)} · {'OpenCode' if agent == 'opencode' else 'local model'}"
            tab = core.open_tab(cwd, resume=body.get("resume") if agent == "claude" else None, title=title,
                                select=False, agent=agent)
            return self.json({"tab": tab, "wid": core.window_of(tab)})
        if p == "/api/close":
            wid = body.get("wid", "")
            if not re.fullmatch(r"@\d+", wid) or core.tmux("display", "-p", "-t", wid, "#{@deck_id}") == "home":
                return self.json({"error": "cannot close that"}, 400)
            from .cli import cmd_close
            cmd_close([wid])
            return self.json({"ok": True})
        if p == "/api/access":
            from . import access
            tab = body.get("tab", "")
            cwd = core.registry().get(tab, {}).get("cwd") or core.HOME
            op = body.get("op")
            try:
                if op == "grant":
                    folder = os.path.expanduser(body.get("folder", ""))
                    if not os.path.isabs(folder):
                        return self.json({"error": "enter a full folder path"}, 400)
                    access.grant(cwd, folder, body.get("level"), body.get("scope", "local"))
                elif op == "revoke":
                    access.revoke(cwd, body.get("path"), body.get("scope"))
                elif op == "block":
                    access.set_block(cwd, bool(body.get("value")))
                else:
                    return self.json({"error": "unknown op"}, 400)
            except (ValueError, OSError) as e:
                return self.json({"error": str(e)}, 400)
            return self.json({"ok": True})
        if p == "/api/case":
            from . import cases
            tab = body.get("tab", "")
            r = core.registry().get(tab, {})
            project = r.get("cwd") or core.HOME
            session = r.get("session")
            op, cid = body.get("op"), body.get("id")
            try:
                if op == "new":
                    title = (body.get("title") or "").strip()
                    if not title:
                        return self.json({"error": "give the case a title"}, 400)
                    c = cases.create(project, title, body.get("goal", ""), bool(body.get("private")), session)
                    if tab and tab != "home":
                        cases.attach(tab, project, c["id"])
                    return self.json({"ok": True, "id": c["id"]})
                if not cid or not cases.get(project, cid):
                    return self.json({"error": "no such case"}, 404)
                if op == "link":
                    cases.attach(tab, project, cid)
                elif op == "log":
                    cases.log(project, cid, body.get("kind", "note"), body.get("text", ""), session)
                elif op == "status":
                    cases.set_status(project, cid, body.get("status"), body.get("outcome"), session)
                elif op == "private":
                    cases.set_private(project, cid, bool(body.get("value")))
                else:
                    return self.json({"error": "unknown op"}, 400)
            except ValueError as e:
                return self.json({"error": str(e)}, 400)
            return self.json({"ok": True})
        if p in ("/api/answer", "/api/prompt"):
            from . import overview
            tab = body.get("tab", "")
            if not re.fullmatch(r"[0-9a-f]{6}", tab):
                return self.json({"error": "no such tab"}, 400)
            try:
                if p == "/api/answer":
                    overview.answer(tab, str(body.get("key", "")))
                else:
                    overview.prompt(tab, str(body.get("text", ""))[:20000])
            except ValueError as e:
                return self.json({"error": str(e)}, 409)
            return self.json({"ok": True})
        if p == "/api/notify":
            from . import notify
            nid = str(body.get("id", ""))
            if not re.fullmatch(r"[0-9a-f]{8}", nid):
                return self.json({"error": "no such question"}, 400)
            try:
                if body.get("action") == "dismiss":
                    notify.dismiss(nid)
                else:
                    notify.answer(nid, str(body.get("text", "")))
            except ValueError as e:
                return self.json({"error": str(e)}, 409)
            return self.json({"ok": True})
        if p == "/api/remote":
            from . import remote
            tab = body.get("tab", "")
            if not re.fullmatch(r"[0-9a-f]{6}", tab):
                return self.json({"error": "no such tab"}, 400)
            try:
                remote.set_enabled(tab, bool(body.get("on")))
            except ValueError as e:
                return self.json({"error": str(e)}, 409)
            return self.json({"ok": True})
        if p == "/api/autopilot":
            from . import autopilot
            tab = body.get("tab", "")
            if not re.fullmatch(r"[0-9a-f]{6}", tab):
                return self.json({"error": "no such tab"}, 400)
            try:
                autopilot.set_enabled(tab, bool(body.get("on")))
            except ValueError as e:
                return self.json({"error": str(e)}, 400)
            return self.json({"ok": True})
        if p in ("/api/pop", "/api/back"):
            tab = body.get("tab", "")
            if not re.fullmatch(r"[0-9a-f]{6}", tab):
                return self.json({"error": "no such tab"}, 400)
            try:
                core.pop_out(tab) if p == "/api/pop" else core.push_back(tab)
            except (ValueError, RuntimeError) as e:
                return self.json({"error": str(e)}, 400)
            return self.json({"ok": True})
        if p == "/api/restart":
            from . import access
            tab = body.get("tab", "")
            if not re.fullmatch(r"[0-9a-f]{6}", tab):
                return self.json({"error": "no such tab"}, 400)
            try:
                access.restart_agent(tab)
            except (ValueError, RuntimeError) as e:
                return self.json({"error": str(e)}, 400)
            return self.json({"ok": True})
        if p == "/api/open":
            it, path = self.item(body.get("tab"), str(body.get("n")))
            if not it:
                return self.json({"error": "no such item"}, 404)
            cmd = ["f3d", os.path.realpath(path)] if it["kind"] == "model" else ["xdg-open", os.path.realpath(path)]
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return self.json({"ok": True})
        if p == "/api/delete":
            tab = body.get("tab", "")
            if re.fullmatch(r"[0-9a-f]{6}", tab):
                outputs.remove(tab, int(body.get("n", 0)))
            return self.json({"ok": True})
        self.send(404, "text/plain", "not found")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    token()
    start_ttyd()
    print(url(), flush=True)
    try:
        Server(("127.0.0.1", PORT), H).serve_forever()
    finally:
        if _ttyd:
            _ttyd.terminate()
