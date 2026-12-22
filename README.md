# Agent Deck

A tmux harness for many Claude Code sessions on this machine (the local cousin of Dr w(AI)tson).
Home base: `~/claude` by default (state in `<home base>/.deck/`).

## Screenshots

**A tab in the terminal:** the agent on the left; the context pane (what the agent shows you: images,
notes, code, 3D models) and a shell in the project folder on the right. The bar on top has one box
per session with its state (● working, ◐ waiting for you, ○ idle).

![Terminal view](docs/screenshots/terminal.png)

**The same in the browser** (`deck web`): sessions on the left, the context items as a list with previews.

![Browser view](docs/screenshots/browser.png)

**Home:** projects, their past sessions, the open tabs and the notification center: questions agents
left with `deck ask` (answer with a button or text, jump to the tab, dismiss) and agents waiting at a prompt.
The windows tile themselves (Tile ✓) until you move one.

![Home desk](docs/screenshots/home.png)

**Overview** (bar → overview): every session at a glance; a waiting question can be answered with 1-9
without opening its tab, and any agent can get a message.

![Overview](docs/screenshots/overview.png)

**Settings** (home → Settings): terminal or browser, panes, shell, the autopilot overseer, and uninstall.

![Settings](docs/screenshots/settings.png)

## Install

Debian / Ubuntu / Pop!_OS / Mint, Fedora / RHEL, Arch / Manjaro / CachyOS, openSUSE. As your normal user:

```sh
curl -fsSL https://raw.githubusercontent.com/zdanee/agentdeck/main/install.sh | bash
```

It installs the missing packages (tmux, git, python3-venv; optional chafa and ttyd) with sudo,
clones to `~/.local/share/agentdeck`, puts the Python packages in its own `.venv`, links `deck`
into `~/.local/bin`, adds a menu entry and the systemd user units, then starts `deck setup`:
Claude login, import of projects/sessions from a `.md` list (`deck import --template`), external
agents (OpenCode, a local or network model server such as Ollama or llama.cpp) and settings
(terminal or web by default, which panes a tab shows, which agent oversees autopilot).
Run the same line again to update. Claude Code itself: https://claude.com/claude-code

Later: `deck settings` (or **Settings** on the home tab) changes the same settings. Uninstall is at the
bottom of it (or `deck uninstall`): it asks first, writes the open tabs to `~/agentdeck-sessions-<date>.md`,
removes the services, links and the installed code, and stops the tmux server. The agents' sessions
stay in `~/.claude`, resumable with `claude --resume` or by another harness.

- `deck` opens it (Konsole, any terminal). Top bar: ⌂ home, one tab per session with a state dot
  (● working, ◐ amber = waiting for you, ○ idle, ✕ no agent), [+ new], [✕ close]. Mouse everywhere.
- Each tab: agent | context pane (what the agent shows: text, markdown, code, images, 3D) / shell pane.
- Home tab: projects under ~/claude, their past sessions (click to resume), open tabs, snapshots.
- Survives terminal and desktop crashes: the tmux server runs as `deck.service` (systemd --user);
  `deck-daemon.service` keeps tab states and the restore registry. After a reboot: `deck restore`.
- Agent side: `deck show FILE`, `deck note TEXT`, `deck term CMD` (skill: skill/deck, linked to ~/.claude/skills/deck).

Web: `deck web --open` (or [web] on the top bar) -> http://127.0.0.1:7700. Tab list with state dots
(the page title counts tabs waiting for you), the tab's terminal (ttyd), the context panel with images,
sandboxed markdown/code and a rotatable 3D viewer (STL, OBJ, GLB/GLTF, PLY, 3MF; other formats as an
f3d snapshot). Both side panels fold; the context panel resizes. Localhost only, token cookie, ttyd on
a private unix socket behind the server, agent content served under a CSP sandbox. The web service
(deck-web.service) only runs when started.

Access (via ~/claude/claude-access/access.py, the Claude-control app's model): [access] on the bar,
F2, or 🔒 on the web context panel. Lists what the tab's agent may read/edit (project folder, working
folders, read/edit rules, blocked places, "block reads outside"), grants and revokes per scope (all
projects / this project shared / this project local). Changes mark affected tabs ↻ until "Restart agent"
respawns claude with the session resumed. No plain CLI for granting, on purpose.

