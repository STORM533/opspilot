import { useState } from "react";
import { ChartNoAxesCombined } from "lucide-react";

export function Volume({
  buckets,
  days,
  now,
}: {
  buckets: number[];
  days: number;
  now: number;
}) {
  const [point, setPoint] = useState<number | null>(null);
  const [pinned, setPinned] = useState(false);
  const count = buckets.length;
  const max = Math.max(...buckets, 1);
  const step = Math.ceil(max / 4);
  const ticks = Math.min(4, max);
  const ceiling = ticks * step;
  const x = (i: number) => ((i + 0.5) * 800) / count;
  const y = (n: number) => 180 - (180 * n) / ceiling;
  const path =
    buckets
      .map((n, i) => {
        if (!i) return "M0 " + y(n) + " L" + x(i) + " " + y(n);
        const middle = (x(i - 1) + x(i)) / 2;
        return (
          "C" +
          middle +
          " " +
          y(buckets[i - 1]) +
          " " +
          middle +
          " " +
          y(n) +
          " " +
          x(i) +
          " " +
          y(n)
        );
      })
      .join(" ") +
    " L800 " +
    y(buckets[count - 1]);
  const date = (i: number) => new Date(now - (count - i) * days * 3600000);
  const label = (i: number) =>
    date(i).toLocaleString(
      undefined,
      days === 1
        ? { hour: "2-digit", minute: "2-digit", hour12: false }
        : { month: "short", day: "numeric" },
    );
  const range = (i: number) =>
    [i, i + 1]
      .map((j) =>
        date(j).toLocaleString(undefined, {
          month: "short",
          day: "numeric",
          hour: "2-digit",
          minute: "2-digit",
          hour12: false,
        }),
      )
      .join(" – ");
  return (
    <article className="card chart">
      <div className="row">
        <h2>Incident volume</h2>
        <span className="legend">
          <i />
          Received
        </span>
      </div>
      <div className="plot">
        {Array.from({ length: ticks + 1 }, (_, i) => (
          <div
            className="line"
            key={i}
            style={{ bottom: (i / ticks) * 100 + "%" }}
          >
            <span>{i * step}</span>
          </div>
        ))}
        <svg
          viewBox="0 0 800 180"
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          <defs>
            <linearGradient id="area" x1="0" x2="0" y1="0" y2="1">
              <stop stopColor="currentColor" stopOpacity="0.32" />
              <stop offset="1" stopColor="currentColor" stopOpacity="0.02" />
            </linearGradient>
          </defs>
          <path d={path + " L800 180 L0 180 Z"} fill="url(#area)" />
          <path
            d={path}
            fill="none"
            stroke="currentColor"
            strokeWidth="2.6"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
        {buckets.map(
          (n, i) =>
            n > 0 && (
              <i
                className="dot"
                key={i}
                style={{ top: y(n) / 1.8 + "%", left: x(i) / 8 + "%" }}
              />
            ),
        )}
        {!buckets.some(Boolean) && (
          <div className="zero">
            <ChartNoAxesCombined />
            No incidents in this period
          </div>
        )}
        <div
          className="hits"
          onPointerLeave={() => {
            if (!pinned) setPoint(null);
          }}
        >
          {buckets.map((n, i) => (
            <button
              key={i}
              aria-label={range(i) + ", " + n + " incidents"}
              aria-pressed={point === i && pinned}
              tabIndex={i === (point ?? 0) ? 0 : -1}
              onFocus={() => setPoint(i)}
              onBlur={() => {
                setPoint(null);
                setPinned(false);
              }}
              onPointerEnter={(e) => {
                if (!pinned && e.pointerType === "mouse") setPoint(i);
              }}
              onClick={() => {
                setPoint(i);
                setPinned(!pinned || point !== i);
              }}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  setPoint(null);
                  setPinned(false);
                  e.currentTarget.blur();
                }
                const offset =
                  e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
                if (offset) {
                  e.preventDefault();
                  (
                    e.currentTarget.parentElement?.children[i + offset] as
                      | HTMLElement
                      | undefined
                  )?.focus();
                }
              }}
            />
          ))}
        </div>
        {point !== null && (
          <div className="marker" style={{ left: x(point) / 8 + "%" }}>
            <span
              className="dot"
              style={{ top: y(buckets[point]) / 1.8 + "%" }}
            />
            <div className={"tooltip " + (point < 10 ? "after" : "before")}>
              <b>
                {buckets[point]}{" "}
                {buckets[point] === 1 ? "incident" : "incidents"}
              </b>
              {range(point)}
            </div>
          </div>
        )}
      </div>
      <div className="axis">
        {[0, 6, 12, 18, 24].map((i) => (
          <span key={i}>{i === 24 ? "Now" : label(i)}</span>
        ))}
      </div>
    </article>
  );
}
