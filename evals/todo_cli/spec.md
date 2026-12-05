# Spec: todo CLI

A Python command-line todo app in a single file, `todo.py` (no other modules), storing items in `todos.json` in the current directory.

## Commands
- `python todo.py add "<text>"` adds an item, prints `Added #<id>`
- `python todo.py list` prints `<id>. [ ] <text>` or `<id>. [x] <text>`, one per line
- `python todo.py done <id>` marks it done, prints `Done #<id>`
- `python todo.py rm <id>` deletes it, prints `Removed #<id>`
- Unknown id: print `No item #<id>` to stderr, exit code 1

## Constraints
- Standard library only. Ids start at 1 and are never reused.
