#!/usr/bin/env python3
"""Which GitHub PRs each Claude agent in Herdr worked on, and their status. Run by the pr-index mod.

Prints JSON: { "<terminal address>": {
    "show":  [ {repo, number, state, draft, title, url, checks, review}, ... ],  # the session's PR(s): badges on its card
    "refs":  [numbers],   # every PR it referenced strongly (link, `gh pr <verb> N`, API pulls/N): search hits
    "weak":  [numbers] }  # PRs only named in text ("PR #N", "pull request #N"): weaker search hits
}

A session's transcript is found from the terminal's labels (claude.transcript / claude.session, written by
~/.claude/hooks/herdr-session-label.sh; parked=<session> by settle-park), else from ~/.claude/sessions/<pid>.json.
Transcripts are append-only JSONL, so each is read once and then only from where the last scan stopped.
"show" keeps only PRs in repos the sessions work in (their cwd's origin owners), mentioned at least twice: the most
referenced, plus a second one when it's referenced at least 40% as often.
Status comes from one `gh api graphql` call per repo; merged and closed PRs are cached for good, open ones for 5 min.

The same pass collects what the Inbox search looks through, and writes it to INDEX (only when it changed):
    { "<terminal address>": { "title": its /rename or Claude's title, "lines": [prompt openings], "words": "w1 w2 ..." } }
It prints {"prs": {...}, "index": {"version", "path", "titles": {address: title}}}: the mod puts the PRs and that small
index record in shared(); the sidebar reads the file itself when a search starts (t3-inbox/session-index.js).

Run by the mod with the live terminals as JSON in argv[1] (address, cwd, labels), so it starts no `hc` of its own;
run by hand without it, it asks `hc ls`. Git remotes are remembered for a day. The cache is rewritten only when it
changed.
"words" are the distinct words of everything typed or pasted into the session; "lines" are the first prompts and
the latest ones, cut short, for the snippet under a search hit.
Cache: ~/.cache/herdr-pr-index.json.
"""

import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
CACHE = os.path.join(HOME, ".cache", "herdr-pr-index.json")
INDEX = os.path.join(HOME, ".cache", "herdr-session-index.json")
REMOTE_TTL = 86400
OPEN_TTL = 300
VERSION = 3
LINE = 160          # chars of a prompt kept for snippets
FIRST_LINES, LAST_LINES = 3, 15
MAX_WORDS = 1500    # per session, the newest kept
WORD = re.compile(r"[^\W_][\w.#/-]*[^\W_]|[^\W_]", re.U)

URL = re.compile(rb"github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")
API = re.compile(rb"repos/([\w.-]+/[\w.-]+)/pulls/(\d+)")
GH = re.compile(rb"gh pr (?:view|checks|merge|diff|review|comment|edit|ready|close|reopen|checkout) #?(\d+)\b")
WEAK = re.compile(rb"(?:\bPR|[Pp]ull request) #(\d+)\b")


def sh(args, timeout=20, cwd=None):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, cwd=cwd)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None


def load_cache():
    """The cache, and its text as read (save_cache skips writing an unchanged one)."""
    try:
        with open(CACHE) as f:
            raw = f.read()
        c = json.loads(raw)
        if c.get("version") == VERSION:
            return c, raw
    except Exception:
        pass
    return {"version": VERSION, "files": {}, "prs": {}, "remotes": {}}, None


def write_if_changed(path, text, old=None):
    if old is None:
        try:
            with open(path) as f:
                old = f.read()
        except OSError:
            old = None
    if text == old:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)
    return True


def save_cache(c, raw):
    write_if_changed(CACHE, json.dumps(c, separators=(",", ":")), raw)


def transcript_of(labels, pid, paths=None):
    path = labels.get("claude.transcript")
    if path and os.path.exists(path):
        return path
    sid = labels.get("claude.session") or labels.get("parked")
    if not sid and pid:
        try:
            with open(os.path.join(HOME, ".claude", "sessions", f"{pid}.json")) as f:
                sid = json.load(f).get("sessionId")
        except Exception:
            sid = None
    if not sid or sid == "-":
        return None
    if paths is not None and sid in paths and os.path.exists(paths[sid]):
        return paths[sid]
    found = glob.glob(os.path.join(HOME, ".claude", "projects", "*", f"{sid}.jsonl"))
    if found and paths is not None:
        paths[sid] = found[0]
    return found[0] if found else None


