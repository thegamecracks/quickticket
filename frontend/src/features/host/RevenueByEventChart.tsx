import { Area, AreaChart, ResponsiveContainer, YAxis } from 'recharts';

import { formatMoney } from '../../lib/general';
import { AXIS_TICK, CHART_MARGIN, ChartAxes, SERIES_COLORS } from './TicketsByEventChart';
import { amountKey, type EventSplits } from './ticketsByEvent';

/**
 * Compact axis labels: `$120` rather than `$120.00`, so a wide money range
 * doesn't crowd the plot. Divides by the currency's minor unit the same way
 * `formatMoney` does, so the two never disagree.
 */
function moneyAxisFormatter(currency: string | null) {
  if (!currency) {
    return (value: number) => value.toLocaleString('en-US');
  }

  const digits =
    new Intl.NumberFormat('en-US', { style: 'currency', currency }).resolvedOptions().maximumFractionDigits ?? 2;
  const compact = new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency,
    notation: 'compact',
    maximumFractionDigits: 1,
  });

  return (value: number) => compact.format(value / 10 ** digits);
}

/**
 * Money made per event over time as a stacked area chart: each band sits on the
 * bands below it, so the top edge is the period's running total and the height
 * of one band is that event's takings. Fed by the same `splitTicketsByEvent`
 * output as the ticket-count chart.
 */
export default function RevenueByEventChart({ splits }: { splits: EventSplits }) {
  if (splits.rows.length === 0) {
    return <p className="text-base-content/70">No money was taken in this period.</p>;
  }

  return (
    <div className="h-72 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={splits.rows} margin={CHART_MARGIN} stackOffset="none" accessibilityLayer>
          <ChartAxes
            band={false}
            format={(value) =>
              splits.currency
                ? formatMoney({ amount: value, currency: splits.currency })
                : value.toLocaleString('en-US')
            }
            yAxis={
              <YAxis
                axisLine={false}
                tickLine={false}
                width={56}
                tick={AXIS_TICK}
                tickFormatter={moneyAxisFormatter(splits.currency)}
              />
            }
          />
          {splits.events.map((event, index) => {
            const color = SERIES_COLORS[index % SERIES_COLORS.length];
            const dataKey = amountKey(event.id);
            return (
              <Area
                key={event.id}
                id={dataKey}
                dataKey={dataKey}
                name={event.name}
                // Linear, not monotone: each band is interpolated on its own, so a
                // spline can dip below the band beneath it between buckets and the
                // stack looks like crossing lines. Straight segments cannot.
                type="linear"
                stackId="revenue"
                stroke={color}
                strokeWidth={2}
                fill={color}
                fillOpacity={0.75}
                dot={false}
                activeDot={{ r: 4 }}
              />
            );
          })}
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