Cases (phase 4): `<project>/.deck/cases/<id>/` (case.json, timeline.jsonl, notes.md); private ones
get a `.gitignore` and stay out of the search. `deck case` (help: `deck case help`), [case] / F3 popup,
📁 on the web. A tab links to one case: its agent gets the case brief at session start (SessionStart
hook) and logs decisions / findings / actions with `deck case log`. `deck case search` looks through
all non-private cases under ~/claude (plus the current project).

Hooks (conf/claude-settings.json, passed with `claude --settings`, so deck tabs only): images the agent
Reads, receives from tools (screenshots) or just wrote with a shell command appear in the context pane.
Hook errors go to ~/claude/.deck/hook-errors.log; hooks never block the agent.

Usage (roadmap F): deck tabs have a status line (model · context · 5h · week) that also records
Claude Code's rate_limits (5-hour / weekly used % and reset times) in ~/claude/.deck/usage/.
`deck usage`, the usage figures on the top bar (click), and the web sidebar show both limits, the pace
(ETA to 100 % vs. the reset; weekly vs. an even pace) and each session's share, estimated from
transcript token use × a per-model price calibrated from the transcripts' cost-state. The daemon
notifies at 80/90/95 % and when the pace would run a limit out before its reset (once per window/day).

Overview (roadmap A): ▦ on the bar (with the number of tabs waiting for you), F4, `deck overview`,
or "Overview" at the top of the web tab list. Every tab with its state and last lines, waiting ones
first; a waiting agent's question (read from its pane) with its options as buttons / number keys,
Esc, and a message box for idle agents. Answers are sent as the keystrokes you would type.

Pop out (roadmap B): [⧉ pop out] on the bar (`deck pop`) moves the tab into its own tmux session and
opens a Konsole window on it, so it leaves the main bar; [⇤ back] there (`deck back`) returns it, and
closing that window returns it too (the daemon notices an unattached pop session). Right-click ▦: the
overview in its own terminal window. Web: ⧉ on a tab row = its own browser window (the main page
then shows it only as "in its own browser window"), 🖥 = the desktop pop-out, ⧉ on Overview = the
overview in its own window.

