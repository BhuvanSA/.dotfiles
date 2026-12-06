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

import { View, div } from "gpui-kit";
import { terminals, focused, hc, exec, notify, checking, appHome, home, readTextFile } from "herdr";

const GRACE_MS = 60_000; // time to Undo a settle before its Claude is stopped
const SWEEP_MS = 3_000;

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
    if (checking()) return;
    cx.timer.every(SWEEP_MS, (cx) => this.sweep(cx));
  }

  render() {
    return div();
  }

  sweep(cx) {
    const now = Date.now(), all = terminals(), here = focused()?.terminal;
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
