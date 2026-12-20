/**
 * Live pipeline progress over Server-Sent Events.
 *
 * EventSource cannot send an Authorization header, so the stream is read with
 * fetch() and a ReadableStream reader, and parsed here. The parser follows the
 * WHATWG event-stream rules that the API uses: `id:`, `event:`, `data:` and
 * `retry:` fields, comment lines starting with `:` (heartbeats), and a blank
 * line ending each event. CRLF, CR and LF line endings are all accepted, and a
 * chunk may end anywhere, even inside a field.
 */

import { API_URL, ApiError } from "./client";
import { getApiToken } from "./token";

export type SseMessage = {
  id: string | null;
  event: string;
  data: string;
};

export type SseParser = {
  /** Feed a decoded text chunk; returns the events it completed. */
  push: (chunk: string) => SseMessage[];
  /** Comment lines seen so far (heartbeats). */
  readonly heartbeats: number;
  /** Server-requested reconnection delay, if any. */
  readonly retryMs: number | null;
  /** The last event id seen, for Last-Event-ID on reconnect. */
  readonly lastEventId: string | null;
};

export function createSseParser(): SseParser {
  let buffer = "";
  let data: string[] = [];
  let eventType = "";
  let id: string | null = null;
  let lastEventId: string | null = null;
  let heartbeats = 0;
  let retryMs: number | null = null;
  let pendingCR = false;

  const dispatch = (out: SseMessage[]) => {
    if (data.length > 0) {
      if (id !== null) lastEventId = id;
      out.push({ id, event: eventType || "message", data: data.join("\n") });
    }
    data = [];
    eventType = "";
    id = null;
  };

  const processLine = (line: string, out: SseMessage[]) => {
    if (line === "") {
      dispatch(out);
      return;
    }
    if (line.startsWith(":")) {
      heartbeats += 1;
      return;
    }
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    switch (field) {
      case "data":
        data.push(value);
        break;
      case "event":
        eventType = value;
        break;
      case "id":
        if (!value.includes("\0")) id = value;
        break;
      case "retry":
        if (/^\d+$/.test(value)) retryMs = Number(value);
        break;
      default:
        break;
    }
  };

  return {
    push(chunk: string) {
      const out: SseMessage[] = [];
      let text = chunk;
      // A CR at the end of the previous chunk may be half of a CRLF pair.
      if (pendingCR && text.startsWith("\n")) text = text.slice(1);
      pendingCR = false;
      buffer += text;
      let start = 0;
      for (let index = 0; index < buffer.length; index += 1) {
        const char = buffer[index];
        if (char !== "\n" && char !== "\r") continue;
        processLine(buffer.slice(start, index), out);
        if (char === "\r") {
          if (index + 1 < buffer.length) {
            if (buffer[index + 1] === "\n") index += 1;
          } else {
            pendingCR = true;
          }
        }
        start = index + 1;
      }
      buffer = buffer.slice(start);
      return out;
    },
    get heartbeats() {
      return heartbeats;
    },
    get retryMs() {
      return retryMs;
    },
    get lastEventId() {
      return lastEventId;
    },
  };
}

// ---------------------------------------------------------------------------
// Pipeline events and the strip state they drive
// ---------------------------------------------------------------------------

export const PIPELINE_NODES = [
  "ingest",
  "triage",
  "extract",
  "map",
  "score",
  "remediate",
  "verify",
  "repair",
  "persist",
] as const;

export type PipelineNode = (typeof PIPELINE_NODES)[number];

export type PipelineEvent = {
  type: string;
  run_id: string;
  seq: number;
  ts?: string;
  node?: string;
  [key: string]: unknown;
};

export type NodeStatus = "pending" | "active" | "done" | "failed" | "skipped";

export type NodeProgress = {
  status: NodeStatus;
  durationMs?: number;
  attempts: number;
  data: Record<string, unknown>;
};

export type LiveRunStatus = "idle" | "starting" | "streaming" | "polling" | "done" | "failed";

export type LiveRunState = {
  runId: string | null;
  status: LiveRunStatus;
  activeNode: PipelineNode | null;
  nodes: Record<PipelineNode, NodeProgress>;
  lastSeq: number;
  mode: string | null;
  message: string | null;
  counts: Record<string, number>;
  errorCount: number;
  setAside: number | null;
};

function emptyNodes(): Record<PipelineNode, NodeProgress> {
  return Object.fromEntries(
    PIPELINE_NODES.map((node) => [node, { status: "pending", attempts: 0, data: {} }]),
  ) as Record<PipelineNode, NodeProgress>;
}

