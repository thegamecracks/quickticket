import { describe, expect, test } from 'bun:test';
import {
  dateInputToEpoch,
  endDateInputToEpoch,
  epochToDateInput,
  mergeSelectedFacetValues,
  priceTierForRange,
} from './filters';

describe('event filter helpers', () => {
  test('maps price ranges to the displayed tiers', () => {
    expect(priceTierForRange(undefined, undefined)).toBe('any');
    expect(priceTierForRange(0, 0)).toBe('free');
    expect(priceTierForRange(1, 2499)).toBe('under-25');
    expect(priceTierForRange(2500, 5000)).toBe('25-50');
    expect(priceTierForRange(5001, undefined)).toBe('50-plus');
  });

  test('round-trips local date boundaries', () => {
    const start = dateInputToEpoch('2026-01-10');
    const end = endDateInputToEpoch('2026-03-14');

    expect(start).toBeDefined();
    expect(end).toBeDefined();
    expect(epochToDateInput(start)).toBe('2026-01-10');
    expect(epochToDateInput(end)).toBe('2026-03-14');
    expect(end).toBeGreaterThan(start ?? 0);
  });

  test('rejects invalid calendar dates', () => {
    expect(dateInputToEpoch('2026-02-30')).toBeUndefined();
    expect(endDateInputToEpoch('not-a-date')).toBeUndefined();
  });

  test('treats unrefined range bounds as empty date inputs', () => {
    expect(epochToDateInput(undefined)).toBe('');
    expect(epochToDateInput(Number.NEGATIVE_INFINITY)).toBe('');
    expect(epochToDateInput(Number.POSITIVE_INFINITY)).toBe('');
    expect(epochToDateInput(Number.NaN)).toBe('');
  });

  test('keeps selected facet values the index no longer returns', () => {
    const items = [{ value: 'Music', label: 'Music', count: 3, isRefined: false }];

    expect(mergeSelectedFacetValues(items, ['Music', 'Art'])).toEqual([
      items[0],
      { value: 'Art', label: 'Art', count: 0, isRefined: true },
    ]);
  });
});
