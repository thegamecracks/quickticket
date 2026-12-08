import { expect, test } from 'bun:test';
import { checkInState } from './checkInState';

const event = {
  starts_at: '2026-10-17T00:00:00Z',
  ends_at: '2026-10-18T00:00:00Z',
};

test('reports the arrival record once a ticket is checked in', () => {
  const ticket = { checked_in_at: '2026-10-17T19:04:00Z', event };
  expect(checkInState(ticket, new Date('2026-10-17T20:00:00Z'))).toEqual({
    state: 'checked-in',
    checkedInAt: '2026-10-17T19:04:00Z',
  });
});

test('a checked-in ticket is still reported after its event ends', () => {
  const ticket = { checked_in_at: '2026-10-17T19:04:00Z', event };
  expect(checkInState(ticket, new Date('2026-10-19T00:00:00Z'))).toEqual({
    state: 'checked-in',
    checkedInAt: '2026-10-17T19:04:00Z',
  });
});

test('an unchecked ticket before its event reports the phase', () => {
  expect(checkInState({ checked_in_at: null, event }, new Date('2026-10-16T23:59:59Z'))).toEqual({
    state: 'upcoming',
  });
});

test('an unchecked ticket during its event reports the phase', () => {
  expect(checkInState({ checked_in_at: null, event }, new Date('2026-10-17T12:00:00Z'))).toEqual({
    state: 'ongoing',
  });
});

test('an unchecked ticket after its event reports the phase', () => {
  expect(checkInState({ checked_in_at: null, event }, new Date('2026-10-18T00:00:01Z'))).toEqual({
    state: 'ended',
  });
});
