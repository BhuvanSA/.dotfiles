#!/bin/sh
# Marks the herdr terminal of a Claude whose turn ended by handing the person a question or a decision in plain text
# (no AskUserQuestion, no permission prompt): label `claude.ask=1`. tree.js then shows it as "Needs you", even while
# background shells it started are still running (which bg-hold would otherwise show as Working).
#   Stop:             reads the turn's last message; sets claude.ask=1 if it asks, clears it if not.
#   UserPromptSubmit: clears it (the person answered).
# A turn a background job wakes ends in Stop again, so the label follows the latest turn.
# Only the terminal's own foreground Claude writes it (a `claude -p` an agent runs inherits HC_TERMINAL_ID too).
# Source of truth: ~/.dotfiles/configs/herdr/claude-hooks (apply.py installs it into ~/.claude/hooks).

[ -n "${HC_TERMINAL_ID:-}" ] || exit 0
command -v hc >/dev/null 2>&1 || exit 0
command -v python3 >/dev/null 2>&1 || exit 0

exec python3 -c '
import json, os, re, subprocess, sys

try:
    hook = json.load(sys.stdin)
except Exception:
    sys.exit(0)
event = hook.get("hook_event_name")
if hook.get("agent_id") or event not in ("Stop", "UserPromptSubmit"):
    sys.exit(0)

CODE = re.compile(r"```.*?```", re.S)
URL = re.compile(r"https?://\S+")
QUOTE = re.compile(r"^\s*>.*$", re.M)
INLINE = re.compile(r"`[^`\n]*`")
ASK = re.compile(r"\b(let me know|should i|shall i|do you want|want me to|would you like|would you prefer"
                 r"|which (one|option|do you|would you)|can you (confirm|check|run|share|send|paste|tell|try|approve|look)"
                 r"|could you|please (confirm|choose|pick|reply|run|check|approve|decide|share|send|paste|tell)"
                 r"|(waiting|wait) (for|on) (you|your)|your call|i need (you|your)|need your|over to you"
                 r"|tell me (which|what|if|whether)|up to you|ok to (proceed|go|send|push|merge|delete)|okay to"
                 r"|needs? your (yes|no|ok|okay|go-ahead|answer|reply|decision|approval|input|call|review|sign-?off)"
                 r"|waiting for your (yes|ok|okay|go-ahead|answer|reply|decision|approval|input))\b", re.I)
REPLY = re.compile(r"\breply (with )?\**[\"\u201c]", re.I)

def asks(text):
    t = URL.sub("", INLINE.sub("", QUOTE.sub("", CODE.sub("", text or "")))).strip()
    paras = [p.strip() for p in re.split(r"\n\s*\n", t) if p.strip()]
    end = "\n\n".join(paras[-2:])[-600:]
    return "?" in end or bool(ASK.search(end)) or bool(REPLY.search(end))

def last_text(path):
    """The last assistant text in the transcript, read from its end."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 262144))
            lines = f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("type") != "assistant":
            continue
        texts = [c.get("text", "") for c in (e.get("message") or {}).get("content") or [] if isinstance(c, dict) and c.get("type") == "text"]
        if texts:
            return texts[-1]
    return ""

if event == "Stop":
    text = hook.get("last_assistant_message")
    if not isinstance(text, str) or not text:
        text = last_text(hook.get("transcript_path") or "")
    value = "1" if asks(text) else ""
else:
    value = ""

term = os.environ["HC_TERMINAL_ID"]
try:
    got = subprocess.run(["hc", "get", term, "--json"], capture_output=True, text=True, timeout=3)
    g = json.loads(got.stdout or "{}")
except Exception:
    sys.exit(0)
fg = (g.get("foreground") or {}).get("pid")
if not fg:
    sys.exit(0)
if (g.get("labels") or {}).get("claude.ask", "") == value:
    sys.exit(0)  # unchanged: no write, no redraw
pid = os.getppid()
for _ in range(8):
    if pid == fg:
        subprocess.run(["hc", "label", term, "claude.ask=" + value], capture_output=True, timeout=3)
        break
    try:
        pid = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout.strip())
    except Exception:
        break
    if pid <= 1:
        break
'
