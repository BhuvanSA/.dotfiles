// settle-park: a settled Claude agent stops using memory, the T3 Code way.
//
// In T3 Code a thread is data and the agent process can be thrown away. In Herdr a terminal is the
// thread, and Settle (t3-inbox) only writes a `settled=<ms>:<turn>` label on it, so the Claude process
// keeps running (~400 MB each). This mod closes that gap:
//
//   park:    settled for GRACE_MS, idle, not in view, no helpers running
//            -> SIGTERM its Claude; the pane's shell comes back; type ` sh park.sh <session> <flags>`.
//            park.sh reports `app=claude-code:state=idle` (OSC 7501), so the card stays in the Inbox.
//   resume:  the `settled` label goes (Unsettle or Undo in the Inbox) -> press Enter in the pane;
//            park.sh runs `claude --resume <session>`. Pressing Enter yourself does the same.
//
// The session id comes from the `claude.session` label that ~/.claude/hooks/herdr-session-label.sh
// writes on every SessionStart; for a Claude started before the hook, ~/.claude/sessions/<pid>.json,
// then a `claude --resume <id>` command line.
// State lives in labels on the terminal (`parked=<session>`), so it's visible with `hc get <t>`.
//
//   revive:  after a reboot, an OS update or a Herdr restart, terminals come back as bare new shells, so each
//            agent's card drops out of the Inbox. A terminal whose idle shell isn't the one its Claude ran in
//            (`claude.shell` label: the hook and this mod record the shell's pid) gets park.sh again, with the
//            session and flags it had: its card comes back parked, and Enter resumes it.
//            A Claude you quit yourself leaves the same shell behind, so it stays quit.
//
//   dedupe:  one conversation, one tab. When two terminals hold the same Claude session (a live Claude, or park.sh
//            standing in for one), say a new tab resumed an old conversation, the others are closed: the transcript
//            is the same file, so nothing is lost, and no copy is left behind that nobody looks at. The one kept is
//            the one in view, else a working or blocked one, else a live Claude over a parked one, else the latest
//            used. A working or blocked copy, or the one in view, is never closed; two of those are left alone.

import { View, div } from "gpui-kit";
import { terminals, focused, hc, exec, notify, checking, appHome, home, readTextFile } from "herdr";

const GRACE_MS = 60_000; // time to Undo a settle before its Claude is stopped
const SWEEP_MS = 3_000;
const REVIVE_AT_MS = [3_000, 15_000]; // after start; then every REVIVE_MS (Herdr's core can restart on its own)
const REVIVE_MS = 60_000;
const QUIT_RECHECK_MS = 15 * 60_000;
const DEFAULT_FLAGS = ["--dangerously-skip-permissions"]; // what an unlabelled terminal ran (the hook only labels other flags)

// Flags worth carrying into `claude --resume`. Anything else (a prompt, --print, --continue, an old
// --resume id) must not be replayed.
const FLAGS = new Set(["--dangerously-skip-permissions", "--allow-dangerously-skip-permissions", "--verbose", "--ide", "--chrome", "--no-chrome"]);
const VALUED = new Set(["--model", "--permission-mode", "--add-dir", "--agent", "--settings", "--mcp-config", "--plugin-dir"]);

export function carriedFlags(argv) {
  const out = [];
  for (let i = 1; i < argv.length; i++) {
    const a = argv[i], eq = a.indexOf("="), name = eq > 0 ? a.slice(0, eq) : a;
    if (FLAGS.has(a)) out.push(a);
    else if (VALUED.has(name)) eq > 0 ? out.push(a) : i + 1 < argv.length && out.push(a, argv[++i]);
  }
  return out;
}

export function resumeId(argv) {
  const i = argv.findIndex((a) => a === "--resume" || a === "-r");
  if (i >= 0 && argv[i + 1] && !argv[i + 1].startsWith("-")) return argv[i + 1];
  return argv.find((a) => a.startsWith("--resume="))?.slice(9) ?? null;
}

