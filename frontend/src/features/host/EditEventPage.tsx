import { Navigate } from 'react-router';

import { useGetEvent } from '../../api';
import PageLayout from '../../components/PageLayout';
import { SkeletonButton, SkeletonField, SkeletonSectionCard } from '../../components/Skeleton';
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
        <EventFormSkeleton />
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

/** Mirrors the loaded EventForm — its four section cards and submit row — so
 * the edit page holds its shape while the event loads. */
function EventFormSkeleton() {
  return (
    <div className="space-y-5" aria-live="polite">
      <span className="sr-only">Loading the event form...</span>
      <div className="skeleton h-4 w-44" aria-hidden="true" />

      <SkeletonSectionCard titleWidth="w-40">
        <div className="space-y-5" aria-hidden="true">
          <div className="grid grid-cols-1 gap-5 md:grid-cols-[2fr_1fr]">
            <SkeletonField labelWidth="w-24" />
            <SkeletonField labelWidth="w-20" />
          </div>
          <SkeletonField labelWidth="w-24" multiline counter />
        </div>
      </SkeletonSectionCard>

      <SkeletonSectionCard titleWidth="w-20">
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2" aria-hidden="true">
          <SkeletonField labelWidth="w-32" />
          <SkeletonField labelWidth="w-28" />
        </div>
      </SkeletonSectionCard>

      <SkeletonSectionCard titleWidth="w-40">
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2" aria-hidden="true">
          <div>
            <div className="skeleton mb-2 h-4 w-24" />
            <div className="flex">
              <div className="skeleton h-10 w-10 rounded-l-field rounded-r-none" />
              <div className="skeleton h-10 w-full rounded-none" />
              <div className="skeleton h-10 w-12 rounded-l-none rounded-r-field" />
            </div>
            <div className="mt-2 flex items-center gap-2">
              <div className="skeleton size-4 rounded-selector" />
              <div className="skeleton h-4 w-36" />
            </div>
          </div>
          <SkeletonField labelWidth="w-36" />
        </div>
      </SkeletonSectionCard>

      <SkeletonSectionCard titleWidth="w-16">
        <div className="grid grid-cols-1 gap-6 md:grid-cols-2" aria-hidden="true">
          {['w-28', 'w-24'].map((labelWidth) => (
            <div key={labelWidth}>
              <div className="mb-2 flex items-center justify-between">
                <div className={`skeleton h-4 ${labelWidth}`} />
                <SkeletonButton size="sm" width="w-28" />
              </div>
              <div className="flex min-h-32 items-center justify-center overflow-hidden rounded-lg border border-dashed border-base-300 bg-base-200">
                <div className="skeleton h-4 w-24" />
              </div>
              <div className="skeleton mt-2 h-3 w-56" />
            </div>
          ))}
        </div>
      </SkeletonSectionCard>

      <div className="flex justify-end gap-3" aria-hidden="true">
        <SkeletonButton width="w-20" />
        <SkeletonButton width="w-36" />
      </div>
    </div>
  );
}
