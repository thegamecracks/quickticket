import axios from 'axios';
import { useEffect, useState } from 'react';
import { useLocation, useParams } from 'react-router';
import PageLayout from '../../components/PageLayout';
import { SkeletonRows } from '../../components/Skeleton';
import { api } from '../../lib/api';
import { useAuth } from '../../lib/auth';
import { formatCalendarDate, formatMoney } from '../../lib/general';
import { isOrganizationAdministrator } from '../account/types';
import type { OrganizationResponse, TicketsSoldAnalytics } from '../organizations/types';
import TicketsSoldChart from './TicketsSoldChart';

const STRIPE_PAYMENTS_URL = 'https://dashboard.stripe.com/payments';

type AnalyticsError = 'forbidden' | 'missing' | 'load';

/**
 * Organization analytics for the organizer who owns it: tickets sold per day
 * over the last month, earnings from those tickets, and a link to Stripe for
 * payouts and fees.
 */
export default function OrganizationAnalyticsPage() {
  const { id } = useParams<{ id: string }>();
  const { user, login } = useAuth();
  const location = useLocation();

  const canView = isOrganizationAdministrator(user, id ?? '');
  const [analytics, setAnalytics] = useState<{ id: string; data: TicketsSoldAnalytics } | null>(null);
  const [orgName, setOrgName] = useState<{ id: string; name: string } | null>(null);
  const [error, setError] = useState<{ id: string; kind: AnalyticsError } | null>(null);

  useEffect(() => {
    if (!id || !canView) return;

    let active = true;

    const load = async () => {
      try {
        const [analyticsResponse, organizationResponse] = await Promise.all([
          api.get<TicketsSoldAnalytics>(`/organizations/${id}/analytics/tickets-sold`),
          api.get<OrganizationResponse>(`/organizations/${id}`).catch(() => null),
        ]);
        if (!active) return;

        setAnalytics({ id, data: analyticsResponse.data });
        setOrgName(organizationResponse ? { id, name: organizationResponse.data.display_name } : null);
        setError(null);
      } catch (requestError) {
        if (!active) return;

        setAnalytics(null);
        setOrgName(null);
        if (axios.isAxiosError(requestError) && requestError.response?.status === 403) {
          setError({ id, kind: 'forbidden' });
        } else if (axios.isAxiosError(requestError) && requestError.response?.status === 404) {
          setError({ id, kind: 'missing' });
        } else {
          setError({ id, kind: 'load' });
        }
      }
    };

    void load();

    return () => {
      active = false;
    };
  }, [id, canView]);

  const signIn = () => {
    login(`${window.location.origin}${location.pathname}`);
  };

  const visible = analytics && analytics.id === id ? analytics.data : null;
  const visibleName = orgName && orgName.id === id ? orgName.name : null;
  const activeError = error && error.id === id ? error.kind : null;
  const dayCount = visible?.points.length ?? 0;

  return (
    <PageLayout title="Analytics" back={{ to: '/myOrganization' }}>
      {user === undefined && <SkeletonRows rows={4} />}

      {user === null && (
        <div className="rounded-xl border border-base-300 bg-base-200 px-6 py-12 text-center">
          <h2 className="text-xl font-semibold">Sign in to view analytics</h2>
          <p className="mt-2 text-base-content/70">
            Only an organizer can view an organization's ticket sales and earnings.
          </p>
          <button type="button" className="btn btn-primary mt-5" onClick={signIn}>
            Sign in
          </button>
        </div>
      )}

      {user && !id && (
        <div role="alert" className="alert alert-error">
          This organization could not be found.
        </div>
      )}

      {user && id && !canView && (
        <div role="alert" className="alert alert-error">
          Only an organizer of this organization can view its analytics.
        </div>
      )}

      {canView && activeError === 'forbidden' && (
        <div role="alert" className="alert alert-error">
          Only an organizer of this organization can view its analytics.
        </div>
      )}

      {canView && activeError === 'missing' && (
        <div role="alert" className="alert alert-error">
          This organization could not be found.
        </div>
      )}

      {canView && activeError === 'load' && (
        <div role="alert" className="alert alert-error">
          Unable to load analytics. Please try again later.
        </div>
      )}

      {canView && !visible && !activeError && <SkeletonRows rows={4} />}

      {visible && (
        <div className="space-y-10">
          {visibleName && <p className="-mt-2 text-base-content/70">{visibleName}</p>}

          <div className="grid gap-4 sm:grid-cols-2">
            <section className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm">
              <h2 className="text-sm font-medium text-base-content/70">Tickets sold</h2>
              <p className="mt-1 text-3xl font-bold tabular-nums">{visible.tickets_sold.toLocaleString('en-US')}</p>
              <p className="mt-1 text-sm text-base-content/70">
                {formatCalendarDate(visible.starts_on)} – {formatCalendarDate(visible.ends_on)}
              </p>
            </section>

            <section className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm">
              <h2 className="text-sm font-medium text-base-content/70">Earnings</h2>
              {visible.earnings.length === 0 ? (
                <p className="mt-1 text-2xl font-bold">None</p>
              ) : (
                <ul className="mt-1 space-y-1">
                  {visible.earnings.map((money) => (
                    <li key={money.currency} className="text-2xl font-bold tabular-nums">
                      {formatMoney(money)}
                    </li>
                  ))}
                </ul>
              )}
              <p className="mt-2 text-sm text-base-content/70">
                What attendees paid for tickets. Payouts, refunds, and fees are in Stripe.
              </p>
              <a href={STRIPE_PAYMENTS_URL} target="_blank" rel="noopener noreferrer" className="btn btn-outline mt-4">
                View earnings in Stripe
                <span className="sr-only"> (opens in a new tab)</span>
              </a>
            </section>
          </div>

          <section className="space-y-4">
            <div>
              <h2 className="text-lg font-semibold">Tickets sold over time</h2>
              <p className="text-sm text-base-content/70">
                {dayCount === 0 ? 'No daily totals yet.' : `Each bar is one day, ${dayCount} days in all.`}
              </p>
            </div>
            {visible.tickets_sold === 0 && <p className="text-base-content/70">No tickets were sold in this period.</p>}
            <div className="rounded-xl border border-base-300 bg-base-100 p-4 shadow-sm sm:p-6">
              <TicketsSoldChart points={visible.points} />
            </div>
          </section>
        </div>
      )}
    </PageLayout>
  );
}