const quote = (s) => `'${String(s).replace(/'/g, `'\\''`)}'`;
const isAgent = (t) => t.program?.key === "claude" || t.report?.app === "claude-code" || t.status?.app === "claude-code" || t.agent === "claude-code";
const isPark = (fg) => /\/settle-park\/park\.sh$/.test(fg?.argv?.[1] ?? "");
const wordOf = (t) => (typeof t.status === "string" ? t.status : t.status?.state);
const isClaude = (fg) => /claude/.test(fg?.name ?? "") || /(^|\/)claude$/.test(fg?.argv?.[0] ?? "");
const nameOf = (t) => t.labels?.where ?? t.title ?? t.address;

async function getTerminal(address) {
  const r = await hc(["get", address, "--json"]);
  if (r.code !== 0) throw new Error(r.stderr.trim() || `hc get ${address} failed`);
  return JSON.parse(r.stdout);
}

// For a Claude started before the hook: Claude's own per-process record. Undocumented, so only a fallback.
async function sessionFileId(pid) {
  try {
    return JSON.parse((await readTextFile(`${home()}/.claude/sessions/${pid}.json`)) ?? "null")?.sessionId ?? null;
  } catch {
    return null;
  }
}

// The hook's label says where; a Claude started before the hook is looked up by its id.
async function hasTranscript(id, path) {
  if (path) return (await exec("test", ["-s", path])).code === 0;
  const r = await exec("find", [`${home()}/.claude/projects`, "-maxdepth", "2", "-name", `${id}.jsonl`, "-size", "+0"]);
  return r.stdout.trim().length > 0;
}

export default class SettlePark extends View {
  init(_props, cx) {
    this.inFlight = new Set();
    this.gaveUp = new Map(); // address -> the settled label it failed on; retried once that changes
    this.dupSeen = new Map(); // session -> the terminals and states last looked at for it, so each set is checked once
    this.quitShells = new Set(); // terminals whose bare shell is the one their Claude was quit back to; forgotten every QUIT_RECHECK_MS
    if (checking()) return;
    cx.timer.every(SWEEP_MS, (cx) => this.sweep(cx));
    const revive = () => this.revive().catch((e) => notify({ title: "Couldn't revive agents", body: String(e?.message ?? e), level: "warning" }));
    for (const ms of REVIVE_AT_MS) cx.spawn(async (cx) => { await cx.sleep(ms); await revive(); });
    cx.timer.every(REVIVE_MS, () => { revive(); });
    // A core restart (without the app's) brings new shells under the same labels: look again now and then.
    cx.timer.every(QUIT_RECHECK_MS, () => { this.quitShells.clear(); });
  }

  // Put park.sh back in every terminal that lost its Claude to a reboot. See `revive` at the top.
  async revive() {
    if (this.reviving) return;
    this.reviving = true;
    try {
      await this.reviveAll();
    } finally {
      this.reviving = false;
    }
  }

  async reviveAll() {
    const revived = [];
    for (const t of terminals()) {
      const a = t.address;
      if (t.state !== "live" || a.includes("/") || this.inFlight.has(a)) continue;
      const L = t.labels ?? {};
      const session = L.parked || L["claude.session"];
      // Only a terminal with no agent reporting can be a bare shell: a live Claude or park.sh is skipped without asking
      // the core, and so is a shell already found to be the one its Claude was quit back to (until the next recheck).
      if (!session || isAgent(t) || this.quitShells.has(a)) continue;
      const g = await getTerminal(a).catch(() => null);
      if (g && L["claude.shell"] === String(g.pid)) this.quitShells.add(a);
      // Only a bare shell, and a new one: anything in the foreground (a Claude, park.sh, a dev server) is left alone,
      // and so is the shell a Claude was quit back to.
      if (!g?.foreground || g.foreground.pid !== g.pid || L["claude.shell"] === String(g.pid)) continue;
      const id = session === "-" || (await hasTranscript(session, L["claude.transcript"])) ? session : "-";
      // No label: the usual flags (the hook leaves them out). "-": none.
      const f = L["claude.flags"], flags = f == null || f === "" ? DEFAULT_FLAGS : f === "-" ? [] : carriedFlags(["claude", ...f.split(" ").filter(Boolean)]);
      await hc(["label", a, `claude.shell=${g.pid}`]);
      const line = [" sh", quote(`${appHome()}/mods/settle-park/park.sh`), quote(id), ...flags.map(quote)].join(" ");
      await hc(["keys", a, "ctrl+u"]); // whatever was left typed on the prompt would be glued to the line
      if ((await hc(["send", a, line])).code === 0) revived.push(nameOf(t));
    }
    if (revived.length) notify({
      title: revived.length === 1 ? `Brought back ${revived[0]}` : `Brought back ${revived.length} agents`,
      body: "Their Claude stopped when the computer restarted. Press Enter in a pane (or Unsettle its card) to resume it.",
      level: "info", timeout: 8000,
    });
  }

  render() {
    return div();
  }

  // Terminals sharing a session, by their labels; each such set (as it stands) is looked at once.
  findDuplicates(all, here, cx) {
    const by = new Map();
    for (const t of all) {
      const L = t.labels ?? {}, sid = L.parked || L["claude.session"];
      if (t.state !== "live" || t.address.includes("/") || !sid || sid === "-" || this.inFlight.has(t.address)) continue;
      if (!by.has(sid)) by.set(sid, []);
      by.get(sid).push(t);
    }
    for (const [sid, ts] of by) {
      if (ts.length < 2) { this.dupSeen.delete(sid); continue; }
      const sig = ts.map((t) => `${t.address}:${wordOf(t)}:${t.turn ?? 0}:${t.address === here}`).sort().join(",");
      if (this.dupSeen.get(sid) === sig) continue;
      this.dupSeen.set(sid, sig);
      for (const t of ts) this.inFlight.add(t.address);
      cx.spawn(async () => {
        try {
          await this.dedupe(sid, ts, here);
        } catch (e) {
          notify({ title: "Couldn't close a duplicate tab", body: String(e?.message ?? e), level: "warning" });
        } finally {
          for (const t of ts) this.inFlight.delete(t.address);
        }
      });
    }
  }

  async dedupe(sid, ts, here) {
    const held = [];
    for (const t of ts) {
      const g = await getTerminal(t.address).catch(() => null);
      const kind = isClaude(g?.foreground) ? 2 : isPark(g?.foreground) ? 1 : 0; // a bare shell's label is stale
      if (kind) held.push({ t, kind, busy: ["working", "blocked"].includes(wordOf(t)), at: Math.max(t.status_ms ?? 0, g.created_ms ?? 0) });
    }
    if (held.length < 2) return;
    const rank = (h) => (h.t.address === here ? 8 : 0) + (h.busy ? 4 : 0) + h.kind;
    held.sort((x, y) => rank(y) - rank(x) || y.at - x.at);
    const close = held.slice(1).filter((h) => !h.busy && h.t.address !== here);
    if (!close.length) return;
    for (const h of close) {
      const r = await hc(["kill", h.t.address]);
      if (r.code !== 0) throw new Error(r.stderr.trim() || `hc kill ${h.t.address} failed`);
      await hc(["rm", h.t.address]).catch(() => {});
    }
    const keep = nameOf(held[0].t);
    notify({
      title: close.length === 1 ? `Closed a duplicate of ${keep}` : `Closed ${close.length} duplicates of ${keep}`,
      body: "The same Claude conversation was open in more than one tab; it stays in this one.",
      level: "info", timeout: 6000,
    });
  }

  sweep(cx) {
    const now = Date.now(), all = terminals(), here = focused()?.terminal;
    this.findDuplicates(all, here, cx);
    const hasHelpers = new Set(all.filter((k) => k.state === "live" && k.parent).map((k) => k.parent));
    const toPark = [];
    for (const t of all) {
      const a = t.address, L = t.labels ?? {};
      if (t.state !== "live" || a.includes("/") || this.inFlight.has(a)) continue;
      if (L.parked) {
        if (!L.settled) this.resume(t, cx);
        continue;
      }
      if (!L.settled || this.gaveUp.get(a) === L.settled) continue;
      const [at, turn] = L.settled.split(":").map(Number);
      const word = typeof t.status === "string" ? t.status : t.status?.state;
      const claude = t.program?.key === "claude" || t.report?.app === "claude-code" || t.status?.app === "claude-code";
      if (!claude || now - at < GRACE_MS || (t.turn ?? 0) > turn) continue;
      if (word !== "idle" && word !== "done") continue;
      if (a === here || hasHelpers.has(a)) continue;
      toPark.push(t);
    }
    if (!toPark.length) return;
    for (const t of toPark) this.inFlight.add(t.address);
    cx.spawn(async (cx) => {
      const parked = [];
      for (const t of toPark) {
        try {
          if (await this.park(t, cx)) parked.push(nameOf(t));
        } catch (e) {
          this.gaveUp.set(t.address, t.labels.settled);
          await hc(["label", t.address, "parked="]).catch(() => {});
          notify({ title: `Couldn't park ${nameOf(t)}`, body: String(e?.message ?? e), level: "warning" });
        } finally {
          this.inFlight.delete(t.address);
        }
      }
      if (parked.length) notify({
        title: parked.length === 1 ? `Parked ${parked[0]}` : `Parked ${parked.length} settled agents`,
        body: "Claude stopped to free memory. Unsettle the card, or press Enter in its pane, to resume.",
        level: "info", timeout: 5000,
      });
    });
  }

  // Stop the Claude in a settled terminal and leave park.sh in its place. False if it no longer qualifies.
  async park(t, cx) {
    const a = t.address, g = await getTerminal(a), fg = g.foreground;
    if (!g.labels?.settled || g.labels?.parked) return false;
    if (!isClaude(fg)) return false;
    const id = g.labels?.["claude.session"] ?? (await sessionFileId(fg.pid)) ?? resumeId(fg.argv ?? []);
    if (!id) throw new Error("No session id to resume it with.");
    // Claude writes a transcript only once the conversation has a message; without one, `--resume`
    // finds nothing, so a fresh Claude takes its place ("-").
    const session = (await hasTranscript(id, g.labels?.["claude.transcript"])) ? id : "-";

    await hc(["label", a, `parked=${session}`]);
    await exec("kill", ["-TERM", String(fg.pid)]);
    for (let i = 0; ; i++) {
      await cx.sleep(250);
      if (!isClaude((await getTerminal(a)).foreground)) break;
      if (i >= 40) throw new Error("Claude didn't exit within 10 s of SIGTERM.");
    }
    // A leading space keeps it out of zsh history (histignorespace).
    const line = [" sh", quote(`${appHome()}/mods/settle-park/park.sh`), quote(session), ...carriedFlags(fg.argv ?? []).map(quote)].join(" ");
    const sent = await hc(["send", a, line]);
    if (sent.code !== 0) throw new Error(sent.stderr.trim() || "hc send failed");
    return true;
  }

  // Unsettled while parked: press Enter for park.sh, which resumes Claude.
  resume(t, cx) {
    const a = t.address;
    this.inFlight.add(a);
    cx.spawn(async () => {
      try {
        await hc(["label", a, "parked="]);
        await hc(["keys", a, "enter"]);
      } finally {
        this.inFlight.delete(a);
      }
    });
  }
}
