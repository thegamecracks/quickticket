import { useQueryClient } from '@tanstack/react-query';
import { type ChangeEvent, type SubmitEvent, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { toast } from 'sonner';
import {
  getGetEventQueryKey,
  getGetEventsInfiniteQueryKey,
  getGetEventsQueryKey,
  setEventBanner,
  setEventThumbnail,
  useCreateEvent,
  useEditEvent,
} from '../../api';
import type { EventRead } from '../../api/model';
import { formatApiError } from '../../lib/apiErrors';
import { eventPath } from '../../lib/entityPaths';
import { eventPhase } from '../../lib/events';
import { bannerUrl as eventBannerUrl, thumbnailUrl as eventThumbnailUrl } from '../../lib/images';
import { buildEventPayload, buildEventUpdate, type EventFormValues } from './eventFormPayload';

const categories = ['Music', 'Comedy', 'Art', 'Food', 'Technology', 'Sports', 'Community', 'Other'];

/** The venue context an event form needs; satisfied by both the wizard's
 * organization venue and a loaded event's partial venue. */
export interface EventFormVenue {
  id: string;
  display_name: string;
}

/** Formats an ISO datetime as a `datetime-local` input value (local time). */
const toDatetimeLocal = (iso: string) => {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

const MIN_EVENT_DURATION = 60 * 60 * 1000; // 1h, mirrors backend check_event_duration
const MAX_EVENT_DURATION = 7 * 24 * 60 * 60 * 1000; // 7d

/**
 * Shared event details form. Create mode (a wizard venue was chosen) POSTs
 * /events; edit mode (an `initialEvent` was given) PATCHes /events/{id}.
 * Images are preview-only here — banners/thumbnails upload through their own routes.
 */
export default function EventForm({
  venue,
  initialEvent,
  embedded,
}: {
  venue?: EventFormVenue;
  initialEvent?: EventRead;
  /** Rendered inside the create-event wizard: the step header supplies the
   * venue and the page supplies the way out. */
  embedded?: boolean;
}) {
  const isEdit = Boolean(initialEvent);
  const phase = initialEvent ? eventPhase(initialEvent) : 'upcoming';
  const datesLocked = phase !== 'upcoming';
  const editingLocked = phase === 'ended';
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [displayName, setDisplayName] = useState(initialEvent?.display_name ?? '');
  const [description, setDescription] = useState(initialEvent?.description ?? '');
  const [category, setCategory] = useState(() => {
    if (!initialEvent) return '';
    return categories.includes(initialEvent.category) ? initialEvent.category : 'Other';
  });
  const [otherCategory, setOtherCategory] = useState(() => {
    if (!initialEvent) return '';
    return categories.includes(initialEvent.category) ? '' : initialEvent.category;
  });
  const [startsAt, setStartsAt] = useState(initialEvent ? toDatetimeLocal(initialEvent.starts_at) : '');
  const [endsAt, setEndsAt] = useState(initialEvent ? toDatetimeLocal(initialEvent.ends_at) : '');
  const [ticketPrice, setTicketPrice] = useState(
    initialEvent ? (initialEvent.ticket_price.amount / 100).toFixed(2) : '',
  );
  const [isFree, setIsFree] = useState(initialEvent?.ticket_price.amount === 0);
  const [maxAttendees, setMaxAttendees] = useState(initialEvent ? String(initialEvent.max_attendees) : '');
  const [thumbnailUrl, setThumbnailUrl] = useState(initialEvent ? eventThumbnailUrl('events', initialEvent.id) : '');
  const [bannerUrl, setBannerUrl] = useState(initialEvent ? eventBannerUrl('events', initialEvent.id) : '');
  const [thumbnailFile, setThumbnailFile] = useState<File | null>(null);
  const [bannerFile, setBannerFile] = useState<File | null>(null);
  const [message, setMessage] = useState('');
  const [isError, setIsError] = useState(false);
  // Held through the upload loop, which runs after the mutation settles.
  const [busy, setBusy] = useState(false);

  const editEvent = useEditEvent({
    mutation: {
      onSuccess: (_saved, variables) => {
        void queryClient.invalidateQueries({ queryKey: getGetEventQueryKey(variables.pathParams) });
        void queryClient.invalidateQueries({ queryKey: getGetEventsQueryKey() });
        void queryClient.invalidateQueries({ queryKey: getGetEventsInfiniteQueryKey() });
      },
    },
  });
  const createEvent = useCreateEvent();
  const isSubmitting = busy || editEvent.isPending || createEvent.isPending;

  const shownVenue: EventFormVenue | undefined =
    venue ?? (initialEvent ? { id: initialEvent.venue.id, display_name: initialEvent.venue.display_name } : undefined);

  const thumbnailInputRef = useRef<HTMLInputElement>(null);
  const bannerInputRef = useRef<HTMLInputElement>(null);

  const readImage = (
    e: ChangeEvent<HTMLInputElement>,
    setUrl: (url: string) => void,
    setFile: (file: File | null) => void,
  ) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setFile(file);
    const reader = new FileReader();
    reader.onload = () => setUrl(reader.result as string);
    reader.readAsDataURL(file);
  };

  const handleSubmit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();

    if (isSubmitting) return;

    if (displayName.trim().length < 3) {
      setIsError(true);
      setMessage('Event name must be at least 3 characters.');
      return;
    }

    if (category === 'Other' && !otherCategory.trim()) {
      setIsError(true);
      setMessage('Please enter the event category.');
      return;
    }

    if (!datesLocked) {
      const duration = new Date(endsAt).getTime() - new Date(startsAt).getTime();
      if (duration < MIN_EVENT_DURATION || duration > MAX_EVENT_DURATION) {
        setIsError(true);
        setMessage('Events must last between 1 hour and 7 days.');
        return;
      }
    }

    if (Number(maxAttendees) > 10000) {
      setIsError(true);
      setMessage('Maximum attendees cannot exceed 10,000.');
      return;
    }

    const values: EventFormValues = {
      displayName,
      description,
      category,
      otherCategory,
      startsAt,
      endsAt,
      ticketPrice,
      isFree,
      maxAttendees,
    };

    setBusy(true);

    try {
      let eventId: string;

      if (initialEvent) {
        eventId = initialEvent.id;
        await editEvent.mutateAsync({
          pathParams: { eventId },
          data: buildEventUpdate(values, datesLocked),
        });
      } else {
        if (!shownVenue) {
          setIsError(true);
          setMessage('No venue was selected for this event.');
          return;
        }

        const created = await createEvent.mutateAsync({
          data: { ...buildEventPayload(values), venue_id: shownVenue.id },
        });
        eventId = created.id;
      }

      const uploadFailed: string[] = [];
      for (const [kind, file] of [['thumbnail', thumbnailFile] as const, ['banner', bannerFile] as const]) {
        if (!file) continue;
        try {
          if (kind === 'thumbnail') {
            await setEventThumbnail({ entityId: eventId }, { file });
          } else {
            await setEventBanner({ entityId: eventId }, { file });
          }
        } catch (err) {
          console.warn(`${kind} upload failed (event was saved)`, err);
          toast.error(formatApiError(err, `The ${kind} failed to upload.`));
          uploadFailed.push(kind);
        }
      }

      navigate(eventPath({ id: eventId, display_name: displayName.trim() }), {
        state: uploadFailed.length ? { uploadFailed } : null,
      });
    } catch {
      // The global mutation cache already toasted the backend's reason;
      // keep a persistent fallback banner for when the toast is missed.
      setIsError(true);
      setMessage('Failed to save the event. Please try again.');
    } finally {
      setBusy(false);
    }
  };

  if (editingLocked) {
    return (
      <div className="space-y-4">
        <div role="status" className="alert alert-warning">
          <span>This event has ended and can no longer be edited.</span>
        </div>
        {!embedded && (
          <button type="button" className="btn btn-ghost" onClick={() => navigate(-1)}>
            Back
          </button>
        )}
      </div>
    );
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-5">
      {shownVenue && !embedded && (
        <p className="text-sm text-base-content/70">
          Venue: <span className="font-medium text-base-content">{shownVenue.display_name}</span>
        </p>
      )}

      <div className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm">
        <div className="mb-5 border-b border-base-300 pb-3">
          <h2 className="text-lg font-semibold">Basic Information</h2>
          <p className="mt-1 text-sm text-base-content/70">Add the main information about your event.</p>
        </div>

        <div className="space-y-5">
          <div className="grid grid-cols-1 gap-5 md:grid-cols-[2fr_1fr]">
            <div>
              <label htmlFor="eventName" className="mb-2 block text-sm font-medium">
                Event Name <span className="text-error">*</span>
              </label>
              <input
                id="eventName"
                type="text"
                className="input input-bordered w-full"
                placeholder="Toronto Summer Music Festival"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                maxLength={128}
                required
              />
            </div>

            <div>
              <label htmlFor="category" className="mb-2 block text-sm font-medium">
                Category <span className="text-error">*</span>
              </label>
              <select
                id="category"
                className="select select-bordered w-full"
                value={category}
                onChange={(e) => {
                  const selected = e.target.value;
                  setCategory(selected);
                  if (selected !== 'Other') setOtherCategory('');
                }}
                required
              >
                <option value="" disabled>
                  Select a category
                </option>
                {categories.map((eventCategory) => (
                  <option key={eventCategory} value={eventCategory}>
                    {eventCategory}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <div className="mb-2 flex items-center justify-between gap-4">
              <label htmlFor="description" className="text-sm font-medium">
                Description <span className="text-error">*</span>
              </label>
              <span className="text-xs text-base-content/60">{description.length}/4096</span>
            </div>
            <textarea
              id="description"
              className="textarea textarea-bordered min-h-28 w-full resize-y"
              placeholder="Tell guests what they can expect..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              maxLength={4096}
              required
            />
          </div>

          {category === 'Other' && (
            <div>
              <label htmlFor="otherCategory" className="mb-2 block text-sm font-medium">
                Specify Category <span className="text-error">*</span>
              </label>
              <input
                id="otherCategory"
                type="text"
                className="input input-bordered w-full"
                placeholder="Example: Fashion, Gaming, Education..."
                value={otherCategory}
                onChange={(e) => setOtherCategory(e.target.value)}
                maxLength={128}
                required
              />
            </div>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm">
        <div className="mb-5 border-b border-base-300 pb-3">
          <h2 className="text-lg font-semibold">Schedule</h2>
          <p className="mt-1 text-sm text-base-content/70">Choose when the event begins and ends.</p>
        </div>

        {datesLocked && (
          <div role="status" className="mb-4 alert alert-warning">
            <span>This event has started. Its start and end times can no longer be changed.</span>
          </div>
        )}

        <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
          <div>
            <label htmlFor="startsAt" className="mb-2 block text-sm font-medium">
              Start Date &amp; Time <span className="text-error">*</span>
            </label>
            <input
              id="startsAt"
              type="datetime-local"
              className="input input-bordered w-full"
              value={startsAt}
              onChange={(e) => setStartsAt(e.target.value)}
              disabled={datesLocked}
              required
            />
          </div>

          <div>
            <label htmlFor="endsAt" className="mb-2 block text-sm font-medium">
              End Date &amp; Time <span className="text-error">*</span>
            </label>
            <input
              id="endsAt"
              type="datetime-local"
              className="input input-bordered w-full"
              value={endsAt}
              onChange={(e) => setEndsAt(e.target.value)}
              disabled={datesLocked}
              required
            />
          </div>
        </div>
      </div>

      <div className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm">
        <div className="mb-5 border-b border-base-300 pb-3">
          <h2 className="text-lg font-semibold">Tickets &amp; Capacity</h2>
          <p className="mt-1 text-sm text-base-content/70">Set the price and maximum number of guests.</p>
        </div>

        <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
          <div>
            <label htmlFor="ticketPrice" className="mb-2 block text-sm font-medium">
              Ticket Price {!isFree && <span className="text-error">*</span>}
            </label>

            <div className="flex">
              <span className="flex items-center rounded-l-lg border border-r-0 border-base-300 bg-base-200 px-3 text-sm">
                $
              </span>
              <input
                id="ticketPrice"
                type="number"
                className="input input-bordered w-full rounded-none"
                placeholder="0.00"
                min="0"
                step="0.01"
                value={isFree ? '' : ticketPrice}
                onChange={(e) => setTicketPrice(e.target.value)}
                disabled={isFree}
                required={!isFree}
              />
              <span className="flex items-center rounded-r-lg border border-l-0 border-base-300 bg-base-200 px-3 text-xs">
                CAD
              </span>
            </div>

            <label className="mt-2 flex cursor-pointer items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="checkbox checkbox-sm"
                checked={isFree}
                onChange={(e) => setIsFree(e.target.checked)}
              />
              This is a free event
            </label>
          </div>

          <div>
            <label htmlFor="maxAttendees" className="mb-2 block text-sm font-medium">
              Maximum Attendees <span className="text-error">*</span>
            </label>
            <input
              id="maxAttendees"
              type="number"
              className="input input-bordered w-full"
              placeholder="100"
              min="1"
              max="10000"
              value={maxAttendees}
              onChange={(e) => setMaxAttendees(e.target.value)}
              required
            />
          </div>
        </div>
      </div>

      <div className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm">
        <div className="mb-5 border-b border-base-300 pb-3">
          <h2 className="text-lg font-semibold">Images</h2>
          <p className="mt-1 text-sm text-base-content/70">Add images for the event listing and event page.</p>
        </div>

        <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
          <div>
            <div className="mb-2 flex items-center justify-between">
              <span className="block text-sm font-medium">Thumbnail Image</span>
              <input
                ref={thumbnailInputRef}
                type="file"
                accept="image/*"
                className="hidden"
                onChange={(e) => readImage(e, setThumbnailUrl, setThumbnailFile)}
              />
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => thumbnailInputRef.current?.click()}
              >
                Upload Image
              </button>
            </div>

            <div className="flex min-h-32 items-center justify-center overflow-hidden rounded-lg border border-dashed border-base-300 bg-base-200">
              {thumbnailUrl ? (
                <img
                  src={thumbnailUrl}
                  alt="Thumbnail preview"
                  className="max-h-40 w-full object-contain"
                  onError={() => setThumbnailUrl('')}
                />
              ) : (
                <span className="text-sm text-base-content/50">image preview</span>
              )}
            </div>

            <p className="mt-2 block text-xs text-base-content/60">Used on event cards and search results.</p>
          </div>

          <div>
            <div className="mb-2 flex items-center justify-between">
              <span className="block text-sm font-medium">Banner Image</span>
              <input
                ref={bannerInputRef}
                type="file"
                accept="image/*"
                className="hidden"
                onChange={(e) => readImage(e, setBannerUrl, setBannerFile)}
              />
              <button type="button" className="btn btn-primary btn-sm" onClick={() => bannerInputRef.current?.click()}>
                Upload Image
              </button>
            </div>

            <div className="flex min-h-32 items-center justify-center overflow-hidden rounded-lg border border-dashed border-base-300 bg-base-200">
              {bannerUrl ? (
                <img
                  src={bannerUrl}
                  alt="Banner preview"
                  className="max-h-40 w-full object-contain"
                  onError={() => setBannerUrl('')}
                />
              ) : (
                <span className="text-sm text-base-content/50">image preview</span>
              )}
            </div>

            <p className="mt-2 block text-xs text-base-content/60">Used as the large image on the event detail page.</p>
          </div>
        </div>
      </div>

      {message && (
        <div className={`alert ${isError ? 'alert-error' : 'alert-success'}`}>
          <span>{message}</span>
        </div>
      )}

      <div className="flex justify-end gap-3">
        {!embedded && (
          <button type="button" className="btn btn-ghost" onClick={() => navigate(-1)}>
            Cancel
          </button>
        )}
        <button type="submit" className="btn btn-primary min-w-36" disabled={isSubmitting}>
          {isSubmitting ? <span className="loading loading-spinner"></span> : isEdit ? 'Save Changes' : 'Create Event'}
        </button>
      </div>
    </form>
  );
}
