import { useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { QRCodeSVG } from 'qrcode.react';
import { type ReactNode, useEffect, useState } from 'react';
import { Navigate } from 'react-router';
import { getGetTicketQueryKey, useCheckInTicket, useGetTicket } from '../../api';
import type { TicketRead } from '../../api/model';
import NavigateBackBtn from '../../components/NavigateBack';
import PageLayout from '../../components/PageLayout';
import SkeletonImage from '../../components/SkeletonImage';
import { apiErrorStatus, formatApiError } from '../../lib/apiErrors';
import { useAuth } from '../../lib/auth';
import { ticketPath } from '../../lib/entityPaths';
import { calcTimeMediumRange, formatDateLong, formatDateLongAndTimeShort, formatMoney } from '../../lib/general';
import { EVENT_PLACEHOLDER, thumbnailUrl } from '../../lib/images';
import { useEntityId } from '../../lib/useEntityId';
import { usePageTitle } from '../../lib/usePageTitle';
import { checkInState } from './checkInState';

export default function TicketDetailPage() {
  const id = useEntityId();
  // The route is /myTickets/:id, so this only redirects on a malformed URL.
  if (!id) {
    return <Navigate to="/myTickets" replace />;
  }
  return <TicketDetailView ticketId={id} />;
}

function TicketDetailView({ ticketId }: { ticketId: string }) {
  const { data: ticket, isPending, isError, error, refetch } = useGetTicket({ ticketId });
  usePageTitle(ticket?.event.display_name ?? 'Ticket');

  if (isPending) {
    return (
      <TicketShell>
        <TicketSkeleton />
      </TicketShell>
    );
  }

  if (isError || !ticket) {
    // A 404 covers both a ticket that no longer exists and one the caller may
    // not see, which the API deliberately does not distinguish.
    const notFound = axios.isAxiosError(error) && error.response?.status === 404;
    const message = notFound
      ? 'This ticket does not exist, or you do not have access to it.'
      : 'Could not load this ticket.';

    return (
      <PageLayout title="Ticket" back={{ to: '/myTickets' }}>
        <p className="text-base-content/70">{message}</p>
        <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
          Try again
        </button>
      </PageLayout>
    );
  }

  return (
    <TicketShell>
      <TicketCard ticket={ticket} />
    </TicketShell>
  );
}

/** The header stays above the ticket object so both share one centered column. */
function TicketShell({ children }: { children: ReactNode }) {
  return (
    <PageLayout>
      <div className="mx-auto w-full max-w-md">
        <div className="mb-4 flex min-w-0 items-center gap-1">
          <NavigateBackBtn to="/myTickets" />
          <h1 className="truncate text-3xl font-bold">Ticket</h1>
        </div>
        {children}
      </div>
    </PageLayout>
  );
}

/** The admission ticket itself: poster, event details, and a scannable stub. */
function TicketCard({ ticket }: { ticket: TicketRead }) {
  // The QR links to this ticket page (#46); rolling codes may replace it later
  // (#152), but the payload stays a link the door can open.
  const ticketUrl = `${window.location.origin}${ticketPath(ticket.id)}`;

  // Only the attendee holding the ticket and the event's organizers can open
  // this page (the API's visibility filter), so a viewer who is not the holder
  // is an organizer and gets the check-in controls (#179). An organizer who
  // bought their own ticket sees the attendee view; the API remains the
  // authority on who may actually check in.
  const { user } = useAuth();
  const isOrganizer = user != null && ticket.user.id !== user.id;

  return (
    <div className="w-full overflow-hidden rounded-box border border-base-300 bg-base-200 shadow-sm">
      <figure>
        <SkeletonImage
          sources={[thumbnailUrl('events', ticket.event.id), EVENT_PLACEHOLDER]}
          alt={ticket.event.display_name}
          className="h-36 w-full object-cover"
        />
      </figure>

      <div className="space-y-1 p-6">
        <h2 className="text-xl font-bold">{ticket.event.display_name}</h2>
        <p>{formatDateLong(ticket.event.starts_at)}</p>
        <p>{calcTimeMediumRange(ticket.event.starts_at, ticket.event.ends_at)}</p>
      </div>

      <div className="flex flex-col items-center gap-3 border-t border-base-content/10 p-6">
        {/* A white tile keeps the code scannable in every theme. */}
        <div className="rounded-lg bg-white p-3">
          <QRCodeSVG value={ticketUrl} size={152} title={`QR code linking to ticket ${ticket.id}`} />
        </div>
        <CheckInSlot ticket={ticket} isOrganizer={isOrganizer} />
        <p className="flex items-baseline gap-2">
          <span className="text-sm text-muted">Paid</span>
          <span className="text-xl font-semibold tabular-nums">{formatMoney(ticket.paid_cost)}</span>
        </p>
      </div>

      <p className="px-6 pb-5 text-center text-xs text-muted break-all">
        Ticket <span className="font-mono">{ticket.id}</span>
      </p>
    </div>
  );
}

/** The caption under the QR code: what the door does next. */
function CheckInSlot({ ticket, isOrganizer }: { ticket: TicketRead; isOrganizer: boolean }) {
  if (isOrganizer) {
    return <OrganizerCheckIn ticket={ticket} />;
  }
  return ticket.checked_in_at == null ? (
    <p className="text-sm text-muted">Show this at the door</p>
  ) : (
    <CheckedInAt checkedInAt={ticket.checked_in_at} />
  );
}

/** The organizer's controls: the arrival record, or the button to make one. */
function OrganizerCheckIn({ ticket }: { ticket: TicketRead }) {
  const queryClient = useQueryClient();
  // Ticked so a page kept open across the event's start (or end) cannot keep
  // a stale button; the API's 409s remain the real boundary.
  const now = useNow();
  const state = checkInState(ticket, now);

  const checkIn = useCheckInTicket<unknown>({
    mutation: {
      onSuccess: (_ticket, variables) => {
        void queryClient.invalidateQueries({ queryKey: getGetTicketQueryKey(variables.pathParams) });
      },
      onError: (error, variables) => {
        // A 409 means the server's ticket moved on (already checked in, or
        // the event left its window): refetch so the panel shows the winner.
        if (apiErrorStatus(error) === 409) {
          void queryClient.invalidateQueries({ queryKey: getGetTicketQueryKey(variables.pathParams) });
        }
      },
    },
  });

  if (state.state === 'checked-in') {
    return <CheckedInAt checkedInAt={state.checkedInAt} />;
  }

  const reason =
    state.state === 'upcoming'
      ? 'Check-in opens when the event starts'
      : state.state === 'ended'
        ? 'This event has ended'
        : undefined;

  return (
    <>
      <button
        type="button"
        className="btn btn-primary w-full"
        disabled={reason !== undefined || checkIn.isPending}
        onClick={() => {
          checkIn.reset();
          checkIn.mutate({ pathParams: { ticketId: ticket.id } });
        }}
      >
        {checkIn.isPending ? <span className="loading loading-spinner" /> : 'Check in'}
      </button>
      {reason !== undefined && <p className="text-sm text-muted">{reason}</p>}
      {checkIn.isError && (
        <p role="alert" className="text-sm text-error">
          {checkInErrorMessage(checkIn.error)}
        </p>
      )}
    </>
  );
}

/** The arrival record, visible to the attendee and the organizer alike (#179).
 * The check glyph carries the green; the words stay base-content because the
 * theme's success color is too light to read as text (1.9:1 on base-200). */
function CheckedInAt({ checkedInAt }: { checkedInAt: string }) {
  return (
    <p className="text-sm font-medium">
      <span aria-hidden="true" className="text-success">
        ✓{' '}
      </span>
      Checked in {formatDateLongAndTimeShort(checkedInAt)}
    </p>
  );
}

/** Door-readable copy for a failed check-in. */
function checkInErrorMessage(error: unknown): string {
  if (apiErrorStatus(error) === 403) {
    return 'You do not have permission to check in this ticket.';
  }
  return formatApiError(error, 'Could not check in this ticket.');
}

/** Re-renders on an interval, for UI that depends on the current time. */
function useNow(intervalMs = 30_000): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs]);
  return now;
}

/** Mirrors the ticket card's shape so the page does not jump when it loads. */
function TicketSkeleton() {
  return (
    <div className="w-full overflow-hidden rounded-box border border-base-300 bg-base-200" aria-hidden="true">
      <div className="skeleton h-36 w-full" />
      <div className="space-y-3 p-6">
        <div className="skeleton h-6 w-3/4" />
        <div className="skeleton h-4 w-1/2" />
        <div className="skeleton h-4 w-2/5" />
      </div>
      <div className="flex flex-col items-center gap-3 border-t border-base-content/10 p-6">
        <div className="skeleton size-40 rounded-lg" />
        <div className="skeleton h-4 w-36" />
        <div className="skeleton h-6 w-24" />
      </div>
    </div>
  );
}
