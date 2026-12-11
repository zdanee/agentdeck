"""the context pane of a tab: a list of what the agent showed, and a preview.

text / markdown / code are rendered as text. Images and 3D snapshots are real pixels (sixel, through
tmux) when a terminal looking at this tab supports it, otherwise chafa text art. DECK_GRAPHICS=
sixel|text forces one.
mouse: click an item to view it; buttons open it full size or delete it."""
import os, re, subprocess

from rich.syntax import Syntax
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Label, ListItem, ListView, Markdown, Static

from . import core, outputs

ICON = {"text": "≡", "markdown": "¶", "code": "‹›", "image": "▣", "model": "◆", "log": "≡"}
CURSOR = re.compile(r"\x1b\[\?25[lh]")


def chafa(path, w, h):
    try:
        r = subprocess.run(["chafa", "--format", "symbols", "--size", f"{w}x{h}", "--animate", "off", path],
                           capture_output=True, text=True, timeout=30)
        return Text.from_ansi(CURSOR.sub("", r.stdout))
    except (OSError, subprocess.TimeoutExpired) as e:
        return Text(f"chafa failed: {e}")


VENDOR = os.path.join(core.CODE, "vendor", "py")


def graphics():
    """'sixel' when a client showing this tab (or, if none, any client) can draw sixel images"""
    force = os.environ.get("DECK_GRAPHICS")
    if force in ("sixel", "text"):
        return force
    try:
        wid = core.tmux("display", "-p", "-t", os.environ.get("TMUX_PANE", ""), "#{window_id}")
        rows = [l.split(" ", 1) for l in core.tmux("list-clients", "-F", "#{window_id} #{client_termfeatures}").splitlines()]
    except Exception:
        return "text"
    mine = [f for w, f in rows if w == wid]
    pool = mine or [f for _, f in rows]
    return "sixel" if any("sixel" in f.split(",") for f in pool) else "text"


def fit(path, w, h):
    """cells (cols, rows) for the image inside w x h, keeping its shape (a cell is ~1:2)"""
    try:
        from PIL import Image as PILImage
        iw, ih = PILImage.open(path).size
    except Exception:
        return w, h
    cols, rows = w, max(1, round(w * ih / iw / 2))
    if rows > h:
        rows, cols = h, max(1, round(h * 2 * iw / ih))
    return cols, rows


class SixelPic(Static):
    """an empty box the size of the picture; the viewer writes the sixel image into it after
    every screen update (post_display_hook). Drawing it through Textual's own output does not
    work in tmux: the compositor drops the cursor move in front of it, and any repaint of the
    box erases the image."""

    def __init__(self, sixel, cols, rows):
        super().__init__("")
        self.sixel = sixel
        self.styles.width, self.styles.height = cols, rows


