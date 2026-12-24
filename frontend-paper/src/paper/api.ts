import { getBase } from "../api/client";
import type { Library, Method, Task } from "./model";

export type History = Library & { template: Method; codex: boolean };
export type AssistantMessage = {
  id: string;
  role: "user" | "assistant";
  text: string;
  run_id?: string;
  citations?: { id: string; kind: string; path?: string; file?: string; page?: number }[];
};
export async function request<T>(path: string, body?: object, remove = false): Promise<T> {
  const multipart = body instanceof FormData;
  const res = await fetch((await getBase()) + path, {
    method: remove ? "DELETE" : body ? "POST" : "GET",
    headers: {
      "X-OpenPyTEA": "paper",
      ...(multipart || !body ? {} : { "Content-Type": "application/json" }),
    },
    body: multipart ? body : JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok || !data)
    throw Error(
      typeof data?.detail === "string"
        ? data.detail
        : JSON.stringify(data?.detail ?? "Paper API · " + res.status),
    );
  return data;
}
export function action<T = Task>(task: Task, op: string, data: object = {}) {
  return request<T>("/paper-projects/" + task.id + "/actions", { op, rev: task.rev, ...data });
}

export type RegionalBatchRequest = {
  paper_task_id: string;
  version_id: string;
  years: number[];
  samples?: number;
  acknowledge_uniform?: boolean;
};
export type RegionalPreflight = {
  paper: string;
  years: number[];
  ready: boolean;
  errors: string[];
  region_counts: Record<string, number>;
  variation?: {
    year: number; level: "none" | "limited" | "full"; groups: number; regions: number;
    routes: {route: string; groups: number}[];
  }[];
  economic_mapping?: {
    fixed?: number;
    mapped: number;
    api_suggested: number;
    paper_fallback: number;
    paper_migration: number;
    total: number;
    quote_available: number;
    quote_total: number;
    quote_missing: number;
    quote_coverage: number | null;
    modeled_quote_available: number;
    modeled_quote_total: number;
    modeled_quote_coverage: number | null;
    items: {
      route: string;
      route_name: string;
      key: string;
      unit?: string;
      commodity?: string | null;
      status: "fixed" | "mapped" | "api_suggested" | "paper_fallback" | "paper_migration";
      method: string;
      confidence?: number | null;
      quote_available: number;
      quote_total: number;
      quote_missing_regions: string[];
      distinct_by_year?: Record<string, number>;
      reason: string;
    }[];
  };
  profile: { name?: string; notes?: string[]; grade?: string; ready?: boolean; routes?: unknown[]; gaps?: unknown[] };
};
export type RegionalBatchJob = {
  id: string;
  paper: string;
  years: number[];
  samples?: number;
  year?: number;
  done: number;
  total: number;
  status: "running" | "complete" | "failed";
  message: string;
  results: Record<string, { run: string; analysis_id: string }>;
};
export async function regionalPreflight(body: RegionalBatchRequest) {
  return request<RegionalPreflight>("/regional-tea/batches/preflight", body);
}
export async function startRegionalBatch(body: RegionalBatchRequest) {
  return request<{ id: string; paper: string; years: number[]; total: number }>(
    "/regional-tea/batches",
    body,
  );
}
export async function getRegionalBatch(id: string) {
  return request<RegionalBatchJob>("/regional-tea/jobs/" + id);
}

export function getAssistantMessages(id: string) {
  return request<{ messages: AssistantMessage[] }>("/paper-projects/" + id + "/assistant/messages");
}

export function askAssistant(id: string, text: string, language: "zh-CN" | "en") {
  return request<{ messages: AssistantMessage[]; assistant: AssistantMessage }>(
    "/paper-projects/" + id + "/assistant/messages", { text, language },
  );
}

export function watch(id: string, update: (t: Task) => void, fail: (s: string) => void) {
  let closed = false,
    events: EventSource | undefined,
    timer: number | undefined;
  const path = "/paper-projects/" + id;
  function receive(t: Task) {
    if (closed) return;
    update(t);
    if (t.status !== "running") events?.close();
  }
  async function poll() {
    if (closed) return;
    try {
      const task = await request<Task>(path);
      receive(task);
      if (task.status !== "running") return;
    } catch {
      if (!closed) fail("Connection lost. Retrying…");
    }
    if (!closed) timer = window.setTimeout(poll, 2500);
  }
  getBase()
    .then((base) => {
      if (closed) return;
      if (typeof EventSource === "undefined") return poll();
      events = new EventSource(base + path + "/events");
      events.onmessage = (e) => receive(JSON.parse(e.data));
      events.onerror = () => {
        events?.close();
        void poll();
      };
    })
    .catch(() => void poll());
  return () => {
    closed = true;
    events?.close();
    window.clearTimeout(timer);
  };
}
