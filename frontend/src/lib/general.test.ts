import { expect, test } from 'bun:test';
import { formatEventWhen } from './general';

// The instants are chosen so the pair stays on one local calendar day and the
// range crosses one, in every timezone, so the assertions are TZ-independent.
const SAME_DAY = ['2026-12-06T18:00:00Z', '2026-12-06T22:00:00Z'] as const;
const MULTI_DAY = ['2026-12-06T18:00:00Z', '2026-12-08T02:00:00Z'] as const;

test('same-day events keep the single date and the time range', () => {
  const when = formatEventWhen(...SAME_DAY);
  expect(when.date).not.toContain(' - ');
  expect(when.time).toContain(' - ');
});

test('multi-day events show both dates', () => {
  const when = formatEventWhen(...MULTI_DAY);
  const [startDate, endDate] = when.date.split(' - ');
  expect(startDate).not.toBe(endDate);
  expect(when.time).toContain(' - ');
});
