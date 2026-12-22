"""the home tab: a desk of small windows - projects, their past sessions, the open tabs and the
notification center (questions agents left for you, and agents waiting at a permission prompt).

Every window moves (drag its top border) and resizes (drag its right or bottom border, or the ◢
corner). The arrangement is kept as fractions of the screen, so it follows other display sizes;
it is saved between runs, and named arrangements can be saved, loaded and deleted. Tile is a
toggle (on by default): while it is on, the windows are tiled for the current shape of the screen
(wide or tall) whenever home gets the focus or the screen changes size. Moving or resizing a
window, or loading a saved arrangement, turns it off."""
import os, shlex, shutil, time

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, DataTable, Input, Label, OptionList, Select, Static
from textual.widgets.option_list import Option

from . import claude, core

DOT = {"busy": "●", "waiting": "◐", "idle": "○", "none": "✕", "starting": "…"}
LAYOUT = os.path.join(core.STATE, "home-layout.json")
PANELS = ("projects", "notify", "sessions", "tabs")
TITLES = {"projects": "projects", "notify": "notifications", "sessions": "sessions", "tabs": "open tabs"}
MIN_W, MIN_H = 18, 5


def projects():
    """folders under the home base, plus folders of open tabs outside it"""
    out = [core.HOME]
    for d in sorted(os.listdir(core.HOME), key=str.lower):
        p = os.path.join(core.HOME, d)
        if not d.startswith(".") and os.path.isdir(p):
            out.append(p)
    for p in core.CFG.get("projects", []):          # imported / added in deck setup
        p = os.path.abspath(os.path.expanduser(p))
        if p not in out and os.path.isdir(p):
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


def tiled(cols, rows):
    """an arrangement (fractions x, y, w, h) for this screen shape"""
    if cols < 64:                   # a side column (e.g. next to Dr w(AI)tson's panel): stacked
        return {"notify": [0, 0, 1, .3], "sessions": [0, .3, 1, .3],
                "tabs": [0, .6, 1, .22], "projects": [0, .82, 1, .18]}
    if cols >= rows * 2.6:          # wide: projects | notifications | sessions over tabs
        return {"projects": [0, 0, .2, 1], "notify": [.2, 0, .44, 1],
                "sessions": [.64, 0, .36, .6], "tabs": [.64, .6, .36, .4]}
    if cols >= rows * 1.6:          # medium: notifications on top, three below
        return {"notify": [0, 0, 1, .45], "projects": [0, .45, .28, .55],
                "sessions": [.28, .45, .42, .55], "tabs": [.7, .45, .3, .55]}
    return {"notify": [0, 0, 1, .38], "projects": [0, .38, .45, .3],   # tall
            "tabs": [.45, .38, .55, .3], "sessions": [0, .68, 1, .32]}


class Panel(Vertical):
    """a small window: drag the top border to move, the right/bottom border or corner to resize"""
    DEFAULT_CSS = """
    Panel { position: absolute; border: round $primary-darken-1; border-title-color: $text;
            border-subtitle-color: $text-muted; background: $surface; }
    Panel.drag { border: round $accent; }
    """

    def __init__(self, key, *children):
        super().__init__(*children, id=f"p-{key}")
        self.key = key
        self.border_title = f"⠿ {TITLES[key]}"
        self.border_subtitle = "◢"
        self.mode = None

    def on_mouse_down(self, ev: events.MouseDown):
        w, h = self.outer_size
        x, y = ev.x, ev.y
        if y == 0:
            self.mode = "move"
        elif y >= h - 1 or x >= w - 1:
            self.mode = ("w" if x >= w - 1 else "") + ("h" if y >= h - 1 else "")
            if y >= h - 1 and x >= w - 4:
                self.mode = "wh"
        else:
            return
        self.app.raise_panel(self)
        self.start = (ev.screen_x, ev.screen_y, *self.app.cells(self.key))
        self.moved = False
        self.add_class("drag")
        self.capture_mouse()
        ev.stop()

    def on_mouse_move(self, ev: events.MouseMove):
        if not self.mode:
            return
        sx, sy, x, y, w, h = self.start
        dx, dy = ev.screen_x - sx, ev.screen_y - sy
        if dx or dy:
            self.moved = True
        if self.mode == "move":
            self.app.place(self.key, x + dx, y + dy, w, h)
        else:
            self.app.place(self.key, x, y, w + (dx if "w" in self.mode else 0), h + (dy if "h" in self.mode else 0))

    def on_mouse_up(self, ev: events.MouseUp):
        if self.mode:
            self.mode = None
            self.remove_class("drag")
            self.release_mouse()
            if self.moved:
                self.app.set_tile(False)      # a hand-made arrangement: no more automatic tiling
            self.app.save_layout()


