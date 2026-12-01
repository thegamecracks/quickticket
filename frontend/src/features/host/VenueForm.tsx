import { useQueries, useQueryClient } from '@tanstack/react-query';
import { APIProvider, useMapsLibrary } from '@vis.gl/react-google-maps';
import axios from 'axios';
import { type SubmitEvent, useEffect, useMemo, useRef, useState } from 'react';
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
import PageLayout from '../../components/PageLayout';
import { SkeletonText } from '../../components/Skeleton';
import { useAuth } from '../../lib/auth';
import { type GeocodedAddress, geocodeAddress, reverseGeocodeCoords } from '../../lib/geocode';
import { isAdministrator } from '../../lib/organizations';
import type { Point } from '../../lib/types';

type AddressFields = GeocodedAddress;

type VenueType = 'physical' | 'virtual';

type VenueFormState = {
  displayName: string;
  description: string;
  category: string;
  venueType: VenueType;
  streetAddress: string;
  unit: string;
  city: string;
  province: string;
  postalCode: string;
  country: string;
};

const emptyForm: VenueFormState = {
  displayName: '',
  description: '',
  category: '',
  venueType: 'physical',
  streetAddress: '',
  unit: '',
  city: '',
  province: '',
  postalCode: '',
  country: 'Canada',
};

const ADDRESS_FIELDS = ['streetAddress', 'unit', 'city', 'province', 'postalCode', 'country'] as const;

/** Combines the structured fields into the backend's location_name field. */
const buildLocationName = (form: VenueFormState): string =>
  form.venueType === 'physical'
    ? ADDRESS_FIELDS.map((field) => form[field].trim())
        .filter(Boolean)
        .join(', ')
    : '';

/** Returns an error message, or undefined when the form is valid. */
const validateVenueForm = (form: VenueFormState): string | undefined => {
  if (!form.displayName.trim() || !form.description.trim() || !form.category.trim()) {
    return 'Please complete all required venue details.';
  }

  if (form.venueType === 'physical') {
    if (
      !form.streetAddress.trim() ||
      !form.city.trim() ||
      !form.province.trim() ||
      !form.postalCode.trim() ||
      !form.country.trim()
    ) {
      return 'Please complete the venue address.';
    }
  }

  if (buildLocationName(form).length > 128) {
    return 'The combined location details exceed 128 characters. Please shorten the address or platform name.';
  }

  return undefined;
};

/**
 * Diff a (trimmed) form state against the loaded venue to build the PATCH
 * body. Only changed fields are included — the backend PATCH is partial.
 */
const venueChanges = (
  form: VenueFormState,
  venue: VenueRead,
  seedAddress: AddressFields,
): { changes: VenueUpdate; addressChanged: boolean } => {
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

  let addressChanged = false;

  if (form.venueType === 'virtual') {
    if (venue.location_name !== '') changes.location_name = '';
    if (venue.location_coords !== null) changes.location_coords = null;
  } else {
    addressChanged = ADDRESS_FIELDS.some((field) => form[field] !== seedAddress[field]);

    if (addressChanged) {
      changes.location_name = buildLocationName(form);
    }
  }

  return { changes, addressChanged };
};