def scan_file(path, entry):
    """Adds the refs in `path` past entry['offset'] to entry's counters: {"repo#n": [count, last position]}."""
    size = os.path.getsize(path)
    if size < entry.get("offset", 0):  # rewritten: start over
        entry.clear()
    entry.setdefault("offset", 0)
    entry.setdefault("strong", {})
    entry.setdefault("weak", {})
    entry.setdefault("titles", {})
    entry.setdefault("first", [])
    entry.setdefault("last", [])
    entry.setdefault("words", [])
    entry.setdefault("firstwords", [])
    if size == entry["offset"]:
        return
    with open(path, "rb") as f:
        f.seek(entry["offset"])
        data = f.read()
    end = data.rfind(b"\n") + 1  # whole lines only; a line still being written waits for the next scan
    if end == 0:
        return
    data, base = data[:end], entry["offset"]

    def add(kind, repo, n, at):
        key = f"{repo}#{n}"
        c = entry[kind].setdefault(key, [0, 0])
        c[0] += 1
        c[1] = max(c[1], base + at)

    for m in URL.finditer(data):
        add("strong", m.group(1).decode(), int(m.group(2)), m.start())
    for m in API.finditer(data):
        add("strong", m.group(1).decode(), int(m.group(2)), m.start())
    for m in GH.finditer(data):
        add("strong", "", int(m.group(1)), m.start())
    for m in WEAK.finditer(data):
        add("weak", "", int(m.group(1)), m.start())
    collect_text(data, entry)
    entry["offset"] = base + end


def prompt_texts(d):
    """What the person typed or pasted in a transcript line, if it's one of theirs."""
    if d.get("type") != "user" or d.get("isMeta") or d.get("isSidechain"):
        return []
    c = (d.get("message") or {}).get("content")
    parts = [c] if isinstance(c, str) else [x.get("text", "") for x in c or [] if isinstance(x, dict) and x.get("type") == "text"]
    # Command echoes, hook output and system reminders start with a tag; pasted text is wrapped in one, so unwrap that.
    out = []
    for t in parts:
        t = re.sub(r"</?pasted_content[^>]*>", " ", t or "")
        if t.strip() and not t.lstrip().startswith("<"):
            out.append(t)
    return out


def keep_word(w):
    """Not a bare decimal or 1-2 digit number (scores, sizes, times); integers of 3-6 digits stay (PRs, years, ports)."""
    return 1 < len(w) <= 40 and (not re.fullmatch(r"[\d.,:]+", w) or re.fullmatch(r"\d{3,6}", w))


def collect_text(data, entry):
    words, firsts = dict.fromkeys(entry["words"]), dict.fromkeys(entry["firstwords"])
    for raw in data.split(b"\n"):
        if b'"type":"user"' not in raw and b'-title"' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        for k in ("customTitle", "aiTitle"):
            if d.get(k):
                entry["titles"][k] = d[k]
        for t in prompt_texts(d):
            line = " ".join(t.split())[:LINE]
            opening = len(entry["first"]) < FIRST_LINES
            (entry["first"] if opening else entry["last"]).append(line)
            for w in WORD.findall(t.lower()):
                if not keep_word(w):
                    continue
                if opening:  # the opening prompts say what the session is about: all their words stay
                    firsts[w] = None
                else:
                    words.pop(w, None)
                    words[w] = None  # newest last
    entry["last"] = entry["last"][-LAST_LINES:]
    entry["firstwords"] = list(firsts)[:MAX_WORDS]
    entry["words"] = [w for w in words if w not in firsts][-MAX_WORDS:]


def origin_repo(cwd, memo, remotes):
    if cwd in memo:
        return memo[cwd]
    known = remotes.get(cwd or "")
    if known and time.time() - known[1] < REMOTE_TTL:
        memo[cwd] = known[0]
        return known[0]
    url = (sh(["git", "-C", cwd, "remote", "get-url", "origin"], timeout=5) or "").strip() if cwd else ""
    m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?$", url)
    memo[cwd] = m.group(1) if m else None
    if cwd:
        remotes[cwd] = [memo[cwd], time.time()]
    return memo[cwd]


