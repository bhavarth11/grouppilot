// A tiny event bus. Pages announce what just happened ("plan-ready", "executed"); the guided demo listens, and
// sends commands back ("cmd:send", "cmd:approve") that the page carries out with its own handlers.

type Handler = (payload?: unknown) => void;
const handlers = new Map<string, Set<Handler>>();

export function on(event: string, fn: Handler): () => void {
  if (!handlers.has(event)) handlers.set(event, new Set());
  handlers.get(event)!.add(fn);
  return () => handlers.get(event)?.delete(fn);
}

export function emit(event: string, payload?: unknown) {
  handlers.get(event)?.forEach((fn) => fn(payload));
  handlers.get("*")?.forEach((fn) => fn({ event, payload }));
}
