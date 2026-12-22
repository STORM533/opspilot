import {} from "lucide-react";
import { useState, useEffect } from "react";
import { Badge, Incident, ToolResult, request, timestamp } from "./workspace";
export function IncidentDetail({
  item,
  token,
  causes,
}: {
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
    request<ToolResult[]>("/runs/" + item.id + "/trace", {
      headers: { Authorization: "Bearer " + token },
    })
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

  const [retryState, setRetryState] = useState<"idle" | "pending" | "queued">(
    "idle",
  );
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

  const [saving, setSaving] = useState(false);
  async function submitFeedback(verdict: string) {
    setSaving(true);
    try {
      await request("/incidents/" + item.id + "/feedback", {
        method: "POST",
        headers: {
          Authorization: "Bearer " + token,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          verdict,
          note,
          expected_cause: expected || null,
        }),
      });
      setNote("");
      setExpected("");
      setNotice("Feedback saved.");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Feedback failed.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <article className="detail">
      <div className="detail-header">
        <Badge item={item} />
        <h2>{item.labels.alertname || "Monitoring alert"}</h2>
        <p className="muted">
          Received {timestamp(item.received_at)}
          {item.finished_at &&
            " · Report after " +
              (
                (Date.parse(item.finished_at) - Date.parse(item.received_at)) /
                1000
              ).toFixed(2) +
              " s"}
          {item.resolved_at && " · Resolved " + timestamp(item.resolved_at)}
        </p>
      </div>
      {item.dead_letter_id && (
        <section>
          <h3>Automatic retries stopped</h3>
          <p>
            Retry after checking the worker. This uses the configured provider
            and may incur model charges.
          </p>
          <button
            disabled={retryState !== "idle" || !token}
            onClick={() => void retryInvestigation()}
          >
            {retryState === "pending"
              ? "Requeueing…"
              : retryState === "queued"
                ? "Requeued"
                : "Retry investigation"}
          </button>
          {!token && (
            <p className="muted">Enter the operator token to retry.</p>
          )}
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
          {!item.dead_letter_id && (
            <section>
              <h3>Review diagnosis</h3>
              {!token && (
                <p className="muted">
                  Enter your operator token to submit feedback.
                </p>
              )}
              <label htmlFor="expected">
                Expected cause for a partial or wrong diagnosis
              </label>
              <select
                id="expected"
                value={expected}
                onChange={(event) => setExpected(event.target.value)}
              >
                <option value="">Leave unlabelled</option>
                {causes.map((cause) => (
                  <option key={cause} value={cause}>
                    {cause.replaceAll("_", " ")}
                  </option>
                ))}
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
                    disabled={!token || saving}
                    onClick={() => void submitFeedback(verdict.toLowerCase())}
                  >
                    {verdict}
                  </button>
                ))}
              </div>
              <p aria-live="polite">{notice}</p>
            </section>
          )}
        </>
      ) : (
        <p className="muted">
          The report will appear after the worker finishes.
        </p>
      )}
    </article>
  );
}
