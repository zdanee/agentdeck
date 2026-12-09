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

Keys: F1 home, F5/F6 previous/next tab, F11 zoom pane, Alt+arrows move, Ctrl+Alt+arrows resize.
Closing a tab asks first; prefix + & too.

Install: `bin/deck` -> ~/.local/bin/deck, systemd/*.service -> ~/.config/systemd/user (enabled).
