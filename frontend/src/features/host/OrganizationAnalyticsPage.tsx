import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { Navigate, useLocation, useSearchParams } from 'react-router';

import { getGetTicketsQueryKey, getTickets, useGetOrganization, useGetTicketsSoldSeries } from '../../api';
import type { TicketRead } from '../../api/model';
import PageLayout from '../../components/PageLayout';
import { apiErrorStatus } from '../../lib/apiErrors';
import { useAuth } from '../../lib/auth';
import { formatCalendarDate, formatMoney } from '../../lib/general';
import { useEntityId } from '../../lib/useEntityId';
import { usePageTitle } from '../../lib/usePageTitle';
import RevenueByEventChart from './RevenueByEventChart';
import TicketsByEventChart from './TicketsByEventChart';
import { bucketForDays, splitTicketsByEvent } from './ticketsByEvent';

/** The tickets route caps a page at 10; a window is read a page at a time. */
const TICKETS_PAGE_SIZE = 10;
/** Stop paging after this many tickets so a huge organizer cannot hang the tab. */
const MAX_TICKETS = 2000;

/** Rolling window presets offered by each chart's range control, in days. */
const DAY_RANGES = [7, 30, 90, 365] as const;
type DayRange = (typeof DAY_RANGES)[number];

const DEFAULT_DAYS: DayRange = 30;

const DAY_MS = 86_400_000;

/** A query-string day count, falling back for anything unsupported. */
function parseDays(value: string | null): DayRange {
  const days = Number(value);
  return (DAY_RANGES as readonly number[]).includes(days) ? (days as DayRange) : DEFAULT_DAYS;
}

/**
 * First instant inside a window of `days` that ends tomorrow, mirroring the
 * backend's rolling period so client-side counts match the totals series.
 */
function windowStart(days: number, now: Date = new Date()): number {
  const end = new Date(now);
  end.setUTCHours(0, 0, 0, 0);
  end.setUTCDate(end.getUTCDate() + 1);
  return end.getTime() - days * DAY_MS;
}

/** Segmented control choosing how much history to chart. */
function DayRangeControl({ value, onChange }: { value: DayRange; onChange: (days: DayRange) => void }) {
  return (
    <fieldset className="join">
      <legend className="sr-only">Time range</legend>
      {DAY_RANGES.map((days) => (
        <button
          key={days}
          type="button"
          className={`btn btn-sm join-item ${days === value ? 'btn-active btn-primary' : ''}`}
          aria-pressed={days === value}
          onClick={() => onChange(days)}
        >
          {days}d
        </button>
      ))}
    </fieldset>
  );
}

/**
 * Tickets sold and money made for an organization the signed-in user
 * administers, each chart with its own time range.
 */
export default function OrganizationAnalyticsPage() {
  const organizationId = useEntityId();
  // The route is /organization/:id/analytics, so this only redirects on a malformed URL.
  if (!organizationId) {
    return <Navigate to="/myOrganization" replace />;
  }
  return <OrganizationAnalyticsView organizationId={organizationId} />;
}

