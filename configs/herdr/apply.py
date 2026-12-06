#!/usr/bin/env python3
"""Re-applies my Herdr customizations to ~/.config/herdr-app. Safe to run any number of times.

Herdr upgrades only replace Herdr's own mods, but reinstalling the herdr-t3 layout overwrites the t3-* mods and
layouts/herdr-t3.json. This puts back:

  1. My own mods, copied from ./mods (this folder is their source of truth: edit them here, not in ~/.config):
       bg-hold      a Claude agent waiting on its own background shell (Monitor, run_in_background) stays in Working
       settle-park  a settled Claude agent's process is stopped to free memory, resumed on Enter
  2. Their blocks in layouts/herdr-t3.json, so the layout loads them.
  3. Small anchored edits to the t3 mods that make "waiting on a background shell" count as Working (PATCHES below):
     the status rule in every t3-*/tree.js, held agents sorted last in Working, and the right-click menu's
     Keep in Working / Stop waiting on its shell items.
  4. The Claude SessionStart hook settle-park needs (claude-hooks/herdr-session-label.sh) and its settings.json entry.

Each edit is skipped when already there, applied when its anchor is found exactly once, and reported otherwise
(the t3 code changed upstream: re-do that edit by hand, then update PATCHES). Nothing happens without Herdr installed.

Runs from nix-darwin (postActivation, every rebuild) and from the launchd agent `herdr-customs`, which watches the
patched files, so a reinstall is re-patched within seconds. Log: ~/.config/herdr-app-customs.log.

Usage: apply.py [herdr-app folder]    (default ~/.config/herdr-app)
"""

import glob
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
APP = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HOME, ".config", "herdr-app")
MY_MODS = ["settle-park", "bg-hold"]  # in this order in the layout, ahead of everything else

TREE_OLD = '''// A turn that failed needs the person as a question does. Programs report it as `error`; agents() has no such
// word, so it's read from the terminal's own (terminals()).
export const ownStatus = (word, address, all) => (byParent(all).at.get(address)?.status === "error" ? "blocked" : word);
'''
TREE_NEW = '''import { shared } from "herdr";

// A turn that failed needs the person as a question does. Programs report it as `error`; agents() has no such
// word, so it's read from the terminal's own (terminals()). A finished agent still waiting on work it started is
// working (heldWorking).
export const ownStatus = (word, address, all) => {
  const k = byParent(all).at.get(address);
  if (k?.status === "error") return "blocked";
  return (word === "done" || word === "idle") && heldWorking(k, address) ? "working" : word;
};

// Why a finished agent still counts as working, or null: "held" by hand (the `hold=on:<turn>` label, until a later
// turn ends), or "shell", one of its background shells still running (bg-hold publishes them in t3.bgShells), less
// those `hold=ignore:<pid,...>` set aside. `k` is its terminal.
export function heldWorking(k, address) {
  const [mode, arg = ""] = String(k?.labels?.hold ?? "").split(":");
  if (mode === "on" && (k?.turn ?? 0) <= Number(arg)) return "held";
  const ignored = mode === "ignore" ? arg.split(",").map(Number) : [];
  return bgShells(address).some((p) => !ignored.includes(p)) ? "shell" : null;
}

export const bgShells = (address) => (shared("t3.bgShells") ?? {})[address] ?? [];
'''

