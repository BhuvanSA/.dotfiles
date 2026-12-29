#!/usr/bin/env python3
"""Re-applies my Herdr customizations to ~/.config/herdr-app. Safe to run any number of times.

Herdr upgrades only replace Herdr's own mods, but reinstalling the herdr-t3 layout overwrites the t3-* mods and
layouts/herdr-t3.json. This puts back:

  1. My own mods, copied from ./mods (this folder is their source of truth: edit them here, not in ~/.config):
       bg-hold      a Claude agent waiting on its own background shell (Monitor, run_in_background) stays in Working
       settle-park  a settled Claude agent's process is stopped to free memory, resumed on Enter
       pr-index     which GitHub PRs each Claude session worked on, and their status (scan.py)
  2. Their blocks in layouts/herdr-t3.json, so the layout loads them.
  3. Small anchored edits to the t3 mods that make "waiting on a background shell" count as Working (PATCHES below):
     the status rule in every t3-*/tree.js, held agents sorted last in Working, and the right-click menu's
     Keep in Working / Stop waiting on its shell items. Also pr-index's: #1234 PR badges on Inbox cards, and
     search by PR number in the Inbox search and the Go-to picker.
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
MY_MODS = ["settle-park", "bg-hold", "pr-index"]  # in this order in the layout, ahead of everything else

TREE_OLD = '''// A turn that failed needs the person as a question does. Programs report it as `error`; agents() has no such
// word, so it's read from the terminal's own (terminals()).
export const ownStatus = (word, address, all) => (byParent(all).at.get(address)?.status === "error" ? "blocked" : word);
'''
TREE_NEW = '''import { shared } from "herdr";

// A turn that failed needs the person as a question does. Programs report it as `error`; agents() has no such
// word, so it's read from the terminal's own (terminals()). A finished agent still waiting on work it started is
// working (heldWorking), unless its turn ended handing the person a question in plain text (asked): then, unread, it
// needs you, whatever shells it left running; read, it's idle.
export const ownStatus = (word, address, all) => {
  const k = byParent(all).at.get(address);
  if (k?.status === "error") return "blocked";
  if (word !== "done" && word !== "idle") return word;
  const held = heldWorking(k, address);
  if (held === "held") return "working";
  if (asked(k)) return word === "done" ? "blocked" : word;
  return held ? "working" : word;
};

// Its last turn ended asking the person something (claude.ask, written by ~/.claude/hooks/herdr-turn-ask.sh).
export const asked = (k) => k?.labels?.["claude.ask"] === "1";

// Why a finished agent still counts as working, or null: "held" by hand (the `hold=on:<turn>` label, until a later
// turn ends), or "shell", one of its background shells still running (bg-hold publishes them in t3.bgShells), less
// those `hold=ignore:<pid,...>` set aside. `k` is its terminal.
export function heldWorking(k, address) {
  const [mode, arg = ""] = String(k?.labels?.hold ?? "").split(":");
  if (mode === "on" && (k?.turn ?? 0) <= Number(arg)) return "held";
  const ignored = mode === "ignore" ? arg.split(",").map(Number) : [];
  return bgShells(address).some((p) => !ignored.includes(p)) ? "shell" : null;
}

// Read once per render, not once per agent: ownStatus runs for every agent many times a draw. The copy is dropped
// once the draw's synchronous work is done (a microtask), so the next draw reads fresh.
let bgAll = null, bgAt = 0;
export const bgShells = (address) => {
  if (!bgAll || Date.now() - bgAt > 200) {
    bgAll = shared("t3.bgShells") ?? {};
    bgAt = Date.now();
    Promise.resolve().then(() => { bgAll = null; });
  }
  return bgAll[address] ?? [];
};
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
        # Behind the Inbox, look every 5s, not every second: each look copies every agent, terminal and space, and the times
        # come from the core's changed_at anyway.
        ("""      if (parts.stack?.active !== "inbox") return this.compute(parts);
      this.observe();""",
         """      if (parts.stack?.active !== "inbox") return this.compute(parts);
      if (Date.now() - (this.observedAt ?? 0) < 5000) return;
      this.observedAt = Date.now();
      this.observe();"""),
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
        # Needs you (groups.js keeps these out of a folded group, and opens it when one turns up).
        ('blocked: state(a) === "blocked" })),', 'blocked: state(a) === "blocked", alert: state(a) === "blocked" || state(a) === "done" })),'),
        ("""    this.open = localStorage.getItem("settled.open") === "true";""", """    this.open = localStorage.getItem("settled.open.v2") !== "false";"""),
        # The search's prompt index loads from its file while a search is on (session-index.js).
        ("""import { writeLabel } from "./labels.js";""", """import { writeLabel } from "./labels.js";
