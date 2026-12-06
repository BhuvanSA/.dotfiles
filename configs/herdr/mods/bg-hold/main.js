// bg-hold: a Claude agent waiting on its own background shell stays in Working.
//
// Claude Code reports `done` as soon as its turn ends, even when it left a shell running in the background
// (run_in_background, a Monitor watching a PR, a polling loop). The shell's result wakes it for another turn later,
// so it is still at work. This mod finds those shells and publishes them in shared("t3.bgShells") as
// { <address>: [<shell pid>, ...] }; tree.js's ownStatus reads that and calls such an agent "working".
//
// A background shell is a direct child of the agent's Claude process whose command line sources one of Claude's
// shell snapshots (~/.claude/shell-snapshots/). MCP servers (npx, uvx) and caffeinate are children too, and don't count.
// Only agents on this computer, done or idle, are looked at: working and blocked ones need no help.
//
// Overrides live in the terminal's `hold` label (tree.js), set from the agent's right-click menu:
//   hold=on:<turn>        Keep in Working until a later turn ends (e.g. waiting on a ScheduleWakeup, which has no process)
//   hold=ignore:<pid,...> these shells don't count (a dev server left running); a new shell still does

import { View, div } from "gpui-kit";
import { agents, exec, hc, checking, shared, setShared } from "herdr";

export const BG_KEY = "t3.bgShells";
const SWEEP_MS = 3_000;
const RETRY_MS = 30_000; // after failing to find an agent's Claude process
const SHELL = /\/\.claude\/shell-snapshots\//;
const isClaude = (cmd) => /(^|\/)(\.?claude(-unwrapped)?)( |$)/.test(cmd);

/** `ps -Ao pid=,ppid=,command= -ww` → Map pid → { ppid, cmd }. */
export function parsePs(out) {
  const procs = new Map();
  for (const line of out.split("\n")) {
    const m = line.match(/^\s*(\d+)\s+(\d+)\s+(.*)$/);
    if (m) procs.set(Number(m[1]), { ppid: Number(m[2]), cmd: m[3] });
  }
  return procs;
}

/** The background shells Claude process `pid` has running, oldest first. */
export function shellsOf(procs, pid) {
  const out = [];
  for (const [p, { ppid, cmd }] of procs) if (ppid === pid && SHELL.test(cmd)) out.push(p);
  return out.sort((a, b) => a - b);
}

export default class BgHold extends View {
  init(_props, cx) {
    this.pids = new Map(); // address -> Claude pid
    this.misses = new Map(); // address -> when finding its Claude last failed
    this.busy = false;
    if (checking()) return;
    cx.timer.every(SWEEP_MS, () => { this.sweep().catch(() => {}); });
  }

  render() {
    return div();
  }

  // The agent's Claude process: cached while it's alive, else asked of the core (its foreground program).
  async claudePid(address, procs) {
    const known = this.pids.get(address);
    if (known && procs.has(known) && isClaude(procs.get(known).cmd)) return known;
    this.pids.delete(address);
    if (Date.now() - (this.misses.get(address) ?? 0) < RETRY_MS) return null;
    const r = await hc(["get", address, "--json"]).catch(() => null);
    const pid = r?.code === 0 ? JSON.parse(r.stdout)?.foreground?.pid : null;
    if (pid && procs.has(pid) && isClaude(procs.get(pid).cmd)) {
      this.pids.set(address, pid);
      this.misses.delete(address);
      return pid;
    }
    this.misses.set(address, Date.now());
    return null;
  }

  async sweep() {
    if (this.busy) return;
    this.busy = true;
    try {
      const resting = agents().filter((a) => (a.status === "done" || a.status === "idle") && !a.address.includes("/"));
      const next = {};
      if (resting.length) {
        const ps = await exec("ps", ["-Ao", "pid=,ppid=,command=", "-ww"], { timeout: 5_000 });
        if (ps.code !== 0) return;
        const procs = parsePs(ps.stdout);
        for (const a of resting) {
          const pid = await this.claudePid(a.address, procs);
          const shells = pid ? shellsOf(procs, pid) : [];
          if (shells.length) next[a.address] = shells;
        }
      }
      if (JSON.stringify(next) !== JSON.stringify(shared(BG_KEY) ?? {})) setShared(BG_KEY, next);
    } finally {
      this.busy = false;
    }
  }
}