function OrganizationAnalyticsView({ organizationId }: { organizationId: string }) {
  const { user, login } = useAuth();
  const location = useLocation();

  // Queries run as soon as we know someone is signed in. Membership is only
  // known once the memberships query resolves, so gating on it here would
  // report "not an organizer" during a reload or a failed membership fetch;
  // the backend's OWNER check is the real authority, so let it answer.
  const enabled = user != null;

  const [searchParams, setSearchParams] = useSearchParams();
  const ticketDays = parseDays(searchParams.get('days'));
  const moneyDays = parseDays(searchParams.get('revenueDays'));

  const setRange = (param: 'days' | 'revenueDays', next: DayRange) => {
    const params = new URLSearchParams(searchParams);
    if (next === DEFAULT_DAYS) {
      params.delete(param);
    } else {
      params.set(param, String(next));
    }
    setSearchParams(params, { replace: true });
  };

  const series = useGetTicketsSoldSeries({ organizationId }, { days: ticketDays }, { query: { enabled } });
  const organization = useGetOrganization({ organizationId }, { query: { enabled } });

  // One ticket read serves both charts: it covers the wider of the two windows,
  // and each chart drops the tickets outside its own range below.
  const widestDays = Math.max(ticketDays, moneyDays);
  const bounds = useMemo(() => {
    const start = windowStart(widestDays);
    return { after: new Date(start).toISOString(), before: new Date(start + widestDays * DAY_MS).toISOString() };
  }, [widestDays]);

  const ticketsQuery = useQuery({
    queryKey: getGetTicketsQueryKey({ organization_id: organizationId, ...bounds }),
    queryFn: async ({ signal }) => {
      const tickets: TicketRead[] = [];
      let next: string | null = null;

      while (tickets.length < MAX_TICKETS) {
        const response = await getTickets(
          { organization_id: organizationId, ...bounds, limit: TICKETS_PAGE_SIZE, next },
          signal,
        );
        tickets.push(...response.items);
        next = response.next;
        if (next === null) break;
      }

      return tickets;
    },
    enabled,
  });

  const ticketsWithin = useMemo(
    () => (days: number) => {
      const from = windowStart(days);
      return (ticketsQuery.data ?? []).filter((ticket) => Date.parse(ticket.created_at) >= from);
    },
    [ticketsQuery.data],
  );

  const ticketSplits = useMemo(
    () => splitTicketsByEvent(ticketsWithin(ticketDays), bucketForDays(ticketDays)),
    [ticketsWithin, ticketDays],
  );
  const moneySplits = useMemo(
    () => splitTicketsByEvent(ticketsWithin(moneyDays), bucketForDays(moneyDays)),
    [ticketsWithin, moneyDays],
  );

  usePageTitle('Analytics');

  if (user === undefined) {
    return (
      <PageLayout fallbackTitle="Analytics" back={{ to: '/myOrganization' }}>
        <AnalyticsSkeleton />
      </PageLayout>
    );
  }

  if (!user) {
    return (
      <PageLayout fallbackTitle="Analytics" back={{ to: '/myOrganization' }}>
        <div className="rounded-xl border border-base-300 bg-base-200 px-6 py-12 text-center">
          <h2 className="text-xl font-semibold">Sign in to view analytics</h2>
          <p className="mt-2 text-base-content/70">Only an organizer can view an organization's ticket sales.</p>
          <button
            type="button"
            className="btn btn-primary mt-5"
            onClick={() => login(`${window.location.origin}${location.pathname}`)}
          >
            Sign in
          </button>
        </div>
      </PageLayout>
    );
  }

  const status = apiErrorStatus(series.error);

  if (series.isError || (!series.isPending && !series.data)) {
    const message =
      status === 403
        ? 'Only an organizer of this organization can view its analytics.'
        : status === 404
          ? 'This organization could not be found.'
          : 'Unable to load analytics. Please try again later.';

    return (
      <PageLayout fallbackTitle="Analytics" back={{ to: '/myOrganization' }}>
        <div role="alert" className="alert alert-error">
          {message}
        </div>
        {status !== 403 && status !== 404 && (
          <button type="button" className="btn btn-primary mt-4" onClick={() => void series.refetch()}>
            Try again
          </button>
        )}
      </PageLayout>
    );
  }

  if (series.isPending) {
    return (
      <PageLayout fallbackTitle="Analytics" back={{ to: '/myOrganization' }}>
        <AnalyticsSkeleton />
      </PageLayout>
    );
  }

  const { metadata, summary } = series.data;

  // Revenue for the counts window, summed the same way the money chart sums:
  // one currency only, so mixed-currency windows are flagged instead of added.
  const revenue = ticketSplits.events.reduce((total, event) => total + event.revenue, 0);
  const revenueText = ticketSplits.currency
    ? formatMoney({ amount: revenue, currency: ticketSplits.currency })
    : '\u2014';

  const chartBody = (failure: string, chart: React.ReactNode) =>
    ticketsQuery.isPending ? (
      <ChartSkeleton />
    ) : ticketsQuery.isError ? (
      <p className="text-base-content/70">{failure}</p>
    ) : (
      <div className="rounded-xl border border-base-300 bg-base-100 p-4 shadow-sm sm:p-6">{chart}</div>
    );

  return (
    <PageLayout title="Analytics" back={{ to: '/myOrganization' }}>
      <div className="space-y-10">
        {organization.data && <p className="-mt-2 text-base-content/70">{organization.data.display_name}</p>}

        <div className="grid gap-4 sm:grid-cols-2">
          <section className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm">
            <h2 className="text-sm font-medium text-base-content/70">Tickets sold</h2>
            <p className="mt-1 text-3xl font-bold tabular-nums">{summary.tickets_sold.toLocaleString('en-US')}</p>
            <p className="mt-1 text-sm text-base-content/70">
              {formatCalendarDate(metadata.starts_at)} - {formatCalendarDate(metadata.ends_at)}
            </p>
          </section>

          <section className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm">
            <h2 className="text-sm font-medium text-base-content/70">Revenue</h2>
            {ticketsQuery.isPending ? (
              <div className="skeleton mt-2 h-8 w-28" aria-hidden="true" />
            ) : (
              <p className="mt-1 text-3xl font-bold tabular-nums">{revenueText}</p>
            )}
            <p className="mt-1 text-sm text-base-content/70">
              {formatCalendarDate(metadata.starts_at)} - {formatCalendarDate(metadata.ends_at)}
            </p>
            {ticketSplits.mixedCurrencies && (
              <p className="mt-1 text-xs text-base-content/60">
                {ticketSplits.currency} tickets only; other currencies are not added in.
              </p>
            )}
          </section>
        </div>

        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-semibold">Tickets sold over time</h2>
            <DayRangeControl value={ticketDays} onChange={(days) => setRange('days', days)} />
          </div>
          {chartBody('Unable to split ticket sales by event.', <TicketsByEventChart splits={ticketSplits} />)}
        </section>

        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-semibold">Revenue over time</h2>
            <DayRangeControl value={moneyDays} onChange={(days) => setRange('revenueDays', days)} />
          </div>
          {moneySplits.mixedCurrencies && (
            <p className="text-sm text-base-content/70">
              Only {moneySplits.currency} tickets are summed. Other currencies are counted in the chart above but not
              added to this one.
            </p>
          )}
          {chartBody('Unable to show money made per event.', <RevenueByEventChart splits={moneySplits} />)}
        </section>
      </div>
    </PageLayout>
  );
}