const fromVenue = (venue: VenueRead): VenueFormState => ({
  displayName: venue.display_name,
  description: venue.description,
  category: venue.category,
  venueType: venue.location_coords ? 'physical' : 'virtual',
  streetAddress: '',
  unit: '',
  city: '',
  province: '',
  postalCode: '',
  country: '',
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
      <PageLayout title="Edit Venue" back={{ to: `/venue/${venueId}` }}>
        <SkeletonText lines={2} />
      </PageLayout>
    );
  }

  if (isError || !venue) {
    return (
      <PageLayout title="Edit Venue" back={{ to: `/venue/${venueId}` }}>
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
  const geocodingLib = useMapsLibrary('geocoding');
  const queryClient = useQueryClient();

  const [form, setForm] = useState<VenueFormState>(() => (venue ? fromVenue(venue) : emptyForm));
  const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null);

  // Reverse-geocoded address the user started from; edits are detected
  // against this snapshot to decide whether to re-geocode on save.
  const seedAddressRef = useRef<AddressFields>(emptyForm);

  // True while stored coordinates are being reverse-geocoded into the
  // address fields; saving is blocked so edits are never compared against
  // an incomplete seed.
  const [addressSeeding, setAddressSeeding] = useState(false);

  // Only administrators of an organization can create venues in it.
  const { data: members, isPending: membersPending } = useProfileOrganizationMembers({
    query: { enabled: user != null, refetchOnMount: 'always' },
  });
  const adminMemberships = useMemo(() => members?.filter(isAdministrator) ?? [], [members]);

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
  const defaultOrganizationId =
    fixedOrganizationId ?? (adminMemberships.length === 1 ? adminMemberships[0].organization_id : (loadedOrgId ?? ''));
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

  // Seed the address fields from the stored coordinates once the
  // geocoding library is ready. The coordinates are the source of truth.
  useEffect(() => {
    if (!venue?.location_coords || !geocodingLib) return;

    let active = true;
    setAddressSeeding(true);

    reverseGeocodeCoords(geocodingLib, venue.location_coords)
      .then((address) => {
        if (!active || !address) return;
        seedAddressRef.current = address;

        setForm((previous) => ({
          ...previous,
          streetAddress: previous.streetAddress || address.streetAddress,
          unit: previous.unit || address.unit,
          city: previous.city || address.city,
          province: previous.province || address.province,
          postalCode: previous.postalCode || address.postalCode,
          country: previous.country || address.country,
        }));
      })
      .finally(() => {
        if (active) setAddressSeeding(false);
      });

    return () => {
      active = false;
    };
  }, [venue, geocodingLib]);

  const canEdit = venue ? adminMemberships.some((m) => m.organization_id === venue.organization.id) : true;

  const updateField = (field: keyof VenueFormState, value: string) => {
    setForm((previous) => ({ ...previous, [field]: value }));
    setFeedback(null);
  };

  const geocodeCurrentAddress = async (state: VenueFormState): Promise<Point | null> => {
    const locationName = buildLocationName(state);
    if (!locationName) return null;

    const library = geocodingLib ?? (await google.maps.importLibrary('geocoding'));

    return geocodeAddress(library, locationName);
  };

  const handleSubmit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();

    if (!user || saving || addressSeeding) return;

    const formState = {
      ...form,
      displayName: form.displayName.trim(),
      description: form.description.trim(),
      category: form.category.trim(),
    };

    const error = validateVenueForm(formState);
    if (error) {
      setFeedback({ error: true, text: error });
      return;
    }

    if (!isEdit && !organizationId) {
      setFeedback({
        error: true,
        text: 'You must be an administrator of an organization to create a venue.',
      });
      return;
    }

    setFeedback(null);

    try {
      if (venue) {
        const { changes, addressChanged } = venueChanges(formState, venue, seedAddressRef.current);

        if (addressChanged) {
          changes.location_coords = await geocodeCurrentAddress(formState);
        }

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
          location_name: buildLocationName(formState),
          location_coords: formState.venueType === 'physical' ? await geocodeCurrentAddress(formState) : null,
        },
      });

      if (onCreated) {
        onCreated(created);
      } else {
        navigate(`/venue/${created.id}`);
      }
    } catch (requestError) {
      let message = isEdit
        ? 'Could not save the venue. Please try again.'
        : 'Failed to create the venue. Please try again.';

      if (axios.isAxiosError(requestError) && requestError.response?.status === 403) {
        message = 'You do not have permission to manage this venue.';
      }

      setFeedback({ error: true, text: message });
    }
  };

  const addressFieldsDisabled = saving || form.venueType === 'virtual';

  const renderTextField = (
    id: string,
    label: string,
    field: keyof VenueFormState,
    placeholder?: string,
    required?: boolean,
  ) => (
    <div>
      <label htmlFor={id} className="mb-2 block text-sm font-medium">
        {label}
        {required && <span className="text-error"> *</span>}
      </label>

      <input
        id={id}
        type="text"
        className="input input-bordered w-full"
        placeholder={placeholder}
        value={form[field] as string}
        onChange={(event) => updateField(field, event.target.value)}
        required={required && !addressFieldsDisabled}
        disabled={addressFieldsDisabled}
      />
    </div>
  );

  const content = (
    <>
      {user === undefined || (user != null && membersPending) ? (
        <p className="text-base-content/70">Checking permissions...</p>
      ) : !canEdit ? (
        <div role="alert" className="alert alert-error">
          Only an administrator of this venue's organization can edit it.
        </div>
      ) : !isEdit && !fixedOrganizationId && adminMemberships.length === 0 ? (
        <div role="alert" className="alert alert-error">
          You must be an administrator of an organization to create a venue.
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
                <p className="mt-1 text-sm text-base-content/70">
                  {isEdit
                    ? 'Coordinates from the saved venue are filled in below. Editing the address re-geocodes the venue.'
                    : 'Help attendees find your venue.'}
                </p>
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
                      onChange={() => {
                        updateField('venueType', 'physical');
                        if (form.country === '') updateField('country', 'Canada');
                      }}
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
                  {renderTextField('streetAddress', 'Street Address', 'streetAddress', 'e.g. 123 Yonge Street', true)}
                  {renderTextField('unit', 'Unit / Suite', 'unit', 'e.g. Unit 200')}

                  <div className="grid gap-4 sm:grid-cols-2">
                    {renderTextField('city', 'City', 'city', 'e.g. Aurora', true)}
                    {renderTextField('province', 'Province / State', 'province', 'e.g. Ontario', true)}
                  </div>

                  <div className="grid gap-4 sm:grid-cols-2">
                    {renderTextField('postalCode', 'Postal / ZIP Code', 'postalCode', 'e.g. L4G 1N2', true)}
                    {renderTextField('country', 'Country', 'country', 'e.g. Canada', true)}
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
                  onClick={() => navigate(`/venue/${venue?.id}`)}
                >
                  Cancel
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => {
                    setForm(emptyForm);
                    setFeedback(null);
                  }}
                >
                  Clear
                </button>
              )}

              <button type="submit" className="btn btn-primary" disabled={saving || addressSeeding}>
                {addressSeeding
                  ? 'Preparing address...'
                  : saving
                    ? isEdit
                      ? 'Saving...'
                      : 'Creating...'
                    : isEdit
                      ? 'Save Changes'
                      : 'Create Venue'}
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
      back={isEdit && venue ? { to: `/venue/${venue.id}` } : undefined}
    >
      {content}
    </PageLayout>
  );
}

/** Create/edit venue page. Renders the full page shell around the shared form. */
export default function VenueEditorPage({ venueId }: { venueId?: string }) {
  return (
    <APIProvider
      apiKey={import.meta.env.VITE_GOOGLE_MAPS_API_KEY ?? ''}
      libraries={['geocoding']}
      onError={(error) => console.error('Google Maps failed to load:', error)}
    >
      <VenueForm venueId={venueId} />
    </APIProvider>
  );
}
