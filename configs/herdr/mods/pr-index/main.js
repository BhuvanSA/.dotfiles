// pr-index: which GitHub PRs each Claude agent worked on, and their status, for the t3 mods to show and search.
//
// Runs scan.py (beside this file) and publishes its JSON in shared("t3.prs"):
//   { <address>: { show: [{ repo, number, state, draft, title, url, checks, review }], refs: [n], weak: [n] } }
// t3-inbox draws `show` as #1234 badges on a card's branch line and searches show/refs/weak by number; t3-picker
// searches them too. See scan.py for how a session's PRs are found. Source of truth: ~/.dotfiles/configs/herdr.
// The search's prompt index goes to a file; shared("t3.sessionIndex") = { version, path, titles } says where and
// when it changed (t3-inbox/session-index.js loads it when a search starts).
//
// Light on the machine the agents run on: scan.py runs at low CPU priority (nice), only when an agent finished a
// turn or a session came or went since the last run (a turn's end is when its transcript says something new), and
// otherwise every IDLE_SCAN_MS so open PRs' status stays fresh. It is handed the terminals' labels, so it asks the
// core nothing. shared() is written only on a change, since each write rewrites shared.json and redraws every mod.

import { View, div } from "gpui-kit";
import { exec, appHome, terminals, checking, shared, setShared } from "herdr";

export const PR_KEY = "t3.prs";
export const INDEX_KEY = "t3.sessionIndex";
const OLD_KEYS = ["t3.sessionText", "t3.groupDebug"]; // the whole index used to live in shared(); emptied once
const CHECK_MS = 15_000;
const IDLE_SCAN_MS = 5 * 60_000; // scan.py's OPEN_TTL: an open PR's status is asked again after this

const isClaude = (t) => t.agent === "claude-code" || t.program?.key === "claude" || t.status?.app === "claude-code";

export default class PrIndex extends View {
  init(_props, cx) {
    this.busy = false;
    this.sig = null;
    this.lastRun = 0;
    if (checking()) return;
    for (const k of OLD_KEYS) if (shared(k) != null) setShared(k, null);
    cx.timer.after(2_000, () => { this.maybeScan().catch(() => {}); });
    cx.timer.every(CHECK_MS, () => { this.maybeScan().catch(() => {}); });
  }

  render() {
    return div();
  }

  async maybeScan() {
    if (this.busy) return;
    const live = terminals().filter((t) => t.state === "live" && !t.address.includes("/") && isClaude(t));
    const sig = live.map((t) => `${t.address}:${t.turn ?? 0}:${t.labels?.["claude.session"] ?? ""}`).sort().join(",");
    if (sig === this.sig && Date.now() - this.lastRun < IDLE_SCAN_MS) return;
    this.busy = true;
    try {
      const list = live.map((t) => ({ address: t.address, cwd: t.cwd ?? null, labels: t.labels ?? {} }));
      const r = await exec("nice", ["-n", "15", "python3", `${appHome()}/mods/pr-index/scan.py`, JSON.stringify(list)], { timeout: 120_000 });
      if (r.code !== 0 || !r.stdout.trim()) return;
      this.sig = sig;
      this.lastRun = Date.now();
      const { prs = {}, index = null } = JSON.parse(r.stdout);
      if (JSON.stringify(prs) !== JSON.stringify(shared(PR_KEY) ?? {})) setShared(PR_KEY, prs);
      if (index && JSON.stringify(index) !== JSON.stringify(shared(INDEX_KEY) ?? null)) setShared(INDEX_KEY, index);
    } finally {
      this.busy = false;
    }
  }
}
