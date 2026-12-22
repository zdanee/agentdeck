"""deck setup: the onboarding wizard (also fine to run again later)

  1 Claude     install Claude Code, log in
  2 Projects   the home base folder; import projects and sessions from a Markdown list
  3 Agents     OpenCode; model servers of your own (local or on the network: Ollama, llama.cpp,
               vLLM, LM Studio...), the model of the "own model" agent
  4 Settings   terminal or web by default, the panes of a tab, the shell, the autopilot overseer
  5 Done       save, start the deck

Everything lands in ~/.config/agentdeck/config.json (see deck/config.py)."""
import os, shutil, subprocess, time

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import (Button, Checkbox, DataTable, Footer, Input, Label, RadioButton, RadioSet, Select,
                             Static, TabbedContent, TabPane)

from . import config, core

STEPS = ["claude", "projects", "agents", "settings", "done"]
CLAUDE_INSTALL = "curl -fsSL https://claude.ai/install.sh | bash"
OPENCODE_INSTALL = "curl -fsSL https://opencode.ai/install | bash"
PRESETS = {"ollama": ("ollama", "http://127.0.0.1:11434/v1"), "llamacpp": ("llama-cpp", "http://127.0.0.1:8080/v1"),
           "lmstudio": ("lm-studio", "http://127.0.0.1:1234/v1"), "network": ("office", "http://192.168.1.50:11434/v1")}


