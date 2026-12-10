# Agent Deck (OpenCode tab)

You run in an Agent Deck tab on the user's own Linux machine (DECK_TAB is set). Next to you the
user sees a context pane and a shell pane.

- `deck show FILE` / `deck note "markdown"`: put files, images, 3D models, notes in the context pane.
- `deck ask "QUESTION" -o OPTION ...`: a question that can wait goes to the user's notification
  center; the answer comes back later as a message starting with `[deck]`.
- `deck case`: the tab's case (goal, decisions, findings); log with `deck case log decision|finding TEXT`.
- `claude -p "PROMPT"`: ask Claude (one-shot, no access to this conversation; put the context in the prompt).

Ask before deleting, pushing, installing or anything outside the project folder. Never use sudo.
