import type { Currency, TicketRead } from '../../api/model';
import { formatCalendarDate, formatCalendarDateShort, formatMonthShort, formatMonthYearShort } from '../../lib/general';

/** Granularity the per-event splits are grouped by. */
export type SplitBucket = 'day' | 'month';

/** Above this window the splits group by month, matching the totals chart. */
export const MONTHLY_THRESHOLD_DAYS = 90;

export function bucketForDays(days: number): SplitBucket {
  return days > MONTHLY_THRESHOLD_DAYS ? 'month' : 'day';
}

/** Key of the folded bucket that collects every event past the top few. */
export const OTHER_EVENT_ID = 'other';

/** How many events get their own stack/series before the rest are folded. */
const TOP_EVENTS = 6;

export type EventSplit = {
  id: string;
  name: string;
  /** Tickets sold for this event in the window. */
  total: number;
  /** Money taken for those tickets, in the split's `currency` minor units. */
  revenue: number;
};

/**
 * Data keys for one series, flat on the row because Recharts resolves stacked
 * values by series `id`, not by `dataKey` — a dotted path would read as zero.
 */
export const countKey = (eventId: string) => `count_${eventId}`;
export const amountKey = (eventId: string) => `amount_${eventId}`;

export type SplitRow = {
  /** Bucket key: `YYYY-MM-DD` for days, `YYYY-MM` for months. */
  key: string;
  /** Short axis label, e.g. `Nov 12` or `Nov`. */
  label: string;
  /** Full label for tooltips, e.g. `Nov 12, 2026`. */
  full: string;
  /** Tickets across every event in this bucket. */
  total: number;
  /** Tickets per event ID (plus the folded bucket), the count chart's data keys. */
  counts: Record<string, number>;
  /** Money per event ID, the revenue chart's data keys. */
  amounts: Record<string, number>;
  /** The same two maps flattened by `countKey`/`amountKey`, for Recharts. */
  [flatKey: string]: unknown;
};

export type EventSplits = {
  events: EventSplit[];
  rows: SplitRow[];
  /** The currency every `revenue`/`amounts` figure is expressed in. */
  currency: Currency | null;
  /** True when the window holds tickets in more than one currency. */
  mixedCurrencies: boolean;
};

const dayKey = (isoDate: string) => isoDate.slice(0, 10);
const monthKey = (isoDate: string) => isoDate.slice(0, 7);

/**
 * Split tickets sold into one count and one revenue figure per event per bucket,
 * for stacked bar and stacked line charts.
 *
 * Events rank by tickets sold; everything past the top few folds into a single
 * "Other" bucket so a long tail cannot produce twenty indistinguishable colors.
 * Buckets with no sales are absent: the caller's window is what the totals
 * chart already zero-fills, and a stack of zeroes adds nothing.
 *
 * Revenue only ever adds tickets of the window's dominant currency together;
 * mixing minor units across currencies would produce a meaningless number, so
 * other currencies are counted but not summed, and `mixedCurrencies` flags it.
 */
export function splitTicketsByEvent(
  tickets: Pick<TicketRead, 'created_at' | 'event' | 'paid_cost'>[],
  bucket: SplitBucket,
): EventSplits {
  type Tally = {
    name: string;
    total: number;
    revenue: number;
    byBucket: Map<string, number>;
    byBucketAmount: Map<string, number>;
  };

  const currencyCounts = new Map<Currency, number>();
  for (const ticket of tickets) {
    const currency = ticket.paid_cost.currency;
    currencyCounts.set(currency, (currencyCounts.get(currency) ?? 0) + 1);
  }

  const currency =
    [...currencyCounts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0]?.[0] ?? null;

  const tallies = new Map<string, Tally>();
  const bucketKeys = new Set<string>();
  const years = new Set<string>();

  for (const ticket of tickets) {
    const { id, display_name } = ticket.event;
    const key = bucket === 'month' ? monthKey(ticket.created_at) : dayKey(ticket.created_at);

    bucketKeys.add(key);
    years.add(key.slice(0, 4));

    const tally = tallies.get(id) ?? {
      name: display_name,
      total: 0,
      revenue: 0,
      byBucket: new Map<string, number>(),
      byBucketAmount: new Map<string, number>(),
    };

    tally.total += 1;
    tally.byBucket.set(key, (tally.byBucket.get(key) ?? 0) + 1);

    if (ticket.paid_cost.currency === currency) {
      tally.revenue += ticket.paid_cost.amount;
      tally.byBucketAmount.set(key, (tally.byBucketAmount.get(key) ?? 0) + ticket.paid_cost.amount);
    }

    tallies.set(id, tally);
  }

  const ranked = [...tallies.entries()].sort((a, b) => b[1].total - a[1].total || a[1].name.localeCompare(b[1].name));
  const kept = ranked.slice(0, TOP_EVENTS);
  const folded = ranked.slice(TOP_EVENTS);

  const events: EventSplit[] = kept.map(([id, tally]) => ({
    id,
    name: tally.name,
    total: tally.total,
    revenue: tally.revenue,
  }));

  if (folded.length > 0) {
    events.push({
      id: OTHER_EVENT_ID,
      name: `Other (${folded.length})`,
      total: folded.reduce((sum, [, tally]) => sum + tally.total, 0),
      revenue: folded.reduce((sum, [, tally]) => sum + tally.revenue, 0),
    });
  }

  const spansYears = years.size > 1;

  const rows: SplitRow[] = [...bucketKeys].sort().map((key) => {
    const counts: Record<string, number> = {};
    const amounts: Record<string, number> = {};
    const flat: Record<string, number> = {};
    let total = 0;

    for (const [id, tally] of kept) {
      const count = tally.byBucket.get(key) ?? 0;
      counts[id] = count;
      amounts[id] = tally.byBucketAmount.get(key) ?? 0;
      total += count;
    }

    if (folded.length > 0) {
      counts[OTHER_EVENT_ID] = folded.reduce((sum, [, tally]) => sum + (tally.byBucket.get(key) ?? 0), 0);
      amounts[OTHER_EVENT_ID] = folded.reduce((sum, [, tally]) => sum + (tally.byBucketAmount.get(key) ?? 0), 0);
      total += counts[OTHER_EVENT_ID] ?? 0;
    }

    for (const [id, count] of Object.entries(counts)) {
      flat[countKey(id)] = count;
      flat[amountKey(id)] = amounts[id] ?? 0;
    }

    const isoDate = bucket === 'month' ? `${key}-01` : key;
    return {
      ...flat,
      key,
      label:
        bucket === 'month'
          ? spansYears
            ? formatMonthYearShort(isoDate)
            : formatMonthShort(isoDate)
          : formatCalendarDateShort(isoDate),
      full: bucket === 'month' ? formatMonthYearShort(isoDate) : formatCalendarDate(isoDate),
      total,
      counts,
      amounts,
    };
  });

  return { events, rows, currency, mixedCurrencies: currencyCounts.size > 1 };
}
