import {
  Sparkles,
  Layers3,
  ArrowUpRight,
  ArrowRight,
  BellRing,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Clock3,
} from "lucide-react";
import { Volume } from "./Volume";
import {
  Badge,
  Severity,
  Signal,
  timestamp,
  Incident,
  Summary,
  Settings,
  Tab,
} from "./workspace";
export function Overview({
  data,
  config,
  items,
  open,
  days,
  now,
}: {
  data: Summary;
  config: Settings | null;
  items: Incident[];
  open: (page: Tab, id?: string) => void;
  days: number;
  now: number;
}) {
  const model = config?.profiles[config.selected];
  const metrics = [
    {
      title: "Total incidents",
      value: data.total,
      icon: Layers3,
      detail: data.total - data.resolved + " unresolved",
    },
    {
      title: "Resolved",
      value: data.resolved,
      icon: CheckCircle2,
      detail: data.total
        ? Math.round((data.resolved / data.total) * 100) + "% resolution rate"
        : "No incidents received",
    },
    {
      title: "Needs attention",
      value: data.attention,
      icon: CircleAlert,
      detail: "Escalations and failed runs",
    },
    {
      title: "Avg. time to report",
      value: data.reports ? (data.duration / data.reports).toFixed(2) : "—",
      icon: Clock3,
      detail:
        data.reports +
        " completed " +
        (data.reports === 1 ? "report" : "reports"),
    },
  ];
  const recent = items
    .filter((i) => Date.parse(i.received_at) >= now - days * 86400000)
    .slice(0, 5);
  return (
    <>
      <div className="metrics">
        {metrics.map(({ title, value, icon: Icon, detail }, i) => (
          <article className="card stat" key={title}>
            <div className="row">
              <span>{title}</span>
              <span className="tile">
                <Icon size={18} />
              </span>
            </div>
            <strong>
              {value}
              {i === 3 && data.reports > 0 && <em> sec</em>}
            </strong>
            <small>{detail}</small>
          </article>
        ))}
      </div>
      <div className="split">
        <Volume key={days} buckets={data.buckets} days={days} now={now} />
        <article className="engine">
          <svg viewBox="0 0 220 180" className="orbit" aria-hidden="true">
            {Array.from({ length: 24 }, (_, i) => (
              <ellipse
                key={i}
                cx="130"
                cy="60"
                rx="92"
                ry="36"
                fill="none"
                stroke="currentColor"
                strokeWidth=".85"
                transform={"rotate(" + (i * 4 - 55) + " 130 60)"}
              />
            ))}
          </svg>
          <div className="row">
            <h2>
              <Sparkles size={18} />
              Investigation engine
            </h2>
            <button
              className="icon"
              aria-label="Model settings"
              onClick={() => open("Settings")}
            >
              <ArrowUpRight size={17} />
            </button>
          </div>
          <div className="model">
            <small>
              {model?.provider === "replay"
                ? "Local replay"
                : model?.provider || "Model profile"}
            </small>
            <strong>{model?.model || "Waiting for worker"}</strong>
          </div>
          <div className="usage">
            <div>
              <small>Tokens used</small>
              <b>{data.tokens.toLocaleString()}</b>
            </div>
            <div>
              <small>Estimated cost</small>
              <b>${Number(data.cost).toFixed(5)}</b>
            </div>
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
        {recent.length ? (
          <>
            <div className="record columns">
              <span>Incident</span>
              <span>Severity</span>
              <span>Status</span>
              <span>Report time</span>
              <span>Received</span>
              <span />
            </div>
            {recent.map((i) => (
              <button
                className="record"
                key={i.id}
                onClick={() => open("Incidents", i.id)}
              >
                <Signal item={i} />
                <Severity item={i} />
                <span>
                  <Badge item={i} />
                </span>
                <span>
                  {i.finished_at && !i.dead_letter_id
                    ? (
                        (Date.parse(i.finished_at) -
                          Date.parse(i.received_at)) /
                        1000
                      ).toFixed(2) + " s"
                    : "—"}
                </span>
                <time title={timestamp(i.received_at)}>
                  {new Date(i.received_at).toLocaleString(undefined, {
                    month: "short",
                    day: "numeric",
                    hour: "2-digit",
                    minute: "2-digit",
                    second: "2-digit",
                  })}
                </time>
                <ChevronRight size={16} />
              </button>
            ))}
          </>
        ) : (
          <div className="empty">
            <BellRing />
            No incidents in this period.
            {!items.length && (
              <button className="link" onClick={() => open("Settings")}>
                Set up alert delivery <ArrowRight size={15} />
              </button>
            )}
          </div>
        )}
      </article>
    </>
  );
}