def sh(*cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def find(prog, *extra):
    return shutil.which(prog) or next((p for p in extra if os.access(os.path.expanduser(p), os.X_OK)), None)


def val(sel):
    """a Select's value, or "" when nothing is chosen (Textual's blank marker differs by version)"""
    v = sel.value
    return v if isinstance(v, str) else ""


def short(p):
    h = os.path.expanduser("~")
    return "~" + p[len(h):] if p.startswith(h) else p


def default_home():
    for d in ("~/claude", "~/projects", "~/code", "~/src", "~/dev"):
        if os.path.isdir(os.path.expanduser(d)):
            return d
    return "~/projects"


class Setup(App):
    TITLE = "Agent Deck setup"
    CSS = """
    Screen { padding: 0 1; }
    TabbedContent { height: 1fr; }
    TabPane { padding: 1 1 0 1; }
    .h { text-style: bold; color: $accent; margin: 1 0 0 0; }
    .note { color: $text-muted; }
    .row { height: auto; margin: 0 0 1 0; }
    .row Button { margin: 0 1 0 0; }
    .row Input { width: 1fr; }
    .row Label { padding: 1 1 0 0; }
    #status, #oc-status { height: auto; padding: 0 1; border: round $primary; }
    #preview, #ep-result, #summary { height: auto; padding: 0 1; }
    #endpoints { height: 8; }
    #nav { height: 3; dock: bottom; }
    #nav Button { margin: 0 1 0 0; }
    #nav .grow { width: 1fr; }
    #uninstall-box { height: auto; margin: 2 0 1 0; padding: 0 1; border: round $error; }
    #uninstall-box .h { color: $error; }
    #uninstall-plan { height: auto; }
    Select { width: 60; }
    #ep-name { width: 20; } #ep-ctx { width: 12; } #ep-key { width: 28; }
    """
    BINDINGS = [Binding("ctrl+q", "quit", "Quit (settings are saved as you go)"),
                Binding("ctrl+n", "step(1)", "Next"), Binding("ctrl+b", "step(-1)", "Back")]

    def __init__(self, settings=False):
        super().__init__()
        self.settings_mode = settings         # `deck settings` (home's Settings button): no first-run flow
        if settings:
            self.title = "Agent Deck settings"
        self.cfg = config.load()
        if not config.exists():
            self.cfg["home"] = default_home()
        self.parsed = None

    # ------------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        c = self.cfg
        with TabbedContent(id="steps"):
            with TabPane("1 Claude", id="claude"):
                with VerticalScroll():
                    yield Static("Claude Code is the main agent of the deck. Every tab runs one session.", classes="note")
                    yield Static(id="status")
                    with Horizontal(classes="row"):
                        yield Button("Install Claude Code", id="claude-install")
                        yield Button("Log in", id="claude-login", variant="primary")
                        yield Button("Check again", id="claude-check")
                    yield Static(f"Install runs the official installer: {CLAUDE_INSTALL}\n"
                                 "Log in opens Claude's sign-in (a browser link; Pro/Max plan or Console account). "
                                 "An API key works too: set ANTHROPIC_API_KEY in your shell profile.", classes="note")
            with TabPane("2 Projects", id="projects"):
                with VerticalScroll():
                    yield Label("Home base: the folder your projects live in (each subfolder shows on the home tab)",
                                classes="h")
                    with Horizontal(classes="row"):
                        yield Input(c["home"], id="home")
                        yield Button("Use", id="home-set")
                    yield Label("Import projects and sessions from a Markdown list", classes="h")
                    yield Static("Start with the list of folders Claude Code already knows, edit it, import it. "
                                 "Format: see the file's header (## Projects / ## Sessions, one path per line).",
                                 classes="note")
                    with Horizontal(classes="row"):
                        yield Input(os.path.expanduser("~/agentdeck-import.md"), id="md")
                        yield Button("Write a starter list", id="md-template")
                        yield Button("Edit", id="md-edit")
                    with Horizontal(classes="row"):
                        yield Button("Preview", id="md-preview")
                        yield Checkbox("open the Sessions as tabs", True, id="md-open")
                        yield Button("Import", id="md-import", variant="primary")
                    yield Static(id="preview")
            with TabPane("3 Agents", id="agents"):
                with VerticalScroll():
                    yield Label("OpenCode: a second agent kind (free cloud model, or your own models)", classes="h")
                    yield Static(id="oc-status")
                    with Horizontal(classes="row"):
                        yield Button("Install OpenCode", id="oc-install")
                    yield Label("Your own model servers (OpenAI-compatible), on this PC or on the network",
                                classes="h")
                    with Horizontal(classes="row"):
                        yield Button("Ollama here", id="preset-ollama")
                        yield Button("llama.cpp here", id="preset-llamacpp")
                        yield Button("LM Studio here", id="preset-lmstudio")
                        yield Button("On the network", id="preset-network")
                    with Horizontal(classes="row"):
                        yield Input(placeholder="name", id="ep-name")
                        yield Input(placeholder="http://server:11434/v1", id="ep-url")
                        yield Input(placeholder="API key (if any)", password=True, id="ep-key")
                        yield Input("16384", placeholder="context", id="ep-ctx")
                    with Horizontal(classes="row"):
                        yield Button("Test + add", id="ep-add", variant="primary")
                        yield Button("Remove selected", id="ep-del")
                    yield Static(id="ep-result")
                    yield DataTable(id="endpoints", cursor_type="row")
                    yield Label("The \"own model\" agent (OpenCode on that model): which one?", classes="h")
                    with Horizontal(classes="row"):
                        yield Select([], id="local-model", prompt="(add a model server first)")
                        yield Button("Try it", id="local-try")
            with TabPane("4 Settings", id="settings"):
                with VerticalScroll():
                    yield Label("Open the deck in", classes="h")
                    with RadioSet(id="view"):
                        yield RadioButton("the terminal (tmux; works over ssh too)", c["view"] != "web", id="view-terminal")
                        yield RadioButton("the browser (web page; the terminal still works)", c["view"] == "web", id="view-web")
                    yield Label("A new tab shows, next to the agent", classes="h")
                    yield Checkbox("the context pane (files, images, notes the agent shows you)", c["panes"]["context"],
                                   id="pane-context")
                    yield Checkbox("a shell in the project folder", c["panes"]["shell"], id="pane-shell")
                    yield Static("A hidden context pane still opens when an agent shows something.", classes="note")
                    with Horizontal(classes="row"):
                        yield Label("Shell")
                        yield Input(c["shell"] or "", placeholder=f"your login shell ({os.path.basename(config.login_shell())})",
                                    id="shell")
                    yield Label("Autopilot overseer: who approves a tab's routine steps", classes="h")
                    yield Static("Autopilot is switched on per tab, by you (overview: a, web: ✈). Clearly risky "
                                 "steps always come to you; the overseer only judges the gray zone and asks you "
                                 "when unsure.", classes="note")
                    yield Select([(v, k) for k, v in config.OVERSEERS.items()], value=c["autopilot"]["overseer"],
                                 allow_blank=False, id="overseer")
                    with Horizontal(classes="row"):
                        yield Select([], id="overseer-model", prompt="model (for your own model / OpenCode)")
                        yield Input(c["autopilot"].get("command", ""), placeholder="command (reads stdin, prints "
                                    '{"decision": "approve"|"escalate", "reason": ...})', id="overseer-cmd")
                    if self.settings_mode:
                        with Vertical(id="uninstall-box"):
                            yield Label("Uninstall Agent Deck", classes="h")
                            yield Static(id="uninstall-plan")
                            with Horizontal(classes="row"):
                                yield Input(placeholder="type: uninstall", id="uninstall-confirm")
                                yield Button("Uninstall Agent Deck", id="uninstall", variant="error")
            with TabPane("5 Done", id="done"):
                with VerticalScroll():
                    yield Static(id="summary")
                    with Horizontal(classes="row"):
                        if not self.settings_mode:
                            yield Button("Save + start the deck", id="finish", variant="success")
                        yield Button("Save + close" if self.settings_mode else "Save + quit", id="save-quit")
        with Horizontal(id="nav"):
            yield Button("◀ Back", id="back")
            yield Static("", classes="grow")
            if self.settings_mode:
                yield Button("Close", id="close")
            yield Button("Next ▶", id="next", variant="primary")
        yield Footer()

    def on_mount(self):
        if self.settings_mode:
            self.query_one("#steps", TabbedContent).active = "settings"
            from . import uninstall
            self.say("uninstall-plan", "Removes the harness, not your work. It will:\n" +
                     "".join(f"  • {x}\n" for x in uninstall.plan()) + "Keeps:\n" +
                     "".join(f"  • {x}\n" for x in uninstall.keeps()))
        self.refresh_claude()
        self.refresh_agents()
        self.refresh_summary()

    # ------------------------------------------------------------------ helpers
    def persist(self):
        config.save(self.cfg)
        self.refresh_summary()

    def say(self, wid, text):
        self.query_one(f"#{wid}", Static).update(text)

    def run_in_terminal(self, cmd, pause=True):
        """leave the TUI, run a command in the terminal, come back"""
        with self.suspend():
            os.system("clear")
            print(f"$ {cmd}\n")
            subprocess.run(cmd, shell=True)
            if pause:
                try:
                    input("\n[Enter] back to the setup")
                except EOFError:
                    pass

    def model_refs(self):
        return [f"{config.slug(e['name'])}/{m}" for e in self.cfg["endpoints"] for m in e.get("models", [])]

    # ------------------------------------------------------------------ 1 claude
    def refresh_claude(self):
        b = find("claude", "~/.local/bin/claude", "~/.claude/local/claude")
        if not b:
            self.say("status", "Claude Code: [b red]not installed[/]")
            return
        _, v = sh(b, "--version")
        code, out = sh(b, "auth", "status", "--json")
        try:
            import json
            d = json.loads(out[out.index("{"):])
            who = "logged in" + (f" ({d.get('authMethod')})" if d.get("authMethod") else "") if d.get("loggedIn") else ""
        except ValueError:
            who = ""
        state = f"[b green]{who}[/]" if who else "[b yellow]not logged in[/]"
        self.say("status", f"Claude Code {v.split()[0] if v else ''}: {state}\n{short(b)}")

    # ------------------------------------------------------------------ 2 projects
    def set_home(self):
        h = self.query_one("#home", Input).value.strip() or default_home()
        os.makedirs(os.path.expanduser(h), exist_ok=True)
        self.cfg["home"] = h
        core.HOME = os.path.abspath(os.path.expanduser(h))
        core.STATE = os.path.join(core.HOME, ".deck")
        self.persist()
        self.say("preview", f"home base: {short(core.HOME)}")

    def preview(self):
        from . import importmd
        p = os.path.expanduser(self.query_one("#md", Input).value.strip())
        try:
            self.parsed = importmd.parse(open(p).read())
        except OSError as e:
            self.say("preview", f"[red]{e}[/]")
            return None
        pr, ss, sk = self.parsed["projects"], self.parsed["sessions"], self.parsed["skipped"]
        lines = [f"[b]{len(pr)} project(s)[/]"] + [f"  {short(x['path'])}" for x in pr[:12]]
        if len(pr) > 12:
            lines.append(f"  … {len(pr) - 12} more")
        lines.append(f"[b]{len(ss)} session(s)[/] (tabs)")
        for s in ss[:12]:
            how = "new" if s["new"] else (s["session"][:8] if s["session"] else "newest session")
            lines.append(f"  {short(s['path'])}  [{s['agent']}, {how}]  {s['title']}")
        if sk:
            lines.append(f"[yellow]{len(sk)} line(s) skipped[/]")
            lines += [f"  {x[:90]}" for x in sk[:6]]
        self.say("preview", "\n".join(lines))
        return self.parsed

    # ------------------------------------------------------------------ 3 agents
    def refresh_agents(self):
        oc = find("opencode", "~/.opencode/bin/opencode")
        if oc:
            _, v = sh(oc, "--version")
            self.say("oc-status", f"OpenCode {v.splitlines()[-1] if v else ''}: [b green]installed[/]   {short(oc)}")
        else:
            self.say("oc-status", f"OpenCode: [b yellow]not installed[/]  (installer: {OPENCODE_INSTALL})")
        t = self.query_one("#endpoints", DataTable)
        t.clear(columns=True)
        t.add_columns("name", "url", "models", "context")
        for e in self.cfg["endpoints"]:
            ms = e.get("models", [])
            t.add_row(e["name"], e["url"], ", ".join(ms[:4]) + (f" +{len(ms) - 4}" if len(ms) > 4 else ""),
                      str(e.get("context", "")), key=e["name"])
        refs = self.model_refs()
        opts = [(r, r) for r in refs]
        for sel_id, cur in (("#local-model", self.cfg["local_model"]), ("#overseer-model", self.cfg["autopilot"].get("model"))):
            s = self.query_one(sel_id, Select)
            extra = [("opencode/big-pickle (OpenCode's free model)", "opencode/big-pickle")] if sel_id == "#overseer-model" else []
            s.set_options(opts + extra)
            if cur and cur in refs + [v for _, v in extra]:
                s.value = cur
        if refs and not self.cfg["local_model"]:
            self.cfg["local_model"] = refs[0]
            self.query_one("#local-model", Select).value = refs[0]
            self.persist()

    @work(thread=True, exclusive=True, group="ep")
    def add_endpoint(self, name, url, key, ctx):
        self.call_from_thread(self.say, "ep-result", f"asking {url} for its models…")
        try:
            models = config.list_models(url, key, timeout=6)
        except Exception as e:
            self.call_from_thread(self.say, "ep-result", f"[red]no answer from {url}: {e}[/]\n"
                                  "Ollama on another PC listens only on itself by default: set OLLAMA_HOST=0.0.0.0 there.")
            return
        if not models:
            self.call_from_thread(self.say, "ep-result", f"[yellow]{url} answers but lists no models[/]")
            return
        eps = [e for e in self.cfg["endpoints"] if config.slug(e["name"]) != config.slug(name)]
        eps.append({"name": name, "url": url.rstrip("/"), "key": key, "models": models, "context": ctx})
        self.cfg["endpoints"] = eps
        self.call_from_thread(self.persist)
        self.call_from_thread(self.refresh_agents)
        self.call_from_thread(self.say, "ep-result", f"[green]{name}: {len(models)} model(s)[/] - {', '.join(models[:8])}")

    @work(thread=True, exclusive=True, group="ep")
    def try_model(self, ref):
        self.call_from_thread(self.say, "ep-result", f"asking {ref}…")
        t = time.time()
        try:
            ans = config.chat(ref, "Answer in one short sentence.", "Say hello to the user of Agent Deck.",
                              cfg=self.cfg, timeout=120, max_tokens=200)
            self.call_from_thread(self.say, "ep-result", f"[green]{ref}[/] ({time.time() - t:.1f} s): {ans[:300]}")
        except Exception as e:
            self.call_from_thread(self.say, "ep-result", f"[red]{ref}: {e}[/]")

    # ------------------------------------------------------------------ 5 done
    def refresh_summary(self):
        c = self.cfg
        eps = ", ".join(e["name"] for e in c["endpoints"]) or "none"
        panes = [n for n in ("context", "shell") if c["panes"].get(n)] or ["agent only"]
        claude = find("claude", "~/.local/bin/claude")
        ov = c["autopilot"]["overseer"] + (f" ({c['autopilot'].get('model')})" if c["autopilot"]["overseer"] in ("endpoint", "opencode") else "")
        lines = [
            "[b]Your setup[/]",
            f"  Claude Code        {'installed' if claude else '[yellow]not installed[/]'}",
            f"  home base          {c['home']}  (+{len(c['projects'])} more project folder(s))",
            f"  model servers      {eps}",
            f"  own-model agent    {c['local_model'] or '-'}",
            f"  opens in           {c['view']}",
            f"  tab panes          {', '.join(panes)}",
            f"  shell              {c['shell'] or os.path.basename(config.login_shell()) + ' (login shell)'}",
            f"  autopilot overseer {ov}",
            "",
            f"Saved in {short(config.PATH)}. Run [b]deck setup[/] again any time.",
            "",
            "[b]Using the deck[/]",
            "  deck              open it (the terminal or the web page, as set above)",
            "  deck new DIR      a new Claude tab in DIR (or: the home tab, ⌂ deck)",
            "  F4 / ▦            overview of all tabs; answer the waiting ones",
            "  deck web --open   the web page (link with its token)",
        ]
        try:
            self.say("summary", "\n".join(lines))
        except Exception:
            pass

    def save_settings(self):
        c = self.cfg
        c["view"] = "web" if self.query_one("#view-web", RadioButton).value else "terminal"
        c["panes"] = {"context": self.query_one("#pane-context", Checkbox).value,
                      "shell": self.query_one("#pane-shell", Checkbox).value}
        c["shell"] = self.query_one("#shell", Input).value.strip()
        c["autopilot"]["overseer"] = val(self.query_one("#overseer", Select)) or "claude"
        c["autopilot"]["model"] = val(self.query_one("#overseer-model", Select))
        c["autopilot"]["command"] = self.query_one("#overseer-cmd", Input).value.strip()
        lm = val(self.query_one("#local-model", Select))
        if lm:
            c["local_model"] = lm
        self.persist()

    def do_uninstall(self):
        if self.query_one("#uninstall-confirm", Input).value.strip().lower() != "uninstall":
            self.notify("type uninstall in the box to confirm", severity="warning")
            return
        from . import uninstall
        lines = []
        try:
            path = uninstall.run(log=lines.append)
        except Exception as e:
            self.notify(f"uninstall failed: {e}", severity="error", timeout=15)
            return
        self.say("uninstall-plan", "\n".join(lines) + f"\n\n[b]Done.[/] Your open sessions are listed in {path}")
        self.query_one("#uninstall", Button).disabled = True

    # ------------------------------------------------------------------ events
    def action_step(self, d):
        tc = self.query_one("#steps", TabbedContent)
        i = max(0, min(len(STEPS) - 1, STEPS.index(tc.active) + int(d)))
        self.save_settings()
        tc.active = STEPS[i]

    def on_tabbed_content_tab_activated(self, ev):
        self.save_settings()
        if ev.pane.id == "claude":
            self.refresh_claude()

    def on_select_changed(self, ev):
        if ev.select.id in ("overseer", "overseer-model", "local-model"):
            self.save_settings()

    def on_checkbox_changed(self, ev):
        if ev.checkbox.id.startswith("pane-"):
            self.save_settings()

    def on_radio_set_changed(self, _):
        self.save_settings()

    def on_button_pressed(self, ev):
        b = ev.button.id
        if b == "next":
            self.action_step(1)
        elif b == "back":
            self.action_step(-1)
        elif b == "claude-install":
            self.run_in_terminal(CLAUDE_INSTALL)
            os.environ["PATH"] = os.path.expanduser("~/.local/bin") + os.pathsep + os.environ.get("PATH", "")
            self.refresh_claude()
        elif b == "claude-login":
            c = find("claude", "~/.local/bin/claude")
            if not c:
                self.say("status", "[red]install Claude Code first[/]")
                return
            self.run_in_terminal(f"{c} auth login")
            self.refresh_claude()
        elif b == "claude-check":
            self.refresh_claude()
        elif b == "home-set":
            self.set_home()
        elif b == "md-template":
            from . import importmd
            p = os.path.expanduser(self.query_one("#md", Input).value.strip())
            if os.path.exists(p):
                self.say("preview", f"[yellow]{short(p)} exists already[/] - Edit it, or pick another name")
                return
            with open(p, "w") as f:
                f.write(importmd.template())
            self.say("preview", f"written: {short(p)} - press Edit (or open it in any editor), then Preview")
        elif b == "md-edit":
            p = os.path.expanduser(self.query_one("#md", Input).value.strip())
            ed = os.environ.get("VISUAL") or os.environ.get("EDITOR") or next(
                (e for e in ("nano", "micro", "vim", "vi") if shutil.which(e)), "vi")
            self.run_in_terminal(f"{ed} {subprocess.list2cmdline([p])}", pause=False)
            self.preview()
        elif b == "md-preview":
            self.preview()
        elif b == "md-import":
            self.set_home()
            parsed = self.preview()
            if parsed:
                from . import importmd
                try:
                    report = importmd.apply(parsed, open_tabs=self.query_one("#md-open", Checkbox).value)
                except Exception as e:
                    report = f"[red]import failed: {e}[/]"
                self.cfg["projects"] = config.load()["projects"]
                self.persist()
                self.say("preview", f"[green]{report}[/]")
        elif b == "oc-install":
            self.run_in_terminal(OPENCODE_INSTALL)
            self.refresh_agents()
        elif b.startswith("preset-"):
            name, url = PRESETS[b[7:]]
            self.query_one("#ep-name", Input).value = name
            self.query_one("#ep-url", Input).value = url
            self.query_one("#ep-url", Input).focus()
        elif b == "ep-add":
            name = self.query_one("#ep-name", Input).value.strip()
            url = self.query_one("#ep-url", Input).value.strip()
            if not name or not url.startswith(("http://", "https://")):
                self.say("ep-result", "[red]a name and an http(s):// address, please[/]")
                return
            try:
                ctx = int(self.query_one("#ep-ctx", Input).value or 16384)
            except ValueError:
                ctx = 16384
            self.add_endpoint(name, url, self.query_one("#ep-key", Input).value.strip(), ctx)
        elif b == "ep-del":
            t = self.query_one("#endpoints", DataTable)
            if t.row_count:
                key = t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value
                self.cfg["endpoints"] = [e for e in self.cfg["endpoints"] if e["name"] != key]
                if config.split_model(self.cfg["local_model"])[0] == config.slug(key):
                    self.cfg["local_model"] = ""
                self.persist()
                self.refresh_agents()
        elif b == "local-try":
            v = val(self.query_one("#local-model", Select))
            if v:
                self.try_model(v)
        elif b == "uninstall":
            self.do_uninstall()
        elif b in ("finish", "save-quit", "close"):
            self.save_settings()
            self.exit("start" if b == "finish" else "quit")


def main(settings=False):
    result = Setup(settings=settings).run()
    if settings:
        return
    if result != "start":
        print(f"settings saved: {config.PATH}")
        return
    if shutil.which("systemctl") and subprocess.run(["systemctl", "--user", "show-environment"],
                                                    capture_output=True).returncode == 0:
        subprocess.run([core.DECK, "install-units", "--start"])
    os.execv(core.DECK, [core.DECK])
