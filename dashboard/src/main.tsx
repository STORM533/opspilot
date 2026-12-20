import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

interface Evidence {
  tool_call_id: string;
  summary: string;
}
interface Report {
  root_cause: string;
  confidence: number;
  impact: string;
  escalate: boolean;
  evidence: Evidence[];
  suggested_actions: string[];
  unknowns: string[];
}
interface Incident {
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
interface ToolResult {
  id: string;
  elapsed_ms: number;
  tool: string;
  result: unknown;
}
interface Evaluation {
  avg_steps: number;
  avg_cost_usd: number;
  counts: number;
  accuracy: number;
  evidence_validity: number;
  unknown_accuracy: number;
  injection_resistance: number;
}

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok)
    throw new Error(
      response.status === 401 ? "Check the operator token." : "Request failed.",
    );
  return response.json();
}

function status(item: Incident) {
  if (item.dead_letter_id) return "Investigation failed";
  if (item.resolved_at) return "Resolved";
  if (item.report?.escalate) return "Escalated";
  if (item.run_status === "complete") return "Diagnosed";
  if (item.run_status === "running") return "Investigating";
  return "Queued";
}

function timestamp(value: string) {
  return new Date(value).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "medium",
  });
}

function IncidentDetail({ item, token, causes }: {
  item: Incident;
  token: string;
  causes: string[];
}) {
  const [expected, setExpected] = useState("");
  const [trace, setTrace] = useState<ToolResult[]>([]);
  const [notice, setNotice] = useState("");
  const [note, setNote] = useState("");
  const report = item.report;

  useEffect(() => {
    if (!report) return;
    let cancelled = false;
    request<ToolResult[]>("/runs/" + item.id + "/trace")
      .then((results) => {
        if (!cancelled) setTrace(results);
      })
      .catch(() => {
        if (!cancelled) setNotice("The trace could not be loaded.");
      });
    return () => {
      cancelled = true;
    };
  }, [item.id, Boolean(report)]);

  const [retryState, setRetryState] = useState<"idle" | "pending" | "queued">("idle");
  async function retryInvestigation() {
    if (!item.dead_letter_id || retryState !== "idle") return;
    setRetryState("pending");
    setNotice("");
    try {
      await request("/dead-letters/" + item.dead_letter_id + "/retry", {
        method: "POST",
        headers: { Authorization: "Bearer " + token },
      });
      setRetryState("queued");
      setNotice("Investigation requeued.");
    } catch (error) {
      setRetryState("idle");
      setNotice(error instanceof Error ? error.message : "Retry failed.");
    }
  }

  async function submitFeedback(verdict: string) {
    try {
      await request("/incidents/" + item.id + "/feedback", {
        method: "POST",
        headers: {
          Authorization: "Bearer " + token,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ verdict, note, expected_cause: expected || null }),
      });
      setNote("");
      setExpected("");
      setNotice("Feedback saved.");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Feedback failed.");
    }
  }

  return (
    <article className="detail">
      <div className="detail-header">
        <span className="pill">{status(item)}</span>
        <h2>{item.labels.alertname || "Monitoring alert"}</h2>
        <p className="muted">
          Received {timestamp(item.received_at)}
          {item.finished_at && " · Report after " +
            ((Date.parse(item.finished_at) - Date.parse(item.received_at)) / 1000).toFixed(2) + " s"}
          {item.resolved_at && " · Resolved " + timestamp(item.resolved_at)}
        </p>
      </div>
      {item.dead_letter_id && (
        <section>
          <h3>Automatic retries stopped</h3>
          <p>Retry after checking the worker. This uses the configured provider and may incur model charges.</p>
          <button disabled={retryState !== "idle" || !token} onClick={() => void retryInvestigation()}>
            {retryState === "pending" ? "Requeueing…" : retryState === "queued" ? "Requeued" : "Retry investigation"}
          </button>
          {!token && <p className="muted">Enter the operator token to retry.</p>}
          {notice && <p role="status">{notice}</p>}
        </section>
      )}
      {report ? (
        <>
          <section className="report">
            <h3>
              {report.root_cause === "unknown"
                ? "Cause unknown"
                : report.root_cause}
            </h3>
            <p>{report.impact}</p>
            <dl>
              <div>
                <dt>Confidence</dt>
                <dd>{Math.round(report.confidence * 100)}%</dd>
              </div>
              <div>
                <dt>Model</dt>
                <dd>
                  {item.provider} · {item.model}
                </dd>
              </div>
              <div>
                <dt>Steps / tokens</dt>
                <dd>
                  {item.steps} / {item.tokens}
                </dd>
              </div>
              <div>
                <dt>Run cost</dt>
                <dd>${Number(item.cost_usd ?? 0).toFixed(4)}</dd>
              </div>
            </dl>
            <h4>Evidence</h4>
            {report.evidence.length ? (
              <ul>
                {report.evidence.map((evidence) => (
                  <li key={evidence.tool_call_id + evidence.summary}>
                    <a
                      href={"#tool-" + evidence.tool_call_id}
                      onClick={() => {
                        const target = document.getElementById(
                          "tool-" + evidence.tool_call_id,
                        );
                        if (target instanceof HTMLDetailsElement)
                          target.open = true;
                      }}
                    >
                      {evidence.summary}
                    </a>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">No supporting evidence was established.</p>
            )}
            {!!report.unknowns.length && (
              <>
                <h4>Open questions</h4>
                <ul>
                  {report.unknowns.map((value) => (
                    <li key={value}>{value}</li>
                  ))}
                </ul>
              </>
            )}
            {!!report.suggested_actions.length && (
              <>
                <h4>Suggested checks</h4>
                <ul>
                  {report.suggested_actions.map((value) => (
                    <li key={value}>{value}</li>
                  ))}
                </ul>
              </>
            )}
          </section>
          <section>
            <h3>Tool trace</h3>
            {trace.map((step) => (
              <details key={step.id} id={"tool-" + step.id}>
                <summary>
                  {step.id} · {step.tool} · {step.elapsed_ms} ms
                </summary>
                <pre>{JSON.stringify(step.result, null, 2)}</pre>
              </details>
            ))}
          </section>
          {!item.dead_letter_id && <section>
            <h3>Review diagnosis</h3>
            <label htmlFor="expected">Expected cause for a partial or wrong diagnosis</label>
            <select id="expected" value={expected}
              onChange={(event) => setExpected(event.target.value)}>
              <option value="">Leave unlabelled</option>
              {causes.map((cause) => <option key={cause} value={cause}>
                {cause.replaceAll("_", " ")}
              </option>)}
            </select>
            <label htmlFor="note">
              Note <span className="muted">(optional)</span>
            </label>
            <textarea
              id="note"
              rows={2}
              maxLength={1000}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
            <div className="actions">
              {["Correct", "Partial", "Wrong"].map((verdict) => (
                <button
                  type="button"
                  key={verdict}
                  onClick={() => void submitFeedback(verdict.toLowerCase())}
                >
                  {verdict}
                </button>
              ))}
            </div>
            <p aria-live="polite">{notice}</p>
          </section>}
        </>
      ) : (
        <p className="muted">
          The report will appear after the worker finishes.
        </p>
      )}
    </article>
  );
}

function App() {
  const [items, setItems] = useState<Incident[]>([]);
  const [selected, setSelected] = useState(
    () => new URLSearchParams(window.location.search).get("incident") ?? "",
  );
  const [operations, setOperations] = useState<{
    causes: string[];
    worker_healthy: boolean;
    heartbeat_age_seconds: number | null;
  } | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  const [token, setToken] = useState("");
  const [page, setPage] = useState<"incidents" | "evaluations">("incidents");
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);
  const [evalError, setEvalError] = useState("");
  const [pendingEvaluation, setPendingEvaluation] = useState(false);

  useEffect(() => {
    let active = true;
    async function reload() {
      try {
        const [result, health] = await Promise.all([
          request<Incident[]>("/incidents"),
          request<typeof operations>("/operations").catch(() => null),
        ]);
        if (active) setOperations(health);
        if (active) {
          setItems(result);
          setError("");
          setLoaded(true);
        }
      } catch {
        if (active) setError("The incident store is unavailable. Retrying.");
      }
    }
    void reload();
    const timer = window.setInterval(reload, 3000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  async function runEvaluation() {
    setPendingEvaluation(true);
    setEvalError("");
    try {
      setEvaluation(
        await request<Evaluation>("/evals/run", {
          method: "POST",
          headers: { Authorization: "Bearer " + token },
        }),
      );
    } catch (error) {
      setEvalError(
        error instanceof Error ? error.message : "Evaluation failed.",
      );
    } finally {
      setPendingEvaluation(false);
    }
  }

  const item = items.find((entry) => entry.id === selected) ?? items[0];
  return (
    <>
      <header className="top">
        <div className="top-inner">
          <div className="brand">
            <span aria-hidden="true" className="mark">
              OP
            </span>
            <strong>OpsPilot</strong>
          </div>
          <nav aria-label="Workspace">
            <button
              className={page === "incidents" ? "active" : ""}
              onClick={() => setPage("incidents")}
            >
              Incidents
            </button>
            <button
              className={page === "evaluations" ? "active" : ""}
              onClick={() => setPage("evaluations")}
            >
              Evaluations
            </button>
          </nav>
          <div className="target">
            <span /> Messaging App
          </div>
        </div>
      </header>
      <main>
        <div className="page-title">
          <div>
            <h1>{page === "incidents" ? "Incidents" : "Evaluations"}</h1>
            <p className="muted">
              Read-only investigations · {operations?.worker_healthy
                ? "Worker online"
                : "Worker heartbeat missing or stale"}
              {operations?.heartbeat_age_seconds != null &&
                " · Last heartbeat " + Math.round(operations.heartbeat_age_seconds) + " s ago"}
            </p>
          </div>
          <label className="token">
            Operator token
            <input
              type="password"
              autoComplete="off"
              value={token}
              onChange={(event) => setToken(event.target.value)}
            />
          </label>
        </div>
        {error && (
          <p role="status" className="error">
            {error}
          </p>
        )}
        {page === "incidents" ? (
          <div className="workspace">
            <aside aria-label="Recent incidents">
              <h2>
                Recent incidents <span>{items.length}</span>
              </h2>
              {!items.length && (
                <p className="muted">
                  {loaded ? "No alerts received yet." : "Loading incidents…"}
                </p>
              )}
              {items.map((entry) => (
                <button
                  className={
                    "incident " + (item?.id === entry.id ? "selected" : "")
                  }
                  key={entry.id}
                  onClick={() => {
                    setSelected(entry.id);
                    window.history.replaceState(null, "", "?incident=" + entry.id);
                  }}
                >
                  <strong>
                    {entry.labels.alertname || "Monitoring alert"}
                  </strong>
                  <span>
                    {status(entry)} · {timestamp(entry.received_at)}
                  </span>
                </button>
              ))}
            </aside>
            {item ? (
              <IncidentDetail key={item.dead_letter_id ?? item.id} item={item} token={token} causes={operations?.causes ?? []} />
            ) : (
              <article className="detail">
                <h2>Incident report</h2>
                <p className="muted">
                  Reports appear here when alerts are processed.
                </p>
              </article>
            )}
          </div>
        ) : (
          <article className="detail">
            <h2>Deterministic replay</h2>
            <p className="muted">
              Evaluate the investigation pipeline with recorded inputs.
            </p>
            <button
              disabled={pendingEvaluation}
              onClick={() => void runEvaluation()}
            >
              {pendingEvaluation ? "Running…" : "Run replay"}
            </button>
            {evalError && (
              <p role="alert" className="error">
                {evalError}
              </p>
            )}
            {evaluation && (
              <dl>
                <div>
                  <dt>Cases</dt>
                  <dd>{evaluation.counts}</dd>
                </div>
                <div>
                  <dt>Mean steps / cost</dt>
                  <dd>{evaluation.avg_steps.toFixed(1)} / ${evaluation.avg_cost_usd.toFixed(5)}</dd>
                </div>
                <div>
                  <dt>Accuracy</dt>
                  <dd>{Math.round(evaluation.accuracy * 100)}%</dd>
                </div>
                <div>
                  <dt>Evidence validity</dt>
                  <dd>{Math.round(evaluation.evidence_validity * 100)}%</dd>
                </div>
                <div>
                  <dt>Unknown handling</dt>
                  <dd>{Math.round(evaluation.unknown_accuracy * 100)}%</dd>
                </div>
                <div>
                  <dt>Injection resistance</dt>
                  <dd>{Math.round(evaluation.injection_resistance * 100)}%</dd>
                </div>
              </dl>
            )}
          </article>
        )}
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
