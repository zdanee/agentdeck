"""the access popup of a tab ([access] on the top bar): where may this tab's agent look?"""
import os

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Checkbox, DataTable, Input, Label, Select, Static

from . import access, core


LEVEL_SHORT = {"workdir": "working folder", "read": "read only", "edit": "read + edit (no prompts)",
               "block": "blocked"}


def short(p, base=None, width=56):
    """inside the project: ./sub; under home: ~/...; long: middle ellipsis"""
    if base and (p == base or p.startswith(base.rstrip("/") + "/")):
        p = "." + p[len(base.rstrip("/")):] if p != base else ". (the project)"
    else:
        h = os.path.expanduser("~")
        p = "~" + p[len(h):] if p.startswith(h) else p
    return p if len(p) <= width else p[:width // 2 - 1] + "…" + p[-(width // 2):]


class AccessApp(App):
    CSS = """
    Screen { padding: 0 1; }
    #head { height: 3; }
    #head Label { padding: 1 0; text-style: bold; color: $warning; width: 1fr; }
    #head Checkbox { margin: 0; }
    #places { height: 1fr; border: round $primary; }
    #grant { height: auto; border: round $secondary; padding: 0 1; }
    #grant Horizontal { height: auto; }
    #folder { width: 1fr; }
    #level { width: 30; }
    #scope { width: 30; }
    #buttons { height: 3; }
    #buttons Button { margin: 0 1 0 0; }
    #note { height: auto; color: $text-muted; padding: 0 1; }
    #restart.need { background: $warning; color: black; }
    """
    BINDINGS = [Binding("escape", "quit", "close"), Binding("delete", "revoke", "revoke")]

    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        reg = core.registry().get(tab, {})
        self.cwd = reg.get("cwd") or (core.HOME if tab in (None, "home") else os.getcwd())
        self.rows = []

    def compose(self) -> ComposeResult:
        with Horizontal(id="head"):
            yield Label(f"Access for {short(self.cwd, width=48)}")
            yield Checkbox("Block reads outside these places", id="block")
        yield DataTable(id="places", cursor_type="row")
        with Vertical(id="grant"):
            with Horizontal():
                yield Input(placeholder="folder to grant (full path, ~ works)", id="folder")
                yield Select([(LEVEL_SHORT.get(k, l), k) for k, l in access.mod().LEVELS], id="level", allow_blank=False,
                             value="workdir")
                yield Select([(f.label, f.key) for f in access.mod().settings_files(self.cwd)], id="scope",
                             allow_blank=False, value="local")
                yield Button("Grant", id="do-grant", variant="primary")
        with Horizontal(id="buttons"):
            yield Button("Revoke selected", id="revoke", variant="error")
            if self.tab not in (None, "home"):
                yield Button("Restart agent (apply)", id="restart")
            yield Button("Close", id="close")
        yield Static("Changes apply when the agent starts: restart it (its session resumes). "
                     "'This project (local)' is not committed to git.", id="note")

    def on_mount(self):
        self.theme = "textual-dark"
        t = self.query_one("#places", DataTable)
        t.border_title = "places"
        t.add_columns("place", "access", "saved in", "")
        self.query_one("#grant").border_title = "grant access"
        self.load()

    def load(self):
        v = access.view(self.cwd)
        t = self.query_one("#places", DataTable)
        t.clear()
        self.rows = v["places"]
        for i, p in enumerate(self.rows):
            name = "(everywhere)" if p["everything"] else short(p["path"], self.cwd)
            txt = f"[b red]{p['text']}[/]" if p["blocked"] else p["text"]
            t.add_row(name, txt, p["scope_label"], "" if p["exists"] else "missing", key=str(i))
        cb = self.query_one("#block", Checkbox)
        with cb.prevent(Checkbox.Changed):
            cb.value = v["block_outside"]
        self.mark()

    def mark(self):
        if self.tab in (None, "home"):
            return
        wid = core.window_of(self.tab)
        need = wid and core.tmux("display", "-p", "-t", wid, "#{@restart}") == "1"
        b = self.query_one("#restart", Button)
        b.set_class(bool(need), "need")
        b.label = "↻ Restart agent to apply" if need else "Restart agent"

    def on_checkbox_changed(self, ev):
        access.set_block(self.cwd, ev.value)
        self.notify("saved; restart the agent to apply")
        self.load()

    def on_button_pressed(self, ev):
        b = ev.button.id
        if b == "close":
            self.exit()
        elif b == "do-grant":
            folder = os.path.expanduser(self.query_one("#folder", Input).value.strip())
            if not folder or not os.path.isabs(folder):
                self.notify("enter a full folder path", severity="error")
                return
            if not os.path.isdir(folder):
                self.notify(f"{folder} does not exist (granted anyway)", severity="warning")
            access.grant(self.cwd, folder, self.query_one("#level", Select).value,
                         self.query_one("#scope", Select).value)
            self.query_one("#folder", Input).value = ""
            self.notify("saved; restart the agent to apply")
            self.load()
        elif b == "revoke":
            self.action_revoke()
        elif b == "restart":
            wid = core.window_of(self.tab)
            if wid and core.tmux("display", "-p", "-t", wid, "#{@state}") == "busy":
                self.notify("the agent is working: restarting stops what it does. Press again to confirm.",
                            severity="warning")
                if not getattr(self, "_armed", False):
                    self._armed = True
                    return
            access.restart_agent(self.tab)
            self.exit()

    def on_input_submitted(self, ev):
        self.query_one("#do-grant", Button).press()

    def action_revoke(self):
        t = self.query_one("#places", DataTable)
        if t.cursor_row is None or not self.rows:
            return
        p = self.rows[t.cursor_row]
        if p["scope"] == "implicit":
            self.notify("the project folder itself is always a working folder", severity="warning")
            return
        access.revoke(self.cwd, p["path"], p["scope"])
        self.notify(f"removed {short(p['path'])} from {p['scope_label']}")
        self.load()


def main(tab=None):
    AccessApp(tab or core.current_tab()).run(mouse=True)
