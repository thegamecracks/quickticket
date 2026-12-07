import { expect, test } from 'bun:test';
import { buildEventPayload, buildEventUpdate, type EventFormValues } from './eventFormPayload';

const values: EventFormValues = {
  displayName: '  Toronto Summer Music Festival  ',
  description: 'An evening of music.',
  category: 'Music',
  otherCategory: '',
  startsAt: '2026-10-17T18:00',
  endsAt: '2026-10-17T22:00',
  ticketPrice: '25.50',
  isFree: false,
  maxAttendees: '100',
};

test('builds a create body with both dates', () => {
  expect(buildEventPayload(values)).toEqual({
    display_name: 'Toronto Summer Music Festival',
    description: 'An evening of music.',
    category: 'Music',
    starts_at: new Date('2026-10-17T18:00').toISOString(),
    ends_at: new Date('2026-10-17T22:00').toISOString(),
    ticket_price: { amount: 2550, currency: 'CAD' },
    max_attendees: 100,
  });
});

test('sends both dates while the event has not started', () => {
  const update = buildEventUpdate(values, false);

  expect(update.starts_at).toBe(new Date('2026-10-17T18:00').toISOString());
  expect(update.ends_at).toBe(new Date('2026-10-17T22:00').toISOString());
});

test('omits both dates once the event has started', () => {
  const update = buildEventUpdate(values, true);

  expect(update).not.toHaveProperty('starts_at');
  expect(update).not.toHaveProperty('ends_at');
  expect(update).toEqual({
    display_name: 'Toronto Summer Music Festival',
    description: 'An evening of music.',
    category: 'Music',
    ticket_price: { amount: 2550, currency: 'CAD' },
    max_attendees: 100,
  });
});

test('maps the Other category to the entered category', () => {
  const payload = buildEventPayload({ ...values, category: 'Other', otherCategory: ' Fashion ' });

  expect(payload.category).toBe('Fashion');
});

test('prices a free event at zero', () => {
  const payload = buildEventPayload({ ...values, isFree: true, ticketPrice: '' });

  expect(payload.ticket_price.amount).toBe(0);
});
