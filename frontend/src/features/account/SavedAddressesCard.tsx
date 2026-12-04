import { useEffect, useRef, useState } from 'react';
import { useProfileAddresses } from '../../api';
import MapsProvider from '../../components/MapsProvider';
import PlaceAutocomplete, { type PickedPlace } from '../../components/PlaceAutocomplete';
import { SkeletonRows } from '../../components/Skeleton';
import { useAuth } from '../../lib/auth';
import type { Point } from '../../lib/types';

/** A saved address, shaped like the record the #183 API will persist. */
export type SavedAddress = {
  id: string;
  /** Nickname such as "Home" or "Work". */
  label: string;
  line_1: string;
  line_2: string;
  city: string;
  province: string;
  postal_code: string;
  country: string;
  location_coords: Point | null;
};

/**
 * Logs the write the address management API (#183) will one day perform.
 * Everything on this card is session-only until that API lands.
 */
const logStub = (method: string, path: string, body?: unknown) => {
  // TODO(#183): replace this stub with the orval-generated mutations for
  // /profile/@me/addresses; the backend record will also need label and
  // coordinate columns.
  console.log(`[saved addresses] would have ${method} ${path}`, body ?? '');
};

/** One-line human summary of a saved address. */
const summarize = (address: SavedAddress): string => {
  const cityLine = [address.city, [address.province, address.postal_code].filter(Boolean).join(' ')]
    .filter(Boolean)
    .join(', ');

  return [address.line_1, address.line_2, cityLine, address.country].filter(Boolean).join(', ');
};

