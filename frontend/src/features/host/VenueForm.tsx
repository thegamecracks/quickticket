import { useQueries, useQueryClient } from '@tanstack/react-query';
import { type SubmitEvent, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import {
  getGetOrganizationQueryKey,
  getGetOrganizationQueryOptions,
  getGetVenueQueryKey,
  getGetVenuesInfiniteQueryKey,
  getGetVenuesQueryKey,
  useCreateVenue,
  useEditVenue,
  useGetVenue,
  useProfileOrganizationMembers,
} from '../../api';
import type { VenueRead, VenueUpdate } from '../../api/model';
import MapsProvider from '../../components/MapsProvider';
import PageLayout from '../../components/PageLayout';
import PlaceAutocomplete, { type PickedPlace } from '../../components/PlaceAutocomplete';
import { SkeletonButton, SkeletonField, SkeletonSectionCard } from '../../components/Skeleton';
import { useAuth } from '../../lib/auth';
import { venuePath } from '../../lib/entityPaths';
import { isOwner } from '../../lib/organizations';
import type { Point } from '../../lib/types';

type VenueType = 'physical' | 'virtual';

type VenueFormState = {
  displayName: string;
  description: string;
  category: string;
  venueType: VenueType;
  /** Free-text place name; sourced from a picked suggestion, freely editable. */
  locationName: string;
};

const emptyForm: VenueFormState = {
  displayName: '',
  description: '',
  category: '',
  venueType: 'physical',
  locationName: '',
};

/** True when both points are present and equal, or both are absent. */
const pointsEqual = (a: Point | null, b: Point | null): boolean => {
  if (!a || !b) return a === b;
  return a.lat === b.lat && a.lng === b.lng;
};

/**
 * Returns an error message, or undefined when the form is valid.
 * `pickedCoords` is the place picked this session, or the venue's stored
 * coordinates when editing.
 */
const validateVenueForm = (form: VenueFormState, pickedCoords: Point | null): string | undefined => {
  if (!form.displayName.trim() || !form.description.trim() || !form.category.trim()) {
    return 'Please complete all required venue details.';
  }

  if (form.venueType === 'physical') {
    if (!pickedCoords) {
      return 'Search for the venue address and pick a suggestion from the list.';
    }

    if (!form.locationName.trim()) {
      return 'Please enter a location name.';
    }
  }

  if (form.locationName.trim().length > 128) {
    return 'The location name exceeds 128 characters. Please shorten it.';
  }

  return undefined;
};

/**
 * Diff a (trimmed) form state against the loaded venue to build the PATCH
 * body. Only changed fields are included — the backend PATCH is partial.
 * Coordinates only change through a pick, never through text edits.
 */
const venueChanges = (form: VenueFormState, pickedCoords: Point | null, venue: VenueRead): VenueUpdate => {
  const changes: VenueUpdate = {};

  if (form.displayName !== venue.display_name) {
    changes.display_name = form.displayName;
  }
  if (form.description !== venue.description) {
    changes.description = form.description;
  }
  if (form.category !== venue.category) {
    changes.category = form.category;
  }

  if (form.venueType === 'virtual') {
    if (venue.location_name !== '') changes.location_name = '';
    if (venue.location_coords !== null) changes.location_coords = null;
  } else {
    if (form.locationName !== venue.location_name) {
      changes.location_name = form.locationName;
    }
    if (!pointsEqual(pickedCoords, venue.location_coords ?? null)) {
      changes.location_coords = pickedCoords;
    }
  }

  return changes;
};

const fromVenue = (venue: VenueRead): VenueFormState => ({
  displayName: venue.display_name,
  description: venue.description,
  category: venue.category,
  venueType: venue.location_coords ? 'physical' : 'virtual',
  locationName: venue.location_name,
});

/** Create/edit venue form. Pass `venueId` to edit an existing venue. */
export function VenueForm({
  venueId,
  fixedOrganizationId,
  embedded,
  onCreated,
}: {
  venueId?: string;
  /** Skip the organization picker and create in this organization (wizard). */
  fixedOrganizationId?: string;
  /** Render the bare form (no page shell) for the create-event wizard. */
  embedded?: boolean;
  /** Replaces the default post-create navigation (wizard advances a step). */
  onCreated?: (venue: VenueRead) => void;
}) {
  if (venueId) {
    return <VenueEdit venueId={venueId} embedded={embedded} onCreated={onCreated} />;
  }

  return <VenueFormBody fixedOrganizationId={fixedOrganizationId} embedded={embedded} onCreated={onCreated} />;
}

function VenueEdit({
  venueId,
  embedded,
  onCreated,
}: {
  venueId: string;
  embedded?: boolean;
  onCreated?: (venue: VenueRead) => void;
}) {
  const { data: venue, isPending, isError, refetch } = useGetVenue({ venueId });

  if (isPending) {
    return (
      <PageLayout title="Edit Venue" back={{ to: venuePath({ id: venueId }) }}>
        <VenueFormSkeleton />
      </PageLayout>
    );
  }

  if (isError || !venue) {
    return (
      <PageLayout title="Edit Venue" back={{ to: venuePath({ id: venueId }) }}>
        <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
          <p className="text-base-content/70">Unable to load this venue.</p>
          <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
            Try again
          </button>
        </div>
      </PageLayout>
    );
  }

  return <VenueFormBody venue={venue} embedded={embedded} onCreated={onCreated} />;
}

function VenueFormBody({
  venue,
  fixedOrganizationId,
  embedded,
  onCreated,
}: {
  venue?: VenueRead;
  fixedOrganizationId?: string;
  embedded?: boolean;
  onCreated?: (venue: VenueRead) => void;
}) {
  const isEdit = Boolean(venue);
  const navigate = useNavigate();
  const { user } = useAuth();
  const queryClient = useQueryClient();

  const [form, setForm] = useState<VenueFormState>(() => (venue ? fromVenue(venue) : emptyForm));
  const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null);

  // Search text for the address field; transient, only picks are saved.
  const [addressSearch, setAddressSearch] = useState('');
  // Coordinates for the map pin: seeded from the stored venue, replaced by a
  // pick, and dropped as soon as the search text is edited by hand.
  const [pickedCoords, setPickedCoords] = useState<Point | null>(() => venue?.location_coords ?? null);
  // A pick sets the text itself; that callback must not invalidate the pick.
  const pickingRef = useRef(false);
  // Once the location name is typed, picks stop offering a replacement.
  const [locationNameEdited, setLocationNameEdited] = useState(false);

  // Only owners of an organization can create venues in it.
  const { data: members, isPending: membersPending } = useProfileOrganizationMembers({
    query: { enabled: user != null, refetchOnMount: 'always' },
  });
  const adminMemberships = useMemo(() => members?.filter(isOwner) ?? [], [members]);

  // The organization picker (and its name lookups) only exist for create
  // mode with multiple admin organizations.
  const needsOrgPicker = !isEdit && !fixedOrganizationId && adminMemberships.length > 1;

  const orgQueries = useQueries({
    queries: needsOrgPicker
      ? adminMemberships.map((member) => getGetOrganizationQueryOptions({ organizationId: member.organization_id }))
      : [],
  });

  const [organizationChoice, setOrganizationChoice] = useState('');
  const loadedOrgId = orgQueries.find((query) => query.data)?.data?.id;
  const soleOrganizationId = adminMemberships.length === 1 ? adminMemberships[0]?.organization_id : undefined;
  const defaultOrganizationId = fixedOrganizationId ?? soleOrganizationId ?? loadedOrgId ?? '';
  const organizationId = organizationChoice || defaultOrganizationId;

  const adminOrgNames: Record<string, string> = {};
  for (const query of orgQueries) {
    if (query.data) adminOrgNames[query.data.id] = query.data.display_name;
  }

  const editVenue = useEditVenue({
    mutation: {
      onSuccess: (_saved, variables) => {
        void queryClient.invalidateQueries({ queryKey: getGetVenueQueryKey(variables.pathParams) });
        void queryClient.invalidateQueries({ queryKey: getGetVenuesQueryKey() });
        void queryClient.invalidateQueries({ queryKey: getGetVenuesInfiniteQueryKey() });
        if (venue) {
          void queryClient.invalidateQueries({
            queryKey: getGetOrganizationQueryKey({ organizationId: venue.organization.id }),
          });
        }
      },
    },
  });
  const createVenue = useCreateVenue({
    mutation: {
      onSuccess: () => {
        void queryClient.invalidateQueries({ queryKey: getGetVenuesQueryKey() });
        void queryClient.invalidateQueries({ queryKey: getGetVenuesInfiniteQueryKey() });
        // The organization's venue list feeds the wizard and My Organization.
        if (organizationId) {
          void queryClient.invalidateQueries({ queryKey: getGetOrganizationQueryKey({ organizationId }) });
        }
      },
    },
  });
  const saving = editVenue.isPending || createVenue.isPending;

  const canEdit = venue ? adminMemberships.some((m) => m.organization_id === venue.organization.id) : true;

  const updateField = (field: keyof VenueFormState, value: string) => {
    setForm((previous) => ({ ...previous, [field]: value }));
    setFeedback(null);
  };

  const updateLocationName = (value: string) => {
    setLocationNameEdited(true);
    updateField('locationName', value);
  };

  const handleAddressTextChange = (text: string) => {
    setAddressSearch(text);
    setFeedback(null);

    // Editing the text by hand invalidates the picked coordinates.
    if (pickingRef.current) pickingRef.current = false;
    else setPickedCoords(null);
  };

  const handleAddressPick = (place: PickedPlace) => {
    pickingRef.current = true;
    setPickedCoords(place.coords);

    // The pick offers the place's name; a name the user typed wins.
    if (!locationNameEdited) {
      setForm((previous) => ({ ...previous, locationName: place.displayName }));
    }

    setFeedback(null);
  };

  const handleSubmit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();

    if (!user || saving) return;

    const formState = {
      ...form,
      displayName: form.displayName.trim(),
      description: form.description.trim(),
      category: form.category.trim(),
      locationName: form.locationName.trim(),
    };

    const error = validateVenueForm(formState, pickedCoords);
    if (error) {
      setFeedback({ error: true, text: error });
      return;
    }

    if (!isEdit && !organizationId) {
      setFeedback({
        error: true,
        text: 'You must be the owner of an organization to create a venue.',
      });
      return;
    }

    setFeedback(null);

    try {
      if (venue) {
        const changes = venueChanges(formState, pickedCoords, venue);

        if (Object.keys(changes).length === 0) {
          setFeedback({ error: false, text: 'No changes to save.' });
          return;
        }

        await editVenue.mutateAsync({ pathParams: { venueId: venue.id }, data: changes });
        setFeedback({ error: false, text: 'Venue updated successfully.' });
        return;
      }

      const created = await createVenue.mutateAsync({
        data: {
          organization_id: organizationId,
          display_name: formState.displayName,
          description: formState.description,
          category: formState.category,
          location_name: formState.venueType === 'physical' ? formState.locationName : '',
          location_coords: formState.venueType === 'physical' ? pickedCoords : null,
        },
      });

      if (onCreated) {
        onCreated(created);
      } else {
        navigate(venuePath(created));
      }
    } catch {
      // The global mutation cache already toasted the backend's reason.
      setFeedback({
        error: true,
        text: isEdit ? 'Could not save the venue. Please try again.' : 'Failed to create the venue. Please try again.',
      });
    }
  };

  const content = (
    <>
      {user === undefined || (user != null && membersPending) ? (
        <p className="text-base-content/70">Checking permissions...</p>
      ) : !canEdit ? (
        <div role="alert" className="alert alert-error">
          Only the owner of this venue's organization can edit it.
        </div>
      ) : !isEdit && !fixedOrganizationId && adminMemberships.length === 0 ? (
        <div role="alert" className="alert alert-error">
          You must be the owner of an organization to create a venue.
        </div>
      ) : (
        <div className="space-y-6">
          {!embedded && (
            <p className="text-base-content/70">
              {isEdit
                ? "Update your venue's details below."
                : 'Add a venue to your organization to start hosting events.'}
            </p>
          )}

          <form onSubmit={handleSubmit} className="space-y-5">
            <section className="space-y-5 rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
              <div className="border-b border-base-300 pb-3">
                <h2 className="text-lg font-semibold">Venue Details</h2>
                <p className="mt-1 text-sm text-base-content/70">How the venue appears on your event pages.</p>
              </div>

              <div>
                <label htmlFor="venueName" className="mb-2 block text-sm font-medium">
                  Venue Name <span className="text-error">*</span>
                </label>

                <input
                  id="venueName"
                  type="text"
                  className="input input-bordered w-full"
                  placeholder="e.g. Aurora Event Hall"
                  value={form.displayName}
                  onChange={(event) => updateField('displayName', event.target.value)}
                  required
                />
              </div>

              <div>
                <div className="mb-2 flex items-center justify-between gap-4">
                  <label htmlFor="venueDescription" className="text-sm font-medium">
                    Description <span className="text-error">*</span>
                  </label>

                  <span className="text-xs text-base-content/60">{form.description.length}/4096</span>
                </div>

                <textarea
                  id="venueDescription"
                  className="textarea textarea-bordered h-32 w-full"
                  placeholder="Describe your venue, its atmosphere, and the types of events it can host..."
                  value={form.description}
                  onChange={(event) => updateField('description', event.target.value)}
                  maxLength={4096}
                  required
                />
              </div>

              <div>
                <label htmlFor="venueCategory" className="mb-2 block text-sm font-medium">
                  Category <span className="text-error">*</span>
                </label>

                <input
                  id="venueCategory"
                  type="text"
                  className="input input-bordered w-full"
                  placeholder="e.g. Music, Conference, Art"
                  value={form.category}
                  onChange={(event) => updateField('category', event.target.value)}
                  maxLength={128}
                  required
                />
              </div>
            </section>

            <section className="space-y-4 rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
              <div className="border-b border-base-300 pb-3">
                <h2 className="text-lg font-semibold">Location Information</h2>
                <p className="mt-1 text-sm text-base-content/70">Help attendees find your venue.</p>
              </div>

              <fieldset>
                <legend className="mb-3 block text-sm font-medium">Venue Type</legend>

                <div className="flex flex-wrap gap-6">
                  <label className="flex cursor-pointer items-center gap-2">
                    <input
                      type="radio"
                      name="venueType"
                      className="radio radio-primary radio-sm"
                      checked={form.venueType === 'physical'}
                      onChange={() => updateField('venueType', 'physical')}
                    />
                    Physical Venue
                  </label>

                  <label className="flex cursor-pointer items-center gap-2">
                    <input
                      type="radio"
                      name="venueType"
                      className="radio radio-primary radio-sm"
                      checked={form.venueType === 'virtual'}
                      onChange={() => updateField('venueType', 'virtual')}
                    />
                    Virtual Venue
                  </label>
                </div>
              </fieldset>

              {form.venueType === 'virtual' ? (
                <p className="text-sm text-base-content/70">
                  Virtual venues don't require a physical address. Please enter information into the description.
                </p>
              ) : (
                <div className="space-y-5">
                  <PlaceAutocomplete
                    id="venueAddress"
                    label={
                      <>
                        Address <span className="text-error">*</span>
                      </>
                    }
                    value={addressSearch}
                    onTextChange={handleAddressTextChange}
                    onPick={handleAddressPick}
                    placeholder="Search for an address or place, e.g. 123 Yonge Street"
                    disabled={saving}
                    dropUp
                  />

                  {venue?.location_coords && addressSearch === '' && (
                    <p className="text-xs text-base-content/60">
                      A map pin is already saved for this venue. Search to replace it.
                    </p>
                  )}

                  <div>
                    <label htmlFor="venueLocationName" className="mb-2 block text-sm font-medium">
                      Location Name <span className="text-error">*</span>
                    </label>

                    <input
                      id="venueLocationName"
                      type="text"
                      className="input input-bordered w-full"
                      placeholder="e.g. Massey Hall"
                      value={form.locationName}
                      onChange={(event) => updateLocationName(event.target.value)}
                      maxLength={128}
                      required
                    />
                  </div>
                </div>
              )}
            </section>

            {needsOrgPicker && (
              <section className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
                <div>
                  <label htmlFor="venueOrganization" className="mb-2 block text-sm font-medium">
                    Organization <span className="text-error">*</span>
                  </label>

                  <select
                    id="venueOrganization"
                    className="select select-bordered w-full"
                    value={organizationId}
                    onChange={(event) => setOrganizationChoice(event.target.value)}
                  >
                    {adminMemberships.map((member) => (
                      <option key={member.organization_id} value={member.organization_id}>
                        {adminOrgNames[member.organization_id] ?? member.organization_id}
                      </option>
                    ))}
                  </select>
                </div>
              </section>
            )}

            {feedback && (
              <div
                role={feedback.error ? 'alert' : 'status'}
                className={`alert ${feedback.error ? 'alert-error' : 'alert-success'}`}
              >
                <span>{feedback.text}</span>
              </div>
            )}

            <div className="flex flex-wrap justify-end gap-3">
              {isEdit ? (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={saving}
                  onClick={() => venue && navigate(venuePath(venue))}
                >
                  Cancel
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => {
                    setForm(emptyForm);
                    setAddressSearch('');
                    setPickedCoords(null);
                    setLocationNameEdited(false);
                    setFeedback(null);
                  }}
                >
                  Clear
                </button>
              )}

              <button type="submit" className="btn btn-primary" disabled={saving}>
                {saving ? (isEdit ? 'Saving...' : 'Creating...') : isEdit ? 'Save Changes' : 'Create Venue'}
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );

  if (embedded) return content;

  return (
    <PageLayout
      title={isEdit ? 'Edit Venue' : 'Create Venue'}
      back={isEdit && venue ? { to: venuePath(venue) } : undefined}
    >
      {content}
    </PageLayout>
  );
}

