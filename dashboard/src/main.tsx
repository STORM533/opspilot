import {
  ArrowLeft,
  Link2,
  Moon,
  Play,
  Sun,
  UserRound,
  X,
  ArrowRight,
  FlaskConical,
  RefreshCw,
  Search,
  ShieldCheck,
  Waypoints,
  LockKeyhole,
} from "lucide-react";
import "@fontsource-variable/inter";
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Badge,
  Evaluation,
  Incident,
  Settings,
  Severity,
  Signal,
  Summary,
  Tab,
  read,
  request,
  severity,
  status,
  tabs,
  timestamp,
} from "./workspace";
import { IncidentDetail } from "./IncidentDetail";
import { Preferences } from "./Preferences";
import { Overview } from "./Overview";
import { SignIn, Session } from "./Access";
import "./style.css";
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
  const [session, setSession] = useState<Session | null>(null);
  useEffect(() => {
    const lock = () => setSession(null);
    const restore = (e: PageTransitionEvent) => {
      if (e.persisted) lock();
    };
    window.addEventListener("opspilot:unauthorized", lock);
    window.addEventListener("pageshow", restore);
    return () => {
      window.removeEventListener("opspilot:unauthorized", lock);
      window.removeEventListener("pageshow", restore);
    };
  }, []);
  return session ? (
    <Workspace {...session} lock={() => setSession(null)} />
  ) : (
    <SignIn enter={setSession} />
  );
}
function Workspace({ token, actor, lock }: Session & { lock: () => void }) {
  const [{ page, id }, setRoute] = useState(route);
  const [now, setNow] = useState(Date.now);
  const [updating, setUpdating] = useState(false);
  function resetSelection() {
    history.replaceState(null, "", "?page=Incidents");
    setRoute(route());
  }
  const [days, setDays] = useState(1);
  const [filter, setFilter] = useState("");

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
          read<Incident[]>("/incidents?limit=100", token),
          read<NonNullable<typeof health>>("/operations", token),
          read<Settings>("/settings", token).catch(() => null),
          page === "Overview"
            ? read<Summary>("/overview?days=" + days, token)
            : null,
        ]);
        if (id && !rows.some((i) => i.id === id)) {
          const extra = await read<Incident>(
            "/incidents/" + encodeURIComponent(id),
            token,
          ).catch(() => null);
          if (extra) rows.unshift(extra);
        }
        if (active) {
          setNow(Date.now());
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
        if (active) setUpdating(false);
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
  const [scope, setScope] = useState("All");
  const [severityFilter, setSeverityFilter] = useState("");
  const [theme, setTheme] = useState(
    () => localStorage.getItem("ops-theme") || "light",
  );
  const [showAccess, setShowAccess] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [copied, setCopied] = useState("");
  const online = health?.worker_healthy;
  const target = config?.target.name || "Application";
  const model = config?.profiles[config.selected];
  const matches = (i: Incident, needle: string) =>
    [
      i.labels.alertname,
      i.labels.job,
      i.labels.service,
      severity(i),
      status(i),
      i.report?.root_cause,
      i.model,
      i.id,
    ]
      .join(" ")
      .toLowerCase()
      .includes(needle.trim().toLowerCase());
  const filtered = items.filter(
    (i) =>
      matches(i, filter) &&
      (!severityFilter || severity(i) === severityFilter) &&
      (scope === "All" ||
        (scope === "Open"
          ? !i.resolved_at
          : scope === "Resolved"
            ? !!i.resolved_at
            : i.dead_letter_id || (!i.resolved_at && i.report?.escalate))),
  );
  const item = id ? items.find((i) => i.id === id) : undefined;
  const selectIncident = (uid: string) => {
    history.pushState(null, "", "?incident=" + encodeURIComponent(uid));
    setRoute(route());
    window.scrollTo(0, 0);
  };
  const clearFilters = () => {
    setScope("All");
    setFilter("");
    setSeverityFilter("");
  };
  const startSearch = () => {
    setQuery("");
    dialog.current?.showModal();
    search.current?.focus();
  };
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("ops-theme", theme);
  }, [theme]);
  useEffect(() => {
    document.title = page + " · OpsPilot";
    const key = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        startSearch();
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [page]);
  const switchPage = (tab: Tab, uid = "") => {
    clearFilters();
    open(tab, uid);
  };
  const activeItem = item ?? (!id ? filtered[0] : undefined);
  const descriptions = {
    Overview: "Monitor incidents and investigation performance.",
    Incidents: "Search the latest 100 incidents and inspect the evidence.",
    Evaluations: "Check the investigation pipeline against recorded cases.",
    Settings: "Manage model selection and review application connections.",
  };
  const toggleTheme = theme === "dark" ? "light" : "dark";
  return (
    <div className="shell">
      <header className="mast">
        <div className="wrap mastInner">
          <button
            className="brand"
            onClick={() => switchPage("Overview")}
            aria-label="OpsPilot home"
          >
            <svg viewBox="0 0 36 36" width="34" height="34" aria-hidden="true">
              <rect x="0" y="0" width="36" height="36" rx="11" fill="#6653ed" />
              <path
                d="M6 17.5 29 7l-9.5 23-3.2-9.8L25 11 13.8 19z"
                fill="white"
              />
              <path d="m14.5 22 2 5-6 2z" fill="#c9bfff" />
            </svg>
            OpsPilot
          </button>
          <nav aria-label="Workspace">
            {(Object.keys(tabs) as Tab[]).map((tab) => {
              const Icon = tabs[tab];
              return (
                <button
                  key={tab}
                  aria-current={page === tab ? "page" : undefined}
                  onClick={() => switchPage(tab)}
                >
                  <Icon size={17} />
                  {tab}
                </button>
              );
            })}
          </nav>
          <div className="tools">
            <button
              className="find"
              onClick={startSearch}
              aria-keyshortcuts="Control+k Meta+k"
            >
              <Search size={16} />
              <span>Search</span>
              <kbd aria-hidden="true">Ctrl K</kbd>
            </button>
            <button
              className="icon"
              aria-label={"Use " + toggleTheme + " mode"}
              title={"Use " + toggleTheme + " mode"}
              onClick={() => setTheme(toggleTheme)}
            >
              {theme === "dark" ? <Sun /> : <Moon />}
            </button>
            <button
              aria-expanded={showAccess}
              aria-label="Operator access"
              title="Operator access"
              className={"account " + (token ? "hasToken" : "")}
              onClick={() => setShowAccess(!showAccess)}
            >
              <UserRound size={18} />
            </button>
          </div>
        </div>
      </header>
      <dialog
        ref={dialog}
        aria-label="Search workspace"
        onClick={(e) => {
          if (e.target === dialog.current) dialog.current.close();
        }}
      >
        <div className="commands">
          <div className="search">
            <Search size={18} />
            <input
              aria-label="Find page or incident"
              placeholder="Find a page or recent incident"
              ref={search}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
                e.preventDefault();
                dialog.current
                  ?.querySelector<HTMLButtonElement>(".result")
                  ?.click();
              }}
            />
            <button
              aria-label="Close search"
              className="icon"
              onClick={() => dialog.current?.close()}
            >
              <X />
            </button>
          </div>
          {(Object.keys(tabs) as Tab[])
            .filter((t) => t.toLowerCase().includes(query.toLowerCase()))
            .map((tab) => (
              <button
                key={tab}
                className="result"
                onClick={() => {
                  dialog.current?.close();
                  switchPage(tab);
                }}
              >
                {tab}
                <ArrowRight size={16} />
              </button>
            ))}
          {items
            .filter((i) => matches(i, query))
            .slice(0, 8)
            .map((i) => (
              <button
                className="result"
                key={i.id}
                onClick={() => {
                  dialog.current?.close();
                  switchPage("Incidents", i.id);
                }}
              >
                <Signal item={i} />
                <small>{timestamp(i.received_at)}</small>
              </button>
            ))}
          <p className="noMatches">No matches found.</p>
        </div>
      </dialog>
      <main className="wrap">
        <div className="context">
          <div>
            <Waypoints size={16} />
            {target}
          </div>
          <div
            className={"heartbeat " + (online ? "online" : "")}
            title={
              health?.heartbeat_age_seconds != null
                ? "Last heartbeat " +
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
                : error
                  ? "Worker unavailable"
                  : "Checking worker"}
          </div>
        </div>
        <div className="title">
          <div>
            <h1>{page}</h1>
            <p>{descriptions[page]}</p>
          </div>
          {page === "Overview" ? (
            <div className="controls">
              <div className="period" role="group" aria-label="Overview period">
                {[1, 7, 30].map((n) => (
                  <button
                    key={n}
                    aria-pressed={days === n}
                    onClick={() => {
                      if (days !== n) {
                        setData(null);
                        setDays(n);
                      }
                    }}
                  >
                    {n === 1 ? "24h" : n + "d"}
                  </button>
                ))}
              </div>
              <button
                className="icon outlined"
                aria-label="Refresh overview"
                title="Refresh overview"
                onClick={() => {
                  setUpdating(true);
                  setRefresh((v) => v + 1);
                }}
              >
                <RefreshCw className={updating ? "spin" : ""} />
              </button>
            </div>
          ) : (
            <button
              className="outlined"
              onClick={() => setShowAccess(!showAccess)}
            >
              <LockKeyhole size={15} />
              Operator access
            </button>
          )}
        </div>
        {showAccess && (
          <div className="access card">
            <strong>Signed in as {actor}</strong>
            <small>
              Your token stays in memory until you sign out or reload.
            </small>
            <button onClick={lock}>Sign out</button>
          </div>
        )}
        {error && (
          <div className="error" role="alert">
            {error}
          </div>
        )}
        {!loaded ? (
          <div className="empty">Loading workspace…</div>
        ) : page === "Overview" ? (
          data ? (
            <Overview
              data={data}
              config={config}
              days={days}
              items={items}
              now={now}
              open={switchPage}
            />
          ) : (
            <div className="empty">Loading overview…</div>
          )
        ) : page === "Settings" ? (
          config ? (
            <Preferences
              key={Object.keys(config.profiles).join()}
              token={token}
              config={config}
              save={save}
            />
          ) : (
            <div className="empty">
              Waiting for the worker to publish settings.
            </div>
          )
        ) : page === "Incidents" ? (
          <div className={"workspace " + (id ? "showReport" : "")}>
            <aside className="queue card">
              <div className="row">
                <h2>Incident inbox</h2>
                <small>
                  {filtered.length} of {items.length}
                </small>
              </div>
              <div className="search">
                <Search size={16} />
                <input
                  aria-label="Search incidents"
                  placeholder="Search incidents"
                  value={filter}
                  onChange={(e) => {
                    setFilter(e.target.value);
                    if (id) resetSelection();
                  }}
                />
                {filter && (
                  <button
                    aria-label="Clear search"
                    className="icon"
                    onClick={() => setFilter("")}
                  >
                    <X />
                  </button>
                )}
              </div>
              <div className="filters">
                <select
                  aria-label="Filter by status"
                  value={scope}
                  onChange={(e) => {
                    setScope(e.target.value);
                    resetSelection();
                  }}
                >
                  {["All", "Open", "Resolved", "Needs attention"].map((s) => (
                    <option key={s} value={s}>
                      {s === "All" ? "All statuses" : s}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filter by severity"
                  value={severityFilter}
                  onChange={(e) => {
                    setSeverityFilter(e.target.value);
                    resetSelection();
                  }}
                >
                  <option value="">All severities</option>
                  {Array.from(new Set(items.map(severity)))
                    .sort()
                    .map((s) => (
                      <option key={s}>{s}</option>
                    ))}
                </select>
              </div>
              <div className="inbox">
                {filtered.map((i) => (
                  <button
                    key={i.id}
                    className={
                      "incident " + (activeItem?.id === i.id ? "selected" : "")
                    }
                    onClick={() => selectIncident(i.id)}
                  >
                    <strong>{i.labels.alertname || "Monitoring alert"}</strong>
                    <small>{timestamp(i.received_at)}</small>
                    <div className="row">
                      <Badge item={i} />
                      <Severity item={i} />
                    </div>
                  </button>
                ))}
                {!filtered.length && (
                  <div className="empty">
                    No matching incidents.
                    <button className="link" onClick={clearFilters}>
                      Reset filters
                    </button>
                  </div>
                )}
              </div>
            </aside>
            <div
              className="reportPanel"
              onFocusCapture={() => {
                // A fresh alert must not replace a report while the operator writes feedback.
                if (
                  !id &&
                  activeItem &&
                  window.matchMedia("(min-width: 721px)").matches
                ) {
                  history.replaceState(null, "", "?incident=" + activeItem.id);
                  setRoute(route());
                }
              }}
            >
              <button className="link back" onClick={resetSelection}>
                <ArrowLeft size={16} />
                Incident inbox
              </button>
              {activeItem ? (
                <>
                  <div className="share">
                    <button
                      className="link"
                      onClick={async () => {
                        try {
                          await navigator.clipboard.writeText(
                            location.origin +
                              location.pathname +
                              "?incident=" +
                              activeItem.id,
                          );
                          setCopied(activeItem.id);
                          setTimeout(() => setCopied(""), 1800);
                        } catch {
                          window.prompt(
                            "Copy incident link",
                            location.origin +
                              location.pathname +
                              "?incident=" +
                              activeItem.id,
                          );
                        }
                      }}
                    >
                      <Link2 size={16} />
                      {copied === activeItem.id ? "Copied" : "Copy link"}
                    </button>
                  </div>
                  <IncidentDetail
                    key={activeItem.dead_letter_id ?? activeItem.id}
                    item={activeItem}
                    token={token}
                    causes={health?.causes ?? []}
                  />
                </>
              ) : (
                <article className="detail">
                  {id ? "Incident unavailable." : "No incident selected."}
                </article>
              )}
            </div>
          </div>
        ) : (
          <article className="detail evaluation">
            <div className="evalHead">
              <span className="tile">
                <FlaskConical />
              </span>
              <div>
                <h2>Deterministic replay</h2>
                <p>Use recorded telemetry without making paid model calls.</p>
              </div>
              <button
                className="primary"
                disabled={pendingEvaluation}
                onClick={() => void runEvaluation()}
              >
                <Play size={15} />
                {pendingEvaluation ? "Running…" : "Run replay"}
              </button>
            </div>
            {!token && (
              <small>Enter your operator token to start a replay.</small>
            )}
            {evalError && (
              <p role="alert" className="error">
                {evalError}
              </p>
            )}
            {evaluation ? (
              <>
                <div className="results">
                  {(
                    [
                      "accuracy",
                      "evidence_validity",
                      "unknown_accuracy",
                      "injection_resistance",
                    ] as const
                  ).map((k, i) => (
                    <div key={k}>
                      <div className="row">
                        {
                          [
                            "Accuracy",
                            "Evidence validity",
                            "Unknown handling",
                            "Injection resistance",
                          ][i]
                        }
                        <b>{Math.round(evaluation[k] * 100)}%</b>
                      </div>
                      <progress max={1} value={evaluation[k]} />
                    </div>
                  ))}
                </div>
                <dl>
                  <div>
                    <dt>Cases</dt>
                    <dd>{evaluation.counts}</dd>
                  </div>
                  <div>
                    <dt>Mean steps</dt>
                    <dd>{evaluation.avg_steps.toFixed(1)}</dd>
                  </div>
                  <div>
                    <dt>Mean cost</dt>
                    <dd>${evaluation.avg_cost_usd.toFixed(5)}</dd>
                  </div>
                </dl>
              </>
            ) : (
              <div className="empty">
                <ShieldCheck size={26} />
                Results will appear here after a replay.
              </div>
            )}
          </article>
        )}
        <footer>
          <span>
            <ShieldCheck size={15} />
            Read-only telemetry
          </span>
          <span>
            {model?.provider || "Worker"} · {model?.model || "No profile"}
          </span>
        </footer>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
