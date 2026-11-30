import { formatCalendarDateShort } from '../../lib/general';
import type { TicketsSoldPoint } from '../organizations/types';

const WIDTH = 640;
const HEIGHT = 240;
const PAD_LEFT = 44;
const PAD_RIGHT = 12;
const PAD_TOP = 16;
const PAD_BOTTOM = 36;

/**
 * Bar chart of daily ticket sales. Days with no sales stay on the axis so a
 * quiet stretch is visible. A table beside the graphic carries the same numbers
 * for assistive tech.
 */
export default function TicketsSoldChart({ points }: { points: TicketsSoldPoint[] }) {
  if (points.length === 0) {
    return <p className="text-base-content/70">No ticket sales in this period.</p>;
  }

  const maxSold = Math.max(1, ...points.map((point) => point.tickets_sold));
  const plotWidth = WIDTH - PAD_LEFT - PAD_RIGHT;
  const plotHeight = HEIGHT - PAD_TOP - PAD_BOTTOM;
  const slot = plotWidth / points.length;
  const barWidth = Math.max(2, slot * 0.62);
  const yFor = (count: number) => PAD_TOP + plotHeight - (count / maxSold) * plotHeight;
  const ticks = [...new Set([0, Math.round(maxSold / 2), maxSold])];
  const first = points[0];
  const last = points[points.length - 1];

  return (
    <div>
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={
          first && last
            ? `Tickets sold per day from ${formatCalendarDateShort(first.date)} to ${formatCalendarDateShort(last.date)}`
            : 'Tickets sold per day'
        }
        className="h-auto w-full text-base-content/60"
      >
        {ticks.map((tick) => (
          <g key={tick}>
            <line
              x1={PAD_LEFT}
              x2={WIDTH - PAD_RIGHT}
              y1={yFor(tick)}
              y2={yFor(tick)}
              stroke="currentColor"
              strokeWidth={1}
              className="text-base-content/15"
            />
            <text
              x={PAD_LEFT - 8}
              y={yFor(tick)}
              textAnchor="end"
              dominantBaseline="middle"
              fill="currentColor"
              fontSize={11}
            >
              {tick}
            </text>
          </g>
        ))}
        {points.map((point, index) => {
          const x = PAD_LEFT + index * slot + (slot - barWidth) / 2;
          const lastIndex = points.length - 1;
          const showLabel = index === lastIndex || (index % 7 === 0 && lastIndex - index > 3);
          const barHeight = point.tickets_sold === 0 ? 0 : Math.max(2, yFor(0) - yFor(point.tickets_sold));
          const y = yFor(0) - barHeight;
          const label = `${formatCalendarDateShort(point.date)}: ${point.tickets_sold} tickets`;
          return (
            <g key={point.date}>
              <rect x={x} y={PAD_TOP} width={barWidth} height={plotHeight} fill="transparent">
                <title>{label}</title>
              </rect>
              {point.tickets_sold > 0 && (
                <rect x={x} y={y} width={barWidth} height={barHeight} rx={2} className="fill-primary">
                  <title>{label}</title>
                </rect>
              )}
              {showLabel && (
                <text x={x + barWidth / 2} y={HEIGHT - 12} textAnchor="middle" fill="currentColor" fontSize={11}>
                  {formatCalendarDateShort(point.date)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <table className="sr-only">
        <caption>
          Tickets sold per day
          {first && last ? ` from ${formatCalendarDateShort(first.date)} to ${formatCalendarDateShort(last.date)}` : ''}
        </caption>
        <thead>
          <tr>
            <th>Date</th>
            <th>Tickets sold</th>
          </tr>
        </thead>
        <tbody>
          {points.map((point) => (
            <tr key={point.date}>
              <td>{formatCalendarDateShort(point.date)}</td>
              <td>{point.tickets_sold}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
