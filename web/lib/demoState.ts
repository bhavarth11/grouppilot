// Keeps one demo's state together on a serverless host.
//
// On Vercel the API runs as stateless function instances, each with its own in-memory TBO mock and SQLite file.
// Each browser gets its own lineage of versions, "<session>.<n>", where n = 0 is the freshly seeded demo. Every
// request carries the version this browser last saw (x-gp-state), and every write names the version it will
// create (x-gp-next), which the instance saves when the write finishes. An instance holding anything else loads
// that snapshot before answering, so two visitors never share state. Locally (one API process) this is off.

const ON = process.env.NEXT_PUBLIC_STATE_SYNC === "1";
const KEY = "gp-state-v2";

type Lineage = { session: string; n: number };

function read(): Lineage {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "null");
    if (v && typeof v.session === "string" && typeof v.n === "number") return v;
  } catch {
    /* fall through */
  }
  return fresh();
}

/** A new lineage at the seeded demo. Never reuses a session, so old snapshots can't be mistaken for new ones. */
function fresh(): Lineage {
  const rand = crypto?.randomUUID?.().replace(/-/g, "") ?? Math.random().toString(36).slice(2) + Date.now().toString(36);
  const v = { session: rand.slice(0, 16), n: 0 };
  write(v);
  return v;
}

function write(v: Lineage) {
  try {
    localStorage.setItem(KEY, JSON.stringify(v));
  } catch {
    /* private mode: state lives for this page only */
  }
}

const id = (v: Lineage) => `${v.session}.${v.n}`;

/** Headers for a request, plus a callback to run once its response has fully arrived. */
export function stateHeaders(method: string, path: string): { headers: Record<string, string>; done: (r: Response) => void } {
  if (!ON || typeof window === "undefined") return { headers: {}, done: () => {} };
  const writes = !["GET", "HEAD", "OPTIONS"].includes(method.toUpperCase());
  if (writes && path.startsWith("/demo/reset")) {
    // The reset re-seeds whichever instance takes it; the new lineage starts from the seed everywhere else.
    return { headers: {}, done: () => void fresh() };
  }
  const cur = read();
  const next = { session: cur.session, n: cur.n + 1 };
  const headers: Record<string, string> = { "x-gp-state": id(cur) };
  if (writes) headers["x-gp-next"] = id(next);
  return {
    headers,
    done: (r: Response) => {
      if (r.headers.get("x-gp-lost") === "1") {
        // Our snapshot is gone (it should never be): start again from the seeded demo, and show it.
        fresh();
        window.location.reload();
        return;
      }
      if (writes) {
        const now = read();
        if (now.session === next.session && now.n < next.n) write(next);
      }
    },
  };
}
