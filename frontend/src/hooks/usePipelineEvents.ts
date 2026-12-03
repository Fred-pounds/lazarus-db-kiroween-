import { useEffect, useReducer, useRef } from "react";
import type { PipelineEvent, PipelineStage } from "../api/types";
import { TERMINAL_STAGES } from "../api/types";
import { parseTs } from "../lib";

export type StageStatus = "pending" | "running" | "complete" | "skipped" | "failed";

export interface StageView {
  status: StageStatus;
  startedAt?: number;
  endedAt?: number;      // timestamp of the completing event, or of the next stage start
  lastEventAt?: number;  // timestamp of the latest event seen for this stage (incl. heartbeats)
  message?: string;
  progress?: PipelineEvent["progress"];
  error?: PipelineEvent["error"];
}

export interface EventsState {
  events: PipelineEvent[];             // heartbeats excluded
  stages: Partial<Record<PipelineStage, StageView>>;
  current: PipelineStage | null;
  terminal: PipelineStage | null;
  connection: "idle" | "connecting" | "open" | "reconnecting" | "closed" | "gave_up";
  lastEventAt?: number;
}

const initial: EventsState = { events: [], stages: {}, current: null, terminal: null, connection: "idle" };

type Action = { type: "event"; event: PipelineEvent } | { type: "conn"; value: EventsState["connection"] } | { type: "reset" };

function reduce(state: EventsState, action: Action): EventsState {
  if (action.type === "reset") return initial;
  if (action.type === "conn") return { ...state, connection: action.value };
  const e = action.event;
  const ts = parseTs(e.timestamp);
  const stages = { ...state.stages };
  const prev: StageView = stages[e.stage] ?? { status: "pending" };
  let next: StageView = { ...prev, lastEventAt: ts };
  let current = state.current;

  if (e.event_type === "STAGE_START") {
    // A new stage starting means the stage that was running before it has finished.
    if (current && current !== e.stage && stages[current]?.status === "running") {
      stages[current] = { ...stages[current]!, status: "complete", endedAt: ts };
    }
    next = { ...next, status: "running", startedAt: prev.startedAt ?? ts, message: e.message };
    current = e.stage;
  } else if (e.event_type === "PROGRESS") {
    next = { ...next, status: prev.status === "pending" ? "running" : prev.status, startedAt: prev.startedAt ?? ts,
      message: e.message, progress: e.progress ?? prev.progress };
  } else if (e.event_type === "STAGE_COMPLETE") {
    next = { ...next, status: "complete", endedAt: ts, message: e.message, startedAt: prev.startedAt ?? ts };
  } else if (e.event_type === "STAGE_FAILED") {
    next = { ...next, status: "failed", endedAt: ts, message: e.message, error: e.error, startedAt: prev.startedAt ?? ts };
  }
  stages[e.stage] = next;

  const isTerminalStage = TERMINAL_STAGES.includes(e.stage);
  const terminal = isTerminalStage && e.event_type !== "HEARTBEAT" && e.event_type !== "STAGE_START"
    ? e.stage : state.terminal;
  return {
    ...state,
    stages,
    current,
    terminal,
    lastEventAt: ts,
    events: e.event_type === "HEARTBEAT" ? state.events : [...state.events, e],
  };
}

const BACKOFF_S = [1, 2, 4];
const MAX_TRIES = 10;

/** Subscribe to GET /jobs/:id/events. `onTerminal` fires once when a terminal-stage event arrives. */
export function usePipelineEvents(jobId: string | undefined, onTerminal?: () => void): EventsState {
  const [state, dispatch] = useReducer(reduce, initial);
  const cb = useRef(onTerminal);
  cb.current = onTerminal;

  useEffect(() => {
    if (!jobId) return;
    dispatch({ type: "reset" });
    let es: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let tries = 0;
    let done = false;

    const connect = () => {
      dispatch({ type: "conn", value: tries === 0 ? "connecting" : "reconnecting" });
      es = new EventSource(`/jobs/${encodeURIComponent(jobId)}/events`);
      es.onopen = () => { tries = 0; dispatch({ type: "conn", value: "open" }); };
      es.onmessage = (m: MessageEvent<string>) => {
        let evt: PipelineEvent;
        try { evt = JSON.parse(m.data) as PipelineEvent; } catch { return; }
        dispatch({ type: "event", event: evt });
        if (evt.event_type !== "HEARTBEAT" && evt.event_type !== "STAGE_START" && TERMINAL_STAGES.includes(evt.stage)) {
          done = true;
          es?.close();
          dispatch({ type: "conn", value: "closed" });
          cb.current?.();
        }
      };
      es.onerror = () => {
        es?.close();
        if (done) return;
        if (tries >= MAX_TRIES) { dispatch({ type: "conn", value: "gave_up" }); return; }
        const delay = BACKOFF_S[Math.min(tries, BACKOFF_S.length - 1)] * 1000;
        tries += 1;
        dispatch({ type: "conn", value: "reconnecting" });
        timer = setTimeout(connect, delay);
      };
    };
    connect();
    return () => { done = true; es?.close(); if (timer) clearTimeout(timer); };
  }, [jobId]);

  return state;
}
