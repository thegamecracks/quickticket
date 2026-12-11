import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

import type { TicketsSoldPoint } from '../../api/model';
import { formatCalendarDate, formatCalendarDateShort, formatMonthShort, formatMonthYearShort } from '../../lib/general';

/** Above this many daily points the chart buckets by month instead. */
const MONTHLY_THRESHOLD = 90;

type SeriesPoint = {
  /** Stable React key: the point's date, or the first of a month. */
  key: string;
  /** Short axis label, e.g. `Nov 12` for a day and `Nov` for a month. */
  label: string;
  /** Full label for the tooltip, e.g. `Nov 12, 2026`. */
  full: string;
  tickets_sold: number;
};

function dailySeries(points: TicketsSoldPoint[]): SeriesPoint[] {
  return points.map((point) => ({
    key: point.date,
    label: formatCalendarDateShort(point.date),
    full: formatCalendarDate(point.date),
    tickets_sold: point.tickets_sold,
  }));
}

/**
 * Sum daily points into one bar per calendar month. Year-qualified labels
 * appear only when the window straddles a new year.
 */
function monthlySeries(points: TicketsSoldPoint[]): SeriesPoint[] {
  const totals = new Map<string, number>();
  for (const point of points) {
    const month = point.date.slice(0, 7);
    totals.set(month, (totals.get(month) ?? 0) + point.tickets_sold);
  }

  const months = [...totals.keys()].sort();
  const spansYears = new Set(months.map((month) => month.slice(0, 4))).size > 1;

  return months.map((month) => {
    const first = `${month}-01`;
    return {
      key: first,
      label: spansYears ? formatMonthYearShort(first) : formatMonthShort(first),
      full: formatMonthYearShort(first),
      tickets_sold: totals.get(month) ?? 0,
    };
  });
}

/**
 * Bar chart of ticket sales over time. Buckets with no sales stay on the axis
 * so a quiet stretch is visible. A table beside the graphic carries the same
 * numbers for assistive tech.
 */
export default function TicketsSoldChart({ points }: { points: TicketsSoldPoint[] }) {
  const monthly = points.length > MONTHLY_THRESHOLD;
  const series = monthly ? monthlySeries(points) : dailySeries(points);
  const bucket = monthly ? 'month' : 'day';

  if (series.length === 0) {
    return <p className="text-base-content/70">No ticket sales in this period.</p>;
  }

  return (
    <div>
      <div className="h-64 w-full sm:h-80">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={series} margin={{ top: 8, right: 4, bottom: 0, left: -8 }} accessibilityLayer>
            <CartesianGrid vertical={false} stroke="var(--color-base-content)" strokeOpacity={0.12} />
            <XAxis
              dataKey="label"
              axisLine={false}
              tickLine={false}
              minTickGap={16}
              tick={{ fill: 'var(--color-base-content)', fillOpacity: 0.7, fontSize: 11 }}
            />
            <YAxis
              allowDecimals={false}
              axisLine={false}
              tickLine={false}
              width={40}
              tick={{ fill: 'var(--color-base-content)', fillOpacity: 0.7, fontSize: 11 }}
            />
            <Tooltip
              cursor={{ fill: 'var(--color-base-content)', fillOpacity: 0.06 }}
              contentStyle={{
                backgroundColor: 'var(--color-base-100)',
                border: '1px solid var(--color-base-300)',
                borderRadius: 'var(--radius-box, 0.75rem)',
                color: 'var(--color-base-content)',
                fontSize: 12,
              }}
              labelStyle={{ color: 'var(--color-base-content)' }}
              labelFormatter={(_, payload) => {
                const point = payload?.[0]?.payload as SeriesPoint | undefined;
                return point?.full ?? '';
              }}
              formatter={(value) => [`${Number(value).toLocaleString('en-US')} tickets`, 'Sold']}
            />
            <Bar dataKey="tickets_sold" fill="var(--color-primary)" radius={[3, 3, 0, 0]} maxBarSize={32} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      {/* `sr-only` must sit on a div: a table treats height as a minimum, so the
          class would leave it full-height and stretch the page. */}
      <div className="sr-only">
        <table>
          <caption>Tickets sold per {bucket}</caption>
          <thead>
            <tr>
              <th>Date</th>
              <th>Tickets sold</th>
            </tr>
          </thead>
          <tbody>
            {series.map((point) => (
              <tr key={point.key}>
                <td>{point.full}</td>
                <td>{point.tickets_sold}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
