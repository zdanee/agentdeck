# bundled copy of Claude Access (access.py, the settings model) for machines without ~/claude/claude-access
#!/usr/bin/env python3
"""Claude Access model: see and change where Claude Code may explore on this machine.
(no GUI here: imported by app.py and by Agent Deck)

Reads and writes the "permissions" section of Claude Code's settings files:
  - additionalDirectories      -> extra working folders
  - allow Read(...)/Edit(...)  -> read-only / read-and-edit places
  - deny  Read(...)/Edit(...)  -> blocked places
"""
import json
import os
import re
import shutil
from dataclasses import dataclass, field

HOME = os.path.expanduser("~")
DEFAULT_PROJECT = os.path.join(HOME, "claude")

RULE_RE = re.compile(r"^(Read|Edit|Write|MultiEdit|NotebookEdit)(?:\((.*)\))?$")
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

LEVELS = [
    ("workdir", "Working folder (read freely, edits follow the permission mode)"),
    ("read", "Read only"),
    ("edit", "Read and edit, no prompts"),
    ("block", "Blocked (never read or edit)"),
]
LEVEL_LABEL = {"workdir": "working folder", "read": "read", "edit": "edit", "block": "BLOCKED"}


# ---------------------------------------------------------------- settings files

@dataclass
class SettingsFile:
    key: str          # "user" | "project" | "local"
    label: str
    path: str
    base: str         # folder that "/relative" rule paths resolve against

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}

    def save(self, data):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        if os.path.exists(self.path):
            shutil.copy2(self.path, self.path + ".bak")
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, self.path)


def settings_files(project):
    return [
        SettingsFile("user", "All projects", os.path.join(HOME, ".claude", "settings.json"), project),
        SettingsFile("project", "This project (shared)", os.path.join(project, ".claude", "settings.json"), project),
        SettingsFile("local", "This project (local)", os.path.join(project, ".claude", "settings.local.json"), project),
    ]


# ---------------------------------------------------------------- rule paths

def resolve_rule_path(spec, base):
    """Turn a rule path spec into (absolute folder or pattern, is_everything)."""
    if spec is None or spec in ("", "**", "/**", "//**"):
        return "/", True
    if spec.startswith("//"):
        p = spec[1:]
    elif spec.startswith("~/") or spec == "~":
        p = HOME + spec[1:]
    elif spec.startswith("/"):
        p = os.path.join(base, spec[1:])
    else:
        p = os.path.join(base, spec[2:] if spec.startswith("./") else spec)
    for suffix in ("/**", "/*"):
        if p.endswith(suffix):
            p = p[: -len(suffix)] or "/"
            break
    return os.path.normpath(p), False


def rule_spec(folder):
    folder = os.path.normpath(os.path.abspath(os.path.expanduser(folder)))
    return "/" + folder.rstrip("/") + "/**" if folder != "/" else "//**"


def norm_dir(path, base):
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        path = os.path.join(base, path)
    return os.path.normpath(path)


# ---------------------------------------------------------------- model

@dataclass
class Place:
    path: str
    source: SettingsFile | None          # None = implicit (the project folder)
    access: set = field(default_factory=set)   # workdir/read/edit/block
    entries: list = field(default_factory=list)  # (list name, raw value)
    everything: bool = False

    @property
    def access_text(self):
        if self.source is None:
            return "project folder"
        order = ["block", "workdir", "edit", "read"]
        parts = [LEVEL_LABEL[a] for a in order if a in self.access]
        if "edit" in self.access and "read" in self.access:
            parts.remove("read")
        return ", ".join(parts)


def collect(project):
    places = [Place(project, None, {"workdir"})]
    for sf in settings_files(project):
        perms = sf.load().get("permissions") or {}
        by_path = {}

        def place_for(path, everything=False):
            key = "<everything>" if everything else path
            if key not in by_path:
                by_path[key] = Place("(everywhere)" if everything else path, sf, everything=everything)
            return by_path[key]

        for d in perms.get("additionalDirectories") or []:
            if isinstance(d, str):
                p = place_for(norm_dir(d, sf.base))
                p.access.add("workdir")
                p.entries.append(("additionalDirectories", d))
        for listname in ("allow", "deny"):
            for rule in perms.get(listname) or []:
                m = RULE_RE.match(rule) if isinstance(rule, str) else None
                if not m:
                    continue
                tool, spec = m.groups()
                path, everything = resolve_rule_path(spec, sf.base)
                p = place_for(path, everything)
                if listname == "deny":
                    p.access.add("block")
                else:
                    p.access.add("edit" if tool in EDIT_TOOLS else "read")
                p.entries.append((listname, rule))
        places.extend(sorted(by_path.values(), key=lambda p: p.path))
    return places


def revoke(place):
    sf = place.source
    data = sf.load()
    perms = data.get("permissions") or {}
    for listname, raw in place.entries:
        items = perms.get(listname) or []
        if raw in items:
            items.remove(raw)
        if not items:
            perms.pop(listname, None)
    if perms:
        data["permissions"] = perms
    else:
        data.pop("permissions", None)
    sf.save(data)


def grant(sf, folder, level):
    folder = os.path.normpath(os.path.abspath(os.path.expanduser(folder)))
    spec = rule_spec(folder)
    data = sf.load()
    perms = data.setdefault("permissions", {})

    # Drop whatever this file already says about the folder, then add the new level.
    for place in collect_file(sf, folder):
        for listname, raw in place.entries:
            if raw in (perms.get(listname) or []):
                perms[listname].remove(raw)

    def add(listname, value):
        items = perms.setdefault(listname, [])
        if value not in items:
            items.append(value)

    if level == "workdir":
        add("additionalDirectories", folder)
    elif level == "read":
        add("allow", f"Read({spec})")
    elif level == "edit":
        add("allow", f"Read({spec})")
        add("allow", f"Edit({spec})")
    elif level == "block":
        add("deny", f"Read({spec})")
        add("deny", f"Edit({spec})")
    for listname in list(perms):
        if isinstance(perms[listname], list) and not perms[listname]:
            del perms[listname]
    sf.save(data)


def collect_file(sf, folder):
    return [p for p in collect(sf.base) if p.source and p.source.path == sf.path and p.path == folder]


def get_block_outside(project):
    for sf in reversed(settings_files(project)):   # local > project > user
        perms = sf.load().get("permissions") or {}
        if "blockReadsOutsideWorkingDirectories" in perms:
            return bool(perms["blockReadsOutsideWorkingDirectories"]), sf
    return False, None


def set_block_outside(sf, value):
    data = sf.load()
    data.setdefault("permissions", {})["blockReadsOutsideWorkingDirectories"] = value
    sf.save(data)
