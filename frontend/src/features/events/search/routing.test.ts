import { describe, expect, test } from 'bun:test';
import { searchStateFromUrl, searchStateToUrl } from './routing';
import { EVENTS_INDEX, PRICE_LOW_TO_HIGH_INDEX } from './types';

describe('event search routing', () => {
  test('round-trips filters and special characters', () => {
    const state = {
      [EVENTS_INDEX]: {
        query: 'Rock & Roll?!',
        sortBy: PRICE_LOW_TO_HIGH_INDEX,
        refinementList: {
          category: ['Music', 'Comedy'],
          'venue.location_name': ["O'Brien & Sons"],
        },
        range: {
          starts_at: '1768017600:1773460800',
          'ticket_price.amount': '2500:5000',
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
      'events:created_at:desc',
    );
    expect(searchStateFromUrl(new URL('https://quickticket.test/events?search=music'))[EVENTS_INDEX].sortBy).toBe(
      EVENTS_INDEX,
    );
  });

  test('drops invalid sort and range values', () => {
    const parsed = searchStateFromUrl(
      new URL('https://quickticket.test/events?sort=invalid&from=abc&priceMin=invalid'),
    );

    expect(parsed[EVENTS_INDEX].sortBy).toBe('events:created_at:desc');
    expect(parsed[EVENTS_INDEX].range).toBeUndefined();
  });
});
