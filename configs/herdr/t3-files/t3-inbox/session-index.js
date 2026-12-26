// What the Inbox search looks through beyond titles: each session's prompts (pr-index's scan.py writes them to a file).
//
// The index is a few hundred KB, so it stays out of shared(): every shared write rewrites shared.json and every read
// copies the value. pr-index publishes only shared("t3.sessionIndex") = { version, path, titles }; this reads the
// file when a search starts and again only when the version moves, off the draw (async), then redraws.
//
// Source of truth: ~/.dotfiles/configs/herdr/t3-files/t3-inbox/session-index.js (apply.py copies it into t3-inbox).

import { shared, readTextFile } from "herdr";

let index = {}, version = null, loading = false;

/** { <address>: { title, lines, words } }, or {} until the first load. */
export const sessionIndex = () => index;

/** Loads the index if it moved since the last load; the view redraws when it's in. Cheap to call on every draw. */
export function loadSessionIndex(cx) {
  const meta = shared("t3.sessionIndex");
  if (!meta?.path || meta.version === version || loading) return;
  loading = true;
  cx.spawn(async (cx) => {
    try {
      const text = await readTextFile(meta.path);
      index = text ? JSON.parse(text) : {};
      version = meta.version;
    } catch {
      version = meta.version; // a bad file waits for the next version, not a retry every draw
    } finally {
      loading = false;
      cx.notify();
    }
  });
}