export function initialLiveRunState(): LiveRunState {
  return {
    runId: null,
    status: "idle",
    activeNode: null,
    nodes: emptyNodes(),
    lastSeq: 0,
    mode: null,
    message: null,
    counts: {},
    errorCount: 0,
    setAside: null,
  };
}

function isNode(value: unknown): value is PipelineNode {
  return typeof value === "string" && (PIPELINE_NODES as readonly string[]).includes(value);
}

function numberRecord(value: unknown): Record<string, number> {
  if (!value || typeof value !== "object") return {};
  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>).filter(
      (entry): entry is [string, number] => typeof entry[1] === "number",
    ),
  );
}

export type LiveRunAction =
  | { kind: "start" }
  | { kind: "started"; runId: string }
  | { kind: "event"; event: PipelineEvent }
  | { kind: "polling" }
  | { kind: "finished"; status: "done" | "failed"; message?: string | null; counts?: Record<string, number>; mode?: string | null }
  | { kind: "reset" };

/** Pure reducer: replayed or duplicate events (seq <= lastSeq) are ignored. */
export function liveRunReducer(state: LiveRunState, action: LiveRunAction): LiveRunState {
  switch (action.kind) {
    case "reset":
      return initialLiveRunState();
    case "start":
      return { ...initialLiveRunState(), status: "starting" };
    case "started":
      return { ...state, runId: action.runId, status: "streaming" };
    case "polling":
      return state.status === "done" || state.status === "failed"
        ? state
        : { ...state, status: "polling" };
    case "finished":
      return {
        ...state,
        status: action.status,
        activeNode: null,
        message: action.message ?? state.message,
        counts: action.counts ?? state.counts,
        mode: action.mode ?? state.mode,
        nodes: settleNodes(state.nodes, action.status),
      };
    case "event":
      return applyEvent(state, action.event);
    default:
      return state;
  }
}

function settleNodes(
  nodes: Record<PipelineNode, NodeProgress>,
  status: "done" | "failed",
): Record<PipelineNode, NodeProgress> {
  const next = { ...nodes };
  for (const node of PIPELINE_NODES) {
    const current = next[node];
    if (current.status === "active") {
      next[node] = { ...current, status: status === "done" ? "done" : "failed" };
    } else if (current.status === "pending" && status === "done") {
      // The repair node only runs when verification leaves a risk unresolved.
      next[node] = { ...current, status: "skipped" };
    }
  }
  return next;
}

function applyEvent(state: LiveRunState, event: PipelineEvent): LiveRunState {
  if (typeof event.seq === "number" && event.seq > 0 && event.seq <= state.lastSeq) {
    return state;
  }
  if (state.runId && event.run_id && event.run_id !== state.runId) return state;
  const base: LiveRunState = {
    ...state,
    runId: state.runId ?? event.run_id ?? null,
    lastSeq: typeof event.seq === "number" ? Math.max(state.lastSeq, event.seq) : state.lastSeq,
    status: state.status === "polling" ? "streaming" : state.status,
  };
  const node = isNode(event.node) ? event.node : null;
  switch (event.type) {
    case "run_started":
      return { ...base, mode: typeof event.mode === "string" ? event.mode : base.mode };
    case "node_started": {
      if (!node) return base;
      const current = base.nodes[node];
      return {
        ...base,
        activeNode: node,
        nodes: {
          ...base.nodes,
          [node]: { ...current, status: "active", attempts: current.attempts + 1 },
        },
      };
    }
    case "node_finished": {
      if (!node) return base;
      const envelope = new Set(["type", "run_id", "seq", "ts", "node", "duration_ms"]);
      const rest = Object.fromEntries(
        Object.entries(event).filter(([key]) => !envelope.has(key)),
      ) as Record<string, unknown>;
      const duration_ms = event.duration_ms;
      const errorsAdded = typeof rest.errors_added === "number" ? rest.errors_added : 0;
      return {
        ...base,
        activeNode: base.activeNode === node ? null : base.activeNode,
        errorCount: base.errorCount + errorsAdded,
        setAside:
          node === "triage" && typeof rest.set_aside === "number" ? rest.set_aside : base.setAside,
        nodes: {
          ...base.nodes,
          [node]: {
            ...base.nodes[node],
            status: "done",
            durationMs: typeof duration_ms === "number" ? duration_ms : undefined,
            data: rest,
          },
        },
      };
    }
    case "node_failed": {
      if (!node) return base;
      return {
        ...base,
        activeNode: null,
        errorCount: base.errorCount + 1,
        nodes: { ...base.nodes, [node]: { ...base.nodes[node], status: "failed" } },
      };
    }
    case "error":
      return {
        ...base,
        message: typeof event.message === "string" ? event.message : base.message,
      };
    case "done": {
      const failed = event.status === "failed";
      const finished = liveRunReducer(base, {
        kind: "finished",
        status: failed ? "failed" : "done",
        message: typeof event.message === "string" ? event.message : null,
        counts: numberRecord(event.counts),
        mode: typeof event.mode === "string" ? event.mode : null,
      });
      return {
        ...finished,
        errorCount: typeof event.error_count === "number" ? event.error_count : finished.errorCount,
      };
    }
    default:
      return base;
  }
}

