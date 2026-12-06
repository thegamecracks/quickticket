import { Navigate } from 'react-router';

import { useGetEvent } from '../../api';
import PageLayout from '../../components/PageLayout';
import { SkeletonRows } from '../../components/Skeleton';
import { useEntityId } from '../../lib/useEntityId';
import { usePageTitle } from '../../lib/usePageTitle';
import EventForm from './EventForm';

export default function EditEventPage() {
  usePageTitle('Edit Event');
  const id = useEntityId();

  if (!id) {
    return <Navigate to="/events" replace />;
  }

  return <EditEventView eventId={id} />;
}

function EditEventView({ eventId }: { eventId: string }) {
  const { data: event, isPending, isError, refetch } = useGetEvent({ eventId });

  if (isPending) {
    return (
      <PageLayout title="Edit Event">
        <SkeletonRows rows={4} />
      </PageLayout>
    );
  }

  if (isError || !event) {
    return (
      <PageLayout title="Edit Event">
        <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
          <p className="text-base-content/70">Unable to load this event.</p>
          <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
            Try again
          </button>
        </div>
      </PageLayout>
    );
  }

  return (
    <PageLayout title="Edit Event">
      <EventForm initialEvent={event} />
    </PageLayout>
  );
}
