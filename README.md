# Agent Deck

A tmux harness for many Claude Code sessions on this machine (the local cousin of Dr w(AI)tson).
Home base: `~/claude` (state in `~/claude/.deck/`).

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

Keys: F1 home, F5/F6 previous/next tab, F11 zoom pane, Alt+arrows move, Ctrl+Alt+arrows resize.
Closing a tab asks first; prefix + & too.

Tests: `test/cdp.py URL --eval JS --shot FILE` (headless Brave over CDP).

Install: `bin/deck` -> ~/.local/bin/deck, systemd/*.service -> ~/.config/systemd/user (enabled).
