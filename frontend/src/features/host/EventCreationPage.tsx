import { type ReactNode, useState } from 'react';
import { Link } from 'react-router';

import { useGetOrganization, useProfileOrganizationMembers } from '../../api';
import MapsProvider from '../../components/MapsProvider';
import PageLayout from '../../components/PageLayout';
import { SkeletonButton, SkeletonField, SkeletonSectionCard } from '../../components/Skeleton';
import { useAuth } from '../../lib/auth';
import { isAdministrator } from '../../lib/organizations';
import { usePageTitle } from '../../lib/usePageTitle';
import { type CreateEventStage, StepHeader, StepRail } from './CreateEventFlow';
import EventForm from './EventForm';
import { OrganizationForm } from './OrganizationForm';
import { VenueForm } from './VenueForm';

type VenueOption = { id: string; display_name: string };

/** Shared page shell: the flow title, the step rail, and the way out. */
function FlowLayout({ stage, children }: { stage: CreateEventStage; children: ReactNode }) {
  return (
    <PageLayout
      title="Create Event"
      actions={
        <Link to="/myEvents" className="btn btn-ghost btn-sm">
          Cancel
        </Link>
      }
    >
      <StepRail current={stage} />
      {children}
    </PageLayout>
  );
}

/**
 * Create-event wizard. The organization (when missing) and a venue are always
 * resolved before the event details.
 */
export default function EventCreationPage() {
  usePageTitle('Create Event');
  const { user, login } = useAuth();

  const { data: members, isPending: membersPending } = useProfileOrganizationMembers({
    query: { enabled: user != null },
  });
  const membershipOrgId = members?.find(isAdministrator)?.organization_id;

  if (user === undefined || (user != null && membersPending)) {
    return (
      <FlowLayout stage="organization">
        <OrganizationStepSkeleton />
      </FlowLayout>
    );
  }

  if (!user) {
    return (
      <FlowLayout stage="organization">
        <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
          <p className="text-base-content/70">You need an account to host events.</p>
          <button
            type="button"
            className="btn btn-primary mt-4"
            onClick={() => login(`${window.location.origin}/createEvent`)}
          >
            Sign in
          </button>
        </div>
      </FlowLayout>
    );
  }

  if (!membershipOrgId) {
    return (
      <FlowLayout stage="organization">
        <StepHeader
          title="Set up your organization"
          description="Events are hosted by an organization. Use the name your attendees will see on tickets — you can rename it later."
        />
        {/* refreshUser() inside the form updates the membership, advancing the wizard. */}
        <OrganizationForm embedded />
      </FlowLayout>
    );
  }

  return <EventWizard organizationId={membershipOrgId} />;
}