def fetch_status(cache, wanted):
    now = time.time()
    stale = {}
    for repo, n in wanted:
        s = cache["prs"].get(f"{repo}#{n}")
        if not s or (s.get("state") == "OPEN" and now - s.get("at", 0) > OPEN_TTL):
            stale.setdefault(repo, set()).add(n)
    for repo, numbers in stale.items():
        owner, name = repo.split("/", 1)
        fields = "number title state isDraft url reviewDecision commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }"
        body = " ".join(f"p{n}: pullRequest(number: {n}) {{ {fields} }}" for n in sorted(numbers))
        query = f'query {{ repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ {body} }} }}'
        out = sh(["gh", "api", "graphql", "-f", f"query={query}"], timeout=30)
        if out is None:
            continue
        try:
            repo_data = (json.loads(out).get("data") or {}).get("repository") or {}
        except Exception:
            continue
        for n in numbers:
            pr = repo_data.get(f"p{n}")
            if not pr:
                cache["prs"][f"{repo}#{n}"] = {"state": "UNKNOWN", "at": now}
                continue
            nodes = ((pr.get("commits") or {}).get("nodes") or [])
            rollup = ((nodes[0].get("commit") or {}).get("statusCheckRollup") or {}) if nodes else {}
            cache["prs"][f"{repo}#{n}"] = {
                "state": pr["state"], "draft": pr["isDraft"], "title": pr["title"], "url": pr["url"],
                "review": pr.get("reviewDecision"), "checks": rollup.get("state"), "at": now,
            }


def live_terminals():
    """The mod's list (argv[1]); by hand, `hc ls` and one `hc get` each for the labels."""
    if len(sys.argv) > 1:
        return json.loads(sys.argv[1])
    ls = sh(["hc", "ls", "--json"])
    out = []
    for t in json.loads(ls or "{}").get("terminals", []):
        if t.get("agent") == "claude-code" and t.get("state") == "live" and "/" not in t["address"]:
            g = json.loads(sh(["hc", "get", t["address"], "--json"], timeout=5) or "{}")
            out.append({"address": t["address"], "cwd": (g.get("foreground") or {}).get("cwd") or t.get("cwd"), "labels": g.get("labels") or {}})
    return out


def main():
    cache, raw = load_cache()
    remotes = cache.setdefault("remotes", {})
    memo, sessions, seen = {}, [], set()
    for t in live_terminals():
        labels = t.get("labels") or {}
        path = transcript_of(labels, labels.get("claude.pid"), cache.setdefault("paths", {}))
        if not path:
            continue
        entry = cache["files"].setdefault(path, {})
        try:
            scan_file(path, entry)
        except OSError:
            continue
        seen.add(path)
        sessions.append((t["address"], entry, origin_repo(t.get("cwd"), memo, remotes)))
    cache["files"] = {p: e for p, e in cache["files"].items() if p in seen}
    cache["paths"] = {k: v for k, v in cache.get("paths", {}).items() if v in seen}

    owners = {r.split("/")[0].lower() for r in memo.values() if r}
    result, wanted, search = {}, set(), {}
    for address, entry, home_repo in sessions:
        titles = entry.get("titles") or {}
        lines = list(dict.fromkeys(entry.get("first", []) + entry.get("last", [])))
        search[address] = {"title": titles.get("customTitle") or titles.get("aiTitle") or "",
                           "lines": lines, "words": " ".join(entry.get("firstwords", []) + entry.get("words", []))}
        strong = {}
        for key, (count, last) in entry["strong"].items():
            repo, n = key.rsplit("#", 1)
            repo = repo or home_repo
            if not repo:
                continue
            c = strong.setdefault((repo, int(n)), [0, 0])
            c[0] += count
            c[1] = max(c[1], last)
        mine = sorted(((k, v) for k, v in strong.items() if k[0].split("/")[0].lower() in owners and v[0] >= 2),
                      key=lambda kv: (-kv[1][0], -kv[1][1]))
        show = mine[:1] + [kv for kv in mine[1:2] if kv[1][0] >= 0.4 * mine[0][1][0]]
        wanted.update(k for k, _ in show)
        weak = sorted({int(k.rsplit("#", 1)[1]) for k in entry["weak"]})
        result[address] = {"show": [k for k, _ in show], "refs": sorted({n for _, n in strong}), "weak": weak}

    fetch_status(cache, wanted)
    for r in result.values():
        r["show"] = [{"repo": repo, "number": n, **{k: v for k, v in cache["prs"].get(f"{repo}#{n}", {}).items() if k != "at"}}
                     for repo, n in r["show"]]
    keep = {f"{repo}#{n}" for repo, n in wanted}
    cache["prs"] = {k: v for k, v in cache["prs"].items() if k in keep or v.get("state") in ("MERGED", "CLOSED")}
    save_cache(cache, raw)
    prs = {k: v for k, v in result.items() if v["show"] or v["refs"] or v["weak"]}
    text = json.dumps(search, separators=(",", ":"), sort_keys=True)
    write_if_changed(INDEX, text)
    version = hashlib.sha1(text.encode()).hexdigest()[:12]
    titles = {a: s["title"] for a, s in search.items() if s["title"]}
    json.dump({"prs": prs, "index": {"version": version, "path": INDEX, "titles": titles}}, sys.stdout, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
