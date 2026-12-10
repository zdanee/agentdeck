---
name: deck
description: Agent Deck tabs (DECK_TAB is set) - show things to the user in the context pane (files, notes, images, 3D models), run commands visibly in the shell pane, and keep the work's case (goal, decisions, findings, outcome) with deck case. Use whenever DECK_TAB is set and a result is easier to look at than to read in the chat - renders, screenshots, plots, STL/GLB/OBJ models, diffs, plans, long logs.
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

| `deck ask "QUESTION" [-o OPTION]...` | a question in the user's notification center (home tab, web, desktop notification) - for decisions that can wait while you do other work, or when you end a long run; the answer arrives later as a message starting with `[deck] You asked: ...`. In the chat, just ask as usual |

Several `deck show` calls build a history; the newest is shown, older ones stay one click away.
Files are copied (big ones linked), so later changes to the original do not change what was shown:
show the file again after a new render.

Good uses: after rendering an image or exporting a model, a plot you made, a final plan before
a long task, a diff summary before asking for approval, the result table of a test run.
Do not use it for every small answer: the chat is still the main channel.

Images you look at are shown automatically: files you Read, images a tool returns (browser or
desktop screenshots) and image files a shell command of yours just wrote appear in the context
pane, so the user sees what you see. No need to `deck show` those again.

# Peer agents

`deck peer "PROMPT"` asks OpenCode for a one-shot second opinion (read-only: it can read and
search the folder, not change anything); `-f FILE` attaches files. `deck peer --local "PROMPT"` uses
the small model on this PC: nothing leaves the machine.

- Cloud peer (free OpenCode model): it may learn from what it sees. Never send secrets, private
  data, or anything from a private case (the command refuses there): use `--local`.
- Local peer: small; give it one focused job (summarise this log, classify these errors, draft a note).
- Peers start fresh: put the context into the prompt or point at files. Check what comes back before
  acting on it. Peer calls are limited to two levels (no loops).
- Good uses: a second look at a tricky diff or plan, a summary of a long log, work that must stay offline.
- The user can also open OpenCode tabs (cloud or local model) from New session; those agents can ask
  you with `claude -p "PROMPT"`.

# Cases

Work in a deck tab is tracked as a case, stored with the project (`<project>/.deck/cases/`). Over
time they are the project's memory: why things are the way they are. At the start of a session the
linked case is in your context; `deck case` prints it again.

| command | use |
|---|---|
| `deck case` | the linked case: goal, status, recent timeline |
| `deck case new TITLE --goal TEXT` | when the user starts a piece of work worth remembering (a feature, a bug hunt, an investigation) and the tab has no case; ask first if unsure |
| `deck case log decision TEXT` | a choice and its reason ("use X instead of Y because Z") |
| `deck case log finding TEXT` | something learned that is not obvious from the code (a root cause, a gotcha, a measurement) |
| `deck case log action TEXT` | a notable change made (not every edit: the meaningful steps) |
| `deck case note TEXT` | longer narrative into notes.md |
| `deck case status solved --outcome TEXT` | when the goal is met (or `paused`, `abandoned`) |
| `deck case search WORDS` | past cases across all projects; check it before re-deriving something |

Log as you go, briefly: one line per decision or finding, in plain words, so a later session
(or the user) can follow it. Never log secrets. Private cases stay out of the search for other
projects; do not copy their content elsewhere.
