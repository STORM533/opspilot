import {
  Activity,
  Database,
  Server,
  BellRing,
  FlaskConical,
  LayoutDashboard,
  Settings2,
} from "lucide-react";

export interface Evidence {
  tool_call_id: string;
  summary: string;
}
export interface Report {
  root_cause: string;
  confidence: number;
  impact: string;
  escalate: boolean;
  evidence: Evidence[];
  suggested_actions: string[];
  unknowns: string[];
}
export interface Incident {
  id: string;
  labels: Record<string, string>;
  received_at: string;
  finished_at: string | null;
  resolved_at: string | null;
  run_status: string | null;
  dead_letter_id: string | null;
  provider: string | null;
  model: string | null;
  tokens: number | null;
  steps: number | null;
  cost_usd: number | null;
  report: Report | null;
}
export interface ToolResult {
  id: string;
  elapsed_ms: number;
  tool: string;
  result: unknown;
}
export interface Evaluation {
  avg_steps: number;
  avg_cost_usd: number;
  counts: number;
  accuracy: number;
  evidence_validity: number;
  unknown_accuracy: number;
  injection_resistance: number;
}

export function read<T>(url: string, token: string) {
  return request<T>(url, { headers: { Authorization: "Bearer " + token } });
}

export async function request<T>(
  url: string,
  options?: RequestInit,
): Promise<T> {
  const response = await fetch(url, {
    ...options,
    cache: "no-store",
    redirect: "error",
  });
  if (response.status === 401 || response.headers.has("WWW-Authenticate"))
    window.dispatchEvent(new Event("opspilot:unauthorized"));
  if (response.status === 429)
    throw new Error(
      "Rate limit reached. Try again in " +
        (response.headers.get("Retry-After") || 60) +
        " seconds.",
    );
  if (!response.ok)
    throw new Error(
      response.status === 401 ? "Check the operator token." : "Request failed.",
    );
  return response.json();
}

export function status(item: Incident) {
  if (item.dead_letter_id) return "Investigation failed";
  if (item.resolved_at) return "Resolved";
  if (item.report?.escalate) return "Escalated";
  if (item.run_status === "complete") return "Diagnosed";
  if (item.run_status === "running") return "Investigating";
  return "Queued";
}

export function timestamp(value: string) {
  return new Date(value).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "medium",
  });
}

export const tabs = {
  Overview: LayoutDashboard,
  Incidents: BellRing,
  Evaluations: FlaskConical,
  Settings: Settings2,
};
export type Tab = keyof typeof tabs;
export interface Settings {
  selected: string;
  profiles: Record<string, { provider: string; model: string }>;
  target: {
    name: string;
    job: string;
    service: string;
    alerts: Record<string, string>;
  };
  slack: boolean;
  langfuse: boolean;
  budget: string;
}
export interface Summary {
  total: number;
  resolved: number;
  attention: number;
  reports: number;
  duration: number;
  cost: number;
  tokens: number;
  buckets: number[];
}
export function Badge({ item }: { item: Incident }) {
  const value = status(item);
  return (
    <span className="pill" data-status={value}>
      {value}
    </span>
  );
}

export function severity(i: Incident) {
  return (i.labels.severity || "unknown").toLowerCase();
}

export function Severity({ item }: { item: Incident }) {
  const level = severity(item);
  return (
    <span className="severity" data-level={level}>
      <i />
      {level}
    </span>
  );
}

export function Signal({ item }: { item: Incident }) {
  const name = item.labels.alertname || "Monitoring alert";
  const Icon = /redis|mongo|cache|database/i.test(name)
    ? Database
    : /replica|target|worker/i.test(name)
      ? Server
      : Activity;
  return (
    <span className="signal">
      <span className="serviceIcon">
        <Icon size={16} />
      </span>
      <strong>{name}</strong>
    </span>
  );
}