import { loadSessionIndex } from "./session-index.js";"""),
        ("""    const { query } = this.inline;
    if (query) {""", """    const { query } = this.inline;
    if (query) {
      loadSessionIndex(cx);"""),
        ("""      { scope, pins, workOpen: this.workOpen, napOpen: this.napOpen, open: this.open, limit: this.limit });""",
         """      { scope, pins, workOpen: this.workOpen, napOpen: this.napOpen, open: this.open, limit: this.limit, all, sp });"""),
        # The home copy's once-a-second compute (publishing rows for the tab bar) only while nothing draws the list: drawn,
        # each redraw computes and publishes, and the tick was the biggest steady cost (a full compute, every second).
        ("""        if (inboxMode) this.compute(cx, true, parts);""",
         """        if (inboxMode && !inboxVisible(parts)) this.compute(cx, true, parts);"""),
    ]),
    ("t3-inbox/row-model.js", [
        ('x.working).sort((x, y) => y.begun - x.begun || byAddress(x, y));',
         'x.working).sort((x, y) => Number(Boolean(x.held)) - Number(Boolean(y.held)) || y.begun - x.begun || byAddress(x, y));'),
        # Project groups (t3-files/t3-inbox/groups.js): each section's rows, a group's together, before paging.
        ('import { descendants, kidStatus, ownStatus, subAgents, treeStatus } from "./tree.js";',
         'import { descendants, kidStatus, ownStatus, subAgents, treeStatus } from "./tree.js";\nimport { grouper, byGroup, foldGroups } from "./groups.js";'),
        ("""  // Shelves fold by default on this screen; the one in view stays out even folded or past the page, so it's never lost.""",
         """  // Each section's sessions grouped by project (groups.js), keeping the order above inside and between groups.
  const group = grouper(all, sp), agentOf = (x) => x.a;
  for (const xs of [out, work, nap, put]) xs.splice(0, xs.length, ...byGroup(xs, group, agentOf));
  // Folded groups draw only their sessions that need you (groups.js). Active is drawn whole, so it's cut here; the
  // others keep every row for their counts and draw from folds.rows.
  const folds = foldGroups({ active: out, working: work, snoozed: nap, settled: put }, group);
  out.splice(0, out.length, ...folds.rows.active);
  // Shelves fold by default on this screen; the one in view stays out even folded or past the page, so it's never lost."""),
        ("  const busyRows = workOpen ? work : work.filter((x) => x.viewing);", "  const busyRows = workOpen ? folds.rows.working : work.filter((x) => x.viewing);"),
        ("  const napRows = napOpen ? nap : nap.filter((x) => x.viewing);", "  const napRows = napOpen ? folds.rows.snoozed : nap.filter((x) => x.viewing);"),
        ("  const page = open ? put.slice(0, limit) : [];", "  const page = open ? folds.rows.settled.slice(0, limit) : [];"),
        ("  return { next, ...Object.fromEntries(", "  return { next, groupHeads: folds.heads, groupNames: folds.names, settledShown: folds.rows.settled.length, settledRows: folds.rows.settled.map((x) => x.a), ...Object.fromEntries("),
        # Settled shows every session, not 10 then "Show more": easier to scan, and its groups fold instead.
        # Settled opens on its 15 latest (then 25 more a click): each redraw rebuilds every drawn card, and a hover or a
        # status change redraws, so all ~80 made the open list lag. Search still looks through all of them.
        ("export const FIRST = 10, MORE = 25;", "export const FIRST = 15, MORE = 25;"),
        # groups.js gets the terminals and spaces compute already read: each terminals() read copies every terminal (~3ms).
        ("export function inboxSections(every, { scope, pins, workOpen, napOpen, open, limit }) {",
         "export function inboxSections(every, { scope, pins, workOpen, napOpen, open, limit, all = [], sp = [] }) {"),
    ]),
    # The drag lanes page Settled themselves: from the rows folded groups leave (groups.js), not every settled one.
    # A Working time under a minute reads "<1m": a seconds count redrew the whole window every second.
    ("t3-*/status-mark.js", [
        ("""  return s < 60 ? `${s}s` : m < 60""", """  return s < 60 ? "<1m" : m < 60"""),
    ]),
    ("t3-inbox/drag.js", [
        ("""  const page = view.open ? put.slice(0, size) : [];""", """  const page = view.open ? (model.settledRows ?? put).slice(0, size) : [];"""),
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
    ("t3-inbox/row-view.js", [
        ('import { settings, props } from "herdr";',
         'import { settings, props, shared, exec } from "herdr";'),
        ("""  const worktreeMark = (a, root, branch, ghost) => {""",
         """  // The session's PRs (pr-index): #1234 in its state's color, state and title on hover; a click opens it on GitHub.
  // Read once a draw: each shared() read copies every session's.
  const allPrs = shared("t3.prs") ?? {};
  const prsOf = (a) => (a.mod ? null : allPrs[a.address]?.show) ?? [];
  const PR_COLOR = { OPEN: "ansi2", MERGED: "ansi5", CLOSED: "ansi1" };
  const prLabel = (pr) => [`PR #${pr.number}`, pr.draft && pr.state === "OPEN" ? "Draft" : pr.state ? pr.state[0] + pr.state.slice(1).toLowerCase() : "",
    pr.state === "OPEN" && pr.checks === "FAILURE" ? "checks failing" : "", pr.state === "OPEN" && pr.review === "CHANGES_REQUESTED" ? "changes requested" : "",
    pr.title ?? ""].filter(Boolean).join(" · ");
  const prColor = (pr) => pr.draft && pr.state === "OPEN" ? t.dim : t[PR_COLOR[pr.state]] ?? t.muted;
  // GitHub's (and T3's) PR marks: open, draft, merged, closed (icons from t3-files, copied by apply.py).
  const prIcon = (pr) => svg(`mods/t3-inbox/icons/${pr.state === "MERGED" ? "git-merge" : pr.state === "CLOSED" ? "git-pull-request-closed"
    : pr.draft ? "git-pull-request-draft" : "git-pull-request"}.svg`).size(12).flex_none().text_color(prColor(pr));
  const prChip = (a, pr, ghost) => {
    const el = h_flex().gap(3).flex_none().items_center().font_medium().text_color(prColor(pr)).child(prIcon(pr)).child(`#${pr.number}`);
    if (ghost) return el;
    const id = `pr-${a.address}-${pr.number}`;
    return tipMark(view, t, id, prLabel(pr), el.id(`${id}-chip`).when(Boolean(pr.url), (c) => c.cursor_pointer()
      .on_click((_e, cx) => { cx.stop_propagation(); exec("open", [pr.url]); })), { delay });
  };
  const worktreeMark = (a, root, branch, ghost) => {"""),
        ("""        branch && detailsLine(t, gitMark(), branch),
        pic &&""",
         """        branch && detailsLine(t, gitMark(), branch),
        ...prsOf(a).map((pr) => detailsLine(t, prIcon(pr), prLabel(pr))),
        pic &&"""),
        ("""    const fact = facts(a), { machine, branch, attention, failed } = fact;""",
         """    const fact = facts(a), { machine, branch, attention, failed } = fact, prs = prsOf(a);"""),
        (""".when(Boolean(marks) && !branch, (el) => el.child(marks)))
      .when(Boolean(branch), (el) => el.child(h_flex().h(16).mt(2).gap(6).items_center().text_size(12).text_color(t.dim)
        .when(Boolean(linked), (m) => m.child(worktreeMark(a, linked, branch, ghost)))
        // T3's MiddleTruncate: a branch's start and end tell it apart.
        .child(div().flex_1().min_w(0).overflow_hidden().whitespace_nowrap().text_ellipsis_middle().child(branch))""",
         """.when(Boolean(marks) && !branch && !prs.length, (el) => el.child(marks)))
      .when(Boolean(branch) || prs.length > 0, (el) => el.child(h_flex().h(16).mt(2).gap(6).items_center().text_size(12).text_color(t.dim)
        .when(Boolean(linked), (m) => m.child(worktreeMark(a, linked, branch, ghost)))
        // T3's MiddleTruncate: a branch's start and end tell it apart.
        .child(div().flex_1().min_w(0).overflow_hidden().whitespace_nowrap().text_ellipsis_middle().child(branch ?? ""))
        // Its PRs on the right, beside the program's mark.
        .children(prs.map((pr) => prChip(a, pr, ghost)))"""),
        # Under a group header that names its space (groups.js), a card drops its space line; its corner joins the title's.
        ("""  const card = (a, ghost) => {""",
         """  const card = (a, ghost) => {
    const underHead = !ghost && Boolean(a.space_name) && model.groupNames?.get(a.address) === a.space_name;"""),
        ("""      .child(h_flex().h(20).gap(6).items_center().text_size(12).text_color(t.dim)
        .child(avatar(a.space, a.space_name, 16))
        // Lifted, a pin keeps its glyph only while it stays among the pins.
        .when(pins.includes(a.address) && (!ghost || plan?.section === "pinned" || !plan), (el) => el.child(pin(a, ghost)))
        .child(div().flex_1().min_w(0).truncate().child(a.space_name ?? ""))
        .child(corner))
      .child(h_flex().h(20).mt(4).gap(6).items_center()""",
         """      .when(!underHead, (el) => el.child(h_flex().h(20).gap(6).items_center().text_size(12).text_color(t.dim)
        .child(avatar(a.space, a.space_name, 16))
        // Lifted, a pin keeps its glyph only while it stays among the pins.
        .when(pins.includes(a.address) && (!ghost || plan?.section === "pinned" || !plan), (el) => el.child(pin(a, ghost)))
        .child(div().flex_1().min_w(0).truncate().child(a.space_name ?? ""))
        .child(corner)))
      .child(h_flex().h(20).mt(underHead ? 0 : 4).gap(6).items_center()"""),
        ("""          .text_color(leads || over || swept(a) ? t.foreground : t.muted).child(title(a)))""",
         """          .text_color(leads || over || swept(a) ? t.foreground : t.muted).child(title(a)))
        .when(underHead, (el) => el.child(div().flex_none().text_size(12).text_color(t.dim).child(corner)))"""),
        # A settled card (Settled now draws cards): hovered, it offers Un-settle where others offer Settle, and no Snooze.
        ("""    const canNap = !ghost && !a.mod && st !== "blocked", menu = canNap && view.napMenu === a.address;""",
         """    const isSettled = Boolean(settledAt(a));
    const canNap = !ghost && !a.mod && st !== "blocked" && !isSettled, menu = canNap && view.napMenu === a.address;"""),
        ("""tip(view, t, id, a.mod ? "Settle and close" : "Settle agent", h_flex().id(id)""",
         """tip(view, t, id, isSettled ? "Un-settle agent" : a.mod ? "Settle and close" : "Settle agent", h_flex().id(id)"""),
        (""".accessibility_label(a.mod ? "Settle and close" : "Settle").when(!a.mod, (b) => b.on_mouse_down("left", sweepFrom("settle", a)))""",
         """.accessibility_label(isSettled ? "Un-settle" : a.mod ? "Settle and close" : "Settle").when(!a.mod, (b) => b.on_mouse_down("left", sweepFrom(isSettled ? "unsettle" : "settle", a)))"""),
        ("""          settle([a], cx);""", """          if (isSettled) { away(a, cx); unsettle(a, cx); } else settle([a], cx);"""),
        ("""        .child(svg("mods/t3-inbox/icons/check.svg").size(14).flex_none().text_color(lit(id, t.muted)))
        .child("Settle")""",
         """        .child(svg(`mods/t3-inbox/icons/${isSettled ? "undo" : "check"}.svg`).size(14).flex_none().text_color(lit(id, t.muted)))
        .child(isSettled ? "Un-settle" : "Settle")"""),
    ]),
    ("t3-inbox/filter.js", [
        ("""    const score = Math.max(matchQuality(title, query, true), 0.6 * matchQuality(branches.get(a.pane), query, false));
    return score ? [{ a, title, score }] : [];""",
         """    const literal = Math.max(matchQuality(title, query, true), 0.6 * matchQuality(branches.get(a.pane), query, false), prMatch(prs, a.address, query));
    const words = wordsMatch(texts, a, title, branches.get(a.pane), spaceNames.get(a.space) ?? a.space_name, query);
    const score = Math.max(literal, words?.score ?? 0);
    return score ? [{ a, title, score, snippet: literal >= (words?.score ?? 0) ? null : words.snippet }] : [];"""),
        ("""  const branches = new Map(model.ps.map((p) => [p.pane, p.branch]));""",
         """  const branches = new Map(model.ps.map((p) => [p.pane, p.branch]));
  const spaceNames = new Map(model.sp.map((s) => [s.id, s.name]));
  // Read once a search, not once a row: Herdr stops a render that takes too long (under 100ms) with "interrupted".
  // The prompt index comes from its file (session-index.js), loaded when a search starts, not from shared().
  const prs = shared("t3.prs") ?? {}, texts = sessionIndex();"""),
        ("""import { namer } from "./name.js";""", """import { namer } from "./name.js";
import { sessionIndex } from "./session-index.js";"""),
        ("""/** @param {any} model The normal, scoped Inbox snapshot. */""",
         """// A PR number ("1234", "#1234", "pr 1234") against the PRs a session worked on (pr-index): its own PR first, then any
// it linked or ran gh on, then one it only named.
function prMatch(prs, address, query) {
  const n = Number(query.match(/^(?:pr\\s*)?#?(\\d+)$/)?.[1]);
  const p = n ? prs[address] : null;
  if (!p) return 0;
  return p.show?.some((pr) => pr.number === n) ? 1.2 : p.refs?.includes(n) ? 0.7 : p.weak?.includes(n) ? 0.4 : 0;
}

// Is word the start of a word in text?
function startsWord(text, word) {
  for (let i = text.indexOf(word); i !== -1; i = text.indexOf(word, i + 1))
    if (i === 0 || !letterOrDigit.test(text[i - 1])) return true;
  return false;
}

// Every word of the query, in any order, each the start of a word somewhere in the session: the card's name, the
// conversation's title, branch and space, or anything typed or pasted into it (pr-index's prompt index). Words found
// on the card rank it higher than words only found in the conversation. Below a literal title hit (1).
// The snippet is the prompt holding the most of the words, from just before the first one.
function wordsMatch(texts, a, title, branch, space, query) {
  const words = query.split(" ").map((w) => w.replace(/^[^\\p{L}\\p{N}]+|[^\\p{L}\\p{N}]+$/gu, "")).filter(Boolean);
  if (!words.length) return null;
  const s = texts[a.address] ?? {};
  const card = fold(`${title ?? ""} ${s.title ?? ""} ${branch ?? ""} ${space ?? ""}`), body = s.words ?? "";
  // "videos" finds "video": a plural's -s, -es is optional.
  const has = (text, w) => startsWord(text, w) || (w.length > 3 && /s$/.test(w) && startsWord(text, w.replace(/e?s$/, "")));
  let onCard = 0;
  for (const w of words) {
    if (has(card, w)) onCard++;
    else if (!has(body, w)) return null;
  }
  let snippet = null, best = 0;
  if (onCard < words.length) {
    for (const line of s.lines ?? []) {
      const low = line.toLowerCase(), hits = words.filter((w) => has(low, w)).length;
      if (hits > best) {
        best = hits;
        const at = Math.min(...words.map((w) => low.indexOf(w.replace(/e?s$/, ""))).filter((i) => i >= 0));
        snippet = (at > 24 ? "…" + line.slice(at - 16) : line).trim();
      }
    }
  }
  // One prompt holding all the words is a better sign than words scattered over a long session.
  return { score: 0.3 + 0.55 * (onCard / words.length) + (best === words.length ? 0.1 : 0), snippet };
}

/** @param {any} model The normal, scoped Inbox snapshot. */"""),
    ]),
    ("t3-inbox/list-view.js", [
        ("""import { projectMark } from "./project.js";""",
         """import { projectMark } from "./project.js";
import { toggleFold } from "./groups.js";"""),
        ("""  const { card, slim } = draw;
  const showMore""",
         """  const { card, slim } = draw;
  // Project groups (groups.js): a header rides on each group's first drawn row, inside that row's element, so motion,
  // dragging and measured heights treat it as part of the row. Its click folds the group; a folded group with nothing
  // to show is its first row drawn as the bare header. Not on ghosts or Pinned.
  const heads = model.groupHeads ?? new Map();
  const headed = (drawRow) => (a, ghost, ...rest) => {
    const head = !ghost && heads.get(a.address);
    if (!head) return drawRow(a, ghost, ...rest);
    const bar = h_flex().id(`group-head-${head.key}`).h(24).mx(2).px(8).pt(6).gap(6).flex_none().items_center().cursor_pointer()
      .text_size(11).font_medium().text_color(t.dim).hover((st) => st.text_color(t.foreground))
      .role("button").accessibility_label(`${head.folded ? "Show" : "Hide"} ${head.name}`)
      .on_click((_e, cx) => { cx.stop_propagation(); toggleFold(head.key); cx.notify(); })
      .child(svg(`mods/t3-inbox/icons/chevron-${head.folded ? "right" : "down"}.svg`).size(12).flex_none())
      .child(div().flex_1().min_w(0).truncate().child(head.name))
      // Sessions here that need you (blocked, or finished while you weren't looking).
      .when(head.alerts > 0, (el) => el.child(h_flex().flex_none().gap(4).items_center().text_color(t.accent)
        .child(div().size(6).rounded_full().bg(t.accent)).child(String(head.alerts))))
      .child(div().flex_none().font_normal().child(String(head.count)));
    return head.standIn ? bar : v_flex().flex_none().child(bar).child(drawRow(a, ghost, ...rest));
  };
  const showMore"""),
        ("""  addLane("active", out, card, CARD_GAP, add);""", """  addLane("active", out, headed(card), CARD_GAP, add);"""),
        # Folded groups leave Settled shorter than its count: page by what's drawn.
        ("""  const showMore = view.open && put.length > view.limit;""", """  const showMore = view.open && (model.settledShown ?? put.length) > view.limit;"""),
        ("""      .child(`Show ${Math.min(MORE, put.length - view.limit)} more`))));""", """      .child(`Show ${Math.min(MORE, (model.settledShown ?? put.length) - view.limit)} more`))));"""),
        ("""    busyRows.forEach((a, i) => addShelf(fly(a.address, "work", card(a)), a.address,""",
         """    busyRows.forEach((a, i) => addShelf(fly(a.address, "work", headed(card)(a)), a.address,"""),
        ("""    addLane("snoozed", napRows, slim, 0, addShelf);""", """    addLane("snoozed", napRows, headed(slim), 0, addShelf);"""),
        # Settled draws cards, as the other sections do.
        ("""    addLane("settled", rows, slim, 0, addShelf);""", """    addLane("settled", rows, headed(card), CARD_GAP, addShelf);"""),
        ("""  for (const [i, { a, title }] of results.entries()) {""",
         """  for (const [i, { a, title, snippet }] of results.entries()) {"""),
        ("""      .child(div().flex_1().min_w(0).truncate().font_medium().child(title))""",
         """      .child(snippet
        // A hit inside the conversation: the title, then the prompt that matched.
        ? h_flex().flex_1().min_w(0).gap(8).items_center()
          .child(div().flex_shrink_0().max_w_1_2().truncate().font_medium().child(title))
          .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(t.dim).child(snippet))
        : div().flex_1().min_w(0).truncate().font_medium().child(title))"""),
        # Settled rows are cards now: the motion plan takes their measured height, not a slim row's.
        ("""for (const a of rows) { if (dragging && plan?.gap === a.address) b += gapH; shelf.push([a, "slim", b]); b += a.address === d?.from && dragging && plan ? 0 : SLIM + STACK; }""",
         """for (const a of rows) { if (dragging && plan?.gap === a.address) b += gapH; shelf.push([a, "slim", b]); b += a.address === d?.from && dragging && plan ? 0 : heightOf("slim", a.address) + CARD_GAP - STACK; }"""),
        # Settled opens by default (a new key, so an old "closed" doesn't stick); a click still folds it, remembered.
        ("""localStorage.setItem("settled.open", String(view.open));""", """localStorage.setItem("settled.open.v2", String(view.open));"""),
        # Redrawn when a Working time turns 1m; later minutes ride the minute tick (main.js), not one redraw per agent.
        ("""  // When a drawn Working time next reads differently: by the second under a minute, then by the minute (status-mark.js took).""",
         """  // When a drawn Working time next reads differently: at 1m (status-mark.js took); later minutes come with the minute tick."""),
        ("""    return at + (s < 60 ? s + 1 : (Math.floor(s / 60) + 1) * 60) * 1000;""",
         """    return s < 60 ? at + 60_000 : Infinity;"""),
    ]),
    ("t3-picker/main.js", [
        ("""    const mine = every.find((s) => s.active)?.machine ?? null;""",
         """    const mine = every.find((s) => s.active)?.machine ?? null;
    // Read once a draw: each shared() read copies every session's.
    const prs = shared("t3.prs") ?? {};"""),
        ("""          words: [s.name, s.machine ?? "", c.named ? c.name : "", name(p), programOf(p)?.name ?? "", p.program?.key ?? "", (p.cwd ?? "").split(/[\\\\/]/).pop()],""",
         """          words: [s.name, s.machine ?? "", c.named ? c.name : "", name(p), programOf(p)?.name ?? "", p.program?.key ?? "", (p.cwd ?? "").split(/[\\\\/]/).pop(), ...prWords(prs, p.terminal)],"""),
        ("""    const named = (r) => !q || r.label.toLowerCase().includes(q) ? 0 : 1;""",
         """    // A PR number typed: the session whose own PR it is first (pr-index).
    const n = Number(q.match(/^(?:pr\\s*)?#?(\\d+)$/)?.[1]);
    const named = (r) => !q || r.label.toLowerCase().includes(q) || (n && prs[r.p.terminal]?.show?.some((pr) => pr.number === n)) ? 0 : 1;"""),
        ("""export default class""",
         """// The PRs a session worked on (pr-index), as words the filter matches: "#1234 pr 1234".
const prWords = (prs, address) => {
  const p = address ? prs[address] : null;
  return p ? [...new Set([...(p.show ?? []).map((pr) => pr.number), ...(p.refs ?? []), ...(p.weak ?? [])])].map((n) => `#${n} pr ${n}`) : [];
};

export default class"""),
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


def copy_t3_files():
    """Extra files the patches need inside t3 mods (./t3-files/<mod>/...), only where that mod is installed."""
    root = os.path.join(HERE, "t3-files")
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            rel = os.path.relpath(os.path.join(dirpath, fn), root)
            if os.path.isdir(os.path.join(APP, "mods", rel.split(os.sep)[0])):
                write_if_different(os.path.join(APP, "mods", rel), read(os.path.join(dirpath, fn)))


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
    """My mods draw nothing, but run only when the layout holds them. They go in the root's `floating` list
    (a floating block that renders nothing takes no room); a block in the row would cost a sliver of width
    and a divider that can be dragged open. Older row blocks of theirs, and widths saved for them in
    layouts/.state, are removed."""
    path = os.path.join(APP, "layouts", "herdr-t3.json")
    if not os.path.exists(path):
        return
    layout = json.loads(read(path))
    mine = lambda c: (c.get("content") or {}).get("mod") in MY_MODS
    layout["children"] = [c for c in layout.get("children", []) if not (c.get("type") == "block" and mine(c))]
    floating = [f for f in layout.get("floating", []) if not mine(f)]
    layout["floating"] = [{"id": f"{m}-mod", "content": {"mod": m}, "edge": "bottom", "align": "start"} for m in MY_MODS] + floating
    write_if_different(path, json.dumps(layout, indent=2) + "\n")

    state_path = os.path.join(APP, "layouts", ".state", "herdr-t3.json")
    if not os.path.exists(state_path):
        return
    state = json.loads(read(state_path))
    ids = set()
    def walk(n):
        ids.add(n.get("id"))
        for c in n.get("children", []):
            walk(c)
    walk(layout)
    nodes = state.get("nodes") or {}
    keep = {k: v for k, v in nodes.items() if k in ids and k.removesuffix("-mod") not in MY_MODS}
    if keep != nodes:
        state["nodes"] = keep
        if "file" in state:
            state["file"] = layout
        write_if_different(state_path, json.dumps(state, indent=2) + "\n")


def claude_hook():
    hooks = os.path.join(HOME, ".claude", "hooks")
    if not os.path.isdir(hooks):
        return
    for name in ("herdr-session-label.sh", "herdr-turn-ask.sh"):
        write_if_different(os.path.join(hooks, name), read(os.path.join(HERE, "claude-hooks", name)))
    settings_path = os.path.join(HOME, ".claude", "settings.json")
    if not os.path.exists(settings_path):
        return
    settings = json.loads(read(settings_path))
    wanted = [("SessionStart", "herdr-session-label.sh"), ("Stop", "herdr-turn-ask.sh"), ("UserPromptSubmit", "herdr-turn-ask.sh")]
    added = False
    for event, name in wanted:
        entries = settings.setdefault("hooks", {}).setdefault(event, [])
        if name not in json.dumps(entries):
            entries.append({"hooks": [{"type": "command", "command": f"sh '{hooks}/{name}'", "timeout": 10}]})
            added = True
    if added:
        write_if_different(settings_path, json.dumps(settings, indent=2) + "\n")


def main():
    if not os.path.isdir(os.path.join(APP, "mods")):
        print(f"{APP}: no Herdr here, nothing to do")
        return 0
    copy_mods()
    copy_t3_files()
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
