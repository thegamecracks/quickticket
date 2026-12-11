import type { ReactNode } from 'react';
import { Bar, BarChart, CartesianGrid, Legend, Rectangle, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

import { countKey, type EventSplits } from './ticketsByEvent';

/** Theme-token palette; wraps if there are more series than colors. */
export const SERIES_COLORS = [
  'var(--color-primary)',
  'var(--color-secondary)',
  'var(--color-accent)',
  'var(--color-info)',
  'var(--color-success)',
  'var(--color-warning)',
  'var(--color-neutral)',
];

export const CHART_MARGIN = { top: 8, right: 4, bottom: 0, left: -8 };
export const AXIS_TICK = { fill: 'var(--color-base-content)', fillOpacity: 0.7, fontSize: 11 };

type TooltipEntry = { name?: ReactNode; value?: number | string; color?: string; payload?: unknown };

type CompactTooltipProps = {
  active?: boolean;
  payload?: readonly TooltipEntry[];
  format: (value: number) => string;
  /** Word after "Total" in the footer, e.g. "tickets"; empty for money. */
  unit?: string;
};

/**
 * One compact tooltip for both charts: a row per event, then a total.
 *
 * Written by hand instead of using Recharts' default content because that
 * renders a `ul` with its own item padding, which spaces a short list far
 * apart, and because the total is not something the default can express.
 */
function CompactTooltip({ active, payload, format, unit }: CompactTooltipProps) {
  if (!active || !payload?.length) return null;

  const row = payload[0]?.payload as { full?: string } | undefined;
  const total = payload.reduce((sum, entry) => sum + Number(entry.value ?? 0), 0);

  return (
    <div className="rounded-box border border-base-300 bg-base-100 px-3 py-2 text-xs shadow-md">
      <p className="font-medium text-base-content">{row?.full}</p>
      <dl className="mt-1 space-y-0.5">
        {payload.map((entry) => (
          <div key={String(entry.name)} className="flex items-center gap-1.5">
            <span aria-hidden="true" className="size-2 shrink-0 rounded-full" style={{ background: entry.color }} />
            <dt className="text-base-content/70">{entry.name}</dt>
            <dd className="ml-auto tabular-nums text-base-content">{format(Number(entry.value ?? 0))}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-1 flex items-center gap-1.5 border-t border-base-300 pt-1">
        <dt className="font-medium text-base-content">{unit ? `Total ${unit}` : 'Total'}</dt>
        <dd className="ml-auto font-medium tabular-nums text-base-content">{format(total)}</dd>
      </div>
    </div>
  );
}

/** Axis labels and tooltip glue shared by the count and revenue charts. */
export function ChartAxes({
  yAxis,
  format,
  unit,
  band = true,
}: {
  yAxis: ReactNode;
  format: (value: number) => string;
  unit?: string;
  /** The hover band suits stacked bars; on stacked areas it muddies the fills. */
  band?: boolean;
}) {
  return (
    <>
      <CartesianGrid vertical={false} stroke="var(--color-base-content)" strokeOpacity={0.12} />
      <XAxis dataKey="label" axisLine={false} tickLine={false} minTickGap={16} tick={AXIS_TICK} />
      {yAxis}
      <Tooltip
        shared
        cursor={band ? <Rectangle fill="var(--color-base-content)" fillOpacity={0.08} /> : false}
        content={(props) => (
          <CompactTooltip {...(props as unknown as CompactTooltipProps)} format={format} unit={unit} />
        )}
      />
      <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12, paddingTop: 8 }} />
    </>
  );
}

export default function TicketsByEventChart({ splits }: { splits: EventSplits }) {
  if (splits.rows.length === 0) {
    return <p className="text-base-content/70">No tickets were sold in this period.</p>;
  }

  return (
    <div className="h-72 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={splits.rows} margin={CHART_MARGIN} barCategoryGap="20%" accessibilityLayer>
          <ChartAxes
            unit="tickets"
            format={(value) => value.toLocaleString('en-US')}
            yAxis={<YAxis allowDecimals={false} axisLine={false} tickLine={false} width={40} tick={AXIS_TICK} />}
          />
          {splits.events.map((event, index) => {
            const dataKey = countKey(event.id);
            return (
              <Bar
                key={event.id}
                id={dataKey}
                dataKey={dataKey}
                name={event.name}
                stackId="tickets"
                fill={SERIES_COLORS[index % SERIES_COLORS.length]}
                maxBarSize={32}
                // Only the top segment rounds, so the stack still reads as one bar.
                radius={index === splits.events.length - 1 ? [4, 4, 0, 0] : [0, 0, 0, 0]}
                // The hover band marks the bucket; highlighting one segment of the
                // stack would look like a sliver rather than a bar.
                activeBar={false}
              />
            );
          })}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
