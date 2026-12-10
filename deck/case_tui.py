"""the case popup of a tab ([case] on the top bar, F3): the project's cases, the linked one in detail."""
import os

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Checkbox, DataTable, Input, Label, Markdown, Select

from . import cases, core

STATUS_STYLE = {"open": "green", "paused": "yellow", "solved": "cyan", "abandoned": "dim"}


class CaseApp(App):
    CSS = """
    Screen { padding: 0 1; }
    #head { height: 1; margin: 1 0 0 0; }
    #head Label { text-style: bold; color: $warning; }
    #body { height: 1fr; }
    #list { width: 46; height: 100%; border: round $primary; }
    #right { width: 1fr; height: 100%; }
    #row3 { height: 3; }
    #detail { height: 1fr; border: round $secondary; padding: 0 1; }
    #row1, #row2 { height: 3; }
    #row1 Button, #row2 Button { margin: 0 1 0 0; min-width: 10; }
    #title { width: 1fr; }
    #goal { width: 1fr; }
    #logtext { width: 1fr; }
    #kind { width: 16; }
    """
    BINDINGS = [Binding("escape", "quit", "close")]

    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        r = core.registry().get(tab or "", {})
        self.project = r.get("cwd") or core.HOME
        self.session = r.get("session")
        self.shown = None

    def compose(self) -> ComposeResult:
        yield Label(f"Cases of {self.project.replace(os.path.expanduser('~'), '~')}", id="head")
        with Horizontal(id="body"):
            yield DataTable(id="list", cursor_type="row")
            with Vertical(id="right"):
                with VerticalScroll(id="detail"):
                    yield Markdown("", id="md")
                with Horizontal(id="row1"):
                    yield Select([(k, k) for k in ("decision", "finding", "action", "note")], id="kind",
                                 allow_blank=False, value="decision")
                    yield Input(placeholder="log to the selected case…", id="logtext")
                with Horizontal(id="row2"):
                    yield Button("Link to this tab", id="link", variant="primary")
                    yield Button("Solved", id="solved")
                    yield Button("Pause", id="paused")
                    yield Button("Reopen", id="open")
                    yield Checkbox("private", id="private")
        with Horizontal(id="row3"):
            yield Input(placeholder="new case title", id="title")
            yield Input(placeholder="goal (optional)", id="goal")
            yield Button("New case", id="new", variant="success")
            yield Button("Close", id="close")

    def on_mount(self):
        self.theme = "textual-dark"
        t = self.query_one("#list", DataTable)
        t.border_title = "cases"
        t.add_columns("", "case", "status")
        self.query_one("#detail").border_title = "case"
        self.load()

    def linked(self):
        return cases.of_tab(self.tab)[1] if self.tab else None

    def load(self, keep=None):
        t = self.query_one("#list", DataTable)
        t.clear()
        self.items = cases.list_cases(self.project)
        cur = self.linked()
        for c in self.items:
            st = c["status"]
            t.add_row("●" if c["id"] == cur else ("🔒" if c.get("private") else ""), c["title"][:32],
                      f"[{STATUS_STYLE.get(st, '')}]{st}[/]", key=c["id"])
        want = keep or self.shown or cur or (self.items[0]["id"] if self.items else None)
        if want:
            for i, c in enumerate(self.items):
                if c["id"] == want:
                    t.move_cursor(row=i)
            self.show(want)
        else:
            self.query_one("#md", Markdown).update("No cases in this project yet: give it a title below.")

    def show(self, cid):
        self.shown = cid
        c = cases.get(self.project, cid)
        if not c:
            return
        md = [cases.brief(self.project, cid, 30).replace("## Case: ", "## ")
              .replace(f"id {cid} in {self.project}", f"`{cid}`")]
        if c.get("sessions"):
            md.append(f"\nSessions: {len(c['sessions'])}")
        self.query_one("#md", Markdown).update("\n".join(md).replace("\nRecent timeline:", "\n\n**Timeline**\n"))
        cb = self.query_one("#private", Checkbox)
        with cb.prevent(Checkbox.Changed):
            cb.value = bool(c.get("private"))
        self.query_one("#link", Button).label = "Linked ●" if cid == self.linked() else "Link to this tab"

    def on_data_table_row_highlighted(self, ev):
        if ev.row_key and ev.row_key.value:
            self.show(ev.row_key.value)

    def on_input_submitted(self, ev):
        if ev.input.id == "logtext" and self.shown and ev.value.strip():
            cases.log(self.project, self.shown, self.query_one("#kind", Select).value, ev.value, self.session)
            ev.input.value = ""
            self.show(self.shown)
        elif ev.input.id in ("title", "goal"):
            self.query_one("#new", Button).press()

    def on_checkbox_changed(self, ev):
        if self.shown:
            cases.set_private(self.project, self.shown, ev.value)
            self.load(self.shown)

    def on_button_pressed(self, ev):
        b = ev.button.id
        if b == "close":
            self.exit()
        elif b == "new":
            title = self.query_one("#title", Input).value.strip()
            if not title:
                self.notify("give the case a title", severity="error")
                return
            c = cases.create(self.project, title, self.query_one("#goal", Input).value.strip(),
                             session=self.session)
            if self.tab and self.tab != "home":
                cases.attach(self.tab, self.project, c["id"])
            self.query_one("#title", Input).value = ""
            self.query_one("#goal", Input).value = ""
            self.load(c["id"])
        elif b == "link" and self.shown and self.tab and self.tab != "home":
            cases.attach(self.tab, self.project, self.shown)
            self.load(self.shown)
            self.notify("linked: the agent sees it after `deck case`, or at its next start")
        elif b in ("solved", "paused", "open") and self.shown:
            cases.set_status(self.project, self.shown, b, session=self.session)
            self.load(self.shown)


def main(tab=None):
    CaseApp(tab or core.current_tab()).run(mouse=True)
