// Keeps one demo's state together on a serverless host.
//
// On Vercel the API runs as stateless function instances, each with its own in-memory TBO mock and SQLite file.
// The browser carries the version of the demo state it last saw (x-gp-state). Any instance that is behind loads
// that snapshot before answering, and every write names the version it will create (x-gp-next), which the
// instance saves when the write finishes. Locally (one API process) this is switched off.

const ON = process.env.NEXT_PUBLIC_STATE_SYNC === "1";
const KEY = "gp-state-v1";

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

function fresh(): Lineage {
  const v = { session: Math.random().toString(36).slice(2, 10), n: 0 };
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

const id = (v: Lineage) => (v.n === 0 ? "base" : `${v.session}.${v.n}`);

/** Headers for a request, plus a callback to run once its response has fully arrived. */
export function stateHeaders(method: string, path: string): { headers: Record<string, string>; done: (r: Response) => void } {
  if (!ON || typeof window === "undefined") return { headers: {}, done: () => {} };
  const cur = read();
  const headers: Record<string, string> = { "x-gp-state": id(cur) };
  const writes = method.toUpperCase() !== "GET" && method.toUpperCase() !== "HEAD";
  const reset = writes && path.startsWith("/demo/reset");
  const next = { session: cur.session, n: cur.n + 1 };
  if (writes && !reset) headers["x-gp-next"] = id(next);
  return {
    headers,
    done: (r: Response) => {
      if (reset) {
        write({ session: cur.session, n: 0 });
        return;
      }
      const server = r.headers.get("x-gp-state");
      if (r.headers.get("x-gp-lost") === "1" && server) {
        // The instance could not find our snapshot: carry on from what it has.
        write(parse(server) ?? { session: cur.session, n: 0 });
        return;
      }
      if (writes) {
        const now = read();
        if (now.session === next.session && now.n < next.n) write(next);
      }
    },
  };
}

function parse(v: string): Lineage | null {
  if (v === "base") return { session: read().session, n: 0 };
  const i = v.lastIndexOf(".");
  if (i < 0) return null;
  const n = Number(v.slice(i + 1));
  return Number.isFinite(n) ? { session: v.slice(0, i), n } : null;
}