/** Parse an SSE message into a pipeline event, or null if it is not one. */
export function toPipelineEvent(message: SseMessage): PipelineEvent | null {
  try {
    const parsed = JSON.parse(message.data) as unknown;
    if (!parsed || typeof parsed !== "object") return null;
    const event = parsed as PipelineEvent;
    return { ...event, type: event.type ?? message.event };
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// Transport
// ---------------------------------------------------------------------------

export type StreamOptions = {
  signal?: AbortSignal;
  lastEventId?: string | null;
  onEvent: (event: PipelineEvent) => void;
  fetchImpl?: typeof fetch;
};

export type StreamResult = { ended: "done" | "closed"; lastEventId: string | null };

/**
 * Read GET /api/v1/pipeline/runs/{id}/events until the `done` event or the
 * server closes the stream. Throws ApiError for HTTP errors, so the caller
 * can decide to retry with lastEventId or fall back to polling.
 */
export async function streamPipelineRun(
  runId: string,
  { signal, lastEventId, onEvent, fetchImpl = fetch }: StreamOptions,
): Promise<StreamResult> {
  const headers = new Headers({ Accept: "text/event-stream" });
  const token = getApiToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (lastEventId) headers.set("Last-Event-ID", lastEventId);

  const response = await fetchImpl(
    `${API_URL}/api/v1/pipeline/runs/${encodeURIComponent(runId)}/events`,
    { headers, signal, cache: "no-store" },
  );
  if (!response.ok || !response.body) {
    throw new ApiError(response.status, `Event stream failed (${response.status}).`);
  }
  const parser = createSseParser();
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      for (const message of parser.push(value)) {
        const event = toPipelineEvent(message);
        if (!event) continue;
        onEvent(event);
        if (event.type === "done") return { ended: "done", lastEventId: parser.lastEventId };
        if (event.type === "unavailable") {
          return { ended: "closed", lastEventId: parser.lastEventId };
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
  return { ended: "closed", lastEventId: parser.lastEventId ?? lastEventId ?? null };
}

export type ResumeOptions = Omit<StreamOptions, "lastEventId"> & {
  maxAttempts?: number;
  /** Wait between attempts; defaults to no wait (the hook passes an abortable sleep). */
  backoff?: (attempt: number) => Promise<void>;
};

/**
 * Follow a run's event stream, reconnecting with Last-Event-ID after a dropped
 * connection so the API replays only the events that were missed. The id of
 * each SSE frame is the event's `seq`, so it is tracked from every event the
 * caller sees, including events read before the connection failed.
 *
 * Returns the `done` event, or null when the stream is unavailable, closed
 * early, refused (4xx) or kept failing; the caller then falls back to polling.
 */
export async function followPipelineStream(
  runId: string,
  { signal, onEvent, fetchImpl, maxAttempts = 3, backoff }: ResumeOptions,
): Promise<PipelineEvent | null> {
  let lastEventId: string | null = null;
  let doneEvent: PipelineEvent | null = null;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    try {
      const result = await streamPipelineRun(runId, {
        signal,
        lastEventId,
        fetchImpl,
        onEvent: (event) => {
          if (typeof event.seq === "number") lastEventId = String(event.seq);
          if (event.type === "done") doneEvent = event;
          onEvent(event);
        },
      });
      lastEventId = result.lastEventId ?? lastEventId;
      // "unavailable" or an early close: no live history here.
      return result.ended === "done" ? doneEvent : null;
    } catch (error) {
      if (signal?.aborted) throw error;
      if (error instanceof ApiError && error.status >= 400 && error.status < 500) return null;
      if (attempt + 1 < maxAttempts) await backoff?.(attempt);
    }
  }
  return null;
}
