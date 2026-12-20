import { describe, expect, it } from "vitest";

import {
  createSseParser,
  followPipelineStream,
  initialLiveRunState,
  liveRunReducer,
  streamPipelineRun,
  toPipelineEvent,
  type LiveRunState,
  type PipelineEvent,
} from "./pipeline-stream";

const frame = (seq: number, type: string, data: Record<string, unknown> = {}) =>
  `id: ${seq}\nevent: ${type}\ndata: ${JSON.stringify({ run_id: "run-1", seq, type, ...data })}\n\n`;

describe("createSseParser", () => {
  it("parses id, event and data fields and skips heartbeats", () => {
    const parser = createSseParser();
    const messages = parser.push(`retry: 3000\n\n: keep-alive\n\n${frame(1, "node_started", { node: "ingest" })}`);
    expect(messages).toHaveLength(1);
    expect(messages[0]).toMatchObject({ id: "1", event: "node_started" });
    expect(JSON.parse(messages[0].data).node).toBe("ingest");
    expect(parser.heartbeats).toBe(1);
    expect(parser.retryMs).toBe(3000);
    expect(parser.lastEventId).toBe("1");
  });

  it("reassembles events split across arbitrary chunk boundaries", () => {
    const text = frame(1, "node_started", { node: "triage" }) + frame(2, "node_finished", { node: "triage", set_aside: 2 });
    for (let cut = 1; cut < text.length; cut += 7) {
      const parser = createSseParser();
      const out = [...parser.push(text.slice(0, cut)), ...parser.push(text.slice(cut))];
      expect(out.map((message) => message.id)).toEqual(["1", "2"]);
    }
  });

  it("accepts CRLF and CR line endings, including a CRLF split between chunks", () => {
    const parser = createSseParser();
    const first = parser.push("id: 5\r\nevent: done\r\ndata: {\"seq\":5}\r");
    const second = parser.push("\n\r\n");
    expect([...first, ...second]).toEqual([{ id: "5", event: "done", data: '{"seq":5}' }]);

    const cr = createSseParser();
    expect(cr.push("data: a\rdata: b\r\r")).toEqual([{ id: null, event: "message", data: "a\nb" }]);
  });

  it("ignores events without data and unknown fields", () => {
    const parser = createSseParser();
    expect(parser.push("event: ping\n\nfoo: bar\n\n")).toEqual([]);
  });

  it("toPipelineEvent tolerates non-JSON data", () => {
    expect(toPipelineEvent({ id: "1", event: "x", data: "not json" })).toBeNull();
    expect(toPipelineEvent({ id: "1", event: "done", data: '{"seq":1}' })?.type).toBe("done");
  });
});

describe("liveRunReducer", () => {
  const run = (events: PipelineEvent[], start: LiveRunState = initialLiveRunState()) =>
    events.reduce((state, event) => liveRunReducer(state, { kind: "event", event }), start);
  const ev = (seq: number, type: string, data: Record<string, unknown> = {}): PipelineEvent => ({
    run_id: "run-1",
    seq,
    type,
    ...data,
  });

  it("animates the active node and records counts", () => {
    let state = liveRunReducer(initialLiveRunState(), { kind: "start" });
    state = liveRunReducer(state, { kind: "started", runId: "run-1" });
    state = run([ev(1, "run_started", { mode: "mock" }), ev(2, "node_started", { node: "triage" })], state);
    expect(state.activeNode).toBe("triage");
    expect(state.nodes.triage.status).toBe("active");
    state = run([ev(3, "node_finished", { node: "triage", screened: 4, set_aside: 2, duration_ms: 12 })], state);
    expect(state.activeNode).toBeNull();
    expect(state.nodes.triage).toMatchObject({ status: "done", durationMs: 12 });
    expect(state.nodes.triage.data).toMatchObject({ screened: 4, set_aside: 2 });
    expect(state.setAside).toBe(2);
    expect(state.mode).toBe("mock");
  });

  it("ignores replayed or duplicate events and events from other runs", () => {
    const base = liveRunReducer(initialLiveRunState(), { kind: "started", runId: "run-1" });
    const state = run([ev(1, "node_started", { node: "ingest" }), ev(2, "node_finished", { node: "ingest", signals: 3 })], base);
    const replayed = run([ev(1, "node_started", { node: "ingest" })], state);
    expect(replayed).toBe(state);
    const foreign = liveRunReducer(state, {
      kind: "event",
      event: { run_id: "other", seq: 9, type: "node_started", node: "map" },
    });
    expect(foreign).toBe(state);
  });

  it("finishes on done, marks unvisited repair as skipped and keeps the message", () => {
    const base = liveRunReducer(initialLiveRunState(), { kind: "started", runId: "run-1" });
    const state = run(
      [
        ev(1, "node_started", { node: "verify" }),
        ev(2, "node_finished", { node: "verify", statuses: { verified: 1 }, errors_added: 1 }),
        ev(3, "done", { status: "completed", message: "Created 1 cited risk(s).", counts: { risks: 1 }, error_count: 1 }),
      ],
      base,
    );
    expect(state.status).toBe("done");
    expect(state.nodes.repair.status).toBe("skipped");
    expect(state.message).toBe("Created 1 cited risk(s).");
    expect(state.counts).toEqual({ risks: 1 });
    expect(state.errorCount).toBe(1);
  });

  it("marks a failed node and a failed run", () => {
    const base = liveRunReducer(initialLiveRunState(), { kind: "started", runId: "run-1" });
    const state = run(
      [ev(1, "node_started", { node: "extract" }), ev(2, "node_failed", { node: "extract" }), ev(3, "done", { status: "failed" })],
      base,
    );
    expect(state.nodes.extract.status).toBe("failed");
    expect(state.status).toBe("failed");
  });
});

