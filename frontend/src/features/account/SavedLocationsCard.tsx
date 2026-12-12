import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';

import {
  getProfileLocationsQueryKey,
  useCreateProfileLocation,
  useDeleteProfileLocation,
  useEditProfileLocation,
  useProfileLocations,
} from '../../api';
import type { ProfileLocation } from '../../api/model';
import MapsProvider from '../../components/MapsProvider';
import PlaceAutocomplete, { type PickedPlace } from '../../components/PlaceAutocomplete';
import { getActiveLocationId, setActiveLocationId } from '../../lib/activeLocation';
import { useAuth } from '../../lib/auth';

/** "43.6532, -79.3832" — shown for locations saved before addresses were kept. */
const formatCoords = (location: ProfileLocation): string =>
  `${location.location_coords.lat.toFixed(4)}, ${location.location_coords.lng.toFixed(4)}`;

/**
 * Modal for adding or editing a saved location. Picking a place sets the
 * coordinates; the location is then whatever name the user gives it.
 */
function LocationDialog({
  title,
  initialName,
  hasCoords,
  saving,
  onSave,
  onClose,
}: {
  title: string;
  initialName: string;
  /** True when the location already has coordinates (edit mode). */
  hasCoords: boolean;
  saving: boolean;
  onSave: (changes: { displayName: string; picked: PickedPlace | null }) => void;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState(initialName);
  const [search, setSearch] = useState('');
  const [picked, setPicked] = useState<PickedPlace | null>(null);

  useEffect(() => {
    dialogRef.current?.showModal();
  }, []);

  const coords = picked?.coords ?? null;
  const canSave = name.trim().length >= 3 && (coords != null || hasCoords);

  const submit = () => {
    if (!canSave || saving) return;
    onSave({ displayName: name.trim(), picked });
  };

  return (
    <dialog ref={dialogRef} className="modal" onClose={onClose}>
      <div className="modal-box max-w-md space-y-4">
        <h3 className="text-lg font-semibold">{title}</h3>

        <div>
          <label htmlFor="locationName" className="mb-2 block text-sm font-medium">
            Name <span className="text-error">*</span>
          </label>

          <input
            id="locationName"
            type="text"
            className="input input-bordered w-full"
            placeholder="e.g. Home"
            value={name}
            maxLength={128}
            onChange={(event) => setName(event.target.value)}
          />
        </div>

        <MapsProvider libraries={['places']}>
          <PlaceAutocomplete
            id="locationPlace"
            label={hasCoords ? 'Replace the location' : 'Location *'}
            value={search}
            onTextChange={setSearch}
            onPick={(place) => {
              setPicked(place);
              // Offer the place's own name; a name already typed wins.
              setName((previous) => (previous.trim() ? previous : place.displayName));
            }}
            inline
          />
        </MapsProvider>

        {coords == null && hasCoords && (
          <p className="text-sm text-muted">The saved map pin is kept unless you pick a place.</p>
        )}

        <div className="modal-action">
          <button type="button" className="btn btn-ghost" onClick={() => dialogRef.current?.close()} disabled={saving}>
            Cancel
          </button>
          <button type="button" className="btn btn-primary" onClick={submit} disabled={!canSave || saving}>
            {saving ? 'Saving...' : 'Save'}
          </button>
        </div>
      </div>

      <form method="dialog" className="modal-backdrop">
        <button type="submit" aria-label="Close">
          close
        </button>
      </form>
    </dialog>
  );
}

/** Saved locations card: the user's own locations, stored by the profile API. */
export default function SavedLocationsCard() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const { data: locations, isPending } = useProfileLocations({
    query: { enabled: user != null },
  });

  const onSaved = () => {
    void queryClient.invalidateQueries({ queryKey: getProfileLocationsQueryKey() });
  };
  const createLocation = useCreateProfileLocation({ mutation: { onSuccess: onSaved } });
  const editLocation = useEditProfileLocation({ mutation: { onSuccess: onSaved } });
  const deleteLocation = useDeleteProfileLocation({ mutation: { onSuccess: onSaved } });

  const [selection, setSelection] = useState<{
    userId: string;
    locationId: string;
  } | null>(null);

  const activeId = user ? (selection?.userId === user.id ? selection.locationId : getActiveLocationId(user.id)) : null;
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<ProfileLocation | null>(null);
  const [confirmingDeleteId, setConfirmingDeleteId] = useState<string | null>(null);

  const rows = locations ?? [];
  const activeRowId = rows.some((row) => row.id === activeId) ? activeId : (rows[0]?.id ?? null);
  const saving = createLocation.isPending || editLocation.isPending;

  return (
    <section className="space-y-4 rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
      <div className="flex items-start justify-between gap-4 border-b border-base-300 pb-3">
        <div>
          <h2 className="text-lg font-semibold">Saved Locations</h2>
          <p className="mt-1 text-sm text-muted">
            Your active location is the starting point when getting directions to a venue.
          </p>
        </div>

        <button
          type="button"
          className="btn btn-outline btn-sm"
          onClick={() => setAdding(true)}
          disabled={rows.length >= 20}
        >
          Add location
        </button>
      </div>

      {isPending ? (
        <SavedLocationsRowsSkeleton rows={2} />
      ) : rows.length === 0 ? (
        <p className="text-sm text-muted">No saved locations yet.</p>
      ) : (
        <ul className="divide-y divide-base-300">
          {rows.map((row) => (
            <li key={row.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 py-3 first:pt-0 last:pb-0">
              <input
                type="radio"
                name="activeSavedLocation"
                className="radio radio-primary radio-sm"
                aria-label={`Use ${row.display_name} as the active location`}
                checked={row.id === activeRowId}
                onChange={() => {
                  if (user) {
                    setSelection({ userId: user.id, locationId: row.id });
                    setActiveLocationId(user.id, row.id);
                  }
                }}
              />

              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium">{row.display_name}</p>
                <p className="truncate text-xs text-muted" title={row.formatted_address || formatCoords(row)}>
                  {row.formatted_address || formatCoords(row)}
                </p>
              </div>

              <div className="ml-auto flex items-center gap-2">
                <button type="button" className="btn btn-ghost btn-xs" onClick={() => setEditing(row)}>
                  Edit
                </button>

                {confirmingDeleteId === row.id ? (
                  <fieldset
                    aria-label="Confirm deletion"
                    className="flex items-center gap-1"
                    onBlur={() => setConfirmingDeleteId(null)}
                  >
                    <button
                      type="button"
                      className="btn btn-error btn-xs"
                      disabled={deleteLocation.isPending}
                      onClick={() => deleteLocation.mutate({ pathParams: { locationId: row.id } })}
                    >
                      Delete?
                    </button>
                    <button type="button" className="btn btn-ghost btn-xs" onClick={() => setConfirmingDeleteId(null)}>
                      Keep
                    </button>
                  </fieldset>
                ) : (
                  <button type="button" className="btn btn-ghost btn-xs" onClick={() => setConfirmingDeleteId(row.id)}>
                    Delete
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}

      {rows.length >= 20 && <p className="text-xs text-muted">You have reached the limit of 20 saved locations.</p>}

      {adding && (
        <LocationDialog
          title="Add location"
          initialName=""
          hasCoords={false}
          saving={saving}
          onClose={() => setAdding(false)}
          onSave={({ displayName, picked }) => {
            if (!picked?.coords) return;
            createLocation.mutate(
              {
                data: {
                  display_name: displayName,
                  location_coords: picked.coords,
                  formatted_address: picked.addressText,
                },
              },
              {
                onSuccess: () => {
                  onSaved();
                  setAdding(false);
                },
              },
            );
          }}
        />
      )}

      {editing && (
        <LocationDialog
          title="Edit location"
          initialName={editing.display_name}
          hasCoords={editing.location_coords != null}
          saving={saving}
          onClose={() => setEditing(null)}
          onSave={({ displayName, picked }) => {
            editLocation.mutate(
              {
                pathParams: { locationId: editing.id },
                data:
                  picked?.coords != null
                    ? {
                        display_name: displayName,
                        location_coords: picked.coords,
                        formatted_address: picked.addressText,
                      }
                    : { display_name: displayName },
              },
              {
                onSuccess: () => {
                  onSaved();
                  setEditing(null);
                },
              },
            );
          }}
        />
      )}
    </section>
  );
}

/** Mirrors the card while its locations load — the header stays real, so
 * only the rows are placeholder. Rendered by the card itself. */
export function SavedLocationsRowsSkeleton({ rows = 2 }: { rows?: number }) {
  return (
    <ul className="divide-y divide-base-300" aria-hidden="true">
      {Array.from({ length: rows }, (_, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: identical static placeholder rows
        <SavedLocationRowSkeleton key={i} />
      ))}
    </ul>
  );
}

/** One location row: radio, name, address, and the row's small actions. */
function SavedLocationRowSkeleton() {
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 py-3 first:pt-0 last:pb-0">
      <div className="skeleton size-5 rounded-full" />
      <div className="min-w-0 flex-1">
        <div className="skeleton h-5 w-32" />
        <div className="skeleton mt-1 h-4 w-56" />
      </div>
      <div className="ml-auto flex items-center gap-2">
        <div className="skeleton h-6 w-14 rounded-field" />
        <div className="skeleton h-6 w-16 rounded-field" />
      </div>
    </li>
  );
}

/** Mirrors the whole card (header and rows) for the settings page's loading
 * state, where no real card exists yet. */
export function SavedLocationsCardSkeleton({ rows = 2 }: { rows?: number }) {
  return (
    <section
      className="space-y-4 rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6"
      aria-hidden="true"
    >
      <div className="flex items-start justify-between gap-4 border-b border-base-300 pb-3">
        <div>
          <div className="skeleton h-6 w-36" />
          <div className="skeleton mt-1 h-5 w-72" />
        </div>
        <div className="skeleton h-8 w-28 rounded-field" />
      </div>
      <SavedLocationsRowsSkeleton rows={rows} />
    </section>
  );
}
