---
name: deck
description: Show things to the user in the Agent Deck context pane (files, notes, images, 3D models) or run a command visibly in the tab's shell pane. Use whenever DECK_TAB is set and a result is easier to look at than to read in the chat - renders, screenshots, plots, STL/GLB/OBJ models, diffs, plans, long logs.
---

# Agent Deck context pane

You run in an Agent Deck tab when the `DECK_TAB` environment variable is set. The tab has three panes:
the conversation (you), the **context** pane (top right) and a **shell** pane (bottom right).
The user sees the context pane all the time, so use it instead of pasting big outputs into the chat.

| command | what the user gets |
|---|---|
| `deck show FILE [--title T]` | the file in the context pane: markdown rendered, code highlighted, images drawn, 3D models (STL, OBJ, GLB/GLTF, PLY, 3MF, STEP) as a snapshot with a button to rotate it in a 3D window |
| `deck note "markdown"` or `... \| deck note -` | a note: a plan, a summary, a checklist, a table |
| `deck term CMD` | the command runs in the shell pane, where the user watches (and can take over); you do not get its output back, so use your own Bash tool when you need the result |

Several `deck show` calls build a history; the newest is shown, older ones stay one click away.
Files are copied (big ones linked), so later changes to the original do not change what was shown:
show the file again after a new render.

Good uses: after rendering an image or exporting a model, a plot you made, a final plan before
a long task, a diff summary before asking for approval, the result table of a test run.
Do not use it for every small answer: the chat is still the main channel.
