import { APIProvider } from '@vis.gl/react-google-maps';
import { useState } from 'react';
import { Link } from 'react-router';

import { useGetOrganization } from '../../api';
import PageLayout from '../../components/PageLayout';
import { SkeletonRows } from '../../components/Skeleton';
import { useAuth } from '../../lib/auth';
import { isAdministrator } from '../account/types';
import EventForm from './EventForm';
import { OrganizationForm } from './OrganizationForm';
import { VenueForm } from './VenueForm';

type VenueOption = { id: string; display_name: string };

/**
 * Create-event wizard. The organization (when missing) and a venue are always
 * resolved before the event details.
 */
export default function EventCreationPage() {
  const { user } = useAuth();
  const [createdOrgHere, setCreatedOrgHere] = useState(false);

  const membershipOrgId = user?.organization_members.find(isAdministrator)?.organization_id;

  if (user === undefined) {
    return (
      <PageLayout title="Create Event">
        <SkeletonRows rows={3} />
      </PageLayout>
    );
  }

  if (!user) {
    return (
      <PageLayout
        title="Create Event"
        actions={
          <Link to="/myEvents" className="btn btn-ghost btn-sm">
            Cancel
          </Link>
        }
      >
        {null}
      </PageLayout>
    );
  }

  if (!membershipOrgId) {
    return (
      <PageLayout
        title="Create Event"
        actions={
          <Link to="/myEvents" className="btn btn-ghost btn-sm">
            Cancel
          </Link>
        }
      >
        <p className="-mt-2 mb-7 text-sm text-base-content/60">Step 1 of 3: create your organization</p>
        {/* refreshUser() inside the form updates the membership, advancing the wizard. */}
        <OrganizationForm embedded onCreated={() => setCreatedOrgHere(true)} />
      </PageLayout>
    );
  }

  return <EventWizard organizationId={membershipOrgId} numberedWithOrgStep={createdOrgHere} />;
}

function EventWizard({
  organizationId,
  numberedWithOrgStep,
}: {
  organizationId: string;
  numberedWithOrgStep: boolean;
}) {
  const { data: org, isPending, isError, refetch } = useGetOrganization({ organizationId });

  // Venues created inside this flow, prepended to the fetched list.
  const [createdVenues, setCreatedVenues] = useState<VenueOption[]>([]);
  const [venueModeOverride, setVenueModeOverride] = useState<'select' | 'create' | null>(null);
  const [venueChoice, setVenueChoice] = useState('');
  const [selectedVenueId, setSelectedVenueId] = useState<string | null>(null);

  if (isPending) {
    return (
      <PageLayout title="Create Event">
        <SkeletonRows rows={4} />
      </PageLayout>
    );
  }

  if (isError || !org) {
    return (
      <PageLayout title="Create Event">
        <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
          <p className="text-base-content/70">Unable to load your organization.</p>
          <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
            Try again
          </button>
        </div>
      </PageLayout>
    );
  }

  const venues: VenueOption[] = [
    ...createdVenues,
    ...org.venues.filter((venue) => !createdVenues.some((created) => created.id === venue.id)),
  ];
  const venueMode = venueModeOverride ?? (venues.length > 0 ? 'select' : 'create');
  const selectedVenue = venues.find((venue) => venue.id === selectedVenueId);
  const phase = selectedVenueId === null ? 'venue' : 'event';
  const totalSteps = numberedWithOrgStep ? 3 : 2;
  const venueStepNumber = numberedWithOrgStep ? 2 : 1;
  const eventStepNumber = venueStepNumber + 1;

  const stepHeading = (step: number, title: string) => (
    <p className="-mt-2 mb-7 text-sm text-base-content/60">
      Step {step} of {totalSteps}: {title}
    </p>
  );

  const hostingAs = (
    <p className="-mt-2 mb-7 text-sm text-base-content/60">
      Hosting as <span className="font-semibold text-base-content">{org.display_name}</span>
    </p>
  );

  const actions = (
    <>
      {phase === 'event' && (
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSelectedVenueId(null)}>
          Back
        </button>
      )}
      <Link to="/myEvents" className="btn btn-ghost btn-sm">
        Cancel
      </Link>
    </>
  );

  if (phase === 'event' && selectedVenue) {
    return (
      <PageLayout title="Create Event" actions={actions}>
        {hostingAs}
        {stepHeading(eventStepNumber, 'event details')}
        <EventForm venue={selectedVenue} />
      </PageLayout>
    );
  }

  if (venueMode === 'select') {
    const choice = venueChoice || venues[0]?.id || '';

    return (
      <PageLayout title="Create Event" actions={actions}>
        {hostingAs}
        {stepHeading(venueStepNumber, 'choose a venue')}

        <div className="mb-5 rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm">
          <div className="mb-5 border-b border-base-300 pb-3">
            <h2 className="text-lg font-semibold">Venue</h2>
            <p className="mt-1 text-xs text-base-content/55">
              Pick one of your venues, or create a new one for this event.
            </p>
          </div>

          <select
            className="select select-bordered w-full"
            aria-label="Venue"
            value={choice}
            onChange={(event) => setVenueChoice(event.target.value)}
          >
            {venues.map((venue) => (
              <option key={venue.id} value={venue.id}>
                {venue.display_name}
              </option>
            ))}
          </select>

          <div className="mt-4 flex flex-wrap justify-end gap-3">
            <button type="button" className="btn btn-outline" onClick={() => setVenueModeOverride('create')}>
              Create New Venue
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!choice}
              onClick={() => setSelectedVenueId(choice)}
            >
              Continue
            </button>
          </div>
        </div>
      </PageLayout>
    );
  }

  return (
    <PageLayout title="Create Event" actions={actions}>
      {hostingAs}
      {stepHeading(venueStepNumber, venues.length > 0 ? 'create a new venue' : 'add your first venue')}

      {venues.length > 0 && (
        <div className="mb-5">
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setVenueModeOverride('select')}>
            ← Back to venue selection
          </button>
        </div>
      )}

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
    </PageLayout>
  );
}
