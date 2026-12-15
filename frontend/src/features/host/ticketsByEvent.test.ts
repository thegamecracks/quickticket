import { describe, expect, test } from 'bun:test';

import type { Currency, TicketRead } from '../../api/model';
import { bucketForDays, OTHER_EVENT_ID, splitTicketsByEvent } from './ticketsByEvent';

type Ticket = Pick<TicketRead, 'created_at' | 'event' | 'paid_cost'>;

function ticket(eventId: string, name: string, createdAt: string, amount = 1000, currency: Currency = 'CAD'): Ticket {
  return {
    created_at: createdAt,
    event: {
      id: eventId,
      display_name: name,
      category: 'music',
      starts_at: createdAt,
      ends_at: createdAt,
      venue: { id: 'v1' },
    },
    paid_cost: { amount, currency },
  };
}

describe('bucketForDays', () => {
  test('days up to 90 stay daily, longer windows roll up monthly', () => {
    expect(bucketForDays(7)).toBe('day');
    expect(bucketForDays(30)).toBe('day');
    expect(bucketForDays(90)).toBe('day');
    expect(bucketForDays(365)).toBe('month');
  });
});

describe('splitTicketsByEvent', () => {
  test('counts tickets and sums revenue per event per day', () => {
    const splits = splitTicketsByEvent(
      [
        ticket('e1', 'Gala', '2026-11-12T10:00:00Z', 2500),
        ticket('e1', 'Gala', '2026-11-12T18:00:00Z', 2500),
        ticket('e2', 'Rave', '2026-11-12T20:00:00Z', 1000),
        ticket('e2', 'Rave', '2026-11-13T09:00:00Z', 1500),
      ],
      'day',
    );

    expect(splits.currency).toBe('CAD');
    expect(splits.mixedCurrencies).toBe(false);
    expect(splits.events.map((event) => [event.id, event.total, event.revenue])).toEqual([
      ['e1', 2, 5000],
      ['e2', 2, 2500],
    ]);
    expect(splits.rows.map((row) => [row.key, row.label, row.total])).toEqual([
      ['2026-11-12', 'Nov 12', 3],
      ['2026-11-13', 'Nov 13', 1],
    ]);
    expect(splits.rows[0]?.counts).toEqual({ e1: 2, e2: 1 });
    expect(splits.rows[0]?.amounts).toEqual({ e1: 5000, e2: 1000 });
    expect(splits.rows[1]?.amounts).toEqual({ e1: 0, e2: 1500 });
  });

  test('keeps only the top events and folds the tail into Other', () => {
    const tickets: Ticket[] = [];
    // Eight events, each with a distinct number of tickets: 8 down to 1.
    for (let rank = 0; rank < 8; rank += 1) {
      const id = `e${rank}`;
      for (let i = 0; i < 8 - rank; i += 1) {
        tickets.push(ticket(id, `Event ${rank}`, '2026-11-12T10:00:00Z'));
      }
    }

    const splits = splitTicketsByEvent(tickets, 'day');

    expect(splits.events).toHaveLength(7);
    expect(splits.events.map((event) => event.id)).toEqual(['e0', 'e1', 'e2', 'e3', 'e4', 'e5', OTHER_EVENT_ID]);
    expect(splits.events.at(-1)?.name).toBe('Other (2)');
    // Events ranked 7th and 8th carry 2 and 1 tickets.
    expect(splits.rows[0]?.counts[OTHER_EVENT_ID]).toBe(3);
    expect(splits.rows[0]?.amounts[OTHER_EVENT_ID]).toBe(3000);
    expect(splits.rows[0]?.total).toBe(36);
  });

  test('groups by month and qualifies labels when the window spans years', () => {
    const splits = splitTicketsByEvent(
      [
        ticket('e1', 'Gala', '2025-12-20T10:00:00Z'),
        ticket('e1', 'Gala', '2026-01-05T10:00:00Z'),
        ticket('e1', 'Gala', '2026-01-20T10:00:00Z'),
      ],
      'month',
    );

    expect(splits.rows.map((row) => [row.key, row.label, row.total])).toEqual([
      ['2025-12', 'Dec 2025', 1],
      ['2026-01', 'Jan 2026', 2],
    ]);
    expect(splits.events).toEqual([{ id: 'e1', name: 'Gala', total: 3, revenue: 3000 }]);
  });

  test('sums only the dominant currency and flags the mixture', () => {
    const splits = splitTicketsByEvent(
      [
        ticket('e1', 'Gala', '2026-11-12T10:00:00Z', 1000, 'CAD'),
        ticket('e1', 'Gala', '2026-11-12T11:00:00Z', 2000, 'CAD'),
        ticket('e1', 'Gala', '2026-11-12T12:00:00Z', 500, 'USD'),
      ],
      'day',
    );

    expect(splits.currency).toBe('CAD');
    expect(splits.mixedCurrencies).toBe(true);
    // The USD ticket counts toward tickets sold, but not toward CAD revenue.
    expect(splits.events[0]).toEqual({ id: 'e1', name: 'Gala', total: 3, revenue: 3000 });
  });

  test('an empty window yields no events or rows', () => {
    expect(splitTicketsByEvent([], 'day')).toEqual({ events: [], rows: [], currency: null, mixedCurrencies: false });
  });
});
