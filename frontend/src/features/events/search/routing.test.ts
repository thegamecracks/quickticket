import { describe, expect, test } from 'bun:test';
import { dateInputToEpoch, endDateInputToEpoch } from './filters';
import { searchStateFromUrl, searchStateToUrl } from './routing';
import { EVENT_ATTRIBUTES, EVENTS_INDEX, NEWEST_FIRST_INDEX, PRICE_LOW_TO_HIGH_INDEX } from './types';

describe('event search routing', () => {
  test('round-trips filters and special characters', () => {
    const state = {
      [EVENTS_INDEX]: {
        query: 'Rock & Roll?!',
        sortBy: PRICE_LOW_TO_HIGH_INDEX,
        refinementList: {
          [EVENT_ATTRIBUTES.category]: ['Music', 'Comedy'],
        },
        range: {
          [EVENT_ATTRIBUTES.startsAt]: `${dateInputToEpoch('2026-01-10')}:${endDateInputToEpoch('2026-03-14')}`,
        },
        numericMenu: {
          [EVENT_ATTRIBUTES.ticketPrice]: '2500:5000',
        },
      },
    };

    const url = new URL('https://quickticket.test/events');
    const next = searchStateToUrl(url, state);
    const parsed = searchStateFromUrl(new URL(next, url));

    expect(parsed).toEqual(state);
  });

  test('stores date bounds as calendar dates, not epochs', () => {
    const state = {
      [EVENTS_INDEX]: {
        range: {
          [EVENT_ATTRIBUTES.startsAt]: `${dateInputToEpoch('2026-01-10')}:${endDateInputToEpoch('2026-03-14')}`,
        },
      },
    };

    const url = new URL('https://quickticket.test/events');
    const next = new URL(searchStateToUrl(url, state), url);

    expect(next.searchParams.get('from')).toBe('2026-01-10');
    expect(next.searchParams.get('to')).toBe('2026-03-14');
  });

  test('keeps a single date bound', () => {
    const url = new URL('https://quickticket.test/events?from=2026-01-10');
    const parsed = searchStateFromUrl(url);

    expect(parsed[EVENTS_INDEX]?.range?.[EVENT_ATTRIBUTES.startsAt]).toBe(`${dateInputToEpoch('2026-01-10')}:`);
  });

  test('round-trips a single-bounded price tier', () => {
    const url = new URL('https://quickticket.test/events?priceMin=5001');
    const parsed = searchStateFromUrl(url);

    expect(parsed[EVENTS_INDEX]?.numericMenu?.[EVENT_ATTRIBUTES.ticketPrice]).toBe('5001:');
    expect(new URL(searchStateToUrl(url, parsed), url).searchParams.get('priceMin')).toBe('5001');
  });

  test('round-trips an exact price tier through the equality form', () => {
    const url = new URL('https://quickticket.test/events?priceMin=0&priceMax=0');
    const parsed = searchStateFromUrl(url);

    expect(parsed[EVENTS_INDEX]?.numericMenu?.[EVENT_ATTRIBUTES.ticketPrice]).toBe('0');
    expect(new URL(searchStateToUrl(url, parsed), url).searchParams.get('priceMin')).toBe('0');
    expect(new URL(searchStateToUrl(url, parsed), url).searchParams.get('priceMax')).toBe('0');
  });

  test('round-trips a geo refinement', () => {
    const state = {
      [EVENTS_INDEX]: {
        query: '',
        sortBy: NEWEST_FIRST_INDEX,
        geo: { label: 'Toronto, ON, Canada', lat: 43.65, lng: -79.38, radiusKm: 25 },
      },
    };

    const url = new URL('https://quickticket.test/events');
    const next = new URL(searchStateToUrl(url, state), url);

    expect(next.searchParams.get('near')).toBe('Toronto, ON, Canada');
    expect(next.searchParams.get('lat')).toBe('43.65');
    expect(next.searchParams.get('lng')).toBe('-79.38');
    expect(next.searchParams.get('radius')).toBe('25');
    expect(searchStateFromUrl(next)).toEqual(state);
  });

  test('drops a geo refinement with invalid coordinates', () => {
    const parsed = searchStateFromUrl(new URL('https://quickticket.test/events?near=Nowhere&lat=999&lng=-79.38'));

    expect(parsed[EVENTS_INDEX]?.geo).toBeUndefined();
  });

  test('uses the existing default ordering for a query or empty search', () => {
    expect(searchStateFromUrl(new URL('https://quickticket.test/events'))[EVENTS_INDEX]?.sortBy).toBe(
      NEWEST_FIRST_INDEX,
    );
    expect(searchStateFromUrl(new URL('https://quickticket.test/events?search=music'))[EVENTS_INDEX]?.sortBy).toBe(
      EVENTS_INDEX,
    );
  });

  test('drops invalid sort and range values', () => {
    const parsed = searchStateFromUrl(
      new URL('https://quickticket.test/events?sort=invalid&from=abc&priceMin=invalid&near=Nowhere'),
    );

    expect(parsed[EVENTS_INDEX]?.sortBy).toBe(NEWEST_FIRST_INDEX);
    expect(parsed[EVENTS_INDEX]?.range).toBeUndefined();
    expect(parsed[EVENTS_INDEX]?.numericMenu).toBeUndefined();
    expect(parsed[EVENTS_INDEX]?.geo).toBeUndefined();
  });
});