Autopilot (roadmap E): ✈ on an overview card, `a` in the overview popup, or `deck autopilot on|off|log`
(interactive only: an agent cannot switch on its own overseer). A PreToolUse hook (deck/autopilot.py):
- always hands to you (Claude Code's own prompt, even in auto mode): rm -r/-f, sudo, git push/reset --hard/
  rebase, gh, curl|sh and uploads, ssh/scp, systemctl, kill, package installs, the deck's own controls,
  .claude/.deck files, reads in blocked places, writes outside the project or into .git/.deck/.claude,
  outward-facing MCP tools (send/post/delete...), plus regexes in <project>/.deck/autopilot.json "escalate"
- approves (only when the tab is NOT in auto mode - there auto mode's classifier stays in charge):
  reads, edits inside the project, read-only/build/test commands, project "approve" regexes
- asks a judge for the rest: `claude -p --tools "" --model haiku` with the case goal; unsure/error = you.
Log: ~/claude/.deck/tabs/<id>/autopilot.jsonl; escalations and judge approvals also go to the case.
Tabs started before this need "Restart agent" (or a new tab) to load the hook.

Home desk: projects, sessions, open tabs and the notification center are small windows. Drag a
top border to move one; drag a right/bottom border or ◢ to resize. The arrangement is stored as
fractions of the screen in ~/claude/.deck/home-layout.json, so it follows other display sizes. You
can save, load and delete named arrangements on the bar. Tile (t) arranges for the screen's shape
(wide / medium / tall).

Notification center: agents leave questions with `deck ask "Q" -o A -o B` (non-blocking). The
center also shows tabs stuck at a permission prompt or at Claude's "trust this folder?" dialog
(the daemon now counts that as waiting). Answer with an option or free text, dismiss, or ↗ jump.
Answers are typed into the agent as "[deck] You asked: ... - the user answered: ..." once it is
idle. Questions from closed tabs drop out. The same questions appear on top of the web overview;
▦ on the bar counts them too.

Tab colours: every tab gets an accent (@color; hue far from the tabs already open, kept in the
registry for restores). It is used on the bar, the active pane border, the overview lists and
the web tab rows and cards.

Agents (roadmap D): New session (home bar, web form, `deck new --agent claude|opencode|local`)
opens Claude Code, OpenCode with the free cloud model, or OpenCode on the local model
(DECK_LOCAL_MODEL, default ollama/qwen3:4b through ollama-vulkan). OpenCode tabs use
conf/opencode.json (OPENCODE_CONFIG; your own ~/.config/opencode stays untouched): edits and
commands ask, read-only commands pass, sudo is denied; conf/opencode-agents.md tells them about the
deck. Their state comes from the screen: a "Permission required" box = waiting (answerable from
the overview / notification center, the highlight is moved and checked before Enter), a changing
screen = busy. `deck peer [--local] "PROMPT"`: a read-only one-shot second opinion for Claude
(the lean "peer" agent in conf/opencode.json: short prompt, only read/grep/glob/list; private cases
refuse the cloud; two levels max). Local model setup: ollama-vulkan with a drop-in
/etc/systemd/system/ollama.service.d/deck.conf (OLLAMA_IGPU_ENABLE=1, OLLAMA_CONTEXT_LENGTH=16384;
without it the Arc iGPU is dropped and 4k context truncates OpenCode's prompt), `ollama pull qwen3:4b`.
Measured on the Arc 140V: local peer with a file read ~40-70 s, a local OpenCode tab ~2 min for a
small question (it uses ~70% of the 16k context).

Claude remote (roadmap C): ☁ on an overview card (web), r in the overview popup, or
`deck remote on|off` (interactive only) restarts the tab's Claude with its conversation and
`--remote-control <tab title>`: it then also shows up in claude.ai/code and the Claude app. The bar
shows ☁; the daemon stores the session link (cards show "open in claude.ai"). Not for OpenCode tabs
or tabs that show a background job (type /remote-control there).

Images: the context pane draws real pixels (sixel through tmux 3.4+, vendored textual-image in
vendor/py) when a terminal showing the tab reports sixel (Konsole does), else chafa text art;
DECK_GRAPHICS=sixel|text forces one. Narrow context panes start with the item list hidden (☰).
Browser: ttyd runs with enableSixel. While only browser views watch a tab, the daemon parks its
context pane in the hidden tmux session "parked" (the web page has its own context panel, now with a
vertical item list and image thumbnails, ☰ folds it); a terminal client on the tab brings it back.
Clicks in the home desk / overview popup switch the client that clicked (core.goto); in a browser
the page is asked to select the tab, so the home view stays home.

Overview: Esc / q / ✕ close; x sends Esc to the selected agent's prompt.

Bar: two rows (status 2). Each tab is a box over both rows (dot + first half of the title / ✈☁↻ +
the rest; the daemon wraps titles into @t1/@t2, 20 columns), tmux scrolls the list to keep the
current tab in view (< > show more), ◀ ▶ and the wheel step through tabs. Left: ⌂ deck / ▦ overview
(@ov: what waits for you). Right: buttons / usage (@usage1, padded so both rows are equally wide)
and the clock.

Keys: F1 home, F2 access, F3 case, F4 overview, F5/F6 previous/next tab, F11 zoom pane, Alt+arrows move, Ctrl+Alt+arrows resize.
Closing a tab asks first; prefix + & too.

Tests: `test/cdp.py URL --eval JS --shot FILE` (headless Brave over CDP).

Install: `bin/deck` -> ~/.local/bin/deck, systemd/*.service -> ~/.config/systemd/user (enabled).

## Other machines (Dr w(AI)tson)

Nothing in the code assumes `~/claude/agentdeck`: the tmux server gets `DECK_BIN` (path of
`bin/deck`) in its environment, and `conf/claude-settings.json.in` / `conf/opencode.json` are filled
in (`@DECK@`, `@CODE@`) into the state folder. Optional environment:

| variable | default | |
|---|---|---|
| `DECK_HOME` | `~/claude` | home base (projects below it, state in `.deck`) |
| `DECK_SHELL` | `fish` | shell pane and the shell around the agent |
| `DECK_LAUNCHER` | none | agents start as `LAUNCHER KIND CMD...` (credentials, trust, own models) |
| `DECK_SYSTEMD` | user | `system`: deck.service is a system unit |
| `DECK_HOME_HOOK` | none | run with the home window id once the home tab exists (extra panes) |

`vendor/py` is put on `sys.path` by `bin/deck` (textual-image here; the Dr w(AI)tson image also puts
a newer Textual there). `conf/claude-settings.json` is the old literal file, kept for tabs started
before the template existed.

## License

MIT, see [LICENSE](LICENSE). Bundled third-party code ([THIRD_PARTY.md](THIRD_PARTY.md)) (`vendor/py/textual_image`, LGPL-3.0-or-later;
`web/vendor/three`, MIT) keeps its own license.
