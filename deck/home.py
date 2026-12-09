"""the home tab: projects under ~/claude, their past Claude sessions, the open tabs.
click a project, then "new session" or one of its past sessions to open it in a tab."""
import os, time

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from . import claude, core

DOT = {"busy": "●", "waiting": "◐", "idle": "○", "none": "✕", "starting": "…"}


def projects():
    """folders under the home base, plus folders of open tabs outside it"""
    out = [core.HOME]
    for d in sorted(os.listdir(core.HOME), key=str.lower):
        p = os.path.join(core.HOME, d)
        if not d.startswith(".") and os.path.isdir(p):
            out.append(p)
    for t in core.registry().values():
        if t.get("cwd") and t["cwd"] not in out and os.path.isdir(t["cwd"]):
            out.append(t["cwd"])
    return out


def short(p):
    h = os.path.expanduser("~")
    return "~" + p[len(h):] if p.startswith(h) else p


def ago(ts):
    s = time.time() - ts
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if s >= n:
            return f"{int(s // n)}{unit} ago"
    return "now"


class Home(App):
    CSS = """
    #bar { height: 3; padding: 0 1; }
    #bar Label { padding: 1 1; text-style: bold; color: $warning; }
    #bar Button { margin: 0 0 0 1; }
    #spacer { width: 1fr; }
    #main { height: 1fr; }
    #projects { width: 32; border: round $primary; }
    #right { width: 1fr; }
    #sessions { height: 1fr; border: round $primary; }
    #tabs { height: 12; border: round $secondary; }
    #other { width: 32; }
    #hint { height: 1; padding: 0 1; color: $text-muted; }
    """
    BINDINGS = [Binding("n", "new", "new session"), Binding("f5", "reload", "reload")]

    def compose(self) -> ComposeResult:
        with Horizontal(id="bar"):
            yield Label("Agent Deck")
            yield Static(id="spacer")
            yield Button("New session", id="new", variant="primary")
            yield Button("Restore snapshot", id="restore")
            yield Button("Save snapshot", id="save")
        with Horizontal(id="main"):
            with Vertical(id="projects-col", classes="col"):
                yield OptionList(id="projects")
                yield Input(placeholder="other folder…", id="other")
            with Vertical(id="right"):
                yield DataTable(id="sessions", cursor_type="row")
                yield DataTable(id="tabs", cursor_type="row")
        yield Label("click a project, then a session to resume it (or New session). tabs: click the top bar.",
                    id="hint")

    def on_mount(self):
        self.theme = "textual-dark"
        self.cwd = core.HOME
        self.query_one("#projects").border_title = "projects"
        s = self.query_one("#sessions", DataTable)
        s.add_columns("", "session", "last used")
        t = self.query_one("#tabs", DataTable)
        t.border_title = "open tabs"
        t.add_columns("", "#", "tab", "folder")
        self.load_projects()
        self.load_sessions()
        self.load_tabs()
        self.set_interval(3, self.load_tabs)

    def load_projects(self):
        ol = self.query_one("#projects", OptionList)
        ol.clear_options()
        self.plist = projects()
        open_cwds = {}
        for t in core.registry().values():
            open_cwds[t.get("cwd")] = open_cwds.get(t.get("cwd"), 0) + 1
        for p in self.plist:
            label = "~/claude (home)" if p == core.HOME else short(p).replace("~/claude/", "")
            n = open_cwds.get(p)
            ol.add_option(Option(f"{label}{'  ●' + str(n) if n else ''}", id=p))

    def open_sessions(self):
        """session id -> window, for tabs that run a claude now"""
        live = claude.live_sessions()
        out = {}
        for p in core.panes():
            d = claude.session_under(p["pane_pid"], live) if p["@deck_id"] not in ("", "home") else None
            if d:
                out[d["sessionId"]] = p["window_id"]
        return out

    def load_sessions(self):
        s = self.query_one("#sessions", DataTable)
        s.clear()
        s.border_title = f"sessions in {short(self.cwd)}"
        self.opened = self.open_sessions()
        s.add_row("+", "New session here", "", key="__new__")
        for it in claude.past_sessions(self.cwd):
            mark = "▶" if it["session"] in self.opened else ""
            s.add_row(mark, (it["title"] or it["session"][:8])[:70], ago(it["mtime"]), key=it["session"])

    def load_tabs(self):
        t = self.query_one("#tabs", DataTable)
        cur = t.cursor_row
        t.clear()
        reg = core.registry()
        for w in core.windows():
            if w["@deck_id"] in ("", "home"):
                continue
            st = w["@state"] or "none"
            cwd = reg.get(w["@deck_id"], {}).get("cwd", w["pane_current_path"])
            t.add_row(DOT.get(st, "?"), w["window_index"], w["@title"][:40], short(cwd), key=w["window_id"])
        if cur is not None and t.row_count:
            t.move_cursor(row=min(cur, t.row_count - 1))

    def on_option_list_option_selected(self, ev):
        self.cwd = ev.option.id
        self.load_sessions()

    def on_input_submitted(self, ev):
        p = os.path.abspath(os.path.expanduser(ev.value.strip()))
        if os.path.isdir(p):
            self.cwd = p
            self.load_sessions()
            ev.input.value = ""
        else:
            self.notify(f"no such folder: {p}", severity="error")

    def on_data_table_row_selected(self, ev):
        key = ev.row_key.value
        if ev.data_table.id == "tabs":
            core.tmux("select-window", "-t", key)
        elif key == "__new__":
            self.action_new()
        elif key in self.opened:
            core.tmux("select-window", "-t", self.opened[key])
        else:
            title = None
            for it in claude.past_sessions(self.cwd):
                if it["session"] == key:
                    title = it["title"]
            core.open_tab(self.cwd, resume=key, title=title)

    def on_button_pressed(self, ev):
        if ev.button.id == "new":
            self.action_new()
        elif ev.button.id == "restore":
            from . import cli
            n = cli.restore_snapshot()
            self.notify(f"opened {n} tab(s)" if n else "nothing to restore")
        elif ev.button.id == "save":
            os.system("cc-session save --quiet")
            self.notify("snapshot saved")

    def action_new(self):
        core.open_tab(self.cwd)

    def action_reload(self):
        self.load_projects()
        self.load_sessions()
        self.load_tabs()


def main():
    Home().run(mouse=True)