/** Mirrors the analytics page: two stat cards and the two chart sections. */
function AnalyticsSkeleton() {
  return (
    <div aria-live="polite">
      <span className="sr-only">Loading analytics...</span>
      <div className="space-y-10" aria-hidden="true">
        <div className="skeleton -mt-2 h-5 w-48" />

        <div className="grid gap-4 sm:grid-cols-2">
          <StatCardSkeleton />
          <StatCardSkeleton />
        </div>

        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="skeleton h-6 w-48" />
            <div className="skeleton h-8 w-48 rounded-field" />
          </div>
          <ChartSkeleton />
        </section>

        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="skeleton h-6 w-44" />
            <div className="skeleton h-8 w-48 rounded-field" />
          </div>
          <ChartSkeleton />
        </section>
      </div>
    </div>
  );
}

/** One of the summary stat cards: label, big number, date range. */
function StatCardSkeleton() {
  return (
    <section className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm" aria-hidden="true">
      <div className="skeleton h-5 w-24" />
      <div className="skeleton mt-1 h-9 w-28" />
      <div className="skeleton mt-1 h-5 w-44" />
    </section>
  );
}

/** One chart card at the charts' fixed h-72 height. */
function ChartSkeleton() {
  return (
    <div className="rounded-xl border border-base-300 bg-base-100 p-4 shadow-sm sm:p-6" aria-hidden="true">
      <div className="skeleton h-72 w-full" />
    </div>
  );
}
