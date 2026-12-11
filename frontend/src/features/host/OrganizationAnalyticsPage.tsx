import { Navigate, useLocation, useSearchParams } from 'react-router';

import { useGetOrganization, useGetTicketsSoldSeries, useProfileOrganizationMembers } from '../../api';
import PageLayout from '../../components/PageLayout';
import { SkeletonRows } from '../../components/Skeleton';
import { apiErrorStatus } from '../../lib/apiErrors';
import { useAuth } from '../../lib/auth';
import { formatCalendarDate } from '../../lib/general';
import { useEntityId } from '../../lib/useEntityId';
import { usePageTitle } from '../../lib/usePageTitle';
import TicketsSoldChart from './TicketsSoldChart';

/** Rolling window presets offered by the range control, in days. */
const DAY_RANGES = [7, 30, 90, 365] as const;
type DayRange = (typeof DAY_RANGES)[number];

const DEFAULT_DAYS: DayRange = 30;

/** The `?days=` value, falling back to the default for anything unsupported. */
function parseDays(value: string | null): DayRange {
  const days = Number(value);
  return (DAY_RANGES as readonly number[]).includes(days) ? (days as DayRange) : DEFAULT_DAYS;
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
 * Tickets sold for an organization the signed-in user administers: a total for
 * the period and one bar per day.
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
  const { user, login, isOrganizationAdministrator } = useAuth();
  const location = useLocation();

  // The provider derives `isOrganizationAdministrator` from these memberships, so
  // an unresolved query would read as "not an administrator" and show the
  // permission error before membership is known.
  const { isPending: membersPending } = useProfileOrganizationMembers({
    query: { enabled: user != null },
  });
  const canView = isOrganizationAdministrator(organizationId);

  const [searchParams, setSearchParams] = useSearchParams();
  const days = parseDays(searchParams.get('days'));

  const series = useGetTicketsSoldSeries({ organizationId }, { days }, { query: { enabled: canView } });
  const organization = useGetOrganization({ organizationId }, { query: { enabled: canView } });

  const selectDays = (next: DayRange) => {
    const params = new URLSearchParams(searchParams);
    if (next === DEFAULT_DAYS) {
      params.delete('days');
    } else {
      params.set('days', String(next));
    }
    setSearchParams(params, { replace: true });
  };

  const rangeControl = <DayRangeControl value={days} onChange={selectDays} />;

  usePageTitle('Analytics');

  if (user === undefined || (user != null && membersPending)) {
    return (
      <PageLayout fallbackTitle="Analytics" back={{ to: '/myOrganization' }}>
        <SkeletonRows rows={4} />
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

  // The backend enforces the same rule; this just avoids a doomed request.
  if (!canView) {
    return (
      <PageLayout fallbackTitle="Analytics" back={{ to: '/myOrganization' }}>
        <div role="alert" className="alert alert-error">
          Only an organizer of this organization can view its analytics.
        </div>
      </PageLayout>
    );
  }

  if (series.isPending) {
    return (
      <PageLayout fallbackTitle="Analytics" back={{ to: '/myOrganization' }} actions={rangeControl}>
        <SkeletonRows rows={4} />
      </PageLayout>
    );
  }

  const status = apiErrorStatus(series.error);

  if (series.isError || !series.data) {
    const message =
      status === 403
        ? 'Only an organizer of this organization can view its analytics.'
        : status === 404
          ? 'This organization could not be found.'
          : 'Unable to load analytics. Please try again later.';

    return (
      <PageLayout fallbackTitle="Analytics" back={{ to: '/myOrganization' }} actions={rangeControl}>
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

  const { metadata, summary, points } = series.data;

  return (
    <PageLayout title="Analytics" back={{ to: '/myOrganization' }} actions={rangeControl}>
      <div className="space-y-10">
        {organization.data && <p className="-mt-2 text-base-content/70">{organization.data.display_name}</p>}

        <section className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm">
          <h2 className="text-sm font-medium text-base-content/70">Tickets sold</h2>
          <p className="mt-1 text-3xl font-bold tabular-nums">{summary.tickets_sold.toLocaleString('en-US')}</p>
          <p className="mt-1 text-sm text-base-content/70">
            {formatCalendarDate(metadata.starts_at)} - {formatCalendarDate(metadata.ends_at)}
          </p>
        </section>

        <section className="space-y-4">
          <h2 className="text-lg font-semibold">Tickets sold over time</h2>
          {summary.tickets_sold === 0 && <p className="text-base-content/70">No tickets were sold in this period.</p>}
          <div className="rounded-xl border border-base-300 bg-base-100 p-4 shadow-sm sm:p-6">
            <TicketsSoldChart points={points} />
          </div>
        </section>
      </div>
    </PageLayout>
  );
}
