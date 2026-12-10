# Agent Deck roadmap

Done: 1 tmux tabs + context pane + home · 2 web interface + 3D · 3 folder access (claude-access) · 4 cases + auto-shown images · F usage and limits · A overview with answers · B pop out / push back · E autopilot · home desk + notification center + tab colours

## Phase 4: cases (done)
Case files inside each project (`<project>/.deck/cases/<id>/`): goal, status, timeline
(decision / finding / action), notes.md, outcome, linked session ids. Knowledge base search across
`~/claude/*/.deck/cases`; new sessions can pull related past cases. Private flag. Ported from
Dr w(AI)tson's dwcase.py.

## Ideas from 2026-12-10 (to schedule)

### A. Compact dashboard with answers (done)
All sessions as compact cards (state, title, last line). When one waits for permission or a
question, the card shows the question and its choices; answering sends the keystroke to that
agent pane. Source: tmux capture-pane of the agent pane, possibly Claude Code hooks
(Notification / permission events) for structured prompt data instead of screen parsing.

### B. Pop out / push back (multi-monitor) (done)
A button on a tab (and on the dashboard) opens it in its own terminal window, attached
to that one tab only, and hides it from the main bar while out (no duplicates). Push back
closes that window and returns the tab. Same for the web: open a tab in its own browser window.

### C. Claude remote (done)
Start or switch tabs with Remote Control so a session can be continued from claude.ai or the
phone, and show which tabs are remote-reachable.

### D. OpenCode peer and a local model (done, local model: install pending)
Bring over the Dr w(AI)tson setup: OpenCode (BigPickle) as a peer agent a session can call,
and a small local model (llama.cpp) for offline / cheap subtasks. Tabs can run OpenCode too.

### E. Autopilot (overseer) (done)
An overseer session watches a sub-session and approves routine steps through a PreToolUse
hook (like the Dr w(AI)tson policy hook), with a policy per project. Destructive, outward-facing
or unclear steps escalate to the user (the tab turns amber, notification). Every decision is
logged in the case timeline. Interacts with Claude Code's own auto mode: the overseer adds
project-specific rules on top, it does not loosen them.

### F. Usage and limits (done)
Dashboard view: 5-hour and weekly limit use with reset times, each open session's share,
and an ETA ("at this pace you run out 40 min before the reset" / "in the green").
Warn when the weekly pace is too fast.
Data: per-session token use is in the transcripts (assistant message `usage`, `cost-state`).
The limit percentages and reset times are not on disk; Claude Code passes them to the status
line command, so a deck status-line script can record them per session (to check first).