def _cell_px():
    """pixel size of one character cell: from the pane's current size (tmux passes the pixel
    size of the client that sizes the window), else the start-up probe, else 10x20"""
    try:
        import fcntl, struct, sys, termios
        rows, cols, xp, yp = struct.unpack("HHHH", fcntl.ioctl(sys.__stdout__.fileno(), termios.TIOCGWINSZ, b"\0" * 8))
        if xp and yp and cols and rows:
            return max(1, xp // cols), max(1, yp // rows)
    except Exception:
        pass
    try:
        from textual_image._terminal import get_cell_size
        c = get_cell_size()
        return c.width or 10, c.height or 20
    except Exception:
        return 10, 20


def picture(path, w, h):
    """a widget showing the image file: sixel pixels or chafa symbols"""
    mode = graphics()
    if os.environ.get("DECK_VIEWER_DEBUG"):
        with open(os.path.join(core.STATE, "viewer-debug.log"), "a") as f:
            f.write(f"{path} mode={mode} box={w}x{h}\n")
    if mode == "sixel":
        try:
            from PIL import Image as PILImage
            from textual_image._sixel import image_to_sixels
            cw, ch = _cell_px()
            im = PILImage.open(path)
            im.load()
            im = im.convert("RGBA")
            scale = min(w * cw / im.width, h * ch / im.height)
            cols = max(1, min(w, int(im.width * scale // cw)))
            rows = max(1, min(h, int(im.height * scale // ch)))
            im = im.resize((max(1, cols * cw), max(1, rows * ch)), PILImage.LANCZOS)
            bg = PILImage.new("RGBA", im.size, (15, 23, 32, 255))
            bg.alpha_composite(im)
            return SixelPic(image_to_sixels(bg.convert("RGB")), cols, rows)
        except Exception as e:      # fall back to text art
            return Static(Text.assemble(chafa(path, w, h), f"\n(sixel failed: {e})"))
    return Static(chafa(path, w, h))


class Viewer(App):
    CSS = """
    Screen { layout: vertical; }
    #top { height: 1; background: $panel; }
    #title { width: 1fr; padding: 0 1; text-style: bold; }
    #top Button { min-width: 6; height: 1; border: none; margin: 0 0 0 1; }
    #body { height: 1fr; }
    #list { width: 26; border-right: solid $panel-lighten-2; }
    #list.hidden { display: none; }
    #preview { width: 1fr; padding: 0 1; }
    #empty { padding: 1 2; color: $text-muted; }
    """
    BINDINGS = [Binding("l", "toggle_list", "list"), Binding("o", "open", "open"),
                Binding("delete", "delete", "delete"), Binding("r", "refresh", "refresh")]

    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        self.items = []
        self.sel = None
        self.stamp = None
        self.follow = True     # jump to new items as they arrive

    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield Label("context", id="title")
            yield Button("☰", id="b-list", tooltip="show/hide the list (l)")
            yield Button("open", id="b-open", tooltip="open full size (o)")
            yield Button("✕", id="b-del", tooltip="delete this item (Del)")
        with Horizontal(id="body"):
            yield ListView(id="list")
            with VerticalScroll(id="preview"):
                yield Static("Nothing here yet.\n\nThe agent puts things here with\n  deck show FILE\n  deck note TEXT",
                             id="empty")

    def on_mount(self):
        self.theme = "textual-dark"
        self.set_interval(0.7, self.poll)
        self.poll()

    # --- data ---
    def index_stamp(self):
        try:
            return os.stat(os.path.join(outputs.out_dir(self.tab), "index.jsonl")).st_mtime_ns
        except OSError:
            return None

    def poll(self):
        st = self.index_stamp()
        if st == self.stamp:
            return
        self.stamp = st
        old = {i["n"] for i in self.items}
        self.items = outputs.items(self.tab)
        lv = self.query_one("#list", ListView)
        lv.clear()
        for it in reversed(self.items):
            lv.append(ListItem(Label(f"{ICON.get(it['kind'], '·')} {it['title'][:22]}"), name=str(it["n"])))
        new = [i for i in self.items if i["n"] not in old]
        if self.items and (self.sel is None or (new and self.follow)):
            self.show(self.items[-1])
        elif not self.items:
            self.sel = None

    # --- preview ---
    def show(self, it):
        self.sel = it
        if it["kind"] in ("image", "model") and not getattr(self, "_settled", False):
            # the first layout pass is still moving things: a sixel drawn now would be painted over
            if not getattr(self, "_pending", None):
                def go():
                    self._settled, self._pending = True, None
                    self.show(self.sel)
                self._pending = self.set_timer(0.6, go)
            return
        self.query_one("#title", Label).update(f"{ICON.get(it['kind'], '')} {it['title']}  ·  {it['time']}")
        self.run_worker(self._render(it), group="preview", exclusive=True)

    async def _render(self, it):
        """replace the preview. The old one is fully removed first and a sixel picture is drawn
        again once the layout is still: tmux erases an image as soon as text is painted over it"""
        import asyncio
        pv = self.query_one("#preview", VerticalScroll)
        await pv.remove_children()
        path = outputs.path_of(self.tab, it)
        w = max(20, pv.size.width - 2)
        h = max(8, pv.size.height - 1)
        try:
            if it["kind"] == "markdown":
                await pv.mount(Markdown(open(path, errors="replace").read(200_000)))
            elif it["kind"] == "image":
                await pv.mount(picture(path, w, h))
            elif it["kind"] == "model":
                png = outputs.render_model(path, path + ".preview.png")
                await pv.mount(picture(png, w, h - 1) if png else Static(Text("could not render this model")))
                await pv.mount(Static(Text("open: rotate it in a 3D window (or the web view)", style="dim")))
            elif it["kind"] == "code":
                await pv.mount(Static(Syntax.from_path(path, line_numbers=True, word_wrap=False, theme="monokai")))
            else:
                await pv.mount(Static(Text(open(path, errors="replace").read(200_000))))
        except OSError as e:
            await pv.mount(Static(f"cannot read {path}: {e}"))
        if it["kind"] in ("image", "model"):
            await asyncio.sleep(0.3)
            self.redraw_pictures()

    def redraw_pictures(self):
        self.refresh()

    def post_display_hook(self):
        """after every screen update: (re)draw sixel pictures at their boxes"""
        drv = getattr(self, "_driver", None)
        if drv is None:
            return
        try:
            pics = list(self.query(SixelPic))
        except Exception:
            return
        out = []
        for p in pics:
            try:
                r = self.screen.find_widget(p).region
            except Exception:
                continue
            if r.width and r.height:
                out.append(f"\x1b7\x1b[{r.y + 1};{r.x + 1}H{p.sixel}\x1b8")
        if out:
            drv.write("".join(out))
            drv.flush()

    def on_list_view_selected(self, ev):
        n = int(ev.item.name)
        self.follow = n == self.items[-1]["n"]
        for it in self.items:
            if it["n"] == n:
                self.show(it)

    def on_resize(self, ev):
        # a narrow pane: the list starts hidden so the preview gets the width (☰ shows it)
        narrow = ev.size.width < 72
        if narrow != getattr(self, "_narrow", None):
            self._narrow = narrow
            self.query_one("#list").set_class(narrow, "hidden")
        if self.sel and self.sel["kind"] in ("image", "model"):
            # redraw once the layout has settled: text painted over a sixel image erases it
            if getattr(self, "_redraw", None):
                self._redraw.stop()
            self._redraw = self.set_timer(0.4, lambda: self.show(self.sel))

    def on_button_pressed(self, ev):
        {"b-list": self.action_toggle_list, "b-open": self.action_open, "b-del": self.action_delete}[ev.button.id]()

    # --- actions ---
    def action_toggle_list(self):
        self.query_one("#list").toggle_class("hidden")
        if self.sel:
            self.call_after_refresh(self.show, self.sel)

    def action_open(self):
        if not self.sel:
            return
        path = os.path.realpath(outputs.path_of(self.tab, self.sel))
        cmd = ["f3d", path] if self.sel["kind"] == "model" else ["xdg-open", path]
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def action_delete(self):
        if self.sel:
            outputs.remove(self.tab, self.sel["n"])
            self.sel = None
            self.query_one("#preview").remove_children()
            self.query_one("#title", Label).update("context")
            self.poll()

    def action_refresh(self):
        self.stamp = None
        self.poll()


def main(tab=None):
    # textual-image asks the terminal about graphics and cell size at import; that has to happen
    # before Textual owns the terminal, or the answer is lost and the viewer hangs
    import sys
    sys.path.insert(0, VENDOR)
    if os.environ.get("DECK_VIEWER_DEBUG"):
        import logging
        logging.basicConfig(filename=os.path.join(core.STATE, "viewer-debug.log"), level=logging.DEBUG,
                            format="%(asctime)s %(name)s %(message)s")
    try:
        import textual_image.widget  # noqa: F401
    except Exception:
        pass
    tab = tab or core.current_tab()
    if not tab:
        raise SystemExit("no tab: run inside a deck tab or pass the tab id")
    Viewer(tab).run(mouse=True)