# (glob under mods/, [(old, new), ...]). An edit is done when `new` is in the file.
PATCHES = [
    ("t3-*/tree.js", [(TREE_OLD, TREE_NEW)]),
    ("t3-agents/main.js", [
        ('import { descendants, notNews, ownStatus, subAgents, treeStatus } from "./tree.js";',
         'import { descendants, heldWorking, notNews, ownStatus, subAgents, treeStatus } from "./tree.js";'),
        ('''      return [address, { own, status, rank, since: this.changed[address]?.at ?? 0,''',
         '''      // Finished but still waiting on its own work (tree.js): Working, below the agents busy now.
      const held = own === "working" && a.status !== "working" ? heldWorking(byAddress.get(address), address) : null;
      return [address, { own, status, rank, held, since: this.changed[address]?.at ?? 0,'''),
        ('''    if (byPriority) rest.sort((x, y) => of(y).rank - of(x).rank || of(y).since - of(x).since || y.seq - x.seq);''',
         '''    if (byPriority) rest.sort((x, y) => of(y).rank - of(x).rank || Number(Boolean(of(x).held)) - Number(Boolean(of(y).held)) || of(y).since - of(x).since || y.seq - x.seq);'''),
    ]),
    ("t3-agents/rows.js", [
        ('''    const { status: st, own, viewed: on, pinned: isPinned, since } = facts.get(a.address);''',
         '''    const { status: st, own, held, viewed: on, pinned: isPinned, since } = facts.get(a.address);'''),
        ('''        .child(agentStatus(view, t, { status: st }, fromKid ? " (sub-agent)" : "", ghost ? undefined : `status-${a.address}`)));''',
         '''        .child(agentStatus(view, t, { status: st }, fromKid ? " (sub-agent)" : held === "shell" ? " (background shell)" : held === "held" ? " (kept)" : "", ghost ? undefined : `status-${a.address}`)));'''),
    ]),
    ("t3-inbox/main.js", [
        ('import { descendants, ownStatus, stillSettled, terminalByAddress } from "./tree.js";',
         'import { descendants, heldWorking, ownStatus, stillSettled, terminalByAddress } from "./tree.js";'),
        ('working: working(a), viewing: viewing(a),',
         'working: working(a), held: a.status !== "working" && a.status !== "blocked" && Boolean(heldWorking(term.get(a.address), a.address)), viewing: viewing(a),'),
    ]),
    ("t3-inbox/row-model.js", [
        ('x.working).sort((x, y) => y.begun - x.begun || byAddress(x, y));',
         'x.working).sort((x, y) => Number(Boolean(x.held)) - Number(Boolean(y.held)) || y.begun - x.begun || byAddress(x, y));'),
    ]),
    ("t3-menu/main.js", [
        ('import { agentKids, kidStatus, ownStatus, stillSettled, subAgents, treeStatus } from "./tree.js";',
         'import { agentKids, bgShells, heldWorking, kidStatus, ownStatus, stillSettled, subAgents, treeStatus } from "./tree.js";\nimport { writeLabel } from "./labels.js";'),
        ('''  // The settle key acts on the agent in view, so its key shows only there.
  const inView = every.find((x) => x.focused)?.address === address;''',
         '''  // The settle key acts on the agent in view, so its key shows only there.
  const inView = every.find((x) => x.focused)?.address === address;
  // Finished, it can be kept in Working by hand, or let go of a background shell (a dev server) that keeps it there (tree.js).
  const resting = a && (a.status === "done" || a.status === "idle"), why = resting ? heldWorking(k, address) : null;
  const hold = !resting ? [] : why === "held" ? [["Stop keeping in Working", "hold", { address, value: "" }]]
    : why === "shell" ? [["Stop waiting on its shell", "hold", { address, value: `ignore:${bgShells(address).join(",")}` }]]
    : [["Keep in Working", "hold", { address, value: `on:${k.turn ?? 0}` }]];'''),
        ('''      ...(inbox && a && treeStatus(own, kids) === "idle" && Number(k.turn) > 0 ? [["Mark unread", `t3-tabs.unread:${address}`, {}]] : []),
    ],''',
         '''      ...(inbox && a && treeStatus(own, kids) === "idle" && Number(k.turn) > 0 ? [["Mark unread", `t3-tabs.unread:${address}`, {}]] : []),
      ...hold,
    ],'''),
        ('''    : command.startsWith("t3-tabs.unread:") ? "circle-dot"''',
         '''    : command.startsWith("t3-tabs.unread:") ? "circle-dot" : command === "hold" ? (args?.value?.startsWith("on:") ? "circle-dashed" : "undo")'''),
        ('''    else if (it[1] === "copy") cx.write_to_clipboard(it[2].text);''',
         '''    else if (it[1] === "copy") cx.write_to_clipboard(it[2].text);
    else if (it[1] === "hold") writeLabel(it[2].address, "hold", it[2].value);'''),
    ]),
]

changed, problems = [], []


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write_if_different(path, text):
    if os.path.exists(path) and read(path) == text:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".customs-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    changed.append(os.path.relpath(path, HOME))
    return True


def copy_mods():
    for name in MY_MODS:
        src = os.path.join(HERE, "mods", name)
        for fn in sorted(os.listdir(src)):
            dest = os.path.join(APP, "mods", name, fn)
            if write_if_different(dest, read(os.path.join(src, fn))) and fn.endswith(".sh"):
                os.chmod(dest, 0o755)


def patch_t3():
    for pattern, edits in PATCHES:
        for path in sorted(glob.glob(os.path.join(APP, "mods", pattern))):
            text = read(path)
            for old, new in edits:
                if new in text:
                    continue
                if text.count(old) == 1:
                    text = text.replace(old, new)
                else:
                    problems.append(f"{os.path.relpath(path, APP)}: anchor not found: {old.strip().splitlines()[0][:80]}")
            write_if_different(path, text)


def layout_blocks():
    path = os.path.join(APP, "layouts", "herdr-t3.json")
    if not os.path.exists(path):
        return
    layout = json.loads(read(path))
    kids = layout.setdefault("children", [])
    have = {c.get("id") for c in kids}
    missing = [m for m in MY_MODS if m not in have]
    if not missing:
        return
    at = 0
    for m in MY_MODS:
        ids = [c.get("id") for c in kids]
        if m in ids:
            at = ids.index(m) + 1
        else:
            kids.insert(at, {"id": m, "type": "block", "size": {"px": 0}, "content": {"mod": m}})
            at += 1
    write_if_different(path, json.dumps(layout, indent=2) + "\n")


def claude_hook():
    hooks = os.path.join(HOME, ".claude", "hooks")
    if not os.path.isdir(hooks):
        return
    write_if_different(os.path.join(hooks, "herdr-session-label.sh"), read(os.path.join(HERE, "claude-hooks", "herdr-session-label.sh")))
    settings_path = os.path.join(HOME, ".claude", "settings.json")
    if not os.path.exists(settings_path):
        return
    settings = json.loads(read(settings_path))
    start = settings.setdefault("hooks", {}).setdefault("SessionStart", [])
    if "herdr-session-label.sh" in json.dumps(start):
        return
    start.append({"hooks": [{"type": "command", "command": f"sh '{hooks}/herdr-session-label.sh'", "timeout": 10}]})
    write_if_different(settings_path, json.dumps(settings, indent=2) + "\n")


def main():
    if not os.path.isdir(os.path.join(APP, "mods")):
        print(f"{APP}: no Herdr here, nothing to do")
        return 0
    copy_mods()
    patch_t3()
    layout_blocks()
    claude_hook()
    for c in changed:
        print(f"updated {c}")
    for p in problems:
        print(f"PROBLEM {p}")
    if problems and len(sys.argv) == 1:
        subprocess.run(["/usr/bin/osascript", "-e",
                        f'display notification "{len(problems)} edit(s) need redoing; see ~/.config/herdr-app-customs.log" with title "Herdr customizations"'],
                       check=False)
    if not changed and not problems:
        print("all in place")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
