// bg-hold: a Claude agent waiting on its own background shell stays in Working.
//
// Claude Code reports `done` as soon as its turn ends, even when it left a shell running in the background
// (run_in_background, a Monitor watching a PR, a polling loop). The shell's result wakes it for another turn later,
// so it is still at work. This mod finds those shells and publishes them in shared("t3.bgShells") as
// { <address>: [<shell pid>, ...] }; tree.js's ownStatus reads that and calls such an agent "working".
//
// A background shell is a direct child of the agent's Claude process whose command line sources one of Claude's
// shell snapshots (~/.claude/shell-snapshots/). MCP servers (npx, uvx) and caffeinate are children too, and don't count.
// Only agents on this computer, done or idle and not parked, are looked at: working and blocked ones need no help.
//
// Cheap by design, since it runs beside the agents: one short `ps` (pid, parent, program name) per sweep, and only
// when some agent qualifies; full command lines only for the few shells found under a Claude. The Claude's pid comes
// from the terminal's `claude.pid` label (written by ~/.claude/hooks/herdr-session-label.sh); only a Claude started
// before that hook is asked of the core, once per turn. shared() is written only when the result changes, since every
// write redraws every mod.
//
// Overrides live in the terminal's `hold` label (tree.js), set from the agent's right-click menu:
//   hold=on:<turn>        Keep in Working until a later turn ends (e.g. waiting on a ScheduleWakeup, which has no process)
//   hold=ignore:<pid,...> these shells don't count (a dev server left running); a new shell still does

import { View, div } from "gpui-kit";
import { agents, terminals, exec, hc, checking, shared, setShared } from "herdr";

export const BG_KEY = "t3.bgShells";
const SWEEP_MS = 5_000;
const SHELL = /\/\.claude\/shell-snapshots\//;
const SHELL_NAME = /(^|\/)-?(zsh|bash|sh)$/;
const CLAUDE_NAME = /(^|\/)\.?claude(-unwrapped)?$/;

/** `ps -Ao pid=,ppid=,comm=` → Map pid → { ppid, cmd }. */
export function parsePs(out) {
  const procs = new Map();
  for (const line of out.split("\n")) {
    const m = line.match(/^\s*(\d+)\s+(\d+)\s+(.*)$/);
    if (m) procs.set(Number(m[1]), { ppid: Number(m[2]), cmd: m[3].trim() });
  }
  return procs;
}

/** The shells (by program name) Claude process `pid` has running, oldest first. */
export function shellsOf(procs, pid) {
  const out = [];
  for (const [p, { ppid, cmd }] of procs) if (ppid === pid && SHELL_NAME.test(cmd)) out.push(p);
  return out.sort((a, b) => a - b);
}

export default class BgHold extends View {
  init(_props, cx) {
    this.asked = new Map(); // address -> { turn, pid }: the core's answer for a Claude without a pid label
    this.busy = false;
    if (checking()) return;
    cx.timer.every(SWEEP_MS, () => { this.sweep().catch(() => {}); });
  }

  render() {
    return div();
  }

  // The agent's Claude pid: its label, else the core's foreground pid, asked once per turn.
  async claudePid(t) {
    const label = Number(t.labels?.["claude.pid"]);
    if (label) return label;
    const turn = t.turn ?? 0, known = this.asked.get(t.address);
    if (known?.turn === turn) return known.pid;
    const r = await hc(["get", t.address, "--json"]).catch(() => null);
    const pid = r?.code === 0 ? JSON.parse(r.stdout)?.foreground?.pid ?? null : null;
    this.asked.set(t.address, { turn, pid });
    return pid;
  }

  async sweep() {
    if (this.busy) return;
    this.busy = true;
    try {
      const term = new Map(terminals().map((t) => [t.address, t]));
      const resting = agents().filter((a) => (a.status === "done" || a.status === "idle") && !a.address.includes("/")
        && !term.get(a.address)?.labels?.parked);
      const next = {};
      if (resting.length) {
        const ps = await exec("ps", ["-Ao", "pid=,ppid=,comm="], { timeout: 5_000 });
        if (ps.code !== 0) return;
        const procs = parsePs(ps.stdout), found = [];
        for (const a of resting) {
          const t = term.get(a.address);
          const pid = t && await this.claudePid(t);
          if (!pid || !CLAUDE_NAME.test(procs.get(pid)?.cmd ?? "")) {
            if (t?.labels?.["claude.pid"]) this.asked.delete(a.address); // stale label: next sweep asks
            continue;
          }
          for (const s of shellsOf(procs, pid)) found.push([a.address, s]);
        }
        // Full command lines only for the shells found, to tell Claude's background shells from other children.
        if (found.length) {
          const full = await exec("ps", ["-o", "pid=,command=", "-ww", "-p", found.map(([, s]) => s).join(",")], { timeout: 5_000 });
          const bg = new Set(full.stdout.split("\n").filter((l) => SHELL.test(l)).map((l) => Number(l.trim().split(/\s+/)[0])));
          for (const [address, s] of found) if (bg.has(s)) (next[address] ??= []).push(s);
        }
      }
      if (JSON.stringify(next) !== JSON.stringify(shared(BG_KEY) ?? {})) setShared(BG_KEY, next);
    } finally {
      this.busy = false;
    }
  }
}