/** Create/edit venue page. Renders the full page shell around the shared form. */
export default function VenueEditorPage({ venueId }: { venueId?: string }) {
  return (
    <MapsProvider libraries={['places']}>
      <VenueForm venueId={venueId} />
    </MapsProvider>
  );
}

/** Mirrors the edit form (Venue Details and Location Information sections)
 * while the venue loads. */
function VenueFormSkeleton() {
  return (
    <div className="space-y-6" aria-live="polite">
      <span className="sr-only">Loading the form...</span>
      <div className="skeleton h-4 w-64" aria-hidden="true" />
      <form className="space-y-5" aria-hidden="true">
        <SkeletonSectionCard titleWidth="w-28" className="p-5 sm:p-6">
          <div className="space-y-5">
            <SkeletonField labelWidth="w-24" />
            <SkeletonField labelWidth="w-24" multiline multilineHeight="h-32" counter />
            <SkeletonField labelWidth="w-20" />
          </div>
        </SkeletonSectionCard>

        <SkeletonSectionCard titleWidth="w-44" className="p-5 sm:p-6">
          <div className="space-y-4">
            <div>
              <div className="skeleton mb-3 h-4 w-20" />
              <div className="flex flex-wrap gap-6">
                <div className="flex items-center gap-2">
                  <div className="skeleton size-4 rounded-full" />
                  <div className="skeleton h-4 w-28" />
                </div>
                <div className="flex items-center gap-2">
                  <div className="skeleton size-4 rounded-full" />
                  <div className="skeleton h-4 w-28" />
                </div>
              </div>
            </div>
            <SkeletonField labelWidth="w-16" />
            <SkeletonField labelWidth="w-28" />
          </div>
        </SkeletonSectionCard>

        <div className="flex flex-wrap justify-end gap-3">
          <SkeletonButton width="w-20" />
          <SkeletonButton width="w-36" />
        </div>
      </form>
    </div>
  );
}
