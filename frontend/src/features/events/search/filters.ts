export type FacetItem = {
  value: string;
  label: string;
  count: number;
  isRefined: boolean;
};

/**
 * Add selected values the facet no longer returns, so a value restored from the
 * URL stays visible and can be unchecked.
 */
export function mergeSelectedFacetValues(items: FacetItem[], selected: string[]): FacetItem[] {
  const present = new Set(items.map((item) => item.value));
  const missing = selected
    .filter((value) => !present.has(value))
    .map((value) => ({ value, label: value, count: 0, isRefined: true }));

  return [...items, ...missing];
}

export type PriceTier = {
  label: string;
  /** The tier's lower bound in cents, or `undefined` for "any price". */
  min?: number;
  /** The tier's upper bound in cents, or `undefined` for an open-ended tier. */
  max?: number;
};

export const PRICE_TIERS: readonly PriceTier[] = [
  { label: 'Any Price' },
  { label: 'Free Events', min: 0, max: 0 },
  { label: 'Under $25', min: 1, max: 2499 },
  { label: '$25-$50', min: 2500, max: 5000 },
  { label: '$50+', min: 5001 },
];

export function dateInputToEpoch(value: string): number | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined;

  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime()) || epochToDateInput(Math.floor(date.getTime() / 1000)) !== value) {
    return undefined;
  }

  return Math.floor(date.getTime() / 1000);
}

export function endDateInputToEpoch(value: string): number | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined;

  const date = new Date(`${value}T23:59:59.999`);
  if (Number.isNaN(date.getTime()) || epochToDateInput(Math.floor(date.getTime() / 1000)) !== value) {
    return undefined;
  }

  return Math.floor(date.getTime() / 1000);
}

export function epochToDateInput(value: number | undefined): string {
  // `useRange` reports unrefined bounds as ±Infinity, not `undefined`.
  if (value === undefined || !Number.isFinite(value)) return '';

  const date = new Date(value * 1000);
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}
