import { expect, setSystemTime, test } from 'bun:test';
import { isEventPast } from './isEventPast';

const ENDS_AT = '2026-12-06T22:00:00Z';

test('is false before the event ends', () => {
  setSystemTime(new Date('2026-12-06T21:59:59Z'));
  expect(isEventPast({ ends_at: ENDS_AT })).toBe(false);
});

test('is false while the event is still running', () => {
  setSystemTime(new Date('2026-12-06T20:00:00Z'));
  expect(isEventPast({ ends_at: '2026-12-06T22:00:00Z', starts_at: '2026-12-06T18:00:00Z' })).toBe(false);
});

test('is false at the exact end instant', () => {
  setSystemTime(new Date('2026-12-06T22:00:00Z'));
  expect(isEventPast({ ends_at: ENDS_AT })).toBe(false);
});

test('is true once the end time has passed', () => {
  setSystemTime(new Date('2026-12-06T22:00:00.001Z'));
  expect(isEventPast({ ends_at: ENDS_AT })).toBe(true);
});

test('is true long after the event', () => {
  setSystemTime(new Date('2027-06-01T00:00:00Z'));
  expect(isEventPast({ ends_at: ENDS_AT })).toBe(true);
});
