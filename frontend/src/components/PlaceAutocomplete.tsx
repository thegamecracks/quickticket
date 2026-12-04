import { useMapsLibrary } from '@vis.gl/react-google-maps';
import { type FocusEvent, type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from 'react';

import type { Point } from '../lib/types';

/** Structured address fields parsed from a picked place. */
export type ParsedAddress = {
  streetAddress: string;
  unit: string;
  city: string;
  province: string;
  postalCode: string;
  country: string;
};

/** Everything QuickTicket needs from a place picked from the dropdown. */
export type PickedPlace = {
  /** The place's common name, e.g. "Massey Hall" or the address itself. */
  displayName: string;
  formattedAddress: string;
  /** The text the field shows after picking: the address, or the name. */
  fieldText: string;
  coords: Point | null;
  address: ParsedAddress;
};

const SUGGESTION_LIMIT = 6;

/**
 * One-line Google Places Autocomplete field with a suggestion dropdown.
 *
 * Requires an `APIProvider` ancestor that loads the `places` library. The
 * text is controlled like a normal input; picking a suggestion calls
 * `onPick` with the place's details and replaces the text with the place's
 * display name via `onTextChange`.
 */
export default function PlaceAutocomplete({
  id,
  label,
  value,
  onTextChange,
  onPick,
  placeholder,
  disabled,
  dropUp,
  inline,
}: {
  id: string;
  label?: ReactNode;
  value: string;
  onTextChange: (text: string) => void;
  onPick: (place: PickedPlace) => void;
  placeholder?: string;
  disabled?: boolean;
  /** Opens the suggestion list above the input instead of below it. */
  dropUp?: boolean;
  /**
   * Renders the suggestion list in the document flow instead of as an
   * overlay, so the surrounding container (e.g. a modal) grows to fit it.
   */
  inline?: boolean;
}) {
  const places = useMapsLibrary('places');
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const sessionTokenRef = useRef<google.maps.places.AutocompleteSessionToken | null>(null);
  // Suppresses the post-pick refetch: picking sets the text to the place's
  // display name, which must not immediately reopen the dropdown. The next
  // real keystroke clears it.
  const suppressRef = useRef(false);

  const [suggestions, setSuggestions] = useState<google.maps.places.AutocompleteSuggestion[]>([]);
  const [focused, setFocused] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);

  // Fetch suggestions (debounced) as the text changes. The Places index is
  // the same one the geocoder uses, so any address that geocodes shows up
  // here as a suggestion.
  useEffect(() => {
    if (suppressRef.current) return;

    const text = value.trim();
    if (!places) return;

    let cancelled = false;
    const timer = window.setTimeout(() => {
      if (text.length < 3) {
        setSuggestions([]);
        return;
      }

      // One session token per typing session keeps autocomplete billing
      // to a single charge per pick.
      sessionTokenRef.current ??= new google.maps.places.AutocompleteSessionToken();

      google.maps.places.AutocompleteSuggestion.fetchAutocompleteSuggestions({
        input: text,
        sessionToken: sessionTokenRef.current,
      })
        .then(({ suggestions: results }) => {
          if (cancelled) return;
          setSuggestions(results.slice(0, SUGGESTION_LIMIT));
          setActiveIndex(0);
        })
        .catch((error) => {
          console.error('Place autocomplete failed:', error);
          if (!cancelled) setSuggestions([]);
        });
    }, 250);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [places, value]);

  const dropdownVisible = focused && suggestions.length > 0;
  const activeOption = suggestions.length > 0 ? Math.min(activeIndex, suggestions.length - 1) : -1;

  const select = async (suggestion: google.maps.places.AutocompleteSuggestion) => {
    const prediction = suggestion.placePrediction;
    if (!prediction) return;

    try {
      const place = prediction.toPlace();
      await place.fetchFields({
        fields: ['displayName', 'formattedAddress', 'addressComponents', 'location'],
      });

      const components = place.addressComponents ?? [];
      const find = (types: string[]): string =>
        components.find((component) => component.types.some((type) => types.includes(type)))?.longText ?? '';

      const displayName = place.displayName ?? prediction.mainText?.text ?? value;
      const formattedAddress = place.formattedAddress ?? '';
      const fieldText = formattedAddress || displayName;

      onPick({
        displayName,
        formattedAddress,
        fieldText,
        coords: place.location ? { lat: place.location.lat(), lng: place.location.lng() } : null,
        address: {
          streetAddress: [find(['street_number']), find(['route'])].filter(Boolean).join(' '),
          unit: find(['subpremise']),
          city: find(['locality', 'administrative_area_level_3', 'postal_town']),
          province: find(['administrative_area_level_1']),
          postalCode: find(['postal_code']),
          country: find(['country']),
        },
      });

      // The session ends with this details fetch; the next typing session
      // starts with a fresh token.
      sessionTokenRef.current = null;
      setSuggestions([]);
      suppressRef.current = true;
      onTextChange(fieldText);
      inputRef.current?.focus();
    } catch (error) {
      console.error('Fetching place details failed:', error);
    }
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (!dropdownVisible) return;

    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActiveIndex((index) => Math.min(index + 1, suggestions.length - 1));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActiveIndex((index) => Math.max(index - 1, 0));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      void select(suggestions[activeOption] ?? suggestions[0]);
    } else if (event.key === 'Escape') {
      // Close the dropdown only; a second Escape bubbles to the host.
      event.preventDefault();
      setSuggestions([]);
    }
  };

  const handleBlur = (event: FocusEvent<HTMLInputElement>) => {
    // Keep the dropdown alive while focus stays inside it (option clicks).
    if (containerRef.current?.contains(event.relatedTarget as Node | null)) return;
    setFocused(false);
  };

  return (
    <div ref={containerRef} className="relative">
      {label != null && (
        <label htmlFor={id} className="mb-2 block text-sm font-medium">
          {label}
        </label>
      )}

      <input
        ref={inputRef}
        id={id}
        type="text"
        role="combobox"
        aria-expanded={dropdownVisible}
        aria-controls={`${id}-listbox`}
        aria-autocomplete="list"
        aria-activedescendant={dropdownVisible ? `${id}-option-${activeOption}` : undefined}
        autoComplete="off"
        className="input input-bordered w-full"
        placeholder={placeholder}
        value={value}
        onChange={(event) => {
          suppressRef.current = false;
          onTextChange(event.target.value);
        }}
        onFocus={() => setFocused(true)}
        onBlur={handleBlur}
        onKeyDown={handleKeyDown}
        disabled={disabled}
      />

      {dropdownVisible && (
        <div
          id={`${id}-listbox`}
          role="listbox"
          style={inline ? undefined : dropUp ? { bottom: 'calc(100% + 4px)' } : { top: 'calc(100% + 4px)' }}
          className={
            inline
              ? 'mt-1 max-h-72 w-full overflow-auto rounded-xl border border-base-300 bg-base-100 py-1'
              : 'absolute z-20 max-h-72 w-full overflow-auto rounded-xl border border-base-300 bg-base-100 py-1 shadow-lg'
          }
        >
          {suggestions.map((suggestion, index) => {
            const prediction = suggestion.placePrediction;
            return (
              <div
                key={prediction?.placeId ?? index}
                id={`${id}-option-${index}`}
                role="option"
                aria-selected={index === activeOption}
                tabIndex={-1}
                className={`cursor-pointer px-4 py-2 text-sm ${index === activeOption ? 'bg-base-200' : ''}`}
                onMouseDown={(event) => {
                  // Prevent the input blur so focus returns to it after picking.
                  event.preventDefault();
                  void select(suggestion);
                }}
              >
                <span className="block font-medium">{prediction?.mainText?.text}</span>
                {prediction?.secondaryText?.text && (
                  <span className="block text-xs text-base-content/60">{prediction.secondaryText.text}</span>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
