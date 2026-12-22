"""context outputs of a tab: what the agent shows the user next to the conversation.

~/claude/.deck/tabs/<tab>/out/index.jsonl   {n, time, kind, title, file}
kinds: text, markdown, code, image, model (3D), log
"""
import json, os, shutil, time

from . import core

TEXT = {".txt", ".log", ".csv", ".tsv", ".ini", ".cfg", ".conf"}
MARKDOWN = {".md", ".markdown"}
IMAGE = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}
MODEL = {".stl", ".obj", ".glb", ".gltf", ".ply", ".3mf", ".step", ".stp", ".off", ".fbx", ".dae"}
COPY_LIMIT = 64 << 20


def kind_of(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in MARKDOWN:
        return "markdown"
    if ext in IMAGE:
        return "image"
    if ext in MODEL:
        return "model"
    if ext in TEXT:
        return "text"
    return "code"


def out_dir(tab):
    return os.path.join(core.tab_dir(tab), "out")


def items(tab):
    out = []
    try:
        for line in open(os.path.join(out_dir(tab), "index.jsonl")):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return out


def _next(tab):
    its = items(tab)
    return (its[-1]["n"] + 1) if its else 1


def add(tab, src=None, text=None, kind=None, title=None, name=None):
    """store a file (copied, or linked when big) or a text; returns the item"""
    d = out_dir(tab)
    os.makedirs(d, exist_ok=True)
    n = _next(tab)
    if src is not None:
        src = os.path.abspath(src)
        base = name or os.path.basename(src)
        dst = os.path.join(d, f"{n:04d}-{base}")
        if os.path.getsize(src) <= COPY_LIMIT:
            shutil.copy2(src, dst)
        else:
            os.symlink(src, dst)
        kind = kind or kind_of(src)
        title = title or base
        item = {"n": n, "time": time.strftime("%H:%M:%S"), "kind": kind, "title": title,
                "file": os.path.basename(dst), "source": src}
    else:
        kind = kind or "markdown"
        ext = ".md" if kind == "markdown" else ".txt"
        dst = os.path.join(d, f"{n:04d}-{name or 'note'}{ext}")
        with open(dst, "w") as f:
            f.write(text or "")
        first = (text or "").strip().splitlines()[0] if (text or "").strip() else "note"
        item = {"n": n, "time": time.strftime("%H:%M:%S"), "kind": kind,
                "title": title or first.lstrip("# ")[:60], "file": os.path.basename(dst)}
    with open(os.path.join(d, "index.jsonl"), "a") as f:
        f.write(json.dumps(item, ensure_ascii=False) + "\n")
    try:
        core.ensure_viewer(tab)     # the context pane may be hidden in the settings
    except Exception:
        pass
    return item


def path_of(tab, item):
    return os.path.join(out_dir(tab), item["file"])


def remove(tab, n):
    keep = [i for i in items(tab) if i["n"] != n]
    for i in items(tab):
        if i["n"] == n:
            try:
                os.remove(path_of(tab, i))
            except OSError:
                pass
    with open(os.path.join(out_dir(tab), "index.jsonl"), "w") as f:
        for i in keep:
            f.write(json.dumps(i, ensure_ascii=False) + "\n")


def render_model(path, out_png, size=(900, 700)):
    """3D -> png snapshot with f3d (offscreen)"""
    import subprocess
    if os.path.exists(out_png) and os.path.getmtime(out_png) >= os.path.getmtime(path):
        return out_png
    r = subprocess.run(["f3d", path, f"--output={out_png}", f"--resolution={size[0]},{size[1]}",
                        "--no-background", "--up=+Z", "--camera-direction=-1,1,-0.6"],
                       capture_output=True, text=True, timeout=60)
    return out_png if r.returncode == 0 and os.path.exists(out_png) else None
