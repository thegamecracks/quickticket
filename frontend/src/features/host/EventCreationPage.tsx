import { APIProvider } from '@vis.gl/react-google-maps';
import { type ReactNode, useState } from 'react';
import { Link } from 'react-router';

import { useGetOrganization, useProfileOrganizationMembers } from '../../api';
import PageLayout from '../../components/PageLayout';
import { SkeletonRows } from '../../components/Skeleton';
import { useAuth } from '../../lib/auth';
import { isAdministrator } from '../../lib/organizations';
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
  const { user, login } = useAuth();

  const { data: members, isPending: membersPending } = useProfileOrganizationMembers({
    query: { enabled: user != null },
  });
  const membershipOrgId = members?.find(isAdministrator)?.organization_id;

  if (user === undefined || (user != null && membersPending)) {
    return (
      <FlowLayout stage="organization">
        <SkeletonRows rows={3} />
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
        <SkeletonRows rows={4} />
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

      <APIProvider
        apiKey={import.meta.env.VITE_GOOGLE_MAPS_API_KEY ?? ''}
        libraries={['geocoding']}
        onError={(error) => console.error('Google Maps failed to load:', error)}
      >
        <VenueForm
          embedded
          fixedOrganizationId={org.id}
          onCreated={(venue) => {
            setCreatedVenues((previous) => [{ id: venue.id, display_name: venue.display_name }, ...previous]);
            setSelectedVenueId(venue.id);
          }}
        />
      </APIProvider>
    </FlowLayout>
  );
}