function EventWizard({ organizationId }: { organizationId: string }) {
  const { data: org, isPending, isError, refetch } = useGetOrganization({ organizationId });

  // Venues created inside this flow, prepended to the fetched list.
  const [createdVenues, setCreatedVenues] = useState<VenueOption[]>([]);
  const [venueModeOverride, setVenueModeOverride] = useState<'select' | 'create' | null>(null);
  const [venueChoice, setVenueChoice] = useState('');
  const [selectedVenueId, setSelectedVenueId] = useState<string | null>(null);

  if (isPending) {
    return (
      <FlowLayout stage="venue">
        <VenueStepSkeleton />
      </FlowLayout>
    );
  }

  if (isError || !org) {
    return (
      <FlowLayout stage="venue">
        <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
          <p className="text-base-content/70">Unable to load your organization.</p>
          <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
            Try again
          </button>
        </div>
      </FlowLayout>
    );
  }

  const venues: VenueOption[] = [
    ...createdVenues,
    ...org.venues
      .filter((venue) => !createdVenues.some((created) => created.id === venue.id))
      .map((venue) => ({ id: venue.id, display_name: venue.display_name })),
  ];
  const venueMode = venueModeOverride ?? (venues.length > 0 ? 'select' : 'create');
  const choice = venueChoice || venues[0]?.id || '';
  const selectedVenue = venues.find((venue) => venue.id === selectedVenueId);

  const hostingAs = (
    <>
      Hosting as <span className="font-medium text-base-content">{org.display_name}</span>
    </>
  );

  if (selectedVenue) {
    return (
      <FlowLayout stage="event">
        <StepHeader
          title="Event details"
          description={
            <>
              {hostingAs} at <span className="font-medium text-base-content">{selectedVenue.display_name}</span>.
            </>
          }
          actions={
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSelectedVenueId(null)}>
              Change venue
            </button>
          }
        />
        <EventForm venue={selectedVenue} embedded />
      </FlowLayout>
    );
  }

  if (venueMode === 'select') {
    return (
      <FlowLayout stage="venue">
        <StepHeader
          title="Choose a venue"
          description={<>{hostingAs}. Pick where this event happens.</>}
          actions={
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setVenueModeOverride('create')}>
              + Add a new venue
            </button>
          }
        />

        <div className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
          <label htmlFor="venueChoice" className="mb-2 block text-sm font-medium">
            Venue <span className="text-error">*</span>
          </label>

          <select
            id="venueChoice"
            className="select select-bordered w-full"
            value={choice}
            onChange={(event) => setVenueChoice(event.target.value)}
            required
          >
            {venues.map((venue) => (
              <option key={venue.id} value={venue.id}>
                {venue.display_name}
              </option>
            ))}
          </select>
        </div>

        <div className="mt-5 flex justify-end">
          <button
            type="button"
            className="btn btn-primary"
            disabled={!choice}
            onClick={() => setSelectedVenueId(choice)}
          >
            Continue
          </button>
        </div>
      </FlowLayout>
    );
  }

  return (
    <FlowLayout stage="venue">
      <StepHeader
        title={venues.length > 0 ? 'Add a venue' : 'Add your first venue'}
        description={
          venues.length > 0 ? (
            'This venue is added to your organization and used for this event.'
          ) : (
            <>{hostingAs}. Add a venue before your event can go on sale.</>
          )
        }
        actions={
          venues.length > 0 && (
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setVenueModeOverride('select')}>
              Choose an existing venue
            </button>
          )
        }
      />

      <MapsProvider libraries={['places']}>
        <VenueForm
          embedded
          fixedOrganizationId={org.id}
          onCreated={(venue) => {
            setCreatedVenues((previous) => [{ id: venue.id, display_name: venue.display_name }, ...previous]);
            setSelectedVenueId(venue.id);
          }}
        />
      </MapsProvider>
    </FlowLayout>
  );
}

/** A StepHeader-shaped block: title bar, optional action button, and the
 * one-line description beneath. */
function StepHeaderSkeleton({ titleWidth, actionWidth }: { titleWidth: string; actionWidth?: string }) {
  return (
    <div className="mb-6" aria-hidden="true">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <div className={`skeleton h-7 ${titleWidth}`} />
        {actionWidth && <div className={`skeleton h-5 ${actionWidth} rounded-field`} />}
      </div>
      <div className="skeleton mt-1 h-4 w-96" />
    </div>
  );
}

/** The organization step while membership resolves: step header plus the
 * embedded organization form (name field and submit button). */
function OrganizationStepSkeleton() {
  return (
    <div aria-live="polite">
      <span className="sr-only">Loading...</span>
      <StepHeaderSkeleton titleWidth="w-52" />
      <form className="space-y-5" aria-hidden="true">
        <SkeletonSectionCard className="p-5 sm:p-6" header={false}>
          <SkeletonField labelWidth="w-36" />
        </SkeletonSectionCard>
        <div className="flex flex-wrap justify-end gap-3">
          <SkeletonButton width="w-40" />
        </div>
      </form>
    </div>
  );
}

/** The venue step while the organization resolves: step header, the venue
 * select card, and the Continue button. */
function VenueStepSkeleton() {
  return (
    <div aria-live="polite">
      <span className="sr-only">Loading...</span>
      <div aria-hidden="true">
        <StepHeaderSkeleton titleWidth="w-40" actionWidth="w-32" />
        <div className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
          <div className="skeleton mb-2 h-4 w-14" />
          <div className="skeleton h-10 w-full rounded-field" />
        </div>
        <div className="mt-5 flex justify-end">
          <SkeletonButton width="w-24" />
        </div>
      </div>
    </div>
  );
}