describe("streamPipelineRun", () => {
  const streamOf = (chunks: string[]) =>
    new ReadableStream<Uint8Array>({
      start(controller) {
        const encoder = new TextEncoder();
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
        controller.close();
      },
    });

  it("reads the stream with a bearer-capable fetch and stops at done", async () => {
    const seen: string[] = [];
    let headers: Headers | undefined;
    const fetchImpl = (async (_url: string, init?: RequestInit) => {
      headers = new Headers(init?.headers);
      return new Response(
        streamOf([`: keep-alive\n\n${frame(4, "node_finished", { node: "map" })}`, frame(5, "done", { status: "completed" })]),
        { status: 200, headers: { "content-type": "text/event-stream" } },
      );
    }) as typeof fetch;

    const result = await streamPipelineRun("run-1", {
      lastEventId: "3",
      fetchImpl,
      onEvent: (event) => seen.push(event.type),
    });
    expect(result).toEqual({ ended: "done", lastEventId: "5" });
    expect(seen).toEqual(["node_finished", "done"]);
    expect(headers?.get("Last-Event-ID")).toBe("3");
    expect(headers?.get("Accept")).toBe("text/event-stream");
  });

  it("throws an ApiError on HTTP failure so the caller can fall back", async () => {
    const fetchImpl = (async () => new Response("nope", { status: 403 })) as unknown as typeof fetch;
    await expect(streamPipelineRun("run-1", { fetchImpl, onEvent: () => undefined })).rejects.toMatchObject({
      status: 403,
    });
  });

  it("reports an early close without done", async () => {
    const fetchImpl = (async () =>
      new Response(streamOf([frame(1, "node_started", { node: "ingest" })]), { status: 200 })) as unknown as typeof fetch;
    const result = await streamPipelineRun("run-1", { fetchImpl, onEvent: () => undefined });
    expect(result.ended).toBe("closed");
    expect(result.lastEventId).toBe("1");
  });
});

describe("followPipelineStream", () => {
  const encoder = new TextEncoder();

  it("reconnects with the last seen event id after a dropped connection", async () => {
    const sent: (string | null)[] = [];
    let call = 0;
    const fetchImpl = (async (_url: string, init?: RequestInit) => {
      sent.push(new Headers(init?.headers).get("Last-Event-ID"));
      call += 1;
      if (call === 1) {
        // Two events arrive, then the connection drops before `done`.
        const body = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(encoder.encode(frame(1, "node_started", { node: "ingest" })));
            controller.enqueue(encoder.encode(frame(2, "node_finished", { node: "ingest" })));
          },
          pull(controller) {
            controller.error(new TypeError("network error"));
          },
        });
        return new Response(body, { status: 200 });
      }
      return new Response(frame(3, "done", { status: "completed" }), { status: 200 });
    }) as typeof fetch;

    const seen: number[] = [];
    const done = await followPipelineStream("run-1", {
      fetchImpl,
      onEvent: (event) => seen.push(event.seq),
    });
    expect(sent).toEqual([null, "2"]);
    expect(seen).toEqual([1, 2, 3]);
    expect(done?.type).toBe("done");
  });

  it("gives up on a 4xx so the caller can poll", async () => {
    let calls = 0;
    const fetchImpl = (async () => {
      calls += 1;
      return new Response("nope", { status: 404 });
    }) as unknown as typeof fetch;
    expect(await followPipelineStream("run-1", { fetchImpl, onEvent: () => undefined })).toBeNull();
    expect(calls).toBe(1);
  });
});
