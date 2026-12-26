#!/bin/sh
# Stands in for a settled Claude agent once settle-park has stopped it.
#
# It reports itself as an idle Claude agent (OSC 7501), so the terminal stays an
# agent and its card stays in the Inbox, and it costs a few MB instead of a
# whole Claude process. Enter (yours, or the mod's when you unsettle the card)
# brings back the same conversation with `claude --resume`.
# A session of `-` had no conversation yet: Enter starts a fresh Claude instead.
#
# Usage: park.sh <session-id | -> [claude flags...]

sid=$1
shift

printf '\033]7501;app=claude-code:state=idle\007'
# The conversation's title (its last /rename, else Claude's own), so the card keeps its name while parked.
title=$(python3 -c '
import glob, json, os, sys
paths = glob.glob(os.path.expanduser("~/.claude/projects/*/" + sys.argv[1] + ".jsonl"))
title = {}
for line in open(paths[0], encoding="utf-8", errors="replace") if paths else []:
    if "\"custom-title\"" in line or "\"ai-title\"" in line:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        for k in ("customTitle", "aiTitle"):
            if d.get(k):
                title[k] = d[k]
print(title.get("customTitle") or title.get("aiTitle") or "")
' "$sid" 2>/dev/null)
[ -n "$title" ] && printf '\033]2;%s\007' "$title"
printf '\033[2J\033[H'
printf '\n  \033[1m⏸  Parked\033[0m: this agent was settled, so its Claude process was stopped to free memory.\n'
if [ "$sid" = "-" ]; then
  printf '     It had no conversation yet.\n\n'
  printf '     Press \033[1mEnter\033[0m to start Claude again.\n'
else
  printf '     The conversation is saved (session %s).\n\n' "$sid"
  printf '     Press \033[1mEnter\033[0m to resume it.\n'
fi

read -r _

# Brought back, it's in play again: unsettle it too, or settle-park would park it straight away.
[ -n "${HC_TERMINAL_ID:-}" ] && hc label "$HC_TERMINAL_ID" parked= settled= >/dev/null 2>&1
printf '\033[2J\033[H'
[ "$sid" = "-" ] && exec claude "$@"
exec claude "$@" --resume "$sid"
