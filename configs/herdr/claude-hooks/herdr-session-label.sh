#!/bin/sh
# Labels the herdr terminal this Claude runs in with its session id and transcript
# (`claude.session=<id>`, `claude.transcript=<path>`), so a parked pane can resume
# the same conversation.
# Used by ~/.config/herdr-app/mods/settle-park. Runs on every SessionStart,
# so /clear, /resume and forks keep the label current.
#
# Only the terminal's own foreground Claude may write it: a `claude -p` that an
# agent runs through its Bash tool inherits HC_TERMINAL_ID too, and must not
# overwrite its parent's session.

[ -n "${HC_TERMINAL_ID:-}" ] || exit 0
command -v hc >/dev/null 2>&1 || exit 0
command -v python3 >/dev/null 2>&1 || exit 0

exec python3 -c '
import json, os, subprocess, sys

try:
    hook = json.load(sys.stdin)
except Exception:
    sys.exit(0)
sid = hook.get("session_id")
if not sid or hook.get("agent_id"):
    sys.exit(0)

term = os.environ["HC_TERMINAL_ID"]
try:
    got = subprocess.run(["hc", "get", term, "--json"], capture_output=True, text=True, timeout=3)
    fg = (json.loads(got.stdout).get("foreground") or {}).get("pid")
except Exception:
    sys.exit(0)
if not fg:
    sys.exit(0)

# Walk up from this hook to see whether the terminal foreground process is an ancestor.
pid = os.getppid()
for _ in range(8):
    if pid == fg:
        labels = ["claude.session=" + sid, "claude.transcript=" + (hook.get("transcript_path") or "")]
        subprocess.run(["hc", "label", term, *labels], capture_output=True, timeout=3)
        break
    try:
        pid = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout.strip())
    except Exception:
        break
    if pid <= 1:
        break
'