/** Modal for picking a place to save as an address. */
function AddressPickerModal({
  title,
  currentAddress,
  onPick,
  onClose,
}: {
  title: string;
  /** Shown as context; the search field always starts empty. */
  currentAddress?: string;
  onPick: (place: PickedPlace) => void;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState('');

  useEffect(() => {
    dialogRef.current?.showModal();
  }, []);

  return (
    <dialog ref={dialogRef} className="modal" onClose={onClose}>
      <div className="modal-box max-w-md space-y-4">
        <h3 className="text-lg font-semibold">{title}</h3>

        {currentAddress && (
          <p className="text-sm text-muted">
            Current: <span className="text-base-content">{currentAddress}</span>
          </p>
        )}

        <MapsProvider libraries={['places']}>
          <PlaceAutocomplete
            id="addressPicker"
            label="Search for an address"
            value={draft}
            onTextChange={setDraft}
            onPick={(place) => {
              dialogRef.current?.close();
              onPick(place);
            }}
            inline
          />
        </MapsProvider>

        <p className="text-sm text-muted">Pick a suggestion to save it as one of your addresses.</p>

        <div className="modal-action">
          <button type="button" className="btn btn-ghost" onClick={() => dialogRef.current?.close()}>
            Cancel
          </button>
        </div>
      </div>

      <form method="dialog" className="modal-backdrop">
        <button type="submit" aria-label="Close address picker">
          close
        </button>
      </form>
    </dialog>
  );
}

/** Saved addresses management card. Session-only writes; see logStub. */
export default function SavedAddressesCard() {
  const { user } = useAuth();
  const { data: serverAddresses, isPending } = useProfileAddresses({
    query: { enabled: user != null },
  });

  // Session-only additions, edits, and deletions.
  const [added, setAdded] = useState<SavedAddress[]>([]);
  const [edited, setEdited] = useState<Record<string, SavedAddress>>({});
  const [removedIds, setRemovedIds] = useState<ReadonlySet<string>>(new Set());
  // TODO(#184): the active address feeds the starting-point prefill when
  // getting directions to a venue; decide where it persists once #183 and
  // #184 land. For now it is session-only.
  const [activeId, setActiveId] = useState<string | null>(null);

  const [adding, setAdding] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [labelDraft, setLabelDraft] = useState<{ id: string; text: string } | null>(null);
  const [confirmingDeleteId, setConfirmingDeleteId] = useState<string | null>(null);
  const labelInputRef = useRef<HTMLInputElement>(null);

  // Focus the label editor as it appears; autoFocus is disallowed by biome.
  useEffect(() => {
    if (labelDraft) labelInputRef.current?.focus();
  }, [labelDraft]);

  const rows = [
    ...(serverAddresses ?? []).map(
      (address): SavedAddress => ({
        id: address.id,
        label: '',
        line_1: address.line_1,
        line_2: address.line_2,
        city: address.city,
        province: address.province,
        postal_code: address.postal_code,
        country: '',
        location_coords: null,
      }),
    ),
    ...added,
  ]
    .filter((address) => !removedIds.has(address.id))
    .map((address) => edited[address.id] ?? address);

  const editingRow = editingId != null ? rows.find((row) => row.id === editingId) : undefined;

  // The first row is active by default so there is always a starting point
  // for directions; derived, not stored.
  const activeRowId = rows.some((row) => row.id === activeId) ? activeId : (rows[0]?.id ?? null);

  const createAddress = (place: PickedPlace) => {
    const address: SavedAddress = {
      id: crypto.randomUUID(),
      label: '',
      line_1: place.address.streetAddress,
      line_2: place.address.unit,
      city: place.address.city,
      province: place.address.province,
      postal_code: place.address.postalCode,
      country: place.address.country,
      location_coords: place.coords,
    };

    setAdded((previous) => [...previous, address]);
    logStub('POST', '/profile/@me/addresses', address);
    setAdding(false);
  };

  const replaceAddress = (place: PickedPlace) => {
    const current = rows.find((row) => row.id === editingId);
    if (!current) return;

    // The label and active state survive an address replacement.
    const updated: SavedAddress = {
      ...current,
      line_1: place.address.streetAddress,
      line_2: place.address.unit,
      city: place.address.city,
      province: place.address.province,
      postal_code: place.address.postalCode,
      country: place.address.country,
      location_coords: place.coords,
    };

    setEdited((previous) => ({ ...previous, [updated.id]: updated }));
    logStub('PATCH', `/profile/@me/addresses/${updated.id}`, updated);
    setEditingId(null);
  };

  const commitLabel = (id: string, text: string) => {
    const current = rows.find((row) => row.id === id);
    setLabelDraft(null);
    if (!current || current.label === text.trim()) return;

    const updated = { ...current, label: text.trim() };
    setEdited((previous) => ({ ...previous, [id]: updated }));
    logStub('PATCH', `/profile/@me/addresses/${id}`, { label: updated.label });
  };

  const deleteAddress = (address: SavedAddress) => {
    if (added.some((candidate) => candidate.id === address.id)) {
      setAdded((previous) => previous.filter((candidate) => candidate.id !== address.id));
      setEdited((previous) => {
        const next = { ...previous };
        delete next[address.id];
        return next;
      });
    } else {
      setRemovedIds((previous) => new Set(previous).add(address.id));
    }

    logStub('DELETE', `/profile/@me/addresses/${address.id}`);
    setConfirmingDeleteId(null);
  };

  return (
    <section className="space-y-4 rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
      <div className="flex items-start justify-between gap-4 border-b border-base-300 pb-3">
        <div>
          <h2 className="text-lg font-semibold">Saved Addresses</h2>
          <p className="mt-1 text-sm text-muted">
            Your active address is the starting point when getting directions to a venue.
          </p>
          {/* TODO(#183): drop this note once the address API persists changes. */}
          <p className="mt-1 text-xs text-base-content/60">
            Changes here are not saved yet: the address API arrives in #183, so the list resets on reload.
          </p>
        </div>

        <button type="button" className="btn btn-outline btn-sm" onClick={() => setAdding(true)}>
          Add address
        </button>
      </div>

      {isPending ? (
        <SkeletonRows rows={2} />
      ) : rows.length === 0 ? (
        <p className="text-sm text-muted">No saved addresses yet.</p>
      ) : (
        <ul className="divide-y divide-base-300">
          {rows.map((row) => (
            <li key={row.id} className="py-3 first:pt-0 last:pb-0">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <input
                  type="radio"
                  name="activeSavedAddress"
                  className="radio radio-primary radio-sm"
                  aria-label={`Use ${row.label || summarize(row)} as the active address`}
                  checked={row.id === activeRowId}
                  onChange={() => setActiveId(row.id)}
                />

                {labelDraft?.id === row.id ? (
                  <input
                    type="text"
                    ref={labelInputRef}
                    className="input input-bordered input-sm w-40"
                    value={labelDraft.text}
                    aria-label="Address label"
                    onChange={(event) => setLabelDraft({ id: row.id, text: event.target.value })}
                    onBlur={() => commitLabel(row.id, labelDraft.text)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') commitLabel(row.id, labelDraft.text);
                      if (event.key === 'Escape') setLabelDraft(null);
                    }}
                  />
                ) : row.label ? (
                  <button
                    type="button"
                    className="badge badge-outline"
                    title="Edit label"
                    onClick={() => setLabelDraft({ id: row.id, text: row.label })}
                  >
                    {row.label}
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btn btn-ghost btn-xs text-muted"
                    onClick={() => setLabelDraft({ id: row.id, text: '' })}
                  >
                    + label
                  </button>
                )}

                <span className="min-w-0 flex-1 text-sm">{summarize(row)}</span>

                <div className="ml-auto flex items-center gap-2">
                  <button type="button" className="btn btn-ghost btn-xs" onClick={() => setEditingId(row.id)}>
                    Edit
                  </button>

                  {confirmingDeleteId === row.id ? (
                    <fieldset
                      aria-label="Confirm deletion"
                      className="flex items-center gap-1"
                      onBlur={() => setConfirmingDeleteId(null)}
                    >
                      <button type="button" className="btn btn-error btn-xs" onClick={() => deleteAddress(row)}>
                        Delete?
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-xs"
                        onClick={() => setConfirmingDeleteId(null)}
                      >
                        Keep
                      </button>
                    </fieldset>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-ghost btn-xs"
                      onClick={() => setConfirmingDeleteId(row.id)}
                    >
                      Delete
                    </button>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}

      {adding && <AddressPickerModal title="Add address" onPick={createAddress} onClose={() => setAdding(false)} />}

      {editingRow != null && (
        <AddressPickerModal
          title="Edit address"
          currentAddress={summarize(editingRow)}
          onPick={replaceAddress}
          onClose={() => setEditingId(null)}
        />
      )}
    </section>
  );
}
