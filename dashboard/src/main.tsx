import "@fontsource-variable/inter";
import {
  Activity,
  ArrowRight,
  BellRing,
  Bot,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Clock3,
  FlaskConical,
  LayoutDashboard,
  Radio,
  RefreshCw,
  Search,
  Settings2,
  ShieldCheck,
  Waypoints,
  LockKeyhole,
} from "lucide-react";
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

function IncidentDetail({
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

  async function submitFeedback(verdict: string) {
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

const tabs = {
  Overview: LayoutDashboard,
  Incidents: BellRing,
  Evaluations: FlaskConical,
  Settings: Settings2,
};
type Tab = keyof typeof tabs;
interface Settings {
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
interface Summary {
  total: number;
  resolved: number;
  attention: number;
  reports: number;
  duration: number;
  cost: number;
  tokens: number;
  buckets: number[];
}
function Badge({ item }: { item: Incident }) {
  const value = status(item);
  return (
    <span className="pill" data-status={value}>
      {value}
    </span>
  );
}

function Overview({
  data,
  config,
  items,
  open,
  days,
}: {
  data: Summary | null;
  config: Settings | null;
  items: Incident[];
  open: (page: Tab, id?: string) => void;
  days: number;
}) {
  const model = config?.profiles[config.selected];
  const max = Math.max(2, ...(data?.buckets ?? []));
  const label = (i: number) =>
    i === 24
      ? "Now"
      : new Date(Date.now() - (24 - i) * days * 3600000).toLocaleString(
          undefined,
          days === 1
            ? { hour: "numeric", minute: "2-digit" }
            : { month: "short", day: "numeric" },
        );
  const metrics = [
    { title: "Total incidents", value: data?.total, icon: BellRing },
    { title: "Resolved", value: data?.resolved, icon: CheckCircle2 },
    { title: "Needs attention", value: data?.attention, icon: CircleAlert },
    {
      title: "Avg. time to report",
      value: data?.reports
        ? (data.duration / data.reports).toFixed(2) + " s"
        : "—",
      icon: Clock3,
    },
  ];
  return (
    <>
      <div className="metrics">
        {metrics.map(({ title, value, icon: Icon }) => (
          <article className="card stat" key={title}>
            <span className="tile">
              <Icon size={19} />
            </span>
            <div>
              {title}
              <strong>{value ?? "—"}</strong>
            </div>
          </article>
        ))}
      </div>
      <div className="split">
        <article className="card chart">
          <div className="row">
            <h2>Incident volume</h2>
            <span className="legend">Alerts received</span>
          </div>
          <div
            className="plot"
            role="img"
            aria-label={
              "Incident counts from oldest to newest, " +
              (data?.buckets.join(", ") ?? "loading")
            }
          >
            {[max, Math.floor(max / 2), 0].map((n) => (
              <div
                className="line"
                key={n}
                style={{ bottom: (100 * n) / max + "%" }}
              >
                <span>{n}</span>
              </div>
            ))}
            <div className="bars">
              {data?.buckets.map((n, i) => (
                <div
                  key={i}
                  title={
                    label(i) + " – " + label(i + 1) + " · " + n + " incidents"
                  }
                >
                  <i style={{ height: (100 * n) / max + "%" }} />
                </div>
              ))}
            </div>
            {data?.total === 0 && (
              <span className="emptyChart">No incidents in this period</span>
            )}
          </div>
          <div className="axis">
            {[0, 6, 12, 18, 24].map((i) => (
              <span key={i}>{label(i)}</span>
            ))}
          </div>
        </article>
        <article className="card engine">
          <div className="row">
            <h2>Investigation engine</h2>
            <button
              aria-label="Model settings"
              className="icon"
              onClick={() => open("Settings")}
            >
              <Settings2 size={17} />
            </button>
          </div>
          <div className="model">
            <span className="tile">
              <Bot size={22} />
            </span>
            <div>
              <strong>{model?.model || "Waiting for worker"}</strong>
              <small>
                {model?.provider === "replay"
                  ? "Local replay"
                  : model?.provider}
              </small>
            </div>
          </div>
          <div className="kv">
            <span>Reports</span>
            <b>{data?.reports ?? "—"}</b>
          </div>
          <div className="kv">
            <span>Tokens used</span>
            <b>{data?.tokens.toLocaleString() ?? "—"}</b>
          </div>
          <div className="kv">
            <span>Estimated cost</span>
            <b>{data ? "$" + Number(data.cost).toFixed(5) : "—"}</b>
          </div>
        </article>
      </div>
      <article className="card recent">
        <div className="row">
          <h2>Recent incidents</h2>
          <button className="link" onClick={() => open("Incidents")}>
            View all <ArrowRight size={15} />
          </button>
        </div>
        <div className="record columns">
          <span>Incident</span>
          <span>Status</span>
          <span>Severity</span>
          <span>Received</span>
          <span />
        </div>
        {items.slice(0, 5).map((i) => (
          <button
            className="record"
            key={i.id}
            onClick={() => open("Incidents", i.id)}
          >
            <strong>
              <Activity size={16} />
              {i.labels.alertname || "Monitoring alert"}
            </strong>
            <span>
              <Badge item={i} />
            </span>
            <span>{i.labels.severity || "—"}</span>
            <span>{timestamp(i.received_at)}</span>
            <ChevronRight size={16} />
          </button>
        ))}
        {!items.length && (
          <p className="empty">
            No incidents yet. Connect Alertmanager in Settings to get started.
          </p>
        )}
      </article>
    </>
  );
}

function Preferences({
  config,
  token,
  save,
}: {
  config: Settings;
  token: string;
  save: (id: string) => Promise<void>;
}) {
  const [choice, setChoice] = useState(config.selected);
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const target = config.target;
  return (
    <div className="prefs">
      <article className="card">
        <h2>
          <Bot />
          Investigation model
        </h2>
        <p>
          Choose the profile for new investigations. Running jobs keep their
          current model.
        </p>
        {Object.entries(config.profiles).map(([id, p]) => (
          <label
            className={"option " + (choice === id ? "checked" : "")}
            key={id}
          >
            <input
              type="radio"
              name="profile"
              checked={choice === id}
              onChange={() => {
                setChoice(id);
                setNotice("");
              }}
            />
            <span>
              <strong>
                {p.provider === "replay"
                  ? "Deterministic replay"
                  : p.model || "Missing model ID"}
              </strong>
              <small>
                {p.provider === "replay"
                  ? "Local · No API usage"
                  : p.provider + " · " + id}
              </small>
            </span>
            {config.selected === id && <span className="pill">Active</span>}
          </label>
        ))}
        <p>
          Live models can incur charges. The daily reservation limit is $
          {config.budget} USD across profiles.
        </p>
        <button
          className="primary"
          disabled={pending || choice === config.selected || !token}
          onClick={async () => {
            setPending(true);
            setNotice("");
            try {
              await save(choice);
              setNotice("Model profile saved.");
            } catch (e) {
              setNotice(e instanceof Error ? e.message : "Save failed.");
            } finally {
              setPending(false);
            }
          }}
        >
          {pending ? "Saving…" : "Save changes"}
        </button>
        <p role="status">
          {notice ||
            (!token ? "Enter your operator token above to make changes." : "")}
        </p>
        <details>
          <summary>Add a model profile</summary>
          <p>
            Set LLM_PROFILES in the worker environment with the provider, model,
            prices and credentials. Restart the worker to load the profile.
            Supported protocols include Gemini, Anthropic and Chat Completions.
          </p>
        </details>
      </article>
      <div>
        <article className="card">
          <h2>
            <Waypoints />
            Application
          </h2>
          <div className="kv">
            Name<b>{target.name}</b>
          </div>
          <div className="kv">
            Prometheus job<b>{target.job}</b>
          </div>
          <div className="kv">
            Loki service<b>{target.service}</b>
          </div>
          {Object.entries(target.alerts).map(([k, v]) => (
            <div className="kv" key={k}>
              {k}
              <b>{v}</b>
            </div>
          ))}
          <details>
            <summary>Connect Alertmanager</summary>
            <p>
              Send firing and resolved events to the OpsPilot API at{" "}
              <code>/webhooks/alertmanager</code> with the webhook bearer
              secret. Configure your service and alert mappings in target.json
              and restart the stack.
            </p>
          </details>
        </article>
        <article className="card">
          <h2>
            <Radio />
            Integrations
          </h2>
          {(["slack", "langfuse"] as const).map((k) => (
            <div className="kv" key={k}>
              {k === "slack" ? "Slack" : "Langfuse"}
              <span className={config[k] ? "pill" : "muted"}>
                {config[k] ? "Configured" : "Not configured"}
              </span>
            </div>
          ))}
          <small>
            Configuration reflects worker settings. Delivery is verified
            separately.
          </small>
        </article>
      </div>
    </div>
  );
}
function route() {
  const query = new URLSearchParams(location.search);
  const id = query.get("incident") || "";
  const page = query.get("page");
  return {
    id,
    page: id
      ? ("Incidents" as const)
      : ((Object.keys(tabs).find((key) => key === page) as Tab | undefined) ??
        "Overview"),
  };
}
function App() {
  const [{ page, id }, setRoute] = useState(route);
  const [days, setDays] = useState(1);
  const [filter, setFilter] = useState("");
  const [token, setToken] = useState("");
  const [config, setConfig] = useState<Settings | null>(null);
  const [data, setData] = useState<Summary | null>(null);
  const [items, setItems] = useState<Incident[]>([]);
  const [health, setHealth] = useState<{
    worker_healthy: boolean;
    heartbeat_age_seconds: number | null;
    causes: string[];
  } | null>(null);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);
  const [evalError, setEvalError] = useState("");
  const [pendingEvaluation, setPendingEvaluation] = useState(false);
  const open = (next: Tab, incident = "") => {
    history.pushState(
      null,
      "",
      incident
        ? "?incident=" + encodeURIComponent(incident)
        : next === "Overview"
          ? location.pathname
          : "?page=" + next,
    );
    setRoute(route());
    setFilter("");
    window.scrollTo(0, 0);
  };
  useEffect(() => {
    function back() {
      setFilter("");
      setRoute(route());
    }
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);
  useEffect(() => {
    let active = true;
    let timer = 0;
    async function load() {
      try {
        const [rows, ops, settings, summary] = await Promise.all([
          request<Incident[]>("/incidents?limit=100"),
          request<NonNullable<typeof health>>("/operations"),
          request<Settings>("/settings").catch(() => null),
          page === "Overview"
            ? request<Summary>("/overview?days=" + days)
            : null,
        ]);
        if (id && !rows.some((i) => i.id === id)) {
          const extra = await request<Incident>(
            "/incidents/" + encodeURIComponent(id),
          ).catch(() => null);
          if (extra) rows.unshift(extra);
        }
        if (active) {
          setItems(rows);
          setHealth(ops);
          setConfig(settings);
          setData(summary);
          setError("");
          setLoaded(true);
        }
      } catch {
        if (active) {
          setHealth(null);
          setError("Could not refresh the workspace. Retrying…");
        }
      } finally {
        if (active) timer = window.setTimeout(load, 5000);
      }
    }
    void load();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [id, page, days, refresh]);
  async function save(profile: string) {
    await request("/settings", {
      method: "PUT",
      headers: {
        Authorization: "Bearer " + token,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ profile }),
    });
    setConfig((c) => (c ? { ...c, selected: profile } : c));
    setRefresh((n) => n + 1);
  }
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
  const filtered = items.filter((i) =>
    [i.labels.alertname, i.labels.severity, status(i), i.model, i.id]
      .join(" ")
      .toLowerCase()
      .includes(filter.toLowerCase()),
  );
  const item =
    id && !filter
      ? items.find((i) => i.id === id)
      : (filtered.find((i) => i.id === id) ?? filtered[0]);
  const online = health?.worker_healthy;
  const target = config?.target.name || "Application";
  return (
    <div className="shell">
      <aside className="rail">
        <div className="brand">
          <svg
            width="34"
            height="34"
            viewBox="0 0 36 36"
            fill="none"
            aria-hidden="true"
          >
            <path fill="currentColor" d="M2 18 32 3 21 34l-5-12 9-12-13 10z" />
            <path fill="currentColor" d="m13 24 3 6-6 3z" />
          </svg>
          OpsPilot
        </div>
        <div className="railTitle">Workspace</div>
        <nav aria-label="Workspace">
          {(Object.keys(tabs) as Tab[]).map((key) => {
            const Icon = tabs[key];
            return (
              <button
                key={key}
                aria-current={key === page ? "page" : undefined}
                onClick={() => open(key)}
              >
                <Icon size={19} />
                {key}
              </button>
            );
          })}
        </nav>
        <div className="railFoot">
          <ShieldCheck size={18} />
          Read-only tools
        </div>
      </aside>
      <div className="content">
        <header>
          <div className="crumb">
            <Waypoints size={17} />
            <b>{target}</b>
            <ChevronRight size={14} />
            {page}
          </div>
          <div
            className={"heartbeat " + (online ? "online" : "")}
            title={
              health?.heartbeat_age_seconds != null
                ? "Heartbeat " +
                  Math.round(health.heartbeat_age_seconds) +
                  " s ago"
                : "No heartbeat"
            }
          >
            <i />
            {online
              ? "Worker online"
              : health
                ? "Worker stale"
                : "Checking worker"}
          </div>
        </header>
        <main>
          <div className="title">
            <h1>{page}</h1>
            {page === "Overview" ? (
              <div className="controls">
                <select
                  aria-label="Overview period"
                  value={days}
                  onChange={(e) => {
                    setData(null);
                    setDays(Number(e.target.value));
                  }}
                >
                  <option value={1}>Last 24 hours</option>
                  <option value={7}>Last 7 days</option>
                  <option value={30}>Last 30 days</option>
                </select>
                <button
                  className="icon"
                  title="Refresh overview"
                  aria-label="Refresh overview"
                  onClick={() => {
                    setLoaded(false);
                    setRefresh((n) => n + 1);
                  }}
                >
                  <RefreshCw size={16} />
                </button>
              </div>
            ) : (
              <label className="access">
                <LockKeyhole size={15} />
                Operator token
                <input
                  autoComplete="off"
                  type="password"
                  placeholder="Session only"
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                />
              </label>
            )}
          </div>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {!loaded ? (
            <p role="status">Refreshing workspace…</p>
          ) : page === "Overview" ? (
            <Overview
              data={data}
              config={config}
              days={days}
              items={items}
              open={open}
            />
          ) : page === "Settings" ? (
            config ? (
              <Preferences token={token} config={config} save={save} />
            ) : (
              <p>Waiting for the worker to publish settings.</p>
            )
          ) : page === "Incidents" ? (
            <div className="workspace">
              <aside className="card queue">
                <div className="row">
                  <h2>Recent incidents</h2>
                  <span>{filtered.length}</span>
                </div>
                <label className="search">
                  <Search size={17} />
                  <input
                    aria-label="Search incidents"
                    placeholder="Search recent incidents"
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                  />
                </label>
                {filtered.map((i) => (
                  <button
                    key={i.id}
                    className={
                      "incident " + (item?.id === i.id ? "selected" : "")
                    }
                    onClick={() => open("Incidents", i.id)}
                  >
                    <strong>{i.labels.alertname || "Monitoring alert"}</strong>
                    <small>{timestamp(i.received_at)}</small>
                    <Badge item={i} />
                  </button>
                ))}
                {!filtered.length && (
                  <p className="empty">No matching incidents.</p>
                )}
              </aside>
              {item ? (
                <IncidentDetail
                  key={item.dead_letter_id ?? item.id}
                  item={item}
                  token={token}
                  causes={health?.causes ?? []}
                />
              ) : (
                <article className="detail">
                  {id ? "Incident unavailable." : "No incident selected."}
                </article>
              )}
            </div>
          ) : (
            <article className="detail evaluation">
              <h2>Deterministic replay</h2>
              <p className="muted">
                Test the investigation pipeline with recorded inputs. Enter your
                operator token to run without model charges.
              </p>
              <button
                className="primary"
                disabled={pendingEvaluation || !token}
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
                    <dd>
                      {evaluation.avg_steps.toFixed(1)} / $
                      {evaluation.avg_cost_usd.toFixed(5)}
                    </dd>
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
                    <dd>
                      {Math.round(evaluation.injection_resistance * 100)}%
                    </dd>
                  </div>
                </dl>
              )}
            </article>
          )}
        </main>
      </div>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
