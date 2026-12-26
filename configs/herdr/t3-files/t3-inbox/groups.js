// Groups in the Inbox: inside each section (Active, Working, Snoozed, Settled), sessions of one project sit together
// under a small header with the group's name and count. Pinned keeps its own order.
//
// A session's group: the first entry of GROUPS whose folders hold its terminal's folder, or whose titles match its
// conversation's title (pr-index's t3.sessionIndex titles) or tab name; else its space's name, else its folder's name.
// Groups come in the order of their first session in the section (its most urgent or most recent), and sessions
// keep their order within a group. Headers show only when a section holds more than one group.
//
// Source of truth: ~/.dotfiles/configs/herdr/t3-files/t3-inbox/groups.js (apply.py copies it into t3-inbox).

import { shared, terminals, spaces, home } from "herdr";

/** Edit these: one entry per group that spans folders or spaces. Folders start with ~ or /. */
export const GROUPS = [
  {
    name: "Pakka Plan",
    folders: ["~/Desktop/Projects/pakkaplan", "~/Desktop/Projects/plan3d", "~/Desktop/Projects/plan_video"],
    titles: [/pakka\s*plan/i],
  },
];

const base = (path) => String(path ?? "").replace(/\/+$/, "").split("/").pop() || "~";

/** read() once per synchronous draw: later calls in the same draw get the same value; the next draw reads again. */
export function perDraw(read) {
  let value, held = false, at = 0;
  return () => {
    if (!held || Date.now() - at > 200) {
      value = read();
      held = true;
      at = Date.now();
      Promise.resolve().then(() => { held = false; });
    }
    return value;
  };
}

/** a => its group's name. One per draw: terminals(), spaces() and the titles are read once, however often it's asked. */
export const grouper = perDraw(makeGrouper);

function makeGrouper() {
  const h = home();
  const rules = GROUPS.map((g) => ({ ...g, folders: (g.folders ?? []).map((f) => f.replace(/^~(?=\/|$)/, h).replace(/\/+$/, "")) }));
  const term = new Map(terminals().map((t) => [t.address, t]));
  const space = new Map(spaces().map((s) => [s.id, s]));
  const titles = shared("t3.sessionIndex")?.titles ?? {};
  const memo = new Map();
  return (a) => {
    if (memo.has(a.address)) return memo.get(a.address);
    const cwd = term.get(a.address)?.cwd ?? term.get(a.address)?.foreground?.cwd ?? "";
    const title = `${titles[a.address] ?? ""} ${a.tab_name ?? ""}`;
    const hit = rules.find((g) => g.folders.some((f) => cwd === f || cwd.startsWith(f + "/")) || (g.titles ?? []).some((re) => re.test(title)));
    const name = hit?.name ?? (a.space_name || space.get(a.space)?.name || base(cwd || space.get(a.space)?.folder));
    memo.set(a.address, name);
    return name;
  };
}

/** xs reordered so each group's members are together; get(x) gives x's agent. Stable. */
export function byGroup(xs, group, get = (x) => x) {
  const runs = new Map();
  for (const x of xs) {
    const g = group(get(x));
    if (!runs.has(g)) runs.set(g, []);
    runs.get(g).push(x);
  }
  return [...runs.values()].flat();
}

// Folding: a header's click folds its group in that section (remembered). A folded group still shows its sessions
// that need you (blocked, or done while you weren't looking) and the one in view; with none, its first row stands in
// as the bare header. A session that newly needs you opens its group again.
const FOLD_KEY = "groups.folded";
let foldSet = null; // read on first use: storage belongs to the mod's copy, not the module's top
const folds = () => (foldSet ??= new Set((() => { try { return JSON.parse(localStorage.getItem(FOLD_KEY) ?? "[]"); } catch { return []; } })()));
const saveFolds = () => localStorage.setItem(FOLD_KEY, JSON.stringify([...folds()]));
export function toggleFold(key) {
  const f = folds();
  f.has(key) ? f.delete(key) : f.add(key);
  saveFolds();
}
let alerted = null; // addresses that needed you last time; null until the first look, which opens nothing

/** lists: { section: [facts with .a, .alert, .viewing] }, each already byGroup. Returns the rows to draw per section
 *  heads: first drawn row's address => { key, name, count, alerts, folded, standIn }, and names: address => its
 *  group, for rows drawn under a header. Headers only where a section holds more than one group. */
export function foldGroups(lists, group) {
  const folded = folds();
  const now = new Set(), rows = {}, heads = new Map(), names = new Map();
  for (const [section, xs] of Object.entries(lists)) {
    const info = new Map();
    for (const x of xs) {
      const g = group(x.a), i = info.get(g) ?? { count: 0, alerts: 0 };
      i.count++;
      if (x.alert) {
        i.alerts++;
        now.add(x.address);
        if (alerted && !alerted.has(x.address) && folded.delete(`${section}:${g}`)) saveFolds();
      }
      info.set(g, i);
    }
    const grouped = info.size > 1, drawn = [], seen = new Set();
    for (const x of xs) {
      const g = group(x.a), key = `${section}:${g}`, fold = grouped && folded.has(key);
      const first = !seen.has(g);
      seen.add(g);
      const keep = !fold || x.alert || x.viewing;
      const standIn = fold && !keep && first && !xs.some((y) => group(y.a) === g && (y.alert || y.viewing));
      if (!keep && !standIn) continue;
      if (grouped && !drawn.some((y) => group(y.a) === g)) heads.set(x.address, { key, name: g, ...info.get(g), folded: fold, standIn });
      drawn.push(x);
      if (grouped) names.set(x.address, g);
    }
    rows[section] = drawn;
  }
  alerted = now;
  return { rows, heads, names };
}
