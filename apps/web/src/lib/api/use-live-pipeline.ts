"use client";

import { useQueryClient } from "@tanstack/react-query";
import * as React from "react";

import { apiFetch, ApiError } from "@/lib/api/client";
import { queryKeys } from "@/lib/api/hooks";
import {
  initialLiveRunState,
  liveRunReducer,
  streamPipelineRun,
  type PipelineEvent,
} from "@/lib/api/pipeline-stream";
import type { AgentRun, PipelineRunResponse, PipelineRunStarted } from "@/lib/api/types";


export type LiveRunOutcome = {
  status: "done" | "failed";
  message: string | null;
  errorCount: number;
  traceId?: string | null;
  transport: "stream" | "polling" | "sync";
};

const MAX_STREAM_ATTEMPTS = 3;
const POLL_INTERVAL_MS = 2000;
const POLL_TIMEOUT_MS = 5 * 60_000;

const sleep = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        reject(new DOMException("Aborted", "AbortError"));
      },
      { once: true },
    );
  });

/**
 * Start a pipeline run and follow it live.
 *
 * 1. POST /pipeline/runs returns a run id at once.
 * 2. The SSE stream drives the strip; on a dropped connection it reconnects
 *    with Last-Event-ID (the API replays missed events).
 * 3. If streaming keeps failing, poll GET /pipeline/runs/{id}.
 * 4. Against an older API without /pipeline/runs, fall back to the
 *    synchronous POST /pipeline/run and the static strip.
 */
export function useLivePipelineRun(onFinished?: (outcome: LiveRunOutcome) => void) {
  const client = useQueryClient();
  const [state, dispatch] = React.useReducer(liveRunReducer, undefined, initialLiveRunState);
  const abortRef = React.useRef<AbortController | null>(null);
  const finishedRef = React.useRef(onFinished);

  React.useEffect(() => {
    finishedRef.current = onFinished;
  }, [onFinished]);
  React.useEffect(() => () => abortRef.current?.abort(), []);

  const invalidate = React.useCallback(() => {
    for (const key of [
      queryKeys.dashboard,
      ["risks"],
      ["approvals"],
      queryKeys.pipelineRuns,
      ["audit"],
      queryKeys.auditVerify,
      queryKeys.graph,
    ]) {
      void client.invalidateQueries({ queryKey: key });
    }
  }, [client]);

  const follow = React.useCallback(
    async (runId: string, signal: AbortSignal): Promise<LiveRunOutcome> => {
      let lastEventId: string | null = null;
      let doneEvent: PipelineEvent | null = null;
      for (let attempt = 0; attempt < MAX_STREAM_ATTEMPTS; attempt += 1) {
        try {
          const result = await streamPipelineRun(runId, {
            signal,
            lastEventId,
            onEvent: (event) => {
              if (event.type === "done") doneEvent = event;
              dispatch({ kind: "event", event });
            },
          });
          lastEventId = result.lastEventId;
          const final = doneEvent as PipelineEvent | null;
          if (result.ended === "done" && final) {
            return {
              status: final.status === "failed" ? "failed" : "done",
              message: typeof final.message === "string" ? final.message : null,
              errorCount: typeof final.error_count === "number" ? final.error_count : 0,
              traceId: typeof final.trace_id === "string" ? final.trace_id : null,
              transport: "stream",
            };
          }
          // "unavailable" or an early close: no live history here.
          break;
        } catch (error) {
          if (signal.aborted) throw error;
          if (error instanceof ApiError && error.status >= 400 && error.status < 500) break;
          await sleep(1000 * (attempt + 1), signal);
        }
      }

      dispatch({ kind: "polling" });
      const deadline = Date.now() + POLL_TIMEOUT_MS;
      while (Date.now() < deadline) {
        const run = await apiFetch<AgentRun>(`/api/v1/pipeline/runs/${runId}`, { signal });
        if (run.status !== "running" && run.status !== "queued") {
          const output = (run.output ?? {}) as Record<string, unknown>;
          const failed = run.status === "failed";
          const message =
            typeof output.message === "string" ? output.message : (run.error ?? null);
          const counts = (output.counts ?? {}) as Record<string, number>;
          dispatch({
            kind: "finished",
            status: failed ? "failed" : "done",
            message,
            counts,
            mode: typeof output.mode === "string" ? output.mode : null,
          });
          const errors = Array.isArray(output.errors) ? output.errors.length : 0;
          return {
            status: failed ? "failed" : "done",
            message,
            errorCount: errors + (failed ? 1 : 0),
            traceId: run.trace_id,
            transport: "polling",
          };
        }
        await sleep(POLL_INTERVAL_MS, signal);
      }
      throw new ApiError(0, "Timed out waiting for the pipeline run.");
    },
    [],
  );

  const start = React.useCallback(
    async (mode: "mock" | "live") => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      dispatch({ kind: "start" });

      let runId: string;
      try {
        const started = await apiFetch<PipelineRunStarted>("/api/v1/pipeline/runs", {
          method: "POST",
          body: { mode, source_ids: null },
          signal: controller.signal,
        });
        runId = started.run.id;
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          const detail = (error.detail as { detail?: { run_id?: string } } | null)?.detail;
          if (!detail?.run_id) throw error;
          runId = detail.run_id; // attach to the run already in progress
        } else if (error instanceof ApiError && (error.status === 404 || error.status === 405)) {
          // Older API: synchronous run, static strip.
          try {
            const result = await apiFetch<PipelineRunResponse>("/api/v1/pipeline/run", {
              method: "POST",
              body: { mode, source_ids: null },
              signal: controller.signal,
            });
            dispatch({ kind: "reset" });
            invalidate();
            const outcome: LiveRunOutcome = {
              status: "done",
              message: result.message,
              errorCount: result.errors.length,
              traceId: result.run.trace_id,
              transport: "sync",
            };
            finishedRef.current?.(outcome);
            return outcome;
          } catch (syncError) {
            dispatch({ kind: "reset" });
            throw syncError;
          }
        } else {
          dispatch({ kind: "reset" });
          throw error;
        }
      }

      dispatch({ kind: "started", runId });
      try {
        const outcome = await follow(runId, controller.signal);
        invalidate();
        finishedRef.current?.(outcome);
        return outcome;
      } catch (error) {
        if (controller.signal.aborted) return null;
        dispatch({ kind: "finished", status: "failed", message: null });
        invalidate();
        throw error;
      }
    },
    [follow, invalidate],
  );

  const running =
    state.status === "starting" || state.status === "streaming" || state.status === "polling";

  return { state, start, running, reset: () => dispatch({ kind: "reset" }) };
}
