import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { formatBucket, formatCompact, formatFull } from "../lib/format";
import type { Interval } from "../lib/range";
import { labelIndexes, nearestIndex, niceTicks } from "../lib/scale";

interface Props {
  title: string;
  points: { t: string; value: number }[];
  interval: Interval;
}

const HEIGHT = 240;
const PAD = { top: 12, right: 12, bottom: 28, left: 44 };

/** One series over time: a 2px line over a faint area, with a crosshair that snaps to the
 * nearest bucket (pointer or arrow keys) and a table view so no value needs hovering. */
export function TimeChart({ title, points, interval }: Props) {
  const wrapper = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  const [active, setActive] = useState<number | null>(null);

  useEffect(() => {
    const element = wrapper.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(280, entry.contentRect.width)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const plotWidth = width - PAD.left - PAD.right;
  const plotHeight = HEIGHT - PAD.top - PAD.bottom;
  const ticks = niceTicks(Math.max(0, ...points.map((p) => p.value)));
  const top = ticks[ticks.length - 1] || 1;
  const x = (i: number) => PAD.left + (points.length <= 1 ? plotWidth / 2 : (i / (points.length - 1)) * plotWidth);
  const y = (v: number) => PAD.top + plotHeight - (v / top) * plotHeight;

  const line = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join("");
  const area = points.length ? `${line}L${x(points.length - 1)},${y(0)}L${x(0)},${y(0)}Z` : "";
  const labels = labelIndexes(points.length, Math.max(2, Math.floor(plotWidth / 90)));

  function onPointerMove(event: PointerEvent<SVGSVGElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    const scale = width / bounds.width;
    setActive(nearestIndex((event.clientX - bounds.left) * scale - PAD.left, plotWidth, points.length));
  }

  function onKeyDown(event: KeyboardEvent<SVGSVGElement>) {
    if (!points.length) return;
    const step = { ArrowLeft: -1, ArrowRight: 1, Home: -points.length, End: points.length }[event.key];
    if (step === undefined) return;
    event.preventDefault();
    setActive((current) => Math.min(points.length - 1, Math.max(0, (current ?? points.length - 1) + step)));
  }

  const point = active === null ? null : points[active];

  return (
    <figure className="chart">
      <div className="chart-plot" ref={wrapper}>
        <svg
          viewBox={`0 0 ${width} ${HEIGHT}`}
          width="100%"
          height={HEIGHT}
          role="img"
          aria-label={`${title}, ${points.length} ${interval === "hour" ? "hours" : "days"}. Use the arrow keys to read values.`}
          tabIndex={0}
          onPointerMove={onPointerMove}
          onPointerLeave={() => setActive(null)}
          onFocus={() => setActive(points.length - 1)}
          onBlur={() => setActive(null)}
          onKeyDown={onKeyDown}
        >
          {ticks.map((tick) => (
            <g key={tick}>
              <line className={tick === 0 ? "baseline" : "gridline"} x1={PAD.left} x2={width - PAD.right} y1={y(tick)} y2={y(tick)} />
              <text className="tick" x={PAD.left - 8} y={y(tick)} dy="0.32em" textAnchor="end">
                {formatCompact(tick)}
              </text>
            </g>
          ))}
          {labels.map((i) => (
            <text key={i} className="tick" x={x(i)} y={HEIGHT - 8} textAnchor="middle">
              {formatBucket(points[i].t, interval).replace(" UTC", "")}
            </text>
          ))}
          <path className="series-area" d={area} />
          <path className="series-line" d={line} />
          {point && active !== null && (
            <g>
              <line className="crosshair" x1={x(active)} x2={x(active)} y1={PAD.top} y2={y(0)} />
              <circle className="series-marker" cx={x(active)} cy={y(point.value)} r={4} />
            </g>
          )}
        </svg>
        {point && active !== null && (
          <div
            className="tooltip"
            style={{ left: `${(x(active) / width) * 100}%` }}
            data-flip={x(active) > width * 0.66 ? "" : undefined}
          >
            <strong>{formatFull(point.value)}</strong>
            <span>{formatBucket(point.t, interval)}</span>
          </div>
        )}
      </div>
      <details className="table-view">
        <summary>Show as a table</summary>
        <table>
          <thead>
            <tr>
              <th scope="col">{interval === "hour" ? "Hour (UTC)" : "Day (UTC)"}</th>
              <th scope="col">{title}</th>
            </tr>
          </thead>
          <tbody>
            {points.map((p) => (
              <tr key={p.t}>
                <td>{formatBucket(p.t, interval)}</td>
                <td className="num">{formatFull(p.value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