class Home(App):
    CSS = """
    #bar { height: 1; padding: 0 1; background: $panel; layout: horizontal; }
    #bar.narrow { height: 2; layout: vertical; }
    #bar1 { width: 1fr; height: 1; }
    #bar2 { width: auto; height: 1; }
    #bar.narrow #bar1, #bar.narrow #bar2 { width: 100%; }
    #bar Label { padding: 0 1 0 0; text-style: bold; color: $warning; }
    #bar Button { margin: 0 0 0 1; width: auto; min-width: 4; }
    #bar Select { width: 22; margin: 0 0 0 1; }
    #bar #agent { width: 36; }
    #bar Input { width: 16; margin: 0 0 0 1; }
    #desk { height: 1fr; }
    #projects { height: 1fr; border: none; }
    #other { border: none; height: 1; }
    #sessions, #tabs { height: 1fr; border: none; }
    #nlist { height: 1fr; }
    .card { height: auto; margin: 0 0 1 0; padding: 0 1; border-left: thick $primary; background: $boost; }
    .card .hd { height: 1; text-style: bold; }
    .card .q { height: auto; margin: 0 0 0 0; }
    .card .row { height: auto; }
    .card .row Button { margin: 0 1 0 0; }
    .card .ans { width: 1fr; }
    #empty { color: $text-muted; padding: 1 1; }
    #hint { height: 1; padding: 0 1; color: $text-muted; }
    #bar Button#tile.on { background: $success; color: $text; text-style: bold; }
    """
    BINDINGS = [Binding("n", "new", "new session"), Binding("f5", "reload", "reload"),
                Binding("t", "tile", "tile on/off")]

    def compose(self) -> ComposeResult:
        with Container(id="bar"):
          with Horizontal(id="bar1"):
            yield Label("Agent Deck")
            yield Button("New session", id="new", variant="primary", compact=True)
            yield Select([(v, k) for k, v in core.AGENTS.items()], value="claude", allow_blank=False,
                         id="agent", compact=True, tooltip="which agent a new session runs")
            yield Button("Restore", id="restore", compact=True, tooltip="open the tabs of the last snapshot")
            if shutil.which("cc-session"):
                yield Button("Snapshot", id="save", compact=True, tooltip="save the open sessions (cc-session)")
          with Horizontal(id="bar2"):
            yield Select([], prompt="arrangements", id="layouts", compact=True)
            yield Input(placeholder="name…", id="lname", compact=True)
            yield Button("Save", id="lsave", compact=True, tooltip="save this arrangement under the name")
            yield Button("Del", id="ldel", compact=True, tooltip="delete the chosen arrangement")
            yield Button("Settings", id="settings", compact=True,
                         tooltip="the settings from the setup: view, panes, shell, agents, autopilot; uninstall")
            yield Button("Tile", id="tile", compact=True,
                         tooltip="on: the windows are tiled for this screen whenever home is shown; "
                                 "moving or resizing a window turns it off")
        with Container(id="desk"):
            yield Panel("projects", OptionList(id="projects"), Input(placeholder="other folder…", id="other", compact=True))
            yield Panel("notify", VerticalScroll(id="nlist"))
            yield Panel("sessions", DataTable(id="sessions", cursor_type="row"))
            yield Panel("tabs", DataTable(id="tabs", cursor_type="row"))
        yield Label("drag a window's top border to move it, its right/bottom border or ◢ to resize · t tile on/off · n new",
                    id="hint")

    # ---------------------------------------------------------------- layout
    def on_mount(self):
        self.theme = "textual-dark"
        self.cwd = core.HOME
        self.nsig = None
        d = core.load(LAYOUT, {}) or {}
        self.saved = d.get("saved", {})
        self.frac = d.get("current") or {}
        self.set_tile(d.get("tile", True), save=False)
        s = self.query_one("#sessions", DataTable)
        s.add_columns("", "session", "last used")
        t = self.query_one("#tabs", DataTable)
        t.add_columns("", "", "#", "tab", "folder")
        self.load_layouts()
        self.load_projects()
        self.load_sessions()
        self.load_tabs()
        self.call_later(self.load_notes)
        self.set_interval(3, self.load_tabs)
        self.set_interval(2, self.load_notes)
        self.call_after_refresh(self.apply_layout)

    def desk_size(self):
        r = self.query_one("#desk").size
        return max(r.width, 20), max(r.height, 10)

    def apply_layout(self):
        W, H = self.desk_size()
        if self.tile or set(self.frac) != set(PANELS):
            self.frac = tiled(W, H)
        for k in PANELS:
            self.place(k, *self.cells(k), save=False)

    def cells(self, key):
        W, H = self.desk_size()
        fx, fy, fw, fh = self.frac[key]
        x, y = round(fx * W), round(fy * H)
        return x, y, round((fx + fw) * W) - x, round((fy + fh) * H) - y

    def place(self, key, x, y, w, h, save=False):
        W, H = self.desk_size()
        w, h = max(MIN_W, min(w, W)), max(MIN_H, min(h, H))
        x, y = max(0, min(x, W - w)), max(0, min(y, H - h))
        p = self.query_one(f"#p-{key}")
        p.styles.offset = (x, y)
        p.styles.width, p.styles.height = w, h
        self.frac[key] = [x / W, y / H, w / W, h / H]
        if save:
            self.save_layout()

    def raise_panel(self, panel):
        desk = self.query_one("#desk")
        if desk.children[-1] is not panel:
            desk.move_child(panel, after=desk.children[-1])

    def on_resize(self, ev):
        self.query_one("#bar").set_class(ev.size.width < 136, "narrow")
        self.call_after_refresh(self.apply_layout)

    def save_layout(self):
        core.save(LAYOUT, {"current": self.frac, "saved": self.saved, "tile": self.tile})

    def set_tile(self, on, save=True):
        self.tile = bool(on)
        b = self.query_one("#tile", Button)
        b.label = "Tile ✓" if self.tile else "Tile"
        b.set_class(self.tile, "on")
        if self.tile:
            self.call_after_refresh(self.apply_layout)
        if save:
            self.save_layout()

    def on_app_focus(self, ev):
        if self.tile:                 # home came into view (tmux focus events): tile for this screen
            self.call_after_refresh(self.apply_layout)

    def load_layouts(self):
        sel = self.query_one("#layouts", Select)
        sel.set_options([(n, n) for n in sorted(self.saved)])

    def action_tile(self):
        self.set_tile(not self.tile)

    def on_select_changed(self, ev):
        if ev.select.id == "agent":
            return
        if ev.select.id == "layouts" and ev.value in self.saved:
            self.frac = {k: list(v) for k, v in self.saved[ev.value].items()}
            self.set_tile(False, save=False)   # a saved arrangement replaces the tiling
            self.apply_layout()
            self.save_layout()
            self.query_one("#lname", Input).value = ev.value

    def layout_save(self):
        name = self.query_one("#lname", Input).value.strip()[:30]
        if not name:
            self.notify("type a name for the arrangement first", severity="warning")
            return
        self.saved[name] = {k: list(v) for k, v in self.frac.items()}
        self.save_layout()
        self.load_layouts()
        self.query_one("#layouts", Select).value = name
        self.notify(f"arrangement '{name}' saved")

    def layout_del(self):
        sel = self.query_one("#layouts", Select)
        name = sel.value if sel.value in self.saved else self.query_one("#lname", Input).value.strip()
        if name in self.saved:
            del self.saved[name]
            self.save_layout()
            self.load_layouts()
            self.notify(f"arrangement '{name}' deleted")
        else:
            self.notify("choose an arrangement to delete", severity="warning")

    # ---------------------------------------------------------------- projects, sessions, tabs
    def load_projects(self):
        ol = self.query_one("#projects", OptionList)
        ol.clear_options()
        self.plist = projects()
        open_cwds = {}
        for t in core.registry().values():
            if not t.get("closed"):
                open_cwds[t.get("cwd")] = open_cwds.get(t.get("cwd"), 0) + 1
        for p in self.plist:
            label = f"{short(core.HOME)} (home)" if p == core.HOME else os.path.relpath(p, core.HOME) if p.startswith(core.HOME + "/") else short(p)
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
        self.query_one("#p-sessions").border_title = f"⠿ sessions in {short(self.cwd)}"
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
            t.add_row(Text("▌", style=w["@color"] or "white"), DOT.get(st, "?"), w["window_index"],
                      Text(w["@title"][:40], style=w["@color"] or ""), short(cwd), key=w["window_id"])
        if cur is not None and t.row_count:
            t.move_cursor(row=min(cur, t.row_count - 1))

    # ---------------------------------------------------------------- notifications
    async def load_notes(self):
        if getattr(self, "_nbusy", False):
            return
        self._nbusy = True
        try:
            await self._load_notes()
        finally:
            self._nbusy = False

    async def _load_notes(self):
        from . import notify, overview
        colors = {w["@deck_id"]: (w["@color"], w["window_id"]) for w in core.windows()}
        waits = [c for c in overview.snapshot() if c["question"]]
        asks = notify.pending()
        sig = [("w", c["id"], c["question"]["title"], c["question"]["text"][-200:]) for c in waits] + \
              [("a", n["id"]) for n in asks]
        undelivered = [n for n in notify.items("answered") if not n["delivered"]]
        nt = len(waits) + len(asks)
        self.query_one("#p-notify").border_title = f"⠿ notifications{f'  ({nt})' if nt else ''}"
        self.query_one("#p-notify").border_subtitle = \
            (f"{len(undelivered)} answer(s) on the way  " if undelivered else "") + "◢"
        if sig == self.nsig:
            for card in self.query(".card"):
                if getattr(card, "since", None):
                    card.query_one(".hd", Static).update(self.card_head(card.head, card.color, card.since))
            return
        self.nsig = sig
        box = self.query_one("#nlist", VerticalScroll)
        typed = {c.id: c.query_one(Input).value for c in self.query(".card") if c.query(Input)}
        await box.remove_children()
        cards = []
        for c in waits:
            color, wid = colors.get(c["id"], ("", c["wid"]))
            q = c["question"]
            body = (q["title"] + ("\n" + q["text"][-500:] if q["text"] else "")).strip()
            btns = [Button(f"{o['n']}. {o['label'][:60]}", id=f"w-{c['id']}-{o['n']}", compact=True,
                           variant="success" if o["n"] == 1 else "default") for o in q["options"]]
            btns += [Button("Esc", id=f"w-{c['id']}-esc", compact=True, tooltip="cancel the prompt"),
                     Button("↗ jump", id=f"j-{wid.lstrip('@')}", compact=True)]
            cards.append(self.card(f"wait-{c['id']}", f"◐ {c['title'][:50]} · needs permission", color, None,
                                   body, [Horizontal(*btns, classes="row")]))
        for n in asks:
            color, wid = colors.get(n["tab"], ("", None))
            opts = [Button(o[:60], id=f"o-{n['id']}-{i}", compact=True) for i, o in enumerate(n["options"])]
            rows = [Horizontal(*opts, classes="row")] if opts else []
            rows.append(Horizontal(Input(placeholder="your answer, Enter sends", id=f"i-{n['id']}", classes="ans",
                                         compact=True),
                                   *([Button("↗ jump", id=f"j-{wid.lstrip('@')}", compact=True)] if wid else []),
                                   Button("dismiss", id=f"d-{n['id']}", compact=True), classes="row"))
            cards.append(self.card(f"ask-{n['id']}", f"? {n['title'][:50]} asks", color, n["time"],
                                   n["question"], rows))
        if not cards:
            await box.mount(Static("Nothing waiting for you. Agents leave questions here with `deck ask`; "
                             "tabs stuck at a permission prompt show up here too.", id="empty"))
        for card in cards:
            await box.mount(card)
            inp = card.query(Input)
            if inp and card.id in typed:
                inp.first().value = typed[card.id]

    def card_head(self, head, color, since):
        t = Text()
        t.append(head, style=f"bold {color}" if color else "bold")
        if since:
            t.append(f"  · {ago(since)}", style="dim")
        return t

    def card(self, cid, head, color, since, body, rows):
        c = Vertical(Static(self.card_head(head, color, since), classes="hd"),
                     Static(Text(body), classes="q"), *rows, classes="card", id=cid)
        c.head, c.color, c.since = head, color, since
        if color:
            c.styles.border_left = ("thick", color)
        return c

    def note_action(self, bid):
        from . import notify, overview
        kind, rest = bid.split("-", 1)
        try:
            if kind == "j":
                core.goto("@" + rest, core.window_of("home"))
            elif kind == "w":
                tab, key = rest.rsplit("-", 1)
                overview.answer(tab, key)
                self.notify("answered")
            elif kind == "o":
                nid, i = rest.rsplit("-", 1)
                n = next(n for n in notify.pending() if n["id"] == nid)
                notify.answer(nid, n["options"][int(i)])
                self.notify("answered: it reaches the agent when it is idle")
            elif kind == "d":
                notify.dismiss(rest)
        except (ValueError, StopIteration) as e:
            self.notify(str(e) or "no longer open", severity="warning")
        self.nsig = None
        self.set_timer(0.6, self.load_notes)

    # ---------------------------------------------------------------- events
    def on_option_list_option_selected(self, ev):
        self.cwd = ev.option.id
        self.load_sessions()

    def on_input_submitted(self, ev):
        if ev.input.id == "other":
            p = os.path.abspath(os.path.expanduser(ev.value.strip()))
            if os.path.isdir(p):
                self.cwd = p
                self.load_sessions()
                ev.input.value = ""
            else:
                self.notify(f"no such folder: {p}", severity="error")
        elif ev.input.id == "lname":
            self.layout_save()
        elif ev.input.id and ev.input.id.startswith("i-") and ev.value.strip():
            from . import notify
            try:
                notify.answer(ev.input.id[2:], ev.value)
                self.notify("answered: it reaches the agent when it is idle")
            except ValueError as e:
                self.notify(str(e), severity="warning")
            self.nsig = None
            self.set_timer(0.3, self.load_notes)

    def on_data_table_row_selected(self, ev):
        key = ev.row_key.value
        if ev.data_table.id == "tabs":
            core.goto(key, core.window_of("home"))
        elif key == "__new__":
            self.action_new()
        elif key in self.opened:
            core.goto(self.opened[key], core.window_of("home"))
        else:
            title = None
            for it in claude.past_sessions(self.cwd):
                if it["session"] == key:
                    title = it["title"]
            tab = core.open_tab(self.cwd, resume=key, title=title, select=False)
            core.goto(core.window_of(tab), core.window_of("home"))

    def on_button_pressed(self, ev):
        b = ev.button.id or ""
        if b == "new":
            self.action_new()
        elif b == "restore":
            from . import cli
            n = cli.restore_snapshot()
            self.notify(f"opened {n} tab(s)" if n else "nothing to restore")
        elif b == "save":
            os.system("cc-session save --quiet")
            self.notify("snapshot saved")
        elif b == "lsave":
            self.layout_save()
        elif b == "ldel":
            self.layout_del()
        elif b == "tile":
            self.action_tile()
        elif b == "settings":
            import threading     # the popup blocks until it closes
            threading.Thread(target=core.popup, args=(f"{shlex.quote(core.DECK)} settings", "settings",
                                                     core.window_of("home")), daemon=True).start()
        elif b[:2] in ("j-", "w-", "o-", "d-"):
            self.note_action(b)

    def action_new(self):
        agent = self.query_one("#agent", Select).value
        title = None
        if agent != "claude":
            title = f"{os.path.basename(self.cwd)} · {'OpenCode' if agent == 'opencode' else 'local model'}"
        tab = core.open_tab(self.cwd, agent=agent, title=title, select=False)
        core.goto(core.window_of(tab), core.window_of("home"))

    async def action_reload(self):
        self.load_projects()
        self.load_sessions()
        self.load_tabs()
        self.nsig = None
        await self.load_notes()


def main():
    Home().run(mouse=True)
