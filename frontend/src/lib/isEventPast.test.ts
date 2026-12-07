import { expect, test } from 'bun:test';
import { isEventPast } from './isEventPast';

const event = {
  starts_at: '2026-12-06T18:00:00Z',
  ends_at: '2026-12-06T22:00:00Z',
};

test('is false before the event ends', () => {
  expect(isEventPast(event, new Date('2026-12-06T21:59:59Z'))).toBe(false);
});

test('is false while the event is still running', () => {
  expect(isEventPast(event, new Date('2026-12-06T20:00:00Z'))).toBe(false);
});

test('is true at the exact end instant', () => {
  expect(isEventPast(event, new Date('2026-12-06T22:00:00Z'))).toBe(true);
});

test('is true once the end time has passed', () => {
  expect(isEventPast(event, new Date('2026-12-06T22:00:00.001Z'))).toBe(true);
});

test('is true long after the event', () => {
  expect(isEventPast(event, new Date('2027-06-01T00:00:00Z'))).toBe(true);
});
