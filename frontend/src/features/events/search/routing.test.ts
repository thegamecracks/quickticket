import { describe, expect, test } from 'bun:test';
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
          [EVENT_ATTRIBUTES.venueLocation]: ["O'Brien & Sons"],
        },
        range: {
          [EVENT_ATTRIBUTES.startsAt]: '1768017600:1773460800',
          [EVENT_ATTRIBUTES.ticketPrice]: '2500:5000',
        },
      },
    };

    const url = new URL('https://quickticket.test/events');
    const next = searchStateToUrl(url, state);
    const parsed = searchStateFromUrl(new URL(next, url));

    expect(parsed).toEqual(state);
  });

  test('uses the existing default ordering for a query or empty search', () => {
    expect(searchStateFromUrl(new URL('https://quickticket.test/events'))[EVENTS_INDEX].sortBy).toBe(
      NEWEST_FIRST_INDEX,
    );
    expect(searchStateFromUrl(new URL('https://quickticket.test/events?search=music'))[EVENTS_INDEX].sortBy).toBe(
      EVENTS_INDEX,
    );
  });

  test('keeps every venue filter value in the URL', () => {
    const state = {
      [EVENTS_INDEX]: {
        refinementList: {
          [EVENT_ATTRIBUTES.venueLocation]: ['Massey Hall', 'Harbourfront Centre'],
        },
      },
    };

    const url = new URL('https://quickticket.test/events');
    const next = searchStateToUrl(url, state);
    const parsed = searchStateFromUrl(new URL(next, url));

    expect(new URL(next, url).searchParams.getAll('venue')).toEqual(['Massey Hall', 'Harbourfront Centre']);
    expect(parsed[EVENTS_INDEX].refinementList?.[EVENT_ATTRIBUTES.venueLocation]).toEqual([
      'Massey Hall',
      'Harbourfront Centre',
    ]);
  });

  test('drops invalid sort and range values', () => {
    const parsed = searchStateFromUrl(
      new URL('https://quickticket.test/events?sort=invalid&from=abc&priceMin=invalid'),
    );

    expect(parsed[EVENTS_INDEX].sortBy).toBe(NEWEST_FIRST_INDEX);
    expect(parsed[EVENTS_INDEX].range).toBeUndefined();
  });
});
