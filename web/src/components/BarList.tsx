import type { Breakdown } from "../api";
import { formatDimensionValue, formatFull } from "../lib/format";

interface Props {
  title: string;
  breakdown: Breakdown | null;
}

/** A ranked list with an inline bar per row: every label and value is printed, so the bar
 * only adds the at-a-glance proportion (one hue: these are magnitudes, not identities). */
export function BarList({ title, breakdown }: Props) {
  const rows = breakdown?.rows ?? [];
  const max = Math.max(1, ...rows.map((row) => row.pageviews));
  return (
    <section className="card bar-list" aria-label={title}>
      <header className="bar-list-header">
        <h3>{title}</h3>
        <span className="column-label">Pageviews</span>
      </header>
      {rows.length === 0 ? (
        <p className="empty">No pageviews in this range.</p>
      ) : (
        <ol>
          {rows.map((row) => {
            const label = formatDimensionValue(breakdown?.dimension ?? "", row.value);
            return (
              <li key={label} title={`${label}: ${formatFull(row.pageviews)} pageviews, ${formatFull(row.visitors)} visitors`}>
                <span className="bar" style={{ width: `${(row.pageviews / max) * 100}%` }} aria-hidden="true" />
                <span className="bar-label">{label}</span>
                <span className="bar-value">{formatFull(row.pageviews)}</span>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
