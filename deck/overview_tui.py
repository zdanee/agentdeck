"""overview popup (F4 / [▦] on the bar): every tab in one list, waiting ones first.
Pick a tab: its question and last lines show on the right; press the option's number to answer,
Esc to cancel the prompt, or type a message below and press Enter. o opens the tab."""
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Label, ListItem, ListView, Static
from rich.text import Text

from . import core, overview

DOT = {"busy": "●", "waiting": "◐", "idle": "○", "none": "✕", "starting": "…"}


class OverviewApp(App):
    CSS = """
    #list { width: 40; border: round $primary; }
    #right { width: 1fr; }
    #q { height: auto; border: round $warning; padding: 0 1; }
    #q.none { display: none; }
    #tail { height: 1fr; border: round $secondary; padding: 0 1; color: $text-muted; }
    #msg { margin: 0; }
    #foot { height: 1; }
    #help { width: 1fr; color: $text-muted; padding: 0 1; }
    """
    BINDINGS = [Binding("escape", "close", "close"), Binding("q", "close", "close"),
                Binding("x", "esc", "send Esc to the agent"), Binding("o", "open", "open tab"),
                Binding("a", "autopilot", "autopilot on/off"), Binding("r", "remote", "remote control on/off")]

    def compose(self) -> ComposeResult:
        with Horizontal():
            yield ListView(id="list")
            with Vertical(id="right"):
                yield Static(id="q", classes="none")
                with VerticalScroll(id="tail"):
                    yield Static(id="tailtext")
                yield Input(placeholder="message to this agent, Enter sends", id="msg")
        with Horizontal(id="foot"):
            yield Label("1-9 answer · x cancel the agent's prompt (Esc to it) · o open the tab · a autopilot · r remote control · "
                        "Tab to the message box · Esc / q close", id="help")
            yield Button("✕ close", id="close", compact=True, variant="error")

    def on_mount(self):
        self.theme = "textual-dark"
        self.cards, self.sel, self.esc_armed = [], None, False
        self.loop = getattr(self, "loop", False)
        self.query_one("#list").border_title = "sessions"
        self.refresh_cards()
        self.set_interval(2, self.refresh_cards)
        self.query_one("#list").focus()

    def refresh_cards(self):
        self.cards = overview.snapshot()
        lv = self.query_one("#list", ListView)
        idx = lv.index or 0
        lv.clear()
        for c in self.cards:
            style = "bold black on dark_orange" if c["state"] == "waiting" else ("green" if c["state"] == "busy" else "")
            t = Text("▌", style=c.get("color") or "white")
            t.append(f"{DOT.get(c['state'], '?')} {'✈ ' if c['autopilot'] else ''}{'☁ ' if c.get('remote') else ''}{c['title'][:32]}",
                     style=style or (c.get("color") or ""))
            lv.append(ListItem(Label(t), name=c["id"]))
        if self.cards:
            lv.index = min(idx, len(self.cards) - 1)
            self.show(self.cards[lv.index])

    def show(self, c):
        self.sel = c
        q = self.query_one("#q", Static)
        if c["question"]:
            qq = c["question"]
            t = Text()
            t.append(qq["title"] + "\n", style="bold yellow")
            t.append(qq["text"][-600:] + "\n\n")
            for o in qq["options"]:
                t.append(f" {o['n']} ", style="bold black on yellow")
                t.append(f" {o['label']}\n")
            q.update(t)
            q.remove_class("none")
        else:
            q.add_class("none")
        ap = ""
        if c.get("remote"):
            ap += f"☁ Remote Control: {c.get('remote_url') or 'starting…'}\n"
        if c["autopilot"]:
            al = c["autopilot_last"]
            ap += "✈ autopilot on" + (f" · last: {al['decision']} {al['what'][:60]} ({al['reason'][:60]})" if al else "") + "\n\n"
        self.query_one("#tailtext", Static).update(ap + ("\n".join(c["tail"]) or "(nothing yet)"))
        self.query_one("#tail").border_title = f"{c['title']}  ·  {c['state']}"

    def on_list_view_highlighted(self, ev):
        if ev.item is not None:
            for c in self.cards:
                if c["id"] == ev.item.name:
                    self.show(c)

    def on_key(self, ev):
        if ev.character and ev.character.isdigit() and self.sel and self.sel["question"] \
                and self.focused is not self.query_one("#msg"):
            try:
                overview.answer(self.sel["id"], ev.character)
                self.notify(f"answered {ev.character}")
            except ValueError as e:
                self.notify(str(e), severity="warning")
            self.set_timer(0.8, self.refresh_cards)

    def on_input_submitted(self, ev):
        if self.sel and ev.value.strip():
            try:
                overview.prompt(self.sel["id"], ev.value)
                ev.input.value = ""
                self.notify("sent")
            except ValueError as e:
                self.notify(str(e), severity="warning")

    def action_close(self):
        if self.focused is self.query_one("#msg") and self.query_one("#msg", Input).value:
            self.query_one("#msg", Input).value = ""     # first Esc clears a half-typed message
            return
        self.exit()

    def on_button_pressed(self, ev):
        if ev.button.id == "close":
            self.exit()

    def action_esc(self):
        if self.focused is self.query_one("#msg"):
            return
        if self.sel and self.sel["question"]:
            try:
                overview.answer(self.sel["id"], "esc")
                self.notify("Esc sent to the agent")
            except ValueError as e:
                self.notify(str(e), severity="warning")

    def action_autopilot(self):
        if self.focused is self.query_one("#msg") or not self.sel:
            return
        from . import autopilot
        autopilot.set_enabled(self.sel["id"], not self.sel["autopilot"])
        self.notify(f"autopilot {'off' if self.sel['autopilot'] else 'on'} for {self.sel['title'][:30]}")
        self.refresh_cards()

    def action_remote(self):
        if self.focused is self.query_one("#msg") or not self.sel:
            return
        from . import remote
        try:
            remote.set_enabled(self.sel["id"], not self.sel["remote"])
            self.notify(f"Remote Control {'off' if self.sel['remote'] else 'on'}: the agent restarts")
        except ValueError as e:
            self.notify(str(e), severity="warning")
        self.refresh_cards()

    def action_open(self):
        if self.sel:
            core.tmux("select-window", "-t", self.sel["wid"])
            if not self.loop:
                self.exit()


def main(loop=False):
    app = OverviewApp()
    app.loop = loop
    app.run(mouse=True)
